"""Campaign List ("专题作战清单") ORM models (CRM-320).

Zero-pollution standalone tables storing campaign list metadata, up to 5 lightweight
custom columns (SINGLE_SELECT / SHORT_TEXT / TEAM_MEMBER), and entity membership with
per-list custom cell values. Never alters lead/customer/deal-journey core tables.
"""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- SQLAlchemy Mapped resolves annotations at runtime.
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

CAMPAIGN_LIST_MAX_COLUMNS = 5
CAMPAIGN_LIST_BATCH_MAX_ITEMS = 50


class CampaignListEntityType:
    LEAD = "LEAD"
    CUSTOMER = "CUSTOMER"
    DEAL_JOURNEY = "DEAL_JOURNEY"

    ALL = frozenset({LEAD, CUSTOMER, DEAL_JOURNEY})


class CampaignListScope:
    PERSONAL = "PERSONAL"
    TEAM = "TEAM"

    ALL = frozenset({PERSONAL, TEAM})


class CampaignListStatus:
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"

    ALL = frozenset({ACTIVE, ARCHIVED})


class CampaignListColumnType:
    SINGLE_SELECT = "SINGLE_SELECT"
    SHORT_TEXT = "SHORT_TEXT"
    TEAM_MEMBER = "TEAM_MEMBER"

    ALL = frozenset({SINGLE_SELECT, SHORT_TEXT, TEAM_MEMBER})


class CampaignListOptionTone:
    NEUTRAL = "neutral"
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    DANGER = "danger"

    ALL = frozenset({NEUTRAL, INFO, SUCCESS, WARNING, DANGER})


class CampaignListTemplateKey:
    EXHIBITION_FOLLOWUP = "EXHIBITION_FOLLOWUP"
    RENEWAL_BLITZ = "RENEWAL_BLITZ"
    BIG_DEAL_SPRINT = "BIG_DEAL_SPRINT"

    ALL = frozenset({EXHIBITION_FOLLOWUP, RENEWAL_BLITZ, BIG_DEAL_SPRINT})


class CampaignList(Base):
    """专题作战清单主表."""

    __tablename__ = "crm_campaign_lists"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cml"),
        comment="专题清单对外ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    name: Mapped[str] = mapped_column(String(120), nullable=False, comment="专题清单名称")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="清单说明")
    entity_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="绑定对象类型: LEAD/CUSTOMER/DEAL_JOURNEY"
    )
    scope: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=CampaignListScope.PERSONAL,
        comment="可见范围: PERSONAL/TEAM",
    )
    owner_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="创建/归属用户ID")
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=CampaignListStatus.ACTIVE,
        comment="状态: ACTIVE/ARCHIVED",
    )
    template_key: Mapped[str | None] = mapped_column(String(40), nullable=True, comment="创建来源模板标识")
    archived_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="归档时间")
    archived_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="归档操作人用户ID")
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="创建人用户ID")
    updated_by: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="最后更新人用户ID")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    columns: Mapped[list[CampaignListColumn]] = relationship(
        "CampaignListColumn",
        back_populates="campaign_list",
        cascade="all, delete-orphan",
        order_by="CampaignListColumn.sort_order.asc(), CampaignListColumn.id.asc()",
    )
    items: Mapped[list[CampaignListItem]] = relationship(
        "CampaignListItem",
        back_populates="campaign_list",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index("idx_campaign_lists_team_status_type", "team_id", "status", "entity_type"),
        Index("idx_campaign_lists_team_scope_owner", "team_id", "scope", "owner_user_id", "status"),
        {"comment": "专题作战清单主表"},
    )


class CampaignListColumn(Base):
    """专题作战清单专属列定义表 (每清单最多 5 列)."""

    __tablename__ = "crm_campaign_list_columns"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cmc"),
        comment="专属列对外ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    campaign_list_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_campaign_lists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属专题清单ID",
    )
    column_key: Mapped[str] = mapped_column(String(40), nullable=False, comment="清单内唯一列键")
    name: Mapped[str] = mapped_column(String(60), nullable=False, comment="列显示名称")
    field_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="列类型: SINGLE_SELECT/SHORT_TEXT/TEAM_MEMBER"
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, comment="排序序号")
    options_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True, comment="单选选项配置列表")
    summary_mode: Mapped[str | None] = mapped_column(String(30), nullable=True, comment="底部汇总口径")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    campaign_list: Mapped[CampaignList] = relationship("CampaignList", back_populates="columns")

    __table_args__ = (
        UniqueConstraint("campaign_list_id", "column_key", name="uq_campaign_list_col_key"),
        Index("idx_campaign_list_cols_list_order", "campaign_list_id", "sort_order"),
        {"comment": "专题作战清单专属列配置表"},
    )


class CampaignListItem(Base):
    """专题作战清单成员及专属格值表."""

    __tablename__ = "crm_campaign_list_items"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    public_id: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        unique=True,
        index=True,
        default=lambda: generate_public_id("cmi"),
        comment="清单成员对外ID",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True, comment="团队ID")
    campaign_list_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_campaign_lists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="所属专题清单ID",
    )
    entity_type: Mapped[str] = mapped_column(
        String(20), nullable=False, comment="业务对象类型: LEAD/CUSTOMER/DEAL_JOURNEY"
    )
    entity_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="业务对象内部ID")
    custom_values_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict, comment="本清单专属列格值 JSON"
    )
    added_by: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="拉入清单操作人用户ID")
    updated_by: Mapped[int | None] = mapped_column(BigInteger, nullable=True, comment="最后更新格值操作人用户ID")
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="入队时间")
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    campaign_list: Mapped[CampaignList] = relationship("CampaignList", back_populates="items")

    __table_args__ = (
        UniqueConstraint("campaign_list_id", "entity_id", name="uq_campaign_list_item_entity"),
        Index("idx_campaign_list_items_entity_backlink", "team_id", "entity_type", "entity_id"),
        Index("idx_campaign_list_items_list_created", "campaign_list_id", "created_time"),
        {"comment": "专题作战清单成员与专属格值表"},
    )
