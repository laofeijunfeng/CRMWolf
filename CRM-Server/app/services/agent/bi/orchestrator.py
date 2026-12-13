"""BI Analytics orchestration: planning, AnalysisContext, S5 clarification, S3 attribution, and refinements."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import and_, or_, select

from app.core.deps import view_scope_from_codes
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.schemas import (
    AnalyticsComparePeriod,
    CRMAnalyticsResult,
    CRMFilter,
    CRMQuerySpec,
    CRMResource,
    EntityRef,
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
from app.services.assistant.model_transport import AssistantModelTransport, team_model_credentials, team_output_mode

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.agent.bi.semantic_registry import SemanticRegistry
    from app.services.agent.tools.base import AgentToolContext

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


class BIContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AnalysisContextState(BIContractModel):
    """Persistent multi-turn BI analysis context stored per conversation."""

    context_id: str = Field(min_length=1, max_length=128)
    subject: str = Field(min_length=1, max_length=200)
    resource: CRMResource
    spec: CRMQuerySpec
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
    title: str = Field(min_length=1, max_length=200)
    prompt: str = Field(min_length=1, max_length=2000)
    options: list[BIClarificationOption] = Field(min_length=2, max_length=5)


class BIPlannerOutput(BIContractModel):
    mode: Literal["query", "clarify", "attribution"]
    query_spec: CRMQuerySpec | None = None
    clarification: BIClarificationPlan | None = None
    attribution_focus: str | None = Field(default=None, max_length=500)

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
    base_context: AnalysisContextState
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

    def to_dict(self) -> dict[str, object]:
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
    analysis_context: AnalysisContextState | None = None
    suggested_actions: list[QueryRefinementAction] = field(default_factory=list)
    issued_refinements: dict[str, IssuedRefinementRecord] = field(default_factory=dict)
    drilldown_action_ids: dict[str, str] = field(default_factory=dict)
    drilldown_template: DrilldownTemplate | None = None
    interaction_block: InteractionBlock | None = None
    issued_clarification: IssuedClarificationRecord | None = None
    attribution_text: str | None = None
    attribution_entities: CRMAnalyticsResult | None = None
    process_steps: list[dict[str, object]] = field(default_factory=list)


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
        dim = theme.dimension(flt.field) if theme is not None else None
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
        dim = theme.dimension(dim_key) if theme is not None else None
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
        locked_definitions=merged_locked,
        items=items,
        updated_at=timestamp,
    )


def build_refinement_actions(
    result: CRMAnalyticsResult,
    context: AnalysisContextState,
    *,
    conversation_id: int,
    team_id: int,
    user_id: int,
    registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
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

    suggested: list[QueryRefinementAction] = []
    issued: dict[str, IssuedRefinementRecord] = {}

    def _register(label: str, next_spec: CRMQuerySpec, ops: list[RefinementPatchOp]) -> str:
        action_id = f"ref_{uuid4().hex[:16]}"
        patch = RefinementPatch(ops=ops)
        issued[action_id] = IssuedRefinementRecord(
            action_id=action_id,
            label=label,
            base_context=context,
            target_spec=next_spec,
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
        suggested.append(
            QueryRefinementAction(
                action_id=action_id,
                type="query_refinement",
                label=label,
                refinement_patch=RefinementPatch(ops=ops),
            )
        )

    default_time_field = spec.time_field
    if default_time_field is None and theme is not None:
        temporal_keys = {d.key for d in theme.dimensions if d.kind == "temporal"}
        default_time_field = next((f.field for f in spec.filters if f.field in temporal_keys), None)
        if default_time_field is None:
            default_time_field = next((d.key for d in theme.dimensions if d.kind == "temporal"), None)

    # 1. Offer previous-period comparison if none active and time window is closed.
    if (
        spec.compare_period is None
        and result.provenance.time_window is not None
        and default_time_field is not None
    ):
        next_spec = spec.model_copy(
            update={"compare_period": "previous_period", "time_field": default_time_field}
        )
        _add_suggested(
            "对比上一周期",
            next_spec,
            [RefinementPatchOp(op="set", target="time_window", key="compare_period", display="对比上一周期")],
        )

    # 2. Offer monthly trend if not yet using a time_grain and theme has a temporal dimension.
    if spec.time_grain is None and default_time_field is not None:
        next_spec = spec.model_copy(
            update={
                "time_grain": "month",
                "time_field": default_time_field,
                "group_by": [],
                "chart_hint": "line",
            }
        )
        _add_suggested(
            "按月看趋势",
            next_spec,
            [RefinementPatchOp(op="set", target="time_window", key="time_grain", display="按月趋势")],
        )
    # 3. Offer grouping by a category dimension if not grouped yet.
    if not spec.group_by and theme is not None:
        category_dim = next((d for d in theme.dimensions if d.kind == "category"), None)
        if category_dim is not None:
            next_spec = spec.model_copy(
                update={"group_by": [category_dim.key], "time_grain": None, "chart_hint": "bar"}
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
        grouped_dim = theme.dimension(spec.group_by[0])
        entity_dim = next((d for d in theme.dimensions if d.kind == "entity"), None)
        if grouped_dim is not None and grouped_dim.kind == "category" and entity_dim is not None:
            drilldown_template = DrilldownTemplate(
                label=f"查看该{grouped_dim.label}下的{entity_dim.label}明细",
                dimension=entity_dim.key,
            )
            primary = result.series[0]
            for bucket in primary.buckets:
                if not bucket.key or bucket.key == "__null__":
                    continue
                filtered = [item for item in spec.filters if item.field != grouped_dim.key]
                filtered.append(CRMFilter(field=grouped_dim.key, operator="eq", value=bucket.key))
                next_spec = spec.model_copy(
                    update={
                        "filters": filtered,
                        "group_by": [entity_dim.key],
                        "chart_hint": "auto",
                    }
                )
                action_id = _register(
                    f"下钻 {bucket.label}",
                    next_spec,
                    [
                        RefinementPatchOp(op="set", target="filter", key=grouped_dim.key, display=bucket.label),
                        RefinementPatchOp(op="set", target="dimension", key=entity_dim.key, display=entity_dim.label),
                    ],
                )
                drilldown_action_ids[bucket.key] = action_id

    return suggested, issued, drilldown_action_ids, drilldown_template


def _theme_catalog_prompt(registry: SemanticRegistry) -> list[dict[str, object]]:
    catalog: list[dict[str, object]] = []
    for theme in registry.themes():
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
                    {"key": d.key, "label": d.label, "definition": d.definition}
                    for d in theme.derived_metrics
                ],
                "dimensions": [
                    {"key": d.key, "label": d.label, "kind": d.kind}
                    for d in theme.dimensions
                ],
            }
        )
    return catalog


BI_PLANNER_SYSTEM_PROMPT = """你是 CRMWolf 的 BI 分析规划器，只输出结构化 JSON（BIPlannerOutput），\
不执行查询也不编造数据。
你可以参考提供的 semantic_catalog（合法 resource/metrics/dimensions）、today（今天日期）和 \
active_analysis_context（上一轮已生效的分析条件与 locked_definitions）。

