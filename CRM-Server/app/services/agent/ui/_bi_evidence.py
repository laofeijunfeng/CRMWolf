"""Exact-result evidence checks for the serialized assistant BI display."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal

from pydantic import TypeAdapter, ValidationError

from app.services.agent.bi.attribution_evidence import (
    AS_OF_LABEL,
    DELTA_COLUMN_LABEL,
    LATEST_ACTIVITY_COLUMN,
    LATEST_ACTIVITY_LABEL,
    OVERDUE_CAPTION,
    OVERDUE_COLUMN_LABELS,
    OVERDUE_CUSTOMER_GROUP,
    OVERDUE_EMPTY_TEXT,
    OVERDUE_RESOURCE,
    RATE_METRIC,
    STATUS_TEXT,
    STATUS_TITLE,
    TREND_CAPTION,
    trend_delta_text,
    trend_row_label,
    trend_series_label,
)
from app.services.agent.bi.compiler import _TOTAL_BUCKET, _comparison_kind, _composite_key
from app.services.agent.bi.executor import bound_comparison_pairs
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.ui.markdown import project_agent_markdown_to_plain_text
from app.services.agent.ui.schemas import (
    AgentUIBlock,
    AgentUIValue,
    CompositeBlock,
    InteractionOption,
    NoticeBlock,
    UIAnalyticsTimeWindow,
    UIProvenanceMetadata,
    UIVerifyRoute,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.services.agent.bi.orchestrator import BIOrchestrationResult, UnansweredItem
    from app.services.agent.query.schemas import AggregateBucket, AggregateSeries, ComparisonDelta, CRMAnalyticsResult
    from app.services.agent.ui.schemas import AgentUIAction, AgentUIEnvelope, DrilldownTemplate

_Block = dict[str, object]
_Slot = Literal["main", "supplement", "rank"]
_DISPLAY_IDS = {"b_metric_group_1": "metric_group", "b_chart_1": "chart", "b_table_1": "table"}
_BLOCK_ADAPTER: TypeAdapter[AgentUIBlock] = TypeAdapter(AgentUIBlock)
EMPTY_TEXT = "当前筛选条件与权限范围内暂无符合条件的数据。"
_LIMITATION_ID_PREFIX = "b_notice_bi_limitation_"
_NOTICE_TEXT_LIMIT = 10000


def bi_block_id(base: str, slot: _Slot) -> str:
    if slot == "main":
        return base
    if slot == "rank":
        return "b_table_attr_1"
    return f"{base}_supplement"


def warning_notices(messages: tuple[str, ...]) -> list[NoticeBlock]:
    notices: list[NoticeBlock] = []
    batch: list[str] = []
    size = 0

    def flush() -> None:
        notices.append(NoticeBlock(
            id=f"{_LIMITATION_ID_PREFIX}{len(notices) + 1}",
            type="notice", tone="warning", title="统计说明", text="\n".join(batch),
        ))
        batch.clear()

    for text in dict.fromkeys(text.strip() for text in messages if text.strip()):
        if batch and size + 1 + len(text) > _NOTICE_TEXT_LIMIT:
            flush()
            size = 0
        for start in range(0, len(text), _NOTICE_TEXT_LIMIT):
            part = text[start:start + _NOTICE_TEXT_LIMIT]
            size += len(part) + bool(batch)
            batch.append(part)
            if size == _NOTICE_TEXT_LIMIT:
                flush()
                size = 0
    if batch:
        flush()
    return notices


_UNANSWERED_ID_PREFIX = "b_notice_bi_unanswered_"
_STATUS_ID = "b_notice_bi_status_1"


def _merged_single_item(orchestration: BIOrchestrationResult) -> UnansweredItem | None:
    """The one requested item, when nothing was answered and nothing stayed unnamed."""

    status = orchestration.answer_status
    if status is None or status.answered or status.unnamed or status.total != 1 or len(orchestration.unanswered) != 1:
        return None
    return orchestration.unanswered[0]


def answer_status_notice(orchestration: BIOrchestrationResult) -> NoticeBlock | None:
    """The server-owned answer status: what was answered, what was not, and why (CRM-286)."""

    status = orchestration.answer_status
    if status is None:
        return None
    merged = _merged_single_item(orchestration)
    if merged is not None:
        return NoticeBlock(
            id=_STATUS_ID, type="notice", tone="warning",
            title=f"这项没有回答：{merged.item}"[:200], text=merged.reason_text, actions=list(merged.actions),
        )
    if status.evidence:
        # The pack answered with checkable data; the server says so instead of counting items.
        return NoticeBlock(id=_STATUS_ID, type="notice", tone="info", title=STATUS_TITLE, text=STATUS_TEXT)
    names = "、".join(f"「{item.item.split('（', 1)[0]}」" for item in orchestration.unanswered)
    text = ""
    if names:
        text += f"没有回答的是{names}，原因见下方。"
    if status.unnamed:
        text += f"还有 {status.unnamed} 项没有说明确切口径，请补充要查询的指标或口径。"
    return NoticeBlock(
        id=_STATUS_ID, type="notice", tone="warning" if status.answered == 0 else "info",
        title=f"已回答 {status.answered} 项，{status.unanswered + status.unnamed} 项没有回答",
        text=text or "请补充要查询的指标或口径。",
    )


def unanswered_notices(orchestration: BIOrchestrationResult) -> list[NoticeBlock]:
    """One trusted notice per unanswered item, rebuilt from the orchestration, never from the model."""

    if _merged_single_item(orchestration) is not None:
        return []  # the single item is the answer status itself
    return [
        NoticeBlock(
            id=f"{_UNANSWERED_ID_PREFIX}{index}",
            type="notice",
            tone="warning",
            title=item.title,
            text=item.reason_text,
            actions=list(item.actions),
        )
        for index, item in enumerate(orchestration.unanswered, start=1)
    ]


def answer_notices(orchestration: BIOrchestrationResult) -> list[NoticeBlock]:
    """Status first, then one notice per unanswered item; beside a card only the items, never a summary."""

    status = answer_status_notice(orchestration)
    if status is not None and orchestration.answer_status is not None and orchestration.answer_status.waiting:
        status = None
    return [*( [status] if status is not None else [] ), *unanswered_notices(orchestration)]


def notice_action_ids(blocks: list[_Block]) -> set[str]:
    """Action ids issued inside notices; the host persists exactly these refinement records."""

    ids: set[str] = set()
    for block in blocks:
        for action in _items(block.get("actions")) if block.get("type") == "notice" else []:
            action_id = action.get("action_id")
            if isinstance(action_id, str):
                ids.add(action_id)
    return ids


def prioritized_bi_blocks(blocks: list[_Block], limitations: tuple[str, ...]) -> list[_Block]:
    """Keep interaction and evidence ahead of optional prose under the query projector's budget.

    Order: context/card, answer status, result blocks, unanswered items, limitations, prose.
    """

    leading: list[_Block] = []
    display: list[_Block] = []
    unanswered: list[_Block] = []
    prose: list[_Block] = []
    status: _Block | None = None
    for block in blocks:
        kind = block.get("type")
        block_id = block.get("id")
        if block_id == _STATUS_ID:
            status = block
        elif kind in ("analysis_context", "interaction"):
            leading.append(block)
        elif kind == "text":
            prose.append(block)
        elif isinstance(block_id, str) and block_id.startswith(_UNANSWERED_ID_PREFIX):
            unanswered.append(block)
        else:
            display.append(block)
    return [*leading, *([status] if status is not None else []), *display, *unanswered,
            *(notice.model_dump(mode="json") for notice in warning_notices(limitations)), *prose]


def selected_bi_blocks(envelope: AgentUIEnvelope | None) -> list[AgentUIBlock]:
    """Flatten the validated display for replay; persist the process trace separately."""

    if envelope is None:
        return []
    leading: list[AgentUIBlock] = []
    display: list[AgentUIBlock] = []
    for block in envelope.blocks:
        if isinstance(block, CompositeBlock):
            display.extend(block.blocks)
        elif block.type in ("analysis_context", "interaction"):
            leading.append(block)
        elif block.type != "process":
            display.append(block)
    return [*leading, *display]


def _scalar_table_lines(block: _Block) -> list[str]:
    columns = _items(block.get("columns"))
    rows = _items(block.get("rows"))
    if len(rows) != 1 or not any(col.get("key") == "dim" and col.get("label") == "指标" for col in columns):
        return []
    cells = {cell["column_key"]: cell.get("value") for cell in _items(rows[0].get("cells"))
             if isinstance(cell.get("column_key"), str)}
    dimension = cells.get("dim")
    if not isinstance(dimension, dict) or dimension.get("value") != _TOTAL_BUCKET[1]:
        return []
    lines: list[str] = []
    for col in columns:
        key, label = col.get("key"), col.get("label")
        if not isinstance(key, str) or key == "dim" or not isinstance(label, str):
            continue
        if isinstance(value := cells.get(key), dict):
            raw = value.get("value")
            display = value.get("display") or ("暂无数据" if raw is None else str(raw))
            lines.append(f"{label}：{display}")
    return lines


def bi_plain_content(blocks: list[_Block]) -> str:
    """Build the plain reply only from retained display parts, without invisible values."""
    lines: list[str] = []
    for block in blocks:
        kind = block.get("type")
        if kind in ("notice", "text"):
            text = block.get("text")
            title, block_id = block.get("title"), block.get("id")
            if isinstance(text, str):
                body = project_agent_markdown_to_plain_text(text) if block.get("format") == "markdown" else text
                names_item = isinstance(block_id, str) and block_id.startswith((_UNANSWERED_ID_PREFIX, _STATUS_ID))
                lines.append(f"{title}。{body}" if names_item and isinstance(title, str) and title else body)
        elif kind == "interaction" and isinstance(prompt := block.get("prompt"), str):
            lines.append(project_agent_markdown_to_plain_text(prompt))
        elif kind == "metric_group":
            for metric in _items(block.get("metrics")):
                label = metric.get("label")
                value, change = metric.get("value"), metric.get("change")
                if not isinstance(label, str) or not isinstance(value, dict):
                    continue
                display = value.get("display") or "暂无数据"
                delta = change.get("display") if isinstance(change, dict) else None
                lines.append(f"{label}：{display}（对比变化：{delta}）" if delta else f"{label}：{display}")
        elif kind in ("chart", "table"):
            if kind == "table" and (facts := _scalar_table_lines(block)):
                lines.extend(facts)
                continue
            label = block.get("title" if kind == "chart" else "caption")
            if isinstance(label, str):
                lines.append(f"{label}：详见{'图表' if kind == 'chart' else '表格'}。")
    return "\n".join(dict.fromkeys(line for line in lines if line.strip())) or "未能展示可核对的分析结果。"


def is_entity_grouped(result: CRMAnalyticsResult) -> bool:
    if result.series and any(bucket.entity_ref is not None for bucket in result.series[0].buckets):
        return True
    theme = DEFAULT_SEMANTIC_REGISTRY.get(result.resource)
    if theme is not None and result.executed_query.group_by:
        dimension = theme.dimension(result.executed_query.group_by[0])
        return dimension is not None and dimension.kind == "entity"
    return False


def main_occupies_rank_slot(main: CRMAnalyticsResult | None) -> bool:
    """The display keeps one entity table per answer; a rank beside it would never be shown."""

    if main is None or main.status != "SUCCESS" or main.executed_query.time_grain is not None:
        return False
    return (
        bool(main.executed_query.group_by) and is_entity_grouped(main)
        and any(series.role == "primary" and series.buckets for series in main.series)
    )


def rank_result(orchestration: BIOrchestrationResult) -> CRMAnalyticsResult | None:
    rank = orchestration.attribution_entities
    if rank is None or rank.status == "EMPTY" or main_occupies_rank_slot(orchestration.analytics_result):
        return None
    return rank


def empty_notice(result: CRMAnalyticsResult, block_id: str, *, overdue_evidence: bool = False) -> NoticeBlock:
    if overdue_evidence:
        # The overdue table's own empty state sits where the table would be.
        return NoticeBlock(id=block_id, type="notice", tone="info", title=None, text=OVERDUE_EMPTY_TEXT)
    reason = result.provenance.scope_clip_reason
    comparative = result.executed_query.compare_period is not None
    text = f"当前统计期间，{EMPTY_TEXT}" if comparative else EMPTY_TEXT
    if block_id.endswith("_supplement"):
        text = f"补充查询：{text}"
    return NoticeBlock(
        id=block_id, type="notice", tone="info",
        title="本期暂无符合条件的数据" if comparative else "暂无符合条件的数据",
        text=f"{text}（{reason}）" if reason else text,
    )


def scope_notice(result: CRMAnalyticsResult, slot: _Slot) -> NoticeBlock | None:
    reason = result.provenance.scope_clip_reason
    if result.status != "SUCCESS" or not reason:
        return None
    return NoticeBlock(
        id=bi_block_id("b_notice_scope_1", slot), type="notice", tone="info",
        title="数据范围说明" if slot == "main" else "补充查询范围说明", text=reason,
    )


def ui_provenance(result: CRMAnalyticsResult, *, as_of: bool = False) -> UIProvenanceMetadata:
    prov = result.provenance
    window = prov.time_window
    if window is None:
        today = business_today().isoformat()
        # A current-state fact has no period; name the day it was read instead of "all time".
        time_window = UIAnalyticsTimeWindow(
            start=today, end=today, grain="day", label=AS_OF_LABEL.format(today=today) if as_of else "全部时间",
        )
    else:
        time_window = UIAnalyticsTimeWindow(
            start=window.start.isoformat(), end=window.end.isoformat(), grain=window.grain, label=window.label,
        )
    return UIProvenanceMetadata(
        metric_definition=prov.metric_definition,
        time_window=time_window,
        scope_label=prov.scope_label,
        scope_clipped=prov.scope_clipped,
        scope_clip_reason=prov.scope_clip_reason,
        verify_route=UIVerifyRoute(name=prov.verify_route.name, query=dict(prov.verify_route.query)),
    )


def bucket_to_ui_value(
    bucket: AggregateBucket, value_format: Literal["money", "number", "decimal", "ratio"]
) -> AgentUIValue:
    numeric = float(bucket.value) if bucket.value is not None else None
    if value_format == "money":
        return AgentUIValue(kind="money", value=numeric, display=bucket.display, currency="CNY")
    return AgentUIValue(kind="number", value=numeric, display=bucket.display)


def delta_to_ui_value(delta: ComparisonDelta) -> AgentUIValue:
    text = delta.ratio_display or delta.absolute_display
    return AgentUIValue(kind="text", value=text, display=text)


def dimension_label(result: CRMAnalyticsResult) -> str:
    if result.executed_query.time_grain is None and not result.executed_query.group_by:
        return "指标"
    theme = DEFAULT_SEMANTIC_REGISTRY.get(result.resource)
    if theme is not None and result.executed_query.group_by:
        dimension = theme.dimension(result.executed_query.group_by[0])
        if dimension is not None:
            return dimension.label
    return "分组"


def normalize_point_date(raw_key: str) -> str | None:
    key = raw_key.strip()
    if len(key) == 7 and key[4:6] == "-Q" and key[6] in "1234":
        key = f"{key[:4]}-{(int(key[6]) - 1) * 3 + 1:02d}-01"
    elif len(key) == 7 and key[4] == "-":
        key += "-01"
    elif len(key) == 4 and key.isdigit():
        key += "-01-01"
    if len(key) == 10 and key[4] == key[7] == "-":
        try:
            date.fromisoformat(key)
        except ValueError:
            return None
        return key
    return None


def _group_key(series: AggregateSeries, suffix: str = "") -> str | None:
    prefix = f"{series.metric_key}|"
    if not series.key.startswith(prefix) or not series.key.endswith(suffix):
        return None
    return series.key[len(prefix):len(series.key) - len(suffix)] or None


def comparison_sources(
    result: CRMAnalyticsResult, sources: dict[str, AggregateSeries],
) -> dict[str, AggregateSeries]:
    """Bind primary keys to prior series using compiler identities, never display labels."""
    spec = result.executed_query
    period = spec.compare_period
    if period is None:
        return {}
    kind = _comparison_kind(period)
    bound = bound_comparison_pairs(result)
    if bound is not None:
        # Identities bound at the executor boundary while the compiler order was still intact.
        pairs: dict[str, AggregateSeries] = {}
        for primary_key, prior_key in bound:
            primary, prior = sources.get(primary_key), sources.get(prior_key)
            if (
                primary is not None and prior is not None and prior.role == "comparison"
                and prior.metric_key == primary.metric_key and prior.value_format == primary.value_format
                and prior.comparison_kind == kind
            ):
                pairs[primary.key] = prior
        return pairs
    grouped_trend = spec.time_grain is not None and bool(spec.group_by)
    groups: set[str] = set()
    if grouped_trend:
        # A short key from another metric can prove the identity behind a hashed key.
        for series in sources.values():
            if series.role == "primary":
                token = _group_key(series)
            elif series.comparison_kind == kind:
                token = _group_key(series, f"|{period}")
            else:
                continue
            if token is not None:
                groups.add(token)

    pairs: dict[str, AggregateSeries] = {}
    for primary in sources.values():
        if primary.role != "primary":
            continue
        metric = primary.metric_key
        if grouped_trend:
            matches = [group for group in groups if _composite_key([metric, group]) == primary.key]
            if len(matches) != 1:
                continue
            key = _composite_key([metric, matches[0], period])
        else:
            if primary.key != metric:
                continue
            key = f"{metric}__{period}"
        prior = sources.get(key)
        if (
            prior is not None and prior.role == "comparison" and prior.metric_key == metric
            and prior.value_format == primary.value_format and prior.comparison_kind == kind
        ):
            pairs[primary.key] = prior
    return pairs


def same_bucket(left: AggregateBucket, right: AggregateBucket) -> bool:
    return left.key == right.key and left.label == right.label and left.entity_ref == right.entity_ref


def has_numeric_prior(result: CRMAnalyticsResult, coverage: dict[str, set[int]] | None = None) -> bool:
    sources = unique_series(result)
    return any(
        prior_bucket.value is not None and same_bucket(bucket, prior_bucket)
        and (coverage is None or index in coverage.get(prior.key, ()))
        for key, prior in comparison_sources(result, sources).items()
        for index, (bucket, prior_bucket) in enumerate(zip(sources[key].buckets, prior.buckets, strict=False))
    )


def scalar_deltas(
    result: CRMAnalyticsResult, sources: dict[str, AggregateSeries], pairs: dict[str, AggregateSeries],
) -> dict[str, tuple[str, ComparisonDelta]]:
    if not pairs or result.executed_query.time_grain is not None or result.executed_query.group_by:
        return {}
    columns: dict[str, tuple[str, ComparisonDelta]] = {}
    keys = {series.key for series in result.series}
    for key, prior in pairs.items():
        primary = sources[key]
        if len(primary.buckets) != 1 or len(prior.buckets) != 1:
            continue
        current_bucket, prior_bucket = primary.buckets[0], prior.buckets[0]
        if current_bucket.value is None or prior_bucket.value is None or not same_bucket(current_bucket, prior_bucket):
            continue
        deltas = [d for d in result.comparisons if d.metric_key == key and d.comparison_kind == prior.comparison_kind]
        delta_key = _composite_key([f"delta__{key}"])
        if len(deltas) == 1 and delta_key not in keys:
            keys.add(delta_key)
            columns[delta_key] = (key, deltas[0])
    return columns


def delta_label(primary: AggregateSeries) -> str:
    return f"{primary.label[:196]}（变化）"


def _items(value: object) -> list[_Block]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _value_matches(value: object, expected: AgentUIValue) -> bool:
    # Python considers bools numeric; the wire contract does not. Numbers use the same
    # Decimal-to-JSON-number conversion as the projection while display remains exact.
    return (
        isinstance(value, dict) and not isinstance(value.get("value"), bool)
        and value == expected.model_dump(mode="json")
    )


def unique_series(result: CRMAnalyticsResult) -> dict[str, AggregateSeries]:
    counts = Counter(series.key for series in result.series)
    metrics = {metric.key for metric in result.executed_query.metrics}
    return {
        series.key: series for series in result.series
        if counts[series.key] == 1 and series.metric_key in metrics
    }


def _metrics(block: _Block, result: CRMAnalyticsResult, coverage: dict[str, set[int]]) -> _Block | None:
    if result.executed_query.time_grain is not None or result.executed_query.group_by:
        return None
    sources = unique_series(result)
    metrics = []
    for item in _items(block.get("metrics")):
        key = item.get("key")
        if not isinstance(key, str) or key in coverage or (series := sources.get(key)) is None:
            continue
        if (
            series.role != "primary" or key != series.metric_key or len(series.buckets) != 1
            or item.get("label") != series.label
            or not _value_matches(item.get("value"), bucket_to_ui_value(series.buckets[0], series.value_format))
            or set(item) - {"key", "label", "value", "change"}
        ):
            continue
        coverage[key] = {0}
        metrics.append({**item, "change": None})
    return {**block, "metrics": metrics} if metrics else None


def _chart(block: _Block, result: CRMAnalyticsResult, coverage: dict[str, set[int]]) -> _Block | None:
    sources = unique_series(result)
    rendered = _items(block.get("series"))
    if not rendered:
        return None
    key = rendered[0].get("key")
    primary = sources.get(key) if isinstance(key, str) else None
    if primary is None or primary.role != "primary" or block.get("title") != primary.label:
        return None
    if block.get("unit") != ("CNY" if primary.value_format == "money" else None):
        return None
    line = block.get("chart_type") == "line"
    if line != (result.executed_query.time_grain is not None) or (not line and not result.executed_query.group_by):
        return None
    axis_key = "points" if line else "categories"
    axis = block.get(axis_key)
    if not isinstance(axis, list):
        return None
    bucket_keys = [normalize_point_date(bucket.key) if line else bucket.key for bucket in primary.buckets]
    counts = Counter(bucket_keys)
    by_key = {key: i for i, key in enumerate(bucket_keys) if key is not None and counts[key] == 1}
    indices: list[tuple[int, int]] = []
    seen: set[str] = set()
    for i, point in enumerate(axis):
        if not isinstance(point, dict) or not isinstance(point.get("key"), str):
            continue
        key = point["key"]
        if key in seen or (index := by_key.get(key)) is None:
            continue
        label = primary.buckets[index].label
        if point.get("label") != (label[:50] if line else label):
            continue
        if set(point) - ({"key", "label"} if line else {"key", "label", "drilldown_action_id"}):
            continue
        seen.add(key)
        indices.append((i, index))

    def values_for(item: _Block, source: AggregateSeries) -> list[object] | None:
        values = item.get("values")
        if (
            not isinstance(values, list) or item.get("label") != source.label
            or item.get("role") != source.role or item.get("comparison_kind") != source.comparison_kind
            or set(item) - {"key", "label", "role", "comparison_kind", "values"}
        ):
            return None
        return values

    def point_matches(values: list[object], source: AggregateSeries, ui_index: int, index: int) -> bool:
        if ui_index >= len(values) or index >= len(source.buckets):
            return False
        bucket = source.buckets[index]
        anchor = primary.buckets[index]
        return (
            same_bucket(bucket, anchor)
            and _value_matches(values[ui_index], bucket_to_ui_value(bucket, source.value_format))
        )

    values = values_for(rendered[0], primary)
    if values is None:
        return None
    indices = [(i, index) for i, index in indices if point_matches(values, primary, i, index)]
    if any(primary.buckets[index].value is None for _, index in indices):
        return None
    if line:
        indices.sort(key=lambda pair: bucket_keys[pair[1]] or "")
    if not indices:
        return None
    coverage[primary.key] = {index for _, index in indices}
    series = [{**rendered[0], "values": [values[i] for i, _ in indices]}]
    prior = comparison_sources(result, sources).get(primary.key)
    for item in rendered[1:]:
        key = item.get("key")
        if prior is None or key != prior.key or key in coverage or block.get("chart_type") in {"donut", "funnel"}:
            continue
        source = prior
        values = values_for(item, source)
        if values is None or not all(
            point_matches(values, source, i, index) and source.buckets[index].value is not None
            for i, index in indices
        ):
            continue
        coverage[key] = {index for _, index in indices}
        series.append({**item, "values": [values[i] for i, _ in indices]})
    return {**block, axis_key: [axis[i] for i, _ in indices], "series": series}


@dataclass(frozen=True)
class EvidenceShape:
    """How one evidence result is tabulated; the composer and the wire audit share it."""

    kind: Literal["trend", "overdue"]
    labels: Mapping[str, str]
    dim_label: str
    caption: str


def overdue_evidence(orchestration: BIOrchestrationResult, result: CRMAnalyticsResult) -> bool:
    """Whether ``result`` is the overdue table of an evidence answer."""

    return orchestration.evidence is not None and result.resource == OVERDUE_RESOURCE


def evidence_shape(result: CRMAnalyticsResult, orchestration: BIOrchestrationResult) -> EvidenceShape | None:
    """The tabulation of an evidence result, or None for any other result."""

    if orchestration.evidence is None:
        return None
    spec = result.executed_query
    if result.resource == OVERDUE_RESOURCE and spec.group_by == [OVERDUE_CUSTOMER_GROUP]:
        return EvidenceShape(kind="overdue", labels=OVERDUE_COLUMN_LABELS, dim_label="客户", caption=OVERDUE_CAPTION)
    if spec.time_grain is not None and spec.compare_period is not None and spec.metrics[0].key == RATE_METRIC:
        sources = unique_series(result)
        primary = next((s for s in sources.values() if s.role == "primary" and s.buckets), None)
        if primary is None:
            return None
        labels = {primary.key: trend_series_label(primary)}
        prior = comparison_sources(result, sources).get(primary.key)
        if prior is not None:
            labels[prior.key] = trend_series_label(prior)
        return EvidenceShape(kind="trend", labels=labels, dim_label="月份", caption=TREND_CAPTION)
    return None


def evidence_delta_column(result: CRMAnalyticsResult) -> tuple[str, list[AgentUIValue | None]] | None:
    """The per-row change column of an evidence trend result; a None entry withholds that cell."""

    sources = unique_series(result)
    primary = next((s for s in sources.values() if s.role == "primary" and s.buckets), None)
    if primary is None:
        return None
    prior = comparison_sources(result, sources).get(primary.key)
    if prior is None:
        return None
    values: list[AgentUIValue | None] = []
    for index, bucket in enumerate(primary.buckets):
        previous = prior.buckets[index].value if index < len(prior.buckets) else None
        if bucket.value is None or previous is None:
            values.append(None)
            continue
        text = trend_delta_text(bucket.value, previous, primary.value_format)
        values.append(AgentUIValue(kind="text", value=text, display=text))
    return f"{primary.key}__delta", values


def _table(
    block: _Block,
    result: CRMAnalyticsResult,
    coverage: dict[str, set[int]],
    *,
    shape: EvidenceShape | None = None,
    row_notes: Mapping[str, str] | None = None,
) -> _Block | None:
    sources = unique_series(result)
    pairs = comparison_sources(result, sources)
    prior_owners = {prior.key: sources[key] for key, prior in pairs.items()}
    deltas = scalar_deltas(result, sources, pairs)
    primary = next((s for s in result.series if s.role == "primary" and s.buckets), None)
    if primary is None:
        return None
    trend_delta = evidence_delta_column(result) if shape is not None and shape.kind == "trend" else None
    counts = Counter(bucket.key for bucket in primary.buckets)
    anchors = {
        f"row_{i + 1}": (i, bucket) for i, bucket in enumerate(primary.buckets)
        if counts[bucket.key] == 1
    }
    columns: dict[str, _Block] = {}
    for column in _items(block.get("columns")):
        key = column.get("key")
        if not isinstance(key, str) or key in columns:
            continue
        if key == "dim":
            expected = {
                "key": key, "label": shape.dim_label if shape is not None else dimension_label(result), "align": "left",
            }
        elif (source := sources.get(key)) is not None:
            if source.role == "comparison" and key not in prior_owners:
                continue
            label = shape.labels.get(key, source.label) if shape is not None else source.label
            expected = {"key": key, "label": label, "align": "right"}
        elif (delta := deltas.get(key)) is not None:
            expected = {"key": key, "label": delta_label(sources[delta[0]]), "align": "right"}
        elif trend_delta is not None and key == trend_delta[0]:
            expected = {"key": key, "label": DELTA_COLUMN_LABEL, "align": "right"}
        elif shape is not None and shape.kind == "overdue" and key == LATEST_ACTIVITY_COLUMN:
            expected = {"key": key, "label": LATEST_ACTIVITY_LABEL, "align": "left"}
        else:
            continue
        if column == expected:
            columns[key] = column
    if "dim" not in columns:
        return None

    rows = []
    seen: set[str] = set()
    for row in _items(block.get("rows")):
        row_id = row.get("id")
        if not isinstance(row_id, str) or row_id in seen or row_id not in anchors or set(row) != {"id", "cells"}:
            continue
        index, anchor = anchors[row_id]
        cells = _items(row.get("cells"))
        cell_counts = Counter(cell.get("column_key") for cell in cells if isinstance(cell.get("column_key"), str))
        ref = anchor.entity_ref.model_dump(mode="json") if anchor.entity_ref is not None else None
        heading = trend_row_label(result, index) if shape is not None and shape.kind == "trend" else anchor.label
        dim_value = AgentUIValue(kind="text", value=heading, display=heading)
        dimension = next((cell for cell in cells if cell.get("column_key") == "dim"), None)
        if (
            dimension is None or cell_counts["dim"] != 1 or dimension.get("entity_ref") != ref
            or not _value_matches(dimension.get("value"), dim_value)
            or set(dimension) - {"column_key", "value", "entity_ref"}
        ):
            continue
        accepted = [dimension]
        for cell in cells:
            key = cell.get("column_key")
            if not isinstance(key, str) or key == "dim" or cell_counts[key] != 1 or key not in columns:
                continue
            if cell.get("entity_ref") is not None or set(cell) - {"column_key", "value", "entity_ref"}:
                continue
            if (delta := deltas.get(key)) is not None:
                if index != 0 or not same_bucket(sources[delta[0]].buckets[0], anchor):
                    continue
                expected_value = delta_to_ui_value(delta[1])
            elif trend_delta is not None and key == trend_delta[0]:
                change = trend_delta[1][index] if index < len(trend_delta[1]) else None
                if change is None:
                    continue
                expected_value = change
            elif shape is not None and shape.kind == "overdue" and key == LATEST_ACTIVITY_COLUMN:
                # A note is a server-read fact about this row's own customer; nothing else may stand in.
                note = (
                    row_notes.get(anchor.entity_ref.public_id)
                    if anchor.entity_ref is not None and row_notes is not None else None
                )
                if note is None:
                    continue
                expected_value = AgentUIValue(kind="text", value=note, display=note)
            else:
                source = sources[key]
                if index >= len(source.buckets) or not same_bucket(source.buckets[index], anchor):
                    continue
                owner = prior_owners.get(key)
                if owner is not None and (index >= len(owner.buckets) or not same_bucket(owner.buckets[index], anchor)):
                    continue
                expected_value = bucket_to_ui_value(source.buckets[index], source.value_format)
            if not _value_matches(cell.get("value"), expected_value):
                continue
            coverage.setdefault(key, set()).add(index)
            accepted.append(cell)
        if len(accepted) > 1:
            rows.append({**row, "cells": accepted})
            seen.add(row_id)
    if not rows:
        return None
    caption = block.get("caption")
    allowed_captions = {primary.label, shape.caption if shape is not None else primary.label}
    return {
        **block, "caption": caption if isinstance(caption, str) and caption in allowed_captions else None,
        "columns": [column for key, column in columns.items() if key == "dim" or key in coverage], "rows": rows,
    }


def _coverage_notice(result: CRMAnalyticsResult, coverage: dict[str, set[int]], slot: _Slot) -> str | None:
    primaries = [s for s in result.series if s.role == "primary"]
    absent = {m.key for m in result.executed_query.metrics} - {s.metric_key for s in primaries}
    sources = unique_series(result)
    pairs = comparison_sources(result, sources)
    comparative = result.executed_query.compare_period is not None
    empty = result.status == "EMPTY"
    missing = set() if empty else absent
    comparison_missing = set(absent) if comparative and not empty else set()
    change_missing: set[str] = set()
    for primary in primaries:
        if not empty and (not primary.buckets or len(coverage.get(primary.key, ())) != len(primary.buckets)):
            missing.add(primary.metric_key)
        if comparative:
            prior = pairs.get(primary.key)
            if prior is None:
                # EMPTY without returned series is a compiler limitation, not a wire omission.
                if not empty or primary.buckets:
                    comparison_missing.add(primary.metric_key)
            elif empty:
                covered = coverage.get(prior.key, ())
                if any(i not in covered and bucket.value is not None for i, bucket in enumerate(prior.buckets)):
                    comparison_missing.add(primary.metric_key)
            elif not prior.buckets or len(coverage.get(prior.key, ())) != len(prior.buckets):
                comparison_missing.add(primary.metric_key)
    if empty:
        paired = {prior.key for prior in pairs.values()}
        comparison_missing.update(
            s.metric_key for s in result.series if s.role == "comparison" and s.key not in paired
            and any(bucket.value is not None for bucket in s.buckets)
        )
    for key, (metric, _) in scalar_deltas(result, sources, pairs).items():
        if key not in coverage:
            change_missing.add(metric)

    theme = DEFAULT_SEMANTIC_REGISTRY.get(result.resource)

    def labels(keys: set[str]) -> str:
        names = []
        for key in sorted(keys):
            metric = (theme.metric(key) or theme.derived_metric(key)) if theme is not None else None
            names.append(metric.label if metric is not None else "查询指标")
        return "、".join(dict.fromkeys(names))

    parts = []
    if missing or not (primaries or empty):
        parts.append(f"{labels(missing) or '查询指标'}的部分数据未能展示")
    if comparison_missing:
        parts.append(f"{labels(comparison_missing)}的部分对比数据未能展示")
    if change_missing:
        parts.append(f"{labels(change_missing)}的对比变化未能展示")
    if not parts:
        return None
    role = {"main": "查询结果", "supplement": "补充结果", "rank": "排序参考"}[slot]
    return f"{role}：{'；'.join(parts)}。"


def audit_bi_blocks(
    orchestration: BIOrchestrationResult, blocks: list[_Block],
) -> tuple[list[_Block], tuple[str, ...]]:
    """Validate the wire blocks that will be saved, not an earlier projection or pooled metrics."""
    slots: dict[_Slot, CRMAnalyticsResult | None] = {
        "main": orchestration.analytics_result,
        "supplement": orchestration.supplemental_result,
        "rank": rank_result(orchestration),
    }
    audit = {"chart": _chart, "table": _table, "metric_group": _metrics}
    bindings = {
        bi_block_id(base_id, slot): (slot, kind)
        for slot in slots for base_id, kind in _DISPLAY_IDS.items()
        if slot != "rank" or kind == "table"
    }
    expected_notices: dict[str, _Block] = {}
    empty_with_prior: set[_Slot] = set()
    for slot, result in slots.items():
        if result is None or result.resource != result.executed_query.resource:
            continue
        if result.status == "EMPTY":
            notice = empty_notice(
                result, bi_block_id("b_notice_1", slot), overdue_evidence=overdue_evidence(orchestration, result),
            )
            if has_numeric_prior(result):
                empty_with_prior.add(slot)
        elif slot != "rank":
            notice = scope_notice(result, slot)
            if notice is not None and any(notice.text in text for text in orchestration.limitations):
                notice = None
        else:
            notice = None
        if notice is not None:
            expected_notices[notice.id] = notice.model_dump(mode="json")

    # The answer status and unanswered items are server-owned: only the exact rebuilt block may survive the wire.
    for notice in answer_notices(orchestration):
        expected_notices[notice.id] = notice.model_dump(mode="json")

    seen_slots: set[_Slot] = set()
    seen_ids: set[str] = set()
    output: list[_Block] = []
    notices: list[str] = []
    discarded = False
    for block in blocks:
        block_id, kind = block.get("id"), block.get("type")
        if not isinstance(block_id, str) or block_id in seen_ids:
            discarded = True
            continue
        if block_id.startswith(_LIMITATION_ID_PREFIX):
            # The caller regenerates this reserved namespace from trusted disclosures.
            discarded |= kind != "notice"
            continue
        if (expected := expected_notices.get(block_id)) is not None:
            if block == expected:
                output.append(block)
                seen_ids.add(block_id)
            else:
                discarded = True
            continue
        bound = bindings.get(block_id)
        if bound is None:
            if kind not in ("analysis_context", "interaction", "text") or block_id in {
                "b_notice_1", "b_notice_1_supplement", "b_notice_scope_1", "b_notice_scope_1_supplement",
                "b_process_1", "b_composite_1",
            }:
                discarded = True
            else:
                output.append(block)
                seen_ids.add(block_id)
            continue
        slot, expected_kind = bound
        result = slots[slot]
        shape = (
            evidence_shape(result, orchestration)
            if slot != "rank" and result is not None and orchestration.evidence is not None else None
        )
        if (
            slot in seen_slots or kind != expected_kind or result is None
            or result.resource != result.executed_query.resource
            or (result.status == "EMPTY" and (slot not in empty_with_prior or kind == "metric_group"))
            or block.get("provenance") != ui_provenance(
                result, as_of=shape is not None and shape.kind == "overdue",
            ).model_dump(mode="json")
        ):
            discarded = True
            continue
        coverage: dict[str, set[int]] = {}
        safe = (
            _table(block, result, coverage, shape=shape, row_notes=orchestration.row_notes)
            if expected_kind == "table" else audit[expected_kind](block, result, coverage)
        )
        if safe is not None and expected_kind == "chart":
            safe = _audit_chart_actions(safe, result, orchestration if slot == "main" else None)
        if safe is not None and result.status == "EMPTY" and not has_numeric_prior(result, coverage):
            safe = None
            coverage.clear()
        if safe is not None:
            try:
                _BLOCK_ADAPTER.validate_python(safe)
            except ValidationError:
                safe = None
                coverage.clear()
        if safe is not None:
            output.append(safe)
            seen_ids.add(block_id)
        if (notice := _coverage_notice(result, coverage, slot)) is not None:
            notices.append(notice)
        elif safe != block:
            # Extra or altered, unsupported fields may have been withheld without reducing coverage.
            discarded = True
        seen_slots.add(slot)
    output.extend(notice for key, notice in expected_notices.items() if key not in seen_ids)
    for slot, result in slots.items():
        if result is not None and slot not in seen_slots and (notice := _coverage_notice(result, {}, slot)) is not None:
            notices.append(notice)
    if discarded:
        notices.append("部分展示数据无法与对应查询结果核对，已不予展示。")
    return output, tuple(notices)


def drilldown_action_id(
    orchestration: BIOrchestrationResult, result: CRMAnalyticsResult, template: DrilldownTemplate, key: str,
) -> str | None:
    spec = result.executed_query
    if result.status != "SUCCESS" or spec.time_grain is not None or len(spec.group_by) != 1 or key == "__null__":
        return None
    action_id = orchestration.drilldown_action_ids.get(key)
    record = orchestration.issued_refinements.get(action_id) if action_id is not None else None
    if (
        record is None or record.action_id != action_id or record.consumed_at is not None
        or record.base_context is None or record.base_context.spec != spec
        or record.target_spec.resource != result.resource
        or (orchestration.analysis_context is not None and record.base_context != orchestration.analysis_context)
        or record.target_spec.group_by != [template.dimension]
        or not any(
            flt.field == spec.group_by[0] and flt.operator == "eq" and flt.value == key
            for flt in record.target_spec.filters
        )
    ):
        return None
    return action_id


def _audit_chart_actions(
    block: _Block, result: CRMAnalyticsResult, orchestration: BIOrchestrationResult | None,
) -> _Block:
    template = (
        orchestration.drilldown_template
        if orchestration is not None and block.get("chart_type") != "line" else None
    )
    if template is not None and block.get("drilldown_action_template") != template.model_dump(mode="json"):
        template = None
    safe = dict(block)
    has_actions = False
    if isinstance(block.get("categories"), list):
        categories = []
        for category in _items(block["categories"]):
            key, action_id = category.get("key"), category.get("drilldown_action_id")
            expected = (
                drilldown_action_id(orchestration, result, template, key)
                if template is not None and orchestration is not None and isinstance(key, str) else None
            )
            if expected is not None and action_id == expected:
                has_actions = True
            elif "drilldown_action_id" in category:
                category = {k: v for k, v in category.items() if k != "drilldown_action_id"}
            categories.append(category)
        safe["categories"] = categories
    if not has_actions:
        safe.pop("drilldown_action_template", None)
    return safe


def authenticated_bi_suggestions(
    orchestration: BIOrchestrationResult, actions: list[AgentUIAction],
) -> list[_Block]:
    """Deduplicate issued suggestions before the query projector selects the visible ones."""
    seen = set(orchestration.drilldown_action_ids.values())
    issued_suggestions = {action.action_id: action for action in orchestration.suggested_actions}
    suggestions: list[_Block] = []
    for action in actions:
        if action.type != "query_refinement":
            continue
        action_id = action.action_id
        if action_id in seen or issued_suggestions.get(action_id) != action:
            continue
        record = orchestration.issued_refinements.get(action_id)
        if (
            record is None or record.action_id != action_id or record.consumed_at is not None
            or record.base_context != orchestration.analysis_context
            or record.refinement_patch != action.refinement_patch or record.label != action.label
        ):
            continue
        seen.add(action_id)
        suggestions.append(action.model_dump(mode="json"))
    return suggestions


def authenticated_bi_clarification(orchestration: BIOrchestrationResult) -> _Block | None:
    """Only the exact active choice bound to the issued record can grant consent."""
    card, issued = orchestration.interaction_block, orchestration.issued_clarification
    if (
        card is None or issued is None or issued.consumed_at is not None
        or card.state != "ACTIVE" or card.business_action != "bi_clarify"
        or card.submit_action_id != issued.submit_action_id or card.interaction_id != issued.submit_action_id
        or card.prompt != issued.prompt or card.hint != issued.title
        or card.options != [
            InteractionOption(value=option.value, label=option.label, description=option.description)
            for option in issued.options
        ]
    ):
        return None
    return card.model_dump(mode="json")
