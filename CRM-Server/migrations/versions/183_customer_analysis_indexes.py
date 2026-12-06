"""Add customer analysis composite index on crm_customer_activities (CRM-253).

Upgrade (idempotent, SQLite & MySQL compatible):
- Create `idx_customer_activity_team_customer_occurred (team_id, customer_id, occurred_at)`
  on `crm_customer_activities` to accelerate customer touchpoint subqueries and rollups.

Revision ID: 183_customer_analysis_indexes
Revises: 182_role_capability_parity_migration
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "183_customer_analysis_indexes"
down_revision: str | None = "182_role_capability_parity_migration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_customer_activities"
_INDEX = "idx_customer_activity_team_customer_occurred"
_COLUMNS = ["team_id", "customer_id", "occurred_at"]


def _has_index(table_name: str, index_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return False
    return any(idx.get("name") == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _has_index(_TABLE, _INDEX):
        op.create_index(_INDEX, _TABLE, _COLUMNS)


def downgrade() -> None:
    if _has_index(_TABLE, _INDEX):
        op.drop_index(_INDEX, table_name=_TABLE)
