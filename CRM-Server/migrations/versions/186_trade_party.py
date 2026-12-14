"""Trade party: customer list plus snapshots on opportunities and contracts (CRM-283).

Upgrade (idempotent, SQLite & MySQL compatible):
- Create `crm_customer_trade_parties`: a customer's selectable trade parties with one default.
- Add nullable `trade_party_customer_id` to `crm_opportunities` and `crm_contracts`
  (FK -> crm_customers.id ON DELETE SET NULL) plus an index each.

No backfill: NULL means "the customer itself", which is what every existing row means.

Revision ID: 186_trade_party
Revises: 185_license_application_opportunity
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "186_trade_party"
down_revision: str | None = "185_license_application_opportunity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LIST_TABLE = "crm_customer_trade_parties"

_SnapshotTable = str
_COLUMN = "trade_party_customer_id"
_SNAPSHOTS: tuple[tuple[_SnapshotTable, str, str], ...] = (
    ("crm_opportunities", "idx_opportunity_trade_party", "fk_crm_opportunities_trade_party_customer_id"),
    ("crm_contracts", "idx_contract_trade_party", "fk_crm_contracts_trade_party_customer_id"),
)


def _has_table(table_name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(table_name)


def _column_exists(table_name: str, column_name: str) -> bool:
    return any(column["name"] == column_name for column in sa.inspect(op.get_bind()).get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(index["name"] == index_name for index in sa.inspect(op.get_bind()).get_indexes(table_name))


def _foreign_key_exists(table_name: str, constraint_name: str) -> bool:
    return any(
        item.get("name") == constraint_name
        for item in sa.inspect(op.get_bind()).get_foreign_keys(table_name)
    )


def upgrade() -> None:
    if not _has_table(_LIST_TABLE):
        op.create_table(
            _LIST_TABLE,
            sa.Column(
                "id",
                sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                autoincrement=True,
                nullable=False,
                comment="主键",
            ),
            sa.Column("team_id", sa.BigInteger(), nullable=False, comment="团队ID"),
            sa.Column(
                "customer_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
                nullable=False,
                comment="使用该交易主体的客户ID",
            ),
            sa.Column(
                "trade_party_customer_id",
                sa.BigInteger(),
                sa.ForeignKey("crm_customers.id", ondelete="CASCADE"),
                nullable=False,
                comment="作为交易主体的客户ID",
            ),
            sa.Column(
                "is_default",
                sa.Boolean(),
                nullable=False,
                server_default="0",
                comment="是否默认交易主体",
            ),
            sa.Column("created_by", sa.String(length=100), nullable=False, comment="创建人用户ID"),
            sa.Column("created_time", sa.DateTime(), nullable=False, comment="创建时间"),
            sa.Column("updated_time", sa.DateTime(), nullable=False, comment="更新时间"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("team_id", "customer_id", "trade_party_customer_id", name="uq_customer_trade_party"),
            sa.CheckConstraint("customer_id <> trade_party_customer_id", name="ck_customer_trade_party_no_self"),
            comment="客户交易主体列表",
            mysql_charset="utf8mb4",
            mysql_collate="utf8mb4_general_ci",
        )
        op.create_index("idx_customer_trade_party_team_customer", _LIST_TABLE, ["team_id", "customer_id"])
        op.create_index("idx_customer_trade_party_team_party", _LIST_TABLE, ["team_id", "trade_party_customer_id"])

    for table_name, index_name, fk_name in _SNAPSHOTS:
        with op.batch_alter_table(table_name) as batch_op:
            if not _column_exists(table_name, _COLUMN):
                batch_op.add_column(sa.Column(_COLUMN, sa.BigInteger(), nullable=True, comment="交易主体客户ID"))
            if not _index_exists(table_name, index_name):
                batch_op.create_index(index_name, [_COLUMN])
            if not _foreign_key_exists(table_name, fk_name):
                batch_op.create_foreign_key(fk_name, "crm_customers", [_COLUMN], ["id"], ondelete="SET NULL")


def downgrade() -> None:
    for table_name, index_name, fk_name in _SNAPSHOTS:
        with op.batch_alter_table(table_name) as batch_op:
            if _foreign_key_exists(table_name, fk_name):
                batch_op.drop_constraint(fk_name, type_="foreignkey")
            if _index_exists(table_name, index_name):
                batch_op.drop_index(index_name)
            if _column_exists(table_name, _COLUMN):
                batch_op.drop_column(_COLUMN)

    if _has_table(_LIST_TABLE):
        op.drop_index("idx_customer_trade_party_team_party", table_name=_LIST_TABLE)
        op.drop_index("idx_customer_trade_party_team_customer", table_name=_LIST_TABLE)
        op.drop_table(_LIST_TABLE)
