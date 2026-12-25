"""Pydantic schemas for team automation APIs (CRM-308)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003
from typing import Any

from pydantic import BaseModel, Field


class AutomationUserRef(BaseModel):
    id: str
    name: str


class AutomationRoleRef(BaseModel):
    id: str
    name: str
    code: str | None = None


class AutomationRecipientsResponse(BaseModel):
    users: list[AutomationUserRef]
    roles: list[AutomationRoleRef]


class AutomationLastRunSummary(BaseModel):
    public_id: str
    status: str
    trigger_source: str
    dry_run: bool
    summary_text: str | None = None
    notified_count: int = 0
    pending_confirmations_count: int = 0
    elapsed_ms: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_time: datetime


class AutomationListItem(BaseModel):
    id: int
    public_id: str
    code: str
    name: str
    sentence: str
    kind: str
    template_key: str
    status: str
    enabled: bool
    owner: AutomationUserRef
    created_by: AutomationUserRef
    trigger_kind: str
    current_version: int
    draft_revision: int
    has_unpublished_changes: bool
    pause_reason: str | None = None
    last_run: AutomationLastRunSummary | None = None
    created_time: datetime
    updated_time: datetime


class AutomationVersionView(BaseModel):
    id: int
    version: int
    name: str
    sentence: str
    config_json: dict[str, Any]
    published_by: AutomationUserRef
    published_at: datetime


class AutomationDetailResponse(AutomationListItem):
    draft_config: dict[str, Any]
    published_config: dict[str, Any] | None = None
    versions: list[AutomationVersionView] = Field(default_factory=list)


class AutomationCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    template_key: str = Field(..., min_length=1, max_length=64)
    config: dict[str, Any]


class AutomationUpdateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    config: dict[str, Any]
    expected_draft_revision: int = Field(..., ge=1)


class AutomationTransferOwnerRequest(BaseModel):
    owner_id: int = Field(..., ge=1)


class AutomationManualRunRequest(BaseModel):
    object_type: str | None = None
    object_id: str | None = None


class AutomationRunStepView(BaseModel):
    step_index: int
    step_key: str
    step_kind: str
    title: str
    status: str
    input_json: dict[str, Any] | None = None
    output_json: dict[str, Any] | None = None
    error_message: str | None = None
    elapsed_ms: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AutomationConfirmationView(BaseModel):
    public_id: str
    automation_public_id: str | None = None
    automation_name: str | None = None
    run_public_id: str | None = None
    write_key: str
    action_label: str
    target_type: str
    target_id: int
    target_public_id: str | None = None
    target_name: str
    status: str
    version: int
    payload: dict[str, Any]
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    confirmer_tokens: list[str] = Field(default_factory=list)
    confirmer_users: list[AutomationUserRef] = Field(default_factory=list)
    expires_at: datetime
    confirmed_by: AutomationUserRef | None = None
    confirmed_at: datetime | None = None
    receipt: dict[str, Any] | None = None
    error_message: str | None = None
    can_confirm: bool | None = None
    denial_reason: str | None = None
    created_time: datetime


class AutomationRunErrorView(BaseModel):
    code: str
    message: str
    retryable: bool
    suggestion: str | None = None
    attempt_count: int


class AutomationRunListItem(BaseModel):
    public_id: str
    automation_id: int
    automation_public_id: str
    version_number: int
    trigger_source: str
    dry_run: bool
    object_type: str | None = None
    object_id: str | None = None
    object_public_id: str | None = None
    object_name: str | None = None
    status: str
    summary_text: str | None = None
    notified_count: int = 0
    pending_confirmations_count: int = 0
    step_count: int = 0
    estimated_cost: str = "0.0000"
    cost_is_estimated: bool = True
    elapsed_ms: int | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_time: datetime


class AutomationRunsListResponse(BaseModel):
    items: list[AutomationRunListItem]
    total_formal_runs: int


class AutomationRunDetailResponse(AutomationRunListItem):
    automation_name: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    error: AutomationRunErrorView | None = None
    conclusion: str | None = None
    draft_summary: str | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    links: list[dict[str, str]] = Field(default_factory=list)
    steps: list[AutomationRunStepView] = Field(default_factory=list)
    confirmations: list[AutomationConfirmationView] = Field(default_factory=list)


class AutomationConfirmationEditRequest(BaseModel):
    expected_version: int = Field(..., ge=1)
    payload: dict[str, Any]
