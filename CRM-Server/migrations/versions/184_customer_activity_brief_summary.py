"""Add one-sentence brief summary to crm_customer_activities (CRM-262).

Upgrade (idempotent, SQLite & MySQL compatible):
- Add nullable `brief_summary VARCHAR(100)` to `crm_customer_activities`.
  Written by the AI structuring step; existing rows stay NULL (no backfill) and
  the timeline falls back to the first sentence of `summary` / `source_content`.

Revision ID: 184_customer_activity_brief_summary
Revises: 183_customer_analysis_indexes
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "184_customer_activity_brief_summary"
down_revision: str | None = "183_customer_analysis_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_customer_activities"
_COLUMN = "brief_summary"


def _has_column(table_name: str, column_name: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table(table_name):
        return False
    return any(col.get("name") == column_name for col in inspector.get_columns(table_name))


def upgrade() -> None:
    if not _has_column(_TABLE, _COLUMN):
        op.add_column(
            _TABLE,
            sa.Column(_COLUMN, sa.String(length=100), nullable=True, comment="一句话摘要"),
        )


def downgrade() -> None:
    if _has_column(_TABLE, _COLUMN):
        op.drop_column(_TABLE, _COLUMN)
