"""A member's saved questions (CRM-294): text the member reuses, never a new action type."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import func

from app.core.config import get_settings
from app.models.assistant_settings import AssistantSavedQuestion
from app.schemas.assistant_settings import SavedQuestionView

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def _view(row: AssistantSavedQuestion) -> SavedQuestionView:
    return SavedQuestionView(
        public_id=row.public_id, title=row.title, content=row.content, last_modified_time=row.last_modified_time
    )


def _owned(db: Session, *, team_id: int, user_id: int, public_id: str) -> AssistantSavedQuestion:
    row = (
        db.query(AssistantSavedQuestion)
        .filter_by(team_id=team_id, user_id=user_id, public_id=public_id)
        .one_or_none()
    )
    if row is None:
        raise LookupError("这条问法不存在")
    return row


def list_own(db: Session, *, team_id: int, user_id: int) -> list[SavedQuestionView]:
    rows = (
        db.query(AssistantSavedQuestion)
        .filter(AssistantSavedQuestion.team_id == team_id, AssistantSavedQuestion.user_id == user_id)
        # DATETIME has one-second resolution on MySQL, so the id breaks ties between saves in the same second.
        .order_by(AssistantSavedQuestion.last_modified_time.desc(), AssistantSavedQuestion.id.desc())
        .all()
    )
    return [_view(row) for row in rows]


def create(
    db: Session, *, team_id: int, user_id: int, title: str, content: str, client_request_id: str
) -> SavedQuestionView:
    """Save one question; the same request key replays the saved row instead of adding another."""
    replayed = (
        db.query(AssistantSavedQuestion)
        .filter_by(team_id=team_id, user_id=user_id, client_request_id=client_request_id)
        .one_or_none()
    )
    if replayed is not None:
        return _view(replayed)
    limit = int(get_settings().ASSISTANT_SAVED_QUESTIONS_MAX)
    count = (
        db.query(func.count(AssistantSavedQuestion.id))
        .filter(AssistantSavedQuestion.team_id == team_id, AssistantSavedQuestion.user_id == user_id)
        .scalar()
    )
    if int(count or 0) >= limit:
        raise ValueError(f"我的问法最多保存 {limit} 条")
    row = AssistantSavedQuestion(
        team_id=team_id, user_id=user_id, client_request_id=client_request_id, title=title, content=content
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _view(row)


def update(
    db: Session, *, team_id: int, user_id: int, public_id: str, title: str, content: str
) -> SavedQuestionView:
    row = _owned(db, team_id=team_id, user_id=user_id, public_id=public_id)
    row.title = title
    row.content = content
    db.commit()
    db.refresh(row)
    return _view(row)


def delete(db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
    row = _owned(db, team_id=team_id, user_id=user_id, public_id=public_id)
    db.delete(row)
    db.commit()


__all__ = ["create", "delete", "list_own", "update"]
