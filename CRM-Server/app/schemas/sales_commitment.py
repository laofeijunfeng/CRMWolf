from __future__ import annotations

from datetime import datetime  # noqa: TC003 - Pydantic resolves datetime annotations at runtime.
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTaskBusinessType,
    FollowUpTaskCompletionMode,
    FollowUpTaskConfirmationResolutionAction,
    FollowUpTaskConfirmationStatus,
    FollowUpTaskEventType,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskLLMMatcherRunStatus,
    FollowUpTaskProjectionStatus,
    FollowUpTaskProjectionTrigger,
    FollowUpTaskReconciliationEvaluationRunStatus,
    FollowUpTaskReconciliationRunStatus,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
    SalesCommitmentStatus,
)

SALES_COMMITMENT_STATUSES = {
    SalesCommitmentStatus.OPEN,
    SalesCommitmentStatus.FULFILLED,
    SalesCommitmentStatus.CANCELLED,
    SalesCommitmentStatus.SUPERSEDED,
}
FOLLOW_UP_TASK_STATUSES = {
    FollowUpTaskStatus.OPEN,
    FollowUpTaskStatus.COMPLETED,
    FollowUpTaskStatus.CANCELLED,
}
FOLLOW_UP_TASK_KINDS = {
    FollowUpTaskKind.FOLLOW_UP,
    FollowUpTaskKind.COLLABORATION,
}
FOLLOW_UP_TASK_BUSINESS_TYPES = set(FollowUpTaskBusinessType.ALL)
FOLLOW_UP_TASK_COMPLETION_MODES = set(FollowUpTaskCompletionMode.ALL)
FOLLOW_UP_TASK_LINKED_ENTITY_TYPES = set(FollowUpTaskLinkedEntityType.ALL)
FOLLOW_UP_TASK_SOURCE_TYPES = {
    FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
    FollowUpTaskSourceType.HISTORICAL_BACKFILL,
    FollowUpTaskSourceType.AUTOMATION,
    FollowUpTaskSourceType.MANUAL,
}
FOLLOW_UP_TASK_EVENT_TYPES = {
    FollowUpTaskEventType.CREATED,
    FollowUpTaskEventType.UPDATED,
    FollowUpTaskEventType.POSTPONED,
    FollowUpTaskEventType.COMPLETED,
    FollowUpTaskEventType.CANCELLED,
    FollowUpTaskEventType.REOPENED,
}
FOLLOW_UP_TASK_PROJECTION_TRIGGERS = {
    FollowUpTaskProjectionTrigger.ACTIVITY_CREATED_DETERMINISTIC,
    FollowUpTaskProjectionTrigger.ACTIVITY_STRUCTURED_COMPLETED,
    FollowUpTaskProjectionTrigger.ACTIVITY_UPDATED,
    FollowUpTaskProjectionTrigger.ACTIVITY_DELETED,
    FollowUpTaskProjectionTrigger.HISTORICAL_BACKFILL,
}
FOLLOW_UP_TASK_PROJECTION_STATUSES = {
    FollowUpTaskProjectionStatus.RUNNING,
    FollowUpTaskProjectionStatus.SUCCESS,
    FollowUpTaskProjectionStatus.SKIPPED,
    FollowUpTaskProjectionStatus.FAILED,
}
FOLLOW_UP_TASK_RECONCILIATION_RUN_STATUSES = {
    FollowUpTaskReconciliationRunStatus.SUCCESS,
    FollowUpTaskReconciliationRunStatus.SKIPPED,
    FollowUpTaskReconciliationRunStatus.FAILED,
}
FOLLOW_UP_TASK_LLM_MATCHER_RUN_STATUSES = {
    FollowUpTaskLLMMatcherRunStatus.SUCCESS,
    FollowUpTaskLLMMatcherRunStatus.SKIPPED,
    FollowUpTaskLLMMatcherRunStatus.FAILED,
}
FOLLOW_UP_TASK_RECONCILIATION_EVALUATION_RUN_STATUSES = {
    FollowUpTaskReconciliationEvaluationRunStatus.SUCCESS,
    FollowUpTaskReconciliationEvaluationRunStatus.FAILED,
}
FOLLOW_UP_TASK_CONFIRMATION_STATUSES = {
    FollowUpTaskConfirmationStatus.PENDING,
    FollowUpTaskConfirmationStatus.RESOLVED,
    FollowUpTaskConfirmationStatus.CANCELLED,
    FollowUpTaskConfirmationStatus.EXPIRED,
}
FOLLOW_UP_TASK_CONFIRMATION_RESOLUTION_ACTIONS = {
    FollowUpTaskConfirmationResolutionAction.COMPLETE,
    FollowUpTaskConfirmationResolutionAction.POSTPONE,
    FollowUpTaskConfirmationResolutionAction.CANCEL,
    FollowUpTaskConfirmationResolutionAction.KEEP_OPEN,
    FollowUpTaskConfirmationResolutionAction.UNKNOWN,
}
DUE_AT_GRANULARITIES = {
    DueAtGranularity.DATE,
    DueAtGranularity.DATETIME,
    DueAtGranularity.WEEK,
    DueAtGranularity.MONTH,
    DueAtGranularity.UNKNOWN,
}


class _PublicIdResponse(BaseModel):
    id: str = Field(..., description="对外ID")
    public_id: str = Field(..., description="对外ID")

    @classmethod
    def from_model(cls, db_obj: object) -> Self:
        internal_reference_fields = {
            "customer_id",
            "commitment_id",
            "source_key",
            "source_activity_id",
            "task_id",
            "created_task_ids_json",
            "updated_task_ids_json",
            "cancelled_task_ids_json",
            "created_commitment_ids_json",
            "updated_commitment_ids_json",
        }
        data = {
            column.name: getattr(db_obj, column.name)
            for column in db_obj.__table__.columns
            if column.name != "id" and column.name not in internal_reference_fields
        }
        data["id"] = db_obj.public_id
        return cls.model_validate(data)


class SalesCommitmentInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    customer_id: int = Field(..., description="客户内部ID")
    deal_journey_id: int | None = Field(None, description="业务旅程内部ID")
    owner_id: str = Field(..., description="承诺归属人系统用户ID")
    creator_id: str = Field(..., description="承诺创建人系统用户ID")
    title: str = Field(..., min_length=1, max_length=255, description="承诺标题")
    content: str = Field(..., min_length=1, description="承诺内容")
    commitment_type: str = Field("FOLLOW_UP", max_length=50, description="承诺类型")
    status: str = Field(SalesCommitmentStatus.OPEN, description="承诺状态")
    confidence: float = Field(1.0, ge=0, le=1, description="抽取置信度")
    source_type: str = Field(..., description="来源类型")
    source_key: str | None = Field(None, min_length=1, max_length=128, description="幂等来源键")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    due_at: datetime | None = Field(None, description="承诺到期时间")
    due_at_text: str | None = Field(None, max_length=255, description="原始时间表达")
    due_at_granularity: str = Field(DueAtGranularity.UNKNOWN, description="到期时间粒度")
    due_at_timezone: str = Field("Asia/Shanghai", max_length=64, description="到期时间业务时区")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")
    commitment_hash: str = Field(..., min_length=1, max_length=64, description="承诺幂等哈希")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in SALES_COMMITMENT_STATUSES:
            raise ValueError("未知承诺状态")
        return value

    @field_validator("source_type")
    @classmethod
    def source_type_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_SOURCE_TYPES:
            raise ValueError("未知来源类型")
        return value

    @field_validator("due_at_granularity")
    @classmethod
    def due_at_granularity_must_be_known(cls, value: str) -> str:
        if value not in DUE_AT_GRANULARITIES:
            raise ValueError("未知到期时间粒度")
        return value


class SalesCommitmentInternalUpdate(BaseModel):
    deal_journey_id: int | None = Field(None, description="业务旅程内部ID")
    title: str | None = Field(None, min_length=1, max_length=255, description="承诺标题")
    content: str | None = Field(None, min_length=1, description="承诺内容")
    commitment_type: str | None = Field(None, max_length=50, description="承诺类型")
    status: str | None = Field(None, description="承诺状态")
    confidence: float | None = Field(None, ge=0, le=1, description="抽取置信度")
    due_at: datetime | None = Field(None, description="承诺到期时间")
    due_at_text: str | None = Field(None, max_length=255, description="原始时间表达")
    due_at_granularity: str | None = Field(None, description="到期时间粒度")
    due_at_timezone: str | None = Field(None, max_length=64, description="到期时间业务时区")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in SALES_COMMITMENT_STATUSES:
            raise ValueError("未知承诺状态")
        return value

    @field_validator("due_at_granularity")
    @classmethod
    def due_at_granularity_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in DUE_AT_GRANULARITIES:
            raise ValueError("未知到期时间粒度")
        return value


class SalesCommitmentResponse(_PublicIdResponse):
    team_id: int = Field(..., description="团队ID")
    customer_id: str | None = Field(None, description="客户对外ID")
    customer_public_id: str | None = Field(None, description="客户对外ID")
    owner_id: str = Field(..., description="承诺归属人系统用户ID")
    creator_id: str = Field(..., description="承诺创建人系统用户ID")
    title: str = Field(..., description="承诺标题")
    content: str = Field(..., description="承诺内容")
    commitment_type: str = Field(..., description="承诺类型")
    status: str = Field(..., description="承诺状态")
    confidence: float = Field(..., description="抽取置信度")
    source_type: str = Field(..., description="来源类型")
    source_public_id: str | None = Field(None, description="来源对象对外ID")
    due_at: datetime | None = Field(None, description="承诺到期时间")
    due_at_text: str | None = Field(None, description="原始时间表达")
    due_at_granularity: str = Field(..., description="到期时间粒度")
    due_at_timezone: str = Field(..., description="到期时间业务时区")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")
    commitment_hash: str = Field(..., description="承诺幂等哈希")
    created_time: datetime = Field(..., description="创建时间")
    updated_time: datetime = Field(..., description="更新时间")


class FollowUpTaskInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    customer_id: int | None = Field(None, description="客户内部ID")
    commitment_id: int | None = Field(None, description="关联承诺内部ID")
    deal_journey_id: int | None = Field(None, description="业务旅程内部ID")
    task_kind: str = Field(FollowUpTaskKind.FOLLOW_UP, description="任务双轨类型")
    business_type: str = Field(FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP, description="中性业务类型")
    linked_entity_type: str | None = Field(None, description="关联单据类型")
    linked_entity_id: int | None = Field(None, description="关联单据内部ID")
    linked_entity_public_id: str | None = Field(None, max_length=64, description="关联单据对外ID")
    linked_entity_number: str | None = Field(None, max_length=64, description="关联单据编号快照")
    linked_entity_title: str | None = Field(None, max_length=255, description="关联单据名称快照")
    assigned_notified_at: datetime | None = Field(None, description="新派发飞书通知已入队时间")
    overdue_reminded_at: datetime | None = Field(None, description="本轮截止时间逾期飞书提醒时间")
    reminder_suppressed_reason: str | None = Field(None, max_length=40, description="自动停催原因")
    owner_id: str = Field(..., description="任务归属人系统用户ID")
    creator_id: str = Field(..., description="任务创建人系统用户ID")
    title: str = Field(..., min_length=1, max_length=255, description="任务标题")
    description: str | None = Field(None, description="任务描述")
    status: str = Field(FollowUpTaskStatus.OPEN, description="任务状态")
    due_at: datetime = Field(..., description="任务到期时间")
    due_at_text: str | None = Field(None, max_length=255, description="原始时间表达")
    due_at_granularity: str = Field(DueAtGranularity.DATETIME, description="到期时间粒度")
    due_at_timezone: str = Field("Asia/Shanghai", max_length=64, description="到期时间业务时区")
    source_type: str = Field(..., description="来源类型")
    source_key: str | None = Field(None, min_length=1, max_length=128, description="幂等来源键")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_discussion_id: int | None = Field(None, description="来源内部讨论内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    confidence: float = Field(1.0, ge=0, le=1, description="抽取置信度")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")
    task_hash: str = Field(..., min_length=1, max_length=64, description="任务幂等哈希")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_STATUSES:
            raise ValueError("未知任务状态")
        return value

    @field_validator("source_type")
    @classmethod
    def source_type_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_SOURCE_TYPES:
            raise ValueError("未知来源类型")
        return value

    @field_validator("due_at_granularity")
    @classmethod
    def due_at_granularity_must_be_known(cls, value: str) -> str:
        if value not in DUE_AT_GRANULARITIES:
            raise ValueError("未知到期时间粒度")
        return value


