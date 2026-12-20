"""Read-only trace of one conversation entry: every step, tool call and model call of that turn (CRM-295)."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

from app.services.assistant.loop.contracts import LoopTraceStep  # noqa: TC001 -- Pydantic runtime model.

LoopOutcome: TypeAlias = Literal[
    "answer",
    "ask",
    "cannot_answer",
    "nominate_write",
    # Readable for rows stored before CRM-296; no new result carries it.
    "handoff_write",
    "answer_wait",
    "stopped",
    "budget_exhausted",
    "error",
]
LoopOutcomeReason: TypeAlias = Literal[
    "out_of_scope",
    "not_in_crm",
    "unsupported_combination",
    "not_found",
    "permission_denied",
]
LOOP_OUTCOMES: frozenset[str] = frozenset(
    {
        "answer",
        "ask",
        "cannot_answer",
        "nominate_write",
        "handoff_write",
        "answer_wait",
        "stopped",
        "budget_exhausted",
        "error",
    }
)
LOOP_OUTCOME_REASONS: frozenset[str] = frozenset(
    {"out_of_scope", "not_in_crm", "unsupported_combination", "not_found", "permission_denied"}
)


class TraceAttempt(BaseModel):
    """A finished earlier attempt of the same entry (same-entry retry); oldest first."""

    model_config = ConfigDict(extra="forbid")

    outcome: LoopOutcome | None
    elapsed_ms: int
    steps: list[LoopTraceStep]


class EntryTrace(BaseModel):
    # ``model_calls`` names the model's calls, not a pydantic model prefix.
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    entry_id: str
    outcome: LoopOutcome | None
    outcome_reason: LoopOutcomeReason | None
    created_time: str
    elapsed_ms: int
    # 1 plus the earlier attempts kept on the entry (at most three), not the lifetime retry count.
    attempts: int
    # Stored records that did not parse and were left out: whole steps, and calls that were not records.
    invalid_steps: int
    # Every model call stays on the step it nominated (`steps[].model_calls`); nothing is flattened or duplicated.
    steps: list[LoopTraceStep]
    previous: list[TraceAttempt]


__all__ = [
    "LOOP_OUTCOMES",
    "LOOP_OUTCOME_REASONS",
    "EntryTrace",
    "LoopOutcome",
    "LoopOutcomeReason",
    "TraceAttempt",
]
