"""Read model for the customer-detail unified timeline (CRM-262).

Activities and whitelisted deal-journey events are merged in SQL over light
``(kind, id, occurred_at)`` columns so ordering and pagination stay stable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import ColumnElement, Select, String, func, literal, select, union_all

from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourneyEvent, DealJourneyEventType

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

TimelineKind = Literal["activity", "journey_event"]

# Business milestones only; activity mirrors and association bookkeeping would duplicate the activity rows.
TIMELINE_JOURNEY_EVENT_TYPES = frozenset({
    DealJourneyEventType.OPPORTUNITY_CREATED,
    DealJourneyEventType.OPPORTUNITY_APPROVED,
    DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
    DealJourneyEventType.OPPORTUNITY_WON,
    DealJourneyEventType.OPPORTUNITY_LOST,
    DealJourneyEventType.CONTRACT_CREATED,
    DealJourneyEventType.CONTRACT_SIGNED,
    DealJourneyEventType.CONTRACT_REVOKED,
    DealJourneyEventType.PAYMENT_PLAN_CREATED,
    DealJourneyEventType.PAYMENT_RECEIVED,
    DealJourneyEventType.PAYMENT_CONFIRMED,
    DealJourneyEventType.INVOICE_APPLIED,
    DealJourneyEventType.INVOICE_ISSUED,
})


@dataclass(frozen=True)
class TimelineRef:
    kind: TimelineKind
    id: int


@dataclass(frozen=True)
class TimelineJourneyCount:
    journey_id: int
    count: int
    latest_at: datetime | None


@dataclass(frozen=True)
class TimelineCounts:
    activity: int
    journey: int

    @property
    def all(self) -> int:
        return self.activity + self.journey


class CustomerTimelineCRUD:
    @staticmethod
    def _activity_filters(team_id: int, customer_id: int, journey_id: int | None) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = [
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id == customer_id,
        ]
        if journey_id is not None:
            filters.append(CustomerActivity.deal_journey_id == journey_id)
        return filters

    @staticmethod
    def _event_filters(team_id: int, customer_id: int, journey_id: int | None) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = [
            CustomerDealJourneyEvent.team_id == team_id,
            CustomerDealJourneyEvent.customer_id == customer_id,
            CustomerDealJourneyEvent.event_type.in_(TIMELINE_JOURNEY_EVENT_TYPES),
        ]
        if journey_id is not None:
            filters.append(CustomerDealJourneyEvent.deal_journey_id == journey_id)
        return filters

    def _activity_refs(self, team_id: int, customer_id: int, journey_id: int | None) -> Select[Any]:
        return select(
            literal("activity", type_=String).label("kind"),
            CustomerActivity.id.label("id"),
            CustomerActivity.occurred_at.label("occurred_at"),
        ).where(*self._activity_filters(team_id, customer_id, journey_id))

    def _event_refs(self, team_id: int, customer_id: int, journey_id: int | None) -> Select[Any]:
        return select(
            literal("journey_event", type_=String).label("kind"),
            CustomerDealJourneyEvent.id.label("id"),
            CustomerDealJourneyEvent.event_time.label("occurred_at"),
        ).where(*self._event_filters(team_id, customer_id, journey_id))

    def counts(self, db: Session, *, team_id: int, customer_id: int, journey_id: int | None) -> TimelineCounts:
        activity = db.scalar(
            select(func.count(CustomerActivity.id)).where(*self._activity_filters(team_id, customer_id, journey_id))
        )
        journey = db.scalar(
            select(func.count(CustomerDealJourneyEvent.id)).where(
                *self._event_filters(team_id, customer_id, journey_id)
            )
        )
        return TimelineCounts(activity=int(activity or 0), journey=int(journey or 0))

    def page(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        include_activities: bool,
        include_events: bool,
        journey_id: int | None,
        skip: int,
        limit: int,
    ) -> list[TimelineRef]:
        parts: list[Select[Any]] = []
        if include_activities:
            parts.append(self._activity_refs(team_id, customer_id, journey_id))
        if include_events:
            parts.append(self._event_refs(team_id, customer_id, journey_id))
        if not parts:
            return []
        merged = (parts[0] if len(parts) == 1 else union_all(*parts)).subquery("timeline")
        rows = db.execute(
            select(merged.c.kind, merged.c.id)
            # Same-instant ties resolve deterministically so offset pagination never repeats or skips.
            .order_by(merged.c.occurred_at.desc(), merged.c.kind.asc(), merged.c.id.desc())
            .offset(skip)
            .limit(limit)
        ).all()
        return [TimelineRef(kind=row.kind, id=int(row.id)) for row in rows]

    def journey_counts(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        include_activities: bool,
        include_events: bool,
    ) -> list[TimelineJourneyCount]:
        merged: dict[int, TimelineJourneyCount] = {}
        queries: list[Select[Any]] = []
        if include_activities:
            queries.append(
                select(
                    CustomerActivity.deal_journey_id,
                    func.count(CustomerActivity.id),
                    func.max(CustomerActivity.occurred_at),
                )
                .where(
                    *self._activity_filters(team_id, customer_id, None),
                    CustomerActivity.deal_journey_id.is_not(None),
                )
                .group_by(CustomerActivity.deal_journey_id)
            )
        if include_events:
            queries.append(
                select(
                    CustomerDealJourneyEvent.deal_journey_id,
                    func.count(CustomerDealJourneyEvent.id),
                    func.max(CustomerDealJourneyEvent.event_time),
                )
                .where(*self._event_filters(team_id, customer_id, None))
                .group_by(CustomerDealJourneyEvent.deal_journey_id)
            )
        for query in queries:
            for journey_id, count, latest_at in db.execute(query).all():
                key = int(journey_id)
                previous = merged.get(key)
                if previous is None:
                    merged[key] = TimelineJourneyCount(journey_id=key, count=int(count), latest_at=latest_at)
                    continue
                latest = max(
                    (value for value in (previous.latest_at, latest_at) if value is not None),
                    default=None,
                )
                merged[key] = TimelineJourneyCount(
                    journey_id=key, count=previous.count + int(count), latest_at=latest
                )
        return list(merged.values())

    @staticmethod
    def activities_by_ids(db: Session, *, team_id: int, ids: list[int]) -> dict[int, CustomerActivity]:
        if not ids:
            return {}
        rows = db.query(CustomerActivity).filter(CustomerActivity.team_id == team_id, CustomerActivity.id.in_(ids))
        return {int(row.id): row for row in rows}

    @staticmethod
    def events_by_ids(db: Session, *, team_id: int, ids: list[int]) -> dict[int, CustomerDealJourneyEvent]:
        if not ids:
            return {}
        rows = db.query(CustomerDealJourneyEvent).filter(
            CustomerDealJourneyEvent.team_id == team_id, CustomerDealJourneyEvent.id.in_(ids)
        )
        return {int(row.id): row for row in rows}


customer_timeline_crud = CustomerTimelineCRUD()