规划规则：
1. 只能使用 semantic_catalog 中已注册的 resource、metrics（operator 和 field 必须与目录完全一致，\
衍生指标 operator 填 "sum" 且 field 填 null）、dimensions。
2. 多轮增量追问：当存在 active_analysis_context 且用户是增量收窄/拆分/切换对比（如“只看华东”\
“按月拆开”“对比上月”），继承 active_analysis_context.spec 的其余条件，只改本轮变化的部分。
3. S5 歧义澄清（mode="clarify"）：
   - 当用户提问包含口径不明确的业务概念（例如“业绩”未说明是合同金额/已确认回款/赢单商机金额；\
“大单”未说明金额阈值；“最近”未说明近7天/近30天/本季度）且 active_analysis_context.locked_definitions \
中尚未锁定该口径，用户本轮也未明确指定口径时：
   - 必须输出 mode="clarify"，给出 2~4 个具体选项（clarification.options），每个选项提供清晰的 \
label、description、locked_definition 以及完整合法的 CRMQuerySpec。
   - 若 active_analysis_context.locked_definitions 已锁定该口径或用户已明确指定，不得再次澄清，\
直接输出 mode="query" 或 mode="attribution"。
4. S3 异常归因（mode="attribution"）：
   - 当用户追问原因/归因（如“为什么下降”“下滑原因是什么”“哪些客户拖慢了回款”），输出 mode="attribution"，\
