"""End-to-end 176 -> head (177/178/180/181/182) role capability parity & approval routing tests (CRM-233)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType, SimpleNamespace

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.orm import Session

from app.models.approval import ApprovalNode
from app.services.approval_routing import resolve_node_user_ids, validate_node_roles
from app.services.role_migration_report import (
    build_role_migration_report,
    format_role_migration_report_json,
    format_role_migration_report_markdown,
)

VERSIONS_DIR = Path(__file__).resolve().parents[2] / "migrations/versions"
MIGRATION_CHAIN = (
    "177_permission_catalog_cleanup.py",
    "178_split_customer_edit.py",
    "180_team_scoped_roles.py",
    "181_role_view_permission.py",
    "182_role_capability_parity_migration.py",
)


def _load(filename: str) -> ModuleType:
    path = VERSIONS_DIR / filename
    spec = importlib.util.spec_from_file_location(filename.removesuffix(".py"), path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(engine: sa.Engine, filename: str, operation: str = "upgrade") -> None:
    with engine.begin() as connection:
        module = _load(filename)
        module.op = Operations(MigrationContext.configure(connection))
        getattr(module, operation)()


def _seed_176(engine: sa.Engine) -> None:
    """Seed a realistic pre-epic (rev 176) schema with all 4 preset roles, custom roles, and approval flows."""
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE teams (id INTEGER PRIMARY KEY, name VARCHAR(100))",
            """CREATE TABLE permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(100) NOT NULL,
                code VARCHAR(100) NOT NULL UNIQUE,
                resource VARCHAR(50),
                action VARCHAR(50),
                scope VARCHAR(50),
                description TEXT,
                is_active INTEGER DEFAULT 1
            )""",
            """CREATE TABLE roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name VARCHAR(50) NOT NULL,
                code VARCHAR(50) NOT NULL,
                description TEXT
            )""",
            "CREATE UNIQUE INDEX ix_roles_name ON roles (name)",
            "CREATE UNIQUE INDEX ix_roles_code ON roles (code)",
            """CREATE TABLE role_permissions (
                role_id INTEGER NOT NULL,
                permission_id INTEGER NOT NULL
            )""",
            """CREATE TABLE user_roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                role_id INTEGER NOT NULL,
                team_id INTEGER NOT NULL
            )""",
            """CREATE TABLE crm_approval_flows (
                id INTEGER PRIMARY KEY,
                team_id INTEGER,
                flow_name VARCHAR(100),
                is_active INTEGER DEFAULT 1
            )""",
            """CREATE TABLE crm_approval_nodes (
                id INTEGER PRIMARY KEY,
                team_id INTEGER,
                flow_id INTEGER NOT NULL,
                node_name VARCHAR(100),
                node_code VARCHAR(50),
                node_type VARCHAR(20) DEFAULT 'APPROVAL',
                node_order INTEGER DEFAULT 1,
                description TEXT,
                is_archived INTEGER DEFAULT 0,
                created_time DATETIME,
                approver_roles TEXT,
                approver_users TEXT
            )""",
        ):
            conn.exec_driver_sql(ddl)

        conn.exec_driver_sql("INSERT INTO teams (id, name) VALUES (1, '华东团队'), (2, '华南团队')")

        # Seed a representative subset of rev-176 permissions (177 inserts any missing catalog rows).
        pre_epic_perms = [
            ("查看自己的客户", "customer:view:own", "customer", "view", "own"),
            ("查看所有客户", "customer:view:all", "customer", "view", "all"),
            ("编辑自己的客户", "customer:edit:own", "customer", "edit", "own"),
            ("编辑所有客户", "customer:edit:all", "customer", "edit", "all"),
            ("创建客户跟进", "customer:follow_up:create", "customer", "follow_up", "create"),
            ("查看自己的线索", "lead:view:own", "lead", "view", "own"),
            ("查看全部线索", "lead:view:all", "lead", "view", "all"),
            ("查看自己的发票", "invoice:view:own", "invoice", "view", "own"),
            ("查看全部发票", "invoice:view:all", "invoice", "view", "all"),
            ("角色管理", "role:manage", "role", "manage", None),
            ("权限管理", "permission:manage", "permission", "manage", None),
            ("团队看板", "sales_dashboard:view:team", "sales_dashboard", "view", "team"),
            ("待清理旧权限", "legacy:removed:code", "legacy", "removed", "code"),
        ]
        for name, code, resource, action, scope in pre_epic_perms:
            conn.execute(
                sa.text(
                    "INSERT INTO permissions (name, code, resource, action, scope, is_active) "
                    "VALUES (:name, :code, :resource, :action, :scope, 1)"
                ),
                {"name": name, "code": code, "resource": resource, "action": action, "scope": scope},
            )
        pid = dict(conn.execute(sa.text("SELECT code, id FROM permissions")).fetchall())

        conn.exec_driver_sql("""
            INSERT INTO roles (id, name, code, description) VALUES
                (1, '团队管理员', 'TEAM_ADMIN', '原团队管理员'),
                (2, '销售总监', 'SALES_DIRECTOR', '原销售总监'),
                (3, '销售成员', 'SALES_MEMBER', '原销售成员'),
                (4, '财务', 'FINANCE', '原财务'),
                (5, '自定义跟进专员', 'CUSTOM_FOLLOWUP', '仅编辑所有客户的自定义角色'),
                (6, '法务审批人', 'CUSTOM_LEGAL', '仅在审批节点引用的自定义角色')
        """)

        # Intentionally omit CRM-231 role-name-derived grants on TEAM_ADMIN / SALES_DIRECTOR / SALES_MEMBER
        # to verify 182 backfills them, and omit invoice:* on SALES_DIRECTOR / SALES_MEMBER / CUSTOM_FOLLOWUP
        # to verify Q2 does NOT auto-grant invoice:*.
        grants = [
            (1, "customer:view:own"),
            (1, "customer:edit:own"),
            (1, "role:manage"),
            (1, "permission:manage"),
            (1, "invoice:view:all"),
            (1, "legacy:removed:code"),
            (2, "customer:view:own"),
            (2, "customer:edit:all"),
            (2, "sales_dashboard:view:team"),
            (3, "customer:view:own"),
            (3, "customer:edit:own"),
            (3, "customer:follow_up:create"),
            (4, "customer:view:all"),
            (4, "invoice:view:all"),
            # Custom role with customer:edit:all ONLY (no customer:edit:own) + customer:view:all, no invoice:*
            (5, "customer:view:all"),
            (5, "customer:edit:all"),
            # Custom role referenced only in team 2 approval node (0 user_roles)
            (6, "customer:view:own"),
        ]
        for role_id, code in grants:
            conn.execute(
                sa.text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:r, :p)"),
                {"r": role_id, "p": pid[code]},
            )

        # User assignments:
        # Team 1: user 101=TEAM_ADMIN, 102=SALES_DIRECTOR, 103=SALES_MEMBER, 104=FINANCE, 105=CUSTOM_FOLLOWUP
        # Team 2: user 201=TEAM_ADMIN, 203=SALES_MEMBER (note: CUSTOM_LEGAL has 0 user_roles in team 2!)
        conn.exec_driver_sql("""
            INSERT INTO user_roles (user_id, role_id, team_id) VALUES
                (101, 1, 1), (102, 2, 1), (103, 3, 1), (104, 4, 1), (105, 5, 1),
                (201, 1, 2), (203, 3, 2)
        """)

        conn.exec_driver_sql("""
            INSERT INTO crm_approval_flows (id, team_id, flow_name, is_active) VALUES
                (10, 1, '华东合同审批', 1),
                (20, 2, '华南合同审批', 1),
                (30, NULL, '历史系统模板流程', 1)
        """)
        conn.exec_driver_sql("""
            INSERT INTO crm_approval_nodes (
                id, team_id, flow_id, node_name, node_code, node_type, node_order, approver_roles, approver_users
            ) VALUES
                (100, 1, 10, '总监审批', 'n1', 'APPROVAL', 1,
                 '["SALES_DIRECTOR","TEAM_ADMIN"]', '[{"user_id":102,"role":"SALES_DIRECTOR"}]'),
                (101, 1, 10, '财务复核', 'n2', 'APPROVAL', 2, '["FINANCE"]', '[]'),
                (200, 2, 20, '法务审批', 'n1', 'APPROVAL', 1, '["CUSTOM_LEGAL"]', '[]'),
                (201, 2, 20, '坏节点', 'n2', 'APPROVAL', 2, '["UNKNOWN_ROLE"]', '[]'),
                (300, NULL, 30, '无团队节点', 'n1', 'APPROVAL', 1, '["TEAM_ADMIN"]', '[]')
        """)


def _role_map(conn: sa.Connection) -> dict[tuple[int, str | None, str], int]:
    rows = conn.exec_driver_sql("SELECT id, team_id, template_key, name FROM roles").fetchall()
    return {(int(team_id), template_key, str(name)): int(role_id) for role_id, team_id, template_key, name in rows}


def _perm_codes(conn: sa.Connection, role_id: int) -> set[str]:
    rows = conn.exec_driver_sql(
        "SELECT p.code FROM role_permissions rp JOIN permissions p ON p.id = rp.permission_id WHERE rp.role_id = ?",
        (role_id,),
    ).fetchall()
    return {str(row[0]) for row in rows}


def test_176_to_head_preserves_role_capabilities_except_q2_and_routes_approvals():
    engine = sa.create_engine("sqlite:///:memory:")
    _seed_176(engine)

    for migration in MIGRATION_CHAIN:
        _run(engine, migration, "upgrade")

    with engine.connect() as conn:
        roles = _role_map(conn)

        # 1. Preset role capability parity (CRM-231 backfill + 181 role:view + 178 split)
        owner1 = roles[(1, "team_owner", "团队管理员")]
        director1 = roles[(1, "sales_director", "销售总监")]
        sales1 = roles[(1, "sales", "销售成员")]
        finance1 = roles[(1, "finance", "财务")]
        custom_followup1 = roles[(1, None, "自定义跟进专员")]
        custom_legal2 = roles[(2, None, "法务审批人")]

        owner_codes = _perm_codes(conn, owner1)
        assert {
            "approval:flow:edit",
            "system:config",
            "lead:view:all",
            "lead:edit:all",
            "lead:assign",
            "customer:view:all",
            "customer:member_manage:all",
            "customer:assign",
            "opportunity:create",
            "role:view",
        } <= owner_codes
        assert "legacy:removed:code" not in owner_codes

        # template_synced_codes includes backfilled codes so UI shows no false pending diff
        owner_synced = set(json.loads(
            conn.exec_driver_sql("SELECT template_synced_codes FROM roles WHERE id = ?", (owner1,)).scalar()
        ))
        assert {"approval:flow:edit", "system:config", "customer:member_manage:all", "role:view"} <= owner_synced

        director_codes = _perm_codes(conn, director1)
        assert {
            "lead:view:all",
            "lead:edit:all",
            "lead:assign",
            "customer:view:all",
            "opportunity:create",
            "sales_dashboard:view:team",
            "customer:follow_up:all",
            "customer:follow_up:own",
        } <= director_codes
        # Q2: invoice:* MUST NOT be auto-granted
        assert not any(code.startswith("invoice:") for code in director_codes)

        sales_codes = _perm_codes(conn, sales1)
        assert {"customer:view:own", "customer:follow_up:own", "opportunity:create"} <= sales_codes
        assert not any(code.startswith("invoice:") for code in sales_codes)

        finance_codes = _perm_codes(conn, finance1)
        assert {"customer:view:all", "invoice:view:all"} <= finance_codes

        # Custom role with customer:edit:all only -> gets customer:follow_up:all AND customer:follow_up:own dependency
        followup_codes = _perm_codes(conn, custom_followup1)
        assert {"customer:follow_up:all", "customer:follow_up:own", "customer:view:all"} <= followup_codes
        assert not any(code.startswith("invoice:") for code in followup_codes)

        # Custom role referenced only in team 2 approval node is copied into team 2 only
        assert (1, None, "法务审批人") not in roles
        legal_codes = _perm_codes(conn, custom_legal2)
        assert "customer:view:own" in legal_codes
        assert not any(code.startswith("invoice:") for code in legal_codes)

        # 2. Approval nodes: every remaining role_id belongs to flow's own team
        role_team = dict(conn.exec_driver_sql("SELECT id, team_id FROM roles").fetchall())
        node_rows = conn.exec_driver_sql("""
            SELECT n.id, COALESCE(n.team_id, f.team_id), n.approver_roles, n.approver_users
            FROM crm_approval_nodes n LEFT JOIN crm_approval_flows f ON f.id = n.flow_id
        """).fetchall()
        nodes_by_id = {}
        for nid, tid, raw_r, raw_u in node_rows:
            parsed_r = json.loads(raw_r)
            parsed_u = json.loads(raw_u)
            nodes_by_id[nid] = (tid, parsed_r, parsed_u)
            for rid in parsed_r:
                assert isinstance(rid, int) and role_team[rid] == tid
            for item in parsed_u:
                assert isinstance(item["role_id"], int) and role_team[item["role_id"]] == tid

        assert nodes_by_id[100] == (1, [director1, owner1], [{"user_id": 102, "role_id": director1}])
        assert nodes_by_id[101] == (1, [finance1], [])
        assert nodes_by_id[200] == (2, [custom_legal2], [])
        assert nodes_by_id[201] == (2, [], [])
        assert nodes_by_id[300] == (None, [], [])

    # 3. Runtime approval_routing verification: original approvers still resolve identically
    with Session(engine) as db:
        node100 = db.query(ApprovalNode).filter(ApprovalNode.id == 100).one()
        node101 = db.query(ApprovalNode).filter(ApprovalNode.id == 101).one()
        validate_node_roles(
            db,
            [
                SimpleNamespace(
                    approver_roles=node100.approver_roles,
                    approver_users=[SimpleNamespace(**u) for u in node100.approver_users],
                ),
                SimpleNamespace(approver_roles=node101.approver_roles, approver_users=[]),
            ],
            team_id=1,
        )
        assert resolve_node_user_ids(db, node100, team_id=1) == [101, 102]
        assert resolve_node_user_ids(db, node101, team_id=1) == [104]

    # 4. Migration report covers Q2-affected roles and unresolvable approval nodes
    with engine.connect() as conn:
        report = build_role_migration_report(conn)
        affected_role_ids = {item["role_id"] for item in report["q2_invoice_affected_roles"]}
        assert {director1, sales1, custom_followup1, custom_legal2} <= affected_role_ids
        assert finance1 not in affected_role_ids
        assert owner1 not in affected_role_ids

        unresolvable = {item["node_id"]: item["reasons"] for item in report["unresolvable_approval_nodes"]}
        assert "no_configured_approvers" in unresolvable[201]
        assert "missing_team_scope" in unresolvable[300]
        assert 100 not in unresolvable
        assert 101 not in unresolvable
        assert 200 not in unresolvable

        md = format_role_migration_report_markdown(report)
        assert "Q2 发票可见性受影响角色" in md
        assert "坏节点" in md
        parsed_json = json.loads(format_role_migration_report_json(report))
        assert parsed_json["summary"] == report["summary"]


def test_182_sanitizes_cross_team_and_dangling_approval_refs_and_is_idempotent(caplog):
    engine = sa.create_engine("sqlite:///:memory:")
    _seed_176(engine)
    for migration in MIGRATION_CHAIN[:-1]:
        _run(engine, migration, "upgrade")

    # Inject cross-team and dangling refs before running 182 (simulates DB already at 181 with dirty data)
    with engine.begin() as conn:
        roles = _role_map(conn)
        owner1 = roles[(1, "team_owner", "团队管理员")]
        owner2 = roles[(2, "team_owner", "团队管理员")]
        conn.execute(
            sa.text("UPDATE crm_approval_nodes SET approver_roles = :r, approver_users = :u WHERE id = 100"),
            {
                "r": json.dumps([owner1, owner2, 999999, "LEGACY_STR"]),
                "u": json.dumps([{"user_id": 101, "role_id": owner1}, {"user_id": 201, "role_id": owner2}]),
            },
        )

    with caplog.at_level("WARNING", logger="alembic.runtime.migration"):
        _run(engine, "182_role_capability_parity_migration.py", "upgrade")

    with engine.connect() as conn:
        raw_r, raw_u = conn.exec_driver_sql(
            "SELECT approver_roles, approver_users FROM crm_approval_nodes WHERE id = 100"
        ).one()
        assert json.loads(raw_r) == [owner1]
        assert json.loads(raw_u) == [{"user_id": 101, "role_id": owner1}]
        before_grants = set(conn.exec_driver_sql("SELECT role_id, permission_id FROM role_permissions").fetchall())

    assert any("stripped_refs=" in rec.getMessage() for rec in caplog.records)

    # Idempotency: re-running 182 produces identical grants and approval nodes
    _run(engine, "182_role_capability_parity_migration.py", "upgrade")
    with engine.connect() as conn:
        after_grants = set(conn.exec_driver_sql("SELECT role_id, permission_id FROM role_permissions").fetchall())
        assert after_grants == before_grants
        raw_r, raw_u = conn.exec_driver_sql(
            "SELECT approver_roles, approver_users FROM crm_approval_nodes WHERE id = 100"
        ).one()
        assert json.loads(raw_r) == [owner1]
        assert json.loads(raw_u) == [{"user_id": 101, "role_id": owner1}]
