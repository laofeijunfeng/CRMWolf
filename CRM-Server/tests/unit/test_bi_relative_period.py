# ruff: noqa: RUF003
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from app.services.agent.bi.relative_period import BIPeriod, describe_period, period_filters, resolve_period

TODAY = date(2026, 12, 15)  # a Tuesday


@pytest.mark.parametrize(
    ("period", "expected"),
    [
        ({"unit": "month"}, (date(2026, 12, 1), date(2026, 12, 15))),  # 本月
        ({"unit": "quarter"}, (date(2026, 10, 1), date(2026, 12, 15))),  # 本季度
        ({"unit": "year"}, (date(2026, 1, 1), date(2026, 12, 15))),  # 今年
        ({"unit": "week"}, (date(2026, 12, 14), date(2026, 12, 15))),  # 本周（周一起）
        ({"unit": "day"}, (date(2026, 12, 15), date(2026, 12, 15))),  # 今天
        ({"unit": "month", "length": 3}, (date(2026, 10, 1), date(2026, 12, 15))),  # 近三个月：自然月对齐
        ({"unit": "day", "length": 30}, (date(2026, 11, 16), date(2026, 12, 15))),  # 近 30 天
        ({"unit": "month", "offset": -1}, (date(2026, 11, 1), date(2026, 11, 30))),  # 上月：完整周期
        ({"unit": "quarter", "offset": -1}, (date(2026, 7, 1), date(2026, 9, 30))),  # 上季度
        ({"unit": "year", "offset": -1}, (date(2025, 1, 1), date(2025, 12, 31))),  # 去年
        ({"unit": "month", "offset": -1, "length": 3}, (date(2026, 9, 1), date(2026, 11, 30))),  # 前三个完整月
        ({"unit": "quarter", "offset": -2}, (date(2026, 4, 1), date(2026, 6, 30))),
    ],
)
def test_resolve_period_aligns_to_calendar_units_and_ends_today_or_period_end(period, expected):
    assert resolve_period(BIPeriod(**period), today=TODAY) == expected


def test_resolve_period_handles_year_boundaries():
    january = date(2027, 1, 3)
    assert resolve_period(BIPeriod(unit="month", offset=-1), today=january) == (date(2026, 12, 1), date(2026, 12, 31))
    assert resolve_period(BIPeriod(unit="quarter", offset=-1), today=january) == (date(2026, 10, 1), date(2026, 12, 31))
    assert resolve_period(BIPeriod(unit="month", length=3), today=january) == (date(2026, 11, 1), date(2027, 1, 3))
    assert resolve_period(BIPeriod(unit="year", offset=-1), today=january) == (date(2026, 1, 1), date(2026, 12, 31))


def test_resolve_period_defaults_to_the_business_today_once_per_call(monkeypatch):
    monkeypatch.setattr("app.services.agent.bi.relative_period.business_today", lambda: TODAY)
    assert resolve_period(BIPeriod(unit="quarter")) == (date(2026, 10, 1), date(2026, 12, 15))


def test_period_rejects_future_offsets_and_open_shapes():
    with pytest.raises(ValidationError):
        BIPeriod(unit="month", offset=1)
    with pytest.raises(ValidationError):
        BIPeriod(unit="month", length=0)
    with pytest.raises(ValidationError):
        BIPeriod(unit="decade")
    with pytest.raises(ValidationError):
        BIPeriod(unit="month", start="2026-01-01")


def test_period_filters_is_one_closed_between_on_the_business_date():
    start, end = resolve_period(BIPeriod(unit="quarter"), today=TODAY)
    filters = period_filters("signing_date", start, end)
    assert [flt.model_dump(mode="json") for flt in filters] == [
        {"field": "signing_date", "operator": "between", "value": ["2026-10-01", "2026-12-15"]}
    ]


@pytest.mark.parametrize(
    ("period", "label"),
    [
        ({"unit": "month"}, "本月"),
        ({"unit": "quarter"}, "本季度"),
        ({"unit": "year"}, "今年"),
        ({"unit": "month", "length": 3}, "近三个月"),
        ({"unit": "day", "length": 30}, "近 30 天"),
        ({"unit": "week", "length": 2}, "近两周"),
        ({"unit": "month", "offset": -1}, "上月"),
        ({"unit": "quarter", "offset": -1}, "上季度"),
        ({"unit": "year", "offset": -1}, "去年"),
        ({"unit": "month", "offset": -2}, "2 个月前"),
        ({"unit": "month", "offset": -1, "length": 3}, "前三个月"),
    ],
)
def test_describe_period_names_the_window_in_the_users_words(period, label):
    assert describe_period(BIPeriod(**period)) == label
