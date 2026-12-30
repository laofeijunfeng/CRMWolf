"""Source records of a draft and the stored evidence of its sales next step.

The evidence of the next step is the sales time the reading resolved (``time_reading``), projected here into the
shape the write and the follow-up task proposal read and checked against the stored bundle and the immutable
source. Nothing in this module reads a sentence.
"""

from __future__ import annotations

import logging
from datetime import datetime  # noqa: TC003
from hashlib import sha256
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.utils import time as business_time

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.services.assistant.contracts import TaskDraft
    from app.services.assistant.llm_contracts import ModelDraftAction

logger = logging.getLogger(__name__)
PARSER_VERSION: Literal["assistant-date-v2"] = "assistant-date-v2"


class SourceSegment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    segment_id: str
    turn_id: str | None = None
    recorded_at: datetime
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    text: str


class ActionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    revision: int = Field(ge=1)
    state: Literal["ACTIVE", "SUPERSEDED", "EXPLICITLY_NONE"] = "ACTIVE"
    superseded_by: str | None = None
    action: str
    owner: str
    due_date: str | None = None
    segment_id: str | None = None
    evidence_quote: str = ""
    quote_start: int | None = None
    quote_end: int | None = None
    due_at_text: str | None = None
    anchor_at: datetime | None = None
    timezone: Literal["Asia/Shanghai"] = "Asia/Shanghai"
    parser_version: Literal["assistant-date-v2"] = PARSER_VERSION
    granularity: Literal["DATE", "DATETIME", "UNKNOWN"] = "UNKNOWN"
    resolution_status: Literal["RESOLVED", "AMBIGUOUS", "UNRESOLVED", "EXPLICITLY_NONE"] = "UNRESOLVED"
    due_at: datetime | None = None


def append_source(db: Session, task: AssistantTask, draft: TaskDraft, text: str) -> bool:
    """Accept each durable input once; identical text in another turn is a new event."""

    text = text.strip()
    if not text:
        return False
    turn_id = None
    anchor = business_time.business_now()
    if task.active_turn_id is not None:
        from app.models.assistant_turn import AssistantTurn

        turn = db.get(AssistantTurn, task.active_turn_id)
        if turn is None or (turn.task_id, turn.team_id, turn.user_id) != (task.id, task.team_id, task.user_id):
            raise ValueError("source turn does not belong to task")
        turn_kind = turn.input_json.get("kind")
        turn_text = str(turn.input_json.get("text") or "").strip()
        accepted_intent_goal = (
            turn_kind == "submit_field"
            and turn.input_json.get("choice") == "activity"
            and not turn_text
            and text == (task.goal or "").strip()
        )
        if not accepted_intent_goal and (turn_kind not in {"text", "submit_field"} or turn_text != text):
            raise ValueError("source text is not the accepted turn input")
        turn_id = turn.public_id
        anchor = (task.created_time or turn.created_time) if accepted_intent_goal else turn.created_time
    if any(record.turn_id == turn_id and record.text == text for record in draft.source_records):
        return False
    if turn_id is not None or text not in draft.source_segments:
        draft.source_segments.append(text)
    digest = sha256(f"{task.public_id}:{turn_id}:{len(draft.source_records)}:{text}".encode()).hexdigest()[:20]
    draft.source_records.append(
        SourceSegment(segment_id=f"seg_{digest}", turn_id=turn_id, recorded_at=anchor, text=text)
    )
    return True


