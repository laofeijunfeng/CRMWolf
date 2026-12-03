"""Team-scoped roles + job templates (CRM-232).

Upgrade:
- Give `roles` a `team_id`, a `template_key` and a `template_synced_codes` baseline; drop the global `code`.
- Copy every global role into each team: template roles (TEAM_ADMIN/SALES_DIRECTOR/SALES_MEMBER/FINANCE) into
  every team, other roles only into teams that assign them. Grants are copied, so nobody gains or loses access.
- Create the templates the team still lacks (presales/delivery/exec_readonly) from the frozen snapshot below.
- Point `user_roles` and approval-node approvers (`approver_roles` codes, `approver_users[].role`) at the team copy.
- Delete the global roles.

Downgrade is lossy: per-team copies collapse back into one global role per code (lowest id wins, its grants
keep), custom roles get `R<id>` codes and duplicate names get a `#<id>` suffix.

Revision ID: 180_team_scoped_roles
Revises: 179_customer_relations
"""

import json
import logging
from collections import defaultdict
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "180_team_scoped_roles"
down_revision: str | None = "179_customer_relations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

logger = logging.getLogger("alembic.runtime.migration")

# Global role code -> template key.
CODE_TO_TEMPLATE: dict[str, str] = {
    "TEAM_ADMIN": "team_owner",
    "SALES_DIRECTOR": "sales_director",
    "SALES_MEMBER": "sales",
    "FINANCE": "finance",
}
TEMPLATE_TO_CODE: dict[str, str] = {key: code for code, key in CODE_TO_TEMPLATE.items()}

# Frozen snapshot of the templates no global role covered: (key, name, description, codes).
NEW_TEMPLATES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("presales", "售前", "支持商机与客户技术交流", (
        "customer:view:own", "customer:view:all", "customer:follow_up:own", "customer:contact_manage:own",
        "lead:view:own", "lead:follow_up:create", "opportunity:view:all", "opportunity:edit:own",
        "product:view", "sales_dashboard:view:own",
    )),
    ("delivery", "交付·售后", "跟进合同交付与客户服务", (
        "customer:view:all", "customer:contact_manage:all", "customer:follow_up:own", "customer:follow_up:all",
        "contract:view:all", "follow_up_task:view:all", "product:view",
    )),
    ("exec_readonly", "管理层只读", "只读查看全部业务数据", (
        "customer:view:all", "lead:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all",
        "invoice:view:all", "sales_dashboard:view:all", "follow_up_task:view:all", "product:view",
        "acquisition_source:view", "automation:read",
    )),
)


def _tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(t) for t in ("roles", "user_roles", "role_permissions", "permissions", "teams"))


def _json_list(raw: object) -> list:
    if raw is None:
        return []
    value = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    return value if isinstance(value, list) else []


def _dump(value: list) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _role_table(*, with_code: bool) -> sa.TableClause:
    columns = [
        sa.column("id", sa.Integer), sa.column("name", sa.String), sa.column("description", sa.Text),
        sa.column("team_id", sa.Integer), sa.column("template_key", sa.String),
        sa.column("template_synced_codes", sa.JSON),
    ]
    if with_code:
        columns.append(sa.column("code", sa.String))
    return sa.table("roles", *columns)


def _unique_names(inspector: sa.Inspector, columns: set[str]) -> list[tuple[str, str]]:
    """(kind, name) of single-column unique indexes/constraints on the given `roles` columns."""
    found = [
        ("index", index["name"]) for index in inspector.get_indexes("roles")
        if index.get("unique") and set(index["column_names"]) <= columns and index["name"]
    ]
    seen = {name for _, name in found}
    found += [
        ("unique", constraint["name"]) for constraint in inspector.get_unique_constraints("roles")
        if set(constraint["column_names"]) <= columns and constraint["name"] and constraint["name"] not in seen
    ]
    return found


def _approval_node_role_refs(
    connection: sa.Connection,
    team_ids: set[int],
    global_id_by_code: dict[str, int],
) -> list[tuple[int, int]]:
    """Return (team_id, global_role_id) pairs referenced in approval nodes for valid teams."""
    inspector = sa.inspect(connection)
    if not (inspector.has_table("crm_approval_nodes") and inspector.has_table("crm_approval_flows")):
        return []
    rows = connection.execute(sa.text("""
        SELECT COALESCE(n.team_id, f.team_id), n.approver_roles, n.approver_users
        FROM crm_approval_nodes n LEFT JOIN crm_approval_flows f ON f.id = n.flow_id
    """)).fetchall()
    refs: list[tuple[int, int]] = []
    for team_id, raw_roles, raw_users in rows:
        if team_id not in team_ids:
            continue
        for ref in _json_list(raw_roles):
            if isinstance(ref, str) and ref in global_id_by_code:
                refs.append((team_id, global_id_by_code[ref]))
        for user in _json_list(raw_users):
            if not isinstance(user, dict):
                continue
            ref = user.get("role", user.get("role_id"))
            if isinstance(ref, str) and ref in global_id_by_code:
                refs.append((team_id, global_id_by_code[ref]))
    return refs


