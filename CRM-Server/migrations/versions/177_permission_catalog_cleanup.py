"""Permission catalog cleanup: one catalog, every box enforced (CRM-228).

- Insert catalog codes that are missing; rows get resource/action/scope derived from the code.
- Grant newly enforced codes to every role that already held the permission the action used to ride on,
  so nobody loses an action that used to be allowed (prerequisite table below).
- Hard-delete every permission row (and its grants) that is not in the catalog.
- Rewrite names/descriptions to the catalog wording.

Revision ID: 177_permission_catalog_cleanup
Revises: 176_invoice_reissue_table_collation
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "177_permission_catalog_cleanup"
down_revision: str | None = "176_invoice_reissue_table_collation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen snapshot of app.permissions.catalog at this revision: (code, name, description).
CATALOG: tuple[tuple[str, str, str | None], ...] = (
    ("customer:view:own", "查看自己的客户", None),
    ("customer:view:all", "查看所有客户", None),
    ("customer:edit:own", "编辑自己的客户", None),
    ("customer:edit:all", "编辑所有客户", None),
    ("customer:delete:own", "删除自己的客户", None),
    ("customer:delete:all", "删除所有客户", None),
    ("follow_up_task:view:all", "查看所有客户追踪", None),
    ("follow_up_task:operate:all", "处理所有客户追踪", "完成/取消他人的追踪任务"),
    ("customer:create", "创建客户", None),
    ("customer:claim", "领取客户", None),
    ("customer:return", "退回客户到公海", None),
    ("customer:assign", "分配客户", None),
    ("customer:contact:create", "创建客户联系人", None),
    ("customer:contact:edit", "编辑客户联系人", None),
    ("customer:contact:delete", "删除客户联系人", None),
    ("customer:follow_up:create", "创建客户跟进", None),
    ("customer:activity:create", "创建客户活动", None),
    ("customer:activity:delete", "删除客户活动", None),
    ("customer:export", "导出客户", None),
    ("follow_up_task:export", "导出客户追踪", None),
    ("lead:view:own", "查看自己的线索", None),
    ("lead:view:all", "查看所有线索", None),
    ("lead:edit:own", "编辑自己的线索", None),
    ("lead:edit:all", "编辑所有线索", None),
    ("lead:delete:own", "删除自己的线索", None),
    ("lead:delete:all", "删除所有线索", None),
    ("lead:create", "创建线索", None),
    ("lead:import", "导入线索", None),
    ("lead:claim", "领取线索", None),
    ("lead:return", "退回线索到公海", None),
    ("lead:assign", "分配线索", None),
    ("lead:convert", "转化线索", None),
    ("lead:follow_up:create", "创建线索跟进", None),
    ("lead:export", "导出线索", None),
    ("opportunity:view:own", "查看自己的商机", None),
    ("opportunity:view:all", "查看所有商机", None),
    ("opportunity:edit:own", "编辑自己的商机", None),
    ("opportunity:edit:all", "编辑所有商机", None),
    ("opportunity:delete:own", "删除自己的商机", None),
    ("opportunity:delete:all", "删除所有商机", None),
    ("sales_dashboard:view:own", "查看自己的销售看板", None),
    ("sales_dashboard:view:team", "查看团队销售看板", None),
    ("sales_dashboard:view:all", "查看全部销售看板", None),
    ("opportunity:create", "创建商机", None),
    ("opportunity:win", "标记商机赢单", None),
    ("opportunity:lose", "标记商机输单", None),
    ("opportunity:export", "导出商机", None),
    ("contract:view:own", "查看自己的合同", None),
    ("contract:view:all", "查看所有合同", None),
    ("contract:edit:own", "编辑自己的合同", None),
    ("contract:edit:all", "编辑所有合同", None),
    ("contract:delete:own", "删除自己的合同", None),
    ("contract:delete:all", "删除所有合同", None),
    ("contract:create", "创建合同", None),
    ("contract:submit", "提交合同审批", None),
    ("contract:cancel", "撤回合同审批", None),
    ("license:issue", "发放License", None),
    ("contract:export", "导出合同", None),
    ("payment:view:own", "查看自己的回款", None),
    ("payment:view:all", "查看所有回款", None),
    ("payment:confirm", "确认回款", "登记/确认回款记录"),
    ("payment:submit", "提交回款审批", None),
    ("payment:withdraw", "撤回回款审批", None),
    ("payment:plan:create", "创建回款计划", None),
    ("payment:plan:edit", "编辑回款计划", None),
    ("payment:plan:delete", "删除回款计划", None),
    ("payment:record:edit", "编辑回款记录", None),
    ("payment:record:delete", "删除回款记录", None),
    ("payment:plan:export", "导出回款计划", None),
    ("payment:record:export", "导出回款记录", None),
    ("invoice:view:own", "查看自己的发票", None),
    ("invoice:view:all", "查看所有发票", None),
    ("invoice:edit:own", "编辑自己的发票申请", None),
    ("invoice:edit:all", "编辑所有发票申请", None),
    ("invoice:create", "创建发票申请", None),
    ("invoice:submit", "提交发票申请", None),
    ("invoice:withdraw", "撤回发票申请", None),
    ("invoice:mark_issued", "发票审批\uff08开票/红冲/重开\uff09", "标记已开票、红冲与重开处理"),
    ("invoice_reissue:create", "创建发票重开申请", None),
    ("invoice:title:create", "创建发票抬头", None),
    ("invoice:title:edit", "编辑发票抬头", None),
    ("invoice:title:delete", "删除发票抬头", None),
    ("invoice:title:set_default", "设置默认抬头", None),
    ("invoice:export", "导出发票", None),
    ("approval:flow:create", "创建审批流程", None),
    ("approval:flow:edit", "编辑审批流程", None),
    ("approval:export", "导出审批", None),
    ("automation:read", "查看自动化", None),
    ("automation:create", "创建自动化", None),
    ("automation:edit", "编辑自动化", None),
    ("automation:publish", "发布自动化", None),
    ("procurement_method:manage", "管理采购方式与阶段模板", None),
    ("acquisition_source:view", "查看获客来源", None),
    ("acquisition_source:create", "创建获客来源", None),
    ("acquisition_source:update", "更新获客来源", None),
    ("product:view", "查看产品", None),
    ("product:create", "创建产品", None),
    ("product:edit", "编辑产品", None),
    ("product:delete", "删除产品", None),
    ("user:manage", "管理用户", None),
    ("role:manage", "管理角色", None),
    ("permission:manage", "管理权限", None),
    ("system:config", "系统配置", None),
    ("ai:manage", "AI 配置管理", None),
    ("assistant:commands:reconcile:team", "核对团队助手命令", None),
)

# Opt-in codes are never part of the TEAM_ADMIN template.
OPT_IN_CODES = frozenset({"assistant:commands:reconcile:team"})

_OLD_PROCUREMENT = ("procurement_method:%", "procurement_stage:%", "procurement:admin:%")

# (granted code, prerequisite codes or LIKE patterns): a role holding any prerequisite gets the code.
PREREQUISITE_GRANTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("customer:create", ("customer:view:own", "customer:view:all")),
    ("customer:claim", ("customer:view:own", "customer:view:all")),
    ("customer:return", ("customer:view:own", "customer:view:all")),
    ("customer:contact:create", ("customer:edit:own", "customer:edit:all")),
    ("customer:contact:edit", ("customer:edit:own", "customer:edit:all")),
    ("customer:contact:delete", ("customer:edit:own", "customer:edit:all")),
    ("customer:activity:delete", ("customer:activity:create",)),
    ("lead:create", ("lead:view:own", "lead:view:all")),
    ("lead:import", ("lead:view:own", "lead:view:all")),
    ("lead:claim", ("lead:view:own", "lead:view:all")),
    ("lead:return", ("lead:edit:own", "lead:edit:all")),
    ("lead:convert", ("lead:edit:own", "lead:edit:all")),
    ("lead:follow_up:create", ("lead:edit:own", "lead:edit:all")),
    ("contract:create", ("customer:edit:own", "customer:edit:all")),
    ("contract:submit", ("contract:edit:own", "contract:edit:all")),
    ("contract:cancel", ("contract:submit", "contract:edit:own", "contract:edit:all")),
    ("invoice:submit", ("invoice:create", "invoice_reissue:submit")),
    ("invoice:withdraw", ("invoice:submit", "invoice:create", "invoice_reissue:withdraw")),
    ("payment:confirm", ("payment:register",)),
    ("payment:submit", ("payment:register",)),
    ("payment:withdraw", ("payment:register", "payment:submit")),
    ("procurement_method:manage", _OLD_PROCUREMENT),
    ("follow_up_task:view:all", ("follow_up_task:view:team",)),
    ("follow_up_task:operate:all", ("follow_up_task:edit:all",)),
)

# Downgrade restores the merged/renamed codes the previous revision still checks.
DOWNGRADE_RESTORES: tuple[tuple[str, str, str], ...] = (
    ("payment:register", "登记回款", "payment:confirm"),
    ("follow_up_task:view:team", "查看团队客户追踪", "follow_up_task:view:all"),
    ("follow_up_task:edit:all", "编辑所有客户追踪", "follow_up_task:operate:all"),
)


def _parts(code: str) -> tuple[str, str, str | None]:
    pieces = code.split(":", 2)
    return pieces[0], pieces[1], pieces[2] if len(pieces) == 3 else None


def _tables_present(inspector: sa.Inspector) -> bool:
    return all(inspector.has_table(table) for table in ("permissions", "roles", "role_permissions"))


def _insert_permission(connection: sa.Connection, has_is_active: bool, code: str, name: str) -> None:
    resource, action, scope = _parts(code)
    columns = "name, code, resource, action, scope"
    values = ":name, :code, :resource, :action, :scope"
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
        {"name": name, "code": code, "resource": resource, "action": action, "scope": scope},
    )


def _grant_to_holders(connection: sa.Connection, code: str, prerequisites: tuple[str, ...]) -> None:
    params: dict[str, str] = {"code": code}
    clauses = []
    for index, prerequisite in enumerate(prerequisites):
        params[f"p{index}"] = prerequisite
        operator = "LIKE" if "%" in prerequisite else "="
        clauses.append(f"src.code {operator} :p{index}")
    connection.execute(
        sa.text(f"""
            INSERT INTO role_permissions (role_id, permission_id)
            SELECT DISTINCT rp.role_id, target.id
            FROM role_permissions rp
            JOIN permissions src ON src.id = rp.permission_id
            JOIN permissions target ON target.code = :code
            WHERE src.code <> :code AND ({" OR ".join(clauses)})
              AND NOT EXISTS (
                  SELECT 1 FROM role_permissions existing
                  WHERE existing.role_id = rp.role_id AND existing.permission_id = target.id
              )
        """),
        params,
    )


def upgrade() -> None:
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    has_is_active = "is_active" in {column["name"] for column in inspector.get_columns("permissions")}
    catalog_codes = [code for code, _, _ in CATALOG]

    existing = {row[0] for row in connection.execute(sa.text("SELECT code FROM permissions"))}
    created = [code for code in catalog_codes if code not in existing]
    # Temporary name = code: names are UNIQUE and final names may still be held by obsolete rows.
    for code in created:
        _insert_permission(connection, has_is_active, code, code)

    # The team owner template is every catalog code except opt-in ones.
    for code in created:
        if code in OPT_IN_CODES:
            continue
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
    for code, prerequisites in PREREQUISITE_GRANTS:
        _grant_to_holders(connection, code, prerequisites)

    obsolete = sa.text("SELECT id FROM permissions WHERE code NOT IN :codes").bindparams(
        sa.bindparam("codes", expanding=True)
    )
    obsolete_ids = [row[0] for row in connection.execute(obsolete, {"codes": catalog_codes})]
    if obsolete_ids:
        for statement in (
            "DELETE FROM role_permissions WHERE permission_id IN :ids",
            "DELETE FROM permissions WHERE id IN :ids",
        ):
            connection.execute(
                sa.text(statement).bindparams(sa.bindparam("ids", expanding=True)),
                {"ids": obsolete_ids},
            )

    # Two passes keep the UNIQUE name constraint satisfied while catalog rows swap names.
    for code in catalog_codes:
        connection.execute(sa.text("UPDATE permissions SET name = code WHERE code = :code"), {"code": code})
    for code, name, description in CATALOG:
        resource, action, scope = _parts(code)
        connection.execute(
            sa.text("""
                UPDATE permissions
                SET name = :name, description = :description,
                    resource = :resource, action = :action, scope = :scope
                WHERE code = :code
            """),
            {
                "code": code, "name": name, "description": description,
                "resource": resource, "action": action, "scope": scope,
            },
        )


def downgrade() -> None:
    """Best effort: deleted codes had no backend check and are not recreated."""
    connection = op.get_bind()
    inspector = sa.inspect(connection)
    if not _tables_present(inspector):
        return
    has_is_active = "is_active" in {column["name"] for column in inspector.get_columns("permissions")}
    for code, name, successor in DOWNGRADE_RESTORES:
        _insert_permission(connection, has_is_active, code, name)
        _grant_to_holders(connection, code, (successor,))