query_spec 给出主指标查询（若涉及变化原因，优先带 compare_period="previous_period" 或按月趋势），\
并填写 attribution_focus。
5. 其他常规聚合查询（KPI、趋势、对比、分组排名、漏斗、占比）输出 mode="query" 及合法 query_spec\
（注意 projection 至少包含 1 个字段，如 ["id"]）。
6. 所有日期筛选使用 YYYY-MM-DD 格式，时间跨度不超过 366 天（按月趋势不超过 730 天）。"""


BI_ATTRIBUTION_SYSTEM_PROMPT = """你是 CRMWolf 的业务归因分析助手。
根据提供的定量异常摘要与真实客户跟进记录（customer_activities），生成一段简洁、客观的中文定性归因结论。
严格遵守以下规则：
1. 单一语义载体原则：KPI 金额、数量和环比数字已由图表和表格展示，正文中不要机械复述原始 KPI 数字或逐条抄写报表数值。
2. 严禁编造任何未在 customer_activities 中出现的客户名、事件或内部 ID（禁止出现 eref_/cust_/opp_/cnt_ 等标识）。
3. 仅提炼跟进记录中反映的真实业务原因（如预算审批延迟、技术评审阻塞、关键决策人变更、交付验收延期等）。
4. 若没有查到相关客户跟进记录，如实说明当前权限范围内暂无可用于归因的客户跟进记录，不要臆测。"""


def sanitize_attribution_text(text: str) -> str:
    """Strip any accidental internal identifier tokens from LLM attribution copy."""

    cleaned = _INTERNAL_ID_RE.sub("", text).strip()
    return cleaned or "当前权限范围内暂无可用于定性归因的客户跟进记录。"


class BIPlanner:
    """Structured LLM planner for BI analytics queries, S5 clarifications, and S3 attribution."""

    def __init__(self, transport: AssistantModelTransport | None = None) -> None:
        self._transport = transport or AssistantModelTransport()

    async def plan(
        self,
        db: Session,
        *,
        team_id: int,
        text: str,
        previous_context: AnalysisContextState | None,
        registry: SemanticRegistry = DEFAULT_SEMANTIC_REGISTRY,
    ) -> BIPlannerOutput:
        host, key, model = team_model_credentials(db, team_id)
        remaining = attempt_budget_remaining()
        payload: dict[str, object] = {
            "today": date.today().isoformat(),
            "user_question": text,
            "semantic_catalog": _theme_catalog_prompt(registry),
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
            timeout_seconds=ATTEMPT_DEADLINE_SECONDS if remaining is None else remaining,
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
    ) -> str:
        if not activities:
            return "当前权限范围内暂无关联异常客户的近期跟进记录，暂无法给出定性归因。"
        host, key, model = team_model_credentials(db, team_id)
        remaining = attempt_budget_remaining()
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
            timeout_seconds=ATTEMPT_DEADLINE_SECONDS if remaining is None else remaining,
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
        previous_context: AnalysisContextState | None = None,
        on_step: StepCallback | None = None,
    ) -> BIOrchestrationResult:
        plan = await self._planner.plan(
            tool_context.db,
            team_id=tool_context.team_id,
            text=text,
            previous_context=previous_context,
            registry=self._registry,
        )
        if plan.mode == "clarify" and plan.clarification is not None:
            return self._build_clarification(
                plan.clarification,
                previous_context=previous_context,
                conversation_id=conversation_id,
                team_id=tool_context.team_id,
                user_id=tool_context.user_id,
            )

        assert plan.query_spec is not None
        if plan.mode == "attribution":
            return await self._run_attribution(
                text=text,
                focus=plan.attribution_focus,
                spec=plan.query_spec,
                tool_context=tool_context,
                conversation_id=conversation_id,
                previous_context=previous_context,
                on_step=on_step,
            )

        return await self.execute_spec(
            spec=plan.query_spec,
            tool_context=tool_context,
            conversation_id=conversation_id,
            previous_context=previous_context,
        )

    async def execute_spec(
        self,
        *,
        spec: CRMQuerySpec,
        tool_context: AgentToolContext,
        conversation_id: int,
        previous_context: AnalysisContextState | None = None,
        locked_definitions: dict[str, str] | None = None,
    ) -> BIOrchestrationResult:
        """Deterministically execute a validated CRMQuerySpec (S1/S2/S4, refinements, clarification)."""

        analytics_result = await self._executor.execute(spec, tool_context)
        next_context = build_analysis_context(
            analytics_result.executed_query,
            previous=previous_context,
            locked_definitions=locked_definitions,
            registry=self._registry,
        )
        suggested, issued, drilldown_ids, drilldown_template = build_refinement_actions(
            analytics_result,
            next_context,
            conversation_id=conversation_id,
            team_id=tool_context.team_id,
            user_id=tool_context.user_id,
            registry=self._registry,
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
        interaction = InteractionBlock(
            id="b_interaction_1",
            type="interaction",
            interaction_id=submit_action_id,
            interaction_type="choice",
            business_action="bi_clarify",
            state="ACTIVE",
            prompt=clarification.prompt,
            hint=clarification.title,
            options=[
                InteractionOption(
                    value=opt.value,
                    label=opt.label,
                    description=opt.description,
                )
                for opt in clarification.options
            ],
            selection_mode="single",
            min_selections=1,
            max_selections=1,
            submit_on_select=True,
            submit_action_id=submit_action_id,
        )
        record = IssuedClarificationRecord(
            submit_action_id=submit_action_id,
            ambiguity_key=clarification.ambiguity_key,
            title=clarification.title,
            prompt=clarification.prompt,
            options=clarification.options,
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
            analysis_context=previous_context,
            interaction_block=interaction,
            issued_clarification=record,
            process_steps=[
                {"key": "route", "title": "识别数据分析意图", "status": "COMPLETED"},
                {"key": "bi_clarify", "title": "确认分析口径", "status": "WAITING"},
            ],
        )

    async def _run_attribution(
        self,
        *,
        text: str,
        focus: str | None,
        spec: CRMQuerySpec,
        tool_context: AgentToolContext,
        conversation_id: int,
        previous_context: AnalysisContextState | None,
        on_step: StepCallback | None,
    ) -> BIOrchestrationResult:
        steps = [
            ProcessStepSnapshot(key="quant_primary", title="查询核心指标与周期对比", status="RUNNING"),
            ProcessStepSnapshot(key="quant_drilldown", title="定位异常贡献客户", status="PENDING"),
            ProcessStepSnapshot(key="qual_activities", title="关联客户跟进记录", status="PENDING"),
            ProcessStepSnapshot(key="synthesize", title="生成定性归因结论", status="PENDING"),
        ]

        async def _emit() -> None:
            if on_step is not None:
                await on_step(list(steps))

        await _emit()
        primary_result = await self._executor.execute(spec, tool_context)
        steps[0] = ProcessStepSnapshot(key="quant_primary", title="查询核心指标与周期对比", status="COMPLETED")
        steps[1] = ProcessStepSnapshot(key="quant_drilldown", title="定位异常贡献客户", status="RUNNING")
        await _emit()

        entity_result: CRMAnalyticsResult | None = None
        customer_refs: list[EntityRef] = []
        theme = self._registry.get(spec.resource)
        customer_dim = theme.dimension("customer") if theme is not None else None
        if customer_dim is not None and customer_dim.kind == "entity":
            drill_spec = spec.model_copy(
                update={
                    "group_by": ["customer"],
                    "time_grain": None,
                    "compare_period": None,
                    "top_n": MAX_ATTRIBUTION_CUSTOMERS,
                    "chart_hint": "auto",
                }
            )
            entity_result = await self._executor.execute(drill_spec, tool_context)
            if entity_result.series:
                for bucket in entity_result.series[0].buckets:
                    if bucket.entity_ref is not None and bucket.entity_ref.resource == "customer":
                        customer_refs.append(bucket.entity_ref)
                    if len(customer_refs) >= MAX_ATTRIBUTION_CUSTOMERS:
                        break
        elif primary_result.series:
            for bucket in primary_result.series[0].buckets:
                if bucket.entity_ref is not None and bucket.entity_ref.resource == "customer":
                    customer_refs.append(bucket.entity_ref)
                if len(customer_refs) >= MAX_ATTRIBUTION_CUSTOMERS:
                    break

        steps[1] = ProcessStepSnapshot(key="quant_drilldown", title="定位异常贡献客户", status="COMPLETED")
        steps[2] = ProcessStepSnapshot(key="qual_activities", title="关联客户跟进记录", status="RUNNING")
        await _emit()

        activities = read_authorized_customer_activities(
            tool_context.db,
            team_id=tool_context.team_id,
            user_id=tool_context.user_id,
            permission_codes=tool_context.permission_codes,
            customer_refs=customer_refs,
        )
        steps[2] = ProcessStepSnapshot(key="qual_activities", title="关联客户跟进记录", status="COMPLETED")
        steps[3] = ProcessStepSnapshot(key="synthesize", title="生成定性归因结论", status="RUNNING")
        await _emit()

        attribution_text = await self._synthesizer.synthesize(
            tool_context.db,
            team_id=tool_context.team_id,
            question=text,
            focus=focus,
            activities=activities,
        )
        steps[3] = ProcessStepSnapshot(key="synthesize", title="生成定性归因结论", status="COMPLETED")
        await _emit()

        next_context = build_analysis_context(
            primary_result.executed_query,
            previous=previous_context,
            registry=self._registry,
        )
        suggested, issued, drilldown_ids, drilldown_template = build_refinement_actions(
            primary_result,
            next_context,
            conversation_id=conversation_id,
            team_id=tool_context.team_id,
            user_id=tool_context.user_id,
            registry=self._registry,
        )
        return BIOrchestrationResult(
            kind="analytics",
            analytics_result=primary_result,
            analysis_context=next_context,
            suggested_actions=suggested,
            issued_refinements=issued,
            drilldown_action_ids=drilldown_ids,
            drilldown_template=drilldown_template,
            attribution_text=attribution_text,
            attribution_entities=entity_result,
            process_steps=[step.to_dict() for step in steps],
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
