# ruff: noqa: RUF001 -- Chinese column comments.
"""Internal discussion and in-app mention/reply notification models (CRM-324)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy Mapped resolves annotations at runtime.

from sqlalchemy import (
    JSON,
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
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now


class InternalDiscussionEntityType:
    CUSTOMER = "CUSTOMER"
    OPPORTUNITY = "OPPORTUNITY"
    DEAL_JOURNEY = "DEAL_JOURNEY"
    CONTRACT = "CONTRACT"
    CUSTOMER_ACTIVITY = "CUSTOMER_ACTIVITY"

    ALL = frozenset({CUSTOMER, OPPORTUNITY, DEAL_JOURNEY, CONTRACT, CUSTOMER_ACTIVITY})


class DiscussionNotificationSourceKind:
    DISCUSSION = "DISCUSSION"
    ACTIVITY_COMMENT = "ACTIVITY_COMMENT"
    ACTIVITY_MENTION = "ACTIVITY_MENTION"

    ALL = frozenset({DISCUSSION, ACTIVITY_COMMENT, ACTIVITY_MENTION})

class DiscussionNotificationType:
    MENTION = "MENTION"
    REPLY = "REPLY"

    ALL = frozenset({MENTION, REPLY})


class InternalDiscussion(Base):
    """Team-internal discussion attached to Customer, Opportunity, DealJourney, or Contract."""

    __tablename__ = "crm_internal_discussions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("dsc"),
        comment="对外讨论ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属客户ID",
    )
    deal_journey_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_customer_deal_journeys.id", ondelete="SET NULL"),
        nullable=True,
        comment="关联业务旅程ID",
    )
    entity_type: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        comment="挂靠单据类型：CUSTOMER/OPPORTUNITY/DEAL_JOURNEY/CONTRACT/CUSTOMER_ACTIVITY",
    )
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="挂靠单据主键ID")
    source_activity_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_customer_activities.id", ondelete="CASCADE"),
        nullable=True,
        comment="挂载来源客户活动ID（正式跟进单层内部评论）",
    )
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
        nullable=True,
        comment="顶级讨论ID（单层回复时非空）",
    )
    author_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        comment="作者用户ID",
    )
    content: Mapped[str] = mapped_column(Text, nullable=False, comment="讨论正文")
    mentioned_user_ids: Mapped[list[int]] = mapped_column(
        JSON,
        nullable=False,
        default=list,
        comment="被 @ 同事用户ID列表",
    )
    edited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近编辑时间")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="软删除时间（已有回复占位）")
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
        CheckConstraint(
            "entity_type IN ('CUSTOMER', 'OPPORTUNITY', 'DEAL_JOURNEY', 'CONTRACT', 'CUSTOMER_ACTIVITY')",
            name="ck_internal_discussion_entity_type",
        ),
        Index("idx_internal_disc_team_entity_time", "team_id", "entity_type", "entity_id", "created_time"),
        Index("idx_internal_disc_team_journey_time", "team_id", "deal_journey_id", "created_time"),
        Index("idx_internal_disc_team_customer_time", "team_id", "customer_id", "created_time"),
        Index("idx_internal_disc_parent_time", "parent_id", "created_time"),
        Index("idx_internal_disc_source_activity", "team_id", "source_activity_id", "created_time"),
        {"comment": "单据内部讨论表"},
    )


class DiscussionNotification(Base):
    """Per-recipient in-app notification for internal discussion mentions and direct replies."""

    __tablename__ = "crm_discussion_notifications"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("dsn"),
        comment="对外通知ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    discussion_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
        nullable=True,
        comment="触发提醒的讨论ID（正式跟进内联 @ 提醒时为空）",
    )
    root_discussion_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_internal_discussions.id", ondelete="CASCADE"),
        nullable=True,
        comment="所属主讨论ID（正式跟进内联 @ 提醒时为空）",
    )
    source_activity_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_customer_activities.id", ondelete="CASCADE"),
        nullable=True,
        comment="触发提醒的客户活动ID（正式跟进内联 @ 提醒）",
    )
    source_kind: Mapped[str] = mapped_column(
        String(24),
        nullable=False,
        default=DiscussionNotificationSourceKind.DISCUSSION,
        server_default=text("'DISCUSSION'"),
        comment="提醒来源类型：DISCUSSION / ACTIVITY_COMMENT / ACTIVITY_MENTION",
    )
    recipient_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="接收人用户ID",
    )
    actor_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="触发人用户ID",
    )
    notification_type: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        comment="提醒类型：MENTION / REPLY",
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, comment="是否已读")
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="已读时间")
    created_time: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=business_now,
        comment="创建时间",
    )

    __table_args__ = (
        UniqueConstraint("discussion_id", "recipient_user_id", name="uq_discussion_notification_disc_recipient"),
        CheckConstraint(
            "notification_type IN ('MENTION', 'REPLY')",
            name="ck_discussion_notification_type",
        ),
        Index("idx_disc_notif_team_recipient_read_time", "team_id", "recipient_user_id", "is_read", "created_time"),
        Index("idx_disc_notif_root_recipient", "root_discussion_id", "recipient_user_id"),
        Index("idx_disc_notif_source_activity_recipient", "source_activity_id", "recipient_user_id"),
        {"comment": "单据内部讨论站内提醒表"},
    )
