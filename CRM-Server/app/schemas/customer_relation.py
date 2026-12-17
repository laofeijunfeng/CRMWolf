from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.customer_relation import CustomerRelationDirection, CustomerRelationType


def _normalize_remark(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


class RelatedCustomerSummary(BaseModel):
    """关联对方客户摘要（刻意不含负责销售字段）。"""

    id: str = Field(..., description="对方客户对外ID (public_id)")
    public_id: str = Field(..., description="对方客户对外ID (public_id)")
    account_name: str = Field(..., description="对方客户名称")
    city: str = Field("", description="所在城市")
    derived_status: str = Field(..., description="客户派生状态")
    derived_status_label: str = Field(..., description="客户派生状态中文标签")
    license_type: str | None = Field(None, description="授权类型: TRIAL/OFFICIAL")
    license_expiry_date: date | None = Field(None, description="授权到期日")
    license_is_permanent: bool = Field(False, description="是否永久授权")
    license_status: str = Field(..., description="授权状态: none/expired/trial/official")
    license_product_count: int = Field(0, description="共几个产品 (含还没有授权的产品)")


class CustomerRelationCreate(BaseModel):
    """新增客户关联请求。"""

    related_customer_id: str = Field(..., min_length=1, max_length=64, description="对方客户 public_id")
    direction: CustomerRelationDirection = Field(
        ...,
        description="对方相对于当前客户的关系方向标签",
    )
    remark: str | None = Field(None, max_length=500, description="关系备注（选填）")

    @field_validator("remark")
    @classmethod
    def normalize_remark(cls, value: str | None) -> str | None:
        return _normalize_remark(value)


class CustomerRelationUpdate(BaseModel):
    """更新客户关联备注请求（双方同步生效）。"""

    remark: str | None = Field(None, max_length=500, description="关系备注（选填）")

    @field_validator("remark")
    @classmethod
    def normalize_remark(cls, value: str | None) -> str | None:
        return _normalize_remark(value)


class CustomerRelationResponse(BaseModel):
    """客户关联响应（已按当前客户视角解析方向）。"""

    id: int
    relation_type: CustomerRelationType
    direction: CustomerRelationDirection
    remark: str | None = None
    created_time: datetime
    updated_time: datetime
    related_customer: RelatedCustomerSummary

    model_config = ConfigDict(from_attributes=True)
