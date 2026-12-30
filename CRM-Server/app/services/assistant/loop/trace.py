# ruff: noqa: RUF001 -- Chinese copy uses native punctuation.
"""Server-authored trace record: what each loop step and call was, in counts and words.

ADR 0011 §7 keeps three things out of the record: the user's sentence, result rows and hidden reasoning.
``source`` / ``conditions`` / ``scope_clipped`` are derived here from the validated call and the typed
result, so the model cannot put its own words into them. The process block the user sees is projected
from this same record, which is what keeps the live block and the reloaded one identical.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

from pydantic import ValidationError

from app.services.agent.data.labels import field_label, object_label
from app.services.agent.query.catalog import CRMQueryCatalog
from app.services.agent.ui.schemas import ProcessItem, ProcessItemCall
from app.services.assistant.loop.contracts import LoopToolCall, LoopTraceStep, LoopTraceToolCall

if TYPE_CHECKING:
    from app.services.agent.data.contracts import ThresholdSpec
    from app.services.agent.query.schemas import AnalyticsTimeWindow, CRMFilter


_CONDITION_LIMIT = 8
_CONDITION_LENGTH = 120
_VALUE_LIMIT = 64
_TODAY_FOCUS_SOURCE = "逾期回款、停滞商机、承诺到期、待处理卡片"

_OP_TEXT: dict[str, str] = {
    "eq": "＝",
    "neq": "≠",
    "in": "属于",
    "not_in": "不属于",
    "contains": "包含",
    "gte": "≥",
    "lte": "≤",
    "between": "介于",
    "is_null": "为空",
}
_SCOPE_TEXT: dict[str, str] = {"mine": "仅本人", "team": "全团队", "accessible": "你有权查看的范围"}
_COMPARE_TEXT: dict[str, str] = {"mom": "环比", "qoq": "季环比", "yoy": "同比", "previous_period": "较上期"}
_SEARCH_MODE_TEXT: dict[str, str] = {"hybrid": "关键词 + 语义", "keyword": "关键词", "semantic": "语义"}


@dataclass(frozen=True)
class CallDescription:
    """Where a call reads from and what it was narrowed to; every word here is written by the server."""

    source: str = ""
    conditions: tuple[str, ...] = ()
    verify_route: str | None = None


def _clip(text: object, limit: int) -> str:
    value = str(text) if text is not None else ""
    return value if len(value) <= limit else value[:limit]


def _value_text(value: object) -> str:
    if value is None:
        return "空"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (list, tuple)):
        shown = "、".join(_clip(item, 32) for item in value[:5])
        return f"{shown}…" if len(value) > 5 else shown
    if isinstance(value, dict):
        return _clip(json.dumps(value, ensure_ascii=False), _VALUE_LIMIT)
    return _clip(value, _VALUE_LIMIT)


def _filter_line(resource: str, item: CRMFilter) -> str:
    label = field_label(resource, item.field)
    if item.operator == "is_null":
        return f"{label} 为空"
    return f"{label} {_OP_TEXT.get(item.operator, item.operator)} {_value_text(item.value)}"


def _threshold_line(resource: str, threshold: ThresholdSpec) -> str:
    label = field_label(resource, threshold.field)
    if threshold.gte is not None:
        return f"门槛：{label} ≥ {threshold.gte}"
    return f"门槛：{label} 前 {float(threshold.top_fraction or 0):.0%}"


def _time_window_line(window: AnalyticsTimeWindow) -> str:
    label = getattr(window, "label", None)
    return f"时间：{label or f'{window.start} ~ {window.end}'}"


def describe_call(
    call: LoopToolCall, result: object | None = None, subject_name: str | None = None
) -> CallDescription:
    """The user-readable shape of one call: its source, its conditions and where its numbers can be checked.

    ``subject_name`` is the record's name as the server resolved it; without it only the record's kind is written.
    """

    # Each branch binds its own query under its own name: the call classes are not final, so one reused
    # name would be typed as the join of every branch above it.
    provenance = getattr(result, "provenance", None)

    def pack(source: str, lines: list[str], route: str | None = None) -> CallDescription:
        # Every line is bounded here once, so a stored record can never exceed its own limits.
        return CallDescription(source, tuple(line[:_CONDITION_LENGTH] for line in lines[:_CONDITION_LIMIT]), route)

    if call.tool == "aggregate":
        aggregate = call.query
        window = getattr(provenance, "time_window", None)
        conditions = [_time_window_line(window)] if window is not None else []
        conditions.extend(_filter_line(aggregate.resource, item) for item in aggregate.filters[:4])
        scope_label = getattr(provenance, "scope_label", None)
        scope = scope_label if isinstance(scope_label, str) and scope_label else _SCOPE_TEXT[aggregate.scope]
        conditions.append(f"范围：{scope}")
        if aggregate.group_by:
            conditions.append("分组：" + "、".join(field_label(aggregate.resource, key) for key in aggregate.group_by))
        if aggregate.threshold is not None:
            conditions.append(_threshold_line(aggregate.resource, aggregate.threshold))
        if aggregate.compare_period:
            conditions.append("对比：" + _COMPARE_TEXT.get(aggregate.compare_period, aggregate.compare_period))
        route = getattr(getattr(provenance, "verify_route", None), "name", None)
        return pack(object_label(aggregate.resource), conditions, route)
    if call.tool == "query_chart":
        from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY

        cfg = call.config
        mode_labels = {
            "current_distribution": "现状分布",
            "conversion_funnel": "转化漏斗",
            "stage_duration": "阶段停留",
            "stage_advancement": "阶段推进",
            "historical_snapshot": "历史快照",
        }
        conditions = [f"模式：{mode_labels.get(cfg.analysis_mode, cfg.analysis_mode)}"]
        if cfg.primary_dimension:
            dim_text = field_label(cfg.object_key, cfg.primary_dimension)
            if cfg.time_grain:
                grain_labels = {"week": "周", "month": "月", "quarter": "季", "year": "年"}
                grain_text = grain_labels.get(cfg.time_grain, cfg.time_grain)
                dim_text = f"{dim_text}（按{grain_text}）"
            conditions.append(f"主维度：{dim_text}")
        if cfg.secondary_dimension:
            conditions.append(f"拆分：{field_label(cfg.object_key, cfg.secondary_dimension)}")
        if cfg.target_value is not None:
            conditions.append(f"目标线：{cfg.target_value:g}")
        resp = getattr(result, "response", None)
        scope_label = getattr(resp, "scope_label", None)
        if isinstance(scope_label, str) and scope_label:
            conditions.append(f"范围：{scope_label}")
        theme = DATA_SEMANTIC_REGISTRY.get(cfg.object_key)
        route = theme.verify_route_name if theme is not None else None
        return pack(f"{object_label(cfg.object_key)}图表", conditions, route)
    if call.tool == "query_records":
        records = call.query
        conditions = [_filter_line(records.resource, item) for item in records.filters[:4]]
        if records.related_to is not None:
            conditions.append(f"关联：{subject_name or f'{object_label(records.related_to.resource)}记录'}")
        if records.sorts:
            conditions.append(
                "排序："
                + "、".join(
                    f"{field_label(records.resource, sort.field)} {'降序' if sort.direction == 'desc' else '升序'}"
                    for sort in records.sorts
                )
            )
        scope_label = getattr(provenance, "scope_label", None)
        if isinstance(scope_label, str) and scope_label:
            scope = scope_label
        else:
            effective = _effective_scope(records.resource, records.scope)
            scope = _SCOPE_TEXT.get(effective, effective)
        conditions.append(f"范围：{scope} · 每页 {records.page_size} 条")
        route = getattr(getattr(provenance, "verify_route", None), "name", None)
        return pack(object_label(records.resource), conditions, route if isinstance(route, str) else None)
    if call.tool == "get_timeline":
        timeline = call.query
        subject = timeline.subject
        conditions = [f"对象：{subject_name or f'{object_label(subject.resource)}记录'}"]
        if timeline.since or timeline.until:
            conditions.append(f"时间：{timeline.since or '最早'} ~ {timeline.until or '今天'}")
        conditions.append(f"最多 {timeline.limit} 条")
        scope_label = getattr(result, "scope_label", None)
        if isinstance(scope_label, str) and scope_label:
            conditions.append(f"范围：{scope_label}")
        return pack(f"{object_label(subject.resource)}时间线", conditions)
    if call.tool == "search_content":
        search = call.query
        conditions = []
        if search.since or search.until:
            conditions.append(f"时间：{search.since or '最早'} ~ {search.until or '今天'}")
        if search.customer_public_id:
            conditions.append("限定一个客户")
        conditions.append(f"检索：{_SEARCH_MODE_TEXT.get(search.mode, search.mode)} · 最多 {search.limit} 条")
        source = "跟进、会议纪要等文字内容"
        statement = getattr(result, "source_statement", None)
        if isinstance(statement, str) and statement:
            source = statement
        scope_label = getattr(result, "scope_label", None)
        if isinstance(scope_label, str) and scope_label:
            conditions.append(f"范围：{scope_label}")
        degraded = getattr(result, "degraded_reason", None)
        if isinstance(degraded, str) and degraded:
            conditions.append(f"降级：{degraded}")
        return pack(source, conditions)
    if call.tool == "get_rules":
        resource = call.query.resource
        return CallDescription(
            "口径规则登记", (f"对象：{object_label(resource)}",) if resource is not None else ()
        )
    if call.tool == "suggest_thresholds":
        candidates = call.query
        field = f"字段：{field_label(candidates.resource, candidates.field)}（{object_label(candidates.resource)}）"
        return CallDescription("门槛候选", (field,))
    if call.tool == "lookup_knowledge":
        # The title is written only once the data layer matched it to a published document.
        matched = isinstance(result, dict) and result.get("title") == call.title
        return pack("团队知识", [f"标题：{_clip(call.title, 100)}"] if matched else [])
    if call.tool == "upsert_entity_draft":
        from app.services.assistant.capability_registry import CAPABILITIES

        cap = CAPABILITIES.get(call.entity_kind)
        label = cap.task_label if cap is not None else "资料"
        return pack("准备资料草稿", [f"类型：{label}"])
    if call.tool == "upsert_activity_draft":
        return pack("整理跟进草稿", [])
    if call.tool == "discard_draft":
        return pack("取消草稿", [])
    if call.tool == "inspect_draft":
        return pack("查看草稿", [])
    return CallDescription(call.tool)


@lru_cache(maxsize=64)
def _effective_scope(resource: str, requested: str) -> str:
    """The scope a record query really runs with: an owner-only object is 仅本人 whatever was asked for."""

    try:
        definition = CRMQueryCatalog().resolve(resource)  # type: ignore[arg-type]
    except Exception:
        return requested
    return requested if requested in definition.allowed_scopes else definition.default_scope


def scope_of(result: object | None) -> tuple[bool, str | None]:
    """Permission clipping as the query layer reported it; truncation is a different fact and stays separate."""

    for holder in (getattr(result, "provenance", None), result):
        if getattr(holder, "scope_clipped", False) is True:
            reason = getattr(holder, "scope_clip_reason", None)
            return True, _clip(reason, 200) if reason else None
    return False, None


def is_empty_result(result: object | None) -> bool:
    """An authoritative empty answer from the data layer; a failure is never reported as empty."""

    if result is None or getattr(result, "status", None) == "EMPTY":
        return result is not None
    resp = getattr(result, "response", None)
    if getattr(resp, "status", None) in ("empty", "filtered_empty"):
        return True
    for name in ("rows", "entries", "hits", "candidates"):
        item = getattr(result, name, None)
        if isinstance(item, list) and not item:
            return True
    return isinstance(result, list) and not result


def today_focus_call(elapsed_ms: int, hits: int) -> LoopTraceToolCall:
    return LoopTraceToolCall(
        tool="today_focus",
        call_index=0,
        source=_TODAY_FOCUS_SOURCE,
        status="COMPLETED",
        elapsed_ms=elapsed_ms,
        hits=hits,
    )


def process_item_from_trace_step(step: LoopTraceStep) -> ProcessItem:
    """The one projection from the trace record to the process block.

    A retried call shows its last attempt and is flagged; the first failed attempt stays in the trace only.
    """

    final: dict[int, LoopTraceToolCall] = {}
    retried: set[int] = set()
    for call in step.calls:
        if call.call_index in final:
            retried.add(call.call_index)
        final[call.call_index] = call
    calls = [
        ProcessItemCall(
            tool=call.tool[:64],
            source=call.source[:120],
            conditions=[_clip(item, 120) for item in call.conditions[:_CONDITION_LIMIT]],
            status=call.status,
            elapsed_ms=call.elapsed_ms,
            hits=call.hits,
            empty=call.empty,
            truncated=call.clipped,
            scope_clipped=call.scope_clipped,
            scope_clip_reason=_clip(call.scope_clip_reason, 200) if call.scope_clip_reason else None,
            retried=call.call_index in retried,
            error_code=call.error_code,
            error_message=call.error_message,
        )
        for _, call in sorted(final.items())
    ][:4]
    return ProcessItem(
        key=f"loop_{step.step}",
        title=step.title[:200],
        status=step.status,
        description=step.description,
        elapsed_ms=step.elapsed_ms,
        calls=calls,
        model_ms=step.model_ms,
        rejected=step.rejected,
    )


def _lenient_step(raw: object) -> tuple[object, int]:
    """Older stored records predate the length limits; trim them rather than refuse the whole record.

    Returns the trimmed record and how many of its calls were not records at all.
    """

    if not isinstance(raw, dict):
        return raw, 0
    item = dict(raw)
    dropped = 0
    # Records stored before the step kept its own wall clock only timed the tools.
    if "elapsed_ms" not in item:
        item["elapsed_ms"] = item.get("tool_ms", 0)
    calls = item.get("calls")
    if isinstance(calls, list):
        trimmed = []
        for position, stored in enumerate(calls):
            if not isinstance(stored, dict):
                dropped += 1
                continue
            call = dict(stored)
            # Records stored before call_index existed list every call of the step side by side.
            call.setdefault("call_index", position)
            for key, limit in (("error_message", 300), ("error_code", 64), ("scope_clip_reason", 500)):
                if isinstance(call.get(key), str):
                    call[key] = call[key][:limit]
            if isinstance(call.get("conditions"), list):
                call["conditions"] = [str(line)[:120] for line in call["conditions"][:_CONDITION_LIMIT]]
            trimmed.append(call)
        item["calls"] = trimmed
    if isinstance(item.get("description"), str):
        item["description"] = item["description"][:2000]
    return item, dropped


def read_stored_trace(raw: object) -> tuple[list[LoopTraceStep], int]:
    """Validate a stored ``loop_trace``; records that do not parse are dropped and counted, never invented."""

    steps: list[LoopTraceStep] = []
    invalid = 0
    for item in raw if isinstance(raw, list) else []:
        trimmed, dropped = _lenient_step(item)
        try:
            steps.append(LoopTraceStep.model_validate(trimmed))
        except ValidationError:
            invalid += 1
            continue
        invalid += dropped
    return steps, invalid


__all__ = [
    "CallDescription",
    "describe_call",
    "field_label",
    "is_empty_result",
    "object_label",
    "process_item_from_trace_step",
    "read_stored_trace",
    "scope_of",
    "today_focus_call",
]
