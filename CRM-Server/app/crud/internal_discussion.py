"""Team-scoped CRUD helpers for internal discussions and in-app notifications (CRM-324)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_

from app.models.internal_discussion import (
    DiscussionNotification,
    DiscussionNotificationSourceKind,
    InternalDiscussion,
    InternalDiscussionEntityType,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from sqlalchemy.orm import Session


class InternalDiscussionCRUD:
    def get_by_id(self, db: Session, team_id: int, discussion_id: int) -> InternalDiscussion | None:
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.id == discussion_id,
            )
            .first()
        )

    def get_by_public_id(self, db: Session, team_id: int, public_id: str) -> InternalDiscussion | None:
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.public_id == public_id,
            )
            .first()
        )

    def list_roots_for_entity(
        self,
        db: Session,
        team_id: int,
        entity_type: str,
        entity_id: int,
    ) -> list[InternalDiscussion]:
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.entity_type == entity_type,
                InternalDiscussion.entity_id == entity_id,
                InternalDiscussion.parent_id.is_(None),
            )
            .order_by(InternalDiscussion.created_time.asc(), InternalDiscussion.id.asc())
            .all()
        )

    def list_roots_for_journey_aggregate(
        self,
        db: Session,
        team_id: int,
        *,
        journey_id: int,
        visible_opportunity_ids: Sequence[int],
        visible_contract_ids: Sequence[int],
    ) -> list[InternalDiscussion]:
        clauses = [
            and_(
                InternalDiscussion.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY,
                InternalDiscussion.entity_id == journey_id,
            )
        ]
        if visible_opportunity_ids:
            clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.OPPORTUNITY,
                    InternalDiscussion.entity_id.in_(list(visible_opportunity_ids)),
                )
            )
        if visible_contract_ids:
            clauses.append(
                and_(
                    InternalDiscussion.entity_type == InternalDiscussionEntityType.CONTRACT,
                    InternalDiscussion.entity_id.in_(list(visible_contract_ids)),
                )
            )
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.parent_id.is_(None),
                or_(*clauses),
            )
            .order_by(InternalDiscussion.created_time.asc(), InternalDiscussion.id.asc())
            .all()
        )

    def list_replies_by_parent_ids(
        self,
        db: Session,
        team_id: int,
        parent_ids: Iterable[int],
    ) -> list[InternalDiscussion]:
        ids = list({int(pid) for pid in parent_ids})
        if not ids:
            return []
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.parent_id.in_(ids),
            )
            .order_by(InternalDiscussion.created_time.asc(), InternalDiscussion.id.asc())
            .all()
        )

    def list_by_source_activity_ids(
        self,
        db: Session,
        team_id: int,
        activity_ids: Iterable[int],
    ) -> list[InternalDiscussion]:
        ids = list({int(aid) for aid in activity_ids})
        if not ids:
            return []
        return (
            db.query(InternalDiscussion)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.source_activity_id.in_(ids),
                InternalDiscussion.deleted_at.is_(None),
            )
            .order_by(InternalDiscussion.created_time.asc(), InternalDiscussion.id.asc())
            .all()
        )

    def count_replies(self, db: Session, team_id: int, parent_id: int) -> int:
        count = (
            db.query(func.count(InternalDiscussion.id))
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.parent_id == parent_id,
            )
            .scalar()
        )
        return int(count or 0)

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        deal_journey_id: int | None,
        entity_type: str,
        entity_id: int,
        parent_id: int | None,
        author_id: int,
        content: str,
        mentioned_user_ids: list[int],
        source_activity_id: int | None = None,
    ) -> InternalDiscussion:
        now = business_now()
        row = InternalDiscussion(
            team_id=team_id,
            customer_id=customer_id,
            deal_journey_id=deal_journey_id,
            entity_type=entity_type,
            entity_id=entity_id,
            source_activity_id=source_activity_id,
            parent_id=parent_id,
            author_id=author_id,
            content=content,
            mentioned_user_ids=mentioned_user_ids,
            created_time=now,
            updated_time=now,
        )
        db.add(row)
        db.flush()
        return row

    def create_notifications(
        self,
        db: Session,
        *,
        team_id: int,
        discussion_id: int | None,
        root_discussion_id: int | None,
        actor_user_id: int,
        recipient_types: dict[int, str],
        source_kind: str = DiscussionNotificationSourceKind.DISCUSSION,
        source_activity_id: int | None = None,
    ) -> list[DiscussionNotification]:
        now = business_now()
        created: list[DiscussionNotification] = []
        for recipient_user_id, notification_type in recipient_types.items():
            notif = DiscussionNotification(
                team_id=team_id,
                discussion_id=discussion_id,
                root_discussion_id=root_discussion_id,
                source_activity_id=source_activity_id,
                source_kind=source_kind,
                recipient_user_id=recipient_user_id,
                actor_user_id=actor_user_id,
                notification_type=notification_type,
                is_read=False,
                created_time=now,
            )
            db.add(notif)
            created.append(notif)
        db.flush()
        return created

    def user_has_thread_entitlement(
        self,
        db: Session,
        *,
        team_id: int,
        root_discussion_id: int,
        user_id: int,
    ) -> bool:
        has_notif = (
            db.query(DiscussionNotification.id)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.root_discussion_id == root_discussion_id,
                DiscussionNotification.recipient_user_id == user_id,
            )
            .first()
        )
        if has_notif is not None:
            return True
        authored = (
            db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.author_id == user_id,
                or_(
                    InternalDiscussion.id == root_discussion_id,
                    InternalDiscussion.parent_id == root_discussion_id,
                ),
            )
            .first()
        )
        return authored is not None

    def list_thread_notified_user_ids(
        self,
        db: Session,
        *,
        team_id: int,
        root_discussion_id: int,
    ) -> set[int]:
        rows = (
            db.query(DiscussionNotification.recipient_user_id)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.root_discussion_id == root_discussion_id,
            )
            .all()
        )
        return {int(row[0]) for row in rows}

    def count_unread_notifications(self, db: Session, team_id: int, recipient_user_id: int) -> int:
        count = (
            db.query(func.count(DiscussionNotification.id))
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == recipient_user_id,
                DiscussionNotification.is_read.is_(False),
            )
            .scalar()
        )
        return int(count or 0)

    def list_notifications(
        self,
        db: Session,
        team_id: int,
        recipient_user_id: int,
        *,
        unread_only: bool = False,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[DiscussionNotification], int]:
        query = db.query(DiscussionNotification).filter(
            DiscussionNotification.team_id == team_id,
            DiscussionNotification.recipient_user_id == recipient_user_id,
        )
        if unread_only:
            query = query.filter(DiscussionNotification.is_read.is_(False))
        total = int(query.count())
        rows = (
            query.order_by(DiscussionNotification.created_time.desc(), DiscussionNotification.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return rows, total

    def mark_notification_read(
        self,
        db: Session,
        *,
        team_id: int,
        recipient_user_id: int,
        public_id: str,
    ) -> bool:
        notif = (
            db.query(DiscussionNotification)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == recipient_user_id,
                DiscussionNotification.public_id == public_id,
            )
            .first()
        )
        if notif is None:
            return False
        if not notif.is_read:
            notif.is_read = True
            notif.read_at = business_now()
            db.flush()
        return True

    def mark_thread_notifications_read(
        self,
        db: Session,
        *,
        team_id: int,
        recipient_user_id: int,
        root_discussion_id: int,
    ) -> int:
        now = business_now()
        updated = (
            db.query(DiscussionNotification)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == recipient_user_id,
                DiscussionNotification.root_discussion_id == root_discussion_id,
                DiscussionNotification.is_read.is_(False),
            )
            .update(
                {
                    DiscussionNotification.is_read: True,
                    DiscussionNotification.read_at: now,
                },
                synchronize_session=False,
            )
        )
        db.flush()
        return int(updated or 0)

    def mark_activity_notifications_read(
        self,
        db: Session,
        *,
        team_id: int,
        recipient_user_id: int,
        source_activity_id: int,
    ) -> int:
        """Mark both direct ACTIVITY_MENTION and ACTIVITY_COMMENT notifications on an activity handled."""
        now = business_now()
        comment_ids = [
            int(row[0])
            for row in db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.source_activity_id == source_activity_id,
            )
            .all()
        ]
        conditions = [DiscussionNotification.source_activity_id == source_activity_id]
        if comment_ids:
            conditions.append(DiscussionNotification.discussion_id.in_(comment_ids))
            conditions.append(DiscussionNotification.root_discussion_id.in_(comment_ids))
        updated = (
            db.query(DiscussionNotification)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == recipient_user_id,
                DiscussionNotification.is_read.is_(False),
                or_(*conditions),
            )
            .update(
                {
                    DiscussionNotification.is_read: True,
                    DiscussionNotification.read_at: now,
                },
                synchronize_session=False,
            )
        )
        db.flush()
        return int(updated or 0)

    def user_has_activity_entitlement(
        self,
        db: Session,
        *,
        team_id: int,
        source_activity_id: int,
        user_id: int,
    ) -> bool:
        comment_ids = [
            int(row[0])
            for row in db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.source_activity_id == source_activity_id,
            )
            .all()
        ]
        conditions = [DiscussionNotification.source_activity_id == source_activity_id]
        if comment_ids:
            conditions.append(DiscussionNotification.discussion_id.in_(comment_ids))
            conditions.append(DiscussionNotification.root_discussion_id.in_(comment_ids))
        has_notif = (
            db.query(DiscussionNotification.id)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == user_id,
                or_(*conditions),
            )
            .first()
        )
        if has_notif is not None:
            return True
        authored = (
            db.query(InternalDiscussion.id)
            .filter(
                InternalDiscussion.team_id == team_id,
                InternalDiscussion.source_activity_id == source_activity_id,
                InternalDiscussion.author_id == user_id,
            )
            .first()
        )
        return authored is not None

    def mark_all_notifications_read(
        self,
        db: Session,
        *,
        team_id: int,
        recipient_user_id: int,
    ) -> int:
        now = business_now()
        updated = (
            db.query(DiscussionNotification)
            .filter(
                DiscussionNotification.team_id == team_id,
                DiscussionNotification.recipient_user_id == recipient_user_id,
                DiscussionNotification.is_read.is_(False),
            )
            .update(
                {
                    DiscussionNotification.is_read: True,
                    DiscussionNotification.read_at: now,
                },
                synchronize_session=False,
            )
        )
        db.flush()
        return int(updated or 0)


internal_discussion_crud = InternalDiscussionCRUD()
