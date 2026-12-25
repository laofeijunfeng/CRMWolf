# ruff: noqa: TC001 -- Pydantic resolves these contract imports at runtime.
# ruff: noqa: RUF002, RUF003 -- Chinese docstrings and comments use native punctuation.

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
from app.services.write_policy import NominationRejection, PageKey

LoopAction: TypeAlias = Literal[
    "call_tools",
    "today_focus",
    "answer",
    "ask",
    "cannot_answer",
    "nominate_write",
    "answer_wait",
]

# Unopened writes: the model may only name a page the write policy lists; copy and link come from the same table.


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


class LookupKnowledgeCall(QueryContractModel):
    """Read one published team knowledge doc by its exact title; read-only and team-scoped."""

    tool: Literal["lookup_knowledge"]
    title: str = Field(min_length=1, max_length=100)


LoopToolCall: TypeAlias = Annotated[
    QueryRecordsCall
    | AggregateCall
    | GetTimelineCall
    | SearchContentCall
    | GetRulesCall
    | SuggestThresholdsCall
    | LookupKnowledgeCall,
    Field(discriminator="tool"),
]


class CallToolsNomination(QueryContractModel):
    action: Literal["call_tools"]
    calls: list[LoopToolCall] = Field(min_length=1, max_length=4)


class TodayFocusCall(QueryContractModel):
    action: Literal["today_focus"]