class FollowUpTaskInternalUpdate(BaseModel):
    commitment_id: int | None = Field(None, description="关联承诺内部ID")
    business_type: str | None = Field(None, max_length=32, description="中性业务类型")
    deal_journey_id: int | None = Field(None, description="业务旅程内部ID")
    owner_id: str | None = Field(None, description="任务归属人系统用户ID")
    linked_entity_number: str | None = Field(None, max_length=64, description="关联单据编号快照")
    linked_entity_title: str | None = Field(None, max_length=255, description="关联单据名称快照")
    assigned_notified_at: datetime | None = Field(None, description="新派发飞书通知已入队时间")
    overdue_reminded_at: datetime | None = Field(None, description="本轮截止时间逾期飞书提醒时间")
    reminder_suppressed_reason: str | None = Field(None, max_length=40, description="自动停催原因")
    title: str | None = Field(None, min_length=1, max_length=255, description="任务标题")
    description: str | None = Field(None, description="任务描述")
    status: str | None = Field(None, description="任务状态")
    due_at: datetime | None = Field(None, description="任务到期时间")
    due_at_text: str | None = Field(None, max_length=255, description="原始时间表达")
    due_at_granularity: str | None = Field(None, description="到期时间粒度")
    due_at_timezone: str | None = Field(None, max_length=64, description="到期时间业务时区")
    confidence: float | None = Field(None, ge=0, le=1, description="抽取置信度")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")
    completed_at: datetime | None = Field(None, description="完成时间")
    completion_mode: str | None = Field(None, max_length=24, description="完成沉淀路径")
    completion_note: str | None = Field(None, description="仅标记完成时的一句话备注")
    completed_by: str | None = Field(None, max_length=100, description="完成操作人")
    completed_activity_id: int | None = Field(None, description="完成并记跟进生成的客户活动ID")
    cancelled_at: datetime | None = Field(None, description="取消时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in FOLLOW_UP_TASK_STATUSES:
            raise ValueError("未知任务状态")
        return value

    @field_validator("due_at_granularity")
    @classmethod
    def due_at_granularity_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in DUE_AT_GRANULARITIES:
            raise ValueError("未知到期时间粒度")
        return value


class FollowUpTaskResponse(_PublicIdResponse):
    team_id: int = Field(..., description="团队ID")
    customer_id: str | None = Field(None, description="客户对外ID")
    customer_public_id: str | None = Field(None, description="客户对外ID")
    commitment_id: str | None = Field(None, description="关联承诺对外ID")
    commitment_public_id: str | None = Field(None, description="关联承诺对外ID")
    owner_id: str = Field(..., description="任务归属人系统用户ID")
    creator_id: str = Field(..., description="任务创建人系统用户ID")
    title: str = Field(..., description="任务标题")
    description: str | None = Field(None, description="任务描述")
    status: str = Field(..., description="任务状态")
    due_at: datetime = Field(..., description="任务到期时间")
    due_at_text: str | None = Field(None, description="原始时间表达")
    due_at_granularity: str = Field(..., description="到期时间粒度")
    due_at_timezone: str = Field(..., description="到期时间业务时区")
    source_type: str = Field(..., description="来源类型")
    source_public_id: str | None = Field(None, description="来源对象对外ID")
    confidence: float = Field(..., description="抽取置信度")
    evidence_json: dict[str, Any] | None = Field(None, description="抽取证据和上下文")
    task_hash: str = Field(..., description="任务幂等哈希")
    completed_at: datetime | None = Field(None, description="完成时间")
    cancelled_at: datetime | None = Field(None, description="取消时间")
    created_time: datetime = Field(..., description="创建时间")
    updated_time: datetime = Field(..., description="更新时间")


class FollowUpTaskEventInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    task_id: int = Field(..., description="任务内部ID")
    event_type: str = Field(..., description="事件类型")
    actor_id: str | None = Field(None, description="触发人系统用户ID")
    source_type: str | None = Field(None, description="来源类型")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    previous_status: str | None = Field(None, description="变更前状态")
    new_status: str | None = Field(None, description="变更后状态")
    payload_json: dict[str, Any] | None = Field(None, description="事件载荷")

    @field_validator("event_type")
    @classmethod
    def event_type_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_EVENT_TYPES:
            raise ValueError("未知任务事件类型")
        return value


class FollowUpTaskEventResponse(BaseModel):
    id: str = Field(..., description="任务事件对外ID")
    public_id: str = Field(..., description="任务事件对外ID")
    team_id: int = Field(..., description="团队ID")
    task_id: str | None = Field(None, description="任务对外ID")
    task_public_id: str | None = Field(None, description="任务对外ID")
    event_type: str = Field(..., description="事件类型")
    actor_id: str | None = Field(None, description="触发人系统用户ID")
    source_type: str | None = Field(None, description="来源类型")
    source_public_id: str | None = Field(None, description="来源对象对外ID")
    previous_status: str | None = Field(None, description="变更前状态")
    new_status: str | None = Field(None, description="变更后状态")
    payload_json: dict[str, Any] | None = Field(None, description="事件载荷")
    created_time: datetime = Field(..., description="创建时间")

    @classmethod
    def from_model(
        cls,
        db_obj: object,
        *,
        task_public_id: str | None = None,
        source_public_id: str | None = None,
    ) -> Self:
        data = {
            column.name: getattr(db_obj, column.name)
            for column in db_obj.__table__.columns
            if column.name not in {"id", "task_id", "source_activity_id"}
        }
        data["id"] = db_obj.public_id
        public_task_id = task_public_id or None
        data["task_id"] = public_task_id
        data["task_public_id"] = public_task_id
        if source_public_id is not None:
            data["source_public_id"] = source_public_id
        return cls.model_validate(data)


class FollowUpTaskTransitionPolicyDecisionLogInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    owner_id: str | None = Field(None, max_length=100, description="任务归属人系统用户ID")
    actor_id: str | None = Field(None, max_length=100, description="触发人系统用户ID")
    task_id: int | None = Field(None, description="跟进任务内部ID")
    source_type: str | None = Field(None, max_length=50, description="来源类型")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    action: str | None = Field(None, max_length=30, description="计划迁移动作")
    allowed: bool = Field(..., description="是否允许自动执行")
    reason: str = Field(..., min_length=1, max_length=80, description="策略决策原因")
    enabled: bool = Field(..., description="团队自动迁移开关是否开启")
    owner_allowlist_configured: bool = Field(False, description="是否配置归属人白名单")
    allowed_actions_json: list[str] | None = Field(None, description="命中的动作白名单快照")
    config_errors_json: list[str] | None = Field(None, description="配置错误快照")
    policy_result_json: dict[str, Any] | None = Field(None, description="完整策略决策快照")
    context_json: dict[str, Any] | None = Field(None, description="决策上下文快照")

    @field_validator("source_type")
    @classmethod
    def source_type_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in FOLLOW_UP_TASK_SOURCE_TYPES:
            raise ValueError("未知来源类型")
        return value


class FollowUpTaskReconciliationRunInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    customer_id: int | None = Field(None, description="客户内部ID")
    owner_id: str | None = Field(None, max_length=100, description="活动/任务归属人系统用户ID")
    actor_id: str | None = Field(None, max_length=100, description="触发人系统用户ID")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    status: str = Field(..., description="运行状态")
    skip_reason: str | None = Field(None, max_length=80, description="跳过原因")
    include_cross_owner: bool = Field(False, description="是否纳入跨owner候选")
    lookback_days: int = Field(90, ge=0, description="候选回看天数")
    lookahead_days: int = Field(30, ge=0, description="候选前看天数")
    limit: int = Field(20, ge=1, description="候选数量上限")
    candidate_count: int = Field(0, ge=0, description="候选任务数量")
    candidate_public_ids_json: list[str] | None = Field(None, description="候选任务对外ID快照")
    filters_json: dict[str, Any] | None = Field(None, description="候选过滤条件快照")
    usage_policy_json: dict[str, Any] | None = Field(None, description="使用策略快照")
    error_message: str | None = Field(None, description="错误摘要")
    duration_ms: int | None = Field(None, ge=0, description="耗时毫秒")
    anchor_at: datetime | None = Field(None, description="候选窗口锚点时间")
    started_at: datetime | None = Field(None, description="开始时间")
    finished_at: datetime | None = Field(None, description="结束时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_RECONCILIATION_RUN_STATUSES:
            raise ValueError("未知reconciliation运行状态")
        return value


class FollowUpTaskLLMMatcherRunInternalCreate(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    team_id: int = Field(..., description="团队ID")
    owner_id: str | None = Field(None, max_length=100, description="活动/任务归属人系统用户ID")
    actor_id: str | None = Field(None, max_length=100, description="触发人系统用户ID")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    reconciliation_run_public_id: str | None = Field(None, max_length=64, description="reconciliation运行对外ID")
    status: str = Field(..., description="运行状态")
    source: str = Field(..., min_length=1, max_length=80, description="匹配结果来源")
    candidate_public_ids_json: list[str] | None = Field(None, description="候选任务对外ID快照")
    task_decisions_json: list[dict[str, Any]] | None = Field(None, description="逐任务语义决策快照")
    empty_outcome_json: dict[str, Any] | None = Field(None, description="无候选任务时的明确结果")
    referenced_source_public_ids_json: list[str] | None = Field(None, description="引用来源对外ID")
    evaluation_failures_json: list[str] | None = Field(None, description="安全评测失败项")
    model_name: str | None = Field(None, max_length=120, description="LLM模型名")
    structured_output_strategy: str | None = Field(None, max_length=40, description="结构化输出策略")
    schema_error_type: str | None = Field(None, max_length=80, description="结构化输出错误类型")
    schema_error_message: str | None = Field(None, description="结构化输出错误摘要")
    duration_ms: int | None = Field(None, ge=0, description="耗时毫秒")
    started_at: datetime | None = Field(None, description="开始时间")
    finished_at: datetime | None = Field(None, description="结束时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_LLM_MATCHER_RUN_STATUSES:
            raise ValueError("未知LLM匹配运行状态")
        return value


class FollowUpTaskReconciliationEvaluationRunInternalCreate(BaseModel):
    team_id: int | None = Field(None, description="团队ID；系统级评测可为空")  # noqa: RUF001
    suite_name: str = Field(..., min_length=1, max_length=120, description="评测套件名称")
    fixture_path: str | None = Field(None, max_length=500, description="评测样本路径")
    fixture_hash: str | None = Field(None, max_length=64, description="评测样本内容hash")
    status: str = Field(..., description="运行状态")
    ok: bool = Field(..., description="质量门禁是否通过")
    total_cases: int = Field(0, ge=0, description="样本总数")
    passed_cases: int = Field(0, ge=0, description="通过样本数")
    failed_cases: int = Field(0, ge=0, description="失败样本数")
    false_close_count: int = Field(0, ge=0, description="误关闭样本数")
    false_close_rate: float = Field(0.0, ge=0, le=1, description="误关闭率")
    false_postpone_count: int = Field(0, ge=0, description="误延期样本数")
    false_postpone_rate: float = Field(0.0, ge=0, le=1, description="误延期率")
    missed_confirmation_count: int = Field(0, ge=0, description="该追问未追问样本数")
    missed_confirmation_rate: float = Field(0.0, ge=0, le=1, description="该追问未追问率")
    over_confirmation_count: int = Field(0, ge=0, description="过度追问样本数")
    over_confirmation_rate: float = Field(0.0, ge=0, le=1, description="过度追问率")
    metrics_json: dict[str, Any] | None = Field(None, description="完整指标快照")
    failure_cases_json: list[dict[str, Any]] | None = Field(None, description="失败样本摘要")
    case_results_json: list[dict[str, Any]] | None = Field(None, description="全部样本结果快照")
    thresholds_json: dict[str, Any] | None = Field(None, description="质量门禁阈值快照")
    error_message: str | None = Field(None, description="运行错误摘要")
    duration_ms: int | None = Field(None, ge=0, description="耗时毫秒")
    started_at: datetime | None = Field(None, description="开始时间")
    finished_at: datetime | None = Field(None, description="结束时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_RECONCILIATION_EVALUATION_RUN_STATUSES:
            raise ValueError("未知reconciliation评测运行状态")
        return value


class FollowUpTaskProjectionRunInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    trigger_type: str = Field(..., description="投影触发类型")
    source_type: str = Field(..., description="来源类型")
    source_key: str | None = Field(None, min_length=1, max_length=128, description="幂等来源键")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    actor_id: str | None = Field(None, description="触发人系统用户ID")
    input_snapshot_hash: str | None = Field(None, max_length=64, description="输入快照哈希")
    attempt_count: int = Field(1, ge=1, description="尝试次数")

    @field_validator("trigger_type")
    @classmethod
    def trigger_type_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_PROJECTION_TRIGGERS:
            raise ValueError("未知投影触发类型")
        return value

    @field_validator("source_type")
    @classmethod
    def source_type_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_SOURCE_TYPES:
            raise ValueError("未知来源类型")
        return value


class FollowUpTaskProjectionRunInternalUpdate(BaseModel):
    status: str | None = Field(None, description="投影状态")
    skip_reason: str | None = Field(None, max_length=80, description="跳过原因")
    projection_hash: str | None = Field(None, max_length=64, description="投影结果哈希")
    task_count: int | None = Field(None, ge=0, description="涉及任务数量")
    commitment_count: int | None = Field(None, ge=0, description="涉及承诺数量")
    created_task_ids_json: list[int] | None = Field(None, description="新建任务内部ID列表")
    updated_task_ids_json: list[int] | None = Field(None, description="更新任务内部ID列表")
    cancelled_task_ids_json: list[int] | None = Field(None, description="取消任务内部ID列表")
    created_commitment_ids_json: list[int] | None = Field(None, description="新建承诺内部ID列表")
    updated_commitment_ids_json: list[int] | None = Field(None, description="更新承诺内部ID列表")
    error_message: str | None = Field(None, description="错误摘要")
    duration_ms: int | None = Field(None, ge=0, description="耗时毫秒")
    finished_at: datetime | None = Field(None, description="结束时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in FOLLOW_UP_TASK_PROJECTION_STATUSES:
            raise ValueError("未知投影状态")
        return value


class FollowUpTaskProjectionRunResponse(_PublicIdResponse):
    team_id: int = Field(..., description="团队ID")
    trigger_type: str = Field(..., description="投影触发类型")
    status: str = Field(..., description="投影状态")
    source_type: str = Field(..., description="来源类型")
    source_public_id: str | None = Field(None, description="来源对象对外ID")
    actor_id: str | None = Field(None, description="触发人系统用户ID")
    skip_reason: str | None = Field(None, description="跳过原因")
    input_snapshot_hash: str | None = Field(None, description="输入快照哈希")
    projection_hash: str | None = Field(None, description="投影结果哈希")
    task_count: int = Field(..., description="涉及任务数量")
    commitment_count: int = Field(..., description="涉及承诺数量")
    created_task_ids: list[str] | None = Field(None, description="新建任务对外ID列表")
    updated_task_ids: list[str] | None = Field(None, description="更新任务对外ID列表")
    cancelled_task_ids: list[str] | None = Field(None, description="取消任务对外ID列表")
    created_commitment_ids: list[str] | None = Field(None, description="新建承诺对外ID列表")
    updated_commitment_ids: list[str] | None = Field(None, description="更新承诺对外ID列表")
    error_message: str | None = Field(None, description="错误摘要")
    attempt_count: int = Field(..., description="尝试次数")
    duration_ms: int | None = Field(None, description="耗时毫秒")
    started_at: datetime = Field(..., description="开始时间")
    finished_at: datetime | None = Field(None, description="结束时间")
    created_time: datetime = Field(..., description="创建时间")
    updated_time: datetime = Field(..., description="更新时间")

    @classmethod
    def from_model(
        cls,
        db_obj: object,
        *,
        created_task_public_ids: list[str] | None = None,
        updated_task_public_ids: list[str] | None = None,
        cancelled_task_public_ids: list[str] | None = None,
        created_commitment_public_ids: list[str] | None = None,
        updated_commitment_public_ids: list[str] | None = None,
    ) -> Self:
        data = {
            column.name: getattr(db_obj, column.name)
            for column in db_obj.__table__.columns
            if column.name
            not in {
                "id",
                "source_key",
                "source_activity_id",
                "created_task_ids_json",
                "updated_task_ids_json",
                "cancelled_task_ids_json",
                "created_commitment_ids_json",
                "updated_commitment_ids_json",
            }
        }
        data["id"] = db_obj.public_id
        data["created_task_ids"] = created_task_public_ids
        data["updated_task_ids"] = updated_task_public_ids
        data["cancelled_task_ids"] = cancelled_task_public_ids
        data["created_commitment_ids"] = created_commitment_public_ids
        data["updated_commitment_ids"] = updated_commitment_public_ids
        return cls.model_validate(data)


class FollowUpTaskConfirmationCaseInternalCreate(BaseModel):
    team_id: int = Field(..., description="团队ID")
    task_id: int = Field(..., description="跟进任务内部ID")
    customer_id: int = Field(..., description="客户内部ID")
    owner_id: str = Field(..., description="确认归属人系统用户ID")
    creator_id: str = Field(..., description="确认创建人系统用户ID")
    status: str = Field(FollowUpTaskConfirmationStatus.PENDING, description="确认状态")
    suggested_action: str = Field(..., max_length=30, description="建议处理动作")
    confirmation_hash: str = Field(..., min_length=1, max_length=64, description="确认Case幂等哈希")
    question_text: str = Field(..., min_length=1, description="确认问题")
    source_activity_id: int | None = Field(None, description="来源客户活动内部ID")
    source_activity_revision: int | None = Field(None, ge=1, description="来源客户活动修订号")
    source_public_id: str | None = Field(None, max_length=64, description="来源对象对外ID")
    source_plan_json: dict[str, Any] | None = Field(None, description="状态迁移计划快照")
    expires_at: datetime | None = Field(None, description="确认Case过期时间")
    last_prompted_at: datetime | None = Field(None, description="最近提醒时间")
    prompt_count: int = Field(0, ge=0, description="提醒次数")
    unresolved_reply_count: int = Field(0, ge=0, description="无法解析回复次数")
    last_unresolved_reply_text: str | None = Field(None, description="最近一次无法解析的用户回复")
    last_unresolved_reply_by_id: str | None = Field(None, description="最近一次无法解析回复人")
    last_unresolved_reply_at: datetime | None = Field(None, description="最近一次无法解析回复时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str) -> str:
        if value not in FOLLOW_UP_TASK_CONFIRMATION_STATUSES:
            raise ValueError("未知确认状态")
        return value


class FollowUpTaskConfirmationCaseInternalUpdate(BaseModel):
    status: str | None = Field(None, description="确认状态")
    question_text: str | None = Field(None, min_length=1, description="确认问题")
    source_activity_revision: int | None = Field(None, ge=1, description="来源客户活动修订号")
    expires_at: datetime | None = Field(None, description="确认Case过期时间")
    last_prompted_at: datetime | None = Field(None, description="最近提醒时间")
    prompt_count: int | None = Field(None, ge=0, description="提醒次数")
    unresolved_reply_count: int | None = Field(None, ge=0, description="无法解析回复次数")
    last_unresolved_reply_text: str | None = Field(None, description="最近一次无法解析的用户回复")
    last_unresolved_reply_by_id: str | None = Field(None, description="最近一次无法解析回复人")
    last_unresolved_reply_at: datetime | None = Field(None, description="最近一次无法解析回复时间")
    resolved_action: str | None = Field(None, description="用户确认后的处理动作")
    resolved_due_at: datetime | None = Field(None, description="用户确认后的延期时间")
    resolved_due_at_text: str | None = Field(None, max_length=255, description="用户确认后的原始时间表达")
    resolution_text: str | None = Field(None, description="用户原始回复")
    resolved_by_id: str | None = Field(None, description="确认处理人")
    resolved_at: datetime | None = Field(None, description="确认处理时间")
    expired_at: datetime | None = Field(None, description="确认Case实际过期时间")
    cancelled_at: datetime | None = Field(None, description="确认Case取消时间")
    cancelled_by_id: str | None = Field(None, description="确认Case取消人")
    cancelled_reason: str | None = Field(None, max_length=80, description="确认Case取消原因")
    application_status: str | None = Field(None, description="确认应用状态")
    application_skip_reason: str | None = Field(None, max_length=80, description="确认应用跳过原因")
    application_result_json: dict[str, Any] | None = Field(None, description="确认应用结果快照")
    applied_by_id: str | None = Field(None, description="确认应用执行人")
    applied_at: datetime | None = Field(None, description="确认应用时间")

    @field_validator("status")
    @classmethod
    def status_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in FOLLOW_UP_TASK_CONFIRMATION_STATUSES:
            raise ValueError("未知确认状态")
        return value

    @field_validator("resolved_action")
    @classmethod
    def resolved_action_must_be_known(cls, value: str | None) -> str | None:
        if value is not None and value not in FOLLOW_UP_TASK_CONFIRMATION_RESOLUTION_ACTIONS:
            raise ValueError("未知确认处理动作")
        return value


class FollowUpTaskConfirmationCaseResponse(_PublicIdResponse):
    team_id: int = Field(..., description="团队ID")
    task_id: str | None = Field(None, description="跟进任务对外ID")
    task_public_id: str | None = Field(None, description="跟进任务对外ID")
    customer_id: str | None = Field(None, description="客户对外ID")
    customer_public_id: str | None = Field(None, description="客户对外ID")
    owner_id: str = Field(..., description="确认归属人系统用户ID")
    creator_id: str = Field(..., description="确认创建人系统用户ID")
    status: str = Field(..., description="确认状态")
    suggested_action: str = Field(..., description="建议处理动作")
    confirmation_hash: str = Field(..., description="确认Case幂等哈希")
    question_text: str = Field(..., description="确认问题")
    source_activity_revision: int | None = Field(None, description="来源客户活动修订号")
    source_public_id: str | None = Field(None, description="来源对象对外ID")
    expires_at: datetime | None = Field(None, description="确认Case过期时间")
    last_prompted_at: datetime | None = Field(None, description="最近提醒时间")
    prompt_count: int = Field(..., description="提醒次数")
    unresolved_reply_count: int = Field(..., description="无法解析回复次数")
    last_unresolved_reply_text: str | None = Field(None, description="最近一次无法解析的用户回复")
    last_unresolved_reply_by_id: str | None = Field(None, description="最近一次无法解析回复人")
    last_unresolved_reply_at: datetime | None = Field(None, description="最近一次无法解析回复时间")
    resolved_action: str | None = Field(None, description="用户确认后的处理动作")
    resolved_due_at: datetime | None = Field(None, description="用户确认后的延期时间")
    resolved_due_at_text: str | None = Field(None, description="用户确认后的原始时间表达")
    resolution_text: str | None = Field(None, description="用户原始回复")
    resolved_by_id: str | None = Field(None, description="确认处理人")
    resolved_at: datetime | None = Field(None, description="确认处理时间")
    expired_at: datetime | None = Field(None, description="确认Case实际过期时间")
    cancelled_at: datetime | None = Field(None, description="确认Case取消时间")
    cancelled_by_id: str | None = Field(None, description="确认Case取消人")
    cancelled_reason: str | None = Field(None, description="确认Case取消原因")
    application_status: str | None = Field(None, description="确认应用状态")
    application_skip_reason: str | None = Field(None, description="确认应用跳过原因")
    applied_by_id: str | None = Field(None, description="确认应用执行人")
    applied_at: datetime | None = Field(None, description="确认应用时间")
    created_time: datetime = Field(..., description="创建时间")
    updated_time: datetime = Field(..., description="更新时间")

    @classmethod
    def from_model(
        cls,
        db_obj: object,
        *,
        task_public_id: str | None = None,
        customer_public_id: str | None = None,
    ) -> Self:
        data = {
            column.name: getattr(db_obj, column.name)
            for column in db_obj.__table__.columns
            if column.name
            not in {
                "id",
                "task_id",
                "customer_id",
                "source_activity_id",
                "source_plan_json",
                "application_result_json",
            }
        }
        data["id"] = db_obj.public_id
        data["task_id"] = task_public_id
        data["task_public_id"] = task_public_id
        data["customer_id"] = customer_public_id
        data["customer_public_id"] = customer_public_id
        return cls.model_validate(data)


class FollowUpTaskQueryCustomerResponse(BaseModel):
    id: str
    public_id: str
    name: str
    account_name: str
    product_name: str | None = None


class FollowUpTaskQueryUserResponse(BaseModel):
    id: str
    name: str
    avatar_url: str | None = None


class FollowUpTaskPendingConfirmationResponse(BaseModel):
    public_id: str
    question_text: str
    suggested_action: str
    created_time: datetime | None = None


class FollowUpTaskLinkedEntityResponse(BaseModel):
    entity_type: str
    entity_type_label: str
    entity_id: str | None = None
    public_id: str | None = None
    customer_public_id: str | None = None
    customer_name: str | None = None
    number: str | None = None
    title: str | None = None
    display_label: str
    can_view: bool = False
    link_mode: str = "masked_todo"
    entity_deleted: bool = False
    entity_status_warning: str | None = None


class CollaborationTodoCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="待办内容")
    description: str | None = Field(None, max_length=2000, description="补充说明")
    due_at: datetime = Field(..., description="截止时间(必填)")
    assignee_id: str = Field(..., min_length=1, max_length=100, description="执行人用户ID")
    linked_entity_type: str = Field(..., description="关联单据类型")
    linked_entity_id: str | int = Field(..., description="关联单据ID(对外ID或数字ID)")
    business_type: str = Field(
        default=FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP,
        description="中性业务类型",
    )
    source_activity_id: int | None = Field(None, description="来源客户活动ID(转待办)")
    source_discussion_public_id: str | None = Field(None, max_length=64, description="来源内部讨论ID(转待办)")
    grant_collaborator: bool = Field(default=False, description="派发时同步加执行人为客户协作成员(FOLLOW_UP)")
    member_role: str | None = Field(None, max_length=20, description="协作成员角色")

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("待办内容不能为空")
        return cleaned

    @field_validator("linked_entity_type")
    @classmethod
    def linked_entity_type_must_be_known(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in FOLLOW_UP_TASK_LINKED_ENTITY_TYPES:
            raise ValueError("不支持的关联单据类型")
        return normalized

    @field_validator("business_type")
    @classmethod
    def business_type_must_be_known(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in FOLLOW_UP_TASK_BUSINESS_TYPES:
            raise ValueError("不支持的待办业务类型")
        return normalized


class CollaborationTodoUpdateRequest(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255, description="待办内容")
    description: str | None = Field(None, max_length=2000, description="补充说明")
    due_at: datetime | None = Field(None, description="截止时间")
    assignee_id: str | None = Field(None, min_length=1, max_length=100, description="执行人用户ID")
    business_type: str | None = Field(None, description="中性业务类型")
    grant_collaborator: bool = Field(default=False, description="改派时同步加执行人为客户协作成员(FOLLOW_UP)")
    member_role: str | None = Field(None, max_length=20, description="协作成员角色")

    @field_validator("title")
    @classmethod
    def title_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("待办内容不能为空")
        return cleaned

    @field_validator("business_type")
    @classmethod
    def business_type_must_be_known(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if normalized not in FOLLOW_UP_TASK_BUSINESS_TYPES:
            raise ValueError("不支持的待办业务类型")
        return normalized


class TodoCompleteNextTodoRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255, description="下一步待办内容")
    business_type: str = Field(default=FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP, description="中性业务类型")
    assignee_id: str | None = Field(None, max_length=100, description="下一步待办执行人(可指派任意同事实现链式接力)")
    due_at: datetime = Field(..., description="下一步待办截止时间")
    grant_collaborator: bool = Field(default=False, description="同步加执行人为客户协作成员(FOLLOW_UP)")
    member_role: str | None = Field(None, max_length=20, description="协作成员角色")

    @field_validator("business_type")
    @classmethod
    def next_business_type_must_be_known(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in FOLLOW_UP_TASK_BUSINESS_TYPES:
            raise ValueError("不支持的待办业务类型")
        return normalized


class TodoCompleteRequest(BaseModel):
    mode: Literal["activity", "internal_note"] = Field(
        ..., description="完成沉淀路径: activity=完成并记跟进, internal_note=仅标记完成"
    )
    activity_kind: str = Field(default="PHONE_FOLLOW_UP", description="正式跟进活动分类")
    source_content: str | None = Field(None, description="对外跟进内容(mode=activity时必填)")
    occurred_at: datetime | None = Field(None, description="跟进发生时间")
    deal_journey_public_id: str | None = Field(None, description="关联业务旅程对外ID")
    deal_journey_binding_mode: Literal["auto", "explicit", "customer_only"] = Field(
        default="auto", description="旅程绑定模式"
    )
    mentioned_user_ids: list[int] = Field(default_factory=list, description="正文中内联 @ 同事ID列表")
    grant_collaborator_user_ids: list[int] = Field(default_factory=list, description="一键加协作成员ID列表")
    next_todo: TodoCompleteNextTodoRequest | None = Field(None, description="下一步待办(可选链式接力)")
    completion_note: str | None = Field(None, max_length=2000, description="仅标记完成时的一句话备注(选填)")


class TodoCompleteResponse(BaseModel):
    task: FollowUpTaskDetailResponse
    activity_id: int | None = None
    next_todo_public_id: str | None = None
    granted_collaborator_user_ids: list[int] = Field(default_factory=list)


class TodoUrgentSummaryResponse(BaseModel):
    urgent_count: int = 0
    pending_confirmation_count: int = 0
    overdue_count: int = 0
    due_today_count: int = 0
    unhandled_mention_count: int = 0
    open_total: int = 0
    open_follow_up_count: int = 0
    open_collaboration_count: int = 0
    assigned_by_me_open_count: int = 0


class TodoAssigneeCandidateItem(BaseModel):
    id: str
    name: str
    avatar_url: str | None = None
    role_names: list[str] = Field(default_factory=list)
    primary_role_name: str | None = None
    can_view_entity: bool
    is_owner: bool = False
    is_customer_collaborator: bool = False
    is_recommended: bool = False
    can_grant_collaborator: bool = False
    recommended_member_role: str | None = None
    recommendation_reason: str | None = None
    access_tag: str | None = None


class TodoAssigneeCandidatesResponse(BaseModel):
    entity_type: str
    entity_type_label: str
    entity_label: str
    can_manage_customer_members: bool = False
    recommended: list[TodoAssigneeCandidateItem] = Field(default_factory=list)
    others: list[TodoAssigneeCandidateItem] = Field(default_factory=list)
    authorized: list[TodoAssigneeCandidateItem] = Field(default_factory=list)
    masked: list[TodoAssigneeCandidateItem] = Field(default_factory=list)
class FollowUpTaskQueryItemResponse(BaseModel):
    id: str
    public_id: str
    customer: FollowUpTaskQueryCustomerResponse | None = None
    owner_id: str
    owner_info: FollowUpTaskQueryUserResponse | None = None
    creator_id: str
    creator_info: FollowUpTaskQueryUserResponse | None = None
    title: str
    description: str | None = None
    status: str
    due_at: datetime | None = None
    due_at_text: str | None = None
    due_at_granularity: str | None = None
    due_at_timezone: str | None = None
    overdue_days: int = 0
    source_type: str | None = None
    source_public_id: str | None = None
    confidence: float | None = None
    completed_at: datetime | None = None
    cancelled_at: datetime | None = None
    created_time: datetime | None = None
    updated_time: datetime | None = None
    semantic_evidence: list[dict[str, Any]] = Field(default_factory=list)
    task_kind: str = FollowUpTaskKind.FOLLOW_UP
    source_label: str | None = None
    linked_entity: FollowUpTaskLinkedEntityResponse | None = None
    can_operate: bool = False
    reminder_suppressed_reason: str | None = None
    overdue_reminded_at: datetime | None = None
    pending_confirmations: list[FollowUpTaskPendingConfirmationResponse] = Field(default_factory=list)
    business_type: str = FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP
    business_type_label: str = "客户跟进"
    is_external_business_type: bool = True
    can_create_activity_on_customer: bool = False
    source_discussion_public_id: str | None = None
    completion_mode: str | None = None
    completion_note: str | None = None
    completed_by: str | None = None
    completed_activity_id: int | None = None


class FollowUpTaskSourceActivityResponse(BaseModel):
    customer: FollowUpTaskQueryCustomerResponse | None = None
    activity_kind: str | None = None
    title: str | None = None
    summary: str | None = None
    next_action: str | None = None
    next_follow_time: datetime | None = None
    occurred_at: datetime | None = None
    owner_id: str | None = None
    owner_info: FollowUpTaskQueryUserResponse | None = None


class FollowUpTaskDetailResponse(FollowUpTaskQueryItemResponse):
    source_activity: FollowUpTaskSourceActivityResponse | None = None


class FollowUpTaskQueryFiltersResponse(BaseModel):
    status: str
    due_window: str | None = None
    customer_id: str | None = None
    owner_scope: str
    retrieval_mode: str
    query_text: str | None = None
    query_text_ignored_reason: str | None = None
    task_kind: str = "all"
    linked_entity_type: str | None = None
    linked_entity_id: str | None = None
    journey_chain_id: str | None = None
    business_type: str | None = None


class FollowUpTaskCustomerSummaryResponse(BaseModel):
    customer: FollowUpTaskQueryCustomerResponse
    open_task_count: int = 0
    overdue_task_count: int = 0
    nearest_due_at: datetime | None = None


class FollowUpTaskQueryUsagePolicyResponse(BaseModel):
    task_state_source: str
    semantic_evidence_source: str
    rule: str


class FollowUpTaskListResponse(BaseModel):
    items: list[FollowUpTaskQueryItemResponse]
    total: int
    overdue_count: int | None = None
    due_today_count: int | None = None
    filters: FollowUpTaskQueryFiltersResponse
    customer_summary: list[FollowUpTaskCustomerSummaryResponse] = Field(default_factory=list)
    semantic_retrieval: dict[str, Any]
    usage_policy: FollowUpTaskQueryUsagePolicyResponse


class FollowUpTaskDisplayPolicyResponse(BaseModel):
    surface: str
    mode: str
    task_state_source: str
    id_policy: str


class FollowUpTaskCustomerArrangementResponse(FollowUpTaskListResponse):
    display_policy: FollowUpTaskDisplayPolicyResponse


class FollowUpTaskConfirmationResolveRequest(BaseModel):
    reply_text: str = Field(..., min_length=1, max_length=500, description="用户对确认问题的回复")


class FollowUpTaskConfirmationCustomerResponse(BaseModel):
    id: str = Field(..., description="客户对外ID")
    public_id: str = Field(..., description="客户对外ID")
    name: str = Field(..., description="客户名称")
    account_name: str = Field(..., description="客户名称")


class FollowUpTaskConfirmationTaskResponse(BaseModel):
    id: str = Field(..., description="跟进任务对外ID")
    public_id: str = Field(..., description="跟进任务对外ID")
    title: str = Field(..., description="跟进任务标题")
    description: str | None = Field(None, description="跟进任务说明")
    status: str = Field(..., description="跟进任务状态")
    due_at: datetime | None = Field(None, description="任务到期时间")
    due_at_text: str | None = Field(None, description="任务原始时间表达")
    source_type: str | None = Field(None, description="任务来源类型")
    source_public_id: str | None = Field(None, description="任务来源对象对外ID")


class FollowUpTaskConfirmationCaseItemResponse(BaseModel):
    id: str = Field(..., description="确认Case对外ID")
    public_id: str = Field(..., description="确认Case对外ID")
    status: str = Field(..., description="确认状态")
    question_text: str = Field(..., description="确认问题")
    suggested_action: str = Field(..., description="建议动作")
    owner_id: str = Field(..., description="归属人ID")
    creator_id: str = Field(..., description="创建人ID")
    customer: FollowUpTaskConfirmationCustomerResponse | None = None
    task: FollowUpTaskConfirmationTaskResponse | None = None
    expires_at: datetime | None = None
    prompt_count: int = 0
    last_prompted_at: datetime | None = None
    unresolved_reply_count: int = 0
    last_unresolved_reply_text: str | None = None
    last_unresolved_reply_at: datetime | None = None
    resolved_action: str | None = None
    resolved_due_at: datetime | None = None
    resolved_due_at_text: str | None = None
    expired_at: datetime | None = None
    application_status: str | None = None
    application_skip_reason: str | None = None
    applied_at: datetime | None = None
    created_time: datetime | None = None


class FollowUpTaskConfirmationCaseFiltersResponse(BaseModel):
    status: str
    owner_scope: str


class FollowUpTaskConfirmationUsagePolicyResponse(BaseModel):
    case_state_source: str | None = None
    task_state_source: str | None = None
    mutation_gate: str | None = None
    rule: str


class FollowUpTaskConfirmationCaseListResponse(BaseModel):
    items: list[FollowUpTaskConfirmationCaseItemResponse]
    total: int
    skip: int
    limit: int
    filters: FollowUpTaskConfirmationCaseFiltersResponse
    usage_policy: FollowUpTaskConfirmationUsagePolicyResponse


class FollowUpTaskConfirmationPendingCountResponse(BaseModel):
    count: int


class FollowUpTaskConfirmationDecisionResponse(BaseModel):
    action: str
    confidence: float
    reason: str
    resolved: bool
    proposed_due_at: datetime | None = None
    proposed_due_at_text: str | None = None


class FollowUpTaskConfirmationExecutionResultResponse(BaseModel):
    status: str
    action: str
    task_public_id: str | None = None
    previous_status: str | None = None
    new_status: str | None = None
    skip_reason: str | None = None
    event_type: str | None = None
    payload_json: dict[str, Any] | None = None


class FollowUpTaskConfirmationApplicationResponse(BaseModel):
    status: str
    case_public_id: str | None = None
    task_public_id: str | None = None
    action: str | None = None
    skip_reason: str | None = None
    execution_results: list[FollowUpTaskConfirmationExecutionResultResponse] = Field(default_factory=list)


class FollowUpTaskConfirmationResolveResponse(BaseModel):
    case: FollowUpTaskConfirmationCaseItemResponse | None = None
    decision: FollowUpTaskConfirmationDecisionResponse
    application: FollowUpTaskConfirmationApplicationResponse
    assistant_follow_up_prompt: str | None = None
    usage_policy: FollowUpTaskConfirmationUsagePolicyResponse
