"""权限目录: 角色页展示与后端校验的唯一来源。

规则 (ADR 0008) : 目录中的每个权限码都必须在后端被校验; 后端校验的每个权限码都必须在目录中。
`tests/unit/test_permission_catalog_enforced.py` 在 CI 与 pre-commit 中强制该等式。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

PermissionKind = Literal["scope", "feature"]

# 岗位模板 key: 新团队按模板复制角色; 代码只通过 key 识别角色, 不认角色名 (ADR 0009)。
TEAM_OWNER = "team_owner"
SALES_DIRECTOR = "sales_director"
SALES = "sales"
PRESALES = "presales"
DELIVERY = "delivery"
FINANCE = "finance"
EXEC_READONLY = "exec_readonly"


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
    templates: frozenset[str] = frozenset()
    description: str | None = None
    # 依赖的权限码: 依赖未开启时该权限不可开启 (角色页置灰)。
    requires: frozenset[str] = frozenset()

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
_SM = SALES
_PRE = PRESALES
_DLV = DELIVERY
_FIN = FINANCE


def _p(
    code: str,
    name: str,
    group: str,
    kind: PermissionKind,
    *templates: str,
    description: str | None = None,
    requires: tuple[str, ...] = (),
) -> PermissionEntry:
    return PermissionEntry(code, name, group, kind, frozenset(templates), description, frozenset(requires))


PERMISSIONS: tuple[PermissionEntry, ...] = (
    # 客户
    _p(
        "customer:view:own", "查看自己的客户", "customer", "scope", _SD, _SM, _PRE,
        description="只能看到自己负责的客户",
    ),
    _p(
        "customer:view:all", "查看所有客户", "customer", "scope", _SD, _PRE, _DLV, _FIN,
        description="能看到团队全部客户",
    ),
    _p(
        "customer:profile_edit:own", "改自己客户的资料", "customer", "scope", _SD, _SM,
        description="修改自己负责客户的资料, 含客户信息补全",
    ),
    _p(
        "customer:profile_edit:all", "改所有客户的资料", "customer", "scope", _SD,
        description="修改任意客户的资料, 含客户信息补全",
    ),
    _p(
        "customer:contact_manage:own", "管理自己客户的联系人", "customer", "scope", _SD, _SM, _PRE,
        description="新增、修改、删除自己客户的联系人",
    ),
    _p(
        "customer:contact_manage:all", "管理所有客户的联系人", "customer", "scope", _SD, _DLV,
        description="新增、修改、删除任意客户的联系人",
    ),
    _p(
        "customer:billing_edit:own", "改自己客户的开票部署信息", "customer", "scope", _SD, _SM,
        description="修改自己客户的开票与部署信息",
    ),
    _p(
        "customer:billing_edit:all", "改所有客户的开票部署信息", "customer", "scope", _SD,
        description="修改任意客户的开票与部署信息",
    ),
    _p(
        "customer:member_manage:own", "管理自己客户的成员", "customer", "scope", _SD, _SM,
        description="为自己的客户添加或移除协作成员",
    ),
    _p(
        "customer:member_manage:all", "管理所有客户的成员", "customer", "scope", _SD,
        description="为任意客户添加或移除协作成员",
    ),
    _p(
        "customer:follow_up:own", "写跟进", "customer", "scope", _SD, _SM, _PRE, _DLV,
        description="为自己负责的客户记录跟进",
    ),
    _p(
        "customer:follow_up:all", "跟进所有客户", "customer", "scope", _SD, _DLV,
        requires=("customer:follow_up:own",),
        description="为任意客户记录跟进",
    ),
    _p("customer:delete:own", "删除自己的客户", "customer", "scope", _SD, _SM, description="删除自己负责的客户"),
    _p("customer:delete:all", "删除所有客户", "customer", "scope", _SD, description="删除任意客户"),
    _p(
        "follow_up_task:view:all", "查看所有客户追踪", "customer", "scope", _SD, _DLV,
        description="查看团队全部客户追踪任务",
    ),
    _p(
        "follow_up_task:operate:all", "处理所有客户追踪", "customer", "scope", _SD,
        description="完成或取消他人的追踪任务",
    ),
    _p("customer:create", "创建客户", "customer", "feature", _SD, _SM, description="新建客户"),
    _p("customer:claim", "领取客户", "customer", "feature", _SD, _SM, description="从公海领取客户"),
    _p("customer:return", "退回客户到公海", "customer", "feature", _SD, _SM, description="把自己的客户退回公海"),
    _p("customer:assign", "分配客户", "customer", "feature", _SD, description="把客户分配给其他成员"),
    _p(
        "customer:activity:delete", "删除客户活动", "customer", "feature", _SD, _SM,
        description="删除客户动态中的活动记录",
    ),
    _p("customer:export", "导出客户", "customer", "feature", description="把客户列表导出为文件"),
    _p("follow_up_task:export", "导出客户追踪", "customer", "feature", description="把客户追踪列表导出为文件"),
    # 线索
    _p("lead:view:own", "查看自己的线索", "lead", "scope", _SD, _SM, _PRE, description="只能看到自己负责的线索"),
    _p("lead:view:all", "查看所有线索", "lead", "scope", _SD, description="能看到团队全部线索"),
    _p("lead:edit:own", "编辑自己的线索", "lead", "scope", _SD, _SM, description="修改自己负责的线索"),
    _p("lead:edit:all", "编辑所有线索", "lead", "scope", _SD, description="修改任意线索"),
    _p("lead:delete:own", "删除自己的线索", "lead", "scope", _SD, _SM, description="删除自己负责的线索"),
    _p("lead:delete:all", "删除所有线索", "lead", "scope", _SD, description="删除任意线索"),
    _p("lead:create", "创建线索", "lead", "feature", _SD, _SM, description="新建线索"),
    _p("lead:import", "导入线索", "lead", "feature", _SD, _SM, description="从文件批量导入线索"),
    _p("lead:claim", "领取线索", "lead", "feature", _SD, _SM, description="从公海领取线索"),
    _p("lead:return", "退回线索到公海", "lead", "feature", _SD, _SM, description="把自己的线索退回公海"),
    _p("lead:assign", "分配线索", "lead", "feature", _SD, description="把线索分配给其他成员"),
    _p("lead:convert", "转化线索", "lead", "feature", _SD, _SM, description="把线索转为客户"),
    _p("lead:follow_up:create", "创建线索跟进", "lead", "feature", _SD, _SM, _PRE, description="为线索记录跟进"),
    _p("lead:export", "导出线索", "lead", "feature", description="把线索列表导出为文件"),
    # 商机
    _p(
        "opportunity:view:own", "查看自己的商机", "opportunity", "scope", _SD, _SM,
        description="只能看到自己负责的商机",
    ),
    _p("opportunity:view:all", "查看所有商机", "opportunity", "scope", _SD, _PRE, description="能看到团队全部商机"),
    _p(
        "opportunity:edit:own", "编辑自己的商机", "opportunity", "scope", _SD, _SM, _PRE,
        description="修改自己负责的商机",
    ),
    _p("opportunity:edit:all", "编辑所有商机", "opportunity", "scope", _SD, description="修改任意商机"),
    _p("opportunity:delete:own", "删除自己的商机", "opportunity", "scope", _SD, _SM, description="删除自己负责的商机"),
    _p("opportunity:delete:all", "删除所有商机", "opportunity", "scope", _SD, description="删除任意商机"),
    _p(
        "sales_dashboard:view:own", "查看自己的销售看板", "opportunity", "scope", _SM, _PRE,
        description="只看自己的业绩与销售漏斗",
    ),
    _p(
        "sales_dashboard:view:team", "查看团队销售看板", "opportunity", "scope", _SD, _FIN,
        description="查看所在团队的业绩与销售漏斗",
    ),
    _p(
        "sales_dashboard:view:all", "查看全部销售看板", "opportunity", "scope",
        description="查看全部成员的业绩与销售漏斗",
    ),
    _p("opportunity:create", "创建商机", "opportunity", "feature", _SD, _SM, description="新建商机"),
    _p("opportunity:win", "标记商机赢单", "opportunity", "feature", _SD, _SM, description="把商机标记为赢单"),
    _p("opportunity:lose", "标记商机输单", "opportunity", "feature", _SD, _SM, description="把商机标记为输单"),
    _p("opportunity:export", "导出商机", "opportunity", "feature", description="把商机列表导出为文件"),
    # 合同
    _p(
        "contract:view:own", "查看自己的合同", "contract", "scope", _SD, _SM, _FIN,
        description="只能看到自己负责的合同",
    ),
    _p("contract:view:all", "查看所有合同", "contract", "scope", _SD, _DLV, _FIN, description="能看到团队全部合同"),
    _p("contract:edit:own", "编辑自己的合同", "contract", "scope", _SD, _SM, description="修改自己负责的合同"),
    _p("contract:edit:all", "编辑所有合同", "contract", "scope", _SD, description="修改任意合同"),
    _p("contract:delete:own", "删除自己的合同", "contract", "scope", _SD, _SM, description="删除自己负责的合同"),
    _p("contract:delete:all", "删除所有合同", "contract", "scope", _SD, description="删除任意合同"),
    _p("contract:create", "创建合同", "contract", "feature", _SD, _SM, description="新建合同"),
    _p("contract:submit", "提交合同审批", "contract", "feature", _SD, _SM, description="把合同提交审批"),
    _p("contract:cancel", "撤回合同审批", "contract", "feature", _SD, _SM, description="撤回审批中的合同"),
    _p("license:issue", "发放License", "contract", "feature", _FIN, description="为合同发放产品 License"),
    _p("contract:export", "导出合同", "contract", "feature", description="把合同列表导出为文件"),
    # 回款
    _p("payment:view:own", "查看自己的回款", "payment", "scope", _SD, _SM, _FIN, description="只能看到自己合同的回款"),
    _p("payment:view:all", "查看所有回款", "payment", "scope", _SD, _FIN, description="能看到团队全部回款"),
    _p("payment:confirm", "确认回款", "payment", "feature", _SD, _SM, _FIN, description="登记并确认回款记录"),
    _p("payment:submit", "提交回款审批", "payment", "feature", _SD, _SM, _FIN, description="把回款提交审批"),
    _p("payment:withdraw", "撤回回款审批", "payment", "feature", _SD, _SM, _FIN, description="撤回审批中的回款"),
    _p("payment:plan:create", "创建回款计划", "payment", "feature", _SD, _SM, _FIN, description="新建回款计划"),
    _p("payment:plan:edit", "编辑回款计划", "payment", "feature", _SD, _SM, _FIN, description="修改回款计划"),
    _p("payment:plan:delete", "删除回款计划", "payment", "feature", _SD, _SM, _FIN, description="删除回款计划"),
    _p("payment:record:edit", "编辑回款记录", "payment", "feature", _FIN, description="修改已登记的回款记录"),
    _p("payment:record:delete", "删除回款记录", "payment", "feature", _FIN, description="删除已登记的回款记录"),
    _p("payment:plan:export", "导出回款计划", "payment", "feature", description="把回款计划导出为文件"),
    _p("payment:record:export", "导出回款记录", "payment", "feature", description="把回款记录导出为文件"),
    # 发票
    _p("invoice:view:own", "查看自己的发票", "invoice", "scope", _SD, _SM, _FIN, description="只能看到自己的发票申请"),
    _p("invoice:view:all", "查看所有发票", "invoice", "scope", _SD, _FIN, description="能看到团队全部发票"),
    _p("invoice:edit:own", "编辑自己的发票申请", "invoice", "scope", _SD, _SM, _FIN, description="修改自己的发票申请"),
    _p("invoice:edit:all", "编辑所有发票申请", "invoice", "scope", _SD, _FIN, description="修改任意发票申请"),
    _p("invoice:create", "创建发票申请", "invoice", "feature", _SD, _SM, _FIN, description="新建发票申请"),
    _p("invoice:submit", "提交发票申请", "invoice", "feature", _SD, _SM, _FIN, description="把发票申请提交审批"),
    _p("invoice:withdraw", "撤回发票申请", "invoice", "feature", _SD, _SM, _FIN, description="撤回审批中的发票申请"),
    _p(
        "invoice:mark_issued",
        "发票审批\uff08开票/红冲/重开\uff09",
        "invoice",
        "feature",
        _FIN,
        description="标记已开票、红冲与重开处理",
    ),
    _p(
        "invoice_reissue:create", "创建发票重开申请", "invoice", "feature", _SD, _SM, _FIN,
        description="为已开发票发起重开申请",
    ),
    _p("invoice:title:create", "创建发票抬头", "invoice", "feature", _SD, _SM, _FIN, description="新增客户的发票抬头"),
    _p("invoice:title:edit", "编辑发票抬头", "invoice", "feature", _SD, _SM, _FIN, description="修改发票抬头"),
    _p("invoice:title:delete", "删除发票抬头", "invoice", "feature", _SD, _SM, _FIN, description="删除发票抬头"),
    _p(
        "invoice:title:set_default", "设置默认抬头", "invoice", "feature", _SD, _SM, _FIN,
        description="设置客户的默认发票抬头",
    ),
    _p("invoice:export", "导出发票", "invoice", "feature", description="把发票列表导出为文件"),
    # 设置
    _p("approval:flow:create", "创建审批流程", "settings", "feature", description="新建审批流程"),
    _p("approval:flow:edit", "编辑审批流程", "settings", "feature", description="修改审批流程与审批人"),
    _p("approval:export", "导出审批", "settings", "feature", description="把审批记录导出为文件"),
    _p("automation:read", "查看自动化", "settings", "feature", description="查看自动化规则"),
    _p("automation:create", "创建自动化", "settings", "feature", description="新建自动化规则"),
    _p("automation:edit", "编辑自动化", "settings", "feature", description="修改自动化规则"),
    _p("automation:publish", "发布自动化", "settings", "feature", description="发布或停用自动化规则"),
    _p(
        "procurement_method:manage", "管理采购方式与阶段模板", "settings", "feature",
        description="维护采购方式及其阶段模板",
    ),
    _p("acquisition_source:view", "查看获客来源", "settings", "feature", description="查看获客来源列表"),
    _p("acquisition_source:create", "创建获客来源", "settings", "feature", description="新增获客来源"),
    _p("acquisition_source:update", "更新获客来源", "settings", "feature", description="修改或停用获客来源"),
    _p("product:view", "查看产品", "settings", "feature", _SD, _SM, _PRE, _DLV, description="查看产品目录"),
    _p("product:create", "创建产品", "settings", "feature", description="新增产品"),
    _p("product:edit", "编辑产品", "settings", "feature", description="修改产品"),
    _p("product:delete", "删除产品", "settings", "feature", description="删除产品"),
    _p("user:manage", "管理用户", "settings", "feature", description="邀请和管理团队成员"),
    _p("role:view", "查看角色", "settings", "feature", description="查看角色列表与各角色的权限配置"),
    _p("role:manage", "管理角色", "settings", "feature", description="新建、编辑、复制和删除角色"),
    _p("permission:manage", "管理权限", "settings", "feature", description="调整角色的权限开关并同步模板"),
    _p("system:config", "系统配置", "settings", "feature", description="修改团队系统配置"),
    _p("ai:manage", "AI 配置管理", "settings", "feature", description="配置 AI 模型与助手"),
    _p(
        "assistant:commands:reconcile:team",
        "核对团队助手命令",
        "settings",
        "feature",
        description="核对团队助手命令的未知执行结果",
    ),
    _p(
        "assistant:convention:manage:team",
        "维护团队约定",
        "settings",
        "feature",
        description="维护销售助手的团队约定（指导与知识）",  # noqa: RUF001 -- Copy approved in the design.
    ),
)

# 只能显式授予的权限: 团队所有者的“全部权限”模板不包含它们。
OPT_IN_CODES: frozenset[str] = frozenset({"assistant:commands:reconcile:team"})

CATALOG_CODES: frozenset[str] = frozenset(entry.code for entry in PERMISSIONS)

# 开票抬头读取：任一权限码即可读取抬头（发票查看 / 抬头管理 / 改自己客户的开票部署信息）；助手登记与接口共用。
INVOICE_TITLE_READ_CODES: frozenset[str] = frozenset(
    {
        "invoice:view:all",
        "invoice:view:own",
        "customer:billing_edit:all",
        "invoice:title:create",
        "invoice:title:edit",
        "invoice:title:set_default",
        "invoice:title:delete",
    }
)


def catalog_groups() -> list[tuple[PermissionGroup, list[PermissionEntry]]]:
    """按角色页顺序分组: 分组按 GROUPS, 组内数据范围在前、功能开关在后。"""
    by_group: dict[str, list[PermissionEntry]] = {group.key: [] for group in GROUPS}
    for entry in PERMISSIONS:
        by_group[entry.group].append(entry)
    return [
        (group, sorted(by_group[group.key], key=lambda entry: entry.kind != "scope"))
        for group in GROUPS
    ]


# 管理层只读: 所有 view:all 范围加上这些只读入口。
_EXEC_READONLY_EXTRA = frozenset({
    "sales_dashboard:view:all", "follow_up_task:view:all", "product:view", "acquisition_source:view", "automation:read",
})


@dataclass(frozen=True, slots=True)
class RoleTemplate:
    key: str
    name: str
    description: str
    codes: frozenset[str]


def _marked(key: str) -> frozenset[str]:
    return frozenset(entry.code for entry in PERMISSIONS if key in entry.templates)


# 新团队创建时按此顺序复制; 模板新增权限只提示已有团队同步, 不自动下发。
TEMPLATES: tuple[RoleTemplate, ...] = (
    RoleTemplate(TEAM_OWNER, "团队所有者", "拥有团队内所有权限", CATALOG_CODES - OPT_IN_CODES),
    RoleTemplate(SALES_DIRECTOR, "销售总监", "可查看和管理团队所有销售数据", _marked(SALES_DIRECTOR)),
    RoleTemplate(SALES, "销售", "仅查看和操作自己的数据", _marked(SALES)),
    RoleTemplate(PRESALES, "售前", "支持商机与客户技术交流", _marked(PRESALES)),
    RoleTemplate(DELIVERY, "交付·售后", "跟进合同交付与客户服务", _marked(DELIVERY)),
    RoleTemplate(FINANCE, "财务", "发票审批、回款确认", _marked(FINANCE)),
    RoleTemplate(
        EXEC_READONLY,
        "管理层只读",
        "只读查看全部业务数据",
        frozenset(code for code in CATALOG_CODES if code.endswith(":view:all")) | _EXEC_READONLY_EXTRA,
    ),
)

TEMPLATE_KEYS: frozenset[str] = frozenset(template.key for template in TEMPLATES)


def template_codes(key: str) -> frozenset[str]:
    """岗位模板当前包含的权限码; 未知 key (自定义角色) 为空。"""
    for template in TEMPLATES:
        if template.key == key:
            return template.codes
    return frozenset()
