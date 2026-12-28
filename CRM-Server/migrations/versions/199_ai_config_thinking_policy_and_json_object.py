"""CRM-323: add crm_ai_config.thinking_policy and migrate legacy json_schema rows to json_object.

Revision ID: 199_ai_config_thinking_policy_and_json_object
Revises: 198_team_shared_view_permission

Upgrade:
- Add ``thinking_policy`` (VARCHAR(24) NOT NULL DEFAULT 'compatible') to ``crm_ai_config`` so
  common non-reasoning models work out of the box without forcing ``reasoning_effort``.
- Migrate all legacy rows whose ``structured_output_mode`` is not ``json_object`` to ``json_object``
  so upgraded teams never hit local strict-schema rejection on the 3.5 agent loop contract.
- Reset existing ``assistant_verified_fingerprint`` and ``assistant_verified_at`` to NULL (Q1=A)
  so upgraded teams stay immediately usable in compatible mode and can click verify once to probe
  thinking-disable acceleration.

Downgrade:
- Drop ``crm_ai_config.thinking_policy``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "199_ai_config_thinking_policy_and_json_object"
down_revision: str | None = "198_team_shared_view_permission"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    cols = sa.inspect(op.get_bind()).get_columns(table_name)
    return any(col["name"] == column_name for col in cols)


def upgrade() -> None:
    if not _table_exists("crm_ai_config"):
        return
    if not _column_exists("crm_ai_config", "thinking_policy"):
        op.add_column(
            "crm_ai_config",
            sa.Column(
                "thinking_policy",
                sa.String(length=24),
                nullable=False,
                server_default="compatible",
                comment="thinking policy: compatible | disable_thinking",
            ),
        )
    if _column_exists("crm_ai_config", "structured_output_mode"):
        op.execute(
            sa.text(
                "UPDATE crm_ai_config "
                "SET structured_output_mode = 'json_object' "
                "WHERE structured_output_mode IS NULL OR structured_output_mode != 'json_object'"
            )
        )
    op.execute(
        sa.text(
            "UPDATE crm_ai_config "
            "SET thinking_policy = 'compatible' "
            "WHERE thinking_policy IS NULL OR thinking_policy = ''"
        )
    )
    if _column_exists("crm_ai_config", "assistant_verified_fingerprint") and _column_exists(
        "crm_ai_config", "assistant_verified_at"
    ):
        op.execute(
            sa.text(
                "UPDATE crm_ai_config "
                "SET assistant_verified_fingerprint = NULL, assistant_verified_at = NULL"
            )
        )


def downgrade() -> None:
    if _column_exists("crm_ai_config", "thinking_policy"):
        op.drop_column("crm_ai_config", "thinking_policy")
