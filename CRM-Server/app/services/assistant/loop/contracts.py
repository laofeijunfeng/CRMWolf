# ruff: noqa: TC001 -- Pydantic resolves these contract imports at runtime.
"""Structured nominations and internal results for the CRM-293 query loop.

Every model is closed and strict: the model cannot add a tool, widen a scope, or invent an entity.
"""

from __future__ import annotations

from typing import Annotated, Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from app.services.agent.data.contracts import (
    AggregateQuery,
    ContentSearchQuery,
    RecordQuery,
    RuleQuery,
    ThresholdCandidate,
    ThresholdCandidatesQuery,
    TimelineQuery,
)
from app.services.agent.query.schemas import QueryContractModel
from app.services.agent.ui.schemas import AgentUIAction, AgentUIBlock
from app.services.assistant.contracts import TaskWaiting
from app.services.assistant.reply_cards import ReplyCategory

LoopAction: TypeAlias = Literal[
    "call_tools",
    "today_focus",
    "answer",
    "ask",
    "cannot_answer",
    "handoff_write",
    "answer_wait",
]


class QueryRecordsCall(QueryContractModel):
    tool: Literal["query_records"]
    query: RecordQuery


class AggregateCall(QueryContractModel):
    tool: Literal["aggregate"]
    query: AggregateQuery


class GetTimelineCall(QueryContractModel):
    tool: Literal["get_timeline"]
    query: TimelineQuery


class SearchContentCall(QueryContractModel):
    tool: Literal["search_content"]
    query: ContentSearchQuery


class GetRulesCall(QueryContractModel):
    tool: Literal["get_rules"]
    query: RuleQuery


class SuggestThresholdsCall(QueryContractModel):
    tool: Literal["suggest_thresholds"]
    query: ThresholdCandidatesQuery


LoopToolCall: TypeAlias = Annotated[
    QueryRecordsCall | AggregateCall | GetTimelineCall | SearchContentCall | GetRulesCall | SuggestThresholdsCall,
    Field(discriminator="tool"),
]


class CallToolsNomination(QueryContractModel):
    action: Literal["call_tools"]
    calls: list[LoopToolCall] = Field(min_length=1, max_length=4)


class TodayFocusCall(QueryContractModel):
    action: Literal["today_focus"]


class LoopAnswer(QueryContractModel):
    action: Literal["answer"]
    # Qualitative conclusion only. Numbers and entity links are validated/issued server-side.
    text: str = Field(min_length=1, max_length=4_000)


class ThresholdAsk(QueryContractModel):
    action: Literal["ask"]
    kind: Literal["threshold"]
    # A valid aggregate template without a threshold; the server freezes it and adds the selected bound.
    query: AggregateQuery
    threshold_field: str = Field(min_length=1, max_length=64)
    prompt: str | None = Field(default=None, max_length=500)


class RegisteredAmbiguityAsk(QueryContractModel):
    action: Literal["ask"]
    kind: Literal["registered_ambiguity"]
    ambiguity_key: str = Field(min_length=1, max_length=64)
    phrase: str | None = Field(default=None, max_length=200)


LoopAsk: TypeAlias = Annotated[ThresholdAsk | RegisteredAmbiguityAsk, Field(discriminator="kind")]


class AlternativeQuestion(QueryContractModel):
    label: str = Field(min_length=1, max_length=200)
    # Optional: the model may name an answerable replacement. The server validates it when present.
    call: LoopToolCall | None = None


class AskNomination(QueryContractModel):
    action: Literal["ask"]
    ask: LoopAsk


class CannotAnswer(QueryContractModel):
    action: Literal["cannot_answer"]
    reason: Literal[
        "out_of_scope",
        "not_in_crm",
        "unsupported_combination",
        "not_found",
        "permission_denied",
    ]
    missing: str = Field(default="", max_length=1_000)
    alternatives: list[AlternativeQuestion] = Field(default_factory=list, max_length=3)


class HandoffWriteCall(QueryContractModel):
    action: Literal["handoff_write"]
    # Empty means the existing write intake decides; a named capability must be registered.
    capability: str | None = Field(default=None, max_length=64)


