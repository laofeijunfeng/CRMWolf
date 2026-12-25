"""Team-level automation models: definitions, versions, event inbox, runs, steps and confirmations."""
# ruff: noqa: RUF001 -- Chinese column comments use native punctuation.

from __future__ import annotations

from datetime import datetime  # noqa: TC003
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

_BIGINT = BigInteger().with_variant(Integer(), "sqlite")
_LONG_TEXT = Text().with_variant(mysql.MEDIUMTEXT, "mysql")


class AutomationKind:
    AGENT = "agent"
    LINKAGE = "linkage"


class AutomationStatus:
    DRAFT = "draft"
    PUBLISHED = "published"
    PAUSED = "paused"

    ALL = frozenset({DRAFT, PUBLISHED, PAUSED})


class AutomationTriggerKind:
    SCHEDULE = "schedule"
    EVENT = "event"
    MANUAL = "manual"

    ALL = frozenset({SCHEDULE, EVENT, MANUAL})


class AutomationEventStatus:
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"

    TERMINAL = frozenset({PROCESSED, SKIPPED, FAILED})


class AutomationRunStatus:
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"

    TERMINAL = frozenset({COMPLETED, SKIPPED, FAILED})
    ACTIVE = frozenset({QUEUED, RUNNING})


class AutomationStepStatus:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    SKIPPED = "SKIPPED"
    WAITING_CONFIRMATION = "WAITING_CONFIRMATION"
    FAILED = "FAILED"


class AutomationConfirmationStatus:
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    FAILED = "FAILED"

    TERMINAL = frozenset({CONFIRMED, CANCELLED, EXPIRED, FAILED})


class Automation(Base):
    """Team-scoped automation definition; edits update draft_config_json until published."""

    __tablename__ = "crm_automations"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("aut"),
        comment="对外自动化ID",
    )
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="自动化名称")
    sentence: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="一句话规则描述")
    kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AutomationKind.AGENT, comment="类别：agent/linkage"
    )
    template_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="模板标识")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AutomationStatus.DRAFT, index=True, comment="状态"
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否启用")
    owner_id: Mapped[int] = mapped_column(
        _BIGINT, nullable=False, index=True, comment="自动化负责人用户ID（执行读取权限归属）"
    )
    created_by: Mapped[int] = mapped_column(_BIGINT, nullable=False, comment="创建人用户ID")
    updated_by: Mapped[int | None] = mapped_column(_BIGINT, nullable=True, comment="最后修改人用户ID")
    draft_config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, comment="当前草稿配置JSON")
    current_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, comment="当前已发布版本号（0表示未发布）"
    )
    draft_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="草稿乐观锁修订号")
    has_unpublished_changes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, comment="是否有未发布草稿修订"
    )
    last_run_id: Mapped[int | None] = mapped_column(
        _BIGINT, nullable=True, index=True, comment="最近一次非试运行ID（冗余优化列表查询）"
    )
    pause_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True, comment="暂停原因（如负责人离职或权限失效）"
    )
    legacy_rule_id: Mapped[int | None] = mapped_column(
        _BIGINT, nullable=True, index=True, comment="迁移来源旧提醒规则ID"
    )
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    __table_args__ = (
        Index("idx_crm_automations_team_status", "team_id", "status", "enabled"),
        Index("idx_crm_automations_team_updated", "team_id", "updated_time"),
        {"comment": "团队自动化定义表"},
    )


class AutomationVersion(Base):
    """Immutable published snapshot of an automation definition."""

    __tablename__ = "crm_automation_versions"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    automation_id: Mapped[int] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="自动化定义ID",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, comment="发布版本号（从1递增）")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="发布时名称快照")
    sentence: Mapped[str] = mapped_column(String(500), nullable=False, default="", comment="发布时一句话规则")
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, comment="不可变配置快照JSON")
    published_by: Mapped[int] = mapped_column(_BIGINT, nullable=False, comment="发布人用户ID")
    published_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="发布时间")

    __table_args__ = (
        UniqueConstraint("automation_id", "version", name="uq_automation_version_num"),
        Index("idx_crm_automation_versions_team_auto", "team_id", "automation_id", "version"),
        {"comment": "自动化不可变发布版本表"},
    )


