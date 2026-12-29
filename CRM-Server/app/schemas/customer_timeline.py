"""Customer detail unified timeline: activities merged with deal-journey milestones (CRM-262)."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import PaginatedResponse
from app.schemas.customer_activity import CustomerActivityResponse
from app.schemas.internal_discussion import DiscussionItem

CustomerTimelineType = Literal["all", "activity", "discussion", "journey"]

class CustomerTimelineJourney(BaseModel):
    public_id: str = Field(..., description="业务旅程对外ID")
    name: str = Field(..., description="业务旅程名称")
    status: str = Field(..., description="业务旅程状态")


class CustomerTimelineActivity(CustomerActivityResponse):
    display_summary: str = Field(..., description="折叠卡片一句话摘要, 无 AI 摘要时回退到正文首句")


class CustomerTimelineActivityItem(BaseModel):
    kind: Literal["activity"] = "activity"
    id: str = Field(..., description="时间线条目ID")
    occurred_at: datetime = Field(..., description="发生时间")
    activity: CustomerTimelineActivity
    journey: CustomerTimelineJourney | None = Field(None, description="所属业务旅程")


class CustomerTimelineJourneyEventItem(BaseModel):
    kind: Literal["journey_event"] = "journey_event"
    id: str = Field(..., description="时间线条目ID")
    occurred_at: datetime = Field(..., description="发生时间")
    event_type: str = Field(..., description="旅程事件类型")
    summary: str | None = Field(None, description="事件摘要")
    operator_name: str | None = Field(None, description="操作人姓名")
    journey: CustomerTimelineJourney

class CustomerTimelineDiscussionItem(BaseModel):
    kind: Literal["discussion"] = "discussion"
    id: str = Field(..., description="时间线条目ID")
    occurred_at: datetime = Field(..., description="发生时间")
    discussion: DiscussionItem
    journey: CustomerTimelineJourney | None = Field(None, description="所属业务旅程")


CustomerTimelineItem = Annotated[
    CustomerTimelineActivityItem | CustomerTimelineDiscussionItem | CustomerTimelineJourneyEventItem,
    Field(discriminator="kind"),
]


class CustomerTimelineCounts(BaseModel):
    all: int = Field(..., description="当前旅程与关键词筛选下全部条目数")
    activity: int = Field(..., description="当前旅程与关键词筛选下跟进条目数")
    discussion: int = Field(0, description="当前旅程与关键词筛选下可见内部讨论数")
    journey: int = Field(..., description="当前旅程与关键词筛选下旅程节点数")

class CustomerTimelineJourneyOption(CustomerTimelineJourney):
    count: int = Field(..., description="当前类型与关键词筛选下该旅程条目数")


class CustomerTimelineStatusBand(BaseModel):
    next_action: str | None = Field(None, description="最近一条有效跟进的下一步动作")
    next_follow_time: datetime | None = Field(None, description="最近一条有效跟进的计划跟进时间")
    is_overdue: bool = Field(..., description="计划跟进时间已过")
    risks: list[str] = Field(default_factory=list, description="最近一条有效跟进识别的风险")


class CustomerTimelineResponse(PaginatedResponse[CustomerTimelineItem]):
    counts: CustomerTimelineCounts
    journey_options: list[CustomerTimelineJourneyOption] = Field(default_factory=list)
    unfiltered_total: int = Field(..., description="不含类型、旅程与关键词筛选的条目总数")
    status_band: CustomerTimelineStatusBand | None = Field(None, description="下一步/风险状态带, 不受筛选影响")
