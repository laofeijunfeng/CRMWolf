"""Server-owned evidence for payment-rate attribution questions (CRM-287).

"回款率为什么下降、哪些客户影响了回款" has no two-period customer-level data, so the server
never judges a cause. It answers with the two checkable facts the registry can compute: the
monthly payment rate against the previous month, and the customers holding the largest
overdue unpaid amounts. A model only nominates the question class; every query, number,
label and sentence here is server-authored (ADR 0010).
"""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Literal

from app.services.agent.bi.formatting import format_display, format_point_display
from app.services.agent.query.schemas import CRMFilter, CRMMetric, CRMQuerySpec

if TYPE_CHECKING:
    from decimal import Decimal

    from app.services.agent.bi.answer_contract import BIRequest
    from app.services.agent.bi.semantic_registry import SemanticRegistry
    from app.services.agent.query.schemas import AggregateSeries, AnalyticsValueFormat, CRMAnalyticsResult

RATE_METRIC = "payment_rate"
TREND_RESOURCE: Literal["payment"] = "payment"
TREND_TIME_FIELD = "created_time"
TREND_COMPARE: Literal["mom"] = "mom"
OVERDUE_RESOURCE: Literal["payment_plan"] = "payment_plan"
OVERDUE_AMOUNT_METRIC = CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")
OVERDUE_CONTRACT_COUNT_METRIC = CRMMetric(key="overdue_contract_count", operator="count", field="contract_id")
OVERDUE_CUSTOMER_GROUP = "contract.customer"
OVERDUE_CONTRACT_GROUP = "contract"
OVERDUE_OWNER_GROUP = "contract.owner_id"
OVERDUE_STATUS_VALUE = "OVERDUE"
NEAR_DAYS = 60
OVERDUE_TOP_N = 3
FOLLOW_UP_TOP_N = 10

ROUTE_STEP = "route"
TREND_STEP = "evidence_trend"
OVERDUE_STEP = "evidence_overdue"
SKIPPED_STEP = "attribution"
ROUTE_STEP_TITLE = "识别数据分析意图"
TREND_STEP_TITLE = "查询两期回款率"
OVERDUE_STEP_TITLE = "查询逾期未回款客户"
SKIPPED_STEP_TITLE = "判断原因与客户贡献（本次不做）"
SKIPPED_STEP_DESCRIPTION = "没有两期同口径的客户级数据，本次不判断原因或贡献。"
STEP_TITLES: tuple[tuple[str, str], ...] = (
    (ROUTE_STEP, ROUTE_STEP_TITLE),
    (TREND_STEP, TREND_STEP_TITLE),
    (OVERDUE_STEP, OVERDUE_STEP_TITLE),
    (SKIPPED_STEP, SKIPPED_STEP_TITLE),
)

STATUS_TITLE = "只给可核对的数据，不判断原因"
STATUS_TEXT = "要说明「哪些客户拉低了回款率」，需要两期同口径的客户级数据；下面是与问题相关的趋势和逾期清单。"
TREND_CAPTION = "月度回款率与上期对比"
OVERDUE_CAPTION = f"逾期未回款 Top {OVERDUE_TOP_N} 客户（点击客户可打开详情）"
OVERDUE_EMPTY_TEXT = "当前没有逾期未回款的客户"
DELTA_COLUMN_LABEL = "变化"
OVERDUE_COLUMN_LABELS: dict[str, str] = {
    OVERDUE_AMOUNT_METRIC.key: "逾期金额",
    OVERDUE_CONTRACT_COUNT_METRIC.key: "逾期合同",
}
LATEST_ACTIVITY_COLUMN = "latest_activity"
LATEST_ACTIVITY_LABEL = "最近跟进"
NO_ACTIVITY_TEXT = "暂无跟进记录"
FOLLOW_UP_BY_OWNER_LABEL = "按负责人看逾期"
FOLLOW_UP_BY_CONTRACT_LABEL = f"看逾期合同前 {FOLLOW_UP_TOP_N}"
AS_OF_LABEL = "截至 {today}"
LATEST_ACTIVITY_SUMMARY_LIMIT = 24


@dataclass(frozen=True)
class PaymentRateEvidence:
    """The two registered queries that answer a payment-rate attribution question."""

    trend_spec: CRMQuerySpec
    overdue_spec: CRMQuerySpec

    def step_for(self, spec: CRMQuerySpec) -> str:
        return TREND_STEP if spec.resource == TREND_RESOURCE else OVERDUE_STEP


