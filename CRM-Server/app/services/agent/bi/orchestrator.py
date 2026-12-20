"""BI analytics for server-issued actions: caliber cards for registered ambiguous terms, the model-free
re-execution of an issued spec (ADR 0011 §2) and the refinements that execution issues. Nothing here plans a query
or reads follow-ups: the loop does both."""
# ruff: noqa: RUF001 -- Chinese prompts and user-facing copy use native punctuation.

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.services.agent.bi.compiler import MAX_BUCKETS, MAX_SERIES, AggregateCompiler, coarsen_grain
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.bi.spec_semantics import (
    _dimension,
    _resolve_dimension,
    _trend_group_cap,
    describe_request,
    same_axes,
    series_demand,
    supports_sort,
    time_basis,
)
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

if TYPE_CHECKING:

    from app.services.agent.bi.attribution_evidence import PaymentRateEvidence
    from app.services.agent.bi.semantic_registry import (
        DimensionDefinition,
        SemanticRegistry,
        ThemeDefinition,
    )
    from app.services.agent.tools.base import AgentToolContext

logger = logging.getLogger(__name__)

REFINEMENT_TTL_SECONDS = 30 * 60
CLARIFICATION_TTL_SECONDS = 30 * 60
MAX_SUGGESTED_REFINEMENTS = 3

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

UnansweredReason = Literal["unclear_condition", "permission_denied", "query_limit"]
UNANSWERED_REASON_TEXT: dict[UnansweredReason, str] = {
    "unclear_condition": "「{item}」的条件组合没有可用的登记口径，所以没有给出数字。",
    "permission_denied": "没有「{item}」的查看权限。",
    "query_limit": "「{item}」超出查询上限，本次没有返回。",
}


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


def _coverage_spec(result: CRMAnalyticsResult, submitted: CRMQuerySpec) -> CRMQuerySpec:
    """Use the requested grain for coverage only after verifying compiler coarsening."""
    actual = result.executed_query
    return actual if actual.time_grain == submitted.time_grain else actual.model_copy(
        update={"time_grain": submitted.time_grain},
    )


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


class BIAnalyticsOrchestrator:
    """Executes server-issued BI specs and issues caliber cards; it never calls a model."""

    def __init__(
        self,
        *,
        executor: BIAnalyticsExecutor | None = None,
        registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
    ) -> None:
        self._executor = executor or BIAnalyticsExecutor(registry=registry)
        self._registry = registry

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
