"""Per-member assistant preferences (CRM-294).

A preference only shapes wording and pre-answers registered ambiguity cards. It never widens what the
assistant may read, replaces a registered metric rule or skips a confirmation.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from app.models.assistant_settings import AssistantUserPreference
from app.schemas.assistant_settings import (
    AmbiguityCandidateView,
    AmbiguityTermView,
    AssistantPreferenceUpdate,
    AssistantPreferenceView,
    PreferenceMeaningView,
)
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.schemas.assistant_settings import FeedbackSharing
    from app.services.agent.bi.ambiguity_registry import AmbiguityCandidate

logger = logging.getLogger(__name__)

UNREGISTERED_MEANING_MESSAGE = "这个说法或含义没有登记"


def registered_meaning(key: str, value: str) -> AmbiguityCandidate | None:
    """The registered candidate a (term, meaning) pair still names; None once the registry retires it."""
    entry = AMBIGUITY_REGISTRY.get(key)
    if entry is None:
        return None
    return next((candidate for candidate in entry.candidates if candidate.value == value), None)


def view(row: AssistantUserPreference | None) -> AssistantPreferenceView:
    """The stored preference, keeping only the meanings the registry still answers; defaults when nothing is saved."""
    if row is None:
        return AssistantPreferenceView(
            role_text="", answer_style_text="", default_meanings=[], feedback_sharing="ask", updated_at=None
        )
    meanings: list[PreferenceMeaningView] = []
    for item in row.default_meanings:
        if not isinstance(item, dict):
            continue
        key, value = str(item.get("ambiguity_key", "")), str(item.get("value", ""))
        candidate = registered_meaning(key, value)
        if candidate is not None:
            meanings.append(
                PreferenceMeaningView(
                    ambiguity_key=key, value=value, term=AMBIGUITY_REGISTRY[key].term, label=candidate.label
                )
            )
    return AssistantPreferenceView(
        role_text=row.role_text,
        answer_style_text=row.answer_style_text,
        default_meanings=meanings,
        feedback_sharing=cast("FeedbackSharing", row.feedback_sharing),
        updated_at=row.last_modified_time.isoformat(),
    )


def get_view(db: Session, *, team_id: int, user_id: int) -> AssistantPreferenceView:
    return view(db.query(AssistantUserPreference).filter_by(team_id=team_id, user_id=user_id).one_or_none())


def save(db: Session, *, team_id: int, user_id: int, update: AssistantPreferenceUpdate) -> AssistantPreferenceView:
    """Replace the member's whole preference; an unregistered default meaning is refused, never stored."""
    if any(registered_meaning(item.ambiguity_key, item.value) is None for item in update.default_meanings):
        raise ValueError(UNREGISTERED_MEANING_MESSAGE)
    row = db.query(AssistantUserPreference).filter_by(team_id=team_id, user_id=user_id).one_or_none()
    if row is None:
        row = AssistantUserPreference(team_id=team_id, user_id=user_id)
        db.add(row)
    row.role_text = update.role_text
    row.answer_style_text = update.answer_style_text
    row.default_meanings = [item.model_dump() for item in update.default_meanings]
    row.feedback_sharing = update.feedback_sharing
    db.commit()
    db.refresh(row)
    logger.info(
        "assistant_preference_saved team=%s user=%s default_meanings=%s sharing=%s",
        team_id,
        user_id,
        len(update.default_meanings),
        update.feedback_sharing,
    )
    return view(row)


def list_terms(db: Session) -> list[AmbiguityTermView]:
    """Terms a preference may set a default for: those with executable candidates, in registry order."""
    del db  # The registry is static; the session keeps the signature uniform with the other settings reads.
    return [
        AmbiguityTermView(
            key=entry.key,
            term=entry.term,
            candidates=[
                AmbiguityCandidateView(value=candidate.value, label=candidate.label, definition=candidate.definition)
                for candidate in entry.candidates
            ],
        )
        for entry in AMBIGUITY_REGISTRY.values()
        if entry.candidates
    ]


__all__ = ["UNREGISTERED_MEANING_MESSAGE", "get_view", "list_terms", "registered_meaning", "save", "view"]
