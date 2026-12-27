"""Pydantic schemas for CRMWolf global quick search and user recent views (CRM-316)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves field types at runtime.
from typing import Literal

from pydantic import BaseModel, Field

SearchEntityType = Literal["customer", "contact", "opportunity", "contract", "invoice"]
SearchFilterType = Literal["all", "customer", "contact", "opportunity", "contract", "invoice"]
OpenTargetType = Literal["customer", "opportunity", "contract", "invoice"]
RecentEntityType = Literal["customer", "contact", "opportunity", "contract", "invoice", "deal_journey"]
RecentOpenTargetType = Literal["customer", "opportunity", "contract", "invoice", "deal_journey"]
SearchBadgeTone = Literal["brand", "info", "success", "warning", "danger", "neutral"]
ActivityMatchSource = Literal["keyword", "hybrid", "semantic"]


class HighlightRange(BaseModel):
    start: int = Field(..., ge=0, description="Inclusive character offset in display text")
    end: int = Field(..., ge=0, description="Exclusive character offset in display text")


class SearchBadge(BaseModel):
    label: str = Field(..., description="Short status or reminder pill text")
    tone: SearchBadgeTone = Field(default="neutral", description="Semantic design-system tone")


class SubtitleSegment(BaseModel):
    text: str = Field(..., description="Single metadata segment rendered with dot separator")
    highlights: list[HighlightRange] = Field(default_factory=list, description="Safe highlight ranges in text")
    mono: bool = Field(default=False, description="Render with monospace / tabular numeric styling")


class QuickSearchItem(BaseModel):
    entity_type: SearchEntityType
    entity_id: str = Field(..., description="Canonical identifier (public_id or numeric string)")
    open_target_type: OpenTargetType = Field(..., description="Detail sheet type opened on selection")
    open_target_id: str = Field(..., description="Detail sheet target identifier")
    open_hint: str | None = Field(default=None, description="Optional action hint such as 打开所属客户")
    title: str
    title_highlights: list[HighlightRange] = Field(default_factory=list)
    title_tag: str | None = Field(default=None, description="Inline tag beside title (e.g. 主联系人)")
    code: str | None = Field(default=None, description="Document code pill (contract or invoice number)")
    code_highlights: list[HighlightRange] = Field(default_factory=list)
    matched_alias: str | None = Field(default=None, description="Explicit customer alias pill text")
    matched_alias_highlights: list[HighlightRange] = Field(default_factory=list)
    subtitle_parts: list[SubtitleSegment] = Field(default_factory=list)
    badge: SearchBadge | None = None
    monogram: str | None = Field(default=None, description="Leading avatar character for customer/contact")


class QuickSearchCounts(BaseModel):
    all: int = 0
    customer: int = 0
    contact: int = 0
    opportunity: int = 0
    contract: int = 0
    invoice: int = 0


class QuickSearchGroup(BaseModel):
    entity_type: SearchEntityType
    label: str
    total: int
    items: list[QuickSearchItem] = Field(default_factory=list)


class QuickSearchResponse(BaseModel):
    query: str
    selected_type: SearchFilterType = "all"
    counts: QuickSearchCounts = Field(default_factory=QuickSearchCounts)
    groups: list[QuickSearchGroup] = Field(default_factory=list)


class ActivitySearchItem(BaseModel):
    activity_id: int
    customer_public_id: str
    customer_name: str
    customer_monogram: str
    activity_kind: str
    activity_kind_label: str = Field(..., description="会议纪要 or 跟进记录")
    is_meeting: bool = False
    match_source: ActivityMatchSource
    occurred_at: datetime
    author_name: str | None = None
    snippet: str = Field(..., description="Phone-masked excerpt around matched content")
    highlight_terms: list[str] = Field(default_factory=list)


class ActivitySearchResponse(BaseModel):
    query: str
    mode_used: Literal["hybrid", "keyword"]
    degraded_reason: str | None = None
    scope_label: str
    total: int = 0
    items: list[ActivitySearchItem] = Field(default_factory=list)


class RecordRecentViewRequest(BaseModel):
    entity_type: RecentEntityType
    entity_id: str = Field(..., min_length=1, max_length=64)


class RecordRecentViewResponse(BaseModel):
    recorded: bool


class RecentViewItem(BaseModel):
    entity_type: RecentEntityType
    entity_id: str
    open_target_type: RecentOpenTargetType
    open_target_id: str
    open_customer_id: str | None = None
    title: str
    subtitle: str
    code: str | None = None
    badge: SearchBadge | None = None
    monogram: str | None = None
    viewed_at: datetime


class RecentViewsResponse(BaseModel):
    items: list[RecentViewItem] = Field(default_factory=list)
