"""权限目录: 角色页展示与后端校验的唯一来源。

规则 (ADR 0008) : 目录中的每个权限码都必须在后端被校验; 后端校验的每个权限码都必须在目录中。
`tests/unit/test_permission_catalog_enforced.py` 在 CI 与 pre-commit 中强制该等式。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PermissionKind = Literal["scope", "feature"]

TEAM_ADMIN = "TEAM_ADMIN"
SALES_DIRECTOR = "SALES_DIRECTOR"
SALES_MEMBER = "SALES_MEMBER"
FINANCE = "FINANCE"
ASSISTANT_COMMAND_OPERATOR = "ASSISTANT_COMMAND_OPERATOR"
ASSISTANT_PROPOSAL_OPERATOR = "ASSISTANT_PROPOSAL_OPERATOR"

ROLES_DATA = (
    {"name": "团队所有者", "code": TEAM_ADMIN, "description": "团队所有者\uff0c拥有团队内所有权限"},
    {"name": "销售总监", "code": SALES_DIRECTOR, "description": "销售总监\uff0c可查看团队所有数据"},
    {"name": "销售成员", "code": SALES_MEMBER, "description": "销售成员\uff0c仅查看和操作自己的数据"},
    {"name": "财务人员", "code": FINANCE, "description": "财务人员\uff0c发票审批、回款确认"},
    {"name": "助手命令核对员", "code": ASSISTANT_COMMAND_OPERATOR, "description": "仅核对本团队的助手命令执行结果"},
    {"name": "助手提案操作员", "code": ASSISTANT_PROPOSAL_OPERATOR, "description": "仅管理本团队的助手提案启停"},
)


@dataclass(frozen=True, slots=True)
class PermissionGroup:
    key: str
    name: str


@dataclass(frozen=True, slots=True)
class PermissionEntry:
    code: str
    name: str
    group: str
    kind: PermissionKind
    default_roles: frozenset[str] = frozenset()
    description: str | None = None

    @property
    def resource(self) -> str:
        return self.code.split(":", 1)[0]

    @property
    def action(self) -> str:
        return self.code.split(":")[1]

    @property
    def scope(self) -> str | None:
        parts = self.code.split(":", 2)
        return parts[2] if len(parts) == 3 else None


GROUPS = (
    PermissionGroup("customer", "客户"),
    PermissionGroup("lead", "线索"),
    PermissionGroup("opportunity", "商机"),
    PermissionGroup("contract", "合同"),
    PermissionGroup("payment", "回款"),
    PermissionGroup("invoice", "发票"),
    PermissionGroup("settings", "设置"),
)

_SD = SALES_DIRECTOR
_SM = SALES_MEMBER
_FIN = FINANCE


def _p(
    code: str,
    name: str,
    group: str,
    kind: PermissionKind,
    *roles: str,
    description: str | None = None,
) -> PermissionEntry:
    return PermissionEntry(code, name, group, kind, frozenset(roles), description)


PERMISSIONS: tuple[PermissionEntry, ...] = (
    # 客户
    _p("customer:view:own", "查看自己的客户", "customer", "scope", _SD, _SM),
    _p("customer:view:all", "查看所有客户", "customer", "scope", _SD),
    _p("customer:profile_edit:own", "改自己客户的资料", "customer", "scope", _SD, _SM, description="含客户信息补全"),
    _p("customer:profile_edit:all", "改所有客户的资料", "customer", "scope", _SD, description="含客户信息补全"),
    _p("customer:contact_manage:own", "管理自己客户的联系人", "customer", "scope", _SD, _SM),
    _p("customer:contact_manage:all", "管理所有客户的联系人", "customer", "scope", _SD),
    _p("customer:billing_edit:own", "改自己客户的开票部署信息", "customer", "scope", _SD, _SM),
    _p("customer:billing_edit:all", "改所有客户的开票部署信息", "customer", "scope", _SD),
    _p("customer:member_manage:own", "管理自己客户的成员", "customer", "scope", _SD, _SM),
    _p("customer:member_manage:all", "管理所有客户的成员", "customer", "scope", _SD),
    _p("customer:follow_up:own", "跟进自己的客户", "customer", "scope", _SD, _SM),
    _p("customer:follow_up:all", "跟进所有客户", "customer", "scope", _SD),
    _p("customer:delete:own", "删除自己的客户", "customer", "scope", _SD, _SM),
    _p("customer:delete:all", "删除所有客户", "customer", "scope", _SD),
    _p("follow_up_task:view:all", "查看所有客户追踪", "customer", "scope"),
    _p("follow_up_task:operate:all", "处理所有客户追踪", "customer", "scope", description="完成/取消他人的追踪任务"),
    _p("customer:create", "创建客户", "customer", "feature", _SD, _SM),
    _p("customer:claim", "领取客户", "customer", "feature", _SD, _SM),
    _p("customer:return", "退回客户到公海", "customer", "feature", _SD, _SM),
    _p("customer:assign", "分配客户", "customer", "feature", _SD),
    _p("customer:activity:delete", "删除客户活动", "customer", "feature", _SD, _SM),
    _p("customer:export", "导出客户", "customer", "feature"),
    _p("follow_up_task:export", "导出客户追踪", "customer", "feature"),
    # 线索
    _p("lead:view:own", "查看自己的线索", "lead", "scope", _SD, _SM),
    _p("lead:view:all", "查看所有线索", "lead", "scope", _SD),
    _p("lead:edit:own", "编辑自己的线索", "lead", "scope", _SD, _SM),
    _p("lead:edit:all", "编辑所有线索", "lead", "scope", _SD),
    _p("lead:delete:own", "删除自己的线索", "lead", "scope", _SD, _SM),
    _p("lead:delete:all", "删除所有线索", "lead", "scope", _SD),
    _p("lead:create", "创建线索", "lead", "feature", _SD, _SM),
    _p("lead:import", "导入线索", "lead", "feature", _SD, _SM),
    _p("lead:claim", "领取线索", "lead", "feature", _SD, _SM),
    _p("lead:return", "退回线索到公海", "lead", "feature", _SD, _SM),
    _p("lead:assign", "分配线索", "lead", "feature", _SD),
    _p("lead:convert", "转化线索", "lead", "feature", _SD, _SM),
    _p("lead:follow_up:create", "创建线索跟进", "lead", "feature", _SD, _SM),
    _p("lead:export", "导出线索", "lead", "feature"),
    # 商机
    _p("opportunity:view:own", "查看自己的商机", "opportunity", "scope", _SD, _SM),
    _p("opportunity:view:all", "查看所有商机", "opportunity", "scope", _SD),
    _p("opportunity:edit:own", "编辑自己的商机", "opportunity", "scope", _SD, _SM),
    _p("opportunity:edit:all", "编辑所有商机", "opportunity", "scope", _SD),
    _p("opportunity:delete:own", "删除自己的商机", "opportunity", "scope", _SD, _SM),
    _p("opportunity:delete:all", "删除所有商机", "opportunity", "scope", _SD),
    _p("sales_dashboard:view:own", "查看自己的销售看板", "opportunity", "scope", _SM),
    _p("sales_dashboard:view:team", "查看团队销售看板", "opportunity", "scope", _SD, _FIN),
    _p("sales_dashboard:view:all", "查看全部销售看板", "opportunity", "scope"),
    _p("opportunity:create", "创建商机", "opportunity", "feature", _SD, _SM),
    _p("opportunity:win", "标记商机赢单", "opportunity", "feature", _SD, _SM),
    _p("opportunity:lose", "标记商机输单", "opportunity", "feature", _SD, _SM),
    _p("opportunity:export", "导出商机", "opportunity", "feature"),
    # 合同
    _p("contract:view:own", "查看自己的合同", "contract", "scope", _SD, _SM, _FIN),
    _p("contract:view:all", "查看所有合同", "contract", "scope", _SD, _FIN),
    _p("contract:edit:own", "编辑自己的合同", "contract", "scope", _SD, _SM),
    _p("contract:edit:all", "编辑所有合同", "contract", "scope", _SD),
    _p("contract:delete:own", "删除自己的合同", "contract", "scope", _SD, _SM),
    _p("contract:delete:all", "删除所有合同", "contract", "scope", _SD),
    _p("contract:create", "创建合同", "contract", "feature", _SD, _SM),
    _p("contract:submit", "提交合同审批", "contract", "feature", _SD, _SM),
    _p("contract:cancel", "撤回合同审批", "contract", "feature", _SD, _SM),
    _p("license:issue", "发放License", "contract", "feature", _FIN),
    _p("contract:export", "导出合同", "contract", "feature"),
    # 回款
    _p("payment:view:own", "查看自己的回款", "payment", "scope", _SD, _SM, _FIN),
    _p("payment:view:all", "查看所有回款", "payment", "scope", _SD, _FIN),
    _p("payment:confirm", "确认回款", "payment", "feature", _SD, _SM, _FIN, description="登记/确认回款记录"),
    _p("payment:submit", "提交回款审批", "payment", "feature", _SD, _SM, _FIN),
    _p("payment:withdraw", "撤回回款审批", "payment", "feature", _SD, _SM, _FIN),
    _p("payment:plan:create", "创建回款计划", "payment", "feature", _SD, _SM, _FIN),
    _p("payment:plan:edit", "编辑回款计划", "payment", "feature", _SD, _SM, _FIN),
    _p("payment:plan:delete", "删除回款计划", "payment", "feature", _SD, _SM, _FIN),
    _p("payment:record:edit", "编辑回款记录", "payment", "feature"),
    _p("payment:record:delete", "删除回款记录", "payment", "feature"),
    _p("payment:plan:export", "导出回款计划", "payment", "feature"),
    _p("payment:record:export", "导出回款记录", "payment", "feature"),
    # 发票
    _p("invoice:view:own", "查看自己的发票", "invoice", "scope", _SD, _SM, _FIN),
    _p("invoice:view:all", "查看所有发票", "invoice", "scope", _SD, _FIN),
    _p("invoice:edit:own", "编辑自己的发票申请", "invoice", "scope", _SM, _FIN),
    _p("invoice:edit:all", "编辑所有发票申请", "invoice", "scope"),
    _p("invoice:create", "创建发票申请", "invoice", "feature", _SD, _SM, _FIN),
    _p("invoice:submit", "提交发票申请", "invoice", "feature", _SD, _SM, _FIN),
    _p("invoice:withdraw", "撤回发票申请", "invoice", "feature", _SD, _SM, _FIN),
    _p(
        "invoice:mark_issued",
        "发票审批\uff08开票/红冲/重开\uff09",
        "invoice",
        "feature",
        _FIN,
        description="标记已开票、红冲与重开处理",
    ),
    _p("invoice_reissue:create", "创建发票重开申请", "invoice", "feature", _SD, _SM, _FIN),
    _p("invoice:title:create", "创建发票抬头", "invoice", "feature", _SM, _FIN),
    _p("invoice:title:edit", "编辑发票抬头", "invoice", "feature", _SM, _FIN),
    _p("invoice:title:delete", "删除发票抬头", "invoice", "feature", _SM, _FIN),
    _p("invoice:title:set_default", "设置默认抬头", "invoice", "feature", _SM, _FIN),
    _p("invoice:export", "导出发票", "invoice", "feature"),
    # 设置
    _p("approval:flow:create", "创建审批流程", "settings", "feature"),
    _p("approval:flow:edit", "编辑审批流程", "settings", "feature"),
    _p("approval:export", "导出审批", "settings", "feature"),
    _p("automation:read", "查看自动化", "settings", "feature"),
    _p("automation:create", "创建自动化", "settings", "feature"),
    _p("automation:edit", "编辑自动化", "settings", "feature"),
    _p("automation:publish", "发布自动化", "settings", "feature"),
    _p("procurement_method:manage", "管理采购方式与阶段模板", "settings", "feature"),
    _p("acquisition_source:view", "查看获客来源", "settings", "feature"),
    _p("acquisition_source:create", "创建获客来源", "settings", "feature"),
    _p("acquisition_source:update", "更新获客来源", "settings", "feature"),
    _p("product:view", "查看产品", "settings", "feature", _SD, _SM),
    _p("product:create", "创建产品", "settings", "feature"),
    _p("product:edit", "编辑产品", "settings", "feature"),
    _p("product:delete", "删除产品", "settings", "feature"),
    _p("user:manage", "管理用户", "settings", "feature"),
    _p("role:manage", "管理角色", "settings", "feature"),
    _p("permission:manage", "管理权限", "settings", "feature"),
    _p("system:config", "系统配置", "settings", "feature"),
    _p("ai:manage", "AI 配置管理", "settings", "feature"),
    _p(
        "assistant:commands:reconcile:team",
        "核对团队助手命令",
        "settings",
        "feature",
        ASSISTANT_COMMAND_OPERATOR,
    ),
)

# 只能显式授予的权限: 团队所有者的“全部权限”模板不包含它们。
OPT_IN_CODES: frozenset[str] = frozenset({"assistant:commands:reconcile:team"})

CATALOG_CODES: frozenset[str] = frozenset(entry.code for entry in PERMISSIONS)


def default_codes_for(role_code: str) -> frozenset[str]:
    """角色默认模板中的权限码。"""
    if role_code == TEAM_ADMIN:
        return CATALOG_CODES - OPT_IN_CODES
    return frozenset(entry.code for entry in PERMISSIONS if role_code in entry.default_roles)


def catalog_groups() -> list[tuple[PermissionGroup, list[PermissionEntry]]]:
    """按角色页顺序分组: 分组按 GROUPS, 组内数据范围在前、功能开关在后。"""
    by_group: dict[str, list[PermissionEntry]] = {group.key: [] for group in GROUPS}
    for entry in PERMISSIONS:
        by_group[entry.group].append(entry)
    return [
        (group, sorted(by_group[group.key], key=lambda entry: entry.kind != "scope"))
        for group in GROUPS
    ]
