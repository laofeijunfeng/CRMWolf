"""BI Analytics orchestration: planning, AnalysisContext, S5 clarification, S3 attribution, and refinements."""
# ruff: noqa: RUF001 -- Chinese prompts and user-facing copy use native punctuation.

from __future__ import annotations

import json
import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, or_, select

from app.core.deps import view_scope_from_codes
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.services.agent.bi.ambiguity_registry import (
    AMBIGUITY_REGISTRY,
    AmbiguityEntry,
    ambiguity_catalog,
)
from app.services.agent.bi.answer_contract import (
    BIRequest,
    BIRequestTarget,
    _dimension,
    _resolve_dimension,
    _trend_group_cap,
    bind_period,
    describe_request,
    requested_specs,
    same_axes,
    series_demand,
    supports_sort,
    target_specs,
    time_basis,
)
from app.services.agent.bi.attribution_evidence import (
    NO_ACTIVITY_TEXT,
    OVERDUE_RESOURCE,
    ROUTE_STEP,
    SKIPPED_STEP,
    SKIPPED_STEP_DESCRIPTION,
    STEP_TITLES,
    PaymentRateEvidence,
    follow_up_specs,
    latest_activity_text,
    payment_rate_evidence,
)
from app.services.agent.bi.compiler import MAX_BUCKETS, MAX_SERIES, AggregateCompiler, coarsen_grain
from app.services.agent.bi.executor import DEFAULT_QUERY_BUDGET_MS, BIAnalyticsExecutor, run_readonly_statement
from app.services.agent.bi.relative_period import BIPeriod, describe_period
from app.services.agent.bi.scope_guard import apply_theme_scope, resolve_scope
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator
from app.services.agent.query.schemas import (
    AnalyticsComparePeriod,
    CRMAnalyticsResult,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    CRMResource,
    EntityRef,
    QueryError,
)
from app.services.agent.ui.schemas import (
    AnalysisContextBlock,
    AnalysisContextItem,
    DrilldownTemplate,
    InteractionBlock,
    InteractionOption,
    QueryRefinementAction,
    RefinementPatch,
    RefinementPatchOp,
)
from app.services.assistant.failure_contract import ATTEMPT_DEADLINE_SECONDS, attempt_budget_remaining
from app.services.assistant.model_transport import (
    AssistantFailureCode,
    AssistantLLMError,
    AssistantModelTransport,
    team_model_credentials,
    team_output_mode,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.agent.bi.semantic_registry import (
        DerivedMetric,
        DimensionDefinition,
        SemanticRegistry,
        ThemeDefinition,
    )
    from app.services.agent.tools.base import AgentToolContext

logger = logging.getLogger(__name__)

REFINEMENT_TTL_SECONDS = 30 * 60
CLARIFICATION_TTL_SECONDS = 30 * 60
MAX_SUGGESTED_REFINEMENTS = 3
MAX_ATTRIBUTION_CUSTOMERS = 3
MAX_ACTIVITIES_PER_CUSTOMER = 5

_THEME_LABELS: dict[CRMResource, str] = {
    "customer": "客户分析",
    "opportunity": "商机分析",
    "contract": "合同分析",
    "payment": "回款分析",
    "payment_plan": "回款计划分析",
}

_COMPARE_PERIOD_LABELS: dict[AnalyticsComparePeriod, str] = {
    "previous_period": "对比上一周期",
    "mom": "环比上月",
    "qoq": "环比上季",
    "yoy": "对比去年同期",
}

_GRAIN_LABELS: dict[str, str] = {
    "day": "按天",
    "week": "按周",
    "month": "按月",
    "quarter": "按季度",
    "year": "按年",
}

_INTERNAL_ID_RE = re.compile(r"\b(?:eref_[a-zA-Z0-9_]+|cust_[a-zA-Z0-9_]+|opp_[a-zA-Z0-9_]+|cnt_[a-zA-Z0-9_]+)\b")

UnansweredReason = Literal[
    "unregistered_metric", "unclear_condition", "ambiguous_term", "permission_denied", "query_limit",
]
UNANSWERED_REASON_TEXT: dict[UnansweredReason, str] = {
    "unregistered_metric": "没有登记「{item}」这个指标或它的计算规则，所以没有给出数字。",
    "unclear_condition": "「{item}」的条件组合没有可用的登记口径，所以没有给出数字。",
    "ambiguous_term": "「{item}」有几种统计口径，需要你先选一种。",
    "permission_denied": "没有「{item}」的查看权限。",
    "query_limit": "「{item}」超出查询上限，本次没有返回。",
}
MAX_FOLLOW_UPS_PER_ITEM = 3


@dataclass(frozen=True)
class UnansweredItem:
    """One requested item the server could not answer, with its classified reason and way forward."""

    item: str
    reason: UnansweredReason
    actions: tuple[QueryRefinementAction, ...] = ()
    # How many requested metrics this item stands for; the answer status counts metrics, not notices.
    count: int = 1

    @property
    def reason_text(self) -> str:
        # The sentence names the measure; axes stay in the title.
        return UNANSWERED_REASON_TEXT[self.reason].format(item=self.item.split("（", 1)[0])

    @property
    def title(self) -> str:
        return f"没有回答：{self.item}"[:200]


@dataclass(frozen=True)
class AnswerStatus:
    """Server-owned count of what the turn answered; items are requested metrics and named concepts."""

    answered: int
    unanswered: int
    unnamed: int = 0
    waiting: bool = False
    # The server-owned evidence pack answered: the status says data is given, causes are not judged.
    evidence: bool = False

    @property
    def total(self) -> int:
        return self.answered + self.unanswered + self.unnamed


@dataclass(frozen=True)
class _Nomination:
    """A validated model nomination of one registered ambiguous term."""

    entry: AmbiguityEntry
    phrase: str
    locked: bool


class BIContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalysisContextState(BIContractModel):
    """Persistent multi-turn BI analysis context stored per conversation."""

    context_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=200)
    resource: CRMResource
    spec: CRMQuerySpec
    # The aligned supplemental execution of the same turn, when any; history, not consent.
    supplemental_spec: CRMQuerySpec | None = None
    locked_definitions: dict[str, str] = Field(default_factory=dict)
    items: list[AnalysisContextItem] = Field(min_length=1, max_length=12)
    updated_at: str = Field(min_length=1, max_length=64)

    def to_block(self, *, block_id: str = "b_analysis_context_1") -> AnalysisContextBlock:
        return AnalysisContextBlock(
            id=block_id,
            type="analysis_context",
            context_id=self.context_id,
            subject=self.subject,
            items=list(self.items),
        )

    def to_router_summary(self) -> dict[str, object]:
        return {
            "context_id": self.context_id,
            "subject": self.subject,
            "resource": self.resource,
            "locked_definitions": dict(self.locked_definitions),
            "chips": [f"{item.label}: {item.display}" for item in self.items],
        }


class BIClarificationOption(BIContractModel):
    value: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    locked_definition: str = Field(min_length=1, max_length=200)
    query_spec: CRMQuerySpec


class BIClarificationPlan(BIContractModel):
    ambiguity_key: str = Field(min_length=1, max_length=64)
    # Optional and unused: the card hint is server-authored, but models may still emit a title.
    title: str | None = Field(default=None, min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=2000)
    options: list[BIClarificationOption] = Field(min_length=2, max_length=5)


class BIPlannerOutput(BIContractModel):
    mode: Literal["query", "clarify", "attribution"]
    query_spec: CRMQuerySpec | None = None
    clarification: BIClarificationPlan | None = None
    attribution_focus: str | None = Field(default=None, max_length=500)
    # Relative time nominated instead of computed dates; the server binds it to the spec.
    period: BIPeriod | None = None

    @model_validator(mode="after")
    def _validate_mode_payload(self) -> BIPlannerOutput:
        if self.mode == "clarify":
            if self.clarification is None:
                raise ValueError("clarification is required when mode is clarify")
        elif self.query_spec is None:
            raise ValueError(f"query_spec is required when mode is {self.mode}")
        return self


class BIAttributionSummary(BIContractModel):
    summary: str = Field(min_length=1, max_length=2000)


class IssuedRefinementRecord(BIContractModel):
    action_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    base_context: AnalysisContextState | None
    target_spec: CRMQuerySpec
    refinement_patch: RefinementPatch
    expires_at: str = Field(min_length=1, max_length=64)
    consumed_at: str | None = None
    conversation_id: int
    team_id: int
    user_id: int


class IssuedClarificationRecord(BIContractModel):
    submit_action_id: str = Field(min_length=1, max_length=128)
    ambiguity_key: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=2000)
    options: list[BIClarificationOption] = Field(min_length=2, max_length=5)
    base_context: AnalysisContextState | None = None
    expires_at: str = Field(min_length=1, max_length=64)
    consumed_at: str | None = None
    selected_value: str | None = None
    conversation_id: int
    team_id: int
    user_id: int


