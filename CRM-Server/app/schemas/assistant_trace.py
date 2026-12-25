"""Read-only trace of one conversation entry: every step, tool call and model call of that turn (CRM-295)."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

from app.services.assistant.loop.contracts import (  # noqa: TC001 -- Pydantic runtime model.
    LoopTraceCallStatus,
    LoopTraceModelCall,
    LoopTraceStepStatus,
)
from app.services.assistant.tagging import TagSet  # noqa: TC001 -- Pydantic runtime model.
from app.services.write_policy import NominationRejection  # noqa: TC001 -- Pydantic runtime model.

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


class EntryTraceToolCall(BaseModel):
    """Single-entry trace call wire shape (unchanged for strict frontend compatibility; tags live in export)."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    call_index: int = 0
    attempt: int = 1
    arguments_summary: str = ""
    source: str = ""
    conditions: list[str] = []
    verify_route: str | None = None
    status: LoopTraceCallStatus = "RUNNING"
    elapsed_ms: int = 0
    hits: int | None = None
    empty: bool = False
    clipped: bool = False
    scope_clipped: bool = False
    scope_clip_reason: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class EntryTraceStep(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    step: int
    title: str
    status: LoopTraceStepStatus = "COMPLETED"
    description: str | None = None
    elapsed_ms: int = 0
    model_ms: int = 0
    tool_ms: int = 0
    rejected: bool = False
    rejection_code: NominationRejection | None = None
    calls: list[EntryTraceToolCall] = []
    model_calls: list[LoopTraceModelCall] = []


class TraceAttempt(BaseModel):
    """A finished earlier attempt of the same entry (same-entry retry); oldest first."""

    model_config = ConfigDict(extra="forbid")

    outcome: LoopOutcome | None
    elapsed_ms: int
    steps: list[EntryTraceStep]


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
    steps: list[EntryTraceStep]
    previous: list[TraceAttempt]


class TraceExportCall(BaseModel):
    """Whitelist-only tool call record for admin export (no arguments_summary, source, conditions or text)."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    status: LoopTraceCallStatus
    elapsed_ms: int
    hits: int | None
    empty: bool
    clipped: bool
    scope_clipped: bool
    error_code: str | None
    retry_count: int
    tags: TagSet | None = None


class TraceExportStep(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    step: int
    title: str
    status: LoopTraceStepStatus
    elapsed_ms: int
    model_ms: int
    tool_ms: int
    rejected: bool
    rejection_code: NominationRejection | None
    calls: list[TraceExportCall]


class TraceExportEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_id: str
    created_time: str
    outcome: LoopOutcome | None
    outcome_reason: LoopOutcomeReason | None
    attempts: int
    elapsed_ms: int
    invalid_steps: int
    steps: list[TraceExportStep]


class TracesExportResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[TraceExportEntry]
    next_cursor: str | None
    invalid_steps_dropped: int


__all__ = [
    "LOOP_OUTCOMES",
    "LOOP_OUTCOME_REASONS",
    "EntryTrace",
    "EntryTraceStep",
    "EntryTraceToolCall",
    "LoopOutcome",
    "LoopOutcomeReason",
    "TraceAttempt",
    "TraceExportCall",
    "TraceExportEntry",
    "TraceExportStep",
    "TracesExportResponse",
]
