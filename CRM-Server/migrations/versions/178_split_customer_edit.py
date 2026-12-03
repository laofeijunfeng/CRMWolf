"""Split 「编辑客户」 into five own/all rights; add 「跟进所有客户」 (CRM-229).

- Insert the ten new customer scope codes and grant them to TEAM_ADMIN.
- Grant each new code to every role that held what used to allow the action, so nobody loses an action.
- Hard-delete the replaced codes and their grants.

Revision ID: 178_split_customer_edit
Revises: 177_permission_catalog_cleanup
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "178_split_customer_edit"
down_revision: str | None = "177_permission_catalog_cleanup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen snapshot of the new catalog rows: (code, name, description).
NEW_CODES: tuple[tuple[str, str, str | None], ...] = (
    ("customer:profile_edit:own", "改自己客户的资料", "含客户信息补全"),
    ("customer:profile_edit:all", "改所有客户的资料", "含客户信息补全"),
    ("customer:contact_manage:own", "管理自己客户的联系人", None),
    ("customer:contact_manage:all", "管理所有客户的联系人", None),
    ("customer:billing_edit:own", "改自己客户的开票部署信息", None),
    ("customer:billing_edit:all", "改所有客户的开票部署信息", None),
    ("customer:member_manage:own", "管理自己客户的成员", None),
    ("customer:member_manage:all", "管理所有客户的成员", None),
    ("customer:follow_up:own", "跟进自己的客户", None),
    ("customer:follow_up:all", "跟进所有客户", None),
)

# (new code, role holds any of, role also holds any of). Mirrors what each action checked before.
GRANTS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("customer:profile_edit:own", ("customer:edit:own",), ()),
    ("customer:profile_edit:all", ("customer:edit:all",), ()),
    ("customer:billing_edit:own", ("customer:edit:own",), ()),
    ("customer:billing_edit:all", ("customer:edit:all",), ()),
    ("customer:contact_manage:own", ("customer:edit:own",), ("customer:contact:%",)),
    ("customer:contact_manage:all", ("customer:edit:all",), ("customer:contact:%",)),
    ("customer:follow_up:own", ("customer:edit:own", "customer:activity:create", "customer:follow_up:create"), ()),
    ("customer:follow_up:all", ("customer:edit:all",), ()),
    # Owners could always manage members; customer:assign / edit:all covered everyone else's customers.
    ("customer:member_manage:own", ("customer:view:own", "customer:view:all", "customer:edit:own"), ()),
    ("customer:member_manage:all", ("customer:assign", "customer:edit:all"), ()),
)

REPLACED_CODES: tuple[str, ...] = (
    "customer:edit:own",
    "customer:edit:all",
    "customer:contact:create",
    "customer:contact:edit",
    "customer:contact:delete",
    "customer:follow_up:create",
    "customer:activity:create",
)

# Downgrade: (old code, name, granted to holders of any of). Billing and contacts needed edit before.
_EDIT_OWN = ("customer:profile_edit:own", "customer:billing_edit:own", "customer:contact_manage:own")
_EDIT_ALL = ("customer:profile_edit:all", "customer:billing_edit:all", "customer:contact_manage:all")
_FOLLOW_UP = ("customer:follow_up:%",)
DOWNGRADE_RESTORES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("customer:edit:own", "编辑自己的客户", _EDIT_OWN),
    ("customer:edit:all", "编辑所有客户", _EDIT_ALL),
    ("customer:contact:create", "创建客户联系人", ("customer:contact_manage:%",)),
    ("customer:contact:edit", "编辑客户联系人", ("customer:contact_manage:%",)),
    ("customer:contact:delete", "删除客户联系人", ("customer:contact_manage:%",)),
    ("customer:follow_up:create", "创建客户跟进", _FOLLOW_UP),
    ("customer:activity:create", "创建客户活动", _FOLLOW_UP),
)


def _parts(code: str) -> tuple[str, str, str | None]:
    pieces = code.split(":", 2)
    return pieces[0], pieces[1], pieces[2] if len(pieces) == 3 else None


def _tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(table) for table in ("permissions", "roles", "role_permissions"))


def _insert_permission(
    connection: sa.Connection, has_is_active: bool, code: str, name: str, description: str | None = None,
) -> None:
    resource, action, scope = _parts(code)
    columns = "name, code, resource, action, scope, description"
    values = ":name, :code, :resource, :action, :scope, :description"
    if has_is_active:
        columns += ", is_active"
        values += ", 1"
    existing = connection.execute(
        sa.text("SELECT 1 FROM permissions WHERE code = :code"),
        {"code": code},
    ).first()
    if existing is not None:
        return
    connection.execute(
        sa.text(f"INSERT INTO permissions ({columns}) VALUES ({values})"),
        {
            "name": name, "code": code, "resource": resource, "action": action, "scope": scope,
            "description": description,
        },
    )


def _matches(alias: str, prefix: str, codes: tuple[str, ...], params: dict[str, str]) -> str:
    clauses = []
    for index, code in enumerate(codes):
        key = f"{prefix}{index}"
        params[key] = code
        clauses.append(f"{alias}.code {'LIKE' if '%' in code else '='} :{key}")
    return " OR ".join(clauses)


def _grant_to_holders(
    connection: sa.Connection, code: str, any_of: tuple[str, ...], also_any_of: tuple[str, ...] = (),
) -> None:
    params: dict[str, str] = {"code": code}
    also = ""
    if also_any_of:
        also = f"""
              AND EXISTS (
                  SELECT 1 FROM role_permissions rp2
                  JOIN permissions src2 ON src2.id = rp2.permission_id
                  WHERE rp2.role_id = rp.role_id AND ({_matches("src2", "q", also_any_of, params)})
              )"""
    connection.execute(
        sa.text(f"""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT DISTINCT rp.role_id, target.id
            FROM role_permissions rp
            JOIN permissions src ON src.id = rp.permission_id
            JOIN permissions target ON target.code = :code
            WHERE src.code <> :code AND ({_matches("src", "p", any_of, params)}){also}
              AND NOT EXISTS (
                  SELECT 1 FROM role_permissions existing
                  WHERE existing.role_id = rp.role_id AND existing.permission_id = target.id
              )
        """),
        params,
    )


def _delete_codes(connection: sa.Connection, codes: list[str]) -> None:
    query = sa.text("SELECT id FROM permissions WHERE code IN :codes").bindparams(
        sa.bindparam("codes", expanding=True)
    )
    ids = [row[0] for row in connection.execute(query, {"codes": codes})]
    if not ids:
        return
    for statement in (
        "DELETE FROM role_permissions WHERE permission_id IN :ids",
        "DELETE FROM permissions WHERE id IN :ids",
    ):
        connection.execute(sa.text(statement).bindparams(sa.bindparam("ids", expanding=True)), {"ids": ids})


def _has_is_active(inspector: sa.Inspector) -> bool:
    return "is_active" in {column["name"] for column in inspector.get_columns("permissions")}


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    has_is_active = _has_is_active(inspector)
    for code, name, description in NEW_CODES:
        _insert_permission(connection, has_is_active, code, name, description)
        connection.execute(
            sa.text("""
                INSERT INTO role_permissions (role_id, permission_id)
                SELECT r.id, p.id FROM roles r JOIN permissions p ON p.code = :code
                WHERE r.code = 'TEAM_ADMIN'
                  AND NOT EXISTS (
                      SELECT 1 FROM role_permissions rp WHERE rp.role_id = r.id AND rp.permission_id = p.id
                  )
            """),
            {"code": code},
        )
    for code, any_of, also_any_of in GRANTS:
        _grant_to_holders(connection, code, any_of, also_any_of)
    _delete_codes(connection, list(REPLACED_CODES))


def downgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    has_is_active = _has_is_active(inspector)
    for code, name, successors in DOWNGRADE_RESTORES:
        _insert_permission(connection, has_is_active, code, name)
        _grant_to_holders(connection, code, successors)
    _delete_codes(connection, [code for code, _, _ in NEW_CODES])