class AnswerSuggestion(BaseModel):
    """A question the user may ask next; ``write`` only marks that it is expected to start a write."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=60)
    write: bool = False


class LoopAnswer(QueryContractModel):
    action: Literal["answer"]
    # Qualitative conclusion only. Numbers and entity links are validated/issued server-side.
    text: str = Field(min_length=1, max_length=4_000)
    # Follow-up questions shown above the input; the server issues them as ask_question actions.
    suggestions: list[AnswerSuggestion] = Field(default_factory=list, max_length=3)
    # 先查再写：同一条回答里提名一个写入能力；服务端还要看到至少一次成功的只读调用才受理。
    capability: str | None = Field(default=None, max_length=64)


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


_ALTERNATIVE_LABEL_LIMIT = 200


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
    # 没开放的写入指向对应页面（封闭枚举）；文案与链接由服务端映射。
    page: PageKey | None = None


class NominateWriteCall(QueryContractModel):
    """写入提名：只报哪一类写入；服务端裁决后开任务、出确认卡，不带字段值、评分或对象引用。"""

    action: Literal["nominate_write"]
    capability: str = Field(min_length=1, max_length=64)


class LoopCorrection(QueryContractModel):
    """修正待确认草稿的一项：字段、新值、以及原话里连续的引文。"""

    field: str = Field(min_length=1, max_length=64)
    value: str | None = Field(default=None, max_length=2_000)
    quote: str = Field(min_length=1, max_length=2_000)

    @model_validator(mode="after")
    def quote_is_not_blank(self) -> Self:
        if not self.quote.strip():
            raise ValueError("correction requires a verbatim quote")
        return self


class AnswerWaitCall(QueryContractModel):
    action: Literal["answer_wait"]
    target_wait_id: str = Field(min_length=1, max_length=64)
    answer_kind: Literal["field_value", "supplement", "correction", "confirm"]
    field: str | None = Field(default=None, max_length=64)
    value: str | None = Field(default=None, max_length=2_000)
    quote: str | None = Field(default=None, max_length=2_000)
    # 一句话改多项：1 到 6 项，每项都带原话引文；旧的单字段 field/value/quote 继续可用。
    corrections: list[LoopCorrection] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def correction_needs_quote(self) -> Self:
        if self.answer_kind == "correction":
            single = bool((self.quote or "").strip())
            if not single and not self.corrections:
                raise ValueError("correction requires a verbatim quote")
            if single and not self.field:
                raise ValueError("correction requires a field")
            if self.corrections and single:
                raise ValueError("correction takes either corrections or field/value/quote")
            if any(not item.field.strip() for item in self.corrections):
                raise ValueError("correction requires a field")
        return self


LoopNomination: TypeAlias = Annotated[
    CallToolsNomination
    | TodayFocusCall
    | LoopAnswer
    | AskNomination
    | CannotAnswer
    | NominateWriteCall
    | AnswerWaitCall,
    Field(discriminator="action"),
]

ReanswerMode: TypeAlias = Literal["again", "detailed", "brief"]


class LoopRecordContext(QueryContractModel):
    """A record the user attached to this question; the server has already checked it is visible to them."""

    kind: Literal["customer", "opportunity", "contract"]
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)


class LoopUserPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_text: str = ""
    answer_style_text: str = ""
    # ambiguity_key -> registered candidate value. Resolved by the server, never handed to the model.
    default_meanings: dict[str, str] = Field(default_factory=dict)


class LoopTeamConventions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    guidance: list[dict[str, str]] = Field(default_factory=list)
    knowledge: list[str] = Field(default_factory=list)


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
    page: PageKey | None = None
    target_wait_id: str | None = Field(default=None, max_length=64)
    answer_kind: Literal["field_value", "supplement", "correction", "confirm"] | None = None
    field: str | None = Field(default=None, max_length=64)
    value: str | None = Field(default=None, max_length=2_000)
    quote: str | None = Field(default=None, max_length=2_000)
    corrections: list[LoopCorrection] = Field(default_factory=list, max_length=6)
    suggestions: list[AnswerSuggestion] = Field(default_factory=list, max_length=3)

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
        if self.action == "ask" and self.ask_kind == "threshold" and not (self.threshold_field or "").strip():
            raise ValueError("threshold ask requires threshold_field")
        if (
            self.action == "ask"
            and self.ask_kind == "registered_ambiguity"
            and not (self.ambiguity_key or "").strip()
        ):
            raise ValueError("registered_ambiguity requires ambiguity_key")
        if self.action == "cannot_answer" and self.reason is None:
            raise ValueError("cannot_answer requires reason")
        if self.action == "nominate_write" and not (self.capability or "").strip():
            raise ValueError("nominate_write requires capability")
        if self.action == "answer_wait" and not (self.target_wait_id or "").strip():
            raise ValueError("answer_wait requires target_wait_id")
        if self.answer_kind == "correction":
            single = bool((self.quote or "").strip())
            if not single and not self.corrections:
                raise ValueError("correction requires a verbatim quote")
            if self.corrections and single:
                raise ValueError("correction takes either corrections or field/value/quote")
        return self


def nomination_from_flat(flat: LoopNominationFlat) -> LoopNomination:
    if flat.action == "call_tools":
        return CallToolsNomination(action="call_tools", calls=flat.calls)
    if flat.action == "today_focus":
        return TodayFocusCall(action="today_focus")
    if flat.action == "answer":
        return LoopAnswer(
            action="answer", text=flat.text or "", suggestions=flat.suggestions, capability=flat.capability
        )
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
                # The card's wording comes from the registry; the model's phrase is only a fallback, kept short.
                phrase=(flat.prompt or "")[:200],
            ),
        )
    if flat.action == "cannot_answer":
        return CannotAnswer(
            action="cannot_answer",
            reason=flat.reason or "not_in_crm",
            missing=flat.missing,
            # The wire shape limits only the count; a blank or over-long alternative is dropped or cut here.
            alternatives=[
                AlternativeQuestion(label=label[: _ALTERNATIVE_LABEL_LIMIT])
                for label in flat.alternatives
                if label.strip()
            ],
            page=flat.page,
        )
    if flat.action == "nominate_write":
        return NominateWriteCall(action="nominate_write", capability=(flat.capability or "").strip())
    return AnswerWaitCall(
        action="answer_wait",
        target_wait_id=flat.target_wait_id or "",
        answer_kind=flat.answer_kind or "supplement",
        field=flat.field,
        value=flat.value,
        quote=flat.quote,
        corrections=flat.corrections,
    )


class LoopNominationRoot(RootModel[LoopNominationFlat]):
    """Root wrapper so ``ainvoke_structured`` gets a concrete response model."""


LoopTraceCallStatus: TypeAlias = Literal["RUNNING", "COMPLETED", "FAILED", "REJECTED", "CANCELLED"]
LoopTraceStepStatus: TypeAlias = Literal["PENDING", "RUNNING", "COMPLETED", "WAITING", "FAILED", "CANCELLED", "SKIPPED"]


class LoopTraceModelCall(BaseModel):
    """One nomination call: stage, model, wall time and result. No prompt, no output, no reasoning."""

    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    stage: str
    model: str = ""
    duration_ms: int = 0
    result: Literal["success", "error"]
    code: str | None = Field(default=None, max_length=64)


class LoopTraceToolCall(BaseModel):
    """What one executed call was and what it returned, in counts and words only: never result rows."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    # Position of the call inside its step's nomination; a retry repeats the index with attempt=2.
    call_index: int = 0
    attempt: int = 1
    arguments_summary: str = ""
    # Server-authored description of the call: where the data came from and what it was narrowed to.
    source: str = ""
    conditions: list[Annotated[str, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=8)
    verify_route: str | None = Field(default=None, max_length=128)
    status: LoopTraceCallStatus = "RUNNING"
    elapsed_ms: int = 0
    hits: int | None = None
    empty: bool = False
    # Legacy name: the result was truncated because it was too large. Permission clipping is scope_clipped.
    clipped: bool = False
    scope_clipped: bool = False
    scope_clip_reason: str | None = Field(default=None, max_length=500)
    error_code: str | None = Field(default=None, max_length=64)
    # User-facing sentence; raw exception text never reaches this field.
    error_message: str | None = Field(default=None, max_length=300)
    # Optional CRM-305 tag snapshot (CRM-307); older stored records omit it and stay readable.
    tags: dict[str, list[str]] | None = None


class LoopTraceStep(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())

    step: int
    title: str
    status: LoopTraceStepStatus = "COMPLETED"
    description: str | None = Field(default=None, max_length=2000)
    # Wall clock of the whole step: the nomination call plus the tool execution below.
    elapsed_ms: int = 0
    model_ms: int = 0
    tool_ms: int = 0
    rejected: bool = False
    # Why the server rejected the nomination on this step (CRM-306); None for every other step.
    rejection_code: NominationRejection | None = None
    calls: list[LoopTraceToolCall] = Field(default_factory=list)
    model_calls: list[LoopTraceModelCall] = Field(default_factory=list)


class LoopResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal[
        "answer",
        "ask",
        "cannot_answer",
        "nominate_write",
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
    # 写入提名（kind=nominate_write 或带能力的 answer）：服务端据此开任务、出确认卡，不直接写。
    write_nomination: dict[str, object] | None = None
    # A wait answer is executed by ConversationService using the existing task submit boundary.
    wait_answer: dict[str, object] | None = None
    # The follow-up questions issued as ask_question actions in suggested_actions.
    suggestions: list[AnswerSuggestion] = Field(default_factory=list)
    # Why the loop ended the way it did: the cannot_answer reason, with the model's own words on what is missing.
    outcome_reason: str | None = None
    outcome_detail: str = ""
    # The page an unopened write points to when the model named one (cannot_answer.page).
    page_target: str | None = None


# All five cannot_answer reasons are recorded into the uncovered-questions workflow (CRM-307).
UNCOVERED_REASONS: tuple[str, ...] = (
    "not_in_crm",
    "unsupported_combination",
    "permission_denied",
    "not_found",
    "out_of_scope",
)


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
    "UNCOVERED_REASONS",
    "AggregateCall",
    "AlternativeQuestion",
    "AnswerSuggestion",
    "AnswerWaitCall",
    "AskNomination",
    "CallToolsNomination",
    "CannotAnswer",
    "GetRulesCall",
    "IssuedLoopClarification",
    "LookupKnowledgeCall",
    "LoopAction",
    "LoopAnswer",
    "LoopAsk",
    "LoopCorrection",
    "LoopNomination",
    "LoopNominationFlat",
    "LoopNominationRoot",
    "LoopRecordContext",
    "LoopResult",
    "LoopTeamConventions",
    "LoopToolCall",
    "LoopTraceCallStatus",
    "LoopTraceModelCall",
    "LoopTraceStep",
    "LoopTraceStepStatus",
    "LoopTraceToolCall",
    "LoopUserPreferences",
    "NominateWriteCall",
    "PageKey",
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
