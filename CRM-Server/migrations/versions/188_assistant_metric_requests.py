"""CRM-293: metric registration requests submitted from the assistant."""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "188_assistant_metric_requests"
down_revision: str | None = "187_customer_licenses"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "crm_assistant_metric_requests",
        sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
        sa.Column("public_id", sa.String(64), nullable=False, unique=True),
        sa.Column("team_id", _BIGINT, nullable=False),
        sa.Column("user_id", _BIGINT, nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("definition_text", sa.Text(), nullable=False),
        sa.Column("resource", sa.String(64), nullable=False),
        sa.Column("query_json", sa.JSON(), nullable=False),
        sa.Column("threshold_field", sa.String(64), nullable=True),
        sa.Column("threshold_value", sa.String(200), nullable=True),
        sa.Column("source_conversation_id", _BIGINT, nullable=False),
        sa.Column("source_entry_id", sa.String(64), nullable=False),
        sa.Column("action_id", sa.String(128), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("admin_user_id", _BIGINT, nullable=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
        sa.Column("created_time", sa.DateTime(), nullable=False),
        sa.Column("updated_time", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("team_id", "source_entry_id", "action_id", name="uq_metric_request_action"),
    )
    op.create_index("idx_metric_request_team_status", "crm_assistant_metric_requests", ["team_id", "status", "id"])
    op.create_index("idx_metric_request_user", "crm_assistant_metric_requests", ["team_id", "user_id", "id"])


def downgrade() -> None:
    op.drop_index("idx_metric_request_user", table_name="crm_assistant_metric_requests")
    op.drop_index("idx_metric_request_team_status", table_name="crm_assistant_metric_requests")
    op.drop_table("crm_assistant_metric_requests")
