from __future__ import annotations

from datetime import datetime  # noqa: TC003 - SQLAlchemy de-stringifies Mapped annotations at runtime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.utils.time import business_now

if TYPE_CHECKING:
    from app.models.customer import Customer


class CustomerTradeParty(Base):
    """客户可用的交易主体列表: 签约/付款/收票相对方, 指向同团队的另一个客户档案.

    行只是候选加默认标记; 商机和合同各自保存创建时的主体快照, 移除行不改已有单据.
    """

    __tablename__ = "crm_customer_trade_parties"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"),
        primary_key=True,
        autoincrement=True,
        comment="主键",
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="团队ID")
    customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="使用该交易主体的客户ID",
    )
    trade_party_customer_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("crm_customers.id", ondelete="CASCADE"),
        nullable=False,
        comment="作为交易主体的客户ID",
    )
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0", comment="是否默认交易主体"
    )
    created_by: Mapped[str] = mapped_column(String(100), nullable=False, comment="创建人用户ID")
    created_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, comment="创建时间"
    )
    updated_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="更新时间"
    )

    customer: Mapped[Customer] = relationship("Customer", foreign_keys=[customer_id])
    trade_party_customer: Mapped[Customer] = relationship("Customer", foreign_keys=[trade_party_customer_id])

    __table_args__ = (
        UniqueConstraint("team_id", "customer_id", "trade_party_customer_id", name="uq_customer_trade_party"),
        CheckConstraint("customer_id <> trade_party_customer_id", name="ck_customer_trade_party_no_self"),
        Index("idx_customer_trade_party_team_customer", "team_id", "customer_id"),
        Index("idx_customer_trade_party_team_party", "team_id", "trade_party_customer_id"),
        {
            "comment": "客户交易主体列表",
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_general_ci",
        },
    )
