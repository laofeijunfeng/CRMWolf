"""ORM models for global quick search index and user recent views (CRM-316)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.

from sqlalchemy import BigInteger, DateTime, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.time import business_now

_BIGINT_PK = BigInteger().with_variant(Integer(), "sqlite")


class GlobalSearchEntityType:
    CUSTOMER = "customer"
    CONTACT = "contact"
    OPPORTUNITY = "opportunity"
    CONTRACT = "contract"
    INVOICE = "invoice"
    DEAL_JOURNEY = "deal_journey"

    SEARCHABLE: tuple[str, ...] = (CUSTOMER, CONTACT, OPPORTUNITY, CONTRACT, INVOICE)
    RECENT_SUPPORTED: tuple[str, ...] = (CUSTOMER, CONTACT, OPPORTUNITY, CONTRACT, INVOICE, DEAL_JOURNEY)


class GlobalSearchEntry(Base):
    """Synchronized per-team search index across customers, contacts, opportunities, contracts, and invoices."""

    __tablename__ = "crm_global_search_entries"

    id: Mapped[int] = mapped_column(_BIGINT_PK, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, comment="对象类型")
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="对象内部ID")
    entity_public_id: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="对象对外ID")
    customer_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="关联客户内部ID")
    owner_id: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="负责人用户ID")
    applicant_id: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="申请人用户ID")

    primary_text: Mapped[str] = mapped_column(String(255), nullable=False, comment="主检索名称")
    secondary_text: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="关联客户/次级检索文本")
    code_text: Mapped[str | None] = mapped_column(String(255), nullable=True, comment="编号/手机号检索文本")
    alias_text: Mapped[str | None] = mapped_column(Text, nullable=True, comment="客户别名集合(竖线分隔)")

    pinyin_full: Mapped[str | None] = mapped_column(Text, nullable=True, comment="主名称全拼")
    pinyin_initials: Mapped[str | None] = mapped_column(String(512), nullable=True, comment="主名称拼音首字母")
    secondary_pinyin_full: Mapped[str | None] = mapped_column(Text, nullable=True, comment="次级名称全拼")
    secondary_pinyin_initials: Mapped[str | None] = mapped_column(
        String(512), nullable=True, comment="次级名称拼音首字母"
    )
    alias_pinyin_full: Mapped[str | None] = mapped_column(Text, nullable=True, comment="别名全拼")
    alias_pinyin_initials: Mapped[str | None] = mapped_column(String(512), nullable=True, comment="别名拼音首字母")

    activity_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="最近活跃时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="索引更新时间"
    )

    __table_args__ = (
        UniqueConstraint("team_id", "entity_type", "entity_id", name="uq_global_search_entity"),
        Index("idx_global_search_team_type", "team_id", "entity_type"),
        Index("idx_global_search_team_customer", "team_id", "customer_id"),
        Index("idx_global_search_team_activity", "team_id", "activity_at"),
        {"comment": "全站快捷搜索实时索引表"},
    )


class UserRecentView(Base):
    """Per-team per-user recently viewed CRM records for zero-query quick search."""

    __tablename__ = "crm_user_recent_views"

    id: Mapped[int] = mapped_column(_BIGINT_PK, primary_key=True, autoincrement=True, comment="主键")
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="用户ID")
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, comment="对象类型")
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, comment="对象标识(public_id或数字ID)")
    viewed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="最近查看时间")

    __table_args__ = (
        UniqueConstraint("team_id", "user_id", "entity_type", "entity_id", name="uq_user_recent_view"),
        Index("idx_user_recent_views_lookup", "team_id", "user_id", "viewed_at"),
        {"comment": "用户最近查看记录表"},
    )