class BIActionValidationError(ValueError):
    """Deterministic action-state failure mapped directly to crm.agent.ui.v1 error codes."""

    def __init__(
        self,
        code: Literal["ACTION_INVALID", "ACTION_EXPIRED", "ACTION_ALREADY_CONSUMED"],
        message: str,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AttributionActivityEvidence:
    customer_ref: EntityRef
    activity_date: str
    channel: str
    summary: str


@dataclass(frozen=True)
class ProcessStepSnapshot:
    key: str
    title: str
    status: Literal["PENDING", "RUNNING", "COMPLETED", "WAITING", "FAILED", "CANCELLED", "SKIPPED"]
    description: str | None = None
    # The serialized ProcessItem when the producer owns the full record (loop steps). A consumer validates
    # it as-is instead of rebuilding the item from the four legacy fields.
    item: dict[str, object] | None = None

    def to_dict(self) -> dict[str, object]:
        if self.item is not None:
            return dict(self.item)
        payload: dict[str, object] = {
            "key": self.key,
            "title": self.title,
            "status": self.status,
        }
        if self.description is not None:
            payload["description"] = self.description
        return payload


StepCallback = Callable[[list[ProcessStepSnapshot]], Awaitable[None]]
SubmitCallback = Callable[
    [CRMQuerySpec, Literal["RUNNING", "COMPLETED", "FAILED"], str | None], Awaitable[None]
]


@dataclass(frozen=True)
class BIOrchestrationResult:
    kind: Literal["analytics", "clarification"]
    analytics_result: CRMAnalyticsResult | None = None
    supplemental_result: CRMAnalyticsResult | None = None
    analysis_context: AnalysisContextState | None = None
    suggested_actions: list[QueryRefinementAction] = field(default_factory=list)
    issued_refinements: dict[str, IssuedRefinementRecord] = field(default_factory=dict)
    drilldown_action_ids: dict[str, str] = field(default_factory=dict)
    drilldown_template: DrilldownTemplate | None = None
    interaction_block: InteractionBlock | None = None
    issued_clarification: IssuedClarificationRecord | None = None
    attribution_text: str | None = None
    attribution_entities: CRMAnalyticsResult | None = None
    limitations: tuple[str, ...] = ()
    process_steps: list[dict[str, object]] = field(default_factory=list)
    unanswered: tuple[UnansweredItem, ...] = ()
    answer_status: AnswerStatus | None = None
    # Set only by the payment-rate evidence path (CRM-287); drives table shape, captions and audit.
    evidence: PaymentRateEvidence | None = None
    # Per-entity factual notes (customer public id -> text) shown as a table column; never a cause.
    row_notes: dict[str, str] = field(default_factory=dict)


_ClarifyRange = tuple[date, date]


def _format_range(rng: _ClarifyRange) -> str:
    start, end = rng
    return f"{start.isoformat()}~{end.strftime('%m-%d')}" if start.year == end.year else (
        f"{start.isoformat()}~{end.isoformat()}"
    )


def _clarification_hint(ranges: Sequence[_ClarifyRange | None], *, carries_conditions: bool) -> str:
    """State the time window the chosen option will actually execute over."""
    present = [rng for rng in ranges if rng is not None]
    if present and len(present) == len(ranges) and len(set(present)) == 1:
        rule = f"时间范围 {_format_range(present[0])}；"
    elif present:
        rule = "各口径的时间范围见选项说明；"
    else:
        rule = ""
    tail = "选项说明中列出的条件即全部查询条件。" if carries_conditions else "上一轮的筛选条件不会带入本次查询。"
    return f"单选，点击即查。{rule}{tail}"


def _clarification_description(
    option: BIClarificationOption,
    rng: _ClarifyRange | None,
    *,
    per_option: bool,
    conditions: Sequence[str] = (),
) -> str | None:
    suffixes: list[str] = []
    if conditions:
        suffixes.append(f"含条件：{'、'.join(conditions)}")
    if rng is not None and per_option:
        suffixes.append(f"时间范围 {_format_range(rng)}")
    if not suffixes:
        return option.description
    suffix = "；".join(suffixes)
    text = option.description
    if not text:
        return suffix
    # The server-written suffix is the disclosure; reserve room instead of truncating it away.
    return f"{text[:300 - len(suffix) - 1]}；{suffix}"


def _format_filter_display(flt: CRMFilter) -> str:
    if flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
        return f"{flt.value[0]} ~ {flt.value[1]}"
    if isinstance(flt.value, list):
        return "、".join(str(item) for item in flt.value)
    if flt.value is None:
        return "为空"
    return str(flt.value)


def build_analysis_context(
    spec: CRMQuerySpec,
    *,
    previous: AnalysisContextState | None = None,
    locked_definitions: dict[str, str] | None = None,
    supplemental: CRMQuerySpec | None = None,
    registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
    now: datetime | None = None,
) -> AnalysisContextState:
    """Derive a bounded AnalysisContextState with inherited vs current chip origins."""

    theme = registry.get(spec.resource)
    subject = _THEME_LABELS.get(spec.resource, f"{spec.resource}分析")
    prev_keys: set[tuple[str, str, str]] = set()
    same_resource = previous is not None and previous.resource == spec.resource
    if same_resource and previous is not None:
        prev_keys = {(item.target, item.key, item.display) for item in previous.items}

    merged_locked: dict[str, str] = dict(previous.locked_definitions) if previous is not None else {}
    if locked_definitions:
        merged_locked.update(locked_definitions)

    items: list[AnalysisContextItem] = []

    def _add(
        target: Literal["filter", "dimension", "time_window", "metric"],
        key: str,
        label: str,
        display: str,
    ) -> None:
        if len(items) >= 12:
            return
        origin: Literal["inherited", "current"] = (
            "inherited" if (target, key, display) in prev_keys else "current"
        )
        items.append(
            AnalysisContextItem(
                key=key[:128],
                target=target,
                label=label[:50],
                display=display[:200],
                origin=origin,
            )
        )

    for metric in spec.metrics:
        metric_def = theme.metric(metric.key) if theme is not None else None
        derived_def = theme.derived_metric(metric.key) if theme is not None else None
        display = (
            metric_def.label
            if metric_def is not None
            else (derived_def.label if derived_def is not None else metric.key)
        )
        _add("metric", metric.key, "指标", display)

    for flt in spec.filters:
        dim = _dimension(registry, spec.resource, flt.field)
        if dim is not None and dim.kind == "temporal":
            _add("time_window", flt.field, dim.label, _format_filter_display(flt))
        else:
            label = dim.label if dim is not None else flt.field
            _add("filter", flt.field, label, _format_filter_display(flt))

    if spec.time_grain is not None:
        _add("time_window", "time_grain", "时间粒度", _GRAIN_LABELS.get(spec.time_grain, spec.time_grain))

    if spec.compare_period is not None:
        _add(
            "time_window",
            "compare_period",
            "对比方式",
            _COMPARE_PERIOD_LABELS.get(spec.compare_period, spec.compare_period),
        )

    for dim_key in spec.group_by:
        # A dotted path (contract.owner_id) names a dimension on a joined theme; show its label, not its key.
        dim = _dimension(registry, spec.resource, dim_key)
        _add("dimension", dim_key, "分组维度", dim.label if dim is not None else dim_key)

    if not items:
        _add("metric", "scope", "分析对象", subject)

    timestamp = (now or datetime.now(UTC)).isoformat()
    context_id = previous.context_id if same_resource and previous is not None else f"actx_{uuid4().hex[:16]}"
    return AnalysisContextState(
        context_id=context_id,
        subject=subject,
        resource=spec.resource,
        spec=spec,
        supplemental_spec=supplemental,
        locked_definitions=merged_locked,
        items=items,
        updated_at=timestamp,
    )


def _has_closed_range(filters: list[CRMFilter], field: str) -> bool:
    operators = {flt.operator for flt in filters if flt.field == field}
    return "between" in operators or {"gte", "lte"} <= operators


def _shared_derived_temporal_fields(
    spec_metrics: list[CRMMetric],
    theme: ThemeDefinition,
    registry: SemanticRegistry,
) -> frozenset[str] | None:
    derived_list = [d for m in spec_metrics if (d := theme.derived_metric(m.key)) is not None]
    if not derived_list:
        return None
    allowed = set(theme.temporal_fields)
    for derived in derived_list:
        owner = registry.metric_owner(derived.denominator)
        if owner is not None:
            allowed &= set(owner[0].temporal_fields)
    return frozenset(allowed)


def sanitize_bi_query_spec(
    spec: CRMQuerySpec,
    *,
    registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
) -> CRMQuerySpec:
    """Deterministically repair minor planner/refinement contract drift before policy validation."""

    theme = registry.get(spec.resource)
    if theme is None:
        return spec

    metrics: list[CRMMetric] = []
    seen_metric_keys: set[str] = set()
    for metric in spec.metrics:
        if metric.key in seen_metric_keys:
            continue
        seen_metric_keys.add(metric.key)
        registered = theme.metric(metric.key)
        if registered is None:
            derived = theme.derived_metric(metric.key)
            if derived is not None:
                registered = theme.metric(derived.numerator)
        if registered is not None and (metric.operator, metric.field) != (registered.operator, registered.field):
            metrics.append(CRMMetric(key=metric.key, operator=registered.operator, field=registered.field))
        else:
            metrics.append(metric)

    group_by = list(dict.fromkeys(spec.group_by))
    filters = list(spec.filters)
    time_grain = spec.time_grain
    compare_period = spec.compare_period
    time_field = spec.time_field
    top_n = spec.top_n

    allowed_derived_temporal = _shared_derived_temporal_fields(metrics, theme, registry)
    if allowed_derived_temporal is not None:
        group_by = []
        target_tf: str | None = None
        if time_field in allowed_derived_temporal:
            target_tf = time_field
        elif "created_time" in allowed_derived_temporal:
            target_tf = "created_time"
        elif allowed_derived_temporal:
            target_tf = sorted(allowed_derived_temporal)[0]

        if target_tf is not None:
            remapped_filters: list[CRMFilter] = []
            for flt in filters:
                dim = theme.dimension(flt.field)
                if dim is not None and dim.kind == "temporal":
                    remapped_filters.append(
                        flt
                        if flt.field == target_tf
                        else CRMFilter(field=target_tf, operator=flt.operator, value=flt.value)
                    )
            filters = remapped_filters
            if time_field is not None:
                time_field = target_tf

    if time_grain is None and compare_period is None:
        time_field = None
    else:
        if time_field is None or time_field not in theme.temporal_fields:
            time_field = next(
                (
                    flt.field
                    for flt in filters
                    if flt.field in theme.temporal_fields and _has_closed_range(filters, flt.field)
                ),
                None,
            ) or next((flt.field for flt in filters if flt.field in theme.temporal_fields), None)
        if time_field is not None and not _has_closed_range(filters, time_field):
            alt_tf = next(
                (
                    flt.field
                    for flt in filters
                    if flt.field in theme.temporal_fields
                    and (allowed_derived_temporal is None or flt.field in allowed_derived_temporal)
                    and _has_closed_range(filters, flt.field)
                ),
                None,
            )
            if alt_tf is not None:
                time_field = alt_tf
            else:
                time_grain = None
                compare_period = None
                time_field = None
        elif time_field is None:
            time_grain = None
            compare_period = None

    if not group_by:
        top_n = None
    else:
        has_entity_group = False
        for field in group_by:
            dim = theme.dimension(field)
            if dim is None and "." in field:
                resolved = registry.resolve_path(theme.key, field)
                if resolved is not None:
                    dim = resolved.target.dimension(resolved.field)
            if dim is not None and dim.kind == "entity":
                has_entity_group = True
                break
        if has_entity_group and top_n is None:
            top_n = 10

    output_fields: set[str] = {*group_by, *(m.key for m in metrics)}
    if time_grain is not None and time_field is not None:
        output_fields.add(time_field)

    projection = [field for field in dict.fromkeys(spec.projection) if field in output_fields]
    if not projection:
        default_projection: list[str] = [*group_by]
        if time_grain is not None and time_field is not None and time_field not in default_projection:
            default_projection.append(time_field)
        for m in metrics:
            if m.key not in default_projection:
                default_projection.append(m.key)
        projection = default_projection or list(spec.projection)

    sorts = [s for s in spec.sorts if s.field in output_fields]

    return spec.model_copy(
        update={
            "metrics": metrics,
            "group_by": group_by,
            "filters": filters,
            "projection": projection,
            "sorts": sorts,
            "time_grain": time_grain,
            "compare_period": compare_period,
            "time_field": time_field,
            "top_n": top_n,
            "page_size": min(spec.page_size, 50),
            "cursor": None,
        }
    )


def _card_covers(phrase: str, card_text: str) -> bool:
    """Whether the card itself resolves the nominated item.

    The extractor copies the user's words (「本月业绩」) while the card names the concept
    (「业绩」), so a plain substring test fails. The card covers the phrase when it names the
    phrase or at least half of it (the concept, not a leftover fragment such as 「大合同」
    inside 「大合同金额占比」).
    """
    if phrase in card_text:
        return True
    minimum = max(2, (len(phrase) + 1) // 2)
    return any(phrase[start:start + size] in card_text
               for size in range(len(phrase), minimum - 1, -1)
               for start in range(0, len(phrase) - size + 1))


def _count_items(items: list[UnansweredItem] | tuple[UnansweredItem, ...]) -> int:
    return sum(item.count for item in items)


def _attach_actions(
    items: list[UnansweredItem], name: str, actions: list[QueryRefinementAction], *,
    reason: UnansweredReason, override: bool = False,
) -> list[UnansweredItem]:
    """Give a named item its way forward; the server's classification wins over the model's nomination.

    An item that already has a way forward is left alone unless ``override``: the registry's
    candidates replace what the extractor nominated, while a planner leftover only fills an item
    that has nothing to click yet (and never re-labels a concept the server already classified).
    """

    fresh = tuple(actions[:MAX_FOLLOW_UPS_PER_ITEM])
    for index, item in enumerate(items):
        if item.item == name:
            if not override and item.actions:
                return items
            items[index] = replace(item, reason=reason, actions=fresh or item.actions)
            return items
    items.append(
        UnansweredItem(item=name[:120], reason=reason, actions=tuple(actions[:MAX_FOLLOW_UPS_PER_ITEM])),
    )
    return items


def _dimension_label(registry: SemanticRegistry, resource: CRMResource, key: str) -> str | None:
    resolved = _resolve_dimension(registry, resource, key)
    return resolved[1].label if resolved is not None else None


def _sibling_follow_up(
    spec: CRMQuerySpec, registry: SemanticRegistry,
) -> tuple[str, CRMQuerySpec, list[RefinementPatchOp]] | None:
    """A second way forward derived from the first, using registered metrics and dimensions only."""

    theme = registry.get(spec.resource)
    if theme is None or not spec.metrics:
        return None
    metric = spec.metrics[0]
    if spec.group_by:
        # A grouped cut: the same measures as plain totals (the way to see the whole, not the slices).
        sibling = spec.model_copy(update={
            "group_by": [], "top_n": None, "chart_hint": None,
            "projection": [item.key for item in spec.metrics],
        })
        label = follow_up_label(sibling, None, registry)
        return label, sibling, [
            RefinementPatchOp(op="remove", target="dimension", key=spec.group_by[0], display=label),
        ]
    band = (
        next((item for item in theme.dimensions if item.key == "amount_band"), None)
        or next((item for item in theme.dimensions if item.segments), None)
    )
    if band is None or theme.derived_metric(metric.key) is not None:
        return None
    sibling = spec.model_copy(update={
        "metrics": [metric], "group_by": [band.key], "projection": [band.key, metric.key], "chart_hint": "bar",
    })
    label = follow_up_label(sibling, None, registry)
    return label, sibling, [RefinementPatchOp(op="set", target="dimension", key=band.key, display=label)]


def _measure_label(theme: ThemeDefinition | None, key: str) -> str:
    definition = (theme.metric(key) or theme.derived_metric(key)) if theme is not None else None
    return definition.label if definition is not None else key


def _group_labels(spec: CRMQuerySpec, registry: SemanticRegistry) -> str:
    return "、".join(
        label for label in (_dimension_label(registry, spec.resource, group) for group in spec.group_by)
        if label is not None
    )


def follow_up_label(spec: CRMQuerySpec, period: BIPeriod | None, registry: SemanticRegistry) -> str:
    """Server-authored label for a follow-up entry: measure, then grouping, then the period word."""

    measures = "、".join(_measure_label(registry.get(spec.resource), metric.key) for metric in spec.metrics)
    dims = _group_labels(spec, registry)
    if dims:
        return f"{measures}按{dims}"[:120]
    if period is not None and period.length == 1 and period.offset in (0, -1):
        return f"{describe_period(period)}{measures}"[:120]
    return measures[:120]


def _relaxations(
    spec: CRMQuerySpec, registry: SemanticRegistry,
) -> list[tuple[str, CRMQuerySpec, list[RefinementPatchOp]]]:
    """Deterministic ways to make a rejected target executable, without inventing a new metric."""

    theme = registry.get(spec.resource)
    if theme is None or not spec.group_by:
        return []
    derived: dict[str, DerivedMetric] = {}
    for metric in spec.metrics:
        definition = theme.derived_metric(metric.key)
        if definition is not None:
            derived[metric.key] = definition
    plain = [metric for metric in spec.metrics if metric.key not in derived]
    proposals: list[tuple[str, CRMQuerySpec, list[RefinementPatchOp]]] = []

    def add(candidate: CRMQuerySpec, ops: list[RefinementPatchOp]) -> None:
        proposals.append((follow_up_label(candidate, None, registry), candidate, ops))

    if derived:
        swapped = [
            CRMMetric(key=numerator.key, operator=numerator.operator, field=numerator.field)
            for numerator in (theme.metric(item.numerator) for item in derived.values())
            if numerator is not None
        ]
        if swapped:
            metrics = [*plain, *swapped]
            add(
                spec.model_copy(update={
                    "metrics": metrics, "projection": [*spec.group_by, *(metric.key for metric in metrics)],
                }),
                [RefinementPatchOp(op="set", target="metric", key=swapped[0].key, display=swapped[0].key)],
            )
        if plain:
            removed = next(iter(derived))
            add(
                spec.model_copy(update={
                    "metrics": plain, "projection": [*spec.group_by, *(metric.key for metric in plain)],
                }),
                [RefinementPatchOp(op="remove", target="metric", key=removed, display=removed)],
            )
    add(
        spec.model_copy(update={
            "group_by": [], "top_n": None, "chart_hint": None,
            "projection": [metric.key for metric in spec.metrics],
        }),
        [
            RefinementPatchOp(
                op="remove", target="dimension", key=spec.group_by[0],
                display=f"不按{_group_labels(spec, registry)}分组",
            ),
        ],
    )
    return proposals

def _policy_unanswered_reason(code: str) -> UnansweredReason:
    if code == "PERMISSION_DENIED":
        return "permission_denied"
    if code == "QUERY_LIMIT_EXCEEDED":
        return "query_limit"
    return "unclear_condition"


def _validate_exact_spec(
    spec: CRMQuerySpec, registry: SemanticRegistry, context: AgentToolContext | None,
) -> CRMQuerySpec:
    """Allow representation repairs, not replacements of requested query meaning."""
    if not spec.metrics or not supports_sort(spec):
        raise QueryPolicyError(QueryError(
            code="QUERY_UNSUPPORTED", message="unsupported aggregate metrics or ordering", retryable=False,
        ))
    if series_demand(spec) > MAX_SERIES:
        raise QueryPolicyError(QueryError(
            code="QUERY_LIMIT_EXCEEDED", message=f"query exceeds maximum {MAX_SERIES} series", retryable=False,
        ))
    prepared = sanitize_bi_query_spec(spec, registry=registry)
    if not same_axes(spec, prepared, registry):
        raise QueryPolicyError(QueryError(
            code="QUERY_UNSUPPORTED", message="query preparation changes requested aggregate axes", retryable=False,
        ))
    if context is None:
        return prepared
    validated = QueryPolicyValidator(registry=registry).validate(prepared, context)
    if (not same_axes(prepared, validated, registry)
            or validated.metrics != prepared.metrics or validated.projection != prepared.projection):
        raise QueryPolicyError(QueryError(
            code="QUERY_UNSUPPORTED", message="query validation changes requested aggregate meaning", retryable=False,
        ))
    return validated


def build_refinement_actions(
    result: CRMAnalyticsResult,
    context: AnalysisContextState,
    *,
    conversation_id: int,
    team_id: int,
    user_id: int,
    registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
    tool_context: AgentToolContext | None = None,
    now: datetime | None = None,
) -> tuple[
    list[QueryRefinementAction],
    dict[str, IssuedRefinementRecord],
    dict[str, str],
    DrilldownTemplate | None,
]:
    """Deterministically issue up to 3 suggested QueryRefinementActions plus optional chart drilldowns."""

    spec = result.executed_query
    theme = registry.get(spec.resource)
    current_time = now or datetime.now(UTC)
    expires_at = (current_time + timedelta(seconds=REFINEMENT_TTL_SECONDS)).isoformat()
    has_derived_metric = theme is not None and any(theme.derived_metric(m.key) is not None for m in spec.metrics)

    suggested: list[QueryRefinementAction] = []
    issued: dict[str, IssuedRefinementRecord] = {}

    def _register(label: str, next_spec: CRMQuerySpec, ops: list[RefinementPatchOp]) -> str | None:
        try:
            sanitized = _validate_exact_spec(next_spec, registry, tool_context)
        except QueryPolicyError as exc:
            logger.info("BI refinement withheld: resource=%s code=%s", next_spec.resource, exc.error.code)
            return None
        action_id = f"ref_{uuid4().hex[:16]}"
        patch = RefinementPatch(ops=ops)
        issued[action_id] = IssuedRefinementRecord(
            action_id=action_id,
            label=label,
            base_context=context,
            target_spec=sanitized,
            refinement_patch=patch,
            expires_at=expires_at,
            consumed_at=None,
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
        )
        return action_id

    def _add_suggested(label: str, next_spec: CRMQuerySpec, ops: list[RefinementPatchOp]) -> None:
        if len(suggested) >= MAX_SUGGESTED_REFINEMENTS:
            return
        action_id = _register(label, next_spec, ops)
        if action_id is None:
            return
        suggested.append(
            QueryRefinementAction(
                action_id=action_id,
                type="query_refinement",
                label=label,
                refinement_patch=RefinementPatch(ops=ops),
            )
        )
    default_time_field = time_basis(spec, registry)

    # 1. Offer previous-period comparison if none active and time window is closed.
    if (
        spec.compare_period is None
        and result.provenance.time_window is not None
        and default_time_field is not None
    ):
        next_spec = spec.model_copy(
            update={"compare_period": "previous_period", "time_field": default_time_field}
        )
        if _trend_group_cap(next_spec, registry) == _trend_group_cap(spec, registry):
            _add_suggested(
                "对比上一周期",
                next_spec,
                [RefinementPatchOp(op="set", target="time_window", key="compare_period", display="对比上一周期")],
            )

    # 2. Offer monthly trend if not yet using a time_grain and theme has a temporal dimension.
    if (
        spec.time_grain is None
        and not spec.group_by
        and default_time_field is not None
        and _has_closed_range(spec.filters, default_time_field)
    ):
        next_spec = spec.model_copy(
            update={
                "time_grain": "month",
                "time_field": default_time_field,
                "chart_hint": "line",
            }
        )
        _add_suggested(
            "按月看趋势",
            next_spec,
            [RefinementPatchOp(op="set", target="time_window", key="time_grain", display="按月趋势")],
        )
    # 3. Offer grouping by a category dimension if not grouped yet and no derived metric is active.
    if not spec.group_by and not has_derived_metric and theme is not None:
        category_dim = next((d for d in theme.dimensions if d.kind == "category"), None)
        if category_dim is not None:
            next_spec = spec.model_copy(
                update={
                    "group_by": [category_dim.key],
                    "chart_hint": "line" if spec.time_grain is not None else "bar",
                }
            )
            _add_suggested(
                f"按{category_dim.label}拆分",
                next_spec,
                [
                    RefinementPatchOp(
                        op="set",
                        target="dimension",
                        key=category_dim.key,
                        display=f"按{category_dim.label}",
                    )
                ],
            )
    # 4. Offer removing a non-temporal filter if present.
    if theme is not None:
        for flt in spec.filters:
            dim = theme.dimension(flt.field)
            if dim is not None and dim.kind == "temporal":
                continue
            remaining_filters = [item for item in spec.filters if item != flt]
            label = dim.label if dim is not None else flt.field
            next_spec = spec.model_copy(update={"filters": remaining_filters})
            _add_suggested(
                f"清除{label}筛选",
                next_spec,
                [RefinementPatchOp(op="remove", target="filter", key=flt.field, display=f"清除{label}筛选")],
            )
            break

    # 5. Category drilldown actions for bar/donut/funnel charts grouped by a category dimension.
    drilldown_action_ids: dict[str, str] = {}
    drilldown_template: DrilldownTemplate | None = None
    if (
        theme is not None
        and spec.time_grain is None
        and len(spec.group_by) == 1
        and result.series
    ):
        group_field = spec.group_by[0]
        grouped_dim = theme.dimension(group_field)
        if grouped_dim is None and "." in group_field:
            resolved_group = registry.resolve_path(theme.key, group_field)
            if resolved_group is not None:
                grouped_dim = resolved_group.target.dimension(resolved_group.field)
        entity_dim = next((d for d in theme.dimensions if d.kind == "entity"), None)
        if grouped_dim is not None and grouped_dim.kind == "category" and entity_dim is not None:
            top_n = spec.top_n or 10
            drilldown_template = DrilldownTemplate(
                label=f"查看该{grouped_dim.label}下前 {top_n} 个{entity_dim.label}",
                dimension=entity_dim.key,
            )
            primary = result.series[0]
            for bucket in primary.buckets:
                if not bucket.key or bucket.key == "__null__":
                    continue
                filtered = [*spec.filters, CRMFilter(field=group_field, operator="eq", value=bucket.key)]
                next_spec = spec.model_copy(
                    update={
                        "filters": filtered,
                        "group_by": [entity_dim.key],
                        "top_n": top_n,
                        "chart_hint": "auto",
                    }
                )
                action_id = _register(
                    f"下钻 {bucket.label} · 前 {top_n} 个{entity_dim.label}",
                    next_spec,
                    [
                        RefinementPatchOp(op="set", target="filter", key=group_field, display=bucket.label),
                        RefinementPatchOp(op="set", target="dimension", key=entity_dim.key, display=entity_dim.label),
                    ],
                )
                if action_id is not None:
                    drilldown_action_ids[bucket.key] = action_id
    return suggested, issued, drilldown_action_ids, drilldown_template


def _theme_catalog_prompt(registry: SemanticRegistry, permission_codes: frozenset[str]) -> list[dict[str, object]]:
    themes = {
        theme.key: theme for theme in registry.themes()
        if {theme.own_permission, theme.all_permission} & permission_codes
    }
    catalog: list[dict[str, object]] = []
    for theme in themes.values():
        dimensions = [(d.key, d) for d in theme.dimensions]
        for related in themes.values():
            for dim in related.dimensions:
                key = f"{related.key}.{dim.key}"
                path = registry.resolve_path(theme.key, key)
                if path is not None and all(hop in themes for hop in path.hops):
                    dimensions.append((key, dim))
        catalog.append(
            {
                "resource": theme.key,
                "metrics": [
                    {
                        "key": m.key,
                        "label": m.label,
                        "operator": m.operator,
                        "field": m.field,
                        "definition": m.definition,
                    }
                    for m in theme.metrics
                ],
                "derived_metrics": [
                    {
                        "key": d.key,
                        "label": d.label,
                        "operator": num.operator,
                        "field": num.field,
                        "definition": d.definition,
                        "allowed_time_fields": sorted(theme.temporal_fields & denom_owner[0].temporal_fields),
                        "group_by_allowed": False,
                    }
                    for d in theme.derived_metrics
                    if (num := theme.metric(d.numerator)) is not None
                    for denom_owner in (registry.metric_owner(d.denominator),)
                    if denom_owner is not None and denom_owner[0].key in themes
                ],
                "dimensions": [
                    {"key": key, "label": d.label, "kind": d.kind}
                    for key, d in dimensions if d.entity is None or d.entity in themes
                ],
            }
        )
    return catalog


BI_REQUEST_SYSTEM_PROMPT = """你独立提取 CRM 用户的 BI 问题要求，只输出 BIRequest JSON。不要规划查询、计算、归因或回答。
1. 从 original_question 提取所有指标（含比率和份额）、时间范围、日期口径、对比方式、分组、筛选、权限范围和排序要求。
metric_keys 只能用 semantic_catalog 的注册键。合用同一组条件的指标可放同一目标；日期口径或其他条件不同时拆开。
未知指标、无法确定的口径或未能放进 targets 的要求放在 unresolved，每项给出 phrase（用户原话中的那一段，逐字复制）
和 reason：没有登记的指标用 unregistered_metric，其余用 unclear_condition。不得换成其他指标。
用户问的是一个目录里没有的派生概念（占比、比例、分数、健康度等）时，把整个概念放进 unresolved，
不要只取出其中的名词生成 target（例如「大合同金额占比」不能拆成「合同金额」，「客户健康度分数」不能拆成「回款金额」）。
对每个 unresolved 项，可在 follow_ups 里提名最多 3 个与它最接近、目录里已登记、能直接回答的目标
（metric_keys、group_by、period 只用登记键和结构）；没有合适的不给。
2. 相对时间不要自己换算日期：把「本月、本季度、上个月、近三个月、近 30 天」这类说法写成 period
（unit=day/week/month/quarter/year；offset 0 表示当前周期，-1 表示上一个完整周期；length 表示连续几个周期），
放在请求级 period；不同指标的时间不同时分别写在各目标的 period。服务端会换算成唯一的时间范围。
只有用户给出绝对日期（如 2026 年一季度、2026-10-01 到 10-31）时才在 filters 里写 YYYY-MM-DD 闭区间。
时间趋势或对比使用指定日期字段的闭区间；本月对比上月用 mom；上一等长周期才用 previous_period。
用户未指定日期字段时，time_field 填该指标登记的业务日期；衍生指标如未指定则填目录支持的共有日期。
3. 口径歧义只做提名，不做裁决：问题用了 ambiguity_catalog 里的登记词（如「业绩」）且用户本轮没有写明具体指标时，
在 ambiguities 里给出 key 和用户原话中逐字的 phrase，不要再为这个词生成 target；
用户已写明具体指标（如「业绩，按回款算」）或 confirmed_definitions 已有这个词的口径时不提名。
未登记的歧义（如「大单」没有金额阈值）不要放进 ambiguities，按第 1 条处理。
4. prior_execution 是上一轮实际执行的查询列表（主查询，可能还有一项补充查询），各自有自己的日期口径。
只在明确续问时继承其中未被本轮修改的条件，不得合并两项或互换日期字段。上次执行过不代表用户确认过；
只有 confirmed_definitions 是已确认口径。
范围默认为 accessible；必须按要求保留 team 或 mine。明示前 N 项要保留 top_n 和排序指标、方向。
5. 请求解释变化、原因或客户贡献时用 attribution（即使没写对比方式）；保留定量目标。仅请求跟进记录反映的当前客户背景，
且不问原因或贡献时用 customer_context。其余情况一律用 report；不要输出 clarify。"""


BI_PLANNER_SYSTEM_PROMPT = """你是 CRMWolf 的 BI 分析规划器，只输出结构化 JSON（BIPlannerOutput），\
不执行查询也不编造数据。
你可以参考提供的 semantic_catalog（合法 resource/metrics/dimensions）、\
active_analysis_context（上一轮已生效的分析条件与 \
locked_definitions）和 ambiguity_catalog（已登记的歧义词；这些词由服务端出澄清卡，\
你不要再为它们输出 clarify）。

规划规则：
1. 只能使用 semantic_catalog 中已注册的 resource、metrics（operator 和 field 必须与目录完全一致；\
衍生指标同样严格填写目录中给出的 operator 和 field，不得将 sum 指标的 field 填为 null；\
衍生指标不可与 group_by 组合，且时间筛选与 time_field 必须在其 allowed_time_fields 内）、dimensions。
2. 多轮增量追问：当存在 active_analysis_context 且用户是增量收窄/拆分/切换对比（如“只看华东”\
“按月拆开”“对比上月”），继承 active_analysis_context.spec 的其余条件，只改本轮变化的部分。
若还有 active_analysis_context.supplemental_spec（同轮补充查询），两项各自继承自己的条件与日期口径，\
不要合并或互换日期字段。
3. 歧义澄清（mode="clarify"）只用于 ambiguity_catalog 之外的口径歧义：
   - 仅当用户提问包含口径确实不明确的业务概念（例如“大单”未说明金额阈值）且 \
active_analysis_context.locked_definitions 中尚未锁定该口径、用户本轮也未明确指定口径时，\
输出 mode="clarify"，给出 2~4 个具体选项（clarification.options），每个选项提供清晰的 label、description、\
locked_definition 以及完整合法的 CRMQuerySpec；选项的时间用 period 表达（见第 6 条），不要自己换算日期。
   - 若 active_analysis_context.locked_definitions 已锁定该口径，或用户已明确具体指标/主题\
（例如“今年回款趋势”默认使用 confirmed_payment_amount 或 payment_amount_total），\
或问题用的是 ambiguity_catalog 里的登记词，不得过度澄清，直接输出 mode="query" 或 mode="attribution"。
4. S3 异常归因（mode="attribution"）：
   - 当用户追问原因/归因（如“为什么下降”“下滑原因是什么”“哪些客户影响了回款”），直接输出 mode="attribution"，\
不要因为“近期/最近”而退回 clarify。query_spec 给出主指标查询（优先带 compare_period="previous_period" 或按月趋势），\
并填写 attribution_focus。
5. 合法 CRMQuerySpec 约束：
   - projection 只能包含 group_by、metrics 的 key，以及（当 time_grain 非空时）time_field，严禁填写 ["id"]。
   - 仅当 time_grain 或 compare_period 非空时才可填写 time_field，且此时时间筛选由服务端按 period 绑定；\
两者均为空时 time_field 必须为 null。
   - 仅当 group_by 非空时才可填写 top_n；当 group_by 包含 kind="entity" 维度时必须填写 top_n（如 10）。
6. 相对时间不要自己换算日期：把「本月、本季度、上个月、近三个月、近 30 天」这类说法写成 period\
（结构同 BIRequest 的 period：unit、offset、length），query_spec.filters 里不要为相对时间写日期；\
服务端会把 period 绑定到 time_field 或指标登记的业务日期。\
「近期/最近」这类没有明确长度的说法按近 60 天写 period。只有用户给出绝对日期时才在 filters 里写 YYYY-MM-DD 闭区间，\
时间跨度不超过 366 天（按月趋势不超过 730 天）。"""

BI_ATTRIBUTION_SYSTEM_PROMPT = """你整理 CRM 当前客户跟进背景，不解释指标变化或客户贡献，只输出 BIAttributionSummary。
仅概括 customer_activities 中已有的客户名与事实，例如记录的待办或阻塞事项。不要把记录解释成任何指标变化的原因。
不复述图表数值，不编造事件，不输出内部 ID（eref_/cust_/opp_/cnt_ 等）。资料不够时说明原因，不做推断。"""


def sanitize_attribution_text(text: str) -> str:
    """Strip any accidental internal identifier tokens from LLM attribution copy."""

    cleaned = _INTERNAL_ID_RE.sub("", text).strip()
    return cleaned or "当前权限范围内暂无可用于定性归因的客户跟进记录。"


def _model_budget(deadline_at: float | None) -> float:
    remaining = attempt_budget_remaining()
    limit = ATTEMPT_DEADLINE_SECONDS if remaining is None else remaining
    return limit if deadline_at is None else min(limit, deadline_at - monotonic())


class BIPlanner:
    """Structured LLM planner for BI analytics queries, S5 clarifications, and S3 attribution."""

    def __init__(self, transport: AssistantModelTransport | None = None) -> None:
        self._transport = transport or AssistantModelTransport()

    async def extract_request(
        self,
        db: Session,
        *,
        team_id: int,
        text: str,
        previous_context: AnalysisContextState | None,
        permission_codes: frozenset[str],
        registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
        deadline_at: float | None = None,
    ) -> BIRequest:
        host, key, model = team_model_credentials(db, team_id)
        payload: dict[str, object] = {
            "today": date.today().isoformat(),
            "original_question": text,
            "semantic_catalog": _theme_catalog_prompt(registry, permission_codes),
            "ambiguity_catalog": ambiguity_catalog(),
        }
        if previous_context is not None:
            payload["prior_execution"] = [
                spec.model_dump(mode="json")
                for spec in (previous_context.spec, previous_context.supplemental_spec) if spec is not None
            ]
            payload["confirmed_definitions"] = previous_context.locked_definitions
        return await self._transport.ainvoke_structured(
            api_host=host,
            api_key=key,
            model=model,
            output_mode=team_output_mode(db, team_id),
            temperature=0.0,
            system_prompt=BI_REQUEST_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            response_model=BIRequest,
            error_prefix="识别数据分析要求",
            timeout_seconds=_model_budget(deadline_at),
            stage="classify",
        )

    async def plan(
        self,
        db: Session,
        *,
        team_id: int,
        text: str,
        previous_context: AnalysisContextState | None,
        permission_codes: frozenset[str],
        registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
        deadline_at: float | None = None,
    ) -> BIPlannerOutput:
        host, key, model = team_model_credentials(db, team_id)
        payload: dict[str, object] = {
            "today": date.today().isoformat(),
            "user_question": text,
            "semantic_catalog": _theme_catalog_prompt(registry, permission_codes),
            "ambiguity_catalog": ambiguity_catalog(),
        }
        if previous_context is not None:
            payload["active_analysis_context"] = previous_context.model_dump(mode="json")
        return await self._transport.ainvoke_structured(
            api_host=host,
            api_key=key,
            model=model,
            output_mode=team_output_mode(db, team_id),
            temperature=0.0,
            system_prompt=BI_PLANNER_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            response_model=BIPlannerOutput,
            error_prefix="规划数据分析查询",
            timeout_seconds=_model_budget(deadline_at),
            stage="bi_plan",
        )


class BIAttributionSynthesizer:
    """Synthesizes qualitative attribution text strictly from authorized customer activities."""

    def __init__(self, transport: AssistantModelTransport | None = None) -> None:
        self._transport = transport or AssistantModelTransport()

    async def synthesize(
        self,
        db: Session,
        *,
        team_id: int,
        question: str,
        focus: str | None,
        activities: list[AttributionActivityEvidence],
        deadline_at: float | None = None,
    ) -> str:
        if not activities:
            return "当前权限范围内暂无相关客户的跟进记录。"
        host, key, model = team_model_credentials(db, team_id)
        payload = {
            "question": question,
            "focus": focus,
            "customer_activities": [
                {
                    "customer_name": item.customer_ref.display_name,
                    "activity_date": item.activity_date,
                    "channel": item.channel,
                    "summary": item.summary,
                }
                for item in activities
            ],
        }
        result = await self._transport.ainvoke_structured(
            api_host=host,
            api_key=key,
            model=model,
            output_mode=team_output_mode(db, team_id),
            temperature=0.0,
            system_prompt=BI_ATTRIBUTION_SYSTEM_PROMPT,
            user_prompt=json.dumps(payload, ensure_ascii=False),
            response_model=BIAttributionSummary,
            error_prefix="生成归因结论",
            timeout_seconds=_model_budget(deadline_at),
            stage="bi_attribution",
        )
        return sanitize_attribution_text(result.summary)


def read_authorized_customer_activities(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    customer_refs: list[EntityRef],
    limit_per_customer: int = MAX_ACTIVITIES_PER_CUSTOMER,
) -> list[AttributionActivityEvidence]:
    """Read recent customer_activity rows with strict team_id + customer view permission intersection."""

    scope = view_scope_from_codes(permission_codes, "customer")
    if scope is None or not customer_refs:
        return []

    public_ids = [ref.public_id for ref in customer_refs if ref.resource == "customer"]
    if not public_ids:
        return []

    cust_stmt = select(Customer).where(
        Customer.team_id == team_id,
        Customer.public_id.in_(public_ids),
    )
    if scope == "own":
        user_id_str = str(user_id)
        member_subq = select(CustomerMember.customer_id).where(
            CustomerMember.team_id == team_id,
            CustomerMember.user_id == user_id_str,
            CustomerMember.is_active.is_(True),
        )
        cust_stmt = cust_stmt.where(
            or_(Customer.owner_id == user_id_str, Customer.id.in_(member_subq))
        )

    authorized_customers = {cust.public_id: cust for cust in db.scalars(cust_stmt).all()}
    evidence: list[AttributionActivityEvidence] = []
    for ref in customer_refs:
        cust = authorized_customers.get(ref.public_id)
        if cust is None:
            continue
        act_stmt = (
            select(CustomerActivity)
            .where(
                and_(
                    CustomerActivity.team_id == team_id,
                    CustomerActivity.customer_id == cust.id,
                )
            )
            .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
            .limit(limit_per_customer)
        )
        for act in db.scalars(act_stmt).all():
            summary_text = (act.summary or act.brief_summary or act.source_content or "").strip()
            if not summary_text:
                continue
            comm_time = act.occurred_at.date().isoformat() if act.occurred_at else ""
            channel = str(act.activity_kind or "")
            evidence.append(
                AttributionActivityEvidence(
                    customer_ref=ref,
                    activity_date=comm_time,
                    channel=channel,
                    summary=summary_text[:400],
                )
            )
    return evidence


def _coverage_spec(result: CRMAnalyticsResult, submitted: CRMQuerySpec) -> CRMQuerySpec:
    """Use the requested grain for coverage only after verifying compiler coarsening."""
    actual = result.executed_query
    return actual if actual.time_grain == submitted.time_grain else actual.model_copy(
        update={"time_grain": submitted.time_grain},
    )


def _same_query(left: CRMQuerySpec, right: CRMQuerySpec, registry: SemanticRegistry) -> bool:
    # Projection and chart hints do not change the aggregate SQL. Ranking order is in same_axes.
    return same_axes(left, right, registry) and {m.key: m for m in left.metrics} == {m.key: m for m in right.metrics}


def _without_unverified_categorical_comparison(
    result: CRMAnalyticsResult, registry: SemanticRegistry, limitations: list[str],
) -> CRMAnalyticsResult:
    spec = result.executed_query
    resolved = _resolve_dimension(registry, spec.resource, spec.group_by[0]) if len(spec.group_by) == 1 else None
    owner, dim = resolved if resolved is not None else (None, None)
    if dim is not None and (
        # A CASE expression with registered bounds is exhaustive; labels alone do not prove a bound.
        (dim.upper_bounds and len(dim.segments) <= min(spec.top_n or MAX_BUCKETS, MAX_BUCKETS))
        # The compiler filters and groups on one expression and shifts only the window, so a
        # typed equality on it leaves the prior period at most that single group.
        or (dim.kind != "temporal" and _equality_bounds_single_group(spec, owner, dim))
    ):
        return result

    # The compiler independently caps both periods but does not return prior truncation. A
    # numeric value other than the compiler's missing-group default proves a prior observation.
    operators = {metric.key: metric.operator for metric in spec.metrics}
    series = []
    for item in result.series:
        if item.role == "primary":
            series.append(item)
            continue
        buckets = [
            bucket.model_copy(update={"value": None, "display": None})
            if bucket.value == 0 and operators.get(item.metric_key) in {"sum", "count"} else bucket
            for bucket in item.buckets
        ]
        if any(bucket.value is not None for bucket in buckets):
            series.append(item.model_copy(update={"buckets": buckets}))
    limitations.append("无法核实上期分组是否完整；仅展示可确认的分组数值，不展示分组合计变化。")
    return result.model_copy(update={"series": series, "comparisons": []})


def _equality_bounds_single_group(
    spec: CRMQuerySpec, owner: ThemeDefinition, dim: DimensionDefinition,
) -> bool:
    """Only a type-compatible equality on the grouped expression proves at most one group."""

    try:
        python_type = getattr(owner.model, dim.column).type.python_type
    except (AttributeError, NotImplementedError, TypeError, ValueError):
        return False
    for flt in spec.filters:
        values = flt.value if flt.operator == "in" else [flt.value]
        if flt.operator not in {"eq", "in"} or flt.field != spec.group_by[0] or not isinstance(values, list):
            continue
        if len(values) == 1 and isinstance(values[0], python_type) and not isinstance(values[0], bool):
            return True
    return False


def _customer_context_steps(comparative: bool) -> list[ProcessStepSnapshot]:
    return [
        ProcessStepSnapshot("quant_primary", "查询核心指标与周期对比" if comparative else "查询核心指标", "RUNNING"),
        ProcessStepSnapshot("quant_drilldown", "核查客户对比证据" if comparative else "查询相关客户", "PENDING"),
        ProcessStepSnapshot("qual_activities", "关联客户跟进记录", "PENDING"),
        ProcessStepSnapshot("synthesize", "整理客户跟进背景", "PENDING"),
    ]


class BIAnalyticsOrchestrator:
    """End-to-end BI analytics orchestrator for /assistant."""

    def __init__(
        self,
        *,
        planner: BIPlanner | None = None,
        executor: BIAnalyticsExecutor | None = None,
        synthesizer: BIAttributionSynthesizer | None = None,
        registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
    ) -> None:
        self._planner = planner or BIPlanner()
        self._executor = executor or BIAnalyticsExecutor(registry=registry)
        self._synthesizer = synthesizer or BIAttributionSynthesizer()
        self._registry = registry

    async def handle_question(
        self,
        *,
        text: str,
        tool_context: AgentToolContext,
        conversation_id: int,
        original_text: str | None = None,
        previous_context: AnalysisContextState | None = None,
        on_step: StepCallback | None = None,
    ) -> BIOrchestrationResult:
        question = text if original_text is None else original_text
        # One anchor per turn: every metric of this turn shares the same resolved "today".
        today = business_today()
        model_context = {
            "team_id": tool_context.team_id,
            "previous_context": self._exposed_context(previous_context, tool_context),
            "permission_codes": tool_context.permission_codes,
            "registry": self._registry, "deadline_at": tool_context.deadline_at,
        }
        request = await self._planner.extract_request(tool_context.db, text=question, **model_context)
        turn_period = request.period or next(
            (target.period for target in request.targets if target.period is not None), None,
        )
        prior_specs = [
            spec for spec in (
                previous_context.spec if previous_context is not None else None,
                previous_context.supplemental_spec if previous_context is not None else None,
            ) if spec is not None
        ]
        targets, unregistered = requested_specs(request, self._registry, prior=prior_specs, today=today)
        scope = request.targets[0].scope if request.targets else "accessible"
        evidence = payment_rate_evidence(request, targets, registry=self._registry, today=today, scope=scope)
        if evidence is not None:
            # The pack replaces the model's obligations and needs no plan: a cause is never judged,
            # the two registered facts are always given (CRM-287).
            return await self._answer_evidence(
                evidence, tool_context, conversation_id=conversation_id, on_step=on_step,
            )
        plan: BIPlannerOutput | None
        planner_failure: AssistantLLMError | None = None
        try:
            plan = await self._planner.plan(tool_context.db, text=text, **model_context)
        except AssistantLLMError as exc:
            # The planner only narrows or splits; an independently extracted report remains the
            # obligation set, so a malformed plan must not discard executable work.
            if (exc.code is not AssistantFailureCode.MODEL_OUTPUT_INVALID
                    or request.purpose != "report" or _model_budget(tool_context.deadline_at) <= 0):
                raise
            logger.info("BI planner output invalid; answering the extracted request")
            plan, planner_failure = None, exc
        if plan is not None and plan.query_spec is not None:
            plan = plan.model_copy(update={
                "query_spec": bind_period(plan.query_spec, plan.period or turn_period, self._registry, today=today),
            })
        limitations: list[str] = []
        issued: dict[str, IssuedRefinementRecord] = {}
        unanswered, unnamed, issued_unanswered = self._named_unanswered(
            request, question=question, unregistered=unregistered, targets=targets,
            turn_period=turn_period, today=today, conversation_id=conversation_id, tool_context=tool_context,
        )
        issued.update(issued_unanswered)
        nomination = self._registry_nomination(
            request, question=question, previous_context=previous_context, targets=targets,
            turn_period=turn_period, today=today, scope=scope,
        )
        if nomination is not None and not nomination.locked:
            entry = nomination.entry
            only_item = not targets and not unanswered and not unnamed
            if entry.candidates and only_item:
                options = self._registry_options(entry, turn_period, today, scope, tool_context)
                if len(options) >= 2:
                    return replace(
                        self._build_clarification(
                            BIClarificationPlan(
                                ambiguity_key=entry.key, title=entry.prompt, prompt=entry.prompt or entry.term,
                                options=options,
                            ),
                            previous_context=previous_context, conversation_id=conversation_id,
                            team_id=tool_context.team_id, user_id=tool_context.user_id,
                        ),
                        limitations=tuple(limitations),
                        answer_status=AnswerStatus(answered=0, unanswered=0, waiting=True),
                    )
            # Not a card (other items were asked, or fewer than two executable candidates):
            # the term is a named unanswered item whose way forward is the registered queries.
            candidates = entry.candidates or entry.follow_ups
            specs = [
                candidate.to_spec(
                    self._registry, period=turn_period if candidate.time_field is not None else None,
                    today=today, scope=scope,
                )
                for candidate in candidates
            ]
            actions, issued_more = self._issue_follow_ups(
                [
                    (candidate.label, spec, self._metric_ops(spec, candidate.label))
                    for candidate, spec in zip(candidates, specs, strict=True)
                ],
                conversation_id=conversation_id, tool_context=tool_context,
            )
            issued.update(issued_more)
            denied = bool(entry.candidates) and not self._sees_any_theme(
                [spec.resource for spec in specs], tool_context,
            )
            reason: UnansweredReason = (
                "permission_denied" if denied else "ambiguous_term" if entry.candidates else "unregistered_metric"
            )
            unanswered = _attach_actions(
                unanswered, nomination.phrase, actions, reason=reason, override=True,
            )
        clarification = plan.clarification if plan is not None else None
        if plan is not None and plan.mode == "clarify" and clarification is not None:
            if plan.period is not None or turn_period is not None:
                clarification = clarification.model_copy(update={"options": [
                    option.model_copy(update={
                        "query_spec": bind_period(
                            option.query_spec, plan.period or turn_period, self._registry, today=today,
                        ),
                    })
                    for option in clarification.options
                ]})
                plan = plan.model_copy(update={"clarification": clarification})
            options = self._sanitize_clarification_options(clarification.options, tool_context)
            card_text = "\n".join([
                clarification.prompt,
                *(f"{opt.label}\n{opt.description or ''}\n{opt.locked_definition}" for opt in options),
            ])
            # An unregistered concept the server already gave a way forward stays a named unanswered
            # item: the planner may not turn it into a card of invented thresholds (CRM-286 不做).
            server_owned = next(
                (
                    item for item in unanswered
                    if item.actions and item.reason == "unregistered_metric" and _card_covers(item.item, card_text)
                ),
                None,
            )
            if len(options) >= 2 and server_owned is None:
                # The card resolves the ambiguity it names; an item it never mentions stays unanswered,
                # without actions: a clarify card is the only interaction of its message.
                unresolved_by_card = tuple(
                    replace(item, actions=()) for item in unanswered if not _card_covers(item.item, card_text)
                )
                return replace(
                    self._build_clarification(
                        clarification.model_copy(update={"options": options}),
                        previous_context=previous_context, conversation_id=conversation_id,
                        team_id=tool_context.team_id, user_id=tool_context.user_id,
                    ),
                    limitations=tuple(limitations), unanswered=unresolved_by_card,
                    answer_status=AnswerStatus(
                        answered=0, unanswered=_count_items(unresolved_by_card), unnamed=int(unnamed), waiting=True,
                    ),
                )
            # Fewer than two executable candidates is not a choice: name the item, offer what runs,
            # and never fall back to an option-less "please confirm" sentence.
            name = self._ambiguity_name(request, question=question, targets=targets)
            actions, issued_more = self._issue_follow_ups(
                [(opt.label, opt.query_spec, self._metric_ops(opt.query_spec, opt.label)) for opt in options],
                conversation_id=conversation_id, tool_context=tool_context,
            )
            issued.update(issued_more)
            if options:
                unanswered = _attach_actions(unanswered, name, actions, reason="ambiguous_term")
            elif not any(item.item == name for item in unanswered):
                # Nothing executable to offer: still name the item, never an option-less sentence.
                unanswered = _attach_actions(unanswered, name, [], reason="unclear_condition")
        with_customer_context = request.purpose in {"attribution", "customer_context"}
        comparative = request.purpose == "attribution" or any(target.compare_period for target in targets)
        steps = _customer_context_steps(comparative) if with_customer_context else []
        if steps and on_step is not None:
            await on_step(list(steps))
        target_metric_count = sum(len(target.metrics) for target in targets)
        named_count = _count_items(unanswered)
        try:
            main, supplemental, executions, issued_targets = await self._answer_targets(
                plan.query_spec if plan is not None and plan.mode != "clarify" else None,
                targets, tool_context, limitations, unanswered, conversation_id=conversation_id,
            )
        except CRMQueryExecutionError:
            if steps and on_step is not None:
                await on_step([
                    replace(step, status="FAILED" if i == 0 else "SKIPPED") for i, step in enumerate(steps)
                ])
            raise
        issued.update(issued_targets)
        if main is None:
            if planner_failure is not None:
                raise planner_failure
            if not limitations and not unanswered and not unnamed:
                limitations.append("未能确定可查询的登记指标和口径；请补充需要的分析条件。")
            result = BIOrchestrationResult(kind="analytics")
        else:
            result = self._result_with_actions(
                main,
                tool_context=tool_context,
                conversation_id=conversation_id,
                previous_context=previous_context,
                supplemental=supplemental,
            )
        unanswered_count = _count_items(unanswered)
        status = None
        if unanswered_count or unnamed:
            status = AnswerStatus(
                answered=max(0, target_metric_count - (unanswered_count - named_count)),
                unanswered=unanswered_count, unnamed=int(unnamed),
            )
        result = replace(
            result, supplemental_result=supplemental, limitations=tuple(limitations), unanswered=tuple(unanswered),
            issued_refinements={**result.issued_refinements, **issued}, answer_status=status,
        )
        if with_customer_context:
            return await self._add_customer_context(
                result, question=question, comparative=comparative, allow_rank=executions < 2,
                steps=steps, tool_context=tool_context, on_step=on_step,
            )
        return result

    async def _answer_evidence(
        self,
        evidence: PaymentRateEvidence,
        tool_context: AgentToolContext,
        *,
        conversation_id: int,
        on_step: StepCallback | None,
    ) -> BIOrchestrationResult:
        """Answer a payment-rate attribution question with the server-owned evidence pack (CRM-287).

        Two registered queries replace the model's obligations: the monthly rate against the previous
        month, then the customers holding the largest overdue unpaid amounts. The cause is never judged;
        the last process step says so instead of reading activities or calling a model.
        """

        steps = [
            ProcessStepSnapshot(
                key, title,
                "COMPLETED" if key == ROUTE_STEP else "SKIPPED" if key == SKIPPED_STEP else "PENDING",
                SKIPPED_STEP_DESCRIPTION if key == SKIPPED_STEP else None,
            )
            for key, title in STEP_TITLES
        ]
        step_index = {key: index for index, (key, _) in enumerate(STEP_TITLES)}

        async def emit() -> None:
            if on_step is not None:
                await on_step(list(steps))

        async def on_submit(
            spec: CRMQuerySpec, status: Literal["RUNNING", "COMPLETED", "FAILED"], description: str | None,
        ) -> None:
            index = step_index[evidence.step_for(spec)]
            steps[index] = replace(steps[index], status=status, description=description)
            await emit()

        await emit()
        limitations: list[str] = []
        unanswered: list[UnansweredItem] = []
        issued: dict[str, IssuedRefinementRecord] = {}
        try:
            main, supplemental, _executions, issued_targets = await self._answer_targets(
                None, [evidence.trend_spec, evidence.overdue_spec], tool_context, limitations, unanswered,
                conversation_id=conversation_id, on_submit=on_submit,
            )
        except CRMQueryExecutionError:
            # Only a failed first submission raises: the second never ran.
            for index in (1, 2):
                if steps[index].status in ("PENDING", "RUNNING"):
                    steps[index] = replace(steps[index], status="FAILED" if index == 1 else "SKIPPED")
            await emit()
            raise
        issued.update(issued_targets)
        for index in (1, 2):
            if steps[index].status in ("PENDING", "RUNNING"):  # rejected before any submission
                steps[index] = replace(steps[index], status="FAILED")
        await emit()
        result = (
            BIOrchestrationResult(kind="analytics")
            if main is None
            else self._result_with_actions(
                main, tool_context=tool_context, conversation_id=conversation_id,
                previous_context=None, supplemental=supplemental,
            )
        )
        follow_ups: list[QueryRefinementAction] = []
        if result.analysis_context is not None:
            follow_ups, issued_follow_ups = self._issue_follow_ups(
                [
                    (label, spec, [RefinementPatchOp(op="set", target="dimension", key=group, display=label)])
                    for label, group, spec in follow_up_specs(evidence)
                ],
                conversation_id=conversation_id, tool_context=tool_context, base_context=result.analysis_context,
            )
            issued.update(issued_follow_ups)
        overdue = next(
            (
                item for item in (main, supplemental)
                if item is not None and item.resource == OVERDUE_RESOURCE and item.status == "SUCCESS"
            ),
            None,
        )
        row_notes = self._latest_activity_notes(overdue, tool_context) if overdue is not None else {}
        answered = sum(item is not None for item in (main, supplemental))
        status = AnswerStatus(answered=answered, unanswered=_count_items(unanswered), evidence=answered > 0)
        return replace(
            result, supplemental_result=supplemental, limitations=tuple(limitations), unanswered=tuple(unanswered),
            issued_refinements={**result.issued_refinements, **issued},
            suggested_actions=[*result.suggested_actions, *follow_ups],
            answer_status=status, evidence=evidence, row_notes=row_notes,
            process_steps=[step.to_dict() for step in steps],
        )

    @staticmethod
    def _latest_activity_notes(overdue: CRMAnalyticsResult, tool_context: AgentToolContext) -> dict[str, str]:
        """One factual line per listed customer: the date and summary of their latest activity."""

        refs = _ranked_customer_refs(overdue)
        notes = {ref.public_id: NO_ACTIVITY_TEXT for ref in refs}
        for activity in read_authorized_customer_activities(
            tool_context.db, team_id=tool_context.team_id, user_id=tool_context.user_id,
            permission_codes=tool_context.permission_codes, customer_refs=refs, limit_per_customer=1,
        ):
            # One activity per customer; a customer whose latest activity has no text keeps the placeholder.
            notes[activity.customer_ref.public_id] = latest_activity_text(activity.activity_date, activity.summary)
        return notes

    def _registry_nomination(
        self,
        request: BIRequest,
        *,
        question: str,
        previous_context: AnalysisContextState | None,
        targets: list[CRMQuerySpec],
        turn_period: BIPeriod | None,
        today: date,
        scope: Literal["accessible", "mine", "team"],
    ) -> _Nomination | None:
        """Validate the model's registered-term nomination; the server never matches words itself."""

        for nomination in request.ambiguities:
            entry = AMBIGUITY_REGISTRY.get(nomination.key.strip())
            phrase = nomination.phrase.strip()[:120]
            if entry is None or not phrase or phrase not in question:
                continue
            candidate_keys = {key for candidate in entry.candidates for key in candidate.metric_keys}
            locked = (
                previous_context.locked_definitions.get(entry.key)
                if previous_context is not None and entry.candidates else None
            )
            if locked is not None:
                # An earlier choice is consent for this term: answer with it instead of asking again.
                candidate = next(
                    (item for item in entry.candidates if locked in (item.locked_definition, item.value)), None,
                )
                covered = any({metric.key for metric in target.metrics} & candidate_keys for target in targets)
                if candidate is not None and not covered:
                    targets.append(
                        candidate.to_spec(self._registry, period=turn_period, today=today, scope=scope)
                    )
                return None
            # A target that only repeats a candidate is the model's guess at the term, not the user's choice.
            targets[:] = [
                target for target in targets
                if not {metric.key for metric in target.metrics} <= candidate_keys
            ]
            return _Nomination(entry=entry, phrase=phrase, locked=False)
        return None

    def _registry_options(
        self,
        entry: AmbiguityEntry,
        period: BIPeriod | None,
        today: date,
        scope: Literal["accessible", "mine", "team"],
        tool_context: AgentToolContext,
    ) -> list[BIClarificationOption]:
        """Server-authored card options: registered wording, this turn's period, validated for this viewer."""

        return self._sanitize_clarification_options(
            [
                BIClarificationOption(
                    value=candidate.value, label=candidate.label, description=candidate.definition,
                    locked_definition=candidate.locked_definition,
                    query_spec=candidate.to_spec(self._registry, period=period, today=today, scope=scope),
                )
                for candidate in entry.candidates
            ],
            tool_context,
        )

    def _metric_ops(self, spec: CRMQuerySpec, label: str) -> list[RefinementPatchOp]:
        theme = self._registry.get(spec.resource)
        return [
            RefinementPatchOp(
                op="set", target="metric", key=metric.key,
                display=label if index == 0 else _measure_label(theme, metric.key),
            )
            for index, metric in enumerate(spec.metrics)
        ]

    def _issue_follow_ups(
        self,
        entries: list[tuple[str, CRMQuerySpec, list[RefinementPatchOp]]],
        *,
        conversation_id: int,
        tool_context: AgentToolContext,
        # Bound context lets the host render the entry in the bottom action bar, not only in notices.
        base_context: AnalysisContextState | None = None,
    ) -> tuple[list[QueryRefinementAction], dict[str, IssuedRefinementRecord]]:
        """Issue up to three executable follow-ups as server-stored refinements; invalid ones never appear.

        A single entry gets a server-derived sibling (the same cut counted, or the same measure cut by
        amount band) so an unanswered item always offers at least two ways forward when the registry has one.
        """

        suggested: list[QueryRefinementAction] = []
        issued: dict[str, IssuedRefinementRecord] = {}
        expires_at = (datetime.now(UTC) + timedelta(seconds=REFINEMENT_TTL_SECONDS)).isoformat()
        accepted: list[CRMQuerySpec] = []

        def issue(batch: list[tuple[str, CRMQuerySpec, list[RefinementPatchOp]]]) -> None:
            for label, spec, ops in batch:
                if len(suggested) >= MAX_FOLLOW_UPS_PER_ITEM:
                    break
                try:
                    prepared = _validate_exact_spec(spec, self._registry, tool_context)
                except QueryPolicyError as exc:
                    logger.info("BI follow-up withheld: resource=%s code=%s", spec.resource, exc.error.code)
                    continue
                if any(
                    same_axes(prepared, done, self._registry)
                    and {metric.key for metric in prepared.metrics} == {metric.key for metric in done.metrics}
                    for done in accepted
                ):
                    continue
                accepted.append(prepared)
                action_id = f"ref_{uuid4().hex[:16]}"
                patch = RefinementPatch(ops=ops)
                issued[action_id] = IssuedRefinementRecord(
                    action_id=action_id, label=label, base_context=base_context, target_spec=prepared,
                    refinement_patch=patch, expires_at=expires_at, consumed_at=None,
                    conversation_id=conversation_id, team_id=tool_context.team_id, user_id=tool_context.user_id,
                )
                suggested.append(QueryRefinementAction(
                    action_id=action_id, type="query_refinement", label=label, refinement_patch=patch,
                ))

        issue(entries)
        if len(suggested) == 1 and (sibling := _sibling_follow_up(accepted[0], self._registry)) is not None:
            issue([sibling])
        return suggested, issued

    def _sees_any_theme(self, resources: list[CRMResource], tool_context: AgentToolContext) -> bool:
        return any(
            theme is not None and {theme.own_permission, theme.all_permission} & tool_context.permission_codes
            for theme in (self._registry.get(resource) for resource in resources)
        )

    def _ambiguity_name(
        self, request: BIRequest, *, question: str, targets: list[CRMQuerySpec],
    ) -> str:
        """The user's own words for an unregistered ambiguity the planner raised."""

        for entry in request.unresolved:
            phrase = entry.phrase.strip()
            if phrase and phrase in question:
                return phrase[:120]
        if targets:
            described = describe_request(targets[0], [m.key for m in targets[0].metrics], self._registry)
            return described.split("（", 1)[0][:120]
        return question.strip()[:120] or "这项要求"

    def _prepare_exact_spec_with_reason(
        self, spec: CRMQuerySpec, context: AgentToolContext,
    ) -> tuple[CRMQuerySpec | None, UnansweredReason | None]:
        try:
            return _validate_exact_spec(spec, self._registry, context), None
        except QueryPolicyError as exc:
            logger.info("BI answer target rejected: resource=%s code=%s", spec.resource, exc.error.code)
            return None, _policy_unanswered_reason(exc.error.code)

    def _prepare_exact_spec(self, spec: CRMQuerySpec, context: AgentToolContext) -> CRMQuerySpec | None:
        return self._prepare_exact_spec_with_reason(spec, context)[0]

    def _named_unanswered(
        self,
        request: BIRequest,
        *,
        question: str,
        unregistered: list[str],
        targets: list[CRMQuerySpec],
        turn_period: BIPeriod | None,
        today: date,
        conversation_id: int,
        tool_context: AgentToolContext,
    ) -> tuple[list[UnansweredItem], bool, dict[str, IssuedRefinementRecord]]:
        """Name unresolved requirements from the user's own words, classified by the server.

        Returns the named items (each with its executable follow-ups), whether any requirement stayed
        unnamed (counted by the answer status instead of being dropped silently), and the issued records.
        """
        items: list[UnansweredItem] = []
        seen: set[str] = set()
        unnamed = False
        issued: dict[str, IssuedRefinementRecord] = {}
        answered_texts = [
            describe_request(target, [metric.key for metric in target.metrics], self._registry)
            for target in targets
        ]
        answered_measures = [text.split("（", 1)[0] for text in answered_texts]

        def add(item: str, reason: UnansweredReason, actions: tuple[QueryRefinementAction, ...] = ()) -> None:
            name = item.strip()[:120]
            if not name or name in seen:
                return
            seen.add(name)
            items.append(UnansweredItem(item=name, reason=reason, actions=actions))

        candidates: list[tuple[str, UnansweredReason, list[BIRequestTarget]]] = []
        for entry in request.unresolved:
            phrase = entry.phrase.strip()
            if not phrase or phrase not in question:
                unnamed = True
                continue
            if any(phrase in text for text in answered_texts) or any(m in phrase for m in answered_measures):
                continue
            # The server decides: a phrase that is itself an unregistered key is unregistered,
            # a missing nomination is an unclear condition; permission and limits never come from the model.
            reason: UnansweredReason = (
                "unregistered_metric" if phrase in unregistered else (entry.reason or "unclear_condition")
            )
            candidates.append((phrase, reason, list(entry.follow_ups)))
        # A shorter fragment of another named item adds no information.
        for phrase, reason, follow_ups in candidates:
            if any(other != phrase and phrase in other for other, _, _ in candidates):
                continue
            actions: list[QueryRefinementAction] = []
            entries: list[tuple[str, CRMQuerySpec, list[RefinementPatchOp]]] = []
            for follow_up in follow_ups[:MAX_FOLLOW_UPS_PER_ITEM]:
                specs, _unknown = target_specs(
                    follow_up, self._registry, today=today, default_period=turn_period,
                )
                for spec in specs:
                    label = follow_up_label(spec, follow_up.period or turn_period, self._registry)
                    entries.append((label, spec, self._metric_ops(spec, label)))
            if entries:
                actions, issued_more = self._issue_follow_ups(
                    entries, conversation_id=conversation_id, tool_context=tool_context,
                )
                issued.update(issued_more)
            add(phrase, reason, tuple(actions))
        for key in unregistered:
            # Only the user's own wording names an item; an internal key is never displayed.
            if key in question:
                add(key, "unregistered_metric")
            else:
                unnamed = True
        return items, unnamed, issued

    def _exposed_context(
        self, context: AnalysisContextState | None, tool_context: AgentToolContext,
    ) -> AnalysisContextState | None:
        """Prior execution reaches inference only while it stays authorized; it is never consent.

        When the primary execution is no longer authorized, nothing is exposed even if the
        supplemental still is: the context's items describe the primary, so inheriting from it
        would misstate the analysis. The turn then starts without prior conditions.
        """

        if context is None or self._prepare_exact_spec(context.spec, tool_context) is None:
            return None
        if (
            context.supplemental_spec is not None
            and self._prepare_exact_spec(context.supplemental_spec, tool_context) is None
        ):
            return context.model_copy(update={"supplemental_spec": None})
        return context

    async def _answer_targets(
        self,
        planned: CRMQuerySpec | None,
        targets: list[CRMQuerySpec],
        context: AgentToolContext,
        limitations: list[str],
        unanswered: list[UnansweredItem],
        *,
        conversation_id: int,
        # Reports each submission's lifecycle so a caller can narrate its own process steps.
        on_submit: SubmitCallback | None = None,
    ) -> tuple[CRMAnalyticsResult | None, CRMAnalyticsResult | None, int, dict[str, IssuedRefinementRecord]]:
        results: list[CRMAnalyticsResult] = []
        submitted: list[CRMQuerySpec] = []
        covered: list[CRMQuerySpec] = []
        rejected: dict[tuple[int, str], UnansweredReason] = {}
        limited_keys: set[str] = set()
        unverified_keys: set[str] = set()
        service_failed = False
        budget_exhausted = False

        def missing(spec: CRMQuerySpec) -> list[CRMMetric]:
            answered = {
                metric.key for done in covered if same_axes(spec, done, self._registry) for metric in done.metrics
            }
            return [metric for metric in spec.metrics if metric.key not in answered]

        def approved(spec: CRMQuerySpec) -> CRMQuerySpec | None:
            prepared = self._prepare_exact_spec(spec, context)
            if prepared is None or any(_same_query(prepared, attempted, self._registry) for attempted in submitted):
                return None
            return prepared

        def rejection_reason(spec: CRMQuerySpec) -> UnansweredReason | None:
            if any(_same_query(spec, attempted, self._registry) for attempted in submitted):
                return None
            _, reason = self._prepare_exact_spec_with_reason(spec, context)
            return reason

        def best_pending() -> CRMQuerySpec | None:
            # The planner's narrowed candidate leads, so independent obligations that can share
            # one legal submission merge before either slot is spent. Splitting a target must
            # preserve its axes (including rank and the effective group cap).
            proposals: list[CRMQuerySpec] = []
            if planned is not None and planned.metrics:
                keys = {
                    metric.key for target in targets if same_axes(planned, target, self._registry)
                    for metric in target.metrics
                }
                pending = {metric.key for metric in missing(planned)}
                selected = [metric for metric in planned.metrics if metric.key in keys and metric.key in pending]
                narrowed = planned.model_copy(update={"metrics": selected})
                if (
                    selected and same_axes(planned, narrowed, self._registry)
                    and (spec := approved(narrowed)) is not None
                ):
                    proposals.append(spec)
            for target in targets:
                metrics = missing(target)
                if not metrics:
                    continue
                for subset in (metrics, *([metric] for metric in metrics if len(metrics) > 1)):
                    narrowed = target.model_copy(update={"metrics": subset, "projection": [m.key for m in subset]})
                    if not same_axes(target, narrowed, self._registry):
                        continue
                    if (spec := approved(narrowed)) is None:
                        reason = rejection_reason(narrowed)
                        if reason is not None:
                            for metric in subset:
                                rejected.setdefault((id(target), metric.key), reason)
                        continue
                    proposals.append(spec)
                    if subset is metrics:
                        break
            candidate = None
            for spec in proposals:
                if candidate is None:
                    candidate = spec
                    continue
                if not same_axes(candidate, spec, self._registry):
                    continue
                metrics_by_key = {m.key: m for m in (*candidate.metrics, *spec.metrics)}
                merged = candidate.model_copy(update={
                    "metrics": list(metrics_by_key.values()), "projection": list(metrics_by_key),
                })
                if same_axes(candidate, merged, self._registry) and (prepared := approved(merged)) is not None:
                    candidate = prepared
            return candidate

        failure: CRMQueryExecutionError | None = None
        while len(submitted) < 2 and (candidate := best_pending()) is not None:
            if results and _model_budget(context.deadline_at) <= 0:
                limitations.append("本次查询时间已用尽，未执行补充查询。")
                budget_exhausted = True
                break
            submitted.append(candidate)
            outcome: Literal["COMPLETED", "FAILED"] = "COMPLETED"
            if on_submit is not None:
                await on_submit(candidate, "RUNNING", None)
            try:
                result = await self._execute_aligned(candidate, context, limitations)
            except CRMQueryExecutionError as exc:
                outcome = "FAILED"
                logger.info("BI answer submission failed: resource=%s code=%s", candidate.resource, exc.error.code)
                if exc.error.code == "QUERY_LIMIT_EXCEEDED":
                    # The limited query keeps its slot and cap; only different validated work may
                    # use what remains of this request.
                    failure = failure or exc
                    limited_keys.update(metric.key for metric in candidate.metrics)
                    if on_submit is not None:
                        await on_submit(candidate, outcome, "超出查询上限，本次没有返回。")
                    if results:
                        break
                    continue
                if not results:
                    raise
                if exc.error.code in {"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE", "QUERY_EXECUTION_FAILED"}:
                    # A service failure is disclosed as a limitation, not as an unanswerable request.
                    service_failed = True
                    limitations.append("补充查询未在本次请求内完成，已保留查到的结果。")
                if on_submit is not None:
                    await on_submit(candidate, outcome, "查询没有完成，本次没有返回。")
                break
            if result is not None:
                results.append(result)
                covered.append(_coverage_spec(result, candidate))
            else:
                # The executor returned something the server cannot align with the submitted spec.
                unverified_keys.update(metric.key for metric in candidate.metrics)
                outcome = "FAILED"
            if on_submit is not None:
                await on_submit(
                    candidate, outcome, None if result is not None else "未能核对查询结果，本次没有返回。",
                )
        if failure is not None and not results:
            raise failure

        def classify(target: CRMQuerySpec, metrics: list[CRMMetric]) -> UnansweredReason:
            reasons = [rejected.get((id(target), metric.key)) for metric in metrics]
            if "permission_denied" in reasons:
                return "permission_denied"
            if "query_limit" in reasons:
                return "query_limit"
            if any(reason is not None for reason in reasons):
                return next(reason for reason in reasons if reason is not None)
            if any(metric.key in limited_keys for metric in metrics):
                return "query_limit"
            if budget_exhausted or len(submitted) >= 2 or failure is not None:
                return "query_limit"
            return "unclear_condition"

        issued: dict[str, IssuedRefinementRecord] = {}
        for target in targets:
            pending = missing(target)
            if not pending:
                continue
            description = describe_request(target, [metric.key for metric in pending], self._registry)
            reasons = [rejected.get((id(target), metric.key)) for metric in pending]
            reason = classify(target, pending)
            if any(item is not None for item in reasons) or not (
                service_failed or any(metric.key in unverified_keys for metric in pending)
            ):
                actions: list[QueryRefinementAction] = []
                if reason == "unclear_condition":
                    # A combination the registry cannot run still has executable neighbours; offer them.
                    actions, issued_more = self._issue_follow_ups(
                        _relaxations(target, self._registry),
                        conversation_id=conversation_id, tool_context=context,
                    )
                    issued.update(issued_more)
                unanswered.append(
                    UnansweredItem(item=description, reason=reason, actions=tuple(actions), count=len(pending)),
                )
                continue
            # Unverifiable executions and service failures are limitations, not unanswerable requests.
            limitations.append(f"未能按所请求的口径提供{description}；未用其他口径代替。")
        return (
            results[0] if results else None, results[1] if len(results) == 2 else None, len(submitted), issued,
        )

    async def _execute_aligned(
        self, spec: CRMQuerySpec, context: AgentToolContext, limitations: list[str],
    ) -> CRMAnalyticsResult | None:
        result = await self._executor.execute(spec, context)
        actual = result.executed_query
        # The compiler may coarsen a bounded trend, but no other change to axes is authorized.
        if actual.time_grain != spec.time_grain:
            if spec.time_grain is None or spec.time_field is None:
                return None
            compiler = AggregateCompiler(self._registry)
            theme = self._registry.get(spec.resource)
            assert theme is not None
            window = compiler._extract_window(theme, spec)
            if window is None or window.start is None or window.end_exclusive is None:
                return None
            if actual.time_grain != coarsen_grain(spec.time_grain, window.start, window.end_exclusive):
                return None
        if (
            result.resource != spec.resource or not actual.metrics
            or len({metric.key for metric in actual.metrics}) != len(actual.metrics)
            or any(metric not in spec.metrics for metric in actual.metrics)
            or actual.projection != spec.projection
            or not same_axes(spec, _coverage_spec(result, spec), self._registry)
        ):
            logger.warning("BI answer execution did not match the submitted spec: resource=%s", spec.resource)
            return None
        if actual.time_grain != spec.time_grain:
            assert actual.time_grain is not None
            description = describe_request(spec, [metric.key for metric in actual.metrics], self._registry)
            limitations.append(f"{description}超过时间分桶上限，已改为{_GRAIN_LABELS[actual.time_grain]}展示。")
        if any(warning.code == "RESULT_TRUNCATED" for warning in result.warnings):
            description = describe_request(spec, [metric.key for metric in actual.metrics], self._registry)
            limitations.append(f"{description}的分组结果已截断，仅展示查询返回的分组。")
        if result.provenance.scope_clipped:
            description = describe_request(spec, [metric.key for metric in actual.metrics], self._registry)
            reason = result.provenance.scope_clip_reason or "数据范围受权限限制，仅展示可见部分"
            limitations.append(f"{description}：{reason}。")
        if actual.group_by and actual.compare_period:
            if actual.time_grain is not None:
                limitations.append("分组趋势的对比仅覆盖本期返回的分组，不代表上期全部分组。")
            else:
                result = _without_unverified_categorical_comparison(result, self._registry, limitations)
        return result

    def _sanitize_clarification_options(
        self,
        options: list[BIClarificationOption],
        tool_context: AgentToolContext,
    ) -> list[BIClarificationOption]:
        valid: list[BIClarificationOption] = []
        seen: set[str] = set()
        for opt in options:
            if opt.value in seen:
                continue
            prepared = self._prepare_exact_spec(opt.query_spec, tool_context)
            if prepared is not None:
                seen.add(opt.value)
                valid.append(opt.model_copy(update={"query_spec": prepared}))
        return valid

    async def execute_spec(
        self,
        *,
        spec: CRMQuerySpec,
        tool_context: AgentToolContext,
        conversation_id: int,
        previous_context: AnalysisContextState | None = None,
        locked_definitions: dict[str, str] | None = None,
    ) -> BIOrchestrationResult:
        """Execute only the exact server-issued choice, without model calls or a fallback."""
        description = describe_request(spec, [m.key for m in spec.metrics], self._registry)
        try:
            prepared = _validate_exact_spec(spec, self._registry, tool_context)
        except QueryPolicyError as exc:
            reason = _policy_unanswered_reason(exc.error.code)
            return BIOrchestrationResult(
                kind="analytics", unanswered=(UnansweredItem(item=description, reason=reason),),
            )
        limitations: list[str] = []
        try:
            analytics_result = await self._execute_aligned(prepared, tool_context, limitations)
        except CRMQueryExecutionError as exc:
            if exc.error.code == "QUERY_LIMIT_EXCEEDED":
                return BIOrchestrationResult(
                    kind="analytics", unanswered=(UnansweredItem(item=description, reason="query_limit"),),
                )
            raise
        if analytics_result is None:
            limitations.append(f"未能核对所选口径的执行结果：{description}；未用其他口径代替。")
            return BIOrchestrationResult(kind="analytics", limitations=tuple(limitations))
        return replace(self._result_with_actions(
            analytics_result, tool_context=tool_context, conversation_id=conversation_id,
            previous_context=previous_context, locked_definitions=locked_definitions,
        ), limitations=tuple(limitations))

    def _result_with_actions(
        self,
        analytics_result: CRMAnalyticsResult,
        *,
        tool_context: AgentToolContext,
        conversation_id: int,
        previous_context: AnalysisContextState | None,
        locked_definitions: dict[str, str] | None = None,
        supplemental: CRMAnalyticsResult | None = None,
    ) -> BIOrchestrationResult:
        next_context = build_analysis_context(
            analytics_result.executed_query,
            previous=previous_context,
            locked_definitions=locked_definitions,
            supplemental=supplemental.executed_query if supplemental is not None else None,
            registry=self._registry,
        )
        suggested, issued, drilldown_ids, drilldown_template = build_refinement_actions(
            analytics_result,
            next_context,
            conversation_id=conversation_id,
            team_id=tool_context.team_id,
            user_id=tool_context.user_id,
            registry=self._registry,
            tool_context=tool_context,
        )
        return BIOrchestrationResult(
            kind="analytics",
            analytics_result=analytics_result,
            analysis_context=next_context,
            suggested_actions=suggested,
            issued_refinements=issued,
            drilldown_action_ids=drilldown_ids,
            drilldown_template=drilldown_template,
            process_steps=[
                {"key": "route", "title": "识别数据分析意图", "status": "COMPLETED"},
                {"key": "bi_execute", "title": "执行语义层聚合查询", "status": "COMPLETED"},
            ],
        )

    def _clarification_ranges(self, options: list[BIClarificationOption]) -> list[_ClarifyRange | None]:
        """Derive each option's closed execution window from its sanitized spec."""
        compiler = AggregateCompiler(self._registry)
        ranges: list[_ClarifyRange | None] = []
        for option in options:
            theme = self._registry.get(option.query_spec.resource)
            try:
                window = compiler._extract_window(theme, option.query_spec) if theme is not None else None
            except QueryPolicyError:
                window = None
            end = window.end_inclusive_date if window is not None else None
            if window is None or window.start is None or end is None or not window.is_closed:
                ranges.append(None)
                continue
            ranges.append((window.start.date(), end))
        return ranges

    def _inherited_conditions(self, option: BIClarificationOption, previous: AnalysisContextState | None) -> list[str]:
        """Name the prior predicates an option really carries, so the hint never contradicts the spec."""
        if previous is None:
            return []
        inherited: list[str] = []
        prior_specs = [spec for spec in (previous.spec, previous.supplemental_spec) if spec is not None]
        for flt in option.query_spec.filters:
            dim = _resolve_dimension(self._registry, option.query_spec.resource, flt.field)
            if dim is not None and dim[1].kind == "temporal":
                continue  # the time range is disclosed separately
            if any(flt in prior.filters for prior in prior_specs):
                label = dim[1].label if dim is not None else flt.field
                inherited.append(f"{label}={_format_filter_display(flt)}")
        return inherited

    def _build_clarification(
        self,
        clarification: BIClarificationPlan,
        *,
        previous_context: AnalysisContextState | None,
        conversation_id: int,
        team_id: int,
        user_id: int,
    ) -> BIOrchestrationResult:
        submit_action_id = f"clarify_{uuid4().hex[:16]}"
        expires_at = (datetime.now(UTC) + timedelta(seconds=CLARIFICATION_TTL_SECONDS)).isoformat()
        ranges = self._clarification_ranges(clarification.options)
        conditions = [self._inherited_conditions(opt, previous_context) for opt in clarification.options]
        hint = _clarification_hint(ranges, carries_conditions=any(conditions))
        present = {rng for rng in ranges if rng is not None}
        per_option = len(present) > 1 or (bool(present) and None in ranges)
        descriptions = [
            _clarification_description(opt, rng, per_option=per_option, conditions=conditions[idx])
            for idx, (opt, rng) in enumerate(zip(clarification.options, ranges, strict=True))
        ]
        interaction = InteractionBlock(
            id="b_interaction_1",
            type="interaction",
            interaction_id=submit_action_id,
            interaction_type="choice",
            business_action="bi_clarify",
            state="ACTIVE",
            prompt=clarification.prompt,
            hint=hint,
            options=[
                InteractionOption(value=opt.value, label=opt.label, description=descriptions[idx])
                for idx, opt in enumerate(clarification.options)
            ],
            selection_mode="single",
            min_selections=1,
            max_selections=1,
            submit_on_select=True,
            submit_action_id=submit_action_id,
        )
        issued_options = [
            opt.model_copy(update={"description": descriptions[idx]})
            for idx, opt in enumerate(clarification.options)
        ]
        record = IssuedClarificationRecord(
            submit_action_id=submit_action_id,
            ambiguity_key=clarification.ambiguity_key,
            title=hint,
            prompt=clarification.prompt,
            options=issued_options,
            base_context=previous_context,
            expires_at=expires_at,
            consumed_at=None,
            selected_value=None,
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
        )
        return BIOrchestrationResult(
            kind="clarification",
            interaction_block=interaction,
            issued_clarification=record,
            process_steps=[
                {"key": "route", "title": "识别数据分析意图", "status": "COMPLETED"},
                {"key": "bi_clarify", "title": "确认分析口径", "status": "WAITING"},
            ],
        )

    async def _add_customer_context(
        self,
        result: BIOrchestrationResult,
        *,
        question: str,
        comparative: bool,
        allow_rank: bool,
        steps: list[ProcessStepSnapshot],
        tool_context: AgentToolContext,
        on_step: StepCallback | None,
    ) -> BIOrchestrationResult:
        async def emit() -> None:
            if on_step is not None:
                await on_step(list(steps))

        main = result.analytics_result
        limitations = list(result.limitations)
        steps[0] = replace(steps[0], status="COMPLETED" if main is not None else "SKIPPED")
        steps[1] = replace(steps[1], status="SKIPPED")
        steps[2] = replace(steps[2], status="SKIPPED")
        steps[3] = replace(steps[3], status="SKIPPED")
        rank = None
        from app.services.agent.ui._bi_evidence import main_occupies_rank_slot

        refs = [] if comparative or main is None else _ranked_customer_refs(main)
        if (
            not refs and allow_rank and main is not None
            and main.status == "SUCCESS" and _model_budget(tool_context.deadline_at) > 0
            and not main_occupies_rank_slot(main)
            and (candidate := self._customer_rank_spec(main.executed_query)) is not None
            and not _same_query(candidate, main.executed_query, self._registry)
        ):
            steps[1] = replace(steps[1], status="RUNNING")
            await emit()
            try:
                if (approved := self._prepare_exact_spec(candidate, tool_context)) is None:
                    steps[1] = replace(steps[1], status="FAILED", description="未能按授权口径查询客户。")
                else:
                    rank = await self._execute_aligned(approved, tool_context, limitations)
                    if rank is not None and rank.status == "SUCCESS" and not self._rank_is_visible(rank, tool_context):
                        rank = None
                        limitations.append("无法核实所有客户均在可见范围内，未展示本期客户排名。")
                    status = "FAILED" if rank is None else "SKIPPED" if comparative else "COMPLETED"
                    steps[1] = replace(steps[1], status=status)
            except CRMQueryExecutionError as exc:
                logger.info("BI customer rank unavailable: code=%s", exc.error.code)
                rank = None
                limitations.append("未能按当前权限和查询条件核实客户排名。")
                steps[1] = replace(steps[1], status="FAILED", description="未能完成客户查询。")

        text = None
        if comparative:
            # The executor does not return aligned customer facts for both periods and, for
            # ratios, both components. A current-period rank is never evidence of contribution.
            message = "缺少与对比口径一致的两期客户数据，无法判断客户贡献或变化原因。"
            if rank is not None and rank.status == "SUCCESS":
                message += "本期客户排名仅供参考，不代表对指标变化的贡献。"
            limitations.append(message)
        else:
            if rank is not None:
                refs = _ranked_customer_refs(rank)
            if refs and _model_budget(tool_context.deadline_at) > 0:
                steps[2] = replace(steps[2], status="RUNNING")
                await emit()
                activities = read_authorized_customer_activities(
                    tool_context.db,
                    team_id=tool_context.team_id,
                    user_id=tool_context.user_id,
                    permission_codes=tool_context.permission_codes,
                    customer_refs=refs,
                )
                steps[2] = replace(steps[2], status="COMPLETED")
                if activities and _model_budget(tool_context.deadline_at) > 0:
                    steps[3] = replace(steps[3], status="RUNNING")
                    await emit()
                    try:
                        text = await self._synthesizer.synthesize(
                            tool_context.db, team_id=tool_context.team_id, question=question,
                            focus=None, activities=activities, deadline_at=tool_context.deadline_at,
                        )
                    except AssistantLLMError as exc:
                        logger.info("BI customer context synthesis failed: code=%s", exc.code)
                        steps[3] = replace(steps[3], status="FAILED")
                    else:
                        steps[3] = replace(steps[3], status="COMPLETED")
            if not text:
                limitations.append("未能提供客户跟进背景；仅保留可核对的查询结果。")

        await emit()
        return replace(
            result, attribution_entities=rank, attribution_text=text,
            limitations=tuple(limitations), process_steps=[step.to_dict() for step in steps],
        )

    def _rank_is_visible(self, result: CRMAnalyticsResult, context: AgentToolContext) -> bool:
        spec = result.executed_query
        base = self._registry.get(spec.resource)
        theme = self._registry.get("customer")
        if base is None or theme is None:
            return False
        # Check every row that could be published, not the capped activity lookup list.
        labels: dict[str, str] = {}
        for series in result.series:
            for bucket in series.buckets:
                ref = bucket.entity_ref
                if (ref is None or ref.resource != "customer"
                        or bucket.key != ref.public_id or bucket.label != ref.display_name):
                    return False
                if labels.setdefault(ref.public_id, ref.display_name) != ref.display_name:
                    return False
        budget_ms = min(DEFAULT_QUERY_BUDGET_MS, int(_model_budget(context.deadline_at) * 1000))
        if not labels or budget_ms <= 0:
            return False
        involved = AggregateCompiler(self._registry).involved_themes(spec)
        scope = resolve_scope(context, base, (*involved, theme), spec.scope)
        stmt = select(Customer.public_id, Customer.account_name).where(
            Customer.public_id.in_(sorted(labels)), apply_theme_scope(theme, scope),
        )
        rows = run_readonly_statement(context.db, stmt, budget_ms=budget_ms)
        scoped_labels = {str(key): str(name if name is not None else key)[:200] for key, name in rows}
        return labels == scoped_labels

    def _customer_rank_spec(self, spec: CRMQuerySpec) -> CRMQuerySpec | None:
        theme = self._registry.get(spec.resource)
        if theme is None:
            return None
        if (dim := theme.dimension("customer")) is not None and dim.entity == "customer":
            group = "customer"
        elif self._registry.resolve_path(spec.resource, "contract.customer") is not None:
            group = "contract.customer"
        else:
            return None

        # No ranking without the same current-period predicates and date basis.
        metric = spec.metrics[0]
        if (derived := theme.derived_metric(metric.key)) is not None and (num := theme.metric(derived.numerator)):
            metric = CRMMetric(key=num.key, operator=num.operator, field=num.field)
        candidate = spec.model_copy(update={
            "group_by": [group], "metrics": [metric], "projection": [group, metric.key],
            "time_grain": None, "compare_period": None, "time_field": None,
            "sorts": [], "top_n": MAX_ATTRIBUTION_CUSTOMERS, "chart_hint": "auto",
        })
        return candidate if time_basis(candidate, self._registry) == time_basis(spec, self._registry) else None


def _ranked_customer_refs(result: CRMAnalyticsResult) -> list[EntityRef]:
    if result.status != "SUCCESS":
        return []
    refs: dict[str, EntityRef] = {}
    for series in result.series:
        if series.role != "primary":
            continue
        for bucket in series.buckets:
            ref = bucket.entity_ref
            if ref is not None and ref.resource == "customer":
                refs.setdefault(ref.public_id, ref)
                if len(refs) == MAX_ATTRIBUTION_CUSTOMERS:
                    return list(refs.values())
    return list(refs.values())


def validate_issued_refinement(
    record: IssuedRefinementRecord | None,
    *,
    conversation_id: int,
    team_id: int,
    user_id: int,
    now: datetime | None = None,
) -> IssuedRefinementRecord:
    """Validate ownership, expiry, and single-use consumption of a QueryRefinementAction."""

    if record is None or (
        record.conversation_id != conversation_id
        or record.team_id != team_id
        or record.user_id != user_id
    ):
        raise BIActionValidationError("ACTION_INVALID", "该分析操作无效或无权执行。")
    if record.consumed_at is not None:
        raise BIActionValidationError("ACTION_ALREADY_CONSUMED", "该分析操作已执行过，请基于最新结果继续分析。")
    current_time = now or datetime.now(UTC)
    if current_time > datetime.fromisoformat(record.expires_at):
        raise BIActionValidationError("ACTION_EXPIRED", "该分析操作已过期，请重新发起分析。")
    return record


def validate_issued_clarification(
    record: IssuedClarificationRecord | None,
    *,
    value: str,
    conversation_id: int,
    team_id: int,
    user_id: int,
    now: datetime | None = None,
) -> tuple[IssuedClarificationRecord, BIClarificationOption]:
    """Validate ownership, expiry, single-use consumption, and option value of a BI clarification."""

    if record is None or (
        record.conversation_id != conversation_id
        or record.team_id != team_id
        or record.user_id != user_id
    ):
        raise BIActionValidationError("ACTION_INVALID", "该澄清操作无效或无权执行。")
    if record.consumed_at is not None:
        raise BIActionValidationError("ACTION_ALREADY_CONSUMED", "该口径选择已提交。")
    current_time = now or datetime.now(UTC)
    if current_time > datetime.fromisoformat(record.expires_at):
        raise BIActionValidationError("ACTION_EXPIRED", "该口径选择已过期，请重新提问。")
    option = next((opt for opt in record.options if opt.value == value), None)
    if option is None:
        raise BIActionValidationError("ACTION_INVALID", "所选口径选项无效。")
    return record, option
