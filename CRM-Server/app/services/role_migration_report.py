"""Post-migration inspection report for CRM-227 / CRM-233 role & approval migration.

Produces two actionable lists for operators:
1. ``q2_invoice_affected_roles``: roles that hold ``customer:view:own`` or ``customer:view:all``
   but do NOT hold ``invoice:view:own`` or ``invoice:view:all`` (Q2 tightened invoice visibility
   without auto-granting ``invoice:*``).
2. ``unresolvable_approval_nodes``: approval nodes with missing team scope, invalid/cross-team/
   dangling role references, stripped references during migration, or no remaining configured
   approvers on active approval nodes.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Sequence
import sqlalchemy as sa

CUSTOMER_VIEW_CODES: tuple[str, ...] = ("customer:view:own", "customer:view:all")
INVOICE_VIEW_CODES: tuple[str, ...] = ("invoice:view:own", "invoice:view:all")


def _json_list(raw: object) -> list[Any]:
    if raw is None:
        return []
    value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    return value if isinstance(value, list) else []


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _column_names(inspector: sa.Inspector, table: str) -> set[str]:
    if not inspector.has_table(table):
        return set()
    return {col["name"] for col in inspector.get_columns(table)}


def _collect_q2_invoice_affected_roles(
    connection: sa.Connection,
    inspector: sa.Inspector,
) -> list[dict[str, Any]]:
    if not all(inspector.has_table(t) for t in ("roles", "role_permissions", "permissions")):
        return []

    role_cols = _column_names(inspector, "roles")
    if "team_id" not in role_cols:
        return []

    team_names: dict[int, str | None] = {}
    team_cols = _column_names(inspector, "teams")
    if "teams" in inspector.get_table_names():
        if "name" in team_cols:
            for tid, tname in connection.execute(sa.text("SELECT id, name FROM teams")):
                team_names[int(tid)] = tname
        else:
            for (tid,) in connection.execute(sa.text("SELECT id FROM teams")):
                team_names[int(tid)] = None

    has_template_key = "template_key" in role_cols
    template_expr = "template_key" if has_template_key else "NULL"
    role_rows = connection.execute(
        sa.text(f"SELECT id, team_id, name, {template_expr} FROM roles ORDER BY team_id, id")
    ).fetchall()

    codes_by_role: dict[int, set[str]] = defaultdict(set)
    for role_id, code in connection.execute(
        sa.text(
            "SELECT rp.role_id, p.code FROM role_permissions rp "
            "JOIN permissions p ON p.id = rp.permission_id"
        )
    ):
        codes_by_role[int(role_id)].add(str(code))

    user_counts: dict[tuple[int, int], int] = defaultdict(int)
    if inspector.has_table("user_roles"):
        for role_id, team_id, cnt in connection.execute(
            sa.text("SELECT role_id, team_id, COUNT(DISTINCT user_id) FROM user_roles GROUP BY role_id, team_id")
        ):
            if role_id is not None and team_id is not None:
                user_counts[(int(role_id), int(team_id))] = int(cnt)

    affected: list[dict[str, Any]] = []
    for role_id, team_id, role_name, template_key in role_rows:
        rid = int(role_id)
        tid = int(team_id)
        codes = codes_by_role.get(rid, set())
        customer_codes = sorted(code for code in CUSTOMER_VIEW_CODES if code in codes)
        has_invoice_view = any(code in codes for code in INVOICE_VIEW_CODES)
        if customer_codes and not has_invoice_view:
            affected.append({
                "team_id": tid,
                "team_name": team_names.get(tid),
                "role_id": rid,
                "role_name": role_name,
                "template_key": template_key,
                "customer_view_codes": customer_codes,
                "user_count": user_counts.get((rid, tid), 0),
            })
    return affected


def _collect_unresolvable_approval_nodes(
    connection: sa.Connection,
    inspector: sa.Inspector,
    stripped_refs: Sequence[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if not (inspector.has_table("crm_approval_nodes") and inspector.has_table("crm_approval_flows")):
        return []

    node_cols = _column_names(inspector, "crm_approval_nodes")
    flow_cols = _column_names(inspector, "crm_approval_flows")
    role_cols = _column_names(inspector, "roles")

    valid_roles_by_team: dict[int, set[int]] = defaultdict(set)
    if inspector.has_table("roles") and "team_id" in role_cols:
        for role_id, team_id in connection.execute(sa.text("SELECT id, team_id FROM roles")):
            if team_id is not None:
                valid_roles_by_team[int(team_id)].add(int(role_id))

    stripped_by_node: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in stripped_refs or ():
        nid = item.get("node_id")
        if _is_strict_int(nid):
            stripped_by_node[int(nid)].append(dict(item))

    node_name_expr = "n.node_name" if "node_name" in node_cols else "NULL"
    node_type_expr = "n.node_type" if "node_type" in node_cols else "NULL"
    flow_name_expr = "f.flow_name" if "flow_name" in flow_cols else "NULL"
    flow_active_expr = "f.is_active" if "is_active" in flow_cols else "1"

    rows = connection.execute(
        sa.text(
            f"SELECT n.id, n.flow_id, COALESCE(n.team_id, f.team_id), "
            f"{flow_name_expr}, {node_name_expr}, {node_type_expr}, {flow_active_expr}, "
            f"n.approver_roles, n.approver_users "
            f"FROM crm_approval_nodes n LEFT JOIN crm_approval_flows f ON f.id = n.flow_id "
            f"ORDER BY COALESCE(n.team_id, f.team_id), n.flow_id, n.id"
        )
    ).fetchall()

    issues: list[dict[str, Any]] = []
    for (
        node_id,
        flow_id,
        team_id,
        flow_name,
        node_name,
        node_type,
        flow_is_active,
        raw_roles,
        raw_users,
    ) in rows:
        nid = int(node_id)
        fid = int(flow_id) if flow_id is not None else None
        tid = int(team_id) if team_id is not None else None
        effective_type = (node_type or "APPROVAL") if isinstance(node_type, str) else "APPROVAL"
        is_active = bool(flow_is_active) if flow_is_active is not None else True

        reasons: list[str] = []
        invalid_roles: list[Any] = []
        invalid_users: list[Any] = []
        valid_role_count = 0
        valid_user_count = 0

        if tid is None:
            reasons.append("missing_team_scope")
            team_role_ids: set[int] = set()
        else:
            team_role_ids = valid_roles_by_team.get(tid, set())

        for ref in _json_list(raw_roles):
            if _is_strict_int(ref) and int(ref) in team_role_ids:
                valid_role_count += 1
            else:
                invalid_roles.append(ref)

        for user in _json_list(raw_users):
            if (
                isinstance(user, dict)
                and _is_strict_int(user.get("role_id"))
                and int(user["role_id"]) in team_role_ids
                and user.get("user_id") is not None
            ):
                valid_user_count += 1
            else:
                invalid_users.append(user)

        if invalid_roles:
            reasons.append("invalid_or_cross_team_approver_roles")
        if invalid_users:
            reasons.append("invalid_or_cross_team_approver_users")

        node_stripped = stripped_by_node.get(nid, [])
        if node_stripped:
            reasons.append("stripped_unresolvable_refs")

        if is_active and effective_type == "APPROVAL" and valid_role_count == 0 and valid_user_count == 0:
            reasons.append("no_configured_approvers")

        if reasons:
            issues.append({
                "node_id": nid,
                "flow_id": fid,
                "flow_name": flow_name,
                "node_name": node_name,
                "node_type": effective_type,
                "team_id": tid,
                "is_active_flow": is_active,
                "reasons": reasons,
                "invalid_approver_roles": invalid_roles,
                "invalid_approver_users": invalid_users,
                "stripped_refs": node_stripped,
            })
    return issues


def build_role_migration_report(
    connection: sa.Connection,
    *,
    stripped_refs: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Inspect post-migration DB state and return structured migration report."""
    inspector = sa.inspect(connection)
    q2_roles = _collect_q2_invoice_affected_roles(connection, inspector)
    unresolvable_nodes = _collect_unresolvable_approval_nodes(
        connection, inspector, stripped_refs=stripped_refs
    )
    stripped_count = len(stripped_refs or ())
    return {
        "summary": {
            "q2_invoice_affected_role_count": len(q2_roles),
            "q2_invoice_affected_user_assignments": sum(int(item["user_count"]) for item in q2_roles),
            "unresolvable_approval_node_count": len(unresolvable_nodes),
            "stripped_ref_count": stripped_count,
        },
        "q2_invoice_affected_roles": q2_roles,
        "unresolvable_approval_nodes": unresolvable_nodes,
    }


