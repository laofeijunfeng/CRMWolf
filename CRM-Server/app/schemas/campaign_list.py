# ruff: noqa: RUF001 -- Chinese field descriptions and user-facing validation messages.
"""Pydantic schemas for Campaign Lists ("专题作战清单") (CRM-320)."""

from __future__ import annotations

import re
from datetime import date, datetime  # noqa: TC003 -- Pydantic resolves annotations at runtime.
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from app.models.campaign_list import (
    CAMPAIGN_LIST_BATCH_MAX_ITEMS,
    CAMPAIGN_LIST_MAX_COLUMNS,
    CampaignListColumnType,
    CampaignListEntityType,
    CampaignListOptionTone,
    CampaignListScope,
    CampaignListTemplateKey,
)

_COLUMN_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,39}$")


class CampaignColumnOptionSchema(BaseModel):
    value: str = Field(..., min_length=1, max_length=60, description="选项值")
    label: str = Field(..., min_length=1, max_length=60, description="选项展示文案")
    tone: str = Field(CampaignListOptionTone.NEUTRAL, description="语义色调: neutral/info/success/warning/danger")

    @field_validator("value", "label")
    @classmethod
    def strip_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("选项内容不能为空")
        return cleaned

    @field_validator("tone")
    @classmethod
    def validate_tone(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in CampaignListOptionTone.ALL:
            return CampaignListOptionTone.NEUTRAL
        return normalized


class CampaignColumnInput(BaseModel):
    column_key: str | None = Field(None, max_length=40, description="列键（编辑保留已有列键，新建可省略自动生成）")
    name: str = Field(..., min_length=1, max_length=60, description="专属列名称")
    field_type: str = Field(..., description="字段类型: SINGLE_SELECT / SHORT_TEXT / TEAM_MEMBER")
    options: list[CampaignColumnOptionSchema] | None = Field(None, description="单选选项配置")
    summary_mode: str | None = Field(None, max_length=30, description="底栏汇总口径")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("专属列名称不能为空")
        return cleaned

    @field_validator("column_key")
    @classmethod
    def validate_column_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not cleaned:
            return None
        if not _COLUMN_KEY_PATTERN.fullmatch(cleaned):
            raise ValueError("column_key 仅支持小写字母开头及数字下划线")
        return cleaned

    @field_validator("field_type")
    @classmethod
    def validate_field_type(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in CampaignListColumnType.ALL:
            raise ValueError("专属列仅支持 SINGLE_SELECT / SHORT_TEXT / TEAM_MEMBER")
        return normalized

    @model_validator(mode="after")
    def validate_options_for_type(self) -> CampaignColumnInput:
        if self.field_type == CampaignListColumnType.SINGLE_SELECT:
            if not self.options:
                raise ValueError(f"单选列「{self.name}」至少需要配置 1 个选项")
            if len(self.options) > 20:
                raise ValueError(f"单选列「{self.name}」最多配置 20 个选项")
            seen_values: set[str] = set()
            for opt in self.options:
                if opt.value in seen_values:
                    raise ValueError(f"单选列「{self.name}」存在重复选项「{opt.value}」")
                seen_values.add(opt.value)
        else:
            self.options = None
        return self


class CampaignColumnResponse(BaseModel):
    id: str = Field(..., description="专属列对外ID")
    column_key: str = Field(..., description="列键")
    name: str = Field(..., description="列显示名")
    field_type: str = Field(..., description="列类型")
    sort_order: int = Field(..., description="排序序号")
    options: list[CampaignColumnOptionSchema] = Field(default_factory=list, description="单选选项列表")
    summary_mode: str | None = Field(None, description="底栏汇总口径")


class CampaignTemplateResponse(BaseModel):
    template_key: str = Field(..., description="模板标识")
    name: str = Field(..., description="模板名称")
    entity_type: str = Field(..., description="绑定对象类型")
    entity_type_label: str = Field(..., description="对象类型中文名")
    description: str = Field(..., description="模板说明")
    columns: list[CampaignColumnInput] = Field(..., description="预设专属列")


class CampaignListCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="专题清单名称")
    description: str | None = Field(None, max_length=500, description="清单说明")
    entity_type: str = Field(..., description="绑定对象类型: LEAD / CUSTOMER / DEAL_JOURNEY")
    scope: str = Field(CampaignListScope.PERSONAL, description="可见范围: PERSONAL / TEAM")
    template_key: str | None = Field(None, description="可选内置模板")
    columns: list[CampaignColumnInput] | None = Field(
        None,
        description="自定义专属列（最多 5 列）；省略且提供 template_key 时自动套用模板列",
    )
    initial_entity_ids: list[str] | None = Field(
        None,
        description="可选：新建时顺手加入的首批记录对外ID（上限 50 条）",
    )

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("专题清单名称不能为空")
        return cleaned

    @field_validator("entity_type")
    @classmethod
    def validate_entity_type(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in CampaignListEntityType.ALL:
            raise ValueError("绑定对象类型仅支持 LEAD / CUSTOMER / DEAL_JOURNEY")
        return normalized

    @field_validator("scope")
    @classmethod
    def validate_scope(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in CampaignListScope.ALL:
            raise ValueError("可见范围仅支持 PERSONAL / TEAM")
        return normalized

    @field_validator("template_key")
    @classmethod
    def validate_template_key(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        normalized = value.strip().upper()
        if normalized not in CampaignListTemplateKey.ALL:
            raise ValueError("未知专题清单模板")
        return normalized

    @field_validator("columns")
    @classmethod
    def validate_columns(cls, value: list[CampaignColumnInput] | None) -> list[CampaignColumnInput] | None:
        if value is None:
            return None
        if len(value) > CAMPAIGN_LIST_MAX_COLUMNS:
            raise ValueError(f"每张专题清单最多配置 {CAMPAIGN_LIST_MAX_COLUMNS} 个专属列")
        return value

    @field_validator("initial_entity_ids")
    @classmethod
    def validate_initial_entities(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(value) > CAMPAIGN_LIST_BATCH_MAX_ITEMS:
            raise ValueError(f"单次最多加入 {CAMPAIGN_LIST_BATCH_MAX_ITEMS} 条记录")
        return value


class CampaignListUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120, description="专题清单名称")
    description: str | None = Field(None, max_length=500, description="清单说明")
    scope: str | None = Field(None, description="可见范围: PERSONAL / TEAM")
    columns: list[CampaignColumnInput] | None = Field(None, description="全量覆盖后的专属列配置（最多 5 列）")

    @field_validator("name")
    @classmethod
    def strip_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("专题清单名称不能为空")
        return cleaned

    @field_validator("scope")
    @classmethod
    def validate_scope(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if normalized not in CampaignListScope.ALL:
            raise ValueError("可见范围仅支持 PERSONAL / TEAM")
        return normalized

    @field_validator("columns")
    @classmethod
    def validate_columns(cls, value: list[CampaignColumnInput] | None) -> list[CampaignColumnInput] | None:
        if value is None:
            return None
        if len(value) > CAMPAIGN_LIST_MAX_COLUMNS:
            raise ValueError(f"每张专题清单最多配置 {CAMPAIGN_LIST_MAX_COLUMNS} 个专属列")
        return value


class CampaignListBatchAddRequest(BaseModel):
    entity_ids: list[str] = Field(
        ...,
        min_length=1,
        max_length=CAMPAIGN_LIST_BATCH_MAX_ITEMS,
        description="待加入记录对外ID列表",
    )


class CampaignListBatchAddItemResult(BaseModel):
    entity_id: str
    status: str = Field(..., description="added / skipped / rejected")
    reason: str | None = None


class CampaignListBatchAddResponse(BaseModel):
    campaign_list_id: str
    campaign_list_name: str
    entity_type: str
    total_requested: int
    added_count: int
    skipped_count: int
    rejected_count: int
    visible_item_count: int
    results: list[CampaignListBatchAddItemResult] = Field(default_factory=list)


class CampaignListCellPatchRequest(BaseModel):
    column_key: str = Field(..., min_length=1, max_length=40, description="目标专属列键")
    value: str | None = Field(None, max_length=300, description="新单元格值；None 或空串表示清空")
    search: str | None = Field(None, max_length=120, description="可选当前搜索词，用于按当前筛选口径重算汇总")
    column_filters: dict[str, str] | None = Field(
        None,
        description="可选当前专属列筛选条件，用于按当前筛选口径重算汇总",
    )

    @field_validator("column_key")
    @classmethod
    def normalize_key(cls, value: str) -> str:
        return value.strip().lower()

class CampaignListExportRequest(BaseModel):
    fields: list[str] | None = Field(None, description="勾选导出字段键；省略时导出全部可见列")
    search: str | None = Field(None, max_length=120, description="可选搜索关键词")
    column_filters: dict[str, str] | None = Field(None, description="可选专属列筛选条件 {column_key: value}")


class CampaignListResponse(BaseModel):
    id: str = Field(..., description="专题清单对外ID")
    public_id: str = Field(..., description="专题清单对外ID")
    name: str
    description: str | None = None
    entity_type: str
    entity_type_label: str
    scope: str
    scope_label: str
    status: str
    template_key: str | None = None
    owner_user_id: str
    owner_name: str | None = None
    visible_item_count: int = 0
    columns: list[CampaignColumnResponse] = Field(default_factory=list)
    can_manage: bool = False
    can_add_items: bool = False
    can_edit_cells: bool = False
    can_export: bool = False
    archived_at: datetime | None = None
    created_time: datetime
    updated_time: datetime


class CampaignListCollectionResponse(BaseModel):
    items: list[CampaignListResponse] = Field(default_factory=list)
    active_count: int = 0
    archived_count: int = 0
    can_manage_team_lists: bool = False
    allowed_entity_types: list[str] = Field(default_factory=list)


class CampaignListCreateResponse(CampaignListResponse):
    initial_add_result: CampaignListBatchAddResponse | None = None


class CampaignMemberBrief(BaseModel):
    id: str
    name: str
    avatar_url: str | None = None
    is_active: bool = True


class CampaignEntitySnapshot(BaseModel):
    public_id: str
    entity_type: str
    name: str
    subtitle: str | None = None
    status: int | None = None
    status_label: str | None = None
    status_tone: str = "neutral"
    owner_id: str | None = None
    owner_name: str | None = None
    owner_avatar_url: str | None = None
    # Lead-specific
    contact_name: str | None = None
    contact_phone: str | None = None
    source: str | None = None
    is_converted: bool = False
    # Customer-specific
    city: str | None = None
    industry_name: str | None = None
    license_expiry_date: date | None = None
    license_is_permanent: bool = False
    days_until_license_expiry: int | None = None
    license_expiry_label: str | None = None
    license_expiry_tone: str = "neutral"
    open_opportunity_amount: float | None = None
    open_opportunity_amount_masked: bool = False
    # Deal-journey-specific
    customer_public_id: str | None = None
    customer_name: str | None = None
    board_stage: str | None = None
    board_stage_label: str | None = None
    cumulative_progress_percent: int | None = None
    opportunity_amount: float | None = None
    contract_count: int | None = None
    contract_amount: float | None = None
    contract_amount_masked: bool = False
    payment_plan_count: int | None = None
    payment_remaining_amount: float | None = None
    payment_remaining_masked: bool = False
    is_active_journey: bool = False


class CampaignColumnValueDisplay(BaseModel):
    raw_value: str | None = None
    label: str | None = None
    tone: str = "neutral"
    is_legacy_option: bool = False
    member: CampaignMemberBrief | None = None


class CampaignListItemRowResponse(BaseModel):
    id: str = Field(..., description="清单成员对外ID")
    public_id: str = Field(..., description="清单成员对外ID")
    entity_type: str
    entity_public_id: str
    entity: CampaignEntitySnapshot
    custom_values: dict[str, str | None] = Field(default_factory=dict)
    custom_displays: dict[str, CampaignColumnValueDisplay] = Field(default_factory=dict)
    added_by: str
    added_by_name: str | None = None
    created_time: datetime
    updated_time: datetime


class CampaignColumnOptionCount(BaseModel):
    value: str
    label: str
    tone: str = "neutral"
    count: int = 0


class CampaignColumnSummaryResponse(BaseModel):
    column_key: str
    name: str
    field_type: str
    filled_count: int = 0
    empty_count: int = 0
    highlight_label: str = ""
    highlight_tone: str = "neutral"
    counts_by_value: list[CampaignColumnOptionCount] = Field(default_factory=list)


class CampaignListSummaryResponse(BaseModel):
    total_visible_count: int = 0
    total_raw_count: int = 0
    unit_label: str = "条"
    # Customer metrics
    expiring_30d_count: int | None = None
    open_opportunity_amount_total: float | None = None
    open_opportunity_amount_masked: bool = False
    # Lead metrics
    converted_count: int | None = None
    active_lead_count: int | None = None
    # Deal-journey metrics
    active_journey_count: int | None = None
    owner_count: int | None = None
    average_progress_percent: int | None = None
    total_opportunity_amount: float | None = None
    total_contract_amount: float | None = None
    contract_amount_masked: bool = False
    total_payment_remaining_amount: float | None = None
    payment_remaining_masked: bool = False
    # Custom columns summary & primary status chips
    columns: list[CampaignColumnSummaryResponse] = Field(default_factory=list)
    status_chips: list[CampaignColumnOptionCount] = Field(default_factory=list)


class CampaignListItemsResponse(BaseModel):
    campaign_list: CampaignListResponse
    items: list[CampaignListItemRowResponse] = Field(default_factory=list)
    total: int = 0
    page: int = 1
    page_size: int = 20
    focus_found: bool = False
    focus_page: int | None = None
    focus_item_id: str | None = None
    summary: CampaignListSummaryResponse
    team_members: list[CampaignMemberBrief] = Field(default_factory=list)
    export_fields: list[dict[str, Any]] = Field(default_factory=list)


class CampaignListCellPatchResponse(BaseModel):
    item: CampaignListItemRowResponse
    summary: CampaignListSummaryResponse


class CampaignBacklinkTag(BaseModel):
    column_key: str
    column_name: str
    label: str
    tone: str = "neutral"


class EntityCampaignBacklinkItem(BaseModel):
    campaign_list_id: str
    campaign_list_name: str
    entity_type: str
    scope: str
    item_id: str
    entity_public_id: str
    primary_status_label: str | None = None
    primary_status_tone: str = "neutral"
    secondary_tag_label: str | None = None
    secondary_tag_tone: str = "neutral"
    blocker_text: str | None = None
    blocker_column_name: str | None = None
    tags: list[CampaignBacklinkTag] = Field(default_factory=list)
    updated_time: datetime


class EntityCampaignBacklinksResponse(BaseModel):
    entity_type: str
    entity_public_id: str
    active_lists: list[EntityCampaignBacklinkItem] = Field(default_factory=list)
    archived_count: int = 0


class CampaignCandidateEntityItem(BaseModel):
    public_id: str
    name: str
    subtitle: str | None = None
    owner_name: str | None = None
    status_label: str | None = None
    already_in_list: bool = False


class CampaignCandidateEntitiesResponse(BaseModel):
    items: list[CampaignCandidateEntityItem] = Field(default_factory=list)
    total: int = 0
