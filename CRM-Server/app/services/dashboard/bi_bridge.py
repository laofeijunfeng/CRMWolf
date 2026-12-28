# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.
"""Deterministic bridge between DashboardQueryEngine outputs and Agent UI ChartBlock (CRM-315).

Responsibilities:
1. ``dashboard_query_to_chart_block``: convert a live ``DashboardQueryResponse`` (produced by
   ``DashboardQueryEngine.execute_query`` under the current user's RBAC) into a strict
   ``crm.agent.ui.v1`` ``ChartBlock`` carrying ``dashboard_save`` with the exact executable
   ``DashboardWidgetConfig``.
2. ``bi_result_to_dashboard_save``: inspect a legacy BI ``CRMAnalyticsResult`` and emit a
   ``ChartDashboardSaveSpec`` — ``saveable=True`` with a deterministic ``DashboardWidgetConfig``
   when representable by the dashboard engine, or ``saveable=False`` with a concrete Chinese
   ``disabled_reason`` when the query uses features outside the dashboard engine.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, cast

from pydantic import ValidationError

from app.schemas.dashboard import (
    CURRENT_USER_SENTINEL,
    DashboardChartType,
    DashboardFilterCondition,
    DashboardFilterGroup,
    DashboardFilterOp,
    DashboardObjectKey,
    DashboardQueryResponse,
    DashboardTimeGrain,
    DashboardWidgetConfig,
)
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.ui.schemas import (
    AgentUIValue,
    ChartBlock,
    ChartCategory,
    ChartDashboardSaveSpec,
    ChartFunnelStep,
    ChartHeaderBadge,
    ChartPoint,
    ChartSeries,
    ChartSnapshotMeta,
    UIAnalyticsTimeWindow,
    UIProvenanceMetadata,
    UIVerifyRoute,
)
from app.services.dashboard.query_engine import (
    ALL_OBJECT_KEYS,
    DATE_PRESET_OPTIONS,
    EXTRA_STANDARD_METRICS,
    OTHER_BUCKET_KEY,
    OTHER_BUCKET_LABEL,
    format_dashboard_value,
    resolve_date_preset,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from app.services.agent.query.schemas import CRMAnalyticsResult

_DATE_PRESET_LABELS: dict[str, str] = dict(DATE_PRESET_OPTIONS)

_ALL_OBJECT_KEY_SET = frozenset(ALL_OBJECT_KEYS)

_ANALYSIS_MODE_LABELS: dict[str, str] = {
    "current_distribution": "现状分布",
    "conversion_funnel": "阶段转化漏斗",
    "stage_duration": "阶段停留时长",
    "stage_advancement": "阶段推进量",
    "historical_snapshot": "历史快照趋势",
}

_OWNER_FILTER_FIELD: dict[str, str] = {
    "lead": "owner_id",
    "customer": "owner_id",
    "opportunity": "owner_id",
    "contract": "owner_id",
    "invoice": "applicant_id",
}

_MAX_SERIES = 8
_MAX_DONUT_BUCKETS = 6
_MAX_FUNNEL_BUCKETS = 8
_MAX_BAR_BUCKETS = 50
_MAX_LINE_POINTS = 100


def normalize_dashboard_bucket_date(raw_key: str) -> str | None:
    """Convert a dashboard time bucket key (YYYY / YYYY-MM / YYYY-Q# / YYYY-W## / YYYY-MM-DD) to ISO date."""
    key = raw_key.strip()
    if len(key) == 10 and key[4] == "-" and key[7] == "-":
        try:
            date.fromisoformat(key)
        except ValueError:
            return None
        return key
    if len(key) == 7 and key[4:6] == "-Q" and key[6] in "1234" and key[:4].isdigit():
        month = (int(key[6]) - 1) * 3 + 1
        return f"{key[:4]}-{month:02d}-01"
    if len(key) == 8 and key[4:6] == "-W" and key[:4].isdigit() and key[6:].isdigit():
        try:
            return date.fromisocalendar(int(key[:4]), int(key[6:]), 1).isoformat()
        except ValueError:
            return None
    if len(key) == 7 and key[4] == "-" and key[:4].isdigit() and key[5:].isdigit():
        candidate = f"{key}-01"
        try:
            date.fromisoformat(candidate)
        except ValueError:
            return None
        return candidate
    if len(key) == 4 and key.isdigit():
        return f"{key}-01-01"
    return None


def _to_ui_value(
    value: float | None,
    display: str | None,
    value_format: Literal["money", "number", "decimal", "ratio"],
) -> AgentUIValue:
    if value_format == "money":
        return AgentUIValue(kind="money", value=value, display=display, currency="CNY")
    return AgentUIValue(kind="number", value=value, display=display)


def _extract_time_window(
    config: DashboardWidgetConfig,
    response: DashboardQueryResponse,
    *,
    chart_type: Literal["bar", "line", "donut", "funnel", "horizontal_bar"],
    point_dates: list[str] | None,
    anchor_today: date,
) -> UIAnalyticsTimeWindow:
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    temporal_keys = (
        {d.key for d in theme.dimensions if d.kind == "temporal"} if theme is not None else set()
    )
    if theme is not None:
        temporal_keys.update(f.key for f in theme.fields if f.temporal)

    start: date | None = None
    end: date | None = None
    label: str | None = None

    for cond in config.filters.conditions:
        if cond.field not in temporal_keys:
            continue
        if cond.operator == "relative_period" and isinstance(cond.value, str):
            bounds = resolve_date_preset(cond.value, today=anchor_today)
            if bounds is not None:
                start, end = bounds
                label = _DATE_PRESET_LABELS.get(cond.value, cond.value)
                break
        elif cond.operator == "between" and isinstance(cond.value, list) and len(cond.value) == 2:
            try:
                s = date.fromisoformat(str(cond.value[0])[:10])
                e = date.fromisoformat(str(cond.value[1])[:10])
                if e >= s:
                    start, end, label = s, e, f"{s.isoformat()} 至 {e.isoformat()}"
                    break
            except ValueError:
                pass
        elif cond.operator == "gte" and isinstance(cond.value, str):
            try:
                s = date.fromisoformat(cond.value[:10])
                if anchor_today >= s:
                    start, end, label = s, anchor_today, f"{s.isoformat()} 至今"
                    break
            except ValueError:
                pass
        elif cond.operator == "lte" and isinstance(cond.value, str):
            try:
                e = date.fromisoformat(cond.value[:10])
                start, end, label = e, e, f"截至 {e.isoformat()}"
                break
            except ValueError:
                pass

    if start is None or end is None:
        if point_dates:
            start = date.fromisoformat(point_dates[0])
            end = date.fromisoformat(point_dates[-1])
            if end < start:
                start = end
            label = (
                f"{response.bucket_labels[0]} 至 {response.bucket_labels[-1]}"
                if response.bucket_labels
                else f"{start.isoformat()} 至 {end.isoformat()}"
            )
        else:
            start = anchor_today
            end = anchor_today
            label = f"截至 {anchor_today.isoformat()}"

    max_span = 730 if chart_type == "line" else 366
    if (end - start).days > max_span:
        start = end - timedelta(days=max_span)

    grain: Literal["day", "week", "month", "quarter", "year"] = (
        response.time_grain or config.time_grain or "day"
    )
    safe_label = (label or f"截至 {anchor_today.isoformat()}").strip()[:50] or f"截至 {anchor_today.isoformat()}"
    return UIAnalyticsTimeWindow(
        start=start.isoformat(),
        end=end.isoformat(),
        grain=grain,
        label=safe_label,
    )


def _metric_definition_text(config: DashboardWidgetConfig, response: DashboardQueryResponse) -> str:
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    if config.metric_op == "standard" and config.standard_metric:
        if theme is not None:
            metric = theme.metric(config.standard_metric)
            if metric is not None and metric.definition:
                return metric.definition[:500]
        for extra in EXTRA_STANDARD_METRICS.get(config.object_key, ()):
            if extra.key == config.standard_metric and extra.definition:
                return extra.definition[:500]
    mode_label = _ANALYSIS_MODE_LABELS.get(config.analysis_mode, "统计分析")
    parts = [f"{response.object_label} · {response.metric_label}（{mode_label}）"]
    if response.primary_dimension_label:
        parts.append(f"按{response.primary_dimension_label}分组")
    if response.secondary_dimension_label:
        parts.append(f"按{response.secondary_dimension_label}拆分")
    return "，".join(parts)[:500]


def dashboard_query_to_chart_block(
    *,
    title: str,
    config: DashboardWidgetConfig,
    response: DashboardQueryResponse,
    block_id: str = "b_chart_1",
    today: date | None = None,
) -> ChartBlock:
    """Convert an executed ``DashboardQueryResponse`` into a strict ``ChartBlock`` with ``dashboard_save``."""
    if response.status != "ok":
        raise ValueError(f"cannot build ChartBlock from status={response.status}")
    if response.chart_type == "kpi":
        raise ValueError("kpi dashboard response maps to MetricGroupBlock, not ChartBlock")
    if not response.series or not response.bucket_keys:
        raise ValueError("dashboard response has no series or buckets")

    anchor_today = today or business_today()
    safe_title = title.strip()[:200] or f"{response.object_label}{response.metric_label}"
    save_title = title.strip()[:120] or safe_title[:120]
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    verify_route_name = theme.verify_route_name if theme is not None else "Customers"

    requested_chart_type: Literal["bar", "line", "donut", "funnel", "horizontal_bar"] = response.chart_type
    bucket_keys = list(response.bucket_keys)
    bucket_labels = (
        list(response.bucket_labels)
        if len(response.bucket_labels) == len(bucket_keys)
        else list(bucket_keys)
    )
    raw_series = list(response.series)
    bucket_tones = list(response.bucket_tones) if len(response.bucket_tones) == len(bucket_keys) else None

    # Resolve line chart points (strict ascending ISO dates) or safely fall back to bar for display.
    chart_type: Literal["bar", "line", "donut", "funnel", "horizontal_bar"] = requested_chart_type
    points: list[ChartPoint] | None = None
    point_dates: list[str] | None = None
    categories: list[ChartCategory] | None = None
    funnel_steps: list[ChartFunnelStep] | None = None
    line_slice_offset = 0

    if chart_type == "line":
        parsed_dates: list[str] = []
        valid_line = True
        for bk in bucket_keys:
            iso = normalize_dashboard_bucket_date(bk)
            if iso is None:
                valid_line = False
                break
            parsed_dates.append(iso)
        if valid_line and len(parsed_dates) > _MAX_LINE_POINTS:
            offset = len(parsed_dates) - _MAX_LINE_POINTS
            line_slice_offset = offset
            parsed_dates = parsed_dates[offset:]
            bucket_keys = bucket_keys[offset:]
            bucket_labels = bucket_labels[offset:]
            if bucket_tones is not None:
                bucket_tones = bucket_tones[offset:]
            raw_series = [
                s.model_copy(update={"points": s.points[offset:]})
                for s in raw_series
            ]
        if valid_line and any(parsed_dates[i] >= parsed_dates[i + 1] for i in range(len(parsed_dates) - 1)):
            valid_line = False
        if valid_line:
            point_dates = parsed_dates
            points = [
                ChartPoint(key=iso, label=lbl[:50] or iso)
                for iso, lbl in zip(parsed_dates, bucket_labels, strict=True)
            ]
        else:
            chart_type = "bar"

    if chart_type == "donut":
        raw_series = raw_series[:1]
        if len(bucket_keys) > _MAX_DONUT_BUCKETS:
            keep = _MAX_DONUT_BUCKETS - 1
            s0 = raw_series[0]
            other_total = Decimal("0")
            has_other_val = False
            for pt in s0.points[keep:]:
                if pt.value is not None:
                    other_total += Decimal(str(pt.value))
                    has_other_val = True
            other_point = s0.points[keep].model_copy(
                update={
                    "bucket_key": OTHER_BUCKET_KEY,
                    "bucket_label": OTHER_BUCKET_LABEL,
                    "value": float(other_total) if has_other_val else None,
                    "display": format_dashboard_value(other_total if has_other_val else None, response.value_format),
                }
            )
            bucket_keys = [*bucket_keys[:keep], OTHER_BUCKET_KEY]
            bucket_labels = [*bucket_labels[:keep], OTHER_BUCKET_LABEL]
            raw_series = [s0.model_copy(update={"points": [*s0.points[:keep], other_point]})]
            bucket_tones = None
    elif chart_type == "funnel":
        raw_series = raw_series[:1]
        if len(bucket_keys) > _MAX_FUNNEL_BUCKETS:
            bucket_keys = bucket_keys[:_MAX_FUNNEL_BUCKETS]
            bucket_labels = bucket_labels[:_MAX_FUNNEL_BUCKETS]
            raw_series = [raw_series[0].model_copy(update={"points": raw_series[0].points[:_MAX_FUNNEL_BUCKETS]})]
            if bucket_tones is not None:
                bucket_tones = bucket_tones[:_MAX_FUNNEL_BUCKETS]
        if response.funnel_steps:
            raw_steps = response.funnel_steps[: len(bucket_keys)]
            if len(raw_steps) == len(bucket_keys):
                funnel_steps = [
                    ChartFunnelStep(
                        key=st.key[:128],
                        label=st.label[:200],
                        count=st.count,
                        display=st.display[:64],
                        step_rate=max(0.0, min(100.0, float(st.step_rate))),
                        overall_rate=max(0.0, min(100.0, float(st.overall_rate))),
                        dropoff_count=max(0, int(st.dropoff_count)),
                        is_terminal=st.is_terminal,
                        terminal_polarity=st.terminal_polarity,
                    )
                    for st in raw_steps
                ]
    elif chart_type in ("bar", "horizontal_bar"):
        raw_series = raw_series[:_MAX_SERIES]
        if len(bucket_keys) > _MAX_BAR_BUCKETS:
            bucket_keys = bucket_keys[:_MAX_BAR_BUCKETS]
            bucket_labels = bucket_labels[:_MAX_BAR_BUCKETS]
            raw_series = [s.model_copy(update={"points": s.points[:_MAX_BAR_BUCKETS]}) for s in raw_series]
            if bucket_tones is not None:
                bucket_tones = bucket_tones[:_MAX_BAR_BUCKETS]
    else:
        raw_series = raw_series[:_MAX_SERIES]

    if chart_type != "line":
        seen_cat_keys: set[str] = set()
        unique_categories: list[ChartCategory] = []
        for idx, (bk, lbl) in enumerate(zip(bucket_keys, bucket_labels, strict=True)):
            cat_key = (bk or f"cat_{idx}")[:128]
            if cat_key in seen_cat_keys:
                cat_key = f"{cat_key[:115]}_{idx}"
            seen_cat_keys.add(cat_key)
            unique_categories.append(ChartCategory(key=cat_key, label=(lbl or cat_key)[:200]))
        categories = unique_categories

    # Build series list (deduplicate keys; promote previous_value into comparison series when present).
    chart_series: list[ChartSeries] = []
    seen_series_keys: set[str] = set()
    for idx, s in enumerate(raw_series):
        s_key = (s.key or f"series_{idx}")[:128]
        if s_key in seen_series_keys:
            s_key = f"{s_key[:115]}_{idx}"
        seen_series_keys.add(s_key)
        chart_series.append(
            ChartSeries(
                key=s_key,
                label=(s.label or response.metric_label)[:200],
                role="primary" if idx == 0 else "comparison",
                comparison_kind=None if idx == 0 else "segment",
                values=[_to_ui_value(pt.value, pt.display, response.value_format) for pt in s.points],
            )
        )

    if (
        len(raw_series) == 1
        and config.compare_previous
        and chart_type not in ("donut", "funnel")
        and any(pt.previous_value is not None for pt in raw_series[0].points)
    ):
        prev_key = "__previous__" if "__previous__" not in seen_series_keys else "__previous_period__"
        chart_series.append(
            ChartSeries(
                key=prev_key,
                label="上期",
                role="comparison",
                comparison_kind="previous_period",
                values=[
                    _to_ui_value(pt.previous_value, pt.previous_display, response.value_format)
                    for pt in raw_series[0].points
                ],
            )
        )

    # Target line metadata
    target_value: float | None = None
    target_display: str | None = None
    target_label: str | None = None
    if response.target_value is not None and response.target_value >= 0:
        target_value = float(response.target_value)
        target_display = (
            response.target_display
            or format_dashboard_value(Decimal(str(target_value)), response.value_format)
        )[:64]
        target_label = config.target_label[:40] if config.target_label else None

    header_badge = (
        ChartHeaderBadge(
            label=response.header_badge.label[:64],
            tone=response.header_badge.tone,
            dot=response.header_badge.dot,
        )
        if response.header_badge is not None and response.header_badge.label.strip()
        else None
    )

    snapshot_meta: ChartSnapshotMeta | None = None
    if config.analysis_mode == "historical_snapshot" and (
        response.snapshot_start_date is not None
        or response.pre_snapshot_count > 0
        or response.current_bucket_index is not None
    ):
        snap_date = (
            response.snapshot_start_date
            if response.snapshot_start_date and len(response.snapshot_start_date) == 10
            else None
        )
        adjusted_pre = max(0, response.pre_snapshot_count - line_slice_offset)
        adjusted_curr: int | None = None
        if response.current_bucket_index is not None:
            shifted = response.current_bucket_index - line_slice_offset
            if 0 <= shifted < len(bucket_keys):
                adjusted_curr = shifted
        snapshot_meta = ChartSnapshotMeta(
            snapshot_start_date=snap_date,
            pre_snapshot_count=adjusted_pre,
            current_bucket_index=adjusted_curr,
        )
    time_window = _extract_time_window(
        config,
        response,
        chart_type=chart_type,
        point_dates=point_dates,
        anchor_today=anchor_today,
    )
    scope_clipped = bool(response.scope_clipped)
    scope_clip_reason = (
        (response.scope_clip_reason or "已按当前权限范围收敛统计数据")[:500]
        if scope_clipped
        else None
    )
    provenance = UIProvenanceMetadata(
        metric_definition=_metric_definition_text(config, response),
        time_window=time_window,
        scope_label=(response.scope_label or f"本团队 · {response.object_label}")[:200],
        scope_clipped=scope_clipped,
        scope_clip_reason=scope_clip_reason,
        verify_route=UIVerifyRoute(
            name=verify_route_name,
            query={"scope": "mine" if scope_clipped else "team"},
        ),
    )

    unit = "CNY" if response.value_format == "money" else None
    is_stacked = bool(config.stacked and len(chart_series) > 1 and chart_type in ("bar", "horizontal_bar"))

    return ChartBlock(
        id=block_id,
        type="chart",
        chart_type=chart_type,
        title=safe_title,
        unit=unit,
        series=chart_series,
        categories=categories,
        points=points,
        stacked=is_stacked,
        target_value=target_value,
        target_display=target_display,
        target_label=target_label,
        header_badge=header_badge,
        bucket_tones=bucket_tones,
        funnel_steps=funnel_steps,
        snapshot_meta=snapshot_meta,
        dashboard_save=ChartDashboardSaveSpec(
            saveable=True,
            default_title=save_title,
            config=config,
        ),
        provenance=provenance,
    )


def bi_result_to_dashboard_save(
    result: CRMAnalyticsResult,
    *,
    default_title: str | None = None,
) -> ChartDashboardSaveSpec:
    """Deterministically translate a legacy BI ``CRMAnalyticsResult`` into ``ChartDashboardSaveSpec``."""
    primary_series = [s for s in result.series if s.role == "primary"]
    raw_title = default_title or (primary_series[0].label if primary_series else "数据分析图表")
    title = raw_title.strip()[:120] or "数据分析图表"

    if result.resource not in _ALL_OBJECT_KEY_SET:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="当前分析对象暂不支持保存到数据看板",
        )
    obj_key: DashboardObjectKey = result.resource
    theme = DATA_SEMANTIC_REGISTRY.get(obj_key)
    if theme is None:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="当前分析主题暂不支持保存到数据看板",
        )

    spec = result.executed_query
    if len(primary_series) != 1:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="多指标组合分析暂不支持直接保存到数据看板",
        )
    if spec.top_n is not None:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="自定义 TopN 排行图表暂不支持直接保存到数据看板",
        )
    if spec.compare_period == "yoy":
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="去年同期（同比）对比暂不支持直接保存到数据看板",
        )
    if spec.time_grain == "day":
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="按天粒度趋势暂不支持保存到看板（看板支持按周/按月/按季/按年）",
        )

    # Validate & map metric
    primary = primary_series[0]
    metric_op: Literal["count", "sum", "avg", "min", "max", "standard"] = "count"
    metric_field: str | None = None
    standard_metric: str | None = None
    base_rule: str | None = None

    registered_metric = theme.metric(primary.metric_key)
    extra_keys = {m.key for m in EXTRA_STANDARD_METRICS.get(obj_key, ())}
    if registered_metric is not None:
        metric_op = "standard"
        standard_metric = registered_metric.key
        base_rule = registered_metric.base_rule
    elif primary.metric_key in extra_keys:
        metric_op = "standard"
        standard_metric = primary.metric_key
    elif len(spec.metrics) == 1:
        m = spec.metrics[0]
        metric_op = m.operator
        metric_field = m.field
    else:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="该自定义计算指标暂不支持直接保存到数据看板",
        )

    # Validate & map dimensions
    valid_dims = {d.key for d in theme.dimensions if d.kind != "entity"} | {"product_id"}
    for dim in spec.group_by:
        if "." in dim or dim not in valid_dims:
            return ChartDashboardSaveSpec(
                saveable=False,
                default_title=title,
                disabled_reason="包含跨表或实体分组维度的图表暂不支持保存到数据看板",
            )

    primary_dimension: str | None = None
    secondary_dimension: str | None = None
    time_grain: DashboardTimeGrain | None = None
    chart_type: DashboardChartType = "bar"

    if spec.time_grain is not None:
        if len(spec.group_by) > 1:
            return ChartDashboardSaveSpec(
                saveable=False,
                default_title=title,
                disabled_reason="多维交叉趋势暂不支持直接保存到数据看板",
            )
        time_grain = spec.time_grain
        secondary_dimension = spec.group_by[0] if spec.group_by else None
        chart_type = "line"
    else:
        if len(spec.group_by) > 2:
            return ChartDashboardSaveSpec(
                saveable=False,
                default_title=title,
                disabled_reason="超过两层的交叉分组暂不支持直接保存到数据看板",
            )
        primary_dimension = spec.group_by[0] if spec.group_by else None
        secondary_dimension = spec.group_by[1] if len(spec.group_by) > 1 else None
        chart_type = "donut" if spec.chart_hint == "donut" and secondary_dimension is None else "bar"

    # Validate & map filters
    known_fields = {f.key for f in theme.fields} | {d.key for d in theme.dimensions} | {"product_id"}
    conditions: list[DashboardFilterCondition] = []
    for f in spec.filters:
        if "." in f.field or f.field not in known_fields:
            return ChartDashboardSaveSpec(
                saveable=False,
                default_title=title,
                disabled_reason="包含跨表或特殊筛选条件的图表暂不支持保存到数据看板",
            )
        if f.operator == "is_null":
            op: DashboardFilterOp = "is_null" if f.value is True else "is_not_null"
            conditions.append(DashboardFilterCondition(field=f.field, operator=op, value=None))
        else:
            op = cast("DashboardFilterOp", f.operator)
            val: str | int | float | bool | list[str | int | float] | None
            if isinstance(f.value, (str, int, float, bool)) or f.value is None:
                val = f.value
            elif isinstance(f.value, list) and all(
                isinstance(v, (str, int, float)) and not isinstance(v, bool) for v in f.value
            ):
                val = [v for v in f.value if isinstance(v, (str, int, float)) and not isinstance(v, bool)]
            else:
                return ChartDashboardSaveSpec(
                    saveable=False,
                    default_title=title,
                    disabled_reason="包含复合筛选值的图表暂不支持保存到数据看板",
                )
            conditions.append(DashboardFilterCondition(field=f.field, operator=op, value=val))

    if spec.scope == "mine":
        owner_field = _OWNER_FILTER_FIELD.get(obj_key)
        if owner_field is None:
            return ChartDashboardSaveSpec(
                saveable=False,
                default_title=title,
                disabled_reason="当前对象的「仅看我负责」范围暂不支持直接保存为看板图表",
            )
        conditions.append(
            DashboardFilterCondition(field=owner_field, operator="eq", value=CURRENT_USER_SENTINEL)
        )

    try:
        config = DashboardWidgetConfig(
            object_key=obj_key,
            analysis_mode="current_distribution",
            metric_op=metric_op,
            metric_field=metric_field,
            standard_metric=standard_metric,
            base_rule=base_rule,
            primary_dimension=primary_dimension,
            time_grain=time_grain,
            secondary_dimension=secondary_dimension,
            chart_type=chart_type,
            filters=DashboardFilterGroup(logic="and", conditions=conditions),
            stacked=False,
            compare_previous=spec.compare_period in ("mom", "qoq", "previous_period"),
        )
    except ValidationError:
        return ChartDashboardSaveSpec(
            saveable=False,
            default_title=title,
            disabled_reason="当前图表配置暂不兼容数据看板结构",
        )

    return ChartDashboardSaveSpec(
        saveable=True,
        default_title=title,
        config=config,
    )
