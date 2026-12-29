# ruff: noqa: RUF001 -- Chinese column comments.
"""Two-layer collaboration notes model: customer long-term notes and deal-journey notes (CRM-325)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy Mapped resolves annotations at runtime.

from sqlalchemy import (
    BigInteger,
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

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now


class CollaborationNoteScopeType:
    CUSTOMER = "CUSTOMER"
    DEAL_JOURNEY = "DEAL_JOURNEY"

    ALL = frozenset({CUSTOMER, DEAL_JOURNEY})


class CollaborationNote(Base):
    """Living team-internal collaboration whiteboard at Customer or DealJourney scope."""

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
        comment="归属层级：CUSTOMER(客户长期笔记) / DEAL_JOURNEY(大单协作笔记)",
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
        comment="关联业务旅程ID（仅DEAL_JOURNEY非空）",
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="", comment="笔记标题")
    content: Mapped[str] = mapped_column(
        Text().with_variant(mysql.MEDIUMTEXT, "mysql"),
        nullable=False,
        default="",
        comment="笔记正文（标准轻量Markdown）",
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, comment="乐观锁版本号")
    created_by_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        comment="创建人用户ID",
    )
    updated_by_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        comment="最近更新人用户ID",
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
        CheckConstraint("version >= 1", name="ck_collab_note_version_positive"),
        Index(
            "idx_collab_note_team_customer",
            "team_id",
            "customer_id",
            "scope_type",
            "updated_time",
        ),
        Index("idx_collab_note_team_journey", "team_id", "deal_journey_id"),
        {"comment": "两层打通内部协作笔记表（客户长期笔记与大单协作笔记）"},
    )
