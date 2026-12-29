# ruff: noqa: RUF001 -- Chinese field descriptions and error copy.
"""Pydantic request/response schemas for AI customer long-term notes and version history (CRM-325 / CRM-329)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves runtime annotations.
from typing import Literal

from pydantic import BaseModel, Field, field_validator

CollaborationNoteEntityType = Literal["CUSTOMER", "OPPORTUNITY", "DEAL_JOURNEY", "CONTRACT"]
CollaborationNoteScopeTypeLiteral = Literal["CUSTOMER", "DEAL_JOURNEY"]
CollaborationNoteSourceTypeLiteral = Literal["MANUAL", "AI_AUTO", "AI_MANUAL", "RESTORE"]
CollaborationNoteRefineStatusLiteral = Literal["IDLE", "PENDING", "RUNNING", "FAILED"]
RecentActivityScopeLiteral = Literal["journey", "customer"]


class CollaborationNoteUserSummary(BaseModel):
    id: int = Field(..., description="用户ID")
    name: str = Field(..., description="用户姓名")
    avatar_url: str | None = Field(None, description="头像地址")
    role_label: str = Field("", description="角色/协作身份标签")


class CollaborationNoteContextSummary(BaseModel):
    activity_count: int = Field(0, ge=0, description="融合的正式客户跟进与会议纪要条数")
    journey_count: int = Field(0, ge=0, description="融合的业务旅程条数")
    discussion_count: int = Field(0, ge=0, description="融合的内部讨论条数")
    absorbed_legacy_deal_note_count: int = Field(0, ge=0, description="首次融合吸收的历史大单协作笔记条数")
    absorbed_manual_version: int | None = Field(None, ge=1, description="本次提炼吸收的最近人工微调版本号")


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
    available: bool = Field(True, description="当前单据是否可使用客户长期笔记")
    unavailable_reason: str | None = Field(None, description="不可用时的明确原因提示")
    exists: bool = Field(False, description="是否已存在客户长期笔记")
    public_id: str | None = Field(None, description="笔记对外ID（未创建时为 None）")
    scope_type: CollaborationNoteScopeTypeLiteral = Field("CUSTOMER", description="归属层级：统一收口为 CUSTOMER")
    scope_label: str = Field("客户长期笔记", description="层级显示标题：客户长期笔记")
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
    can_edit: bool = Field(False, description="当前用户是否可编辑保存（合同入口与仅查看权限恒为 False）")
    readonly_reason: str | None = Field(None, description="只读原因说明")
    created_by: CollaborationNoteUserSummary | None = Field(None, description="创建人")
    updated_by: CollaborationNoteUserSummary | None = Field(None, description="最近更新人")
    created_time: datetime | None = Field(None, description="创建时间")
    updated_time: datetime | None = Field(None, description="最近更新时间")
    recent_activities: list[RecentFormalActivityItem] = Field(
        default_factory=list,
        description="左侧只读对照用的最近正式客户跟进（最多 5 条）",
    )
    # CRM-329 AI refinement & version history metadata
    last_source_type: CollaborationNoteSourceTypeLiteral | None = Field(
        None,
        description="最近更新来源：MANUAL / AI_AUTO / AI_MANUAL / RESTORE",
    )
    last_trigger_summary: str | None = Field(None, description="最近更新触发原因摘要")
    context_summary: CollaborationNoteContextSummary | None = Field(
        None,
        description="最近一次 AI 提炼融合的上下文统计",
    )
    version_count: int = Field(0, ge=0, description="已沉淀的历史版本快照总数")
    can_refine: bool = Field(False, description="当前用户是否可手动触发重新提炼或重试")
    can_restore: bool = Field(False, description="当前用户是否可恢复历史版本")
    has_refine_context: bool = Field(
        False,
        description="客户是否已有可供 AI 提炼的上下文（跟进/旅程/历史大单笔记/现有笔记）",
    )
    refine_status: CollaborationNoteRefineStatusLiteral = Field(
        "IDLE",
        description="后台 AI 提炼状态：IDLE / PENDING / RUNNING / FAILED",
    )
    refine_trigger_reason: str | None = Field(None, description="当前/最近一次提炼任务的触发原因")
    refine_error: str | None = Field(None, description="最近一次提炼失败的可读原因")
    refine_updated_at: datetime | None = Field(None, description="最近一次提炼任务状态更新时间")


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
    can_edit: bool = Field(False, description="当前用户是否可编辑")
    updated_by: CollaborationNoteUserSummary | None = Field(None, description="最近更新人")
    updated_time: datetime = Field(..., description="最近更新时间")


class CustomerCollaborationOverviewResponse(BaseModel):
    customer_public_id: str = Field(..., description="客户对外ID")
    customer_name: str = Field(..., description="客户名称")
    customer_note: CollaborationNoteResponse = Field(..., description="全客户唯一客户长期笔记")
    deal_notes: list[CustomerDealNoteSummaryItem] = Field(
        default_factory=list,
        description="历史兼容字段（已收口为全客户唯一笔记，恒为空列表）",
    )
    existing_note_count: int = Field(0, ge=0, description="已建笔记数（0 或 1）")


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


class CollaborationNoteRefineRequest(BaseModel):
    entity_type: CollaborationNoteEntityType = Field(..., description="当前单据类型")
    entity_id: str = Field(..., min_length=1, max_length=64, description="当前单据标识")

    @field_validator("entity_id")
    @classmethod
    def _strip_entity_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("缺少单据标识")
        return cleaned


class CollaborationNoteRestoreRequest(BaseModel):
    entity_type: CollaborationNoteEntityType = Field(..., description="当前单据类型")
    entity_id: str = Field(..., min_length=1, max_length=64, description="当前单据标识")
    expected_version: int | None = Field(None, ge=1, description="可选乐观锁基准版本号")

    @field_validator("entity_id")
    @classmethod
    def _strip_entity_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("缺少单据标识")
        return cleaned


class CollaborationNoteVersionSummary(BaseModel):
    public_id: str = Field(..., description="历史版本对外ID")
    version: int = Field(..., ge=1, description="版本号")
    title: str = Field("", description="版本标题")
    source_type: CollaborationNoteSourceTypeLiteral = Field(..., description="更新来源")
    source_label: str = Field(..., description="来源中文标签")
    trigger_summary: str | None = Field(None, description="触发原因摘要")
    change_summary: str | None = Field(None, description="变更或人工吸收说明")
    restored_from_version: int | None = Field(None, ge=1, description="若为恢复版本，来源版本号")
    actor: CollaborationNoteUserSummary | None = Field(None, description="操作人")
    created_time: datetime = Field(..., description="快照创建时间")
    is_current: bool = Field(False, description="是否为当前生效版本")


class CollaborationNoteVersionListResponse(BaseModel):
    note_public_id: str | None = Field(None, description="所属笔记对外ID")
    current_version: int = Field(0, ge=0, description="当前最新版本号")
    total: int = Field(0, ge=0, description="历史快照总数")
    can_restore: bool = Field(False, description="当前用户是否可恢复版本")
    items: list[CollaborationNoteVersionSummary] = Field(default_factory=list, description="历史快照列表（倒序）")


class CollaborationNoteVersionDetailResponse(CollaborationNoteVersionSummary):
    content: str = Field("", description="历史快照完整正文（Markdown）")
    context_summary: CollaborationNoteContextSummary | None = Field(
        None,
        description="该版本对应的上下文统计",
    )
    can_restore: bool = Field(False, description="当前用户是否可恢复此版本")


class CollaborationNoteConflictDetail(BaseModel):
    code: Literal["NOTE_VERSION_CONFLICT"] = "NOTE_VERSION_CONFLICT"
    message: str = Field(..., description="并发冲突可读提示")
    latest_note: CollaborationNoteResponse = Field(..., description="服务端最新笔记完整快照")
