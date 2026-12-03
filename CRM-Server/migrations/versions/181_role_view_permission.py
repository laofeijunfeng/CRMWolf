"""Add 「查看角色」 (role:view) for read-only access to the roles page (CRM-234).

Upgrade:
- Insert the role:view permission row.
- Grant it to every role holding role:manage or permission:manage (they could read roles before), and to every
  team-owner role.
- Team-owner roles: add role:view to the template baseline so it is not reported as a pending template update.

Downgrade deletes role:view, its grants and its baseline entries.

Revision ID: 181_role_view_permission
Revises: 180_team_scoped_roles
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "181_role_view_permission"
down_revision: str | None = "180_team_scoped_roles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen snapshot of the new catalog row.
CODE = "role:view"
NAME = "查看角色"
DESCRIPTION = "查看角色列表与各角色的权限配置"
GRANTED_TO_HOLDERS_OF: tuple[str, ...] = ("role:manage", "permission:manage")
TEAM_OWNER = "team_owner"


def _tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(table) for table in ("permissions", "roles", "role_permissions"))


def _has_is_active(inspector: sa.Inspector) -> bool:
    return "is_active" in {column["name"] for column in inspector.get_columns("permissions")}


def _owner_baselines(connection: sa.Connection) -> list[tuple[int, list[str]]]:
    rows = connection.execute(
        sa.text("SELECT id, template_synced_codes FROM roles WHERE template_key = :key"), {"key": TEAM_OWNER}
    )
    baselines = []
    for role_id, raw in rows:
        codes = json.loads(raw) if isinstance(raw, str) else raw
        baselines.append((role_id, list(codes or [])))
    return baselines


def _set_baseline(connection: sa.Connection, role_id: int, codes: list[str]) -> None:
    connection.execute(
        sa.text("UPDATE roles SET template_synced_codes = :codes WHERE id = :id"),
        {"codes": json.dumps(sorted(codes)), "id": role_id},
    )


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    columns = "name, code, resource, action, scope, description"
    values = ":name, :code, 'role', 'view', NULL, :description"
    if _has_is_active(inspector):
        columns += ", is_active"
        values += ", 1"
    exists = connection.execute(sa.text("SELECT 1 FROM permissions WHERE code = :code"), {"code": CODE}).first()
    if exists is None:
        connection.execute(
            sa.text(f"INSERT INTO permissions ({columns}) VALUES ({values})"),
            {"name": NAME, "code": CODE, "description": DESCRIPTION},
        )
    grant = sa.text("""
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT r.id, target.id
        FROM roles r
        JOIN permissions target ON target.code = :code
        WHERE (
            r.template_key = :owner
            OR EXISTS (
                SELECT 1 FROM role_permissions rp JOIN permissions src ON src.id = rp.permission_id
                WHERE rp.role_id = r.id AND src.code IN :holders
            )
        )
          AND NOT EXISTS (
              SELECT 1 FROM role_permissions existing
              WHERE existing.role_id = r.id AND existing.permission_id = target.id
          )
    """).bindparams(sa.bindparam("holders", expanding=True))
    connection.execute(grant, {"code": CODE, "owner": TEAM_OWNER, "holders": list(GRANTED_TO_HOLDERS_OF)})
    for role_id, codes in _owner_baselines(connection):
        if CODE not in codes:
            _set_baseline(connection, role_id, [*codes, CODE])


def downgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    for role_id, codes in _owner_baselines(connection):
        if CODE in codes:
            _set_baseline(connection, role_id, [code for code in codes if code != CODE])
    rows = connection.execute(sa.text("SELECT id FROM permissions WHERE code = :code"), {"code": CODE})
    ids = [row[0] for row in rows]
    for permission_id in ids:
        connection.execute(sa.text("DELETE FROM role_permissions WHERE permission_id = :id"), {"id": permission_id})
        connection.execute(sa.text("DELETE FROM permissions WHERE id = :id"), {"id": permission_id})
