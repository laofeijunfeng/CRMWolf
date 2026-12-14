from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves annotations at runtime

from pydantic import BaseModel, ConfigDict, Field

from app.models.customer_relation import CustomerRelationDirection  # noqa: TC001 - Pydantic field type
from app.schemas.customer_relation import RelatedCustomerSummary  # noqa: TC001 - Pydantic field type


class TradePartyCreate(BaseModel):
    """新增交易主体请求。"""

    trade_party_customer_id: str = Field(..., min_length=1, max_length=64, description="作为交易主体的客户 public_id")
    is_default: bool = Field(False, description="是否同时设为默认交易主体")


class TradePartyResponse(BaseModel):
    """客户交易主体列表项。"""

    id: int
    is_default: bool
    invoice_title_count: int = Field(0, description="该主体名下的开票抬头数量")
    trade_party: RelatedCustomerSummary = Field(..., description="作为交易主体的客户摘要")
    created_time: datetime
    updated_time: datetime

    model_config = ConfigDict(from_attributes=True)


class TradePartyCandidateResponse(BaseModel):
    """添加交易主体时的候选客户: 关联客户在前, 也可搜索全部有权限客户."""

    customer: RelatedCustomerSummary
    invoice_title_count: int = Field(0, description="该客户名下的开票抬头数量")
    relation_direction: CustomerRelationDirection | None = Field(
        None, description="与当前客户的关联方向, 无关联时为 null"
    )