def _remap_nodes(connection: sa.Connection, resolve) -> list[dict[str, object]]:
    """Rewrite approver JSON; `resolve(team_id, ref)` returns the new reference or None to drop it."""
    inspector = sa.inspect(connection)
    if not (inspector.has_table("crm_approval_nodes") and inspector.has_table("crm_approval_flows")):
        return []
    rows = connection.execute(sa.text("""
        SELECT n.id, n.flow_id, COALESCE(n.team_id, f.team_id), n.approver_roles, n.approver_users
        FROM crm_approval_nodes n LEFT JOIN crm_approval_flows f ON f.id = n.flow_id
    """)).fetchall()
    unresolvable: list[dict[str, object]] = []
    for node_id, flow_id, team_id, raw_roles, raw_users in rows:
        roles, users = [], []
        for ref in _json_list(raw_roles):
            new = resolve(team_id, ref)
            if new is None:
                reason = "missing_team_scope" if team_id is None else "unknown_role_ref"
                unresolvable.append({
                    "node_id": node_id,
                    "flow_id": flow_id,
                    "team_id": team_id,
                    "field": "approver_roles",
                    "ref": ref,
                    "reason": reason,
                })
                logger.warning(
                    "CRM-233 node %s (flow %s, team %s): dropped unresolvable approver role %r (%s)",
                    node_id, flow_id, team_id, ref, reason,
                )
            elif new not in roles:
                roles.append(new)
        for user in _json_list(raw_users):
            ref = user.get("role", user.get("role_id")) if isinstance(user, dict) else None
            new = resolve(team_id, ref) if ref is not None else None
            if new is None:
                reason = "missing_team_scope" if team_id is None else "unknown_role_ref"
                unresolvable.append({
                    "node_id": node_id,
                    "flow_id": flow_id,
                    "team_id": team_id,
                    "field": "approver_users",
                    "ref": user,
                    "reason": reason,
                })
                logger.warning(
                    "CRM-233 node %s (flow %s, team %s): dropped unresolvable approver user %r (%s)",
                    node_id, flow_id, team_id, user, reason,
                )
                continue
            key = "role_id" if isinstance(new, int) else "role"
            users.append({"user_id": user.get("user_id"), key: new})
        connection.execute(
            sa.text("UPDATE crm_approval_nodes SET approver_roles = :roles, approver_users = :users WHERE id = :id"),
            {"roles": _dump(roles), "users": _dump(users), "id": node_id},
        )
    if unresolvable:
        logger.warning(
            "CRM-233 approval node remap dropped %d unresolvable reference(s): %s",
            len(unresolvable),
            json.dumps(unresolvable, ensure_ascii=False),
        )
    return unresolvable


def _grants(connection: sa.Connection) -> dict[int, set[int]]:
    grants: dict[int, set[int]] = defaultdict(set)
    for role_id, permission_id in connection.execute(sa.text("SELECT role_id, permission_id FROM role_permissions")):
        grants[role_id].add(permission_id)
    return grants


