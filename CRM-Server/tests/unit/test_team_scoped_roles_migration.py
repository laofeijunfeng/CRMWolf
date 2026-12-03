"""Regression coverage for revision 180: global roles -> per-team roles (CRM-232)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

MIGRATION_PATH = Path(__file__).resolve().parents[2] / "migrations/versions/180_team_scoped_roles.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("team_scoped_roles_180", MIGRATION_PATH)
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
            "CREATE TABLE teams (id INTEGER PRIMARY KEY)",
            "CREATE TABLE permissions (id INTEGER PRIMARY KEY, code VARCHAR(100) NOT NULL)",
            """CREATE TABLE roles (
                id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL, code VARCHAR(50) NOT NULL, description TEXT
            )""",
            "CREATE UNIQUE INDEX ix_roles_name ON roles (name)",
            "CREATE UNIQUE INDEX ix_roles_code ON roles (code)",
            "CREATE TABLE role_permissions (role_id INTEGER NOT NULL, permission_id INTEGER NOT NULL)",
            "CREATE TABLE user_roles (user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, team_id INTEGER NOT NULL)",
            "CREATE TABLE crm_approval_flows (id INTEGER PRIMARY KEY, team_id INTEGER)",
            """CREATE TABLE crm_approval_nodes (
                id INTEGER PRIMARY KEY, team_id INTEGER, flow_id INTEGER NOT NULL,
                approver_roles TEXT, approver_users TEXT
            )""",
            "INSERT INTO teams (id) VALUES (1), (2)",
            "INSERT INTO permissions (id, code) VALUES (1, 'customer:view:all'), (2, 'permission:manage'), (3, 'x:custom')",
            """INSERT INTO roles (id, name, code, description) VALUES
                (1, '团队所有者', 'TEAM_ADMIN', NULL), (3, '销售', 'SALES_MEMBER', NULL),
                (5, '助手操作员', 'ASSISTANT_COMMAND_OPERATOR', NULL)""",
            "INSERT INTO role_permissions VALUES (1, 1), (1, 2), (3, 1), (5, 3)",
            # Both teams share the global 销售 role; only team 2 uses the unmapped assistant role.
            "INSERT INTO user_roles VALUES (10, 1, 1), (11, 3, 1), (20, 3, 2), (21, 5, 2)",
            "INSERT INTO crm_approval_flows (id, team_id) VALUES (100, 1), (200, 2)",
            """INSERT INTO crm_approval_nodes VALUES
                (1, NULL, 100, '["SALES_MEMBER","TEAM_ADMIN","GHOST"]', '[{"user_id":11,"role":"SALES_MEMBER"}]'),
                (2, 2, 200, '["ASSISTANT_COMMAND_OPERATOR"]', '[{"user_id":99,"role":"GHOST"}]')""",
        ):
            conn.exec_driver_sql(ddl)


def _roles(conn: sa.Connection) -> dict[tuple[int, str | None, str], int]:
    rows = conn.exec_driver_sql("SELECT id, team_id, template_key, name FROM roles").fetchall()
    return {(team_id, key, name): role_id for role_id, team_id, key, name in rows}


def _codes(conn: sa.Connection, role_id: int) -> set[str]:
    rows = conn.exec_driver_sql(
        "SELECT p.code FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id WHERE rp.role_id = ?",
        (role_id,),
    )
    return {row[0] for row in rows}


def test_upgrade_gives_each_team_its_own_roles_and_remaps_references():
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)

    _run(engine, "upgrade")

    with engine.connect() as conn:
        roles = _roles(conn)
        team1 = {key for team, key, _ in roles if team == 1}
        team2 = {key for team, key, _ in roles if team == 2}
        assert team1 == {"team_owner", "sales", "presales", "delivery", "exec_readonly"}
        assert team2 == team1 | {None}  # unmapped role copied only where used
        sales1, sales2 = roles[(1, "sales", "销售")], roles[(2, "sales", "销售")]
        assert sales1 != sales2
        assert _codes(conn, sales1) == _codes(conn, sales2) == {"customer:view:all"}
        owner1 = roles[(1, "team_owner", "团队所有者")]
        assert _codes(conn, owner1) == {"customer:view:all", "permission:manage"}
        assistant2 = roles[(2, None, "助手操作员")]
        assert _codes(conn, assistant2) == {"x:custom"}
        synced = conn.exec_driver_sql("SELECT template_synced_codes FROM roles WHERE id = ?", (owner1,)).scalar()
        assert json.loads(synced) == ["customer:view:all", "permission:manage"]

        assert set(conn.exec_driver_sql("SELECT user_id, role_id, team_id FROM user_roles")) == {
            (10, owner1, 1), (11, sales1, 1), (20, sales2, 2), (21, assistant2, 2),
        }
        nodes = {
            node_id: (json.loads(r), json.loads(u))
            for node_id, r, u in conn.exec_driver_sql("SELECT id, approver_roles, approver_users FROM crm_approval_nodes")
        }
        assert nodes[1] == ([sales1, owner1], [{"user_id": 11, "role_id": sales1}])
        assert nodes[2] == ([assistant2], [])
        assert "code" not in {c["name"] for c in sa.inspect(conn).get_columns("roles")}

    # Same name in two teams is allowed; duplicate within a team is not.
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO roles (team_id, name) VALUES (1, '自定义'), (2, '自定义')")
    with engine.begin() as conn:
        try:
            conn.exec_driver_sql("INSERT INTO roles (team_id, name) VALUES (1, '自定义')")
        except sa.exc.IntegrityError:
            pass
        else:
            raise AssertionError("duplicate role name within a team must be rejected")


def test_downgrade_collapses_team_copies_back_to_global_roles():
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    _run(engine, "upgrade")

    _run(engine, "downgrade")

    with engine.connect() as conn:
        codes = dict(conn.exec_driver_sql("SELECT code, id FROM roles").fetchall())
        assert {"TEAM_ADMIN", "SALES_MEMBER"} <= set(codes)
        assert len(codes) == conn.exec_driver_sql("SELECT COUNT(*) FROM roles").scalar()
        sales = codes["SALES_MEMBER"]
        assert {(u, r) for u, r, _ in conn.exec_driver_sql("SELECT * FROM user_roles") if u in (11, 20)} == {
            (11, sales), (20, sales),
        }
        roles, users = conn.exec_driver_sql(
            "SELECT approver_roles, approver_users FROM crm_approval_nodes WHERE id = 1"
        ).one()
        assert json.loads(roles) == ["SALES_MEMBER", "TEAM_ADMIN"]
        assert json.loads(users) == [{"user_id": 11, "role": "SALES_MEMBER"}]


def test_upgrade_copies_custom_role_referenced_only_in_approval_nodes_and_warns_on_unresolvable(caplog):
    engine = sa.create_engine("sqlite:///:memory:")
    _seed(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO roles (id, name, code, description) VALUES (6, '法务审批人', 'LEGAL_APPROVER', NULL)"
        )
        conn.exec_driver_sql("INSERT INTO role_permissions VALUES (6, 3)")
        # Team 1 has 0 user_roles for LEGAL_APPROVER, but references it in an approval node.
        conn.exec_driver_sql(
            "INSERT INTO crm_approval_nodes VALUES "
            "(3, 1, 100, '[\"LEGAL_APPROVER\"]', '[{\"user_id\":15,\"role\":\"LEGAL_APPROVER\"}]')"
        )
    with caplog.at_level("WARNING", logger="alembic.runtime.migration"):
        _run(engine, "upgrade")

    with engine.connect() as conn:
        roles = _roles(conn)
        assert (1, None, "法务审批人") in roles
        assert (2, None, "法务审批人") not in roles
        legal1 = roles[(1, None, "法务审批人")]
        assert _codes(conn, legal1) == {"x:custom"}
        node_roles, node_users = conn.exec_driver_sql(
            "SELECT approver_roles, approver_users FROM crm_approval_nodes WHERE id = 3"
        ).one()
        assert json.loads(node_roles) == [legal1]
        assert json.loads(node_users) == [{"user_id": 15, "role_id": legal1}]

    assert any("unresolvable" in record.getMessage() and "GHOST" in record.getMessage() for record in caplog.records)
