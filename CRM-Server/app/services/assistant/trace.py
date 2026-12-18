"""Build the「这一轮的记录」view from what the entry stored; nothing here queries tools or the model."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from app.schemas.assistant_trace import (
    LOOP_OUTCOME_REASONS,
    LOOP_OUTCOMES,
    EntryTrace,
    LoopOutcome,
    LoopOutcomeReason,
    TraceAttempt,
    TraceModelCall,
)
from app.services.assistant.loop.trace import read_stored_trace

if TYPE_CHECKING:
    from app.models.assistant_conversation import AssistantConversationEntry


def build_entry_trace(entry: AssistantConversationEntry) -> EntryTrace:
    """The stored trace, validated record by record; a record that does not parse is dropped and counted."""

    command = entry.command_json if isinstance(entry.command_json, dict) else {}
    steps, invalid = read_stored_trace(command.get("loop_trace"))
    outcome = command.get("loop_outcome")
    kind = outcome.get("kind") if isinstance(outcome, dict) else None
    reason = outcome.get("reason") if isinstance(outcome, dict) else None
    stored_history = command.get("loop_trace_history")
    previous: list[TraceAttempt] = []
    for item in stored_history if isinstance(stored_history, list) else []:
        if not isinstance(item, dict):
            invalid += 1
            continue
        past, dropped = read_stored_trace(item.get("steps"))
        invalid += dropped
        raw_outcome = item.get("outcome")
        previous.append(
            TraceAttempt(
                outcome=_outcome(raw_outcome.get("kind") if isinstance(raw_outcome, dict) else None),
                elapsed_ms=sum(step.elapsed_ms for step in past),
                steps=past,
            )
        )
    return EntryTrace(
        entry_id=entry.public_id,
        outcome=_outcome(kind),
        outcome_reason=_reason(reason),
        created_time=entry.created_time.isoformat(),
        elapsed_ms=sum(step.elapsed_ms for step in steps),
        attempts=1 + len(previous),
        invalid_steps=invalid,
        steps=steps,
        model_calls=[
            TraceModelCall(
                step=step.step,
                stage=call.stage,
                model=call.model,
                duration_ms=call.duration_ms,
                result=call.result,
                code=call.code,
            )
            for step in steps
            for call in step.model_calls
        ],
        previous=previous,
    )


def _outcome(kind: object) -> LoopOutcome | None:
    # A value outside the closed set is old or unknown data; it is reported as unknown, never guessed.
    return cast("LoopOutcome", kind) if isinstance(kind, str) and kind in LOOP_OUTCOMES else None


def _reason(reason: object) -> LoopOutcomeReason | None:
    return cast("LoopOutcomeReason", reason) if isinstance(reason, str) and reason in LOOP_OUTCOME_REASONS else None


__all__ = ["build_entry_trace"]