def format_role_migration_report_markdown(report: dict[str, Any]) -> str:
    """Render migration report as human-readable Markdown for ops & release verification."""
    summary = report["summary"]
    q2_roles = report["q2_invoice_affected_roles"]
    nodes = report["unresolvable_approval_nodes"]
    lines = [
        "# 角色权限体系迁移报告（CRM-227 / CRM-233）",  # noqa: RUF001
        "",
        "## 概览",
        f"- 受 Q2 发票可见性收紧影响的角色数：{summary['q2_invoice_affected_role_count']}",  # noqa: RUF001
        f"- 受 Q2 影响的用户角色分配数：{summary['q2_invoice_affected_user_assignments']}",  # noqa: RUF001
        f"- 需人工确认的审批节点数：{summary['unresolvable_approval_node_count']}",  # noqa: RUF001
        f"- 迁移中清理的不可解析审批引用数：{summary['stripped_ref_count']}",  # noqa: RUF001
        "",
        "## 1. Q2 发票可见性受影响角色（未自动授予 invoice:*）",  # noqa: RUF001
    ]
    if not q2_roles:
        lines.append("无受影响角色。")
    else:
        lines.extend([
            (
                "以下角色拥有客户查看权限但未拥有发票查看权限；升级后将不再仅凭客户可见性查看发票，"  # noqa: RUF001
                "请团队管理员按需手动授予 `invoice:view:own` 或 `invoice:view:all`。"
            ),
            "",
            "| 团队ID | 团队名 | 角色ID | 角色名 | 模板 | 客户查看权限 | 成员数 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for item in q2_roles:
            codes = ", ".join(item["customer_view_codes"])
            lines.append(
                f"| {item['team_id']} | {item['team_name'] or '-'} | {item['role_id']} | "
                f"{item['role_name']} | {item['template_key'] or '自定义'} | `{codes}` | {item['user_count']} |"
            )

    lines.extend(["", "## 2. 无法解析或无有效审批人的审批节点"])
    if not nodes:
        lines.append("无异常审批节点，所有节点角色引用均归属流程所属团队。")  # noqa: RUF001
    else:
        lines.extend([
            "| 团队ID | 流程ID | 流程名 | 节点ID | 节点名 | 节点类型 | 原因 |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for item in nodes:
            reasons = ", ".join(item["reasons"])
            lines.append(
                f"| {item['team_id'] if item['team_id'] is not None else '-'} | "
                f"{item['flow_id'] if item['flow_id'] is not None else '-'} | "
                f"{item['flow_name'] or '-'} | {item['node_id']} | {item['node_name'] or '-'} | "
                f"{item['node_type']} | `{reasons}` |"
            )

    return "\n".join(lines) + "\n"


def format_role_migration_report_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"
