"""Server-side relative period resolution for BI questions.

The model only nominates the period (unit, offset, length); the server turns it into the one
closed date range every metric of the turn shares (CRM-286, decision Q5-A):

- ``offset == 0``: the current calendar unit(s), ending today (本月, 本季度, 近三个月).
- ``offset < 0``: previous complete calendar unit(s) (上月, 上季度, 去年).

"Today" is the business-local date and is read once per call so a turn never mixes two anchors.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from app.services.agent.query.schemas import CRMFilter
from app.utils.time import business_today

PeriodUnit: TypeAlias = Literal["day", "week", "month", "quarter", "year"]

_UNIT_MONTHS: dict[str, int] = {"month": 1, "quarter": 3, "year": 12}
_CURRENT_LABELS: dict[str, str] = {"day": "今天", "week": "本周", "month": "本月", "quarter": "本季度", "year": "今年"}
_PREVIOUS_LABELS: dict[str, str] = {"day": "昨天", "week": "上周", "month": "上月", "quarter": "上季度", "year": "去年"}
_UNIT_NOUNS: dict[str, str] = {"day": "天", "week": "周", "month": "个月", "quarter": "个季度", "year": "年"}
_CN_DIGITS = "零一二三四五六七八九"


class BIPeriod(BaseModel):
    """A relative window nominated by the model; the server owns the calendar arithmetic."""
    model_config = ConfigDict(extra="forbid")

    unit: PeriodUnit
    # 0 is the unit in progress; negative values are complete earlier units. Future windows are not a query.
    offset: int = Field(default=0, ge=-10, le=0)
    # How many consecutive units the window spans (近三个月 = month, offset 0, length 3).
    length: int = Field(default=1, ge=1, le=366)


def _cn_number(count: int) -> str:
    if count < 10:
        return _CN_DIGITS[count]
    tens, ones = divmod(count, 10)
    return ("十" if tens == 1 else _CN_DIGITS[tens] + "十") + (_CN_DIGITS[ones] if ones else "")


def _cn_count(count: int) -> str:
    return "两" if count == 2 else _cn_number(count)


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + (day.month - 1) + months
    year, month = divmod(total, 12)
    return date(year, month + 1, 1)


def _unit_start(day: date, unit: PeriodUnit) -> date:
    if unit == "day":
        return day
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit == "month":
        return date(day.year, day.month, 1)
    if unit == "quarter":
        return date(day.year, 3 * ((day.month - 1) // 3) + 1, 1)
    return date(day.year, 1, 1)


def _shift_units(start: date, unit: PeriodUnit, units: int) -> date:
    if unit == "day":
        return start + timedelta(days=units)
    if unit == "week":
        return start + timedelta(weeks=units)
    return _add_months(start, units * _UNIT_MONTHS[unit])


def resolve_period(period: BIPeriod, today: date | None = None) -> tuple[date, date]:
    """Return the inclusive calendar range for one nominated period."""

    anchor = today if today is not None else business_today()
    base = _shift_units(_unit_start(anchor, period.unit), period.unit, period.offset)
    start = _shift_units(base, period.unit, -(period.length - 1))
    if period.offset == 0:
        return start, anchor
    end = _shift_units(base, period.unit, 1) - timedelta(days=1)
    return start, end


def period_filters(field: str, start: date, end: date) -> list[CRMFilter]:
    """One closed ``between`` predicate on the business date; this is the only shape the server emits."""

    return [CRMFilter(field=field, operator="between", value=[start.isoformat(), end.isoformat()])]


def describe_period(period: BIPeriod) -> str:
    """The window in the user's own words, for follow-up labels and disclosures."""

    noun = _UNIT_NOUNS[period.unit]
    back = -period.offset
    if period.length == 1:
        if period.offset == 0:
            return _CURRENT_LABELS[period.unit]
        if period.offset == -1:
            return _PREVIOUS_LABELS[period.unit]
        return f"{back} {noun}前"
    if period.offset == 0:
        return f"近 {period.length} 天" if period.unit == "day" else f"近{_cn_count(period.length)}{noun}"
    if period.offset == -1:
        return f"前 {period.length} 天" if period.unit == "day" else f"前{_cn_count(period.length)}{noun}"
    return f"{_cn_number(back)}{noun}前的{_cn_count(period.length)}{noun}"
