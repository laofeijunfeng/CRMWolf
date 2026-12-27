"""Shared pieces for faking the model steps of the write flow in tests."""

from __future__ import annotations

from datetime import datetime

from app.services.assistant.action_evidence import SourceSegment
from app.services.assistant.contracts import TaskDraft
from app.services.assistant.llm_contracts import ActivityReading, KindDecision, TimeSlotReading
from app.services.assistant.time_reading import attach_reading_evidence

__all__ = ["as_reading", "dated_follow_up", "reading", "slot"]


def slot(raw_text: str, action_text: str = "", owner_text: str = "", **fields: object) -> TimeSlotReading:
    """One read time: the phrase the model quoted, the thing it dates and the calendar parts it states."""

    return TimeSlotReading(raw_text=raw_text, action_text=action_text, owner_text=owner_text, **fields)


def reading(kind: str = "FOLLOW_UP", confidence: float = 0.9, **times: object) -> ActivityReading:
    """A reading of kind ``kind`` with the given times (``communication_time``, ``next_follow_time``,
    ``customer_commitment_time``); times that are not given were not in the sentence."""

    return ActivityReading(kind=kind, confidence=confidence, **times)


def as_reading(decision: KindDecision) -> ActivityReading:
    """A reading that carries the kind decision and no time at all.

    Tests that care about times give their fake a ``reading`` attribute instead; this is the reading of a
    sentence that says when nothing about when anything happened.
    """

    return ActivityReading(
        kind=decision.kind,
        reason=decision.reason,
        confidence=decision.confidence,
        evidence_quote=decision.evidence_quote,
        channels=list(decision.channels),
        noise_spans=list(decision.noise_spans),
    )


def dated_follow_up(
    draft: TaskDraft,
    text: str,
    *,
    phrase: str,
    action_text: str,
    anchor: datetime,
    **fields: object,
) -> None:
    """Give a hand-built draft the one record and the one read sales time the intake would have stored."""

    if not draft.source_records:
        draft.source_records.append(SourceSegment(segment_id="seg_prepared", recorded_at=anchor, text=text))
    attach_reading_evidence(
        draft, reading(next_follow_time=slot(phrase, action_text, **fields)), source_text=text
    )
