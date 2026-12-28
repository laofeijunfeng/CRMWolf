# ruff: noqa: TC001 -- Pydantic resolves these contract imports at runtime.

"""Structured nominations and internal results for the CRM-293 query loop.

Every model is closed and strict: the model cannot add a tool, widen a scope, or invent an entity.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator

from app.schemas.dashboard import DashboardQueryResponse, DashboardWidgetConfig
from app.services.agent.bi.relative_period import BIPeriod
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
from app.services.assistant.contracts import EntityKind
from app.services.assistant.reply_cards import ReplyCategory
from app.services.write_policy import NominationRejection, PageKey

LoopAction: TypeAlias = Literal[
    "call_tools",
    "today_focus",
    "answer",
    "ask",
    "cannot_answer",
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



class QueryChartCall(QueryContractModel):
    """Execute a read-only visual chart via DashboardQueryEngine and render a saveable ChartBlock."""

    tool: Literal["query_chart"]
    title: str = Field(min_length=1, max_length=120)
    config: DashboardWidgetConfig


class DashboardChartToolResult(BaseModel):
    """Typed server-owned result returned by the read-only ``query_chart`` loop tool."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    config: DashboardWidgetConfig
    response: DashboardQueryResponse

    @property
    def resource(self) -> str:
        return self.config.object_key

    @property
    def scope_clipped(self) -> bool:
        return bool(self.response.scope_clipped)

    @property
    def scope_clip_reason(self) -> str | None:
        return self.response.scope_clip_reason

class UpsertEntityDraftCall(QueryContractModel):
    """Create or update a pre-confirmation CRM entity draft (never commits directly to CRM)."""

    tool: Literal["upsert_entity_draft"]
    draft_id: str | None = Field(default=None, max_length=64)
    entity_kind: EntityKind
    customer_name: str | None = Field(default=None, max_length=200)
    customer_public_id: str | None = Field(default=None, max_length=64)
    fields: dict[str, str | int | float | bool | None] = Field(default_factory=dict)
    source_text: str | None = Field(default=None, max_length=4000)


class UpsertActivityDraftCall(QueryContractModel):
    """Create, supplement, or edit a pre-confirmation activity/meeting draft (never commits directly to CRM)."""

    tool: Literal["upsert_activity_draft"]
    draft_id: str | None = Field(default=None, max_length=64)
    source_text: str | None = Field(default=None, max_length=100_000)
    customer_name: str | None = Field(default=None, max_length=200)
    customer_public_id: str | None = Field(default=None, max_length=64)
    activity_kind: Literal[
        "FOLLOW_UP",
        "PHONE_FOLLOW_UP",
        "WECHAT_FOLLOW_UP",
        "EMAIL_FOLLOW_UP",
        "VISIT_FOLLOW_UP",
        "OTHER_FOLLOW_UP",
        "ONLINE_MEETING",
        "OFFLINE_MEETING",
    ] | None = None
    communication_time: str | None = Field(default=None, max_length=64)
    participants: str | None = Field(default=None, max_length=500)
    summary: str | None = Field(default=None, max_length=4000)
    next_action: str | None = Field(default=None, max_length=4000)
    next_follow_time: str | None = Field(default=None, max_length=64)
    explicit_no_next_action: bool = False
    quote: str | None = Field(default=None, max_length=2000)
class DiscardDraftCall(QueryContractModel):
    """Cancel an uncommitted draft task without writing anything to CRM."""

    tool: Literal["discard_draft"]
    draft_id: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=200)


class InspectDraftCall(QueryContractModel):
    """Read the full current state, fields, and gaps of an existing draft task."""

    tool: Literal["inspect_draft"]
    draft_id: str = Field(min_length=1, max_length=64)


