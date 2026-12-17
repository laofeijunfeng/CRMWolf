"""Customer licenses per product (CRM-298).

One current License per (customer, product) lives in ``crm_customer_licenses``:
issued License applications become APPLICATION rows, the hand-typed License on the
customer form becomes the customer's single MANUAL row. The four summary columns
on ``crm_customers`` become a projection of the most urgent current License.

Backfill (runs once, portable across MySQL 8 and SQLite):
- per customer and product, the most recently issued application becomes an APPLICATION row;
- a customer whose old summary matches none of those rows keeps it as a MANUAL row
  without a product (shown as "未指定产品" until a product is chosen);
- every customer's four summary columns are recomputed from the most urgent row.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "187_customer_licenses"
down_revision: str | None = "186_trade_party"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_customer_licenses"
_BATCH_SIZE = 2000
_SQLITE_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

_customers = sa.table(
    "crm_customers",
    sa.column("id", sa.BigInteger()),
    sa.column("team_id", sa.BigInteger()),
    sa.column("license_type", sa.String()),
    sa.column("license_expiry_date", sa.Date()),
    sa.column("license_is_permanent", sa.Boolean()),
    sa.column("license_authorized_users", sa.Integer()),
)
_applications = sa.table(
    "crm_license_applications",
    sa.column("id", sa.BigInteger()),
    sa.column("team_id", sa.BigInteger()),
    sa.column("customer_id", sa.BigInteger()),
    sa.column("product_id", sa.BigInteger()),
    sa.column("license_type", sa.String()),
    sa.column("is_permanent", sa.Boolean()),
    sa.column("expiry_date", sa.Date()),
    sa.column("authorized_users", sa.Integer()),
    sa.column("status", sa.String()),
    sa.column("deployment_info_id", sa.BigInteger()),
    sa.column("approved_time", sa.DateTime()),
    sa.column("last_modified_time", sa.DateTime()),
)
_licenses = sa.table(
    _TABLE,
    sa.column("id", sa.BigInteger()),
    sa.column("team_id", sa.BigInteger()),
    sa.column("customer_id", sa.BigInteger()),
    sa.column("product_id", sa.BigInteger()),
    sa.column("license_type", sa.String()),
    sa.column("is_permanent", sa.Boolean()),
    sa.column("expiry_date", sa.Date()),
    sa.column("authorized_users", sa.Integer()),
    sa.column("issued_on", sa.Date()),
    sa.column("deployment_info_id", sa.BigInteger()),
    sa.column("source", sa.String()),
    sa.column("source_application_id", sa.BigInteger()),
    sa.column("created_time", sa.DateTime()),
    sa.column("last_modified_time", sa.DateTime()),
)

Facts = tuple[object, bool, object, object]


def _facts(license_type: object, is_permanent: object, expiry_date: object, authorized_users: object) -> Facts:
    return (license_type, bool(is_permanent), None if is_permanent else expiry_date, authorized_users)


def _urgency(is_permanent: bool, expiry_date: object) -> tuple[int, int]:
    """已过期 → 有到期日 → 永久, 两组有到期日的内部按到期日从早到晚."""
    if is_permanent:
        return (2, 0)
    assert expiry_date is not None
    return (0 if expiry_date < datetime.now().date() else 1, expiry_date.toordinal())


def _backfill() -> None:
    bind = op.get_bind()
    now = datetime.now()
    customer_rows = bind.execute(
        sa.select(
            _customers.c.id,
            _customers.c.team_id,
            _customers.c.license_type,
            _customers.c.license_expiry_date,
            _customers.c.license_is_permanent,
            _customers.c.license_authorized_users,
        ).order_by(_customers.c.id.asc())
    ).all()

    for start in range(0, len(customer_rows), _BATCH_SIZE):
        batch = customer_rows[start : start + _BATCH_SIZE]
        customer_ids = [int(row.id) for row in batch]
        issued = bind.execute(
            sa.select(_applications)
            .where(
                _applications.c.status == "ISSUED",
                _applications.c.customer_id.in_(customer_ids),
            )
            .order_by(
                _applications.c.customer_id.asc(),
                _applications.c.product_id.asc(),
                _applications.c.approved_time.desc(),
                _applications.c.last_modified_time.desc(),
                _applications.c.id.desc(),
            )
        ).all()
        latest: dict[tuple[int, int | None], sa.Row] = {}
        for application in issued:
            latest.setdefault((int(application.customer_id), application.product_id), application)

        inserts: list[dict[str, object]] = []
        # (customer, type, permanent, expiry) -> 该产品的授权行; 旧汇总只按这三项对行, 人数可以单独手改过。
        covered: dict[tuple[int, object, bool, object], dict[str, object]] = {}
        for (customer_id, product_id), application in latest.items():
            modified = application.approved_time or application.last_modified_time or now
            row: dict[str, object] = {
                "team_id": application.team_id,
                "customer_id": customer_id,
                "product_id": product_id,
                "license_type": application.license_type,
                "is_permanent": bool(application.is_permanent),
                "expiry_date": None if application.is_permanent else application.expiry_date,
                "authorized_users": application.authorized_users,
                "issued_on": application.approved_time.date() if application.approved_time else None,
                "deployment_info_id": application.deployment_info_id,
                "source": "APPLICATION",
                "source_application_id": application.id,
                "created_time": modified,
                "last_modified_time": modified,
            }
            inserts.append(row)
            covered[(customer_id, application.license_type, bool(application.is_permanent), row["expiry_date"])] = row
        for customer in batch:
            if customer.license_type is None:
                # 没有授权类型的旧汇总 (只填了人数) 在新模型里没有依附对象, 不迁移。
                continue
            expiry = None if customer.license_is_permanent else customer.license_expiry_date
            matched = covered.get(
                (int(customer.id), customer.license_type, bool(customer.license_is_permanent), expiry)
            )
            if matched is not None:
                # 旧汇总就是这条授权 (人数可能被单独手改过): 沿用客户当时看到的人数, 不再生成重复的手填行。
                if customer.license_authorized_users is not None:
                    matched["authorized_users"] = customer.license_authorized_users
                continue
            inserts.append(
                {
                    "team_id": customer.team_id,
                    "customer_id": int(customer.id),
                    "product_id": None,
                    "license_type": customer.license_type,
                    "is_permanent": bool(customer.license_is_permanent),
                    "expiry_date": None if customer.license_is_permanent else customer.license_expiry_date,
                    "authorized_users": customer.license_authorized_users,
                    "issued_on": None,
                    "deployment_info_id": None,
                    "source": "MANUAL",
                    "source_application_id": None,
                    "created_time": now,
                    "last_modified_time": now,
                }
            )
        if inserts:
            bind.execute(sa.insert(_licenses).values(inserts))

        # 把四个汇总列重算成最紧急的一条 (与运行时 services/customer_license.py 同一条规则)。
        license_rows = bind.execute(
            sa.select(
                _licenses.c.customer_id,
                _licenses.c.license_type,
                _licenses.c.is_permanent,
                _licenses.c.expiry_date,
                _licenses.c.authorized_users,
                _licenses.c.last_modified_time,
                _licenses.c.created_time,
                _licenses.c.source,
            )
            .where(_licenses.c.customer_id.in_(customer_ids))
            .order_by(_licenses.c.id.asc())
        ).all()
        winners: dict[int, tuple[tuple[int, int], sa.Row]] = {}
        for row in license_rows:
            key = _urgency(bool(row.is_permanent), row.expiry_date)
            held = winners.get(int(row.customer_id))
            if held is None or key < held[0]:
                winners[int(row.customer_id)] = (key, row)
        updates = []
        for customer in batch:
            customer_id = int(customer.id)
            winner = winners.get(customer_id)
            nxt = (
                (
                    winner[1].license_type,
                    None if winner[1].is_permanent else winner[1].expiry_date,
                    bool(winner[1].is_permanent),
                    winner[1].authorized_users,
                )
                if winner is not None
                else (None, None, False, None)
            )
            if (
                customer.license_type,
                customer.license_expiry_date,
                bool(customer.license_is_permanent),
                customer.license_authorized_users,
            ) != nxt:
                updates.append(
                    {"id": customer_id, "type": nxt[0], "expiry": nxt[1], "permanent": nxt[2], "users": nxt[3]}
                )
        if updates:
            bind.execute(
                sa.text(
                    "UPDATE crm_customers SET license_type = :type, license_expiry_date = :expiry, "
                    "license_is_permanent = :permanent, license_authorized_users = :users WHERE id = :id"
                ),
                updates,
            )


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", _SQLITE_BIGINT, autoincrement=True, nullable=False, comment="主键"),
        sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
        sa.Column("customer_id", sa.BigInteger(), nullable=False, comment="客户ID"),
        sa.Column("product_id", sa.BigInteger(), nullable=True, comment="产品ID, 为空表示未指定产品"),
        sa.Column("license_type", sa.String(20), nullable=False, comment="授权类型: TRIAL/OFFICIAL"),
        sa.Column(
            "is_permanent",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
            comment="是否永久, 永久时到期日为空",
        ),
        sa.Column("expiry_date", sa.Date(), nullable=True, comment="到期日"),
        sa.Column("authorized_users", sa.Integer(), nullable=True, comment="授权人数"),
        sa.Column("issued_on", sa.Date(), nullable=True, comment="签发日, 手填授权为空"),
        sa.Column("deployment_info_id", sa.BigInteger(), nullable=True, comment="所在部署"),
        sa.Column("source", sa.String(20), nullable=False, comment="来源: APPLICATION 签发 / MANUAL 手填"),
        sa.Column("source_application_id", sa.BigInteger(), nullable=True, comment="来源 License 申请"),
        sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
        sa.Column("last_modified_time", sa.DateTime(), nullable=False, comment="最后修改时间"),
        sa.PrimaryKeyConstraint("id", name="pk_crm_customer_licenses"),
        sa.ForeignKeyConstraint(
            ["customer_id"], ["crm_customers.id"], ondelete="CASCADE", name="fk_crm_customer_licenses_customer_id"
        ),
        sa.ForeignKeyConstraint(
            ["product_id"], ["crm_products.id"], ondelete="RESTRICT", name="fk_crm_customer_licenses_product_id"
        ),
        sa.ForeignKeyConstraint(
            ["deployment_info_id"],
            ["crm_deployment_infos.id"],
            ondelete="SET NULL",
            name="fk_crm_customer_licenses_deployment_id",
        ),
        sa.ForeignKeyConstraint(
            ["source_application_id"],
            ["crm_license_applications.id"],
            ondelete="SET NULL",
            name="fk_crm_customer_licenses_application_id",
        ),
        sa.UniqueConstraint("customer_id", "product_id", "source", name="uq_customer_license_customer_product_source"),
        comment="客户每个产品的当前授权",
    )
    op.create_index("idx_customer_licenses_team", _TABLE, ["team_id"])
    op.create_index("idx_customer_licenses_product", _TABLE, ["product_id"])
    op.create_index("idx_customer_licenses_expiry", _TABLE, ["expiry_date"])
    _backfill()


def downgrade() -> None:
    # MySQL 不允许先删掉外键列上的索引, 直接删表 (索引和外键随之删除)。
    op.drop_table(_TABLE)
