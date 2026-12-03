"""Revision 181: role:view granted to everyone who could already read roles (CRM-234)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

if TYPE_CHECKING:
    from types import ModuleType

MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations/versions/181_role_view_permission.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("role_view_permission_181", MIGRATION_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine: sa.Engine, operation: str) -> None:
    with engine.begin() as connection:
        module = _load()
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, operation)()


def _seed(engine: sa.Engine) -> None:
    with engine.begin() as conn:
        for ddl in (
            """CREATE TABLE permissions (
                id INTEGER PRIMARY KEY, name VARCHAR(100) NOT NULL, code VARCHAR(100) NOT NULL,
                resource VARCHAR(50) NOT NULL, action VARCHAR(50) NOT NULL, scope VARCHAR(50), description TEXT,
                is_active BOOLEAN NOT NULL DEFAULT 1
            )""",
            """CREATE TABLE roles (
                id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL, name VARCHAR(50) NOT NULL,
                template_key VARCHAR(50), template_synced_codes JSON
            )""",
            "CREATE TABLE role_permissions (role_id INTEGER NOT NULL, permission_id INTEGER NOT NULL)",
            """INSERT INTO permissions (id, name, code, resource, action) VALUES
                (1, '管理角色', 'role:manage', 'role', 'manage'),
                (2, '管理权限', 'permission:manage', 'permission', 'manage'),
                (3, '查看所有客户', 'customer:view:all', 'customer', 'view')""",
            # 1 owner whose admin rights were revoked, 2 role manager, 3 permission manager, 4 plain sales.
            """INSERT INTO roles (id, team_id, name, template_key, template_synced_codes) VALUES
                (1, 1, '团队所有者', 'team_owner', '["customer:view:all"]'),
                (2, 1, '角色管理员', NULL, NULL),
                (3, 1, '权限管理员', NULL, NULL),
                (4, 1, '销售', 'sales', '["customer:view:all"]')""",
            "INSERT INTO role_permissions VALUES (1, 3), (2, 1), (3, 2), (4, 3)",
        ):
            conn.exec_driver_sql(ddl)


def _holders(conn: sa.Connection) -> set[int]:
    rows = conn.exec_driver_sql(
        "SELECT rp.role_id FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id"
        " WHERE p.code = 'role:view'"
    )
    return {row[0] for row in rows}


def _baseline(conn: sa.Connection, role_id: int) -> list[str]:
    raw = conn.exec_driver_sql("SELECT template_synced_codes FROM roles WHERE id = ?", (role_id,)).scalar_one()
    return json.loads(raw)


def test_upgrade_grants_role_view_to_owners_and_role_admins_without_pending_sync():
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)

    _run(engine, "upgrade")
    _run(engine, "upgrade")  # idempotent: app startup may already have inserted the row

    with engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT name, resource, action, scope, is_active FROM permissions WHERE code = 'role:view'"
        ).fetchall()
        assert row == [("查看角色", "role", "view", None, 1)]
        assert _holders(conn) == {1, 2, 3}
        assert _baseline(conn, 1) == ["customer:view:all", "role:view"]
        assert _baseline(conn, 4) == ["customer:view:all"]


def test_downgrade_removes_role_view_and_its_grants():
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    _run(engine, "upgrade")

    _run(engine, "downgrade")

    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM permissions WHERE code = 'role:view'").scalar_one() == 0
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM role_permissions").scalar_one() == 4
        assert _baseline(conn, 1) == ["customer:view:all"]
