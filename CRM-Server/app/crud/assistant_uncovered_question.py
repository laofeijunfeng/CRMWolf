"""Persistence of uncovered-question records (CRM-295). Nothing here commits: the caller owns the transaction."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from app.models.assistant_uncovered_question import AssistantUncoveredQuestion

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session


def insert_if_absent(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    conversation_id: int,
    entry_public_id: str,
    reason: str,
    detail: str,
) -> bool:
    """Record the entry unless the team already recorded it; True only when a row was inserted.

    The row is flushed, not committed. When a concurrent completion of the same entry wins the unique key first,
    this is the same "already recorded" answer, not a failure of the caller's transaction. Any other integrity
    error is not that race and propagates.
    """
    if _entry_record(db, team_id=team_id, entry_public_id=entry_public_id) is not None:
        return False
    row = AssistantUncoveredQuestion(
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        entry_public_id=entry_public_id,
        reason=reason,
        detail=detail,
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError:
        if _entry_record(db, team_id=team_id, entry_public_id=entry_public_id) is None:
            raise
        return False
    return True


def _entry_record(db: Session, *, team_id: int, entry_public_id: str) -> AssistantUncoveredQuestion | None:
    return (
        db.query(AssistantUncoveredQuestion)
        .filter_by(team_id=team_id, entry_public_id=entry_public_id)
        .one_or_none()
    )


def team_rows_since(db: Session, *, team_id: int, since: datetime) -> list[AssistantUncoveredQuestion]:
    """Every record of the team created at ``since`` or later, oldest first."""
    return (
        db.query(AssistantUncoveredQuestion)
        .filter(
            AssistantUncoveredQuestion.team_id == team_id,
            AssistantUncoveredQuestion.created_time >= since,
        )
        .order_by(AssistantUncoveredQuestion.created_time.asc(), AssistantUncoveredQuestion.id.asc())
        .all()
    )


__all__ = ["insert_if_absent", "team_rows_since"]
