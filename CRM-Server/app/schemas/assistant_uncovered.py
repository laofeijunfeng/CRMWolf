"""View and transition schemas for uncovered sales-assistant questions (CRM-295, CRM-307)."""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field

from app.services.assistant.tagging import TagSet  # noqa: TC001 -- Pydantic runtime model.

UncoveredReason: TypeAlias = Literal[
    "not_in_crm",
    "unsupported_combination",
    "permission_denied",
    "not_found",
    "out_of_scope",
]
UncoveredStatus: TypeAlias = Literal["OPEN", "IN_PROGRESS", "RESOLVED", "DISMISSED"]
UncoveredResolutionKind: TypeAlias = Literal["registry", "query"]


class _ClosedModel(BaseModel):
    """Closed model: an unknown field is rejected at the boundary."""

    model_config = ConfigDict(extra="forbid")


class UncoveredView(_ClosedModel):
    """One uncovered question in the admin queue; never holds the member's original sentence."""

    id: int
    entry_public_id: str
    week: str
    reason: UncoveredReason
    detail: str
    tags: TagSet
    status: UncoveredStatus
    resolution_kind: UncoveredResolutionKind | None = None
    resolution_ref: str | None = None
    resolution_case: str | None = None
    resolution_note: str | None = None
    handler_user_id: int | None = None
    created_time: str
    updated_time: str | None = None
    resolved_time: str | None = None


class UncoveredListResponse(_ClosedModel):
    items: list[UncoveredView]
    total: int


class UncoveredTransitionRequest(_ClosedModel):
    status: Literal["IN_PROGRESS", "RESOLVED", "DISMISSED"]
    resolution_kind: UncoveredResolutionKind | None = None
    resolution_ref: str | None = Field(default=None, max_length=128)
    resolution_case: str | None = Field(default=None, max_length=128)
    note: str = Field(default="", max_length=1000)


class UncoveredWeekStats(_ClosedModel):
    """One ISO week (Monday to Sunday, business timezone): ``week`` is ``YYYY-Www``, ``week_start`` its Monday."""

    week: str
    week_start: str
    total: int
    by_reason: dict[UncoveredReason, int]
    by_status: dict[UncoveredStatus, int]
    resolved: int


class UncoveredExample(_ClosedModel):
    """What the model said was missing for one entry; never the member's question."""

    id: int
    week: str
    reason: UncoveredReason
    detail: str
    status: UncoveredStatus
    tags: TagSet
    resolution_kind: UncoveredResolutionKind | None = None
    resolution_ref: str | None = None
    resolution_case: str | None = None
    created_time: str


class UncoveredWeekly(_ClosedModel):
    """The last ``weeks`` ISO weeks, oldest first, plus the newest examples of that range."""

    weeks: list[UncoveredWeekStats]
    total: int
    examples: list[UncoveredExample]
