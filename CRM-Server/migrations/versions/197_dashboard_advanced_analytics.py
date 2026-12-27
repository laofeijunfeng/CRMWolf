"""CRM-314: dashboard advanced analytics snapshots, status transitions, and preset revision.

Revision ID: 197_dashboard_advanced_analytics
Revises: 196_global_search

Upgrade:
- Add ``preset_revision`` column (default 1) to ``crm_dashboards`` so read-only system presets
  upgrade cleanly without modifying user-copied custom dashboards.
- Create ``crm_dashboard_daily_snapshots`` and ``crm_dashboard_snapshot_runs`` for daily
  record-level historical pipeline snapshots (strictly no pre-launch backfilling).
- Create ``crm_dashboard_status_transitions`` for non-opportunity stateful objects
  (lead, contract, payment_plan, invoice).

Downgrade:
- Drops the 3 new tables and ``crm_dashboards.preset_revision``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "197_dashboard_advanced_analytics"
down_revision: str | None = "196_global_search"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _column_exists(table_name: str, column_name: str) -> bool:
    if not _table_exists(table_name):
        return False
    cols = sa.inspect(op.get_bind()).get_columns(table_name)
    return any(col["name"] == column_name for col in cols)


def upgrade() -> None:
    if _table_exists("crm_dashboards") and not _column_exists("crm_dashboards", "preset_revision"):
        op.add_column(
            "crm_dashboards",
            sa.Column("preset_revision", sa.Integer(), nullable=False, server_default=sa.text("1")),
        )

    if not _table_exists("crm_dashboard_daily_snapshots"):
        op.create_table(
            "crm_dashboard_daily_snapshots",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("object_key", sa.String(32), nullable=False),
            sa.Column("snapshot_date", sa.Date(), nullable=False),
            sa.Column("record_id", _BIGINT, nullable=False),
            sa.Column("record_public_id", sa.String(64), nullable=True),
            sa.Column("record_name", sa.String(255), nullable=False),
            sa.Column("customer_id", _BIGINT, nullable=True),
            sa.Column("owner_id", sa.String(64), nullable=True),
            sa.Column("product_id", _BIGINT, nullable=True),
            sa.Column("status_key", sa.String(64), nullable=True),
            sa.Column("status_label", sa.String(64), nullable=True),
            sa.Column("stage_key", sa.String(64), nullable=True),
            sa.Column("stage_label", sa.String(120), nullable=True),
            sa.Column("primary_amount", sa.Numeric(18, 2), nullable=True),
            sa.Column("secondary_amount", sa.Numeric(18, 2), nullable=True),
            sa.Column("attributes_json", sa.JSON(), nullable=True),
            sa.Column("captured_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint(
                "team_id",
                "object_key",
                "snapshot_date",
                "record_id",
                name="uq_dash_daily_snap_row",
            ),
        )
        op.create_index("ix_crm_dashboard_daily_snapshots_team_id", "crm_dashboard_daily_snapshots", ["team_id"])
        op.create_index(
            "idx_dash_daily_snap_status",
            "crm_dashboard_daily_snapshots",
            ["team_id", "object_key", "snapshot_date", "status_key"],
        )
        op.create_index(
            "idx_dash_daily_snap_owner",
            "crm_dashboard_daily_snapshots",
            ["team_id", "object_key", "snapshot_date", "owner_id"],
        )
        op.create_index(
            "idx_dash_daily_snap_product",
            "crm_dashboard_daily_snapshots",
            ["team_id", "object_key", "snapshot_date", "product_id"],
        )

    if not _table_exists("crm_dashboard_snapshot_runs"):
        op.create_table(
            "crm_dashboard_snapshot_runs",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("object_key", sa.String(32), nullable=False),
            sa.Column("snapshot_date", sa.Date(), nullable=False),
            sa.Column("status", sa.String(16), nullable=False, server_default="running"),
            sa.Column("record_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("started_at", sa.DateTime(), nullable=False),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.UniqueConstraint("team_id", "object_key", "snapshot_date", name="uq_dash_snap_run"),
        )
        op.create_index("ix_crm_dashboard_snapshot_runs_team_id", "crm_dashboard_snapshot_runs", ["team_id"])
        op.create_index(
            "idx_dash_snap_run_team_obj_status",
            "crm_dashboard_snapshot_runs",
            ["team_id", "object_key", "status", "snapshot_date"],
        )

    if not _table_exists("crm_dashboard_status_transitions"):
        op.create_table(
            "crm_dashboard_status_transitions",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("object_key", sa.String(32), nullable=False),
            sa.Column("field_key", sa.String(32), nullable=False, server_default="status"),
            sa.Column("record_id", _BIGINT, nullable=False),
            sa.Column("from_value", sa.String(64), nullable=True),
            sa.Column("to_value", sa.String(64), nullable=False),
            sa.Column("occurred_at", sa.DateTime(), nullable=False),
            sa.Column("operator_id", sa.String(64), nullable=True),
        )
        op.create_index("ix_crm_dashboard_status_transitions_team_id", "crm_dashboard_status_transitions", ["team_id"])
        op.create_index(
            "idx_dash_status_trans_team_obj_time",
            "crm_dashboard_status_transitions",
            ["team_id", "object_key", "field_key", "occurred_at"],
        )
        op.create_index(
            "idx_dash_status_trans_record",
            "crm_dashboard_status_transitions",
            ["team_id", "object_key", "record_id", "occurred_at"],
        )


def downgrade() -> None:
    for table in (
        "crm_dashboard_status_transitions",
        "crm_dashboard_snapshot_runs",
        "crm_dashboard_daily_snapshots",
    ):
        if _table_exists(table):
            op.drop_table(table)

    if _column_exists("crm_dashboards", "preset_revision"):
        op.drop_column("crm_dashboards", "preset_revision")
