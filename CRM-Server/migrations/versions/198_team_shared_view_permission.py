"""CRM-317: team shared list views management permission.

Revision ID: 198_team_shared_view_permission
Revises: 197_dashboard_advanced_analytics

Upgrade:
- Insert the 「团队视图管理」 (view:team:manage) permission row into `permissions`.
  No existing team's roles are modified directly (ADR 0009): new teams inherit it via
  `team_owner` and `sales_director` templates, while existing teams with `system:config`
  can immediately manage team views and sync role templates on the roles page.

Downgrade deletes the permission row only while no role still references it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "198_team_shared_view_permission"
down_revision: str | None = "197_dashboard_advanced_analytics"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PERMISSION_CODE = "view:team:manage"
PERMISSION_NAME = "团队视图管理"
PERMISSION_DESC = "创建、修改、置顶和删除当前团队的共享列表视图"


def _permission_tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(table) for table in ("permissions", "role_permissions"))


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _permission_tables_present(inspector):
        return

    existing_cols = {column["name"] for column in inspector.get_columns("permissions")}
    cols = ["name", "code", "resource", "action", "scope"]
    vals = [":name", ":code", "'view'", "'team'", "'manage'"]
    params: dict[str, object] = {"name": PERMISSION_NAME, "code": PERMISSION_CODE}

    if "description" in existing_cols:
        cols.append("description")
        vals.append(":description")
        params["description"] = PERMISSION_DESC
    if "is_active" in existing_cols:
        cols.append("is_active")
        vals.append("1")

    exists = connection.execute(
        sa.text("SELECT 1 FROM permissions WHERE code = :code"),
        {"code": PERMISSION_CODE},
    ).first()
    if exists is None:
        connection.execute(
            sa.text(f"INSERT INTO permissions ({', '.join(cols)}) VALUES ({', '.join(vals)})"),
            params,
        )


def downgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _permission_tables_present(inspector):
        return

    connection.execute(
        sa.text(
            """
            DELETE FROM permissions
            WHERE code = :code
              AND NOT EXISTS (
                  SELECT 1 FROM role_permissions rp WHERE rp.permission_id = permissions.id
              )
            """
        ),
        {"code": PERMISSION_CODE},
    )
