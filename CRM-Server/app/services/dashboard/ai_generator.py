# ruff: noqa: RUF001, E501 -- Chinese user-facing copy and LLM instructions use native punctuation.
"""AI natural-language chart generator & shared DashboardWidgetConfig normalizer (CRM-315).

Strict product & security boundaries:
- The LLM NEVER executes SQL, NEVER invents numbers, and NEVER sees objects/fields outside the
  current user's RBAC scope.
- Every LLM-produced config passes deterministic server-side normalization (products, stages,
  members, enum labels, aliases), schema validation, RBAC permission checks, and live dry-run
  execution through ``DashboardQueryEngine.execute_query``.
- Registered ambiguous terms (e.g. 「业绩」 without a concrete metric) or out-of-scope requests
  never guess; they return explicit reasons and clickable rewrite suggestions.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models.product import Product
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.dashboard import (
    CURRENT_USER_SENTINEL,
    DashboardAIGenerateResponse,
    DashboardFilterCondition,
    DashboardFilterGroup,
    DashboardGlobalFilters,
    DashboardObjectMeta,
    DashboardWidgetConfig,
)
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY, ambiguity_catalog
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.model_transport import (
    AssistantLLMError,
    AssistantModelTransport,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)
from app.services.dashboard.query_engine import (
    DATE_PRESET_OPTIONS,
    ENUM_VALUE_LABELS,
    dashboard_query_engine,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_AI_GENERATE_TIMEOUT_SECONDS = 30.0
_VALID_DATE_PRESETS: frozenset[str] = frozenset(key for key, _ in DATE_PRESET_OPTIONS)

_ANALYSIS_MODE_LABELS: dict[str, str] = {
    "current_distribution": "现状分布",
    "conversion_funnel": "转化漏斗",
    "stage_duration": "阶段停留天数",
    "stage_advancement": "阶段推进量",
    "historical_snapshot": "历史快照趋势",
}

_STANDARD_METRIC_ALIASES: dict[tuple[str, str], str] = {
    ("contract", "contract_amount"): "contract_total_amount",
    ("contract", "signed_amount"): "contract_total_amount",
    ("payment", "payment_amount"): "confirmed_payment_amount",
    ("opportunity", "pipeline_amount"): "open_opportunity_amount",
}

_CONCRETE_METRIC_KEYWORDS: tuple[str, ...] = (
    "合同额",
    "合同金额",
    "合同数",
    "签约额",
    "签约金额",
    "签约数",
    "回款额",
    "回款金额",
    "回款率",
    "回款计划",
    "实收",
    "到账",
    "商机金额",
    "商机数",
    "赢单金额",
    "赢单额",
    "赢单数",
    "赢单率",
    "输单数",
    "开票额",
    "开票金额",
    "发票金额",
    "发票数",
    "线索数",
    "跟进次数",
    "跟进数",
    "客户数",
    "转化漏斗",
    "漏斗",
    "停留天数",
    "停留时长",
    "阶段推进",
    "历史快照",
    "快照",
    "在途存量",
)

_SELF_ALIASES: frozenset[str] = frozenset(
    {
        CURRENT_USER_SENTINEL,
        "我",
        "本人",
        "我自己",
        "我的",
        "当前用户",
        "当前登录人",
        "me",
        "self",
        "current_user",
    }
)


class AIChartDraftOutput(BaseModel):
    """Closed structured output returned by the LLM for Channel 1 template AI generation."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "ambiguous", "unsupported", "permission_denied"]
    title: str | None = Field(default=None, max_length=120)
    config: DashboardWidgetConfig | None = None
    reason: str | None = Field(default=None, max_length=500)
    suggestions: list[str] = Field(default_factory=list, max_length=5)


@dataclass(frozen=True)
class ConfigNormalizationResult:
    ok: bool
    status: Literal["ok", "ambiguous", "unsupported", "permission_denied"]
    config: DashboardWidgetConfig | None = None
    reason: str | None = None
    suggestions: tuple[str, ...] = ()


