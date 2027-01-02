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


class CustomerTimelineDerivedTodo(BaseModel):
    public_id: str = Field(..., description="待办对外ID")
    title: str = Field(..., description="待办内容")
    business_type: str = Field(..., description="中性业务类型")
    business_type_label: str = Field(..., description="业务类型中文名")
    status: str = Field(..., description="OPEN / COMPLETED / CANCELLED")
    due_at: datetime | None = Field(None, description="截止时间")
    due_at_granularity: str | None = Field(None, description="到期时间粒度, 非 DATETIME 时当天整天不算逾期")
    owner_id: str = Field(..., description="执行人ID")
    owner_name: str | None = Field(None, description="执行人姓名")
    is_overdue: bool = Field(False, description="是否已逾期")
    can_operate: bool = Field(False, description="当前用户是否可操作")
    is_external_business_type: bool = Field(False, description="默认走完成并记跟进")
    can_create_activity_on_customer: bool = Field(False, description="当前用户是否有客户跟进写权限")
    completion_mode: str | None = Field(None, description="完成路径")
    completion_note: str | None = Field(None, description="仅标记完成备注")


class CustomerTimelineSourceTaskBadge(BaseModel):
    public_id: str = Field(..., description="源待办对外ID")
    title: str = Field(..., description="源待办标题")
    business_type: str = Field(..., description="中性业务类型")
    business_type_label: str = Field(..., description="业务类型中文名")


class CustomerTimelineMention(BaseModel):
    user_id: int = Field(..., description="被 @ 用户ID")
    name: str = Field(..., description="被 @ 用户姓名")


class CustomerTimelineTodoCompletion(BaseModel):
    public_id: str = Field(..., description="待办对外ID")
    title: str = Field(..., description="待办标题")
    business_type: str = Field(..., description="中性业务类型")
    business_type_label: str = Field(..., description="业务类型中文名")
    completion_note: str | None = Field(None, description="一句话完成备注")
    actor_name: str | None = Field(None, description="完成人姓名")
    completed_at: datetime = Field(..., description="完成时间")
    linked_entity_type: str | None = Field(None, description="关联单据类型")
    linked_entity_type_label: str | None = Field(None, description="关联单据类型中文名")
    linked_entity_label: str | None = Field(None, description="按当前查看者权限脱敏后的单据摘要")
    can_view_linked_entity: bool = Field(True, description="当前查看者是否有权查看关联单据")


class CustomerTimelineActivity(CustomerActivityResponse):
    display_summary: str = Field(..., description="折叠卡片一句话摘要, 无 AI 摘要时回退到正文首句")
    comments: list[DiscussionItem] = Field(default_factory=list, description="该跟进下的单层内部评论")
    derived_todos: list[CustomerTimelineDerivedTodo] = Field(
        default_factory=list,
        description="从该跟进派发/转化的待办",
    )
    source_task: CustomerTimelineSourceTaskBadge | None = Field(
        None,
        description="完成待办沉淀的源待办标识",
    )
    mentions: list[CustomerTimelineMention] = Field(
        default_factory=list,
        description="正式跟进内联 @ 的同事",
    )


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
    derived_todos: list[CustomerTimelineDerivedTodo] = Field(
        default_factory=list,
        description="从该内部讨论转化的待办",
    )


class CustomerTimelineTodoCompletionItem(BaseModel):
    kind: Literal["todo_completion"] = "todo_completion"
    id: str = Field(..., description="时间线条目ID")
    occurred_at: datetime = Field(..., description="完成时间")
    todo_completion: CustomerTimelineTodoCompletion
    journey: CustomerTimelineJourney | None = Field(None, description="所属业务旅程")


CustomerTimelineItem = Annotated[
    CustomerTimelineActivityItem
    | CustomerTimelineDiscussionItem
    | CustomerTimelineJourneyEventItem
    | CustomerTimelineTodoCompletionItem,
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
    recommended_journey_public_id: str | None = Field(None, description="智能推荐绑定的业务旅程对外ID")
    recommended_journey_name: str | None = Field(None, description="智能推荐业务旅程名称")
    recommended_journey_reason: str | None = Field(None, description="智能推荐理由码")
