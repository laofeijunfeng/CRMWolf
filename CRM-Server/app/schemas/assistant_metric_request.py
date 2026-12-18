"""Read models for assistant metric registration requests."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves annotations at runtime.

from pydantic import BaseModel, ConfigDict, Field


class MetricRequestView(BaseModel):
    model_config = ConfigDict(extra="forbid")

    public_id: str
    title: str
    definition_text: str
    resource: str
    status: str
    threshold_field: str | None = None
    threshold_value: str | None = None
    admin_note: str | None = None
    created_time: datetime
    updated_time: datetime


class MetricRequestCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str = Field(min_length=1, max_length=64)
    entry_id: str = Field(min_length=1, max_length=64)
    action_id: str = Field(min_length=1, max_length=128)
    client_request_id: str = Field(min_length=8, max_length=128)


class MetricRequestDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=2000)
