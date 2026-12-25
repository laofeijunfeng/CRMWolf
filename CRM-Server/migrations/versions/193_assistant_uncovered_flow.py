"""CRM-307: uncovered-questions workflow columns/index and trace-export entry index.

Revision ID: 193_assistant_uncovered_flow
Revises: 192_deal_journey_completion_realign

Upgrade adds structured tags, workflow status (backfilled to ``OPEN`` for existing rows) and resolution
fields to ``crm_assistant_uncovered_questions``, plus ``idx_assistant_uncovered_team_status_time`` for
filtered admin listing and ``idx_assistant_entry_team_created`` on ``crm_assistant_conversation_entries``
for team-wide time-range trace export without scanning by user_id. Every step inspects the schema first
so reruns are idempotent on both MySQL 8 and SQLite.

Downgrade drops the added indexes and columns (note: workflow status/resolution data on uncovered rows
is discarded on downgrade; original reason/detail/created_time rows remain intact).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "193_assistant_uncovered_flow"
down_revision: str | None = "192_deal_journey_completion_realign"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UNCOVERED_TABLE = "crm_assistant_uncovered_questions"
_ENTRY_TABLE = "crm_assistant_conversation_entries"
_IDX_UNCOVERED_STATUS = "idx_assistant_uncovered_team_status_time"
_IDX_ENTRY_EXPORT = "idx_assistant_entry_team_created"

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

_NEW_COLUMNS: tuple[tuple[str, sa.Column[object]], ...] = (
    ("tags_json", sa.Column("tags_json", sa.JSON(), nullable=True)),
    ("status", sa.Column("status", sa.String(20), nullable=False, server_default="OPEN")),
    ("resolution_kind", sa.Column("resolution_kind", sa.String(20), nullable=True)),
    ("resolution_ref", sa.Column("resolution_ref", sa.String(128), nullable=True)),
    ("resolution_case", sa.Column("resolution_case", sa.String(128), nullable=True)),
    ("resolution_note", sa.Column("resolution_note", sa.Text(), nullable=True)),
    ("handler_user_id", sa.Column("handler_user_id", _BIGINT, nullable=True)),
    ("updated_time", sa.Column("updated_time", sa.DateTime(), nullable=True)),
    ("resolved_time", sa.Column("resolved_time", sa.DateTime(), nullable=True)),
)


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_names(table_name: str) -> set[str]:
    return {col["name"] for col in sa.inspect(op.get_bind()).get_columns(table_name)}


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(idx["name"] == index_name for idx in sa.inspect(op.get_bind()).get_indexes(table_name))


def upgrade() -> None:
    if _table_exists(_UNCOVERED_TABLE):
        existing = _column_names(_UNCOVERED_TABLE)
        for name, column in _NEW_COLUMNS:
            if name not in existing:
                op.add_column(_UNCOVERED_TABLE, column)
        op.execute(sa.text(f"UPDATE {_UNCOVERED_TABLE} SET status = 'OPEN' WHERE status IS NULL OR status = ''"))
        if not _index_exists(_UNCOVERED_TABLE, _IDX_UNCOVERED_STATUS):
            op.create_index(_IDX_UNCOVERED_STATUS, _UNCOVERED_TABLE, ["team_id", "status", "created_time"])

    if _table_exists(_ENTRY_TABLE) and not _index_exists(_ENTRY_TABLE, _IDX_ENTRY_EXPORT):
        op.create_index(_IDX_ENTRY_EXPORT, _ENTRY_TABLE, ["team_id", "created_time", "id"])


def downgrade() -> None:
    if _table_exists(_ENTRY_TABLE) and _index_exists(_ENTRY_TABLE, _IDX_ENTRY_EXPORT):
        op.drop_index(_IDX_ENTRY_EXPORT, table_name=_ENTRY_TABLE)

    if _table_exists(_UNCOVERED_TABLE):
        if _index_exists(_UNCOVERED_TABLE, _IDX_UNCOVERED_STATUS):
            op.drop_index(_IDX_UNCOVERED_STATUS, table_name=_UNCOVERED_TABLE)
        existing = _column_names(_UNCOVERED_TABLE)
        to_drop = [name for name, _ in reversed(_NEW_COLUMNS) if name in existing]
        if to_drop:
            with op.batch_alter_table(_UNCOVERED_TABLE) as batch_op:
                for name in to_drop:
                    batch_op.drop_column(name)