_AI_CHART_SYSTEM_PROMPT = """你是 CRMWolf 数据看板的图表配置翻译器。你只把用户的中文自然语言需求翻译为严格符合系统规范的 JSON，绝不编造数字，绝不使用未登记对象、字段、维度或筛选算子。

输出 JSON 结构（仅允许以下字段）：
{
  "status": "ok" | "ambiguous" | "unsupported" | "permission_denied",
  "title": "简短中文图表标题（status=ok 时必填，≤30字）",
  "config": { DashboardWidgetConfig 对象（status=ok 时必填） },
  "reason": "简洁中文原因（非 ok 时必填）",
  "suggestions": ["2到3个可直接点击重生成的明确中文问法（非 ok 时提供）"]
}

核心规则：
1. 只能从 payload.objects 中选择对象、字段、维度、标准指标、分析方式与阶段轨道。
2. 若用户问的对象在 payload.denied_objects 中，返回 status="permission_denied"，说明缺少该对象的查看权限，不要返回 config。
3. 若用户问题超出 CRM 业务范围（如天气、股市、竞品公开财报）、涉及系统未登记指标（如客户健康度、员工满意度、NPS），或超出 5 类分析方式（现状分布 current_distribution、转化漏斗 conversion_funnel、阶段停留 stage_duration、阶段推进 stage_advancement、历史快照 historical_snapshot），返回 status="unsupported" 并给出 2-3 个系统支持的替代问法。
4. 若用户说法有明显口径歧义（如只说「业绩」未指明是合同签约额、已确认回款额还是赢单商机金额），绝不乱猜，返回 status="ambiguous" 并给出 2-3 个明确口径的改问建议。
5. 5 类分析方式选型：
   - 现状分布（current_distribution）：总量、趋势、分布对比、占比、按产品/负责人/状态堆叠；chart_type 可选 kpi/bar/line/donut/horizontal_bar。
     - 涉及按产品/负责人/状态堆叠时，设置 secondary_dimension（如 "product_id"）且 stacked=true，chart_type="bar"。
     - 涉及目标线（如「加一条 400 万目标线」），设置 target_value=4000000（以元为单位的纯数值），不要在 title 外编造其他字段。
     - 「已签署合同」对 contract 对象使用 filters: [{"field": "status", "operator": "eq", "value": "SIGNED"}]（服务端会自动合并 SIGNED 与 EFFECTIVE）。
     - 相对时间优先使用 relative_period（payload.date_presets 中的 key，如 this_year / last_6_months / this_month / this_quarter）；「今年下半年」「今年上半年」或具体起止日期使用 between，value 为 ["YYYY-MM-DD", "YYYY-MM-DD"]（参考 payload.calendar_anchors）。
     - 提到「我的」「我负责的」时，在 owner_id 筛选上使用 value="__CURRENT_USER__"。
   - 转化漏斗（conversion_funnel）：阶段转化、步进转化率、漏斗；chart_type 默认 "funnel"（也可选 bar/kpi），填写 stage_field（默认轨道 key）、stage_keys（前序阶段，不含终态）、funnel_terminal_stage（单一终态，不可同时选 won 与 lost）。
   - 阶段停留天数（stage_duration）：停留时长、卡点、滞留天数；chart_type 默认 "horizontal_bar"，填写 stage_field、stage_keys、dwell_agg（avg/max/min）、dwell_only_active（是否仅看当前仍在阶段中）。
   - 阶段推进量（stage_advancement）：每周/每月/每季新进入某阶段的数量或金额；chart_type 默认 "bar"（或 "line"），填写 stage_field、stage_keys（目标进入阶段）、time_grain（week/month/quarter）、metric_op/metric_field，可开 compare_previous。
   - 历史快照趋势（historical_snapshot）：历史存量、历史月末在途、每日留底趋势；chart_type 默认 "line"（或 "bar"），填写 time_grain、metric_op/metric_field、snapshot_split_mode（none/historical_status/current_status）。
6. 产品筛选使用 payload.products 中的 id（public_id），不要编造 ID。
7. 只输出纯 JSON，不要 Markdown 代码块或额外解释文字。"""


def _calendar_anchors(today: date) -> dict[str, object]:
    y = today.year
    q = (today.month - 1) // 3 + 1
    q_start_month = (q - 1) * 3 + 1
    q_end_month = q_start_month + 2
    q_end_day = 31 if q_end_month in (3, 12) else 30
    return {
        "today": today.isoformat(),
        "this_year": [f"{y}-01-01", f"{y}-12-31"],
        "this_year_h1": [f"{y}-01-01", f"{y}-06-30"],
        "this_year_h2": [f"{y}-07-01", f"{y}-12-31"],
        "last_year": [f"{y - 1}-01-01", f"{y - 1}-12-31"],
        "this_quarter": [f"{y}-{q_start_month:02d}-01", f"{y}-{q_end_month:02d}-{q_end_day:02d}"],
    }


def _load_team_products(db: Session, team_id: int) -> list[tuple[int, str, str, bool]]:
    rows = (
        db.query(Product.id, Product.public_id, Product.name, Product.is_active)
        .filter(Product.team_id == team_id)
        .order_by(Product.is_active.desc(), Product.id.asc())
        .all()
    )
    return [(int(r[0]), str(r[1]), str(r[2] or "").strip(), bool(r[3])) for r in rows]


