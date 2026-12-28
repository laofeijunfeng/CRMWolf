"""Shared Pydantic schemas for desktop multi-select batch transfer/pool actions (CRM-318)."""
# ruff: noqa: RUF001

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

BATCH_ACTION_MAX_ITEMS = 50


class BatchItemRef(BaseModel):
    """Single entity reference carrying optional optimistic-lock version."""

    id: str = Field(..., min_length=1, max_length=64, description="实体对外ID")
    expected_version: int | None = Field(default=None, ge=0, description="客户端读取到的版本号，用于并发防覆盖")

    @field_validator("id")
    @classmethod
    def id_must_not_be_blank(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            raise ValueError("记录 ID 不能为空")
        return trimmed


class BatchItemsRequestBase(BaseModel):
    """Base batch request enforcing 1..50 unique items."""

    items: list[BatchItemRef] = Field(
        ...,
        min_length=1,
        max_length=BATCH_ACTION_MAX_ITEMS,
        description=f"批量处理的记录列表（单次上限 {BATCH_ACTION_MAX_ITEMS} 条）",
    )

    @field_validator("items")
    @classmethod
    def items_must_be_unique(cls, value: list[BatchItemRef]) -> list[BatchItemRef]:
        seen: set[str] = set()
        for item in value:
            if item.id in seen:
                raise ValueError(f"批量列表中存在重复记录：{item.id}")
            seen.add(item.id)
        return value


class BatchActionSkippedObject(BaseModel):
    """Associated object intentionally skipped during a safe batch transfer (e.g. locked contract)."""

    object_type: str = Field(..., description="对象类型：contract / opportunity")
    public_id: str = Field(..., description="关联对象编号或对外ID")
    label: str | None = Field(default=None, description="关联对象展示名称")
    reason_code: str = Field(..., description="跳过原因编码")
    reason: str = Field(..., description="跳过原因中文说明")


class BatchActionResultItem(BaseModel):
    """Per-record outcome in a batch transfer/return/claim receipt."""

    id: str = Field(..., description="记录对外ID")
    name: str | None = Field(default=None, description="记录名称（客户名/线索名）")
    status: Literal["succeeded", "partial", "failed"] = Field(
        ...,
        description="执行状态：succeeded 全部成功，partial 主记录成功但部分关联锁定跳过，failed 执行失败",
    )
    code: str = Field(..., description="结构化结果码")
    message: str = Field(..., description="单条执行结果中文说明")
    version: int | None = Field(default=None, description="更新后的最新版本号")
    transferred_opportunities: int = Field(default=0, description="同步移交商机数")
    transferred_contracts: int = Field(default=0, description="同步移交合同数")
    skipped_objects: list[BatchActionSkippedObject] = Field(
        default_factory=list,
        description="因审批或签署锁定而跳过的关联对象明细",
    )


class BatchActionSummaryResponse(BaseModel):
    """Structured batch execution receipt returned inside CommandExecutionResponse.data."""

    action: str = Field(..., description="批量动作标识")
    total_count: int = Field(..., ge=0, description="提交总条数")
    succeeded_count: int = Field(..., ge=0, description="完全成功条数")
    partial_count: int = Field(..., ge=0, description="部分跳过条数（如含锁定合同）")
    failed_count: int = Field(..., ge=0, description="失败条数")
    items: list[BatchActionResultItem] = Field(default_factory=list, description="逐条结果明细")
