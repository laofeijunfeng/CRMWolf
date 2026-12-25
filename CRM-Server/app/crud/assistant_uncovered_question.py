"""Persistence of uncovered-question records (CRM-295, CRM-307). Nothing here commits: caller owns transactions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.models.assistant_uncovered_question import UNCOVERED_OPEN, AssistantUncoveredQuestion

if TYPE_CHECKING:
    from collections.abc import Iterable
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
    tags_json: dict[str, list[str]] | None = None,
) -> bool:
    """Record the entry unless the team already recorded it; True only when a row was inserted."""
    if _entry_record(db, team_id=team_id, entry_public_id=entry_public_id) is not None:
        return False
    row = AssistantUncoveredQuestion(
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        entry_public_id=entry_public_id,
        reason=reason,
        detail=detail,
        tags_json=tags_json,
        status=UNCOVERED_OPEN,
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


def team_rows_since(
    db: Session,
    *,
    team_id: int,
    since: datetime,
    status: str | None = None,
) -> list[AssistantUncoveredQuestion]:
    """Every record of the team created at ``since`` or later, oldest first."""
    query = db.query(AssistantUncoveredQuestion).filter(
        AssistantUncoveredQuestion.team_id == team_id,
        AssistantUncoveredQuestion.created_time >= since,
    )
    if status is not None:
        query = query.filter(AssistantUncoveredQuestion.status == status)
    return query.order_by(AssistantUncoveredQuestion.created_time.asc(), AssistantUncoveredQuestion.id.asc()).all()


def list_team_rows(
    db: Session,
    *,
    team_id: int,
    status: str | None = None,
    reason: str | None = None,
) -> list[AssistantUncoveredQuestion]:
    """Team records newest first; tag filtering happens in the service layer for SQLite/MySQL parity."""
    query = db.query(AssistantUncoveredQuestion).filter(AssistantUncoveredQuestion.team_id == team_id)
    if status is not None:
        query = query.filter(AssistantUncoveredQuestion.status == status)
    if reason is not None:
        query = query.filter(AssistantUncoveredQuestion.reason == reason)
    return query.order_by(AssistantUncoveredQuestion.created_time.desc(), AssistantUncoveredQuestion.id.desc()).all()


def get_team_row(db: Session, *, team_id: int, question_id: int) -> AssistantUncoveredQuestion | None:
    return (
        db.query(AssistantUncoveredQuestion)
        .filter_by(team_id=team_id, id=question_id)
        .one_or_none()
    )


def transition_row(
    db: Session,
    *,
    team_id: int,
    question_id: int,
    allowed_from: Iterable[str],
    status: str,
    handler_user_id: int,
    updated_time: datetime,
    resolution_kind: str | None = None,
    resolution_ref: str | None = None,
    resolution_case: str | None = None,
    resolution_note: str | None = None,
    resolved_time: datetime | None = None,
) -> bool:
    """Conditional status update; returns False when the row does not exist or raced out of ``allowed_from``."""
    values: dict[str, object] = {
        "status": status,
        "handler_user_id": handler_user_id,
        "updated_time": updated_time,
        "resolution_note": resolution_note,
    }
    if resolution_kind is not None:
        values["resolution_kind"] = resolution_kind
    if resolution_ref is not None:
        values["resolution_ref"] = resolution_ref
    if resolution_case is not None:
        values["resolution_case"] = resolution_case
    if resolved_time is not None:
        values["resolved_time"] = resolved_time

    result = db.execute(
        update(AssistantUncoveredQuestion)
        .where(
            AssistantUncoveredQuestion.id == question_id,
            AssistantUncoveredQuestion.team_id == team_id,
            AssistantUncoveredQuestion.status.in_(tuple(allowed_from)),
        )
        .values(**values)
        .execution_options(synchronize_session="fetch")
    )
    return int(getattr(result, "rowcount", 0) or 0) == 1


__all__ = [
    "get_team_row",
    "insert_if_absent",
    "list_team_rows",
    "team_rows_since",
    "transition_row",
]