def _load_team_members(db: Session, team_id: int, current_user_id: int) -> list[dict[str, object]]:
    rows = (
        db.query(User.id, User.name, User.email)
        .join(UserTeam, UserTeam.user_id == User.id)
        .filter(UserTeam.team_id == team_id)
        .order_by(User.id.asc())
        .all()
    )
    return [
        {
            "id": str(int(uid)),
            "name": str(uname or uemail or f"成员#{uid}").strip(),
            "is_me": int(uid) == current_user_id,
        }
        for uid, uname, uemail in rows
    ]


def build_compact_dashboard_chart_catalog(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    include_members: bool = False,
) -> dict[str, object]:
    """Compact, RBAC-trimmed catalog of dashboard chart capabilities for LLM prompts (AD-1)."""

    meta_objects = dashboard_query_engine.build_object_metadata(db, team_id, user_id, permission_codes)
    viewable: list[dict[str, object]] = []
    denied: list[dict[str, str]] = []
    for obj in meta_objects:
        if not obj.can_view:
            denied.append({"key": obj.key, "label": obj.label})
            continue
        item: dict[str, object] = {
            "key": obj.key,
            "label": obj.label,
            "business_date": obj.business_date,
            "supports_product_split": obj.supports_product_split,
            "supported_analysis_modes": list(obj.supported_analysis_modes),
            "aggregable_fields": [
                {"key": f.key, "label": f.label, "kind": f.kind}
                for f in obj.fields
                if f.aggregable
            ],
            "standard_metrics": [
                {"key": m.key, "label": m.label, "definition": m.definition}
                for m in obj.standard_metrics
            ],
            "dimensions": [
                {
                    "key": d.key,
                    "label": d.label,
                    "temporal": d.temporal,
                    **({"options": [o.value for o in d.options]} if d.options else {}),
                }
                for d in obj.dimensions
            ],
            "filterable_fields": [
                {
                    "key": f.key,
                    "label": f.label,
                    "kind": f.kind,
                    "ops": list(f.filter_ops),
                    **({"options": {o.value: o.label for o in f.options}} if f.options else {}),
                }
                for f in obj.fields
                if f.filterable
            ],
        }
        if obj.stage_tracks:
            item["stage_tracks"] = [
                {
                    "key": t.key,
                    "label": t.label,
                    "stages": [{"key": s.key, "label": s.label} for s in t.stages],
                    "terminals": [
                        {"key": s.key, "label": s.label, "polarity": s.terminal_polarity}
                        for s in t.terminals
                    ],
                    "default_stage_keys": list(t.default_stage_keys),
                    "default_terminal_key": t.default_terminal_key,
                }
                for t in obj.stage_tracks
            ]
        if obj.supports_historical_snapshot:
            item["snapshot_start_date"] = obj.snapshot_start_date
        viewable.append(item)

    products = [
        {"id": pub_id, "name": name}
        for _, pub_id, name, is_active in _load_team_products(db, team_id)
        if is_active and name
    ]
    payload: dict[str, object] = {
        "objects": viewable,
        "denied_objects": denied,
        "products": products[:50],
        "date_presets": [{"key": k, "label": lbl} for k, lbl in DATE_PRESET_OPTIONS],
        "calendar_anchors": _calendar_anchors(business_today()),
    }
    if include_members:
        payload["members"] = _load_team_members(db, team_id, user_id)[:50]
    return payload


def _precheck_registered_ambiguity(prompt: str) -> DashboardAIGenerateResponse | None:
    """Deterministic pre-check for registered ambiguous / unregistered concepts (AD-4)."""

    cleaned = prompt.strip()
    if not cleaned:
        return DashboardAIGenerateResponse(
            status="unsupported",
            reason="请先输入想生成的图表描述。",
            suggestions=["按月看今年各产品已签署合同额，加 400 万目标线", "查看商机阶段转化漏斗"],
        )
    has_concrete_metric = any(kw in cleaned for kw in _CONCRETE_METRIC_KEYWORDS)
    if any(term in cleaned for term in ("跟进评分", "活动均分", "有效跟进率", "有效跟进")):
        return DashboardAIGenerateResponse(
            status="unsupported",
            reason="跟进评分与有效率指标已下线，系统不再对跟进记录打分；可以改看下面这些跟进统计图表：",
            suggestions=[
                "按活动类型统计本月跟进数",
                "按周看近30天团队跟进趋势",
                "按负责人统计本月跟进数排行",
            ],
        )
    if "健康度" in cleaned and not has_concrete_metric:
        entry = AMBIGUITY_REGISTRY.get("health")
        term = entry.term if entry else "健康度"
        return DashboardAIGenerateResponse(
            status="unsupported",
            reason=f"CRM 暂未登记「{term}」指标，不会编造评分；可以改看下面这些系统支持的图表：",
            suggestions=[
                "按客户状态统计客户数量分布",
                "按月看今年已确认回款额趋势",
                "按月看今年赢单商机金额",
            ],
        )
    if "业绩" in cleaned and not has_concrete_metric:
        return DashboardAIGenerateResponse(
            status="ambiguous",
            reason="「业绩」存在多种常见统计口径，请先点击下方明确口径重新生成：",
            suggestions=[
                "按月看今年已签署合同额",
                "按月看今年已确认回款额",
                "按月看今年赢单商机金额",
            ],
        )
    return None


