"""CRM-295: uncovered questions the sales assistant loop reports, behind the weekly report.

Revision ID: 191_assistant_uncovered_questions
Revises: 190_assistant_settings

Upgrade creates ``crm_assistant_uncovered_questions`` with its unique entry key and team-time index. Each step
reads the schema first (works on MySQL 8 and SQLite), so a rerun, or a run that resumes after a crash between the
two steps, changes nothing that already exists.

Downgrade drops the table. Its rows are statistics that nothing else references.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "191_assistant_uncovered_questions"
down_revision: str | None = "190_assistant_settings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "crm_assistant_uncovered_questions"
_UNIQUE = "uq_assistant_uncovered_entry"
_INDEX = "idx_assistant_uncovered_team_time"

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(index["name"] == index_name for index in sa.inspect(op.get_bind()).get_indexes(table_name))


def upgrade() -> None:
    if not _table_exists(_TABLE):
        op.create_table(
            _TABLE,
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("user_id", _BIGINT, nullable=False),
            sa.Column("conversation_id", _BIGINT, nullable=False),
            sa.Column("entry_public_id", sa.String(64), nullable=False),
            sa.Column("reason", sa.String(32), nullable=False),
            sa.Column("detail", sa.Text(), nullable=False),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("team_id", "entry_public_id", name=_UNIQUE),
        )
    if not _index_exists(_TABLE, _INDEX):
        op.create_index(_INDEX, _TABLE, ["team_id", "created_time"])


def downgrade() -> None:
    if _table_exists(_TABLE):
        op.drop_table(_TABLE)
