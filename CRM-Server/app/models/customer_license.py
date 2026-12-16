"""客户 x 产品 的当前授权 (CRM-298)。

一个产品一条当前授权: 签发的 License 申请按产品落成 APPLICATION 行,
编辑客户里手填的授权是该客户唯一的一条 MANUAL 行; 客户表上的四个汇总列
由服务层重算成「最紧急的一条」的投影。
"""

from __future__ import annotations

from datetime import date, datetime  # noqa: TC003 -- SQLAlchemy resolves Mapped types at runtime.
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Integer as SqliteInteger

from app.core.database import Base
from app.utils.time import business_now

if TYPE_CHECKING:
    from app.models.customer import Customer
    from app.models.deployment import DeploymentInfo
    from app.models.product import Product

LICENSE_SOURCE_APPLICATION = "APPLICATION"
LICENSE_SOURCE_MANUAL = "MANUAL"


class CustomerLicense(Base):
    __tablename__ = "crm_customer_licenses"
    __table_args__ = (
        UniqueConstraint("customer_id", "product_id", "source", name="uq_customer_license_customer_product_source"),
        Index("idx_customer_licenses_team", "team_id"),
        Index("idx_customer_licenses_product", "product_id"),
        Index("idx_customer_licenses_expiry", "expiry_date"),
        {"comment": "客户每个产品的当前授权"},
    )

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(SqliteInteger, "sqlite"), primary_key=True, autoincrement=True, comment="主键"
    )
    team_id: Mapped[int] = mapped_column(BigInteger, nullable=False, comment="团队ID")
    customer_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("crm_customers.id", ondelete="CASCADE"), nullable=False, comment="客户ID"
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_products.id", ondelete="RESTRICT"),
        nullable=True,
        comment="产品ID, 为空表示未指定产品",
    )
    license_type: Mapped[str] = mapped_column(String(20), nullable=False, comment="授权类型: TRIAL/OFFICIAL")
    is_permanent: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false(), comment="是否永久, 永久时到期日为空"
    )
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, comment="到期日")
    authorized_users: Mapped[int | None] = mapped_column(Integer, nullable=True, comment="授权人数")
    issued_on: Mapped[date | None] = mapped_column(Date, nullable=True, comment="签发日, 手填授权为空")
    deployment_info_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_deployment_infos.id", ondelete="SET NULL"),
        nullable=True,
        comment="所在部署",
    )
    source: Mapped[str] = mapped_column(String(20), nullable=False, comment="来源: APPLICATION 签发 / MANUAL 手填")
    source_application_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("crm_license_applications.id", ondelete="SET NULL"),
        nullable=True,
        comment="来源 License 申请",
    )
    created_time: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=business_now, comment="创建时间")
    last_modified_time: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=business_now, onupdate=business_now, comment="最后修改时间"
    )

    customer: Mapped[Customer] = relationship("Customer", viewonly=True)
    product: Mapped[Product | None] = relationship("Product", viewonly=True)
    deployment_info: Mapped[DeploymentInfo | None] = relationship("DeploymentInfo", viewonly=True)
