"""Read model for the customer-detail unified timeline (CRM-262).

Activities and whitelisted deal-journey events are merged in SQL over light
``(kind, id, occurred_at)`` columns so ordering and pagination stay stable.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import (
    ColumnElement,
    Select,
    String,
    and_,
    exists,
    false,
    func,
    literal,
    or_,
    select,
    union_all,
)
from sqlalchemy import (
    inspect as sa_inspect,
)
from sqlalchemy.orm import aliased

from app.core.list_query.catalogs.common import escape_like_wildcards
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourneyEvent, DealJourneyEventType
from app.models.internal_discussion import InternalDiscussion, InternalDiscussionEntityType
from app.models.sales_commitment import FollowUpTask, FollowUpTaskCompletionMode, FollowUpTaskStatus
from app.models.team import UserTeam
from app.models.user import User
from app.services.customer_activity_meeting_markdown import clean_str_list

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

TimelineKind = Literal["activity", "discussion", "journey_event", "todo_completion"]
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
    author_int_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class TimelineDiscussionScope:
    """Entities under a customer whose root discussions are visible to the viewer."""

    include_customer: bool = False
    journey_ids: tuple[int, ...] = ()
    opportunity_ids: tuple[int, ...] = ()
    contract_ids: tuple[int, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (self.include_customer or self.journey_ids or self.opportunity_ids or self.contract_ids)


@dataclass(frozen=True)
class TimelineDiscussionEntityCount:
    entity_type: str
    entity_id: int
    deal_journey_id: int | None
    count: int
    latest_at: datetime | None


@dataclass(frozen=True)
class TimelineCounts:
    activity: int
    discussion: int
    journey: int

    @property
    def all(self) -> int:
        return self.activity + self.discussion + self.journey
class CustomerTimelineCRUD:
    @staticmethod
    def resolve_keyword(db: Session, *, team_id: int, keyword: str) -> TimelineKeyword:
        like = f"%{escape_like_wildcards(keyword)}%"
        author_ids = list(
            db.scalars(
                select(User.id)
                .join(UserTeam, UserTeam.user_id == User.id)
                .where(UserTeam.team_id == team_id, User.name.ilike(like, escape="\\"))
            ).all()
        )
        return TimelineKeyword(
            like=like,
            author_ids=tuple(str(user_id) for user_id in author_ids),
            author_int_ids=tuple(int(user_id) for user_id in author_ids),
        )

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

    @staticmethod
    def _has_todo_completion_table(db: Session) -> bool:
        return sa_inspect(db.connection()).has_table("crm_follow_up_tasks")

    @staticmethod
    def _todo_completion_filters(
        team_id: int, customer_id: int, journey_id: int | None, keyword: TimelineKeyword | None
    ) -> list[ColumnElement[bool]]:
        filters: list[ColumnElement[bool]] = [
            FollowUpTask.team_id == team_id,
            FollowUpTask.customer_id == customer_id,
            FollowUpTask.status == FollowUpTaskStatus.COMPLETED,
            FollowUpTask.completion_mode == FollowUpTaskCompletionMode.INTERNAL_NOTE,
            FollowUpTask.completed_at.is_not(None),
        ]
        if journey_id is not None:
            filters.append(FollowUpTask.deal_journey_id == journey_id)
        if keyword is not None:
            filters.append(
                or_(
                    FollowUpTask.title.ilike(keyword.like, escape="\\"),
                    FollowUpTask.completion_note.ilike(keyword.like, escape="\\"),
                    FollowUpTask.completed_by.in_(keyword.author_ids),
                    FollowUpTask.owner_id.in_(keyword.author_ids),
                )
            )
        return filters


    @staticmethod
    def _discussion_filters(
        team_id: int,
        customer_id: int,
        scope: TimelineDiscussionScope | None,
        keyword: TimelineKeyword | None,
    ) -> list[ColumnElement[bool]]:
        if scope is None or scope.is_empty:
            return [false()]
        entity_clauses: list[ColumnElement[bool]] = []
        if scope.include_customer:
            entity_clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.CUSTOMER,
                    InternalDiscussion.entity_id == customer_id,
                )
            )
        if scope.journey_ids:
            entity_clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY,
                    InternalDiscussion.entity_id.in_(scope.journey_ids),
                )
            )
        if scope.opportunity_ids:
            entity_clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.OPPORTUNITY,
                    InternalDiscussion.entity_id.in_(scope.opportunity_ids),
                )
            )
        if scope.contract_ids:
            entity_clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.CONTRACT,
                    InternalDiscussion.entity_id.in_(scope.contract_ids),
                )
            )
        filters: list[ColumnElement[bool]] = [
            InternalDiscussion.team_id == team_id,
            InternalDiscussion.customer_id == customer_id,
            InternalDiscussion.parent_id.is_(None),
            or_(*entity_clauses),
        ]
        if keyword is not None:
            reply = aliased(InternalDiscussion)
            reply_match_clauses: list[ColumnElement[bool]] = [
                reply.content.ilike(keyword.like, escape="\\"),
            ]
            root_match_clauses: list[ColumnElement[bool]] = [
                and_(
                    InternalDiscussion.deleted_at.is_(None),
                    InternalDiscussion.content.ilike(keyword.like, escape="\\"),
                ),
            ]
            if keyword.author_int_ids:
                root_match_clauses.append(
                    and_(
                        InternalDiscussion.deleted_at.is_(None),
                        InternalDiscussion.author_id.in_(keyword.author_int_ids),
                    )
                )
                reply_match_clauses.append(reply.author_id.in_(keyword.author_int_ids))
            root_match_clauses.append(
                exists(
                    select(literal(1)).where(
                        reply.team_id == team_id,
                        reply.parent_id == InternalDiscussion.id,
                        reply.deleted_at.is_(None),
                        or_(*reply_match_clauses),
                    )
                )
            )
            filters.append(or_(*root_match_clauses))
        return filters
    def counts(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        journey_id: int | None,
        discussion_scope: TimelineDiscussionScope | None,
        keyword: TimelineKeyword | None,
    ) -> TimelineCounts:
        activity = db.scalar(
            select(func.count(CustomerActivity.id)).where(
                *self._activity_filters(team_id, customer_id, journey_id, keyword)
            )
        )
        discussion = (
            0
            if discussion_scope is None or discussion_scope.is_empty
            else db.scalar(
                select(func.count(InternalDiscussion.id)).where(
                    *self._discussion_filters(team_id, customer_id, discussion_scope, keyword)
                )
            )
        )
        journey = db.scalar(
            select(func.count(CustomerDealJourneyEvent.id)).where(
                *self._event_filters(team_id, customer_id, journey_id, keyword)
            )
        )
        todo_completions = (
            db.scalar(
                select(func.count(FollowUpTask.id)).where(
                    *self._todo_completion_filters(team_id, customer_id, journey_id, keyword)
                )
            )
            if self._has_todo_completion_table(db)
            else 0
        )
        return TimelineCounts(
            activity=int(activity or 0),
            discussion=int(discussion or 0),
            journey=int(journey or 0) + int(todo_completions or 0),
        )

    def page(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        include_activities: bool,
        include_discussions: bool,
        include_events: bool,
        journey_id: int | None,
        discussion_scope: TimelineDiscussionScope | None,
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
        if include_discussions and discussion_scope is not None and not discussion_scope.is_empty:
            parts.append(
                select(
                    literal("discussion", type_=String).label("kind"),
                    InternalDiscussion.id.label("id"),
                    InternalDiscussion.created_time.label("occurred_at"),
                ).where(*self._discussion_filters(team_id, customer_id, discussion_scope, keyword))
            )
        if include_events:
            parts.append(
                select(
                    literal("journey_event", type_=String).label("kind"),
                    CustomerDealJourneyEvent.id.label("id"),
                    CustomerDealJourneyEvent.event_time.label("occurred_at"),
                ).where(*self._event_filters(team_id, customer_id, journey_id, keyword))
            )
        if include_events and self._has_todo_completion_table(db):
            parts.append(
                select(
                    literal("todo_completion", type_=String).label("kind"),
                    FollowUpTask.id.label("id"),
                    FollowUpTask.completed_at.label("occurred_at"),
                ).where(*self._todo_completion_filters(team_id, customer_id, journey_id, keyword))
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
        if include_events and self._has_todo_completion_table(db):
            queries.append(
                select(
                    FollowUpTask.deal_journey_id,
                    func.count(FollowUpTask.id),
                    func.max(FollowUpTask.completed_at),
                )
                .where(
                    *self._todo_completion_filters(team_id, customer_id, None, keyword),
                    FollowUpTask.deal_journey_id.is_not(None),
                )
                .group_by(FollowUpTask.deal_journey_id)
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


    def discussion_entity_counts(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        discussion_scope: TimelineDiscussionScope | None,
        keyword: TimelineKeyword | None,
    ) -> list[TimelineDiscussionEntityCount]:
        if discussion_scope is None or discussion_scope.is_empty:
            return []
        query = (
            select(
                InternalDiscussion.entity_type,
                InternalDiscussion.entity_id,
                InternalDiscussion.deal_journey_id,
                func.count(InternalDiscussion.id),
                func.max(InternalDiscussion.created_time),
            )
            .where(
                *self._discussion_filters(team_id, customer_id, discussion_scope, keyword),
                InternalDiscussion.entity_type != InternalDiscussionEntityType.CUSTOMER,
            )
            .group_by(
                InternalDiscussion.entity_type,
                InternalDiscussion.entity_id,
                InternalDiscussion.deal_journey_id,
            )
        )
        return [
            TimelineDiscussionEntityCount(
                entity_type=str(entity_type),
                entity_id=int(entity_id),
                deal_journey_id=int(deal_journey_id) if deal_journey_id is not None else None,
                count=int(count),
                latest_at=latest_at,
            )
            for entity_type, entity_id, deal_journey_id, count, latest_at in db.execute(query).all()
        ]
    @staticmethod
    def status_source(
        db: Session, *, team_id: int, customer_id: int, journey_id: int | None = None
    ) -> TimelineStatusSource | None:
        """Latest activity carrying a next step or risks; risks live in JSON text, so scan newest-first."""
        filters: list[ColumnElement[bool]] = [
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id == customer_id,
        ]
        if journey_id is not None:
            filters.append(CustomerActivity.deal_journey_id == journey_id)
        query = (
            select(CustomerActivity.next_action, CustomerActivity.next_follow_time, CustomerActivity.content_json)
            .where(*filters)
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

    @staticmethod
    def discussions_by_ids(db: Session, *, team_id: int, ids: list[int]) -> dict[int, InternalDiscussion]:
        if not ids:
            return {}
        rows = db.query(InternalDiscussion).filter(
            InternalDiscussion.team_id == team_id,
            InternalDiscussion.id.in_(ids),
        )
        return {int(row.id): row for row in rows}

    @staticmethod
    def todo_completions_by_ids(db: Session, *, team_id: int, ids: list[int]) -> dict[int, FollowUpTask]:
        if not ids:
            return {}
        rows = db.query(FollowUpTask).filter(
            FollowUpTask.team_id == team_id,
            FollowUpTask.id.in_(ids),
        )
        return {int(row.id): row for row in rows}


customer_timeline_crud = CustomerTimelineCRUD()
