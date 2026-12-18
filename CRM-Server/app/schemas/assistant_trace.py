"""Read-only trace of one conversation entry: every step, tool call and model call of that turn (CRM-295)."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

from app.services.assistant.loop.contracts import LoopTraceStep  # noqa: TC001 -- Pydantic runtime model.

LoopOutcome: TypeAlias = Literal[
    "answer",
    "ask",
    "cannot_answer",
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


class TraceModelCall(BaseModel):
    """One nomination call with the step it nominated; no prompt, no output, no reasoning."""

    model_config = ConfigDict(extra="forbid")

    step: int
    stage: str
    model: str
    duration_ms: int
    result: Literal["success", "error"]
    code: str | None = None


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
    attempts: int
    invalid_steps: int
    steps: list[LoopTraceStep]
    # Flattened from the steps for the「模型调用」section; each record names its step.
    model_calls: list[TraceModelCall]
    previous: list[TraceAttempt]


__all__ = [
    "LOOP_OUTCOMES",
    "LOOP_OUTCOME_REASONS",
    "EntryTrace",
    "LoopOutcome",
    "LoopOutcomeReason",
    "TraceAttempt",
    "TraceModelCall",
]