def _resolve_single_product(
    raw: object,
    products: list[tuple[int, str, str, bool]],
) -> tuple[str | None, str | None, list[str]]:
    """Resolve raw product ID or Chinese name to canonical public_id.

    Returns ``(public_id, error_kind, suggestions)`` where error_kind is None | "ambiguous" | "not_found".
    """

    text = str(raw).strip()
    if not text:
        return None, "not_found", []
    # 1. Exact public_id or integer id match (including inactive products for historical refs)
    for pid, pub_id, _, _ in products:
        if text == pub_id or (text.isdigit() and int(text) == pid):
            return pub_id, None, []
    # 2. Exact name match (prefer active products)
    active = [row for row in products if row[3]]
    exact_active = [row for row in active if row[2].lower() == text.lower()]
    if len(exact_active) == 1:
        return exact_active[0][1], None, []
    if len(exact_active) > 1:
        return None, "ambiguous", [row[2] for row in exact_active[:3]]
    # 3. Substring match on active products
    partial = [row for row in active if text.lower() in row[2].lower() or row[2].lower() in text.lower()]
    if len(partial) == 1:
        return partial[0][1], None, []
    if len(partial) > 1:
        return None, "ambiguous", [row[2] for row in partial[:3]]
    return None, "not_found", [row[2] for row in active[:3]]


def _resolve_stage_token(
    raw: str,
    stage_lookup: dict[str, str],
) -> str | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned in stage_lookup:
        return stage_lookup[cleaned]
    lower = cleaned.lower()
    for key_or_label, canonical in stage_lookup.items():
        if key_or_label.lower() == lower:
            return canonical
    return None

_ENUM_SYNONYMS: dict[tuple[str, str], dict[str, str]] = {
    ("contract", "status"): {
        "已生效": "EFFECTIVE",
        "生效中": "EFFECTIVE",
        "生效": "EFFECTIVE",
        "待审批": "PENDING_REVIEW",
        "审批中": "PENDING_REVIEW",
    },
}


def _resolve_enum_value(
    object_key: str,
    field_key: str,
    raw: str | int | float | bool | None,
    options: list[tuple[str, str]],
) -> str | int | float | bool | None:
    if isinstance(raw, bool) or raw is None:
        return raw
    text = str(raw).strip()
    if not text:
        return raw
    # Direct option value match
    for opt_val, _ in options:
        if text == opt_val or text.lower() == opt_val.lower():
            return opt_val
    # Explicit Chinese synonym map
    syn_hit = _ENUM_SYNONYMS.get((object_key, field_key), {}).get(text)
    if syn_hit is not None:
        return syn_hit
    # Chinese label match
    for opt_val, opt_label in options:
        if text == opt_label or text in opt_label:
            return opt_val
    # Fallback to ENUM_VALUE_LABELS reverse map
    label_map = ENUM_VALUE_LABELS.get((object_key, field_key), {})
    for code, lbl in label_map.items():
        if text == lbl:
            return code
    return raw

