"""Schemas for confirmed AI-assisted CRM write idempotency records."""
from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves field annotations at runtime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

JsonDict = dict[str, Any]


class AgentIdempotencyKeyCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    user_id: int = Field(..., description="系统用户ID")
    session_id: int | None = Field(None, description="Agent会话ID")
    action_key: str = Field(..., min_length=1, max_length=160, description="幂等动作键")
    request_hash: str | None = Field(None, max_length=64, description="请求内容Hash")


class AgentIdempotencyKeyUpdate(BaseModel):
    status: str | None = Field(None, max_length=20, description="幂等状态")
    result_json: JsonDict | None = Field(None, description="执行结果快照")
    error_message: str | None = Field(None, description="错误信息")


class AgentIdempotencyKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., description="主键")
    team_id: int = Field(..., description="团队ID")
    user_id: int = Field(..., description="系统用户ID")
    session_id: int | None = Field(None, description="Agent会话ID")
    action_key: str = Field(..., description="幂等动作键")
    status: str = Field(..., description="幂等状态")
    request_hash: str | None = Field(None, description="请求内容Hash")
    result_json: JsonDict | None = Field(None, description="执行结果快照")
    error_message: str | None = Field(None, description="错误信息")
    created_time: datetime = Field(..., description="创建时间")
    last_modified_time: datetime = Field(..., description="最后修改时间")
