"""CRM-316: global quick search index and user recent views tables.

Revision ID: 195_global_search
Revises: 194_assistant_uncovered_flow

Upgrade creates ``crm_global_search_entries`` and ``crm_user_recent_views`` with team-scoped
indexes and backfills existing customers, contacts, opportunities, non-deleted contracts, and
invoice applications. Every DDL check is schema-inspected so reruns are idempotent on both
MySQL 8 and SQLite.

Downgrade drops both newly created tables (no existing CRM business tables are modified).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

from app.services.global_search_index import backfill_global_search_index

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "195_global_search"
down_revision: str | None = "194_assistant_uncovered_flow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_SEARCH_TABLE = "crm_global_search_entries"
_RECENT_TABLE = "crm_user_recent_views"
_BIGINT_PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _index_exists(table_name: str, index_name: str) -> bool:
    return any(idx["name"] == index_name for idx in sa.inspect(op.get_bind()).get_indexes(table_name))


def upgrade() -> None:
    if not _table_exists(_SEARCH_TABLE):
        op.create_table(
            _SEARCH_TABLE,
            sa.Column("id", _BIGINT_PK, primary_key=True, autoincrement=True),
            sa.Column("team_id", sa.BigInteger(), nullable=False),
            sa.Column("entity_type", sa.String(32), nullable=False),
            sa.Column("entity_id", sa.BigInteger(), nullable=False),
            sa.Column("entity_public_id", sa.String(64), nullable=True),
            sa.Column("customer_id", sa.BigInteger(), nullable=True),
            sa.Column("owner_id", sa.String(100), nullable=True),
            sa.Column("applicant_id", sa.String(100), nullable=True),
            sa.Column("primary_text", sa.String(255), nullable=False),
            sa.Column("secondary_text", sa.String(255), nullable=True),
            sa.Column("code_text", sa.String(255), nullable=True),
            sa.Column("alias_text", sa.Text(), nullable=True),
            sa.Column("pinyin_full", sa.Text(), nullable=True),
            sa.Column("pinyin_initials", sa.String(512), nullable=True),
            sa.Column("secondary_pinyin_full", sa.Text(), nullable=True),
            sa.Column("secondary_pinyin_initials", sa.String(512), nullable=True),
            sa.Column("alias_pinyin_full", sa.Text(), nullable=True),
            sa.Column("alias_pinyin_initials", sa.String(512), nullable=True),
            sa.Column("activity_at", sa.DateTime(), nullable=True),
            sa.Column("updated_time", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("team_id", "entity_type", "entity_id", name="uq_global_search_entity"),
        )
    if _table_exists(_SEARCH_TABLE):
        for idx_name, cols in (
            ("idx_global_search_team_type", ["team_id", "entity_type"]),
            ("idx_global_search_team_customer", ["team_id", "customer_id"]),
            ("idx_global_search_team_activity", ["team_id", "activity_at"]),
        ):
            if not _index_exists(_SEARCH_TABLE, idx_name):
                op.create_index(idx_name, _SEARCH_TABLE, cols)

    if not _table_exists(_RECENT_TABLE):
        op.create_table(
            _RECENT_TABLE,
            sa.Column("id", _BIGINT_PK, primary_key=True, autoincrement=True),
            sa.Column("team_id", sa.BigInteger(), nullable=False),
            sa.Column("user_id", sa.BigInteger(), nullable=False),
            sa.Column("entity_type", sa.String(32), nullable=False),
            sa.Column("entity_id", sa.String(64), nullable=False),
            sa.Column("viewed_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("team_id", "user_id", "entity_type", "entity_id", name="uq_user_recent_view"),
        )
    if _table_exists(_RECENT_TABLE) and not _index_exists(_RECENT_TABLE, "idx_user_recent_views_lookup"):
        op.create_index("idx_user_recent_views_lookup", _RECENT_TABLE, ["team_id", "user_id", "viewed_at"])

    backfill_global_search_index(op.get_bind())


def downgrade() -> None:
    if _table_exists(_RECENT_TABLE):
        op.drop_table(_RECENT_TABLE)
    if _table_exists(_SEARCH_TABLE):
        op.drop_table(_SEARCH_TABLE)