def normalize_and_validate_widget_config(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    config: DashboardWidgetConfig,
    meta_objects: list[DashboardObjectMeta] | None = None,
) -> ConfigNormalizationResult:
    """Deterministically normalize and validate any AI-nominated ``DashboardWidgetConfig``."""

    objects = meta_objects or dashboard_query_engine.build_object_metadata(db, team_id, user_id, permission_codes)
    obj_meta = next((item for item in objects if item.key == config.object_key), None)
    if obj_meta is None:
        return ConfigNormalizationResult(
            ok=False,
            status="unsupported",
            reason=f"暂不支持对象「{config.object_key}」的看板统计。",
        )
    if not obj_meta.can_view:
        return ConfigNormalizationResult(
            ok=False,
            status="permission_denied",
            reason=f"暂无「{obj_meta.label}」查看权限，无法生成该图表。",
        )

    mode = config.analysis_mode
    if mode not in obj_meta.supported_analysis_modes:
        mode_name = _ANALYSIS_MODE_LABELS.get(mode, mode)
        return ConfigNormalizationResult(
            ok=False,
            status="unsupported",
            reason=f"「{obj_meta.label}」暂不支持「{mode_name}」分析方式。",
            suggestions=(f"按月看今年{obj_meta.label}趋势", f"查看{obj_meta.label}分布情况"),
        )

    data: dict[str, Any] = config.model_dump(mode="python")

    fields_by_key = {f.key: f for f in obj_meta.fields}
    dims_by_key = {d.key: d for d in obj_meta.dimensions}
    std_by_key = {m.key: m for m in obj_meta.standard_metrics}

    # 1. Metric normalization & validation
    metric_op = data["metric_op"]
    if metric_op == "standard":
        sm = data.get("standard_metric")
        if sm:
            sm = _STANDARD_METRIC_ALIASES.get((config.object_key, sm), sm)
            data["standard_metric"] = sm
        if sm not in std_by_key:
            # If the model put an aggregable numeric field into standard_metric, normalize cleanly.
            fld = fields_by_key.get(str(sm or ""))
            if fld is not None and fld.aggregable:
                data["metric_op"] = "sum"
                data["metric_field"] = fld.key
                data["standard_metric"] = None
            else:
                return ConfigNormalizationResult(
                    ok=False,
                    status="unsupported",
                    reason=f"「{obj_meta.label}」没有名为「{sm}」的已登记标准指标。",
                )
        elif not data.get("base_rule") and std_by_key[sm].default_rule:
            data["base_rule"] = std_by_key[sm].default_rule
    elif metric_op in ("sum", "avg", "min", "max") and mode != "stage_duration":
        mf = data.get("metric_field")
        fld = fields_by_key.get(str(mf or ""))
        if fld is None or not fld.aggregable:
            return ConfigNormalizationResult(
                ok=False,
                status="unsupported",
                reason=f"「{obj_meta.label}」的字段「{mf}」不支持数值聚合。",
            )

    # 2. Dimension normalization for current_distribution
    if mode == "current_distribution":
        if data["chart_type"] == "kpi":
            data["primary_dimension"] = None
            data["secondary_dimension"] = None
            data["time_grain"] = None
            data["stacked"] = False
        else:
            pdim = data.get("primary_dimension")
            if pdim not in dims_by_key:
                # Allow label fallback
                by_label = {d.label: d.key for d in obj_meta.dimensions}
                if isinstance(pdim, str) and pdim in by_label:
                    pdim = by_label[pdim]
                    data["primary_dimension"] = pdim
                else:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"「{obj_meta.label}」不支持按「{pdim or '未指定维度'}」分组统计。",
                    )
            dim_meta = dims_by_key[pdim]
            if dim_meta.temporal:
                data["time_grain"] = data.get("time_grain") or "month"
            else:
                data["time_grain"] = None

            sdim = data.get("secondary_dimension")
            if sdim is not None:
                if sdim not in dims_by_key:
                    by_label = {d.label: d.key for d in obj_meta.dimensions}
                    if isinstance(sdim, str) and sdim in by_label:
                        sdim = by_label[sdim]
                        data["secondary_dimension"] = sdim
                    else:
                        return ConfigNormalizationResult(
                            ok=False,
                            status="unsupported",
                            reason=f"「{obj_meta.label}」不支持按「{sdim}」进行二级拆分。",
                        )
                sdim_meta = dims_by_key[sdim]
                if sdim == pdim or sdim_meta.temporal:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason="二级拆分维度不能是时间字段或与主分组重复。",
                    )
                if sdim == "product_id" and not obj_meta.supports_product_split:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"「{obj_meta.label}」暂不支持按所属产品二级拆分。",
                    )
            else:
                data["stacked"] = False
    elif mode in ("conversion_funnel", "stage_duration", "stage_advancement"):
        if not obj_meta.stage_tracks:
            return ConfigNormalizationResult(
                ok=False,
                status="unsupported",
                reason=f"「{obj_meta.label}」未配置阶段轨道，无法执行阶段分析。",
            )
        req_sf = data.get("stage_field")
        track = next(
            (t for t in obj_meta.stage_tracks if t.key == req_sf or t.label == req_sf),
            obj_meta.stage_tracks[0],
        )
        data["stage_field"] = track.key
        stage_lookup: dict[str, str] = {}
        terminal_keys: set[str] = set()
        for s in track.stages:
            stage_lookup[s.key] = s.key
            stage_lookup[s.label] = s.key
        for t_stage in track.terminals:
            stage_lookup[t_stage.key] = t_stage.key
            stage_lookup[t_stage.label] = t_stage.key
            terminal_keys.add(t_stage.key)

        raw_keys = list(data.get("stage_keys") or [])
        resolved_keys: list[str] = []
        for token in raw_keys:
            canon = _resolve_stage_token(str(token), stage_lookup)
            if canon is None:
                return ConfigNormalizationResult(
                    ok=False,
                    status="unsupported",
                    reason=f"阶段轨道「{track.label}」中不存在阶段「{token}」。",
                )
            if canon not in resolved_keys:
                resolved_keys.append(canon)

        if mode == "conversion_funnel":
            raw_term = data.get("funnel_terminal_stage")
            resolved_term: str | None = None
            if raw_term:
                resolved_term = _resolve_stage_token(str(raw_term), stage_lookup)
                if resolved_term is None or resolved_term not in terminal_keys:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"「{raw_term}」不是「{track.label}」的有效终态阶段。",
                    )
            # Separate any terminal accidentally included inside stage_keys
            in_stage_terminals = [k for k in resolved_keys if k in terminal_keys]
            non_terminal_keys = [k for k in resolved_keys if k not in terminal_keys]
            if len(in_stage_terminals) > 1 or (
                resolved_term is not None and any(k != resolved_term for k in in_stage_terminals)
            ):
                return ConfigNormalizationResult(
                    ok=False,
                    status="unsupported",
                    reason="转化漏斗不能同时混选赢单与输单终态，请明确选择一个终态。",
                )
            if resolved_term is None and in_stage_terminals:
                resolved_term = in_stage_terminals[0]
            if not non_terminal_keys:
                non_terminal_keys = list(track.default_stage_keys)
            if resolved_term is None and not raw_keys:
                resolved_term = track.default_terminal_key
            data["stage_keys"] = non_terminal_keys
            data["funnel_terminal_stage"] = resolved_term
            data["primary_dimension"] = None
            data["secondary_dimension"] = None
            data["time_grain"] = None
        elif mode == "stage_duration":
            non_terminal_keys = [k for k in resolved_keys if k not in terminal_keys]
            data["stage_keys"] = non_terminal_keys or list(track.default_stage_keys)
            data["funnel_terminal_stage"] = None
            data["primary_dimension"] = None
            data["time_grain"] = None
            sdim = data.get("secondary_dimension")
            if sdim is not None and sdim not in dims_by_key:
                data["secondary_dimension"] = None
        else:
            # stage_advancement
            if not resolved_keys:
                if track.default_terminal_key:
                    resolved_keys = [track.default_terminal_key]
                elif track.stages:
                    resolved_keys = [track.stages[-1].key]
            data["stage_keys"] = resolved_keys
            data["funnel_terminal_stage"] = None
            data["primary_dimension"] = None
            data["time_grain"] = data.get("time_grain") or "month"
            if data.get("secondary_dimension") not in dims_by_key:
                data["secondary_dimension"] = None
    else:
        # historical_snapshot
        data["primary_dimension"] = None
        data["secondary_dimension"] = None
        data["stage_field"] = None
        data["stage_keys"] = []
        data["funnel_terminal_stage"] = None
        data["time_grain"] = data.get("time_grain") or "month"

    # 3. Filter normalization & validation
    team_products: list[tuple[int, str, str, bool]] | None = None
    team_members: list[dict[str, object]] | None = None
    normalized_conditions: list[DashboardFilterCondition] = []
    for cond in config.filters.conditions:
        fmeta = fields_by_key.get(cond.field) or dims_by_key.get(cond.field)
        if fmeta is None:
            return ConfigNormalizationResult(
                ok=False,
                status="unsupported",
                reason=f"「{obj_meta.label}」不支持按字段「{cond.field}」筛选。",
            )
        op = cond.operator
        val = cond.value
        if op in ("is_null", "is_not_null"):
            normalized_conditions.append(DashboardFilterCondition(field=fmeta.key, operator=op, value=None))
            continue

        if op == "relative_period":
            if str(val or "") not in _VALID_DATE_PRESETS:
                return ConfigNormalizationResult(
                    ok=False,
                    status="unsupported",
                    reason=f"不支持的相对时间预设「{val}」。",
                )
            normalized_conditions.append(DashboardFilterCondition(field=fmeta.key, operator=op, value=str(val)))
            continue

        if op == "between":
            if not isinstance(val, list) or len(val) != 2:
                return ConfigNormalizationResult(
                    ok=False,
                    status="unsupported",
                    reason=f"字段「{fmeta.label}」的区间筛选需要起止两个值。",
                )
            if fmeta.temporal:
                try:
                    d0 = date.fromisoformat(str(val[0]).strip()[:10])
                    d1 = date.fromisoformat(str(val[1]).strip()[:10])
                except ValueError:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"字段「{fmeta.label}」的日期区间格式无效。",
                    )
                if d0 > d1:
                    d0, d1 = d1, d0
                val = [d0.isoformat(), d1.isoformat()]
            normalized_conditions.append(DashboardFilterCondition(field=fmeta.key, operator=op, value=val))
            continue

        if fmeta.key == "product_id":
            if team_products is None:
                team_products = _load_team_products(db, team_id)
            raw_list = val if isinstance(val, list) else [val]
            resolved_pubs: list[str] = []
            for item in raw_list:
                pub_id, err_kind, prod_sugs = _resolve_single_product(item, team_products)
                if err_kind == "ambiguous":
                    return ConfigNormalizationResult(
                        ok=False,
                        status="ambiguous",
                        reason=f"「{item}」匹配到多个团队产品，请明确具体产品名称：",
                        suggestions=tuple(f"仅看「{name}」的{obj_meta.label}趋势" for name in prod_sugs[:3]),
                    )
                if err_kind == "not_found" or pub_id is None:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"当前团队未找到名为「{item}」的产品。",
                        suggestions=tuple(f"按月看「{name}」的{obj_meta.label}" for name in prod_sugs[:3]),
                    )
                resolved_pubs.append(pub_id)
            final_val: Any = resolved_pubs if isinstance(val, list) or op in ("in", "not_in") else resolved_pubs[0]
            normalized_conditions.append(DashboardFilterCondition(field=fmeta.key, operator=op, value=final_val))
            continue

        if fmeta.supports_current_user:
            if team_members is None:
                team_members = _load_team_members(db, team_id, user_id)
            member_by_id = {str(m["id"]): str(m["id"]) for m in team_members}
            member_by_name = {str(m["name"]).lower(): str(m["id"]) for m in team_members}

            def _norm_owner(
                item: object,
                by_id: dict[str, str] = member_by_id,
                by_name: dict[str, str] = member_by_name,
            ) -> str | None:
                txt = str(item).strip()
                if txt in _SELF_ALIASES or txt.lower() in _SELF_ALIASES:
                    return CURRENT_USER_SENTINEL
                if txt in by_id:
                    return txt
                return by_name.get(txt.lower())

            if isinstance(val, list):
                resolved_owners: list[str | int | float] = [
                    o for o in (_norm_owner(v) for v in val) if o is not None
                ]
                if not resolved_owners:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason="未在当前团队中找到指定的负责人。",
                    )
                normalized_conditions.append(
                    DashboardFilterCondition(field=fmeta.key, operator=op, value=resolved_owners)
                )
            else:
                owner_token = _norm_owner(val)
                if owner_token is None:
                    return ConfigNormalizationResult(
                        ok=False,
                        status="unsupported",
                        reason=f"未在当前团队中找到名为「{val}」的成员。",
                    )
                normalized_conditions.append(
                    DashboardFilterCondition(field=fmeta.key, operator=op, value=owner_token)
                )
            continue

        opt_pairs = [(o.value, o.label) for o in fmeta.options]
        if opt_pairs:
            if isinstance(val, list):
                resolved_list: list[str | int | float] = []
                for v in val:
                    norm_v = _resolve_enum_value(config.object_key, fmeta.key, v, opt_pairs)
                    if isinstance(norm_v, (str, int, float)) and not isinstance(norm_v, bool):
                        resolved_list.append(norm_v)
                normalized_conditions.append(
                    DashboardFilterCondition(field=fmeta.key, operator=op, value=resolved_list)
                )
            else:
                resolved_one = _resolve_enum_value(config.object_key, fmeta.key, val, opt_pairs)
                normalized_conditions.append(
                    DashboardFilterCondition(field=fmeta.key, operator=op, value=resolved_one)
                )
            continue
        normalized_conditions.append(DashboardFilterCondition(field=fmeta.key, operator=op, value=val))

    data["filters"] = DashboardFilterGroup(logic=config.filters.logic, conditions=normalized_conditions)

    try:
        final_config = DashboardWidgetConfig.model_validate(data)
    except ValidationError as exc:
        msg = "; ".join(str(e.get("msg", "")) for e in exc.errors()[:2])
        return ConfigNormalizationResult(
            ok=False,
            status="unsupported",
            reason=f"图表配置不满足统计规范：{msg}",
        )

    # 4. Final authoritative RBAC check (object + field-level view_codes)
    from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY

    theme = DATA_SEMANTIC_REGISTRY.get(final_config.object_key)
    assert theme is not None
    perm_err = dashboard_query_engine._check_permissions(
        db, team_id, user_id, permission_codes, theme, final_config
    )
    if perm_err is not None:
        return ConfigNormalizationResult(
            ok=False,
            status="permission_denied",
            reason=perm_err,
        )

    return ConfigNormalizationResult(ok=True, status="ok", config=final_config)


