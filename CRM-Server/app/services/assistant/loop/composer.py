# ruff: noqa: RUF001, TC001 -- Chinese copy; runtime isinstance needs these contract imports.
"""Deterministic UI composition for query-loop results.

The model never authors UI blocks. Given server-computed tool results, this module emits the existing
``crm.agent.ui.v1`` blocks with server-owned numbers, provenance and entity references.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any, Literal

from app.services.agent.bi.formatting import format_display
from app.services.agent.data.contracts import (
    ContentSearchResult,
    MeasureResult,
    ThresholdCandidate,
    TimelineResult,
)
from app.services.agent.data.labels import field_label, object_label
from app.services.agent.data.records import ALL_RECORD_OBJECTS
from app.services.agent.query.schemas import CRMQueryResult, EntityRef, ProvenanceMetadata
from app.services.agent.ui._bi_evidence import bucket_to_ui_value
from app.services.agent.ui.schemas import (
    AgentUIAction,
    AgentUIBlock,
    AgentUIMetric,
    AgentUIValue,
    ErrorBlock,
    InlineEntityMention,
    InteractionBlock,
    InteractionOption,
    MetricGroupBlock,
    NoticeBlock,
    TableBlock,
    TableCell,
    TableColumn,
    TableRow,
    TextBlock,
    UIAnalyticsTimeWindow,
    UIProvenanceMetadata,
    UIVerifyRoute,
)
from app.services.assistant.loop.contracts import DashboardChartToolResult
from app.services.dashboard.bi_bridge import dashboard_query_to_chart_block
from app.utils.time import business_today

_COMPARISON_KIND_LABELS: dict[str, str] = {
    "previous_period": "环比",
    "year_over_year": "同比",
    "segment": "分段对比",
}


def _delta_text(delta: object) -> str:
    ratio_display = getattr(delta, "ratio_display", None)
    absolute_display = getattr(delta, "absolute_display", None)
    if ratio_display and absolute_display:
        return f"{ratio_display}（{absolute_display}）"
    return str(ratio_display or absolute_display or "")


def _delta_ui_value(delta: object) -> AgentUIValue:
    text = _delta_text(delta)
    return AgentUIValue(kind="text", value=text, display=text)

def _text_value(value: object) -> AgentUIValue:
    if value is None:
        return AgentUIValue(kind="text", value=None, display="—")
    if isinstance(value, bool):
        return AgentUIValue(kind="boolean", value=value, display="是" if value else "否")
    if isinstance(value, (int, float)):
        return AgentUIValue(kind="number", value=value, display=str(value))
    return AgentUIValue(kind="text", value=str(value)[:10000], display=str(value)[:10000])


def _provenance(result: MeasureResult) -> UIProvenanceMetadata:
    return _ui_provenance(result.provenance)


def _record_provenance(result: CRMQueryResult) -> UIProvenanceMetadata | None:
    """Record lists carry the same four provenance facts; ``None`` only for a result built without a registry."""
    prov = result.provenance
    return None if prov is None else _ui_provenance(prov)


def _ui_provenance(prov: ProvenanceMetadata) -> UIProvenanceMetadata:
    window = prov.time_window
    if window is None:
        today = business_today().isoformat()
        time_window = UIAnalyticsTimeWindow(start=today, end=today, grain="day", label=f"截至 {today}")
    else:
        time_window = UIAnalyticsTimeWindow(
            start=window.start.isoformat(),
            end=window.end.isoformat(),
            grain=window.grain,
            label=window.label,
        )
    return UIProvenanceMetadata(
        metric_definition=prov.metric_definition,
        time_window=time_window,
        scope_label=prov.scope_label,
        scope_clipped=prov.scope_clipped,
        scope_clip_reason=prov.scope_clip_reason,
        verify_route=UIVerifyRoute(name=prov.verify_route.name, query=dict(prov.verify_route.query)),
    )


def compose_measure_blocks(result: MeasureResult, *, block_id: str = "b_measure_1") -> list[AgentUIBlock]:
    prov = result.provenance
    if result.status == "EMPTY":
        parts = [f"口径：{prov.metric_definition}"]
        if prov.time_window is not None:
            parts.append(f"时间：{prov.time_window.label}")
        if prov.scope_label:
            parts.append(f"范围：{prov.scope_label}")
        blocks: list[AgentUIBlock] = [
            NoticeBlock(
                id=f"{block_id}_empty",
                type="notice",
                tone="info",
                title="没查到数据",
                text=f"当前条件下没有记录（{'；'.join(parts)}）。",
            )
        ]
        if prov.scope_clipped and prov.scope_clip_reason:
            blocks.append(
                NoticeBlock(
                    id=f"{block_id}_scope",
                    type="notice",
                    tone="warning",
                    title="权限范围说明",
                    text=prov.scope_clip_reason,
                )
            )
        if result.warnings:
            text = "；".join(item.message for item in result.warnings if item.message)
            if text:
                blocks.append(
                    NoticeBlock(
                        id=f"{block_id}_warning", type="notice", tone="warning", title="数据范围说明", text=text
                    )
                )
        return blocks

    blocks = []
    is_grouped = any(len(series.buckets) > 1 for series in result.series) or any(
        bool(spec.group_by) or spec.time_grain is not None for spec in result.executed_queries
    )
    deltas_by_metric: dict[str, Any] = {}
    for delta in result.comparisons:
        deltas_by_metric.setdefault(delta.metric_key, delta)

    if not is_grouped:
        primary = [series for series in result.series if series.role == "primary"]
        comparison_series = [series for series in result.series if series.role == "comparison"]
        metrics: list[AgentUIMetric] = []
        for series in primary[:12]:
            bucket = series.buckets[0] if series.buckets else None
            if bucket is None:
                continue
            delta = deltas_by_metric.get(series.key) or deltas_by_metric.get(series.metric_key)
            metrics.append(
                AgentUIMetric(
                    key=series.key[:128],
                    label=series.label[:200],
                    value=bucket_to_ui_value(bucket, series.value_format),
                    change=_delta_ui_value(delta) if delta is not None else None,
                )
            )
        for series in comparison_series:
            if len(metrics) >= 12:
                break
            bucket = series.buckets[0] if series.buckets else None
            if bucket is None:
                continue
            metrics.append(
                AgentUIMetric(
                    key=series.key[:128],
                    label=series.label[:200],
                    value=bucket_to_ui_value(bucket, series.value_format),
                )
            )
        if metrics:
            blocks.append(
                MetricGroupBlock(
                    id=f"{block_id}_metrics",
                    type="metric_group",
                    metrics=metrics,
                    provenance=_provenance(result),
                )
            )

    # Grouped/trend series render as a table so every cell keeps its server display
    # (never a misleading buckets[0] card).
    if is_grouped and result.series:
        columns = [TableColumn(key="bucket", label="分组")]
        visible_series = result.series[:8]
        for series in visible_series:
            columns.append(TableColumn(key=series.key, label=series.label[:200]))
        bucket_count = max(len(series.buckets) for series in result.series)
        single_bucket_deltas: list[tuple[str, Any]] = []
        if bucket_count == 1 and result.comparisons:
            for series in visible_series:
                if series.role != "primary":
                    continue
                delta = deltas_by_metric.get(series.key) or deltas_by_metric.get(series.metric_key)
                if delta is not None and len(columns) < 20:
                    col_key = f"delta__{series.key}"[:128]
                    columns.append(TableColumn(key=col_key, label=f"{series.label[:180]}变化"))
                    single_bucket_deltas.append((col_key, delta))
        rows: list[TableRow] = []
        for idx in range(min(bucket_count, 50)):
            first = result.series[0]
            if idx >= len(first.buckets):
                break
            bucket = first.buckets[idx]
            cells = [TableCell(column_key="bucket", value=_text_value(bucket.label))]
            for series in visible_series:
                if idx < len(series.buckets):
                    cells.append(
                        TableCell(
                            column_key=series.key,
                            value=bucket_to_ui_value(series.buckets[idx], series.value_format),
                            entity_ref=series.buckets[idx].entity_ref,
                        )
                    )
            if idx == 0:
                for col_key, delta in single_bucket_deltas:
                    cells.append(TableCell(column_key=col_key, value=_delta_ui_value(delta)))
            rows.append(TableRow(id=f"row_{idx}", cells=cells))
        if rows:
            blocks.append(
                TableBlock(
                    id=f"{block_id}_table",
                    type="table",
                    columns=columns,
                    rows=rows,
                    provenance=_provenance(result),
                )
            )
        if bucket_count > 1 and result.comparisons:
            label_by_key = {series.key: series.label for series in result.series}
            label_by_key.update({series.metric_key: series.label for series in result.series})
            summary_parts = [
                f"{label_by_key.get(delta.metric_key, delta.metric_key)}"
                f"（{_COMPARISON_KIND_LABELS.get(delta.comparison_kind, delta.comparison_kind)}）：{_delta_text(delta)}"
                for delta in result.comparisons
                if _delta_text(delta)
            ]
            if summary_parts:
                blocks.append(
                    NoticeBlock(
                        id=f"{block_id}_comparison",
                        type="notice",
                        tone="info",
                        title="周期对比变化",
                        text="；".join(summary_parts),
                    )
                )

    if result.warnings:
        text = "；".join(item.message for item in result.warnings if item.message)
        if text:
            blocks.append(
                NoticeBlock(id=f"{block_id}_warning", type="notice", tone="warning", title="数据范围说明", text=text)
            )
    return blocks


def compose_chart_blocks(
    result: DashboardChartToolResult,
    *,
    block_id: str = "b_chart_1",
) -> list[AgentUIBlock]:
    """Project a ``query_chart`` DashboardQueryResponse into a saveable ChartBlock (or MetricGroup/Notice)."""
    resp = result.response
    if resp.status in ("empty", "filtered_empty") or (
        resp.chart_type != "kpi" and (not resp.series or not resp.bucket_keys)
    ):
        parts = [f"对象：{resp.object_label}", f"指标：{resp.metric_label}"]
        if resp.scope_label:
            parts.append(f"范围：{resp.scope_label}")
        blocks: list[AgentUIBlock] = [
            NoticeBlock(
                id=f"{block_id}_empty",
                type="notice",
                tone="info",
                title="没查到数据",
                text=f"当前条件下没有匹配的图表数据（{'；'.join(parts)}）。",
            )
        ]
        if resp.scope_clipped and resp.scope_clip_reason:
            blocks.append(
                NoticeBlock(
                    id=f"{block_id}_scope",
                    type="notice",
                    tone="warning",
                    title="权限范围说明",
                    text=resp.scope_clip_reason,
                )
            )
        return blocks

    if resp.chart_type == "kpi" and resp.kpi is not None:
        from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY

        kpi = resp.kpi
        val = (
            AgentUIValue(kind="money", value=kpi.value, display=kpi.display, currency="CNY")
            if resp.value_format == "money"
            else AgentUIValue(kind="number", value=kpi.value, display=kpi.display)
        )
        change = (
            AgentUIValue(kind="text", value=kpi.delta_display, display=kpi.delta_display)
            if kpi.delta_display
            else None
        )
        today_iso = business_today().isoformat()
        theme = DATA_SEMANTIC_REGISTRY.get(result.config.object_key)
        prov = UIProvenanceMetadata(
            metric_definition=f"{resp.object_label} · {resp.metric_label}",
            time_window=UIAnalyticsTimeWindow(
                start=today_iso,
                end=today_iso,
                grain="day",
                label=f"截至 {today_iso}",
            ),
            scope_label=resp.scope_label or f"本团队 · {resp.object_label}",
            scope_clipped=bool(resp.scope_clipped),
            scope_clip_reason=(
                (resp.scope_clip_reason or "已按当前权限范围收敛统计数据")
                if resp.scope_clipped
                else None
            ),
            verify_route=UIVerifyRoute(
                name=theme.verify_route_name if theme is not None else "Customers",
                query={"scope": "mine" if resp.scope_clipped else "team"},
            ),
        )
        return [
            MetricGroupBlock(
                id=f"{block_id}_metrics",
                type="metric_group",
                metrics=[
                    AgentUIMetric(
                        key="kpi_primary",
                        label=result.title[:200],
                        value=val,
                        change=change,
                    )
                ],
                provenance=prov,
            )
        ]

    blocks = [
        dashboard_query_to_chart_block(
            title=result.title,
            config=result.config,
            response=resp,
            block_id=block_id,
        )
    ]
    if resp.product_filter_note:
        blocks.append(
            NoticeBlock(
                id=f"{block_id}_product_note",
                type="notice",
                tone="info",
                title="口径说明",
                text=resp.product_filter_note,
            )
        )
    return blocks


def _record_value(resource: str, key: str, value: object) -> AgentUIValue:
    """One record cell, read the way the page reads it: by the field's registered kind, never a raw repr.

    Amounts are money with two decimals, counts and other numbers carry thousands separators, a person or
    relation that arrives as a mapping shows its name, and a blank is 「—」.
    """

    if value is None:
        return AgentUIValue(kind="text", value=None, display="—")
    if isinstance(value, bool):
        return AgentUIValue(kind="boolean", value=value, display="是" if value else "否")
    if isinstance(value, dict):
        name = next(
            (
                value[candidate]
                for candidate in ("name", "account_name", "label")
                if isinstance(value.get(candidate), str)
            ),
            None,
        )
        text = name if name is not None else json.dumps(value, ensure_ascii=False, default=str)
        return AgentUIValue(kind="text", value=text[:10000], display=text[:10000])
    if isinstance(value, list):
        names = [
            item
            for item in (value_item if isinstance(value_item, str) else value_item.get("name") for value_item in value)
            if isinstance(item, str)
        ]
        text = (
            "、".join(names)
            if names and len(names) == len(value)
            else json.dumps(value, ensure_ascii=False, default=str)
        )
        return AgentUIValue(kind="text", value=text[:10000], display=text[:10000])
    if isinstance(value, (int, float, Decimal)):
        obj = ALL_RECORD_OBJECTS.get(resource)
        field = obj.field(key) if obj is not None else None
        number = float(value)
        if field is not None and field.kind == "amount":
            display = format_display(Decimal(str(value)), "money")
            return AgentUIValue(kind="money", value=number, display=display, currency="CNY")
        # A negative zero or a float just under zero never reads as 「-0」.
        number = 0.0 if number == 0 else number
        shown = f"{number:,.0f}" if number.is_integer() else f"{number:,}"
        return AgentUIValue(kind="number", value=number, display=shown)
    return AgentUIValue(kind="text", value=str(value)[:10000], display=str(value)[:10000])


def compose_records_blocks(result: CRMQueryResult, *, block_id: str = "b_records_1") -> list[AgentUIBlock]:
    if result.status == "EMPTY" or not result.rows:
        return [
            NoticeBlock(
                id=f"{block_id}_empty",
                type="notice",
                tone="info",
                title="没查到记录",
                text="当前筛选和时间范围内没有匹配记录。",
            )
        ]
    keys: list[str] = []
    for row in result.rows[:1]:
        for key in row:
            if key not in keys:
                keys.append(key)
    columns = [TableColumn(key=key, label=field_label(result.resource, key)) for key in keys[:20]]
    rows: list[TableRow] = []
    for idx, row in enumerate(result.rows[:50]):
        entity_ref = result.entity_refs[idx] if idx < len(result.entity_refs) else None
        cells: list[TableCell] = []
        for key in keys[:20]:
            cells.append(
                TableCell(
                    column_key=key,
                    value=_record_value(result.resource, key, row.get(key)),
                    entity_ref=entity_ref if key == keys[0] else None,
                )
            )
        rows.append(TableRow(id=f"row_{idx}", cells=cells))
    blocks: list[AgentUIBlock] = [
        TableBlock(
            id=f"{block_id}_table",
            type="table",
            columns=columns,
            rows=rows,
            caption=(
                f"来源：{object_label(result.resource)}；"
                f"共 {result.total if result.total is not None else len(result.rows)} 条。"
            ),
            provenance=_record_provenance(result),
        )
    ]
    if result.next_cursor:
        blocks.append(
            NoticeBlock(
                id=f"{block_id}_more",
                type="notice",
                tone="info",
                title="仅展示前 50 条",
                text="完整记录请前往对应列表页查看。",
            )
        )
    if result.warnings:
        text = "；".join(item.message for item in result.warnings if item.message)
        if text:
            blocks.append(
                NoticeBlock(id=f"{block_id}_warning", type="notice", tone="warning", title="数据范围说明", text=text)
            )
    return blocks


def compose_timeline_blocks(result: TimelineResult, *, block_id: str = "b_timeline_1") -> list[AgentUIBlock]:
    if not result.entries:
        return [
            NoticeBlock(
                id=f"{block_id}_empty",
                type="notice",
                tone="info",
                title="没有时间线记录",
                text="当前对象在所选时间范围内没有记录。",
            )
        ]
    columns = [
        TableColumn(key="occurred_at", label="时间"),
        TableColumn(key="kind", label="类型"),
        TableColumn(key="title", label="内容"),
    ]
    rows: list[TableRow] = []
    for idx, entry in enumerate(result.entries[:50]):
        rows.append(
            TableRow(
                id=f"row_{idx}",
                cells=[
                    TableCell(column_key="occurred_at", value=_text_value(entry.occurred_at)),
                    TableCell(column_key="kind", value=_text_value(entry.kind)),
                    TableCell(column_key="title", value=_text_value(entry.title), entity_ref=entry.entity_ref),
                ],
            )
        )
    blocks: list[AgentUIBlock] = [
        TableBlock(
            id=f"{block_id}_table", type="table", columns=columns, rows=rows, caption=f"范围：{result.scope_label}"
        )
    ]
    if result.truncated:
        blocks.append(
            NoticeBlock(
                id=f"{block_id}_truncated",
                type="notice",
                tone="warning",
                title="仅展示近期记录",
                text="完整记录请前往详情页查看。",
            )
        )
    return blocks


def compose_content_blocks(result: ContentSearchResult, *, block_id: str = "b_content_1") -> list[AgentUIBlock]:
    if result.status == "EMPTY" or not result.hits:
        return [
            NoticeBlock(
                id=f"{block_id}_empty", type="notice", tone="info", title="没搜到相关内容", text=result.source_statement
            )
        ]
    columns = [
        TableColumn(key="customer", label="客户"),
        TableColumn(key="occurred_at", label="时间"),
        TableColumn(key="kind", label="类型"),
        TableColumn(key="snippet", label="原话摘录"),
    ]
    rows: list[TableRow] = []
    for idx, hit in enumerate(result.hits[:50]):
        rows.append(
            TableRow(
                id=f"row_{idx}",
                cells=[
                    TableCell(
                        column_key="customer", value=_text_value(hit.customer.display_name), entity_ref=hit.customer
                    ),
                    TableCell(column_key="occurred_at", value=_text_value(hit.occurred_at)),
                    TableCell(column_key="kind", value=_text_value(hit.kind)),
                    TableCell(column_key="snippet", value=_text_value(hit.snippet)),
                ],
            )
        )
    blocks: list[AgentUIBlock] = [
        TableBlock(
            id=f"{block_id}_table",
            type="table",
            columns=columns,
            rows=rows,
            caption=f"来源：{result.source_statement}；范围：{result.scope_label}",
        )
    ]
    if result.degraded_reason:
        blocks.append(
            NoticeBlock(
                id=f"{block_id}_degraded",
                type="notice",
                tone="warning",
                title="部分内容暂不可用",
                text=result.degraded_reason,
            )
        )
    return blocks


def compose_text_block(
    text: str,
    *,
    block_id: str = "b_text_1",
    mentions: list[tuple[str, EntityRef]] | None = None,
) -> TextBlock:
    entity_mentions = [
        InlineEntityMention(quote=quote[:200], entity_ref=ref) for quote, ref in (mentions or []) if quote.strip()
    ][:20]
    return TextBlock(
        id=block_id,
        type="text",
        format="plain",
        text=text,
        entity_mentions=entity_mentions or None,
    )


def compose_notice(
    text: str,
    *,
    title: str | None = None,
    tone: Literal["info", "success", "warning"] = "info",
    block_id: str = "b_notice_1",
    actions: list[AgentUIAction] | None = None,
) -> NoticeBlock:
    return NoticeBlock(
        id=block_id,
        type="notice",
        tone=tone,
        title=title,
        text=text,
        actions=actions or [],
    )


def compose_error(
    *,
    code: str,
    title: str,
    message: str,
    block_id: str = "b_error_1",
    retryable: bool = False,
    actions: list[AgentUIAction] | None = None,
) -> ErrorBlock:
    return ErrorBlock(
        id=block_id,
        type="error",
        code=code,  # type: ignore[arg-type]
        title=title,
        message=message,
        retryable=retryable,
        actions=actions or [],
    )


def compose_threshold_clarification(
    *,
    prompt: str,
    candidates: list[ThresholdCandidate],
    submit_action_id: str,
    block_id: str = "b_threshold_1",
) -> InteractionBlock:
    return InteractionBlock(
        id=block_id,
        type="interaction",
        interaction_id=f"threshold_{submit_action_id[-48:]}",
        interaction_type="choice",
        business_action="loop_threshold_clarify",
        state="ACTIVE",
        prompt=prompt,
        options=[
            InteractionOption(
                value=str(index),
                label=candidate.label,
                description=candidate.description,
            )
            for index, candidate in enumerate(candidates[:5])
        ],
        selection_mode="single",
        min_selections=1,
        max_selections=1,
        submit_on_select=True,
        submit_label="按这个门槛算",
        submit_action_id=submit_action_id,
    )


def compose_today_focus_table(
    rows: list[dict[str, Any]],
    *,
    block_id: str = "b_focus_1",
) -> TableBlock:
    columns = [
        TableColumn(key="urgency", label="紧急程度"),
        TableColumn(key="item", label="事项"),
        TableColumn(key="customer", label="客户"),
        TableColumn(key="due", label="到期/逾期"),
        TableColumn(key="next", label="下一步"),
    ]
    table_rows: list[TableRow] = []
    for idx, row in enumerate(rows[:100]):
        table_rows.append(
            TableRow(
                id=f"row_{idx}",
                cells=[
                    TableCell(column_key="urgency", value=_text_value(row.get("urgency"))),
                    TableCell(column_key="item", value=_text_value(row.get("item"))),
                    TableCell(
                        column_key="customer",
                        value=_text_value(row.get("customer_name")),
                        entity_ref=row.get("entity_ref"),
                    ),
                    TableCell(column_key="due", value=_text_value(row.get("due"))),
                    TableCell(column_key="next", value=_text_value(row.get("next"))),
                ],
            )
        )
    return TableBlock(
        id=block_id,
        type="table",
        columns=columns,
        rows=table_rows,
        caption="仅列出待关注事项，点击客户名可查看详情。",
    )


__all__ = [
    "compose_chart_blocks",
    "compose_content_blocks",
    "compose_error",
    "compose_measure_blocks",
    "compose_notice",
    "compose_records_blocks",
    "compose_text_block",
    "compose_threshold_clarification",
    "compose_timeline_blocks",
    "compose_today_focus_table",
]