def typed_actions(draft: TaskDraft, actions: list[ModelDraftAction]) -> list[ActionEvidence]:
    """The owner's own dated acts among the actions the model read, as stored evidence.

    The model states each act's owner, its quote and a typed due date; the server checks the date's shape and
    that the quote is in one source record. An action with no date, or one that is not the owner's own, is no
    evidence for a follow-up task.
    """

    from app.services.assistant.time_reading import typed_time

    dated: list[ActionEvidence] = []
    for action in actions:
        if action.owner_role != "SALES" or action.action_status != "PLANNED" or not action.due.strip():
            continue
        typed = typed_time(action.due)
        if typed is None:
            logger.warning(
                "assistant action skipped (Scheme A): non-ISO due date (len=%d)",
                len(action.due.strip()),
            )
            continue
        record = next((item for item in draft.source_records if item.segment_id == _segment_of(draft, action)), None)
        if record is None or action.evidence_quote not in record.text:
            logger.warning(
                "assistant action skipped (Scheme A): quote not contained in single source segment (quote_len=%d)",
                len(action.evidence_quote),
            )
            continue
        at, granularity = typed
        dated.append(
            ActionEvidence(
                action_id=_action_identity(record.segment_id, action),
                revision=1,
                owner=action.owner_text.strip() or "我",
                action=action.action_text.strip(),
                due_date=action.due.strip(),
                segment_id=record.segment_id,
                evidence_quote=action.evidence_quote,
                quote_start=action.quote_start,
                quote_end=action.quote_end,
                due_at_text=action.due.strip(),
                anchor_at=record.recorded_at,
                granularity=granularity,
                resolution_status="RESOLVED",
                due_at=at,
            )
        )
    return dated


def _segment_of(draft: TaskDraft, action: ModelDraftAction) -> str | None:
    """The source record an action's bound quote lies in (quotes are bound on the whole source text)."""

    if action.quote_start is None or action.quote_end is None:
        return None
    offset = 0
    for record in draft.source_records:
        if offset <= action.quote_start and action.quote_end <= offset + len(record.text):
            return record.segment_id
        offset += len(record.text) + 1
    return None


def _action_identity(segment_id: str, action: ModelDraftAction) -> str:
    return "act_" + sha256(
        f"{segment_id}:{action.owner_role}:{action.action_text.strip()}:{action.quote_start}:{action.quote_end}".encode()
    ).hexdigest()[:16]


def reconcile_action_evidence(
    draft: TaskDraft, kind: str, actions: list[ModelDraftAction] | None = None
) -> None:
    """Keep the stored next-step evidence in step with the draft, the read acts and the resolved sales time."""
    del kind
    actions = actions or []
    history = [ActionEvidence.model_validate(item) for item in draft.content_json.get("action_evidence", [])]
    if draft.next_action.status == "EXPLICITLY_NONE":
        for item in history:
            if item.state == "ACTIVE":
                item.state, item.resolution_status, item.due_at = "EXPLICITLY_NONE", "EXPLICITLY_NONE", None
        draft.content_json["action_items"] = []
        from app.services.assistant.temporal_evidence import retire_sales_follow_up

        # With no next step there is no next-step evidence, whatever the bundle still resolves.
        retire_sales_follow_up(draft)
        draft.content_json["action_evidence"] = [item.model_dump(mode="json") for item in history]
        draft.content_json["source_records"] = [record.model_dump(mode="json") for record in draft.source_records]
        return
    draft.content_json["next_action"] = draft.next_action.value or ""
    draft.content_json["next_follow_time_text"] = draft.next_follow_time.value or ""
    from app.services.assistant.temporal_evidence import sales_evidence_overlay

    overlay = sales_evidence_overlay(draft)
    current: list[ActionEvidence] = []
    if overlay is not None:
        current.append(ActionEvidence.model_validate(overlay))
    for item in typed_actions(draft, actions):
        # The resolved sales time is the next step's evidence; an act that is the same step is not counted twice.
        if overlay is not None and (item.action == overlay["action"] or item.due_at == overlay["due_at"]):
            continue
        current.append(item)
    kept: list[ActionEvidence] = []
    for item in history:
        fresh = next((entry for entry in current if entry.action_id == item.action_id), None)
        if item.state == "ACTIVE" and (fresh is None or not _same_step(item, fresh)):
            item.state = "SUPERSEDED"
        kept.append(item)
    for entry in current:
        if any(
            item.state == "ACTIVE" and item.action_id == entry.action_id and _same_step(item, entry)
            for item in kept
        ):
            continue
        revision = 1 + max((item.revision for item in kept if item.action_id == entry.action_id), default=0)
        for item in kept:
            if item.action_id == entry.action_id and item.state == "SUPERSEDED" and item.superseded_by is None:
                item.superseded_by = f"{entry.action_id}:{revision}"
        kept.append(entry.model_copy(update={"revision": revision}))
    draft.content_json["action_evidence"] = [item.model_dump(mode="json") for item in kept]
    draft.content_json["source_records"] = [record.model_dump(mode="json") for record in draft.source_records]


