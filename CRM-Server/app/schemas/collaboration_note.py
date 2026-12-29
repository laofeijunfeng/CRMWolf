# ruff: noqa: RUF001 -- Chinese field descriptions and error copy.
"""Pydantic request/response schemas for two-layer collaboration notes (CRM-325)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves runtime annotations.
from typing import Literal

from pydantic import BaseModel, Field, field_validator

CollaborationNoteEntityType = Literal["CUSTOMER", "OPPORTUNITY", "DEAL_JOURNEY", "CONTRACT"]
CollaborationNoteScopeTypeLiteral = Literal["CUSTOMER", "DEAL_JOURNEY"]
RecentActivityScopeLiteral = Literal["journey", "customer"]


class CollaborationNoteUserSummary(BaseModel):
    id: int = Field(..., description="用户ID")
    name: str = Field(..., description="用户姓名")
    avatar_url: str | None = Field(None, description="头像地址")
    role_label: str = Field("", description="角色/协作身份标签")


class RecentFormalActivityItem(BaseModel):
    id: int = Field(..., description="客户活动ID")
    activity_kind: str = Field(..., description="活动类型编码")
    activity_kind_label: str = Field(..., description="活动类型中文标签")
    title: str = Field(..., description="活动标题")
    summary: str = Field(..., description="一句话摘要")
    full_content: str = Field(..., description="完整正文（只读展开用）")
    effectiveness_score: int | None = Field(None, description="AI评分（0-100）")
    occurred_at: datetime = Field(..., description="活动发生时间")
    owner_name: str | None = Field(None, description="跟进人姓名")
    scope: RecentActivityScopeLiteral = Field(..., description="归属范围：journey=本旅程 / customer=客户其他跟进")
    scope_label: str = Field(..., description="范围中文标签")


class CollaborationNoteResponse(BaseModel):
    available: bool = Field(True, description="当前单据是否可使用协作笔记（未关联旅程的孤立商机/合同为 False）")
    unavailable_reason: str | None = Field(None, description="不可用时的明确原因提示")
    exists: bool = Field(False, description="是否已保存过协作笔记")
    public_id: str | None = Field(None, description="笔记对外ID（未创建时为 None）")
    scope_type: CollaborationNoteScopeTypeLiteral = Field(..., description="归属层级：CUSTOMER / DEAL_JOURNEY")
    scope_label: str = Field(..., description="层级显示标题：客户长期笔记 / 大单协作笔记")
    scope_badge: str = Field(..., description="卡片归属徽标")
    shared_scope_label: str = Field(..., description="右栏顶部共用关系标签")
    entity_type: CollaborationNoteEntityType = Field(..., description="请求单据类型")
    entity_id: str = Field(..., description="请求单据对外ID")
    customer_public_id: str = Field(..., description="所属客户对外ID")
    customer_name: str = Field(..., description="所属客户名称")
    deal_journey_public_id: str | None = Field(None, description="关联业务旅程对外ID")
    deal_journey_name: str | None = Field(None, description="关联业务旅程名称")
    primary_opportunity_number: str | None = Field(None, description="主商机编号")
    title: str = Field("", description="笔记标题")
    content: str = Field("", description="笔记正文（标准轻量Markdown）")
    excerpt: str = Field("", description="卡片纯文本摘要")
    version: int = Field(0, ge=0, description="当前乐观锁版本号（未创建为 0）")
    can_edit: bool = Field(False, description="当前用户是否可编辑保存（合同入口恒为 False）")
    readonly_reason: str | None = Field(None, description="只读原因说明")
    created_by: CollaborationNoteUserSummary | None = Field(None, description="创建人")
    updated_by: CollaborationNoteUserSummary | None = Field(None, description="最近更新人")
    created_time: datetime | None = Field(None, description="创建时间")
    updated_time: datetime | None = Field(None, description="最近更新时间")
    recent_activities: list[RecentFormalActivityItem] = Field(
        default_factory=list,
        description="左侧只读对照用的最近正式客户跟进（最多 5 条）",
    )


class CustomerDealNoteSummaryItem(BaseModel):
    public_id: str = Field(..., description="大单笔记对外ID")
    deal_journey_public_id: str = Field(..., description="所属业务旅程对外ID")
    deal_journey_name: str = Field(..., description="所属业务旅程名称")
    journey_stage_key: str = Field(..., description="业务旅程阶段键")
    journey_stage_label: str = Field(..., description="业务旅程阶段中文标签")
    journey_status: str = Field(..., description="业务旅程状态")
    primary_opportunity_number: str | None = Field(None, description="主商机编号")
    title: str = Field(..., description="大单笔记标题")
    excerpt: str = Field("", description="摘要")
    version: int = Field(..., ge=1, description="当前版本号")
    can_edit: bool = Field(False, description="当前用户是否可编辑该份大单笔记")
    updated_by: CollaborationNoteUserSummary | None = Field(None, description="最近更新人")
    updated_time: datetime = Field(..., description="最近更新时间")


class CustomerCollaborationOverviewResponse(BaseModel):
    customer_public_id: str = Field(..., description="客户对外ID")
    customer_name: str = Field(..., description="客户名称")
    customer_note: CollaborationNoteResponse = Field(..., description="客户长期笔记")
    deal_notes: list[CustomerDealNoteSummaryItem] = Field(
        default_factory=list,
        description="当前用户有权查看的该客户名下大单协作笔记列表",
    )
    existing_note_count: int = Field(0, ge=0, description="已建协作笔记数（客户长期笔记 + 名下大单笔记）")


class CollaborationNoteSaveRequest(BaseModel):
    entity_type: CollaborationNoteEntityType = Field(..., description="当前单据类型")
    entity_id: str = Field(..., min_length=1, max_length=64, description="当前单据标识")
    title: str = Field("", max_length=200, description="笔记标题")
    content: str = Field("", max_length=100_000, description="笔记正文（标准轻量Markdown）")
    expected_version: int = Field(..., ge=0, description="客户端编辑基准版本号（首次创建传 0）")

    @field_validator("entity_id")
    @classmethod
    def _strip_entity_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("缺少单据标识")
        return cleaned

    @field_validator("title")
    @classmethod
    def _normalize_title(cls, value: str) -> str:
        return value.strip()

    @field_validator("content")
    @classmethod
    def _normalize_content(cls, value: str) -> str:
        return value.replace("\r\n", "\n").replace("\r", "\n")


class CollaborationNoteConflictDetail(BaseModel):
    code: Literal["NOTE_VERSION_CONFLICT"] = "NOTE_VERSION_CONFLICT"
    message: str = Field(..., description="并发冲突可读提示")
    latest_note: CollaborationNoteResponse = Field(..., description="服务端最新笔记完整快照")
