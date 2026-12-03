from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.utils.time import business_now


class CustomerRelationType(StrEnum):
    GROUP_SUBSIDIARY = "GROUP_SUBSIDIARY"
    SIBLING = "SIBLING"
    REFERRAL = "REFERRAL"
    ENTITY_CHANGE = "ENTITY_CHANGE"
    OTHER = "OTHER"


class CustomerRelationDirection(StrEnum):
    PARENT_GROUP = "PARENT_GROUP"
    SUBSIDIARY = "SUBSIDIARY"
    SIBLING = "SIBLING"
    REFERRER = "REFERRER"
    REFERRED = "REFERRED"
    OLD_ENTITY = "OLD_ENTITY"
    NEW_ENTITY = "NEW_ENTITY"
    OTHER = "OTHER"


class CustomerRelation(Base):
    """客户双向关联关系表（单行存储规范方向，读写自动双向同步）。

    规范方向约定（source -> target）：
    - GROUP_SUBSIDIARY: source=上级集团, target=子公司
    - REFERRAL:         source=推荐方,   target=被推荐方
    - ENTITY_CHANGE:    source=原签约主体, target=新签约主体
    - SIBLING / OTHER:  无方向对称关系，source=min(a,b), target=max(a,b)
    """

    __tablename__ = "crm_customer_relations"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="主键",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="团队ID")
    source_customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="规范源客户ID（上级集团/推荐方/原签约主体/对称关系较小ID）",
    )
    target_customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="规范目标客户ID（子公司/被推荐方/新签约主体/对称关系较大ID）",
    )
    pair_low_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="规范无序对较小客户ID")
    pair_high_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="规范无序对较大客户ID")
    relation_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        comment="关系类型：GROUP_SUBSIDIARY/SIBLING/REFERRAL/ENTITY_CHANGE/OTHER",
    )
    remark: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="关系备注")
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, comment="创建人用户ID")
    updated_by: Mapped[str | None] = mapped_column(String(100), nullable=True, comment="最后更新人用户ID")
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, comment="创建时间"
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    __table_args__ = (
        UniqueConstraint(
            "team_id",
            "pair_low_id",
            "pair_high_id",
            "relation_type",
            name="uq_customer_relation_pair_type",
        ),
        CheckConstraint("source_customer_id <> target_customer_id", name="ck_customer_relation_no_self"),
        Index("idx_customer_relation_team_source", "team_id", "source_customer_id"),
        Index("idx_customer_relation_team_target", "team_id", "target_customer_id"),
        {
            "comment": "客户双向关联关系表",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_general_ci",
        },
    )
