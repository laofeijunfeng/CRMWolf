"""Assemble the customer-detail unified timeline with batched reference lookups (CRM-262)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import or_

from app.crud.customer_member import ACCESS_LEVEL_RANK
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
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskBusinessType,
    FollowUpTaskStatus,
)
from app.models.user import User
from app.schemas.customer_timeline import (
    CustomerTimelineActivity,
    CustomerTimelineActivityItem,
    CustomerTimelineCounts,
    CustomerTimelineDerivedTodo,
    CustomerTimelineDiscussionItem,
    CustomerTimelineItem,
    CustomerTimelineJourney,
    CustomerTimelineJourneyEventItem,
    CustomerTimelineJourneyOption,
    CustomerTimelineMention,
    CustomerTimelineResponse,
    CustomerTimelineSourceTaskBadge,
    CustomerTimelineStatusBand,
    CustomerTimelineTodoCompletion,
    CustomerTimelineTodoCompletionItem,
    CustomerTimelineType,
)
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS
from app.services.collaboration_note_ai_context import redact_financial_amounts
from app.services.collaboration_todo_service import can_user_operate_task
from app.services.customer_activity_brief_summary import display_summary
from app.services.customer_activity_presenter import customer_activity_response_fields
from app.services.deal_journey_service import deal_journey_service
from app.services.entity_access_service import entity_access_service
from app.services.internal_discussion_service import internal_discussion_service
from app.services.write_policy import WRITE_PERMISSIONS
from app.utils.time import FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE, business_now, calculate_follow_up_task_due_window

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
    todo_completions = customer_timeline_crud.todo_completions_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "todo_completion"]
    )
    activity_comments_by_id = internal_discussion_service.serialize_activity_comments(
        db,
        team_id=team_id,
        customer=customer,
        current_user_id=user_id,
        activity_ids=list(activities.keys()),
        members_map=members_map,
    )

    has_tasks_table = sa_inspect(db.connection()).has_table("crm_follow_up_tasks")
    derived_todos_by_activity_id: dict[int, list[FollowUpTask]] = {}
    derived_todos_by_discussion_id: dict[int, list[FollowUpTask]] = {}
    source_tasks_by_id: dict[int, FollowUpTask] = {}
    if has_tasks_table:
        derived_clauses = []
        if activities:
            derived_clauses.append(FollowUpTask.source_activity_id.in_(list(activities.keys())))
        if discussion_rows_by_id:
            derived_clauses.append(FollowUpTask.source_discussion_id.in_(list(discussion_rows_by_id.keys())))
        if derived_clauses:
            derived_rows = (
                db.query(FollowUpTask)
                .filter(
                    FollowUpTask.team_id == team_id,
                    FollowUpTask.customer_id == customer_id,
                    or_(*derived_clauses),
                )
                .order_by(FollowUpTask.created_time.asc(), FollowUpTask.id.asc())
                .all()
            )
            for task_row in derived_rows:
                if task_row.source_activity_id is not None:
                    derived_todos_by_activity_id.setdefault(int(task_row.source_activity_id), []).append(task_row)
                if task_row.source_discussion_id is not None:
                    derived_todos_by_discussion_id.setdefault(int(task_row.source_discussion_id), []).append(task_row)
        source_task_ids = list(
            dict.fromkeys(
                int(act.source_task_id) for act in activities.values() if act.source_task_id is not None
            )
        )
        if source_task_ids:
            for src_task in (
                db.query(FollowUpTask)
                .filter(FollowUpTask.team_id == team_id, FollowUpTask.id.in_(source_task_ids))
                .all()
            ):
                source_tasks_by_id[int(src_task.id)] = src_task

    all_derived_tasks = [
        row
        for rows in (
            *derived_todos_by_activity_id.values(),
            *derived_todos_by_discussion_id.values(),
        )
        for row in rows
    ]
    tasks_for_entity_projection = list({
        int(row.id): row for row in (*todo_completions.values(), *all_derived_tasks)
    }.values())
    linked_entities_by_todo_id = (
        entity_access_service.project_linked_entities_for_tasks(
            db,
            team_id=team_id,
            user_id=user_id,
            tasks=tasks_for_entity_projection,
            customers_by_id={customer_id: customer},
        )
        if tasks_for_entity_projection
        else {}
    )

    own_act_code, all_act_code = WRITE_PERMISSIONS["customer_activity"]
    member_entry = members_map.get(user_id)
    can_create_activity = (
        all_act_code in permission_codes
        or (own_act_code in permission_codes and customer.owner_id == uid_str)
        or (
            member_entry is not None
            and ACCESS_LEVEL_RANK.get(str(member_entry.access_level), 0) >= ACCESS_LEVEL_RANK.get("FOLLOW_UP", 2)
        )
    )
    now = business_now()
    overdue_cutoff = calculate_follow_up_task_due_window(FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE, now=now).ends_at

    mentioned_uid_strs = {
        str(uid)
        for act in activities.values()
        for uid in (act.mentioned_user_ids if isinstance(act.mentioned_user_ids, list) else [])
        if str(uid).isdigit()
    }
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
        | {str(row.actor_id) for row in events.values() if row.actor_id}
        | {str(row.owner_id) for row in all_derived_tasks if row.owner_id}
        | {str(value) for row in todo_completions.values() for value in (row.completed_by, row.owner_id) if value}
        | mentioned_uid_strs,
    )

    def _can_view_raw_todo_note(task_row: FollowUpTask, *, can_view_entity: bool) -> bool:
        if not can_view_entity:
            return False
        biz = task_row.business_type or FollowUpTaskBusinessType.OTHER_COLLABORATION
        actor_ids = {
            str(v)
            for v in (customer.owner_id, task_row.owner_id, task_row.completed_by)
            if v is not None
        }
        if str(task_row.completed_by or "") == uid_str:
            return True
        if biz == FollowUpTaskBusinessType.FINANCE_PAYMENT:
            if "payment:view:all" in permission_codes or "invoice:view:all" in permission_codes:
                return True
            return (
                ("payment:view:own" in permission_codes or "invoice:view:own" in permission_codes)
                and uid_str in actor_ids
            )
        if biz == FollowUpTaskBusinessType.CONTRACT_LEGAL:
            if "contract:view:all" in permission_codes:
                return True
            return "contract:view:own" in permission_codes and uid_str in actor_ids
        return True

    def _safe_todo_completion_note(task_row: FollowUpTask, *, can_view_entity: bool) -> str | None:
        raw_note = (task_row.completion_note or "").strip()
        if not raw_note:
            return None
        if _can_view_raw_todo_note(task_row, can_view_entity=can_view_entity):
            return raw_note
        return redact_financial_amounts(raw_note)[0]

    def _serialize_derived_todo(task_row: FollowUpTask) -> CustomerTimelineDerivedTodo:
        biz = task_row.business_type or FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP
        owner_entry = users.get(str(task_row.owner_id))
        is_overdue = (
            task_row.status == FollowUpTaskStatus.OPEN
            and task_row.due_at is not None
            and (task_row.due_at < overdue_cutoff or task_row.due_at < now)
        )
        return CustomerTimelineDerivedTodo(
            public_id=str(task_row.public_id),
            title=str(task_row.title),
            business_type=biz,
            business_type_label=FollowUpTaskBusinessType.LABELS.get(biz, "其他协作"),
            status=str(task_row.status),
            due_at=task_row.due_at,
            due_at_granularity=str(task_row.due_at_granularity),
            owner_id=str(task_row.owner_id),
            owner_name=owner_entry["name"] if owner_entry else None,
            is_overdue=is_overdue,
            can_operate=can_user_operate_task(
                db,
                team_id=team_id,
                user_id=user_id,
                task=task_row,
                permission_codes=permission_codes,
            ),
            is_external_business_type=biz in FollowUpTaskBusinessType.EXTERNAL_TYPES,
            can_create_activity_on_customer=can_create_activity,
            completion_mode=task_row.completion_mode,
            completion_note=_safe_todo_completion_note(
                task_row,
                can_view_entity=bool((linked_entities_by_todo_id.get(int(task_row.id)) or {}).get("can_view", True)),
            ),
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
            source_task_row = (
                source_tasks_by_id.get(int(activity.source_task_id))
                if activity.source_task_id is not None
                else None
            )
            source_task_badge = None
            if source_task_row is not None:
                src_biz = source_task_row.business_type or FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP
                source_task_badge = CustomerTimelineSourceTaskBadge(
                    public_id=str(source_task_row.public_id),
                    title=str(source_task_row.title),
                    business_type=src_biz,
                    business_type_label=FollowUpTaskBusinessType.LABELS.get(src_biz, "其他协作"),
                )
            act_mentions: list[CustomerTimelineMention] = []
            if isinstance(activity.mentioned_user_ids, list):
                for raw_uid in activity.mentioned_user_ids:
                    if str(raw_uid).isdigit():
                        u_info = users.get(str(raw_uid))
                        if u_info and u_info.get("name"):
                            act_mentions.append(
                                CustomerTimelineMention(user_id=int(raw_uid), name=str(u_info["name"]))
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
                        comments=activity_comments_by_id.get(int(activity.id), []),
                        derived_todos=[
                            _serialize_derived_todo(t)
                            for t in derived_todos_by_activity_id.get(int(activity.id), [])
                        ],
                        source_task=source_task_badge,
                        mentions=act_mentions,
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
                    derived_todos=[
                        _serialize_derived_todo(t)
                        for t in derived_todos_by_discussion_id.get(int(root.id), [])
                    ],
                )
            )
            continue
        if ref.kind == "todo_completion":
            todo_row = todo_completions.get(ref.id)
            if todo_row is None or todo_row.completed_at is None:
                continue
            linked_meta = linked_entities_by_todo_id.get(int(todo_row.id)) or {}
            can_view_entity = bool(linked_meta.get("can_view", True))
            entity_type_label = linked_meta.get("entity_type_label")
            if can_view_entity:
                entity_label = linked_meta.get("display_label") or customer.account_name
            else:
                entity_label = (
                    f"{entity_type_label} · {customer.account_name}"
                    if entity_type_label
                    else customer.account_name
                )
            safe_note = _safe_todo_completion_note(todo_row, can_view_entity=can_view_entity)
            biz = todo_row.business_type or FollowUpTaskBusinessType.OTHER_COLLABORATION
            actor_entry = users.get(str(todo_row.completed_by or todo_row.owner_id))
            linked_j = journeys.get(int(todo_row.deal_journey_id)) if todo_row.deal_journey_id is not None else None
            items.append(
                CustomerTimelineTodoCompletionItem(
                    id=f"todo_completion:{todo_row.public_id}",
                    occurred_at=todo_row.completed_at,
                    todo_completion=CustomerTimelineTodoCompletion(
                        public_id=str(todo_row.public_id),
                        title=str(todo_row.title),
                        business_type=biz,
                        business_type_label=FollowUpTaskBusinessType.LABELS.get(biz, "其他协作"),
                        completion_note=safe_note,
                        actor_name=actor_entry["name"] if actor_entry else None,
                        completed_at=todo_row.completed_at,
                        linked_entity_type=linked_meta.get("entity_type") or todo_row.linked_entity_type,
                        linked_entity_type_label=entity_type_label,
                        linked_entity_label=entity_label,
                        can_view_linked_entity=can_view_entity,
                    ),
                    journey=_journey_ref(linked_j) if linked_j is not None else None,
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

    recommendation = deal_journey_service.recommend_for_customer(
        db,
        team_id=team_id,
        customer_id=customer_id,
        operator_user_id=uid_str,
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
        recommended_journey_public_id=(
            recommendation.journey.public_id if recommendation.journey is not None else None
        ),
        recommended_journey_name=(
            recommendation.journey.name if recommendation.journey is not None else None
        ),
        recommended_journey_reason=recommendation.reason,
    )