class AutomationEvent(Base):
    """Durable event inbox and deduplication ledger for schedule, CRM events and manual triggers."""

    __tablename__ = "crm_automation_events"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("aev"),
        comment="对外事件ID",
    )
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    event_key: Mapped[str] = mapped_column(String(200), nullable=False, comment="团队内唯一幂等事件键")
    source_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="来源：schedule/event/manual/legacy_waterline"
    )
    event_type: Mapped[str] = mapped_column(String(80), nullable=False, index=True, comment="事件类型")
    automation_id: Mapped[int | None] = mapped_column(
        _BIGINT, nullable=True, index=True, comment="定向自动化ID（定时/手动/迁移水位）"
    )
    object_type: Mapped[str | None] = mapped_column(String(40), nullable=True, comment="触发对象类型")
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="触发对象内部ID或聚合键")
    object_public_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="触发对象对外ID")
    object_name: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="触发对象名称快照")
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, comment="事件载荷与上下文")
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=AutomationEventStatus.PENDING, index=True, comment="处理状态"
    )
    next_process_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="下次处理时间"
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="处理完成时间")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="处理错误摘要")
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, index=True, comment="创建时间"
    )

    __table_args__ = (
        UniqueConstraint("team_id", "event_key", name="uq_automation_event_team_key"),
        Index("idx_crm_automation_events_status_next", "status", "next_process_at"),
        {"comment": "自动化事件收件箱与去重表"},
    )


class AutomationRun(Base):
    """One execution instance of one automation version against one trigger event."""

    __tablename__ = "crm_automation_runs"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("run"),
        comment="对外运行ID",
    )
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    automation_id: Mapped[int] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="自动化定义ID",
    )
    version_id: Mapped[int | None] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automation_versions.id", ondelete="SET NULL"),
        nullable=True,
        comment="触发时冻结的版本快照ID（试运行可为空）",
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="运行版本号")
    event_id: Mapped[int | None] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automation_events.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="来源事件ID",
    )
    event_key: Mapped[str] = mapped_column(String(200), nullable=False, comment="去重事件键")
    trigger_source: Mapped[str] = mapped_column(
        String(30), nullable=False, comment="触发来源：schedule/event/manual/dry_run"
    )
    dry_run: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True, comment="是否试运行")
    object_type: Mapped[str | None] = mapped_column(String(40), nullable=True, comment="业务对象类型")
    object_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="业务对象ID")
    object_public_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="业务对象对外ID")
    object_name: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="业务对象名称")
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=AutomationRunStatus.QUEUED, index=True, comment="运行状态"
    )
    summary_text: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="列表展示摘要")
    notified_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="通知人数")
    pending_confirmations_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="待确认项数")
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="Agent工具调用步数")
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="输入token数")
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="输出token数")
    estimated_cost: Mapped[Decimal] = mapped_column(
        Numeric(10, 4), nullable=False, default=Decimal("0"), comment="估算成本（元）"
    )
    cost_is_estimated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, comment="成本是否为估算值")
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="总耗时（毫秒）")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="已尝试次数")
    next_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="可重试下次执行时间"
    )
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True, comment="执行租约令牌")
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True, comment="租约过期时间"
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="失败错误码")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="失败原因")
    error_retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="错误是否可重试")
    error_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True, comment="处理建议")
    config_snapshot_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="试运行或无版本快照时的配置副本"
    )
    context_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="运行级上下文（证据/链接/结论摘要）"
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="完成时间")
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, index=True, comment="创建时间"
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    __table_args__ = (
        UniqueConstraint("automation_id", "event_key", name="uq_automation_run_event_key"),
        Index("idx_crm_automation_runs_team_auto_time", "team_id", "automation_id", "created_time"),
        Index("idx_crm_automation_runs_recovery", "status", "next_attempt_at", "lease_expires_at"),
        Index("idx_crm_automation_runs_team_day", "team_id", "dry_run", "created_time"),
        {"comment": "自动化运行记录表"},
    )


