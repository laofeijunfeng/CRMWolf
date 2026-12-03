"""Ensure pre-epic role capability parity (Q5 B) and approval-node team scoping (CRM-233).

Upgrade (idempotent, SQLite & MySQL compatible):
- Backfill permissions that replaced pre-epic role-name checks (CRM-229 / CRM-231) onto existing
  team preset roles (`team_owner`, `sales_director`, `sales`) and keep `template_synced_codes`
  aligned so no spurious pending template diffs appear.
- Backfill `customer:follow_up:own` for any role holding `customer:follow_up:all` to satisfy the
  catalog dependency (`requires=("customer:follow_up:own",)`).
- Q2 rule: NEVER auto-grant `invoice:*` permissions to roles that previously saw invoices only
  through customer visibility; surface affected roles in the migration report instead.
- Verify `crm_approval_nodes` references (`approver_roles`, `approver_users[].role_id`) belong to
  the flow's own team (`COALESCE(node.team_id, flow.team_id)`), stripping any cross-team, dangling,
  or malformed references and emitting a structured migration report.

Downgrade is an intentional no-op: backfilled grants cannot be safely distinguished from
administrator-configured permissions, and stripped cross-team/dangling approval references were
invalid under the team-scoped role model.

Revision ID: 182_role_capability_parity_migration
Revises: 181_role_view_permission
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence
import sqlalchemy as sa
from alembic import op

from app.services.role_migration_report import build_role_migration_report

revision: str = "182_role_capability_parity_migration"
down_revision: str | None = "181_role_view_permission"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

# Permissions that replaced pre-epic hardcoded role-name checks (TEAM_ADMIN / SALES_DIRECTOR / SALES_MEMBER).
# Intentionally excludes `invoice:*` per Q2.
TEMPLATE_PARITY_BACKFILL: dict[str, tuple[str, ...]] = {
    "team_owner": (
        "approval:flow:edit",
        "system:config",
        "lead:view:all",
        "lead:edit:all",
        "lead:assign",
        "customer:view:all",
        "customer:member_manage:all",
        "customer:assign",
        "opportunity:create",
    ),
    "sales_director": (
        "lead:view:all",
        "lead:edit:all",
        "lead:assign",
        "customer:view:all",
        "customer:member_manage:all",
        "customer:assign",
        "opportunity:create",
    ),
    "sales": (
        "opportunity:create",
    ),
}

FOLLOW_UP_ALL = "customer:follow_up:all"
FOLLOW_UP_OWN = "customer:follow_up:own"


def _tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(t) for t in ("permissions", "roles", "role_permissions"))


def _json_list(raw: object) -> list[Any]:
    if raw is None:
        return []
    value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    return value if isinstance(value, list) else []


def _dump(value: list[Any]) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _merge_synced_codes(connection: sa.Connection, role_id: int, raw: object, extra_codes: Sequence[str]) -> None:
    if raw is None or not extra_codes:
        return
    parsed = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    if not isinstance(parsed, list):
        return
    merged = sorted({str(code) for code in parsed} | set(extra_codes))
    if merged != sorted(str(code) for code in parsed):
        connection.execute(
            sa.text("UPDATE roles SET template_synced_codes = :codes WHERE id = :id"),
            {"codes": json.dumps(merged), "id": role_id},
        )


def _backfill_template_parity(connection: sa.Connection, pid_by_code: dict[str, int]) -> int:
    granted_total = 0
    for template_key, codes in TEMPLATE_PARITY_BACKFILL.items():
        present_codes = [code for code in codes if code in pid_by_code]
        if not present_codes:
            continue
        present_pids = [pid_by_code[code] for code in present_codes]
        result = connection.execute(
            sa.text("""
                INSERT INTO role_permissions (role_id, permission_id)
                SELECT r.id, p.id
                FROM roles r
                JOIN permissions p ON p.id IN :pids
                WHERE r.template_key = :template_key
                  AND NOT EXISTS (
                      SELECT 1 FROM role_permissions existing
                      WHERE existing.role_id = r.id AND existing.permission_id = p.id
                  )
            """).bindparams(sa.bindparam("pids", expanding=True)),
            {"template_key": template_key, "pids": present_pids},
        )
        if result.rowcount and result.rowcount > 0:
            granted_total += result.rowcount

        rows = connection.execute(
            sa.text("SELECT id, template_synced_codes FROM roles WHERE template_key = :template_key"),
            {"template_key": template_key},
        ).fetchall()
        for role_id, raw_synced in rows:
            _merge_synced_codes(connection, int(role_id), raw_synced, present_codes)
    return granted_total


def _backfill_follow_up_dependency(connection: sa.Connection, pid_by_code: dict[str, int]) -> int:
    all_pid = pid_by_code.get(FOLLOW_UP_ALL)
    own_pid = pid_by_code.get(FOLLOW_UP_OWN)
    if all_pid is None or own_pid is None:
        return 0
    result = connection.execute(
        sa.text("""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT DISTINCT rp.role_id, :own_pid
            FROM role_permissions rp
            WHERE rp.permission_id = :all_pid
              AND NOT EXISTS (
                  SELECT 1 FROM role_permissions existing
                  WHERE existing.role_id = rp.role_id AND existing.permission_id = :own_pid
              )
        """),
        {"all_pid": all_pid, "own_pid": own_pid},
    )
    rows = connection.execute(
        sa.text("""
            SELECT DISTINCT r.id, r.template_synced_codes
            FROM roles r
            JOIN role_permissions rp ON rp.role_id = r.id
            WHERE rp.permission_id = :all_pid AND r.template_synced_codes IS NOT NULL
        """),
        {"all_pid": all_pid},
    ).fetchall()
    for role_id, raw_synced in rows:
        _merge_synced_codes(connection, int(role_id), raw_synced, (FOLLOW_UP_OWN,))
    return result.rowcount if result.rowcount and result.rowcount > 0 else 0


def _sanitize_approval_nodes(connection: sa.Connection, inspector: sa.Inspector) -> list[dict[str, Any]]:
    if not (inspector.has_table("crm_approval_nodes") and inspector.has_table("crm_approval_flows")):
        return []

    role_team_by_id: dict[int, int] = {}
    valid_roles_by_team: dict[int, set[int]] = defaultdict(set)
    for role_id, team_id in connection.execute(sa.text("SELECT id, team_id FROM roles")):
        if team_id is not None:
            rid, tid = int(role_id), int(team_id)
            role_team_by_id[rid] = tid
            valid_roles_by_team[tid].add(rid)

    rows = connection.execute(
        sa.text("""
            SELECT n.id, n.flow_id, COALESCE(n.team_id, f.team_id), n.approver_roles, n.approver_users
            FROM crm_approval_nodes n
            LEFT JOIN crm_approval_flows f ON f.id = n.flow_id
            ORDER BY n.id
        """)
    ).fetchall()

    stripped: list[dict[str, Any]] = []
    for node_id, flow_id, team_id, raw_roles, raw_users in rows:
        nid = int(node_id)
        fid = int(flow_id) if flow_id is not None else None
        tid = int(team_id) if team_id is not None else None
        team_roles = valid_roles_by_team.get(tid, set()) if tid is not None else set()

        orig_roles = _json_list(raw_roles)
        orig_users = _json_list(raw_users)
        clean_roles: list[int] = []
        clean_users: list[dict[str, Any]] = []
        changed = False

        for ref in orig_roles:
            if _is_strict_int(ref) and int(ref) in team_roles:
                if int(ref) not in clean_roles:
                    clean_roles.append(int(ref))
                else:
                    changed = True
            else:
                changed = True
                if tid is None:
                    reason = "missing_team_scope"
                elif _is_strict_int(ref) and int(ref) in role_team_by_id:
                    reason = "cross_team_role_ref"
                else:
                    reason = "dangling_or_invalid_role_ref"
                stripped.append({
                    "node_id": nid,
                    "flow_id": fid,
                    "team_id": tid,
                    "field": "approver_roles",
                    "ref": ref,
                    "reason": reason,
                })

        for user in orig_users:
            if (
                isinstance(user, dict)
                and _is_strict_int(user.get("role_id"))
                and int(user["role_id"]) in team_roles
                and user.get("user_id") is not None
            ):
                clean_users.append({"user_id": user["user_id"], "role_id": int(user["role_id"])})
            else:
                changed = True
                ref_role_id = user.get("role_id") if isinstance(user, dict) else None
                if tid is None:
                    reason = "missing_team_scope"
                elif _is_strict_int(ref_role_id) and int(ref_role_id) in role_team_by_id:
                    reason = "cross_team_role_ref"
                else:
                    reason = "dangling_or_invalid_role_ref"
                stripped.append({
                    "node_id": nid,
                    "flow_id": fid,
                    "team_id": tid,
                    "field": "approver_users",
                    "ref": user,
                    "reason": reason,
                })

        if changed:
            connection.execute(
                sa.text(
                    "UPDATE crm_approval_nodes SET approver_roles = :roles, approver_users = :users WHERE id = :id"
                ),
                {"roles": _dump(clean_roles), "users": _dump(clean_users), "id": nid},
            )
    return stripped


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return

    pid_by_code = {
        str(code): int(pid)
        for pid, code in connection.execute(sa.text("SELECT id, code FROM permissions")).fetchall()
    }
    backfilled_template = _backfill_template_parity(connection, pid_by_code)
    backfilled_follow_up = _backfill_follow_up_dependency(connection, pid_by_code)
    stripped_refs = _sanitize_approval_nodes(connection, inspector)
    report = build_role_migration_report(connection, stripped_refs=stripped_refs)
    summary = report["summary"]
    has_issues = bool(summary["unresolvable_approval_node_count"] or summary["stripped_ref_count"])
    log_fn = logger.warning if has_issues else logger.info
    log_fn(
        "CRM-233 migration complete: template_grants_added=%d, follow_up_dep_grants_added=%d, "
        "q2_invoice_affected_roles=%d, unresolvable_approval_nodes=%d, stripped_refs=%d",
        backfilled_template,
        backfilled_follow_up,
        summary["q2_invoice_affected_role_count"],
        summary["unresolvable_approval_node_count"],
        summary["stripped_ref_count"],
    )
    if report["unresolvable_approval_nodes"]:
        logger.warning(
            "CRM-233 unresolvable approval nodes: %s",
            json.dumps(report["unresolvable_approval_nodes"], ensure_ascii=False),
        )


def downgrade() -> None:
    # Intentional no-op: see module docstring.
    return