class AnswerWaitCall(QueryContractModel):
    action: Literal["answer_wait"]
    target_wait_id: str = Field(min_length=1, max_length=64)
    answer_kind: Literal["field_value", "supplement", "correction", "confirm"]
    field: str | None = Field(default=None, max_length=64)
    value: str | None = Field(default=None, max_length=2_000)
    quote: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def correction_needs_quote(self) -> Self:
        if self.answer_kind == "correction" and not (self.quote or "").strip():
            raise ValueError("correction requires a verbatim quote")
        return self


LoopNomination: TypeAlias = Annotated[
    CallToolsNomination
    | TodayFocusCall
    | LoopAnswer
    | AskNomination
    | CannotAnswer
    | HandoffWriteCall
    | AnswerWaitCall,
    Field(discriminator="action"),
]

ReanswerMode: TypeAlias = Literal["again", "detailed", "brief"]




class LoopNominationFlat(QueryContractModel):
    """Flat wire shape: one object, optional action-specific fields; much smaller JSON schema."""

    action: LoopAction
    calls: list[LoopToolCall] = Field(default_factory=list, max_length=4)
    text: str | None = Field(default=None, max_length=4_000)
    ask_kind: Literal["threshold", "registered_ambiguity"] | None = None
    query: AggregateQuery | None = None
    threshold_field: str | None = Field(default=None, max_length=64)
    ambiguity_key: str | None = Field(default=None, max_length=64)
    prompt: str | None = Field(default=None, max_length=500)
    reason: Literal[
        "out_of_scope",
        "not_in_crm",
        "unsupported_combination",
        "not_found",
        "permission_denied",
    ] | None = None
    missing: str = Field(default="", max_length=1_000)
    alternatives: list[str] = Field(default_factory=list, max_length=3)
    capability: str | None = Field(default=None, max_length=64)
    target_wait_id: str | None = Field(default=None, max_length=64)
    answer_kind: Literal["field_value", "supplement", "correction", "confirm"] | None = None
    field: str | None = Field(default=None, max_length=64)
    value: str | None = Field(default=None, max_length=2_000)
    quote: str | None = Field(default=None, max_length=2_000)

    @model_validator(mode="after")
    def action_payload(self) -> Self:
        if self.action == "call_tools" and not self.calls:
            raise ValueError("call_tools requires calls")
        if self.action == "answer" and not (self.text or "").strip():
            raise ValueError("answer requires text")
        if self.action == "ask" and self.ask_kind is None:
            raise ValueError("ask requires ask_kind")
        if self.action == "ask" and self.ask_kind == "threshold" and self.query is None:
            raise ValueError("threshold ask requires query")
        if self.action == "cannot_answer" and self.reason is None:
            raise ValueError("cannot_answer requires reason")
        if self.action == "answer_wait" and not (self.target_wait_id or "").strip():
            raise ValueError("answer_wait requires target_wait_id")
        if self.answer_kind == "correction" and not (self.quote or "").strip():
            raise ValueError("correction requires a verbatim quote")
        return self


def nomination_from_flat(flat: LoopNominationFlat) -> LoopNomination:
    if flat.action == "call_tools":
        return CallToolsNomination(action="call_tools", calls=flat.calls)
    if flat.action == "today_focus":
        return TodayFocusCall(action="today_focus")
    if flat.action == "answer":
        return LoopAnswer(action="answer", text=flat.text or "")
    if flat.action == "ask":
        if flat.ask_kind == "threshold":
            assert flat.query is not None
            return AskNomination(
                action="ask",
                ask=ThresholdAsk(
                    action="ask",
                    kind="threshold",
                    query=flat.query,
                    threshold_field=flat.threshold_field or "",
                    prompt=flat.prompt,
                ),
            )
        return AskNomination(
            action="ask",
            ask=RegisteredAmbiguityAsk(
                action="ask",
                kind="registered_ambiguity",
                ambiguity_key=flat.ambiguity_key or "",
                phrase=flat.prompt,
            ),
        )
    if flat.action == "cannot_answer":
        return CannotAnswer(
            action="cannot_answer",
            reason=flat.reason or "not_in_crm",
            missing=flat.missing,
            alternatives=[AlternativeQuestion(label=label) for label in flat.alternatives],
        )
    if flat.action == "handoff_write":
        return HandoffWriteCall(action="handoff_write", capability=flat.capability)
    return AnswerWaitCall(
        action="answer_wait",
        target_wait_id=flat.target_wait_id or "",
        answer_kind=flat.answer_kind or "supplement",
        field=flat.field,
        value=flat.value,
        quote=flat.quote,
    )