def _grant(connection: sa.Connection, role_id: int, permission_ids: set[int]) -> None:
    if permission_ids:
        connection.execute(
            sa.text("INSERT INTO role_permissions (role_id, permission_id) VALUES (:role_id, :permission_id)"),
            [{"role_id": role_id, "permission_id": pid} for pid in sorted(permission_ids)],
        )


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return

    with op.batch_alter_table("roles") as batch:
        batch.add_column(sa.Column("team_id", sa.Integer(), nullable=True, comment="团队ID"))
        batch.add_column(sa.Column("template_key", sa.String(50), nullable=True, comment="来源岗位模板"))
        batch.add_column(sa.Column("template_synced_codes", sa.JSON(), nullable=True, comment="已同步模板权限码基线"))
    # Team copies reuse global names, so global uniqueness must go before copying.
    stale = _unique_names(sa.inspect(connection), {"name", "code"})
    with op.batch_alter_table("roles") as batch:
        for kind, name in stale:
            if kind == "index":
                batch.drop_index(name)
            else:
                batch.drop_constraint(name, type_="unique")

    globals_ = connection.execute(sa.text("SELECT id, name, code, description FROM roles")).fetchall()
    team_ids = [row[0] for row in connection.execute(sa.text("SELECT id FROM teams ORDER BY id"))]
    team_id_set = set(team_ids)
    global_id_by_code = {row.code: row.id for row in globals_}
    used: dict[int, set[int]] = defaultdict(set)  # team -> global role ids assigned or referenced in nodes
    for role_id, team_id in connection.execute(sa.text("SELECT DISTINCT role_id, team_id FROM user_roles")):
        used[team_id].add(role_id)
    for team_id, role_id in _approval_node_role_refs(connection, team_id_set, global_id_by_code):
        used[team_id].add(role_id)
    grants = _grants(connection)
    code_by_pid = dict(connection.execute(sa.text("SELECT id, code FROM permissions")).fetchall())
    pid_by_code = {code: pid for pid, code in code_by_pid.items()}
    roles = _role_table(with_code=True)

    new_id: dict[tuple[int, int], int] = {}  # (team, global role id) -> team role id
    code_by_global = {row.id: row.code for row in globals_}
    for team_id in team_ids:
        names: set[str] = set()
        for role in globals_:
            key = CODE_TO_TEMPLATE.get(role.code)
            if key is None and role.id not in used[team_id]:
                continue
            copied = grants.get(role.id, set())
            result = connection.execute(roles.insert().values(
                team_id=team_id, name=role.name, code=f"T{team_id}:{role.code}"[:50], description=role.description,
                template_key=key,
                template_synced_codes=sorted(code_by_pid[pid] for pid in copied) if key else None,
            ))
            new_id[(team_id, role.id)] = result.lastrowid
            names.add(role.name)
            _grant(connection, new_id[(team_id, role.id)], copied)
        for key, name, description, codes in NEW_TEMPLATES:
            role_name = name if name not in names else f"{name}（模板）"
            result = connection.execute(roles.insert().values(
                team_id=team_id, name=role_name, code=f"T{team_id}:{key}"[:50], description=description,
                template_key=key, template_synced_codes=sorted(codes),
            ))
            names.add(role_name)
            _grant(connection, result.lastrowid, {pid_by_code[c] for c in codes if c in pid_by_code})

    for (team_id, old_id), role_id in new_id.items():
        connection.execute(
            sa.text("UPDATE user_roles SET role_id = :new WHERE role_id = :old AND team_id = :team"),
            {"new": role_id, "old": old_id, "team": team_id},
        )
    by_team_code = {(team_id, code_by_global[old_id]): role_id for (team_id, old_id), role_id in new_id.items()}
    _remap_nodes(connection, lambda team_id, code: by_team_code.get((team_id, code)))

    old_ids = [row.id for row in globals_]
    if old_ids:
        for statement in (
            "DELETE FROM user_roles WHERE role_id IN :ids",
            "DELETE FROM role_permissions WHERE role_id IN :ids",
            "DELETE FROM roles WHERE id IN :ids",
        ):
            connection.execute(sa.text(statement).bindparams(sa.bindparam("ids", expanding=True)), {"ids": old_ids})

    with op.batch_alter_table("roles") as batch:
        batch.drop_column("code")
        batch.alter_column("team_id", existing_type=sa.Integer(), nullable=False)
        batch.create_foreign_key("fk_roles_team_id", "teams", ["team_id"], ["id"], ondelete="CASCADE")
        batch.create_index("ix_roles_team_id", ["team_id"])
        batch.create_unique_constraint("uq_roles_team_name", ["team_id", "name"])


def downgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return

    with op.batch_alter_table("roles") as batch:
        batch.drop_constraint("uq_roles_team_name", type_="unique")
        batch.drop_constraint("fk_roles_team_id", type_="foreignkey")
        batch.drop_index("ix_roles_team_id")
        batch.add_column(sa.Column("code", sa.String(50), nullable=True, comment="角色代码"))

    rows = connection.execute(sa.text("SELECT id, team_id, name, template_key FROM roles ORDER BY id")).fetchall()
    canonical: dict[str, int] = {}  # code -> surviving role id
    survivor: dict[int, int] = {}  # role id -> surviving role id
    code_of: dict[int, str] = {}
    names: set[str] = set()
    for role_id, _team_id, name, key in rows:
        code = TEMPLATE_TO_CODE.get(key or "", f"R{role_id}")
        code_of[role_id] = code
        if code in canonical:
            survivor[role_id] = canonical[code]
            continue
        canonical[code] = survivor[role_id] = role_id
        unique_name = name if name not in names else f"{name}#{role_id}"[:50]
        names.add(unique_name)
        connection.execute(
            sa.text("UPDATE roles SET code = :code, name = :name WHERE id = :id"),
            {"code": code, "name": unique_name, "id": role_id},
        )

    _remap_nodes(connection, lambda _team_id, role_id: code_of.get(role_id) if isinstance(role_id, int) else None)
    merged = [role_id for role_id, keep in survivor.items() if role_id != keep]
    for role_id in merged:
        connection.execute(
            sa.text("""
                UPDATE user_roles SET role_id = :keep WHERE role_id = :old AND NOT EXISTS (
                    SELECT 1 FROM (SELECT user_id, team_id FROM user_roles WHERE role_id = :keep) dup
                    WHERE dup.user_id = user_roles.user_id AND dup.team_id = user_roles.team_id
                )
            """),
            {"keep": survivor[role_id], "old": role_id},
        )
    if merged:
        for statement in (
            "DELETE FROM user_roles WHERE role_id IN :ids",
            "DELETE FROM role_permissions WHERE role_id IN :ids",
            "DELETE FROM roles WHERE id IN :ids",
        ):
            connection.execute(sa.text(statement).bindparams(sa.bindparam("ids", expanding=True)), {"ids": merged})

    with op.batch_alter_table("roles") as batch:
        batch.alter_column("code", existing_type=sa.String(50), nullable=False)
        batch.drop_column("template_synced_codes")
        batch.drop_column("template_key")
        batch.drop_column("team_id")
        batch.create_index("ix_roles_code", ["code"], unique=True)
        batch.create_index("ix_roles_name", ["name"], unique=True)
