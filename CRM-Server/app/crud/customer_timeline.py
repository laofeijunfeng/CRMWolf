"""Read model for the customer-detail unified timeline (CRM-262).

Activities and whitelisted deal-journey events are merged in SQL over light
``(kind, id, occurred_at)`` columns so ordering and pagination stay stable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import ColumnElement, Select, String, func, literal, or_, select, union_all

from app.core.list_query.catalogs.common import escape_like_wildcards
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourneyEvent, DealJourneyEventType
from app.models.team import UserTeam
from app.models.user import User
from app.services.customer_activity_meeting_markdown import clean_str_list

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

TimelineKind = Literal["activity", "journey_event"]

# Business milestones only; activity mirrors and association bookkeeping would duplicate the activity rows.
TIMELINE_JOURNEY_EVENT_TYPES = frozenset(
    {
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
    }
)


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
class TimelineStatusSource:
    next_action: str | None
    next_follow_time: datetime | None
    risks: list[str]


@dataclass(frozen=True)
class TimelineKeyword:
    """A search term resolved once per request: the LIKE pattern plus the team members whose name matches.

    Author ids are bound as string literals, not compared against a CAST(users.id) subquery: MySQL gives the
    CAST the connection collation, which clashes with the varchar creator/actor columns (error 1267).
    """

    like: str
    author_ids: tuple[str, ...]


@dataclass(frozen=True)
class TimelineCounts:
    activity: int
    journey: int

    @property
    def all(self) -> int:
        return self.activity + self.journey


class CustomerTimelineCRUD:
    @staticmethod
    def resolve_keyword(db: Session, *, team_id: int, keyword: str) -> TimelineKeyword:
        like = f"%{escape_like_wildcards(keyword)}%"
        author_ids = db.scalars(
            select(User.id)
            .join(UserTeam, UserTeam.user_id == User.id)
            .where(UserTeam.team_id == team_id, User.name.ilike(like, escape="\\"))
        ).all()
        return TimelineKeyword(like=like, author_ids=tuple(str(user_id) for user_id in author_ids))

    @staticmethod
    def _activity_filters(
        team_id: int, customer_id: int, journey_id: int | None, keyword: TimelineKeyword | None
    ) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = [
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id == customer_id,
        ]
        if journey_id is not None:
            filters.append(CustomerActivity.deal_journey_id == journey_id)
        if keyword is not None:
            filters.append(
                or_(
                    CustomerActivity.title.ilike(keyword.like, escape="\\"),
                    CustomerActivity.brief_summary.ilike(keyword.like, escape="\\"),
                    CustomerActivity.summary.ilike(keyword.like, escape="\\"),
                    CustomerActivity.source_content.ilike(keyword.like, escape="\\"),
                    CustomerActivity.creator_id.in_(keyword.author_ids),
                )
            )
        return filters

    @staticmethod
    def _event_filters(
        team_id: int, customer_id: int, journey_id: int | None, keyword: TimelineKeyword | None
    ) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = [
            CustomerDealJourneyEvent.team_id == team_id,
            CustomerDealJourneyEvent.customer_id == customer_id,
            CustomerDealJourneyEvent.event_type.in_(TIMELINE_JOURNEY_EVENT_TYPES),
        ]
        if journey_id is not None:
            filters.append(CustomerDealJourneyEvent.deal_journey_id == journey_id)
        if keyword is not None:
            filters.append(
                or_(
                    CustomerDealJourneyEvent.summary.ilike(keyword.like, escape="\\"),
                    CustomerDealJourneyEvent.actor_id.in_(keyword.author_ids),
                )
            )
        return filters

    def counts(
        self, db: Session, *, team_id: int, customer_id: int, journey_id: int | None, keyword: TimelineKeyword | None
    ) -> TimelineCounts:
        activity = db.scalar(
            select(func.count(CustomerActivity.id)).where(
                *self._activity_filters(team_id, customer_id, journey_id, keyword)
            )
        )
        journey = db.scalar(
            select(func.count(CustomerDealJourneyEvent.id)).where(
                *self._event_filters(team_id, customer_id, journey_id, keyword)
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
        keyword: TimelineKeyword | None,
        skip: int,
        limit: int,
    ) -> list[TimelineRef]:
        parts: list[Select[Any]] = []
        if include_activities:
            parts.append(
                select(
                    literal("activity", type_=String).label("kind"),
                    CustomerActivity.id.label("id"),
                    CustomerActivity.occurred_at.label("occurred_at"),
                ).where(*self._activity_filters(team_id, customer_id, journey_id, keyword))
            )
        if include_events:
            parts.append(
                select(
                    literal("journey_event", type_=String).label("kind"),
                    CustomerDealJourneyEvent.id.label("id"),
                    CustomerDealJourneyEvent.event_time.label("occurred_at"),
                ).where(*self._event_filters(team_id, customer_id, journey_id, keyword))
            )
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
        keyword: TimelineKeyword | None,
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
                    *self._activity_filters(team_id, customer_id, None, keyword),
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
                .where(*self._event_filters(team_id, customer_id, None, keyword))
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
                merged[key] = TimelineJourneyCount(journey_id=key, count=previous.count + int(count), latest_at=latest)
        return list(merged.values())

    @staticmethod
    def status_source(db: Session, *, team_id: int, customer_id: int) -> TimelineStatusSource | None:
        """Latest valid activity carrying a next step or risks; risks live in JSON text, so scan newest-first."""
        query = (
            select(CustomerActivity.next_action, CustomerActivity.next_follow_time, CustomerActivity.content_json)
            .where(
                CustomerActivity.team_id == team_id,
                CustomerActivity.customer_id == customer_id,
                CustomerActivity.effectiveness_is_valid.is_(True),
            )
            .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
        )
        batch_size = 50
        offset = 0
        while True:
            rows = db.execute(query.offset(offset).limit(batch_size)).all()
            for next_action, next_follow_time, content_json in rows:
                try:
                    content = json.loads(content_json) if content_json else None
                except (TypeError, ValueError):
                    content = None
                risks = clean_str_list(content.get("risks")) if isinstance(content, dict) else []
                action = next_action.strip() if next_action else None
                if action or next_follow_time is not None or risks:
                    return TimelineStatusSource(next_action=action, next_follow_time=next_follow_time, risks=risks)
            if len(rows) < batch_size:
                return None
            offset += batch_size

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
