"""CRUD operations for confirmed AI-assisted CRM write idempotency keys."""
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from app.models.ai_write_idempotency import AgentIdempotencyKey

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.schemas.ai_write_idempotency import (
        AgentIdempotencyKeyCreate,
        AgentIdempotencyKeyUpdate,
    )


class AgentIdempotencyKeyCRUD:
    def get_by_action_key(
        self,
        db: Session,
        team_id: int,
        user_id: int,
        action_key: str,
    ) -> AgentIdempotencyKey | None:
        return (
            db.query(AgentIdempotencyKey)
            .filter(
                AgentIdempotencyKey.team_id == team_id,
                AgentIdempotencyKey.user_id == user_id,
                AgentIdempotencyKey.action_key == action_key,
            )
            .first()
        )

    def create(
        self,
        db: Session,
        obj_in: AgentIdempotencyKeyCreate,
        *,
        commit: bool = True,
    ) -> AgentIdempotencyKey:
        db_obj = AgentIdempotencyKey(**obj_in.model_dump())
        db.add(db_obj)
        if commit:
            db.commit()
            db.refresh(db_obj)
        else:
            db.flush()
        return db_obj

    def ensure(
        self,
        db: Session,
        obj_in: AgentIdempotencyKeyCreate,
        *,
        commit: bool = True,
    ) -> tuple[AgentIdempotencyKey, bool]:
        db_obj = self.get_by_action_key(db, obj_in.team_id, obj_in.user_id, obj_in.action_key)
        if db_obj:
            return db_obj, False

        candidate = AgentIdempotencyKey(**obj_in.model_dump())
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
        except IntegrityError:
            db_obj = self.get_by_action_key(db, obj_in.team_id, obj_in.user_id, obj_in.action_key)
            if db_obj is None:
                raise
            return db_obj, False
        if commit:
            db.commit()
            db.refresh(candidate)
        return candidate, True

    def get_or_create(
        self,
        db: Session,
        obj_in: AgentIdempotencyKeyCreate,
        *,
        commit: bool = True,
    ) -> AgentIdempotencyKey:
        db_obj, _ = self.ensure(db, obj_in, commit=commit)
        return db_obj

    def update(
        self,
        db: Session,
        db_obj: AgentIdempotencyKey,
        obj_in: AgentIdempotencyKeyUpdate,
        *,
        commit: bool = True,
    ) -> AgentIdempotencyKey:
        update_data = obj_in.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_obj, field, value)
        if commit:
            db.commit()
            db.refresh(db_obj)
        else:
            db.flush()
        return db_obj


agent_idempotency_key_crud = AgentIdempotencyKeyCRUD()