LoopToolCall: TypeAlias = Annotated[
    QueryRecordsCall
    | AggregateCall
    | GetTimelineCall
    | QueryChartCall
    | SearchContentCall
    | GetRulesCall
    | SuggestThresholdsCall
    | LookupKnowledgeCall
    | UpsertEntityDraftCall
    | UpsertActivityDraftCall
    | DiscardDraftCall
    | InspectDraftCall,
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
    uncovered_items: list[str] = Field(default_factory=list, max_length=5)
class ThresholdAsk(QueryContractModel):
    action: Literal["ask"]
    kind: Literal["threshold"]
    # The aggregate template the card will execute. The server binds the candidate the user picks
    # (``_threshold_ask``); a boundless placeholder was already dropped at the wire shape above.
    query: AggregateQuery
    threshold_field: str = Field(min_length=1, max_length=64)
    prompt: str | None = Field(default=None, max_length=500)


class RegisteredAmbiguityAsk(QueryContractModel):
    action: Literal["ask"]
    kind: Literal["registered_ambiguity"]
    ambiguity_key: str = Field(min_length=1, max_length=64)
    phrase: str | None = Field(default=None, max_length=200)
    period: BIPeriod | None = None
    group_by: list[str] = Field(default_factory=list, max_length=4)
LoopAsk: TypeAlias = Annotated[ThresholdAsk | RegisteredAmbiguityAsk, Field(discriminator="kind")]


_ALTERNATIVE_LABEL_LIMIT = 200


class AlternativeQuestion(QueryContractModel):
    label: str = Field(min_length=1, max_length=200)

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
    alternatives: list[str] = Field(default_factory=list, max_length=3)
    page: PageKey | None = None


LoopNomination: TypeAlias = Annotated[
    CallToolsNomination
    | TodayFocusCall
    | LoopAnswer
    | AskNomination
    | CannotAnswer,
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
    period: BIPeriod | None = None
    group_by: list[str] = Field(default_factory=list, max_length=4)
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
    page: PageKey | None = None
    suggestions: list[AnswerSuggestion] = Field(default_factory=list, max_length=3)
    uncovered_items: list[str] = Field(default_factory=list, max_length=5)
    @model_validator(mode="before")
    @classmethod
    def _boundless_threshold_comes_from_the_server(cls, data: object) -> object:
        # deepseek-v4.1-flash nominates 「大合同金额占比」 with ``query.threshold = {"field": "total_amount"}``,
        # a placeholder with neither bound; ``ThresholdSpec.exactly_one_bound`` would reject the whole
        # nomination. The server binds the candidate the user picks, so the placeholder is dropped here.
        if not isinstance(data, dict):
            return data
        query = data.get("query")
        if not isinstance(query, dict) or not isinstance(query.get("threshold"), dict):
            return data
        threshold = query["threshold"]
        if threshold.get("gte") is None and threshold.get("top_fraction") is None:
            return {**data, "query": {key: value for key, value in query.items() if key != "threshold"}}
        return data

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
        return self


def nomination_from_flat(flat: LoopNominationFlat) -> LoopNomination:
    if flat.action == "call_tools":
        return CallToolsNomination(action="call_tools", calls=flat.calls)
    if flat.action == "today_focus":
        return TodayFocusCall(action="today_focus")
    if flat.action == "answer":
        return LoopAnswer(
            action="answer",
            text=flat.text or "",
            suggestions=flat.suggestions,
            uncovered_items=[item.strip()[:200] for item in flat.uncovered_items if item.strip()],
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
                period=flat.period,
                group_by=[item.strip() for item in flat.group_by if item.strip()],
            ),
        )
    return CannotAnswer(
        action="cannot_answer",
        reason=flat.reason or "not_in_crm",
        missing=flat.missing,
        alternatives=[
            label.strip()[:_ALTERNATIVE_LABEL_LIMIT]
            for label in flat.alternatives
            if label.strip()
        ],
        page=flat.page,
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
    # The follow-up questions issued as ask_question actions in suggested_actions.
    suggestions: list[AnswerSuggestion] = Field(default_factory=list)
    # Why the loop ended the way it did: the cannot_answer reason, with the model's own words on what is missing.
    outcome_reason: str | None = None
    outcome_detail: str = ""
    # The page an unopened write points to when the model named one (cannot_answer.page).
    page_target: str | None = None
    # Last successful structured query frame ({kind, resource, query, question}) for multi-turn refinement.
    query_frame: dict[str, Any] | None = None
    # Draft task created/updated/discarded by a 3.5 draft tool inside this loop turn.
    draft_task_public_id: str | None = None
    draft_discarded: bool = False

# All five cannot_answer reasons are recorded into the uncovered-questions workflow (CRM-307).
UNCOVERED_REASONS: tuple[str, ...] = (
    "not_in_crm",
    "unsupported_combination",
    "permission_denied",
    "not_found",
    "out_of_scope",
)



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
    "AskNomination",
    "CallToolsNomination",
    "CannotAnswer",
    "DiscardDraftCall",
    "GetRulesCall",
    "InspectDraftCall",
    "IssuedLoopClarification",
    "LookupKnowledgeCall",
    "LoopAction",
    "LoopAnswer",
    "LoopAsk",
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
    "PageKey",
    "QueryRecordsCall",
    "ReanswerMode",
    "RegisteredAmbiguityAsk",
    "SearchContentCall",
    "SuggestThresholdsCall",
    "ThresholdAsk",
    "TodayFocusCall",
    "UpsertActivityDraftCall",
    "UpsertEntityDraftCall",
    "nomination_from_flat",
]