def _same_step(left: ActionEvidence, right: ActionEvidence) -> bool:
    """Whether two evidence entries describe the same step with the same date and the same quoted words."""

    return (left.action, left.owner, left.due_at, left.evidence_quote) == (
        right.action,
        right.owner,
        right.due_at,
        right.evidence_quote,
    )


def validate_action_evidence(
    content: dict[str, object], action_id: str, *, source_content: str
) -> ActionEvidence | None:
    """The stored next-step evidence of ``action_id``, when it still matches the bundle and the source."""
    try:
        if content.get("next_action_absence_reason"):
            return None
        records = [SourceSegment.model_validate(record) for record in content.get("source_records", [])]
        active = [
            ActionEvidence.model_validate(item)
            for item in content.get("action_evidence", [])
            if isinstance(item, dict) and item.get("action_id") == action_id and item.get("state") == "ACTIVE"
        ]
        if len(active) != 1 or active[0].due_at is None or active[0].resolution_status != "RESOLVED":
            return None
        evidence = active[0]
        typed = _typed_due(evidence.due_at_text) if evidence.due_at_text else None
        if typed is not None and typed == (evidence.due_at, evidence.granularity):
            sources = [record for record in records if record.segment_id == evidence.segment_id]
            # An act the model read with a typed date: its quote must be in its record and in the stored source.
            if len(sources) != 1 or evidence.evidence_quote not in sources[0].text:
                return None
            return evidence if evidence.evidence_quote in source_content else None
        return _matches_bundle(evidence, content, records=records, source_content=source_content)
    except (ValidationError, ValueError, TypeError, KeyError):
        return None


def _typed_due(text: str) -> tuple[datetime | None, str] | None:
    from app.services.assistant.time_reading import typed_time

    return typed_time(text)


def _matches_bundle(
    evidence: ActionEvidence, content: dict[str, object], *, records: list[SourceSegment], source_content: str
) -> ActionEvidence | None:
    bundle = content.get("temporal_evidence")
    if not isinstance(bundle, dict):
        return None
    mentions, actions = bundle.get("mentions"), bundle.get("actions")
    if not isinstance(mentions, list) or not isinstance(actions, list):
        return None
    mention = next(
        (
            item
            for item in mentions
            if isinstance(item, dict)
            and item.get("state") == "ACTIVE"
            and item.get("raw_text") == evidence.due_at_text
            and item.get("resolution_status") == "RESOLVED"
            and item.get("resolved_at") == (evidence.due_at.isoformat() if evidence.due_at else None)
            and item.get("role") == "SALES_FOLLOW_UP"
        ),
        None,
    )
    action = next(
        (
            item
            for item in actions
            if isinstance(item, dict)
            and item.get("state") == "ACTIVE"
            and item.get("action_id") == evidence.action_id
            and item.get("action_text") == evidence.action
            and item.get("owner_role") == "SALES"
        ),
        None,
    )
    sources = [record for record in records if record.segment_id == evidence.segment_id]
    if mention is None or action is None or len(sources) != 1 or evidence.evidence_quote not in sources[0].text:
        return None
    if evidence.evidence_quote not in source_content:
        return None
    return evidence
