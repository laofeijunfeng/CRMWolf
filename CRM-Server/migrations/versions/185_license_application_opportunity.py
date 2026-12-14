"""Record the originating opportunity on License applications (CRM-282).

Upgrade (idempotent, SQLite & MySQL compatible):
- Add nullable `opportunity_id` to `crm_license_applications`
  (FK -> crm_opportunities.id ON DELETE SET NULL) plus an index.
- Backfill existing rows once: an application bound to a contract follows the
  contract's opportunity (same team and customer); every other application goes
  to the primary opportunity of the customer's latest journey that had already
  started when the application was created. Rows without a match stay NULL and
  belong to no opportunity page.

Revision ID: 185_license_application_opportunity
Revises: 184_customer_activity_brief_summary
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "185_license_application_opportunity"
down_revision: str | None = "184_customer_activity_brief_summary"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_license_applications"
_COLUMN = "opportunity_id"
_INDEX = "idx_license_opportunity_id"
_FK = "fk_crm_license_applications_opportunity_id"


def _column_exists(table_name: str, column_name: str) -> bool:
    return any(column["name"] == column_name for column in sa.inspect(op.get_bind()).get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(index["name"] == index_name for index in sa.inspect(op.get_bind()).get_indexes(table_name))


def _foreign_key_exists(table_name: str, constraint_name: str) -> bool:
    return any(
        item.get("name") == constraint_name
        for item in sa.inspect(op.get_bind()).get_foreign_keys(table_name)
    )


# 旅程何时已存在: started_at 是主商机的创建时间(旅程表上线的回填也保留了它);
# created_time 对那批存量旅程是 042 迁移的执行时刻, 不能当存在性用。
_JOURNEY_STARTED_AT = "COALESCE(j.started_at, j.created_time)"

_CONTRACT_BACKFILL = """
UPDATE crm_license_applications
SET opportunity_id = (
    SELECT c.opportunity_id
    FROM crm_contracts c
    WHERE c.id = crm_license_applications.contract_id
      AND c.team_id = crm_license_applications.team_id
      AND c.customer_id = crm_license_applications.customer_id
)
WHERE opportunity_id IS NULL
  AND contract_id IS NOT NULL
"""

_JOURNEY_BACKFILL = f"""
UPDATE crm_license_applications
SET opportunity_id = (
    SELECT j.primary_opportunity_id
    FROM crm_customer_deal_journeys j
    WHERE j.team_id = crm_license_applications.team_id
      AND j.customer_id = crm_license_applications.customer_id
      AND j.primary_opportunity_id IS NOT NULL
      AND {_JOURNEY_STARTED_AT} <= crm_license_applications.created_time
    ORDER BY {_JOURNEY_STARTED_AT} DESC, j.id DESC
    LIMIT 1
)
WHERE opportunity_id IS NULL
"""


def upgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch_op:
        if not _column_exists(_TABLE, _COLUMN):
            batch_op.add_column(sa.Column(_COLUMN, sa.BigInteger(), nullable=True, comment="发起申请的商机ID"))
        if not _index_exists(_TABLE, _INDEX):
            batch_op.create_index(_INDEX, [_COLUMN])
        if not _foreign_key_exists(_TABLE, _FK):
            batch_op.create_foreign_key(_FK, "crm_opportunities", [_COLUMN], ["id"], ondelete="SET NULL")

    op.execute(_CONTRACT_BACKFILL)
    op.execute(_JOURNEY_BACKFILL)


def downgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch_op:
        if _foreign_key_exists(_TABLE, _FK):
            batch_op.drop_constraint(_FK, type_="foreignkey")
        if _index_exists(_TABLE, _INDEX):
            batch_op.drop_index(_INDEX)
        if _column_exists(_TABLE, _COLUMN):
            batch_op.drop_column(_COLUMN)
