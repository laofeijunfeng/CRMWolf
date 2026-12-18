"""CRM-294: assistant settings: member preferences, team conventions, saved questions and entry feedback.

Revision ID: 190_assistant_settings
Revises: 189_assistant_multi_conversation

Upgrade:
- Create the four settings tables with their unique keys and indexes.
- Insert the 「维护团队约定」 (assistant:convention:manage:team) permission row. No role is granted it here:
  a new team receives it with the team_owner template, an existing team syncs the template on the roles
  page (ADR 0009).

Downgrade drops the four tables and deletes the permission row only while no role still references it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "190_assistant_settings"
down_revision: str | None = "189_assistant_multi_conversation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
# MySQL TEXT stops at 64 KB, about 21k Chinese characters; MEDIUMTEXT holds 16 MB.
_LONG_TEXT = sa.Text().with_variant(mysql.MEDIUMTEXT, "mysql")

PERMISSION_CODE = "assistant:convention:manage:team"
PERMISSION_NAME = "维护团队约定"


def _permission_tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(table) for table in ("permissions", "role_permissions"))


def upgrade() -> None:
    op.create_table(
        "crm_assistant_user_preferences",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("user_id", _BIGINT, nullable=False),
        sa.Column("role_text", sa.String(500), nullable=False),
        sa.Column("answer_style_text", sa.String(500), nullable=False),
        sa.Column("default_meanings", sa.JSON(), nullable=False),
        sa.Column("feedback_sharing", sa.String(16), nullable=False),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("last_modified_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("team_id", "user_id", name="uq_assistant_user_preference_owner"),
    )
    op.create_table(
        "crm_assistant_team_conventions",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("title", sa.String(100), nullable=False),
        sa.Column("draft_body", _LONG_TEXT, nullable=False),
        sa.Column("published_body", _LONG_TEXT, nullable=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(), nullable=True),
        sa.Column("published_by", _BIGINT, nullable=True),
        sa.Column("created_by", _BIGINT, nullable=False),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("last_modified_time", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "crm_assistant_saved_questions",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("user_id", _BIGINT, nullable=False),
        sa.Column("client_request_id", sa.String(128), nullable=True),
        sa.Column("title", sa.String(60), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("last_modified_time", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "idx_assistant_saved_question_owner",
        "crm_assistant_saved_questions",
        ["team_id", "user_id", "last_modified_time"],
    )
    op.create_table(
        "crm_assistant_entry_feedback",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("user_id", _BIGINT, nullable=False),
        sa.Column("entry_public_id", sa.String(64), nullable=False),
        sa.Column("rating", sa.String(16), nullable=False),
        sa.Column("shared", sa.Boolean(), nullable=False),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "entry_public_id", name="uq_assistant_entry_feedback_entry"),
    )
    _insert_permission()


def _insert_permission() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _permission_tables_present(inspector):
        return
    columns = "name, code, resource, action, scope"
    values = ":name, :code, 'assistant_convention', 'manage', 'team'"
    if "is_active" in {column["name"] for column in inspector.get_columns("permissions")}:
        columns += ", is_active"
        values += ", 1"
    # App startup aligns permission rows with the catalog, so the row may already exist.
    exists = connection.execute(
        sa.text("SELECT 1 FROM permissions WHERE code = :code"), {"code": PERMISSION_CODE}
    ).first()
    if exists is None:
        connection.execute(
            sa.text(f"INSERT INTO permissions ({columns}) VALUES ({values})"),
            {"name": PERMISSION_NAME, "code": PERMISSION_CODE},
        )


def downgrade() -> None:
    op.drop_table("crm_assistant_entry_feedback")
    op.drop_index("idx_assistant_saved_question_owner", table_name="crm_assistant_saved_questions")
    op.drop_table("crm_assistant_saved_questions")
    op.drop_table("crm_assistant_team_conventions")
    op.drop_table("crm_assistant_user_preferences")
    connection = op.get_bind()
    if not _permission_tables_present(sa.inspect(connection)):
        return
    # A role that was granted the permission keeps it: never discard a grant a team made on purpose.
    connection.execute(
        sa.text("""
            DELETE FROM permissions
            WHERE code = :code
              AND NOT EXISTS (SELECT 1 FROM role_permissions rp WHERE rp.permission_id = permissions.id)
        """),
        {"code": PERMISSION_CODE},
    )
