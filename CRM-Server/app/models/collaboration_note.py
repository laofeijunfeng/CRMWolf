# ruff: noqa: RUF001 -- Chinese column comments.
"""Customer long-term collaboration notes, version snapshots, and AI refine jobs (CRM-325 / CRM-329)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy Mapped resolves annotations at runtime.

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import expression

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now


class CollaborationNoteScopeType:
    CUSTOMER = "CUSTOMER"
    DEAL_JOURNEY = "DEAL_JOURNEY"

    ALL = frozenset({CUSTOMER, DEAL_JOURNEY})


class CollaborationNoteSourceType:
    MANUAL = "MANUAL"
    AI_AUTO = "AI_AUTO"
    AI_MANUAL = "AI_MANUAL"
    RESTORE = "RESTORE"

    ALL = frozenset({MANUAL, AI_AUTO, AI_MANUAL, RESTORE})


class CollaborationNoteRefineStatus:
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"

    ALL = frozenset({PENDING, RUNNING, COMPLETED, FAILED})


class CollaborationNoteRefineTriggerMode:
    AUTO = "AUTO"
    MANUAL = "MANUAL"

    ALL = frozenset({AUTO, MANUAL})


class CollaborationNote(Base):
    """Living collaboration whiteboard converged to one Customer note (legacy DEAL_JOURNEY archived)."""

    __tablename__ = "crm_collaboration_notes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cnt"),
        comment="对外笔记ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    scope_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        comment="归属层级：CUSTOMER(客户长期笔记) / DEAL_JOURNEY(历史大单协作笔记归档)",
    )
    scope_id: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        comment="归属对象主键ID（CUSTOMER为customer_id，DEAL_JOURNEY为deal_journey_id）",
    )
    customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属客户ID",
    )
    deal_journey_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_customer_deal_journeys.id", ondelete="CASCADE"),
        nullable=True,
        comment="关联业务旅程ID（仅历史DEAL_JOURNEY归档行非空）",
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="笔记标题")
    content: Mapped[str] = mapped_column(
        Text().with_variant(mysql.MEDIUMTEXT, "mysql"),
        nullable=False,
        default="",
        comment="笔记正文（标准轻量Markdown）",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="乐观锁版本号")
    last_source_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CollaborationNoteSourceType.MANUAL,
        server_default=CollaborationNoteSourceType.MANUAL,
        comment="最近更新来源：MANUAL/AI_AUTO/AI_MANUAL/RESTORE",
    )
    last_trigger_summary: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="最近更新触发原因摘要",
    )
    context_stats_json: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="本次提炼融合的上下文统计JSON",
    )
    legacy_deal_notes_absorbed_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        comment="首次吸收历史大单协作笔记的时间戳",
    )
    created_by_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        comment="创建人用户ID（系统AI自动创建时为空）",
    )
    updated_by_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
        comment="最近更新人用户ID（系统AI自动更新时为空）",
    )
    created_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="创建时间",
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        onupdate=business_now,
        comment="更新时间",
    )

    __table_args__ = (
        UniqueConstraint("team_id", "scope_type", "scope_id", name="uq_collab_note_team_scope"),
        CheckConstraint(
            "scope_type IN ('CUSTOMER', 'DEAL_JOURNEY')",
            name="ck_collab_note_scope_type",
        ),
        CheckConstraint(
            "last_source_type IN ('MANUAL', 'AI_AUTO', 'AI_MANUAL', 'RESTORE')",
            name="ck_collab_note_last_source_type",
        ),
        CheckConstraint("version >= 1", name="ck_collab_note_version_positive"),
        Index(
            "idx_collab_note_team_customer",
            "team_id",
            "customer_id",
            "scope_type",
            "updated_time",
        ),
        Index("idx_collab_note_team_journey", "team_id", "deal_journey_id"),
        {"comment": "内部协作笔记表（收口为全客户唯一客户长期笔记，历史大单笔记仅只读归档）"},
    )


class CollaborationNoteVersion(Base):
    """Immutable historical snapshot created on every manual save, AI refine, or version restore."""

    __tablename__ = "crm_collaboration_note_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cnv"),
        comment="对外历史版本ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    note_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_collaboration_notes.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属笔记ID",
    )
    customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属客户ID",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, comment="版本号")
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="该版本标题")
    content: Mapped[str] = mapped_column(
        Text().with_variant(mysql.MEDIUMTEXT, "mysql"),
        nullable=False,
        default="",
        comment="该版本完整正文（Markdown）",
    )
    source_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=CollaborationNoteSourceType.MANUAL,
        comment="更新来源：MANUAL/AI_AUTO/AI_MANUAL/RESTORE",
    )
    trigger_summary: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="触发原因摘要",
    )
    change_summary: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="版本变更/吸收说明",
    )
    restored_from_version: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="若为恢复版本，记录来源版本号",
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        comment="操作人用户ID（纯系统AI自动提炼时为空）",
    )
    context_stats_json: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="该版本对应的上下文统计JSON",
    )
    created_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="快照创建时间",
    )

    __table_args__ = (
        UniqueConstraint("team_id", "note_id", "version", name="uq_collab_note_version"),
        CheckConstraint("version >= 1", name="ck_collab_note_version_num_positive"),
        CheckConstraint(
            "source_type IN ('MANUAL', 'AI_AUTO', 'AI_MANUAL', 'RESTORE')",
            name="ck_collab_note_version_source_type",
        ),
        Index("idx_collab_note_ver_team_note_ver", "team_id", "note_id", "version"),
        Index("idx_collab_note_ver_team_customer", "team_id", "customer_id", "created_time"),
        {"comment": "客户长期笔记历史版本快照表"},
    )


class CollaborationNoteRefineJob(Base):
    """Per-customer durable debounced AI note refinement job state."""

    __tablename__ = "crm_collaboration_note_refine_jobs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cnj"),
        comment="对外提炼任务ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属客户ID",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=CollaborationNoteRefineStatus.PENDING,
        comment="任务状态：PENDING/RUNNING/COMPLETED/FAILED",
    )
    trigger_mode: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=CollaborationNoteRefineTriggerMode.AUTO,
        comment="触发模式：AUTO/MANUAL",
    )
    trigger_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="本次提炼触发原因",
    )
    trigger_actor_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        comment="触发人用户ID（手动触发时记录）",
    )
    run_after: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="防抖窗口后最早可执行时间",
    )
    first_queued_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="本轮防抖首次入队时间（用于限制最大合并窗口）",
    )
    needs_rerun: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=expression.false(),
        comment="运行期间是否收到新触发需补跑一轮",
    )
    pending_trigger_mode: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        comment="运行期间累计的新触发模式",
    )
    pending_trigger_reason: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="运行期间累计的新触发原因",
    )
    pending_trigger_actor_id: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="运行期间累计的新触发人用户ID",
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="本轮已尝试次数")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=2, comment="本轮最大尝试次数")
    conflict_retry_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="因人工并发保存导致的自动重排次数",
    )
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="当前租约令牌")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="当前租约过期时间")
    base_note_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        comment="本轮开始提炼时的笔记基准版本号",
    )
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="最近失败原因")
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="本轮开始时间")
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="本轮结束时间")
    created_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="创建时间",
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        onupdate=business_now,
        comment="更新时间",
    )

    __table_args__ = (
        UniqueConstraint("team_id", "customer_id", name="uq_collab_note_refine_job_team_customer"),
        CheckConstraint(
            "status IN ('PENDING', 'RUNNING', 'COMPLETED', 'FAILED')",
            name="ck_collab_note_refine_job_status",
        ),
        CheckConstraint(
            "trigger_mode IN ('AUTO', 'MANUAL')",
            name="ck_collab_note_refine_job_trigger_mode",
        ),
        Index(
            "idx_collab_note_refine_recovery",
            "status",
            "run_after",
            "lease_expires_at",
        ),
        {"comment": "客户长期笔记 AI 持续提炼持久队列任务表"},
    )
