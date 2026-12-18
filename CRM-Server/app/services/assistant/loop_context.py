"""Loaders that put preferences and conventions into the loop's user-prompt data (CRM-294).

Everything here is data for the model's JSON payload. None of it is an instruction the server obeys:
permissions, metric rules and confirmations are decided by the server as before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.models.assistant_settings import AssistantTeamConvention, AssistantUserPreference
from app.services.assistant.loop.contracts import LoopTeamConventions, LoopUserPreferences
from app.services.assistant.preferences import registered_meaning

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def build_loop_user_preferences(db: Session, *, team_id: int, user_id: int) -> LoopUserPreferences:
    row = db.query(AssistantUserPreference).filter_by(team_id=team_id, user_id=user_id).one_or_none()
    if row is None:
        return LoopUserPreferences()
    meanings: dict[str, str] = {}
    for item in row.default_meanings:
        if not isinstance(item, dict):
            continue
        key, value = str(item.get("ambiguity_key", "")), str(item.get("value", ""))
        # A pair the registry no longer answers is dropped so the loop asks instead of assuming.
        if registered_meaning(key, value) is not None:
            meanings[key] = value
    return LoopUserPreferences(
        role_text=row.role_text, answer_style_text=row.answer_style_text, default_meanings=meanings
    )


def build_loop_team_conventions(db: Session, *, team_id: int) -> LoopTeamConventions:
    """Guidance travels in full, knowledge as titles only: its body is fetched through lookup_knowledge."""
    rows = (
        db.query(AssistantTeamConvention)
        .filter(
            AssistantTeamConvention.team_id == team_id,
            AssistantTeamConvention.enabled.is_(True),
            AssistantTeamConvention.published_body.isnot(None),
        )
        .order_by(AssistantTeamConvention.id)
        .all()
    )
    return LoopTeamConventions(
        guidance=[{"title": row.title, "text": str(row.published_body)} for row in rows if row.kind == "guidance"],
        knowledge=[row.title for row in rows if row.kind == "knowledge"],
    )


def published_knowledge_body(db: Session, *, team_id: int, title: str) -> str | None:
    """Body of this team's published, enabled knowledge with exactly this title; None when there is none."""
    body = (
        db.query(AssistantTeamConvention.published_body)
        .filter(
            AssistantTeamConvention.team_id == team_id,
            AssistantTeamConvention.kind == "knowledge",
            AssistantTeamConvention.enabled.is_(True),
            AssistantTeamConvention.published_body.isnot(None),
            AssistantTeamConvention.title == title,
        )
        .order_by(AssistantTeamConvention.id)
        .limit(1)
        .scalar()
    )
    return None if body is None else str(body)


__all__ = ["build_loop_team_conventions", "build_loop_user_preferences", "published_knowledge_body"]