def payment_rate_evidence(
    request: BIRequest,
    targets: list[CRMQuerySpec],
    *,
    registry: SemanticRegistry,
    today: date,
    scope: Literal["accessible", "mine", "team"],
) -> PaymentRateEvidence | None:
    """Build the evidence pack when an attribution question names the registered payment rate.

    The class is read from structured output only (purpose + registered metric key), never from
    words. The window is the one the model already bound on the rate target; without one it is
    the product default of the last 60 days.
    """

    if request.purpose != "attribution":
        return None
    rate_targets = [
        spec for spec in targets
        if (theme := registry.get(spec.resource)) is not None
        and theme.derived_metric(RATE_METRIC) is not None
        and any(metric.key == RATE_METRIC for metric in spec.metrics)
    ]
    if not rate_targets:
        return None
    start, end = _closed_window(rate_targets[0]) or (today - timedelta(days=NEAR_DAYS - 1), today)
    payment_theme = registry.get(TREND_RESOURCE)
    assert payment_theme is not None
    derived = payment_theme.derived_metric(RATE_METRIC)
    assert derived is not None
    numerator = payment_theme.metric(derived.numerator)
    assert numerator is not None
    trend_spec = CRMQuerySpec(
        resource=TREND_RESOURCE,
        metrics=[CRMMetric(key=RATE_METRIC, operator=numerator.operator, field=numerator.field)],
        projection=[TREND_TIME_FIELD, RATE_METRIC],
        filters=[CRMFilter(
            field=TREND_TIME_FIELD, operator="between", value=[start.isoformat(), end.isoformat()],
        )],
        time_field=TREND_TIME_FIELD,
        time_grain="month",
        compare_period=TREND_COMPARE,
        scope=scope,
    )
    overdue_spec = CRMQuerySpec(
        resource=OVERDUE_RESOURCE,
        metrics=[OVERDUE_AMOUNT_METRIC, OVERDUE_CONTRACT_COUNT_METRIC],
        projection=[OVERDUE_CUSTOMER_GROUP, OVERDUE_AMOUNT_METRIC.key, OVERDUE_CONTRACT_COUNT_METRIC.key],
        filters=[CRMFilter(field="status", operator="eq", value=OVERDUE_STATUS_VALUE)],
        group_by=[OVERDUE_CUSTOMER_GROUP],
        top_n=OVERDUE_TOP_N,
        scope=scope,
    )
    return PaymentRateEvidence(trend_spec=trend_spec, overdue_spec=overdue_spec)


def follow_up_specs(evidence: PaymentRateEvidence) -> list[tuple[str, str, CRMQuerySpec]]:
    """Server-issued ways forward: the same overdue cut by contract owner, then by contract."""

    overdue = evidence.overdue_spec
    by_owner = overdue.model_copy(update={
        "metrics": [OVERDUE_AMOUNT_METRIC], "projection": [OVERDUE_OWNER_GROUP, OVERDUE_AMOUNT_METRIC.key],
        "group_by": [OVERDUE_OWNER_GROUP], "top_n": FOLLOW_UP_TOP_N,
    })
    by_contract = overdue.model_copy(update={
        "metrics": [OVERDUE_AMOUNT_METRIC], "projection": [OVERDUE_CONTRACT_GROUP, OVERDUE_AMOUNT_METRIC.key],
        "group_by": [OVERDUE_CONTRACT_GROUP], "top_n": FOLLOW_UP_TOP_N,
    })
    return [
        (FOLLOW_UP_BY_OWNER_LABEL, OVERDUE_OWNER_GROUP, by_owner),
        (FOLLOW_UP_BY_CONTRACT_LABEL, OVERDUE_CONTRACT_GROUP, by_contract),
    ]


def trend_row_label(result: CRMAnalyticsResult, index: int) -> str:
    """A month bucket's label, naming the days a partial first or last month actually covers."""

    primary = next((series for series in result.series if series.role == "primary" and series.buckets), None)
    if primary is None or index >= len(primary.buckets):
        return ""
    label = primary.buckets[index].label
    window = result.provenance.time_window
    if window is None or window.grain != "month":
        return label
    try:
        year, month = int(label[:4]), int(label[5:7])
    except ValueError:
        return label
    prefix = (
        f"（自{window.start.day}日起）"
        if index == 0 and (window.start.year, window.start.month) == (year, month) and window.start.day > 1
        else ""
    )
    suffix = (
        f"（至{window.end.day}日）"
        if index == len(primary.buckets) - 1 and (window.end.year, window.end.month) == (year, month)
        and window.end.day < calendar.monthrange(year, month)[1]
        else ""
    )
    return f"{label}{prefix}{suffix}"


def trend_delta_text(current: Decimal, previous: Decimal, value_format: AnalyticsValueFormat) -> str:
    """Server-formatted change between a bucket and its prior period; rates in points."""

    difference = current - previous
    if value_format == "ratio":
        return format_point_display(difference)
    return format_display(difference, value_format)


def trend_series_label(series: AggregateSeries) -> str:
    """The evidence table's header for one trend series: 本期 / 上期 + the metric label."""

    prefix = "上期" if series.role == "comparison" else "本期"
    return f"{prefix}{series.label.split('（', 1)[0]}"


def latest_activity_text(activity_date: str, summary: str) -> str:
    """「MM-DD·摘要」 for the latest customer activity; a fact column, never a cause."""

    day = activity_date[5:10] if len(activity_date) >= 10 else activity_date
    summary = summary.strip()
    if len(summary) > LATEST_ACTIVITY_SUMMARY_LIMIT:
        summary = summary[:LATEST_ACTIVITY_SUMMARY_LIMIT] + "…"
    return f"{day}·{summary}" if summary else day


def _closed_window(spec: CRMQuerySpec) -> tuple[date, date] | None:
    for flt in spec.filters:
        raw = flt.value
        if flt.operator != "between" or not isinstance(raw, list) or len(raw) != 2:
            continue
        bounds = [item for item in raw if isinstance(item, str) and len(item) == 10]
        if len(bounds) != 2:
            return None
        try:
            start, end = date.fromisoformat(bounds[0]), date.fromisoformat(bounds[1])
        except ValueError:
            return None
        return (start, end) if end >= start else None
    return None