def _friendly_llm_error(exc: AssistantLLMError) -> str:
    if exc.code is AssistantFailureCode.CONFIGURATION_ERROR:
        return "当前团队尚未配置可用的 AI 模型，请先在「设置 → AI 配置」中配置后再试，或直接从下方模板选择。"
    if exc.code is AssistantFailureCode.AUTHENTICATION_ERROR:
        return "当前团队配置的 AI 密钥无效或无权访问该模型，请联系管理员检查「设置 → AI 配置」，或直接从下方模板选择。"
    if exc.code is AssistantFailureCode.REQUEST_PROTOCOL_ERROR:
        return "当前团队配置的模型接口暂不兼容图表生成请求，请联系管理员检查「设置 → AI 配置」，或直接从下方模板选择。"
    if exc.code is AssistantFailureCode.UPSTREAM_TIMEOUT:
        return "AI 生成图表超时，请稍后重试，或先从下方模板选择后微调。"
    if exc.code is AssistantFailureCode.MODEL_OUTPUT_INVALID:
        return "未能把这句话准确翻译为标准图表配置，请换一种更具体的说法，或先选一个相近模板。"
    return "AI 服务暂时不可用，请稍后重试，或直接从下方模板创建图表。"

async def generate_dashboard_chart_from_prompt(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    prompt: str,
    transport: AssistantModelTransport | None = None,
) -> DashboardAIGenerateResponse:
    """Translate a natural-language chart request into a validated, live-previewed widget config."""

    precheck = _precheck_registered_ambiguity(prompt)
    if precheck is not None:
        return precheck

    meta_objects = dashboard_query_engine.build_object_metadata(db, team_id, user_id, permission_codes)
    catalog = build_compact_dashboard_chart_catalog(
        db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        include_members=True,
    )
    user_payload = {
        "prompt": prompt.strip(),
        "ambiguities": ambiguity_catalog(),
        **catalog,
    }
    user_prompt = json.dumps(user_payload, ensure_ascii=False, separators=(",", ":"))

    runtime = transport or AssistantModelTransport()
    try:
        host, key, model = team_model_credentials(db, team_id)
        output_mode = team_output_mode(db, team_id)
        disable_thinking = team_disable_thinking(db, team_id)
        draft = await runtime.ainvoke_structured(
            api_host=host,
            api_key=key,
            model=model,
            temperature=0.0,
            system_prompt=_AI_CHART_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            response_model=AIChartDraftOutput,
            error_prefix="看板 AI 生成图表",
            timeout_seconds=_AI_GENERATE_TIMEOUT_SECONDS,
            output_mode=output_mode,
            disable_thinking=disable_thinking,
            stage="route",
        )
    except AssistantLLMError as exc:
        logger.warning("dashboard_ai_generate_failed team_id=%s code=%s", team_id, exc.code.value)
        return DashboardAIGenerateResponse(
            status="error",
            reason=_friendly_llm_error(exc),
            suggestions=[
                "按月看今年各产品已签署合同额，加 400 万目标线",
                "查看商机阶段转化漏斗",
            ],
        )

    if draft.status != "ok" or draft.config is None:
        status_val = draft.status if draft.status != "ok" else "unsupported"
        default_reason = {
            "ambiguous": "这句话存在多种统计口径，请明确具体指标后再生成。",
            "unsupported": "当前需求超出数据看板支持的 9 类对象与 5 类分析方式。",
            "permission_denied": "当前账号缺少查看该业务对象的权限。",
        }[status_val]
        return DashboardAIGenerateResponse(
            status=status_val,
            reason=(draft.reason or default_reason)[:500],
            suggestions=[s.strip()[:80] for s in draft.suggestions if s.strip()][:3],
        )

    norm = normalize_and_validate_widget_config(
        db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        config=draft.config,
        meta_objects=meta_objects,
    )
    if not norm.ok or norm.config is None:
        return DashboardAIGenerateResponse(
            status=norm.status,
            reason=norm.reason or "生成的图表配置未通过校验，请换一种更具体的描述。",
            suggestions=list(norm.suggestions)[:3],
        )

    # Dry-run live query through the single source of truth engine (zero fabricated numbers).
    preview = dashboard_query_engine.execute_query(
        db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        config=norm.config,
        global_filters=DashboardGlobalFilters(),
    )
    if preview.status == "permission_denied":
        return DashboardAIGenerateResponse(
            status="permission_denied",
            reason=preview.permission_message or "暂无当前对象的数据查看权限。",
        )

    title = (draft.title or "").strip()[:120] or f"{preview.object_label}{preview.metric_label}"
    return DashboardAIGenerateResponse(
        status="ok",
        title=title,
        config=norm.config,
        preview=preview,
    )