class LoopNominationRoot(RootModel[LoopNominationFlat]):
    """Root wrapper so ``ainvoke_structured`` gets a concrete response model."""



class LoopTraceToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool: str
    arguments_summary: str = ""
    status: Literal["RUNNING", "COMPLETED", "FAILED", "REJECTED", "CANCELLED"] = "RUNNING"
    elapsed_ms: int = 0
    hits: int | None = None
    clipped: bool = False
    error_code: str | None = None
    error_message: str | None = None


class LoopTraceStep(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    step: int
    title: str
    status: Literal["PENDING", "RUNNING", "COMPLETED", "WAITING", "FAILED", "CANCELLED", "SKIPPED"] = "COMPLETED"
    description: str | None = None
    model_ms: int = 0
    tool_ms: int = 0
    rejected: bool = False
    calls: list[LoopTraceToolCall] = Field(default_factory=list)
    model_calls: list[dict[str, object]] = Field(default_factory=list)


class LoopResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "answer",
        "ask",
        "cannot_answer",
        "handoff_write",
        "answer_wait",
        "stopped",
        "budget_exhausted",
        "error",
    ]
    text: str = ""
    blocks: list[AgentUIBlock] = Field(default_factory=list)
    # Serialized ProcessStepSnapshot dicts; the API turns these into ProcessBlock frames.
    process_steps: list[dict[str, object]] = Field(default_factory=list)
    trace: list[LoopTraceStep] = Field(default_factory=list)
    suggested_actions: list[AgentUIAction] = Field(default_factory=list)
    # New protocol affordances live here and are projected only by the new projection path.
    loop_actions: dict[str, object] = Field(default_factory=dict)
    links: list[dict[str, object]] = Field(default_factory=list)
    reply_category: ReplyCategory | None = None
    read_only: bool = False
    error_code: str | None = None
    # A server-issued threshold clarification (serialized IssuedLoopClarification).
    clarification: dict[str, object] | None = None
    # A write handoff is executed by ConversationService using the existing write intake.
    handoff: dict[str, object] | None = None
    # A wait answer is executed by ConversationService using the existing task submit boundary.
    wait_answer: dict[str, object] | None = None


class WaitContext(BaseModel):
    """The only wait data the model sees; never a mutable task draft."""

    model_config = ConfigDict(extra="forbid")

    task_public_id: str
    task_kind: str
    waiting: TaskWaiting
    customer_name: str | None = None


class IssuedLoopClarification(QueryContractModel):
    """Server-issued threshold card; selection is deterministic and never re-asks."""

    submit_action_id: str = Field(min_length=1, max_length=128)
    prompt: str = Field(min_length=1, max_length=2_000)
    query_template: AggregateQuery
    threshold_field: str = Field(min_length=1, max_length=64)
    options: list[ThresholdCandidate] = Field(min_length=2, max_length=5)
    expires_at: str = Field(min_length=1, max_length=64)
    consumed_at: str | None = None
    selected_value: str | None = None
    conversation_id: int
    team_id: int
    user_id: int


__all__ = [
    "AggregateCall",
    "AlternativeQuestion",
    "AnswerWaitCall",
    "AskNomination",
    "CallToolsNomination",
    "CannotAnswer",
    "GetRulesCall",
    "IssuedLoopClarification",
    "LoopAction",
    "LoopAnswer",
    "LoopAsk",
    "LoopNomination",
    "LoopNominationFlat",
    "LoopNominationRoot",
    "LoopResult",
    "LoopToolCall",
    "LoopTraceStep",
    "LoopTraceToolCall",
    "QueryRecordsCall",
    "ReanswerMode",
    "RegisteredAmbiguityAsk",
    "SearchContentCall",
    "SuggestThresholdsCall",
    "ThresholdAsk",
    "TodayFocusCall",
    "WaitContext",
    "nomination_from_flat",
]
