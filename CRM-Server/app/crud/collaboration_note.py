"""Team-scoped CRUD with atomic optimistic-lock updates for collaboration notes (CRM-325)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import update

from app.models.collaboration_note import CollaborationNote, CollaborationNoteScopeType
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session


class CollaborationNoteCRUD:
    """Data access layer for `crm_collaboration_notes`; every query enforces `team_id`."""

    def get_by_scope(
        self,
        db: Session,
        *,
        team_id: int,
        scope_type: str,
        scope_id: int,
    ) -> CollaborationNote | None:
        return (
            db.query(CollaborationNote)
            .filter(
                CollaborationNote.team_id == team_id,
                CollaborationNote.scope_type == scope_type,
                CollaborationNote.scope_id == scope_id,
            )
            .first()
        )

    def list_deal_notes_by_customer(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
    ) -> list[CollaborationNote]:
        return (
            db.query(CollaborationNote)
            .filter(
                CollaborationNote.team_id == team_id,
                CollaborationNote.customer_id == customer_id,
                CollaborationNote.scope_type == CollaborationNoteScopeType.DEAL_JOURNEY,
            )
            .order_by(CollaborationNote.updated_time.desc(), CollaborationNote.id.desc())
            .all()
        )

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        scope_type: str,
        scope_id: int,
        customer_id: int,
        deal_journey_id: int | None,
        title: str,
        content: str,
        user_id: int,
        now: datetime | None = None,
    ) -> CollaborationNote:
        timestamp = now or business_now()
        note = CollaborationNote(
            public_id=generate_public_id("cnt"),
            team_id=team_id,
            scope_type=scope_type,
            scope_id=scope_id,
            customer_id=customer_id,
            deal_journey_id=deal_journey_id,
            title=title,
            content=content,
            version=1,
            created_by_id=user_id,
            updated_by_id=user_id,
            created_time=timestamp,
            updated_time=timestamp,
        )
        db.add(note)
        db.flush()
        return note

    def update_if_version_matches(
        self,
        db: Session,
        *,
        note_id: int,
        team_id: int,
        expected_version: int,
        title: str,
        content: str,
        user_id: int,
        now: datetime | None = None,
    ) -> bool:
        """Atomically update note only when `version == expected_version`; returns True if updated."""
        timestamp = now or business_now()
        stmt = (
            update(CollaborationNote)
            .where(
                CollaborationNote.id == note_id,
                CollaborationNote.team_id == team_id,
                CollaborationNote.version == expected_version,
            )
            .values(
                title=title,
                content=content,
                version=CollaborationNote.version + 1,
                updated_by_id=user_id,
                updated_time=timestamp,
            )
        )
        result = db.execute(stmt)
        db.flush()
        return int(getattr(result, "rowcount", 0) or 0) == 1


collaboration_note_crud = CollaborationNoteCRUD()
