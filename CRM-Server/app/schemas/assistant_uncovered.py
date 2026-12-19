"""View models of the weekly report on uncovered assistant questions (CRM-295)."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict

UncoveredReason: TypeAlias = Literal["not_in_crm", "unsupported_combination"]


class _ClosedModel(BaseModel):
    """Closed model: an unknown field is rejected at the boundary."""

    model_config = ConfigDict(extra="forbid")


class UncoveredWeekStats(_ClosedModel):
    """One ISO week (Monday to Sunday, business timezone): ``week`` is ``YYYY-Www``, ``week_start`` its Monday."""

    week: str
    week_start: str
    total: int
    by_reason: dict[UncoveredReason, int]


class UncoveredExample(_ClosedModel):
    """What the model said was missing for one entry; never the member's question."""

    week: str
    reason: UncoveredReason
    detail: str
    created_time: str


class UncoveredWeekly(_ClosedModel):
    """The last ``weeks`` ISO weeks, oldest first, plus the newest examples of that range."""

    weeks: list[UncoveredWeekStats]
    total: int
    examples: list[UncoveredExample]
