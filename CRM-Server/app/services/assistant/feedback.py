"""Rating of a read-only assistant answer (CRM-294).

Only the member's own finished read-only answer can be rated. Sharing follows the member's preference:
``always`` shares, ``ask`` shares only with consent on this rating, ``never`` never shares.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app.crud.assistant_conversation import owned_entry
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_settings import AssistantEntryFeedback, AssistantUserPreference
from app.schemas.assistant_settings import FeedbackResponse

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.schemas.assistant_settings import FeedbackRating

logger = logging.getLogger(__name__)


def _rated_entry(
    db: Session, *, team_id: int, user_id: int, conversation_id: str, entry_id: str
) -> AssistantConversationEntry:
    # The entry is looked up through its conversation, so ownership of both is checked, never guessed.
    conversation = (
        db.query(AssistantConversation)
        .filter_by(team_id=team_id, user_id=user_id, public_id=conversation_id)
        .filter(AssistantConversation.deleted_time.is_(None))
        .one_or_none()
    )
    if conversation is None:
        raise LookupError("会话不存在")
    entry = owned_entry(db, conversation, entry_id)
    loop_actions = entry.command_json.get("loop_actions") if entry is not None else None
    if entry is None or entry.state != "READY" or not isinstance(loop_actions, dict):
        raise LookupError("这条回答不能评价")
    if loop_actions.get("read_only") is not True:
        raise LookupError("只有只读回答可以评价")
    return entry


def _shares(db: Session, *, team_id: int, user_id: int, share_consent: bool) -> bool:
    preference = db.query(AssistantUserPreference).filter_by(team_id=team_id, user_id=user_id).one_or_none()
    sharing = preference.feedback_sharing if preference is not None else "ask"
    if sharing == "always":
        return True
    if sharing == "never":
        return False
    # Anything unsaved or unknown behaves like ``ask``: nothing is shared without explicit consent.
    return share_consent


def record(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    conversation_id: str,
    entry_id: str,
    rating: FeedbackRating,
    share_consent: bool,
) -> FeedbackResponse:
    """Upsert the member's rating of one answer; ``shared`` is decided here, never by the client."""
    _rated_entry(db, team_id=team_id, user_id=user_id, conversation_id=conversation_id, entry_id=entry_id)
    shared = _shares(db, team_id=team_id, user_id=user_id, share_consent=share_consent)
    row = (
        db.query(AssistantEntryFeedback)
        .filter_by(team_id=team_id, user_id=user_id, entry_public_id=entry_id)
        .one_or_none()
    )
    if row is None:
        row = AssistantEntryFeedback(team_id=team_id, user_id=user_id, entry_public_id=entry_id)
        db.add(row)
    row.rating = rating
    row.shared = shared
    db.commit()
    db.refresh(row)
    logger.info(
        "assistant_feedback_recorded team=%s user=%s entry=%s rating=%s shared=%s",
        team_id,
        user_id,
        entry_id,
        rating,
        shared,
    )
    return FeedbackResponse(rating=rating, shared=shared)


__all__ = ["record"]
