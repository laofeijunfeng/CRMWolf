"""CRM-313: unified data dashboards center tables and legacy sales_dashboard permission cleanup.

Revision ID: 195_data_dashboards
Revises: 194_assistant_uncovered_flow

Upgrade:
- Create ``crm_dashboards``, ``crm_dashboard_widgets``, ``crm_dashboard_shares``,
  ``crm_dashboard_user_pins``, and ``crm_chart_templates`` (all team-scoped with ``team_id``).
- Remove retired ``sales_dashboard:view:own``, ``sales_dashboard:view:team``, and
  ``sales_dashboard:view:all`` permission grants and rows (Q1=A: all team members enter Data
  Dashboards while each widget enforces its own business object view permissions; team sharing
  and team templates are gated by role ``template_key``).

Downgrade:
- Drops the 5 dashboard tables and restores the 3 retired ``sales_dashboard:view:*`` permission rows
  if missing (existing role grants removed during upgrade are not automatically restored).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "195_data_dashboards"
down_revision: str | None = "194_assistant_uncovered_flow"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")

_RETIRED_PERMISSION_ROWS: tuple[tuple[str, str, str, str], ...] = (
    ("sales_dashboard:view:own", "查看自己的销售看板", "own", "只看自己的业绩与销售漏斗"),
    ("sales_dashboard:view:team", "查看团队销售看板", "team", "查看所在团队的业绩与销售漏斗"),
    ("sales_dashboard:view:all", "查看全部销售看板", "all", "查看全部成员的业绩与销售漏斗"),
)


def _table_exists(table_name: str) -> bool:
    return table_name in sa.inspect(op.get_bind()).get_table_names()


def _permission_tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(name) for name in ("permissions", "role_permissions"))


def upgrade() -> None:
    if not _table_exists("crm_dashboards"):
        op.create_table(
            "crm_dashboards",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("is_system_preset", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("preset_key", sa.String(64), nullable=True),
            sa.Column("team_access", sa.String(16), nullable=False, server_default="none"),
            sa.Column("owner_id", _BIGINT, nullable=False),
            sa.Column("default_filters_json", sa.JSON(), nullable=True),
            sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.Column("updated_time", sa.DateTime(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
        )
        op.create_index("idx_crm_dashboards_team_deleted", "crm_dashboards", ["team_id", "deleted_at"])
        op.create_index("idx_crm_dashboards_team_owner", "crm_dashboards", ["team_id", "owner_id"])
        op.create_index("idx_crm_dashboards_team_preset", "crm_dashboards", ["team_id", "preset_key"])

    if not _table_exists("crm_dashboard_widgets"):
        op.create_table(
            "crm_dashboard_widgets",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column(
                "dashboard_id",
                _BIGINT,
                sa.ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("title", sa.String(120), nullable=False),
            sa.Column("widget_kind", sa.String(16), nullable=False, server_default="chart"),
            sa.Column("chart_type", sa.String(24), nullable=False, server_default="bar"),
            sa.Column("config_json", sa.JSON(), nullable=False),
            sa.Column("row_index", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("col_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("col_span", sa.Integer(), nullable=False, server_default=sa.text("6")),
            sa.Column("height_px", sa.Integer(), nullable=True),
            sa.Column("source_template_key", sa.String(80), nullable=True),
            sa.Column("created_by", _BIGINT, nullable=False),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.Column("updated_time", sa.DateTime(), nullable=False),
        )
        op.create_index(
            "idx_crm_dashboard_widgets_board_pos",
            "crm_dashboard_widgets",
            ["dashboard_id", "row_index", "col_order"],
        )
        op.create_index("idx_crm_dashboard_widgets_team", "crm_dashboard_widgets", ["team_id"])

    if not _table_exists("crm_dashboard_shares"):
        op.create_table(
            "crm_dashboard_shares",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column(
                "dashboard_id",
                _BIGINT,
                sa.ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("user_id", _BIGINT, nullable=False),
            sa.Column("access_level", sa.String(16), nullable=False, server_default="view"),
            sa.Column("granted_by", _BIGINT, nullable=False),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.Column("updated_time", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("team_id", "dashboard_id", "user_id", name="uq_crm_dashboard_share_member"),
        )
        op.create_index("idx_crm_dashboard_shares_team_user", "crm_dashboard_shares", ["team_id", "user_id"])

    if not _table_exists("crm_dashboard_user_pins"):
        op.create_table(
            "crm_dashboard_user_pins",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("user_id", _BIGINT, nullable=False),
            sa.Column(
                "dashboard_id",
                _BIGINT,
                sa.ForeignKey("crm_dashboards.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("is_pinned", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("team_id", "user_id", "dashboard_id", name="uq_crm_dashboard_user_pin"),
        )
        op.create_index(
            "idx_crm_dashboard_pins_team_user_order",
            "crm_dashboard_user_pins",
            ["team_id", "user_id", "sort_order"],
        )

    if not _table_exists("crm_chart_templates"):
        op.create_table(
            "crm_chart_templates",
            sa.Column("id", _BIGINT, primary_key=True, autoincrement=True),
            sa.Column("public_id", sa.String(64), nullable=False, unique=True),
            sa.Column("team_id", _BIGINT, nullable=False),
            sa.Column("name", sa.String(120), nullable=False),
            sa.Column("description", sa.String(255), nullable=True),
            sa.Column("category", sa.String(40), nullable=False, server_default="custom"),
            sa.Column("scope", sa.String(16), nullable=False, server_default="personal"),
            sa.Column("chart_type", sa.String(24), nullable=False, server_default="bar"),
            sa.Column("config_json", sa.JSON(), nullable=False),
            sa.Column("owner_id", _BIGINT, nullable=False),
            sa.Column("created_time", sa.DateTime(), nullable=False),
            sa.Column("updated_time", sa.DateTime(), nullable=False),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
        )
        op.create_index(
            "idx_crm_chart_templates_team_scope",
            "crm_chart_templates",
            ["team_id", "scope", "deleted_at"],
        )
        op.create_index(
            "idx_crm_chart_templates_team_owner",
            "crm_chart_templates",
            ["team_id", "owner_id", "deleted_at"],
        )

    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if _permission_tables_present(inspector):
        retired_codes = [code for code, _, _, _ in _RETIRED_PERMISSION_ROWS]
        rows = connection.execute(
            sa.text("SELECT id FROM permissions WHERE code IN :codes").bindparams(
                sa.bindparam("codes", expanding=True)
            ),
            {"codes": retired_codes},
        ).fetchall()
        perm_ids = [int(row[0]) for row in rows]
        if perm_ids:
            connection.execute(
                sa.text("DELETE FROM role_permissions WHERE permission_id IN :ids").bindparams(
                    sa.bindparam("ids", expanding=True)
                ),
                {"ids": perm_ids},
            )
            connection.execute(
                sa.text("DELETE FROM permissions WHERE id IN :ids").bindparams(
                    sa.bindparam("ids", expanding=True)
                ),
                {"ids": perm_ids},
            )


def downgrade() -> None:
    for table in (
        "crm_chart_templates",
        "crm_dashboard_user_pins",
        "crm_dashboard_shares",
        "crm_dashboard_widgets",
        "crm_dashboards",
    ):
        if _table_exists(table):
            op.drop_table(table)

    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if _permission_tables_present(inspector):
        has_active = "is_active" in {col["name"] for col in inspector.get_columns("permissions")}
        has_desc = "description" in {col["name"] for col in inspector.get_columns("permissions")}
        for code, name, scope, desc in _RETIRED_PERMISSION_ROWS:
            exists = connection.execute(
                sa.text("SELECT 1 FROM permissions WHERE code = :code"), {"code": code}
            ).first()
            if exists is not None:
                continue
            cols = ["name", "code", "resource", "action", "scope"]
            vals = [":name", ":code", "'sales_dashboard'", "'view'", ":scope"]
            params: dict[str, object] = {"name": name, "code": code, "scope": scope}
            if has_desc:
                cols.append("description")
                vals.append(":desc")
                params["desc"] = desc
            if has_active:
                cols.append("is_active")
                vals.append("1")
            connection.execute(
                sa.text(f"INSERT INTO permissions ({', '.join(cols)}) VALUES ({', '.join(vals)})"),
                params,
            )
