"""Assemble the customer-detail unified timeline with batched reference lookups (CRM-262)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from app.crud.customer_timeline import TimelineJourneyCount, customer_timeline_crud
from app.crud.deal_journey import deal_journey_crud
from app.models.lead import Lead
from app.models.user import User
from app.schemas.customer_timeline import (
    CustomerTimelineActivity,
    CustomerTimelineActivityItem,
    CustomerTimelineCounts,
    CustomerTimelineItem,
    CustomerTimelineJourney,
    CustomerTimelineJourneyEventItem,
    CustomerTimelineJourneyOption,
    CustomerTimelineResponse,
    CustomerTimelineStatusBand,
    CustomerTimelineType,
)
from app.services.customer_activity_brief_summary import display_summary
from app.services.customer_activity_presenter import customer_activity_response_fields
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.customer import Customer
    from app.models.deal_journey import CustomerDealJourney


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


def build_customer_timeline(
    db: Session,
    *,
    team_id: int,
    customer: Customer,
    timeline_type: CustomerTimelineType,
    journey: CustomerDealJourney | None,
    keyword: str | None,
    skip: int,
    limit: int,
) -> CustomerTimelineResponse:
    customer_id = int(customer.id)
    include_activities = timeline_type in {"all", "activity"}
    include_events = timeline_type in {"all", "journey"}
    journey_id = int(journey.id) if journey is not None else None
    search = (
        customer_timeline_crud.resolve_keyword(db, team_id=team_id, keyword=keyword) if keyword is not None else None
    )

    counts = customer_timeline_crud.counts(
        db, team_id=team_id, customer_id=customer_id, journey_id=journey_id, keyword=search
    )
    unfiltered = (
        counts
        if journey_id is None and keyword is None
        else customer_timeline_crud.counts(db, team_id=team_id, customer_id=customer_id, journey_id=None, keyword=None)
    )
    total = (counts.activity if include_activities else 0) + (counts.journey if include_events else 0)
    refs = customer_timeline_crud.page(
        db,
        team_id=team_id,
        customer_id=customer_id,
        include_activities=include_activities,
        include_events=include_events,
        journey_id=journey_id,
        keyword=search,
        skip=skip,
        limit=limit,
    )
    journey_counts = customer_timeline_crud.journey_counts(
        db,
        team_id=team_id,
        customer_id=customer_id,
        include_activities=include_activities,
        include_events=include_events,
        keyword=search,
    )
    status_source = customer_timeline_crud.status_source(db, team_id=team_id, customer_id=customer_id)
    activities = customer_timeline_crud.activities_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "activity"]
    )
    events = customer_timeline_crud.events_by_ids(
        db, team_id=team_id, ids=[ref.id for ref in refs if ref.kind == "journey_event"]
    )

    journey_ids = {item.journey_id for item in journey_counts}
    journey_ids.update(int(row.deal_journey_id) for row in activities.values() if row.deal_journey_id is not None)
    journey_ids.update(int(row.deal_journey_id) for row in events.values())
    journeys = {
        int(row.id): row
        for row in deal_journey_crud.list_by_ids(db, team_id=team_id, journey_ids=sorted(journey_ids))
        if int(row.customer_id) == customer_id
    }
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
        counts=CustomerTimelineCounts(all=counts.all, activity=counts.activity, journey=counts.journey),
        journey_options=_journey_options(journey_counts, journeys, journey),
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
