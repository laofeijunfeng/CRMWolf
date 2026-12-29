"""Assemble the customer-detail unified timeline with batched reference lookups (CRM-262)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from app.crud.customer_timeline import (
    TimelineDiscussionEntityCount,
    TimelineDiscussionScope,
    TimelineJourneyCount,
    customer_timeline_crud,
)
from app.crud.deal_journey import deal_journey_crud
from app.models.contract import Contract
from app.models.deal_journey import CustomerDealJourney
from app.models.internal_discussion import InternalDiscussionEntityType
from app.models.lead import Lead
from app.models.opportunity import Opportunity
from app.models.user import User
from app.schemas.customer_timeline import (
    CustomerTimelineActivity,
    CustomerTimelineActivityItem,
    CustomerTimelineCounts,
    CustomerTimelineDiscussionItem,
    CustomerTimelineItem,
    CustomerTimelineJourney,
    CustomerTimelineJourneyEventItem,
    CustomerTimelineJourneyOption,
    CustomerTimelineResponse,
    CustomerTimelineStatusBand,
    CustomerTimelineType,
)
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS
from app.services.customer_activity_brief_summary import display_summary
from app.services.customer_activity_presenter import customer_activity_response_fields
from app.services.internal_discussion_service import internal_discussion_service
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.customer import Customer
def _user_map(db: Session, user_ids: set[str]) -> dict[str, dict[str, str | None]]:
    numeric_ids = [int(user_id) for user_id in user_ids if user_id.isdigit()]
    users = db.query(User).filter(User.id.in_(numeric_ids)).all() if numeric_ids else []
    return {str(user.id): {"id": str(user.id), "name": user.name, "avatar_url": user.avatar_url} for user in users}


def _lead_public_ids(db: Session, team_id: int, lead_ids: set[int]) -> dict[int, str]:
    if not lead_ids:
        return {}
    rows = db.query(Lead.id, Lead.public_id).filter(Lead.team_id == team_id, Lead.id.in_(lead_ids)).all()
    return {int(lead_id): str(public_id) for lead_id, public_id in rows}


def _journey_ref(journey: CustomerDealJourney) -> CustomerTimelineJourney:
    return CustomerTimelineJourney(public_id=journey.public_id, name=journey.name, status=journey.status)


def _journey_options(
    counts: list[TimelineJourneyCount],
    journeys: dict[int, CustomerDealJourney],
    selected: CustomerDealJourney | None,
) -> list[CustomerTimelineJourneyOption]:
    ordered = sorted(
        (item for item in counts if item.journey_id in journeys),
        key=lambda item: (item.latest_at or datetime.min, item.journey_id),
        reverse=True,
    )
    options = [
        CustomerTimelineJourneyOption(**_journey_ref(journeys[item.journey_id]).model_dump(), count=item.count)
        for item in ordered
    ]
    # Keep the active filter selectable even when the current type leaves it empty.
    if selected is not None and all(option.public_id != selected.public_id for option in options):
        options.append(CustomerTimelineJourneyOption(**_journey_ref(selected).model_dump(), count=0))
    return options


def _merge_journey_counts(
    base_counts: list[TimelineJourneyCount],
    discussion_counts: list[TimelineDiscussionEntityCount],
    *,
    journeys_by_id: dict[int, CustomerDealJourney],
    opp_journey_id_by_opp_id: dict[int, int | None],
    contract_journey_id_by_contract_id: dict[int, int | None],
) -> list[TimelineJourneyCount]:
    totals: dict[int, tuple[int, datetime | None]] = {
        item.journey_id: (item.count, item.latest_at) for item in base_counts
    }
    for row in discussion_counts:
        resolved_jid: int | None = None
        if row.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
            resolved_jid = row.entity_id
        elif row.entity_type == InternalDiscussionEntityType.OPPORTUNITY:
            resolved_jid = opp_journey_id_by_opp_id.get(row.entity_id)
        elif row.entity_type == InternalDiscussionEntityType.CONTRACT:
            resolved_jid = contract_journey_id_by_contract_id.get(row.entity_id)
        if resolved_jid is None and row.deal_journey_id is not None:
            resolved_jid = row.deal_journey_id
        if resolved_jid is None or resolved_jid not in journeys_by_id:
            continue
        prev_count, prev_latest = totals.get(resolved_jid, (0, None))
        next_latest = prev_latest
        if row.latest_at is not None and (next_latest is None or row.latest_at > next_latest):
            next_latest = row.latest_at
        totals[resolved_jid] = (prev_count + row.count, next_latest)
    return [
        TimelineJourneyCount(journey_id=jid, count=count, latest_at=latest_at)
        for jid, (count, latest_at) in totals.items()
    ]


def build_customer_timeline(
    db: Session,
    *,
    team_id: int,
    customer: Customer,
    current_user: User,
    timeline_type: CustomerTimelineType,
    journey: CustomerDealJourney | None,
    keyword: str | None,
    skip: int,
    limit: int,
    locked_to_journey: bool = False,
) -> CustomerTimelineResponse:
    customer_id = int(customer.id)
    user_id = int(current_user.id)
    uid_str = str(user_id)
    include_activities = timeline_type in {"all", "activity"}
    include_discussions = timeline_type in {"all", "discussion"}
    include_events = timeline_type in {"all", "journey"}
    journey_id = int(journey.id) if journey is not None else None
    search = (
        customer_timeline_crud.resolve_keyword(db, team_id=team_id, keyword=keyword) if keyword is not None else None
    )

    # Request-level permission and entity graph resolution for cross-role discussion visibility.
    permission_codes = internal_discussion_service.get_user_permission_codes(db, user_id, team_id)
    members_map = internal_discussion_service.get_active_customer_members_map(db, team_id, customer_id)
    is_collab = user_id in members_map

    all_journeys = (
        db.query(CustomerDealJourney)
        .filter(
            CustomerDealJourney.team_id == team_id,
            CustomerDealJourney.customer_id == customer_id,
        )
        .all()
    )
    all_journeys_by_id = {int(j.id): j for j in all_journeys}
    if journey is not None and int(journey.id) not in all_journeys_by_id:
        all_journeys_by_id[int(journey.id)] = journey
    primary_opp_to_journey = {
        int(j.primary_opportunity_id): int(j.id)
        for j in all_journeys_by_id.values()
        if j.primary_opportunity_id is not None
    }

    all_opps = (
        db.query(Opportunity)
        .filter(Opportunity.team_id == team_id, Opportunity.customer_id == customer_id)
        .all()
    )
    all_opps_by_id = {int(o.id): o for o in all_opps}
    opp_journey_id_by_opp_id: dict[int, int | None] = {}
    for opp in all_opps:
        resolved_jid: int | None = None
        if opp.deal_journey_id is not None and int(opp.deal_journey_id) in all_journeys_by_id:
            resolved_jid = int(opp.deal_journey_id)
        else:
            resolved_jid = primary_opp_to_journey.get(int(opp.id))
        opp_journey_id_by_opp_id[int(opp.id)] = resolved_jid

    all_contracts = (
        db.query(Contract)
        .filter(
            Contract.team_id == team_id,
            Contract.customer_id == customer_id,
            Contract.deleted_at.is_(None),
        )
        .all()
    )
    all_contracts_by_id = {int(c.id): c for c in all_contracts}
    contract_journey_id_by_contract_id: dict[int, int | None] = {}
    for contract in all_contracts:
        resolved_cjid: int | None = None
        if contract.deal_journey_id is not None and int(contract.deal_journey_id) in all_journeys_by_id:
            resolved_cjid = int(contract.deal_journey_id)
        elif contract.opportunity_id is not None:
            resolved_cjid = opp_journey_id_by_opp_id.get(int(contract.opportunity_id))
        contract_journey_id_by_contract_id[int(contract.id)] = resolved_cjid

    can_view_customer_discussions = (
        "customer:view:all" in permission_codes
        or is_collab
        or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
    )
    visible_journey_ids_all = tuple(
        int(j.id)
        for j in all_journeys_by_id.values()
        if bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS)
        or is_collab
        or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
        or (
            "opportunity:view:own" in permission_codes
            and j.primary_opportunity_id is not None
            and (primary_opp := all_opps_by_id.get(int(j.primary_opportunity_id))) is not None
            and primary_opp.owner_id == uid_str
        )
    )
    visible_journey_id_set = set(visible_journey_ids_all)
    visible_opp_ids_all = tuple(
        int(o.id)
        for o in all_opps
        if "opportunity:view:all" in permission_codes
        or is_collab
        or ("opportunity:view:own" in permission_codes and o.owner_id == uid_str)
    )
    visible_contract_ids_all = tuple(
        int(c.id)
        for c in all_contracts
        if "contract:view:all" in permission_codes
        or is_collab
        or ("contract:view:own" in permission_codes and c.owner_id == uid_str)
    )

    customer_discussion_scope = TimelineDiscussionScope(
        include_customer=can_view_customer_discussions,
        journey_ids=visible_journey_ids_all,
        opportunity_ids=visible_opp_ids_all,
        contract_ids=visible_contract_ids_all,
    )
    if journey_id is not None:
        scoped_discussion_scope = TimelineDiscussionScope(
            include_customer=False,
            journey_ids=(journey_id,) if journey_id in visible_journey_id_set else (),
            opportunity_ids=tuple(
                oid for oid in visible_opp_ids_all if opp_journey_id_by_opp_id.get(oid) == journey_id
            ),
            contract_ids=tuple(
                cid for cid in visible_contract_ids_all if contract_journey_id_by_contract_id.get(cid) == journey_id
            ),
        )
    else:
        scoped_discussion_scope = customer_discussion_scope

    counts = customer_timeline_crud.counts(
        db,
        team_id=team_id,
        customer_id=customer_id,
        journey_id=journey_id,
        discussion_scope=scoped_discussion_scope,
        keyword=search,
    )
    if locked_to_journey:
        unfiltered = (
            counts
            if keyword is None
            else customer_timeline_crud.counts(
                db,
                team_id=team_id,
                customer_id=customer_id,
                journey_id=journey_id,
                discussion_scope=scoped_discussion_scope,
                keyword=None,
            )
        )
    else:
        unfiltered = (
            counts
            if journey_id is None and keyword is None
            else customer_timeline_crud.counts(
                db,
                team_id=team_id,
                customer_id=customer_id,
                journey_id=None,
                discussion_scope=customer_discussion_scope,
                keyword=None,
            )
        )
    total = (
        (counts.activity if include_activities else 0)
        + (counts.discussion if include_discussions else 0)
        + (counts.journey if include_events else 0)
    )
    refs = customer_timeline_crud.page(
        db,
        team_id=team_id,
        customer_id=customer_id,
        include_activities=include_activities,
        include_discussions=include_discussions,
        include_events=include_events,
        journey_id=journey_id,
        discussion_scope=scoped_discussion_scope,
        keyword=search,
        skip=skip,
        limit=limit,
    )
    if locked_to_journey and journey is not None:
        journey_options_list = [CustomerTimelineJourneyOption(**_journey_ref(journey).model_dump(), count=total)]
        journeys = all_journeys_by_id
    else:
        base_journey_counts = customer_timeline_crud.journey_counts(
            db,
            team_id=team_id,
            customer_id=customer_id,
            include_activities=include_activities,
            include_events=include_events,
            keyword=search,
        )
        disc_entity_counts = (
            customer_timeline_crud.discussion_entity_counts(
                db,
                team_id=team_id,
                customer_id=customer_id,
                discussion_scope=customer_discussion_scope,
                keyword=search,
            )
            if include_discussions
            else []
        )
        merged_journey_counts = _merge_journey_counts(
            base_journey_counts,
            disc_entity_counts,
            journeys_by_id=all_journeys_by_id,
            opp_journey_id_by_opp_id=opp_journey_id_by_opp_id,
            contract_journey_id_by_contract_id=contract_journey_id_by_contract_id,
        )
        journey_ids_needed = {item.journey_id for item in merged_journey_counts}
        missing_jids = [jid for jid in journey_ids_needed if jid not in all_journeys_by_id]
        if missing_jids:
            for row in deal_journey_crud.list_by_ids(db, team_id=team_id, journey_ids=sorted(missing_jids)):
                if int(row.customer_id) == customer_id:
                    all_journeys_by_id[int(row.id)] = row
        journeys = all_journeys_by_id
        journey_options_list = _journey_options(merged_journey_counts, journeys, journey)

    status_source = customer_timeline_crud.status_source(
        db,
        team_id=team_id,
        customer_id=customer_id,
        journey_id=journey_id if locked_to_journey else None,
    )
    activities = customer_timeline_crud.activities_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "activity"]
    )
    discussion_rows_by_id = customer_timeline_crud.discussions_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "discussion"]
    )
    events = customer_timeline_crud.events_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "journey_event"]
    )
    serialized_discussions = internal_discussion_service.serialize_timeline_discussion_items(
        db,
        team_id=team_id,
        customer=customer,
        current_user_id=user_id,
        roots=list(discussion_rows_by_id.values()),
        members_map=members_map,
        journeys_by_id=journeys,
        opps_by_id=all_opps_by_id,
        contracts_by_id=all_contracts_by_id,
        opp_journey_id_by_opp_id=opp_journey_id_by_opp_id,
        contract_journey_id_by_contract_id=contract_journey_id_by_contract_id,
        locked_journey_id=journey_id if locked_to_journey else None,
    )

    users = _user_map(
        db,
        {str(value) for row in activities.values() for value in (row.creator_id, row.owner_id) if value}
        | {str(row.actor_id) for row in events.values() if row.actor_id},
    )
    leads = _lead_public_ids(
        db, team_id, {int(row.original_lead_id) for row in activities.values() if row.original_lead_id is not None}
    )
    customer_info = {
        "id": customer.public_id,
        "public_id": customer.public_id,
        "account_name": customer.account_name,
    }

    items: list[CustomerTimelineItem] = []
    for ref in refs:
        if ref.kind == "activity":
            activity = activities.get(ref.id)
            if activity is None:
                continue
            linked = journeys.get(int(activity.deal_journey_id)) if activity.deal_journey_id is not None else None
            fields = customer_activity_response_fields(
                activity,
                creator_info=users.get(str(activity.creator_id)),
                owner_info=users.get(str(activity.owner_id)),
                customer_info=customer_info,
                original_lead_public_id=(
                    leads.get(int(activity.original_lead_id)) if activity.original_lead_id is not None else None
                ),
            )
            items.append(
                CustomerTimelineActivityItem(
                    id=f"activity:{ref.id}",
                    occurred_at=activity.occurred_at,
                    activity=CustomerTimelineActivity(
                        **fields,
                        display_summary=display_summary(
                            activity.brief_summary, activity.summary, activity.source_content
                        ),
                    ),
                    journey=_journey_ref(linked) if linked is not None else None,
                )
            )
            continue
        if ref.kind == "discussion":
            root = discussion_rows_by_id.get(ref.id)
            packed = serialized_discussions.get(ref.id)
            if root is None or packed is None:
                continue
            disc_item, disc_journey = packed
            items.append(
                CustomerTimelineDiscussionItem(
                    id=f"discussion:{disc_item.public_id}",
                    occurred_at=root.created_time,
                    discussion=disc_item,
                    journey=_journey_ref(disc_journey) if disc_journey is not None else None,
                )
            )
            continue
        event = events.get(ref.id)
        event_journey = journeys.get(int(event.deal_journey_id)) if event is not None else None
        if event is None or event_journey is None:
            continue
        operator = users.get(str(event.actor_id)) if event.actor_id else None
        items.append(
            CustomerTimelineJourneyEventItem(
                id=f"event:{ref.id}",
                occurred_at=event.event_time,
                event_type=event.event_type,
                summary=event.summary,
                operator_name=operator["name"] if operator else None,
                journey=_journey_ref(event_journey),
            )
        )

    return CustomerTimelineResponse(
        items=items,
        total=total,
        page=skip // limit + 1,
        page_size=limit,
        total_pages=(total + limit - 1) // limit if total > 0 else 0,
        counts=CustomerTimelineCounts(
            all=counts.all,
            activity=counts.activity,
            discussion=counts.discussion,
            journey=counts.journey,
        ),
        journey_options=journey_options_list,
        unfiltered_total=unfiltered.all,
        status_band=(
            CustomerTimelineStatusBand(
                next_action=status_source.next_action,
                next_follow_time=status_source.next_follow_time,
                is_overdue=(
                    status_source.next_follow_time is not None and status_source.next_follow_time < business_now()
                ),
                risks=status_source.risks,
            )
            if status_source is not None
            else None
        ),
    )
