"""Display facts for payment-rate trend results (CRM-287 labels, kept for the table and its audit).

The 3.0 loop answers attribution questions itself (ADR 0011 §2); the fixed evidence pack that once replaced
the model's targets was retired with the 2.0 planner (CRM-297). What stays is the server-authored shape,
captions and column labels the BI table renders and audits.
"""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import calendar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.services.agent.bi.formatting import format_display, format_point_display
from app.services.agent.query.schemas import CRMMetric, CRMQuerySpec

if TYPE_CHECKING:
    from decimal import Decimal

    from app.services.agent.query.schemas import AggregateSeries, AnalyticsValueFormat, CRMAnalyticsResult

RATE_METRIC = "payment_rate"
TREND_RESOURCE: Literal["payment"] = "payment"
OVERDUE_RESOURCE: Literal["payment_plan"] = "payment_plan"
OVERDUE_AMOUNT_METRIC = CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")
OVERDUE_CONTRACT_COUNT_METRIC = CRMMetric(key="overdue_contract_count", operator="count", field="contract_id")
OVERDUE_CUSTOMER_GROUP = "contract.customer"

STATUS_TITLE = "只给可核对的数据，不判断原因"
STATUS_TEXT = "要说明「哪些客户拉低了回款率」，需要两期同口径的客户级数据；下面是与问题相关的趋势和逾期清单。"
TREND_CAPTION = "月度回款率与上期对比"
OVERDUE_CAPTION = "逾期未回款 Top 3 客户（点击客户可打开详情）"
OVERDUE_EMPTY_TEXT = "当前没有逾期未回款的客户"
DELTA_COLUMN_LABEL = "变化"
OVERDUE_COLUMN_LABELS: dict[str, str] = {
    OVERDUE_AMOUNT_METRIC.key: "逾期金额",
    OVERDUE_CONTRACT_COUNT_METRIC.key: "逾期合同",
}
LATEST_ACTIVITY_COLUMN = "latest_activity"
LATEST_ACTIVITY_LABEL = "最近跟进"
AS_OF_LABEL = "截至 {today}"


@dataclass(frozen=True)
class PaymentRateEvidence:
    """The two registered queries that answer a payment-rate attribution question."""

    trend_spec: CRMQuerySpec
    overdue_spec: CRMQuerySpec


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