class AutomationRunStep(Base):
    """Per-step execution record enabling deterministic replay and UI timeline rendering."""

    __tablename__ = "crm_automation_run_steps"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    run_id: Mapped[int] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属运行ID",
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, comment="步骤顺序（从0开始）")
    step_key: Mapped[str] = mapped_column(String(64), nullable=False, comment="步骤标识")
    step_kind: Mapped[str] = mapped_column(
        String(32), nullable=False, comment="类型：trigger/condition/fixed_notify/agent/notify/confirm"
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False, comment="步骤展示标题")
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=AutomationStepStatus.PENDING, comment="步骤状态"
    )
    input_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True, comment="步骤输入摘要")
    output_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="步骤输出（含工具摘要、结论、证据、草稿、通知回执）"
    )
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True, comment="步骤错误")
    elapsed_ms: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="步骤耗时（毫秒）")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="开始时间")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="完成时间")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")

    __table_args__ = (
        UniqueConstraint("run_id", "step_index", name="uq_automation_run_step_index"),
        Index("idx_crm_automation_run_steps_team_run", "team_id", "run_id", "step_index"),
        {"comment": "自动化运行步骤表"},
    )


class AutomationConfirmation(Base):
    """Human-in-the-loop write confirmation card produced by an automation run."""

    __tablename__ = "crm_automation_confirmations"

    id: Mapped[int] = mapped_column(_BIGINT, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("acf"),
        comment="对外确认卡ID",
    )
    team_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, index=True, comment="团队ID")
    automation_id: Mapped[int] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属自动化ID",
    )
    run_id: Mapped[int] = mapped_column(
        _BIGINT,
        ForeignKey("crm_automation_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属运行ID",
    )
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, comment="产生该确认卡的步骤序号")
    write_key: Mapped[str] = mapped_column(
        String(64), nullable=False, comment="写入动作键：customer_activity/follow_up_task/contact_supplement"
    )
    action_label: Mapped[str] = mapped_column(String(120), nullable=False, comment="动作展示名")
    target_type: Mapped[str] = mapped_column(String(40), nullable=False, comment="目标对象类型：customer/contact")
    target_id: Mapped[int] = mapped_column(_BIGINT, nullable=False, comment="目标对象内部ID")
    target_public_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="目标对象对外ID")
    target_name: Mapped[str] = mapped_column(String(255), nullable=False, comment="目标对象名称")
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=AutomationConfirmationStatus.PENDING,
        index=True,
        comment="状态：PENDING/CONFIRMED/CANCELLED/EXPIRED/FAILED",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="乐观锁版本号（修改草稿递增）")
    payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, comment="待写入字段载荷（可由确认人编辑）"
    )
    evidence_json: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True, comment="只读工具证据依据列表"
    )
    confirmer_tokens_json: Mapped[list[str] | None] = mapped_column(
        JSON, nullable=True, comment="配置的确认人规则token"
    )
    confirmer_user_ids_json: Mapped[list[int] | None] = mapped_column(
        JSON, nullable=True, comment="解析后的确认人用户ID列表"
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True, comment="过期时间（默认7天）")
    confirmed_by: Mapped[int | None] = mapped_column(_BIGINT, nullable=True, comment="实际确认/取消操作人用户ID")
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="确认/取消时间")
    receipt_json: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True, comment="写入回执（含创建/更新对象ID与摘要）"
    )
    error_message: Mapped[str | None] = mapped_column(_LONG_TEXT, nullable=True, comment="失败原因")
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, index=True, comment="创建时间"
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    __table_args__ = (
        UniqueConstraint("run_id", "step_index", "write_key", name="uq_automation_confirm_run_step_key"),
        Index("idx_crm_automation_confirmations_team_status", "team_id", "status", "expires_at"),
        {"comment": "自动化写入确认卡表"},
    )
