"""Record objects of the data foundation (CRM-292, CRM-305): one registration per queryable list.

Each object names its existing list endpoint, how the endpoint pages, which response schema it
returns, its registered fields (Chinese name, meaning type, filter operators, sortability, relation
target) and its explicit visibility rule. Adapters read this registration; adding an object means
adding one entry here and its tests. The projection is the registered fields, so license codes, bank
accounts and file paths stay out of every result simply by never being registered.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, TypeAlias, cast

from pydantic import BaseModel, TypeAdapter

from app.core.list_query.catalogs.approvals import APPROVALS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.business_journeys import BUSINESS_JOURNEYS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.contracts import CONTRACTS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.customers import CUSTOMERS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.invoices import INVOICES_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.leads import LEADS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.opportunities import OPPORTUNITIES_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.payment_plans import PAYMENT_PLANS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.payment_records import PAYMENT_RECORDS_LIST_QUERY_CATALOG
from app.permissions.catalog import CATALOG_CODES, INVOICE_TITLE_READ_CODES
from app.schemas.approval_generic import ApprovalGenericListResponse
from app.schemas.common import PaginatedResponse
from app.schemas.contract import ContractListResponse
from app.schemas.customer import CustomerListResponse
from app.schemas.deal_journey import BusinessJourneyListItem
from app.schemas.invoice import InvoiceApplicationResponse, InvoiceTitleListResponse
from app.schemas.lead import LeadListResponse
from app.schemas.license_application import LicenseApplicationResponse
from app.schemas.opportunity import OpportunityListResponse
from app.schemas.payment import PaymentPlanResponse, PaymentRecordListResponse
from app.schemas.product import ProductResponse
from app.services.agent.data.record_meta import (
    RECORD_OPERATOR_BY_TYPE,
    ObjectAccess,
    RecordField,
    RecordRegistryError,
)
from app.services.agent.query.catalog import CRMQueryCatalog
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS, JOURNEY_VIEW_PERMISSIONS
from app.utils.time import (
    FOLLOW_UP_TASK_DUE_WINDOW_NEXT_WEEK,
    FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE,
    FOLLOW_UP_TASK_DUE_WINDOW_THIS_WEEK,
    FOLLOW_UP_TASK_DUE_WINDOW_TODAY,
    FOLLOW_UP_TASK_DUE_WINDOW_TOMORROW,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from app.core.list_query.catalog import ListQueryCatalog
    from app.services.agent.query.schemas import CRMResource

Pagination: TypeAlias = Literal["skip_limit", "page_size", "plain"]
_EQ = frozenset({"eq"})
_IN = frozenset({"eq", "in"})
_RANGE = frozenset({"gte", "lte", "between"})
_TEXT = frozenset({"eq", "contains"})
_RECORD_OPERATORS: frozenset[str] = frozenset(
    {"eq", "neq", "in", "not_in", "contains", "gt", "gte", "lt", "lte", "between", "is_null"}
)


class InvoicePage(BaseModel):
    """``GET /invoice-applications`` returns ``{items,total,page,page_size}`` without ``total_pages``."""

    items: list[InvoiceApplicationResponse]
    total: int
    page: int
    page_size: int


@dataclass(frozen=True)
class ParamField:
    """A filter the endpoint only accepts as one dedicated query parameter."""

    param: str
    ops: frozenset[str]
    # Range fields split into ``<param>_start`` / ``<param>_end``; the unified protocol ignores them.
    split_range: bool = False
    legacy_only: bool = True


def _P(param: str, ops: frozenset[str], *, split_range: bool = False, legacy_only: bool = True) -> ParamField:
    return ParamField(param=param, ops=ops, split_range=split_range, legacy_only=legacy_only)


# ------------------------------------------------------------------ visibility rules

_CUSTOMER_VIEW = frozenset({"customer:view:own", "customer:view:all"})
_CUSTOMER_TEAM = frozenset({"customer:view:all"})


def _own_all(module: str) -> ObjectAccess:
    return ObjectAccess(
        view_codes=frozenset({f"{module}:view:own", f"{module}:view:all"}),
        team_codes=frozenset({f"{module}:view:all"}),
    )


_CUSTOMER_ACCESS = ObjectAccess(view_codes=_CUSTOMER_VIEW, team_codes=_CUSTOMER_TEAM)
_INVOICE_TITLE_ACCESS = ObjectAccess(
    view_codes=_CUSTOMER_VIEW,
    extra_codes=frozenset(INVOICE_TITLE_READ_CODES) | {"customer:billing_edit:own"},
    team_codes=_CUSTOMER_TEAM,
)
_JOURNEY_ACCESS = ObjectAccess(
    view_codes=JOURNEY_VIEW_PERMISSIONS,
    team_codes=JOURNEY_TEAM_WIDE_PERMISSIONS,
    member_access=True,
    own_scope_label="本人负责或参与",
)
# Approvals are filtered to the caller's own participation by the endpoint and belong to the business modules:
# the directory lists them for whoever may see any of those documents; there is no team-wide view.
_APPROVAL_ACCESS = ObjectAccess(
    view_codes=frozenset(
        {
            "opportunity:view:own",
            "opportunity:view:all",
            "contract:view:own",
            "contract:view:all",
            "payment:view:own",
            "payment:view:all",
            "invoice:view:own",
            "invoice:view:all",
        }
    ),
    own_scope_label="本人相关",
    team_denied_hint="审批只返回与你相关的单据，不支持查看全团队",
)
# Own tasks only in the assistant: the legacy adapter maps every request to ``owner_scope=mine``.
_TASK_ACCESS = ObjectAccess(
    view_codes=_CUSTOMER_VIEW | {"follow_up_task:view:all"},
    team_denied_hint="跟进任务只支持按本人或按客户查询，不支持查看全团队",
)
_PRODUCT_ACCESS = ObjectAccess(view_codes=frozenset({"product:view"}), all_or_nothing=True)
_COMPLETED_WORK_ACCESS = ObjectAccess(
    view_codes=_CUSTOMER_VIEW,
    team_denied_hint="已完成工作只支持按本人查询，不支持查看全团队",
)


# ------------------------------------------------------------------ field registration


@dataclass(frozen=True)
class _FieldSpec:
    key: str
    label: str
    kind: str
    entity: str | None = None
    catalog_key: str | None = None
    view_codes: frozenset[str] = frozenset()


def _F(
    key: str,
    label: str,
    kind: str,
    entity: str | None = None,
    *,
    catalog_key: str | None = None,
    view_codes: frozenset[str] = frozenset(),
) -> _FieldSpec:
    return _FieldSpec(key, label, kind, entity, catalog_key, view_codes)


_CONTRACT_VIEW = frozenset({"contract:view:own", "contract:view:all"})
_PAYMENT_VIEW = frozenset({"payment:view:own", "payment:view:all"})
_CUSTOMER_FIELDS = (
    _F("id", "编号", "text"),
    _F("public_id", "业务 ID", "text"),
    _F("account_name", "客户名称", "text"),
    _F("industry", "行业", "category"),
    _F("city", "城市", "category"),
    _F("company_scale", "规模", "category"),
    _F("source", "来源", "category"),
    _F("acquisition_source", "客户来源", "category", catalog_key="source"),
    _F("owner_id", "负责人", "owner"),
    _F("status", "状态", "status"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)

_OPPORTUNITY_FIELDS = (
    _F("id", "编号", "text"),
    _F("public_id", "业务 ID", "text"),
    _F("opportunity_number", "商机编号", "text"),
    _F("opportunity_name", "商机名称", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("product_name", "产品", "text"),
    _F("total_amount", "预计金额", "amount"),
    _F("user_count", "用户数", "count"),
    _F("unit_price", "单价", "amount"),
    _F("license_type", "授权模式", "category"),
    _F("purchase_type", "采购类型", "category"),
    _F("status", "状态", "status"),
    _F("stage_name", "销售阶段", "category"),
    _F("current_stage_name", "当前阶段", "category", catalog_key="stage_name"),
    _F("expected_closing_date", "预计成交日期", "date"),
    _F("actual_closing_date", "实际成交日期", "date"),
    _F("actual_amount", "成交金额", "amount"),
    _F("owner_id", "负责人", "owner"),
    _F("approval_phase", "审批", "status"),
    _F("win_probability", "赢率", "count"),
    _F("deal_journey_id", "业务旅程", "relation", "business_journey"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)
_CONTRACT_FIELDS = (
    _F("id", "编号", "text"),
    _F("contract_number", "合同编号", "text"),
    _F("contract_name", "合同名称", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("opportunity_id", "商机", "relation", "opportunity"),
    _F("opportunity_name", "商机名称", "text"),
    _F("user_count", "用户数", "count"),
    _F("total_amount", "合同金额", "amount"),
    _F("license_type", "授权方案", "category"),
    _F("purchase_type", "采购类型", "category"),
    _F("subscription_years", "采购年限", "count"),
    _F("license_authorized_users", "授权数量", "count"),
    _F("standard_unit_price", "客单价", "amount"),
    _F("license_expiry_date", "授权时间", "date"),
    _F("status", "状态", "status"),
    _F("approval_phase", "审批阶段", "status"),
    _F("signing_date", "签署日期", "date"),
    _F("effective_date", "生效日期", "date"),
    _F("expiry_date", "到期日期", "date"),
    _F("owner_id", "负责人", "owner"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)
_PLAN_FIELDS = (
    _F("id", "编号", "text"),
    _F("plan_number", "计划编号", "text"),
    _F("stage_name", "阶段名称", "category"),
    _F("planned_amount", "计划金额", "amount"),
    _F("paid_amount", "已回款金额", "amount"),
    _F("remaining_amount", "待回款金额", "amount"),
    _F("due_date", "计划日期", "date"),
    _F("status", "状态", "status"),
    _F("status_name", "状态说明", "status"),
    _F("contract_id", "合同", "relation", "contract"),
    _F("contract_name", "合同名称", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("opportunity_id", "商机", "relation", "opportunity"),
    _F("opportunity_name", "商机名称", "text"),
    _F("owner_id", "负责人", "owner"),
    _F("owner_name", "负责人", "text"),
    _F("created_time", "创建时间", "datetime"),
)
_PAYMENT_FIELDS = (
    _F("id", "编号", "text"),
    _F("record_number", "回款记录编号", "text"),
    _F("actual_amount", "回款金额", "amount"),
    _F("actual_payer_name", "实际付款方", "text"),
    _F("payment_date", "回款日期", "date"),
    _F("payment_plan_id", "回款计划", "relation", "payment_plan"),
    _F("contract_id", "合同", "relation", "contract"),
    _F("contract_name", "合同名称", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("opportunity_id", "商机", "relation", "opportunity"),
    _F("opportunity_name", "商机名称", "text"),
    _F("confirmation_status", "状态", "status"),
    _F("approval_phase", "审批阶段", "status"),
    _F("creator_id", "登记人", "owner"),
    _F("creator_name", "登记人姓名", "text"),
    _F("invoice_title_text", "发票抬头", "text"),
    _F("license_type", "授权模式", "category"),
    _F("purchase_type", "采购类型", "category"),
    _F("owner_name", "负责人", "text"),
    _F("commission_member_name", "团队成员", "text"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)
_INVOICE_FIELDS = (
    _F("id", "编号", "text"),
    _F("application_number", "申请单号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("contract_id", "合同", "relation", "contract"),
    _F("contract_name", "合同名称", "text"),
    _F("opportunity_id", "商机", "relation", "opportunity"),
    _F("opportunity_name", "商机名称", "text"),
    _F("payment_plan_id", "回款计划", "relation", "payment_plan"),
    _F("payment_plan_stage_name", "回款阶段", "text"),
    _F("invoice_amount", "开票金额", "amount"),
    _F("invoice_type", "发票类型", "category"),
    _F("status", "状态", "status"),
    _F("invoice_effective_status", "发票状态", "status"),
    _F("approval_phase", "审批阶段", "status"),
    _F("applicant_id", "申请人", "owner"),
    _F("applicant_name", "申请人", "text"),
    _F("invoice_title_text", "开票抬头", "text"),
    _F("issued_time", "开票时间", "datetime"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)
_LICENSE_FIELDS = (
    _F("id", "编号", "text"),
    _F("application_number", "申请单号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户名称", "text"),
    _F("deployment_info_id", "部署环境", "relation", "deployment_info"),
    _F("deployment_name", "部署名称", "text"),
    _F("contract_id", "合同", "relation", "contract"),
    _F("contract_name", "合同名称", "text"),
    _F("opportunity_id", "商机", "relation", "opportunity"),
    _F("product_name", "产品", "text"),
    _F("expiry_date", "到期日期", "date"),
    _F("is_permanent", "永久授权", "boolean"),
    _F("license_type", "授权类型", "category"),
    _F("authorized_users", "使用人数", "count"),
    _F("status", "状态", "status"),
    _F("approval_phase", "审批", "status"),
    _F("applicant_id", "申请人", "owner"),
    _F("created_time", "创建时间", "datetime"),
)
_INVOICE_TITLE_FIELDS = (
    _F("id", "编号", "text"),
    _F("title_type", "抬头类型", "category"),
    _F("title", "抬头", "text"),
    _F("taxpayer_id", "纳税人识别号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("is_default", "默认抬头", "boolean"),
    _F("created_time", "创建时间", "datetime"),
)
_LEAD_FIELDS = (
    _F("id", "编号", "text"),
    _F("public_id", "业务 ID", "text"),
    _F("lead_name", "线索名称", "text"),
    _F("city", "城市", "category"),
    _F("contact_name", "联系人", "text"),
    _F("contact_phone", "联系电话", "text"),
    _F("company_scale", "规模", "category"),
    _F("source", "来源", "category"),
    _F("owner_id", "负责人", "owner"),
    _F("status", "状态", "status"),
    _F("product_name", "产品", "text"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后更新", "datetime"),
)
_JOURNEY_FIELDS = (
    _F("id", "编号", "text"),
    _F("public_id", "业务 ID", "text"),
    _F("name", "旅程名称", "text", catalog_key="journey_name"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("customer_name", "客户", "text"),
    _F("owner", "负责人", "owner", catalog_key="owner_id"),
    _F("primary_opportunity_name", "主商机", "text"),
    _F("product_name", "产品", "text"),
    _F("status", "状态", "status"),
    _F("current_board_stage", "当前阶段", "category", catalog_key="stage"),
    _F("current_board_stage_label", "当前阶段名称", "text"),
    _F("cumulative_progress_percent", "累计进度", "count"),
    _F("amount", "商机金额", "amount"),
    _F("contract_amount", "合同金额", "amount", view_codes=_CONTRACT_VIEW),
    _F("payment_remaining_amount", "待回款金额", "amount", view_codes=_PAYMENT_VIEW),
    _F("payment_progress", "回款进度", "count", view_codes=_PAYMENT_VIEW),
    _F("purchase_type", "采购类型", "category"),
    _F("started_at", "开始时间", "datetime"),
    _F("closed_at", "结束时间", "datetime"),
    _F("last_event_at", "最近动态", "datetime"),
    _F("expected_closing_date", "预计成交日期", "date"),
    _F("created_time", "创建时间", "datetime"),
)
_APPROVAL_FIELDS = (
    _F("id", "编号", "text"),
    _F("business_type", "类型", "category"),
    _F("business_id", "业务单据编号", "text"),
    _F("business_public_id", "业务单据业务 ID", "text"),
    _F("application_number", "单号", "text"),
    _F("entity_name", "实体", "text"),
    _F("product_name", "产品", "text"),
    _F("entity_amount", "金额", "amount"),
    _F("status", "状态", "status"),
    _F("submitter_id", "提交人", "owner"),
    _F("submitter_name", "提交人", "text"),
    _F("created_time", "提交时间", "datetime"),
    _F("updated_time", "最后更新", "datetime"),
    _F("overdue_hours", "超时", "count"),
)
_PRODUCT_FIELDS = (
    _F("id", "编号", "text"),
    _F("public_id", "业务 ID", "text"),
    _F("name", "产品", "text"),
    _F("description", "描述", "text"),
    _F("is_active", "是否启用", "boolean"),
    _F("created_time", "创建时间", "datetime"),
)
_CONTACT_FIELDS = (
    _F("id", "编号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("name", "姓名", "text"),
    _F("gender", "性别", "category"),
    _F("position", "职位", "text"),
    _F("is_decision_maker", "决策人", "boolean"),
    _F("mobile", "手机", "text"),
    _F("email", "邮箱", "text"),
    _F("wechat_id", "微信", "text"),
    _F("remark", "备注", "text"),
    _F("reports_to", "汇报对象", "text"),
    _F("is_primary", "主要联系人", "boolean"),
    _F("created_time", "创建时间", "datetime"),
)
_DEPLOYMENT_FIELDS = (
    _F("id", "编号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("deployment_name", "部署名称", "text"),
    _F("server_address", "服务器地址", "text"),
    _F("authorized_users", "授权人数", "count"),
    _F("is_default", "默认部署", "boolean"),
    _F("created_time", "创建时间", "datetime"),
    _F("last_modified_time", "最后修改时间", "datetime"),
)
_ACTIVITY_FIELDS = (
    _F("id", "编号", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("activity_kind", "活动类型", "category"),
    _F("activity_label", "活动类型名称", "text"),
    _F("title", "标题", "text"),
    _F("summary", "摘要", "text"),
    _F("next_action", "下一步", "text"),
    _F("next_follow_time", "下次跟进时间", "datetime"),
    _F("occurred_at", "发生时间", "datetime"),
    _F("owner_id", "负责人", "owner"),
    _F("owner", "负责人姓名", "text"),
    _F("created_time", "创建时间", "datetime"),
    _F("updated_time", "最后更新", "datetime"),
)
_TASK_FIELDS = (
    _F("public_id", "业务 ID", "text"),
    _F("customer", "客户", "text"),
    _F("owner_id", "负责人", "owner"),
    _F("owner", "负责人姓名", "text"),
    _F("creator_id", "创建人", "owner"),
    _F("title", "标题", "text"),
    _F("description", "描述", "text"),
    _F("status", "状态", "status"),
    _F("due_at", "追踪时间", "datetime"),
    _F("due_at_text", "追踪时间说明", "text"),
    _F("overdue_days", "逾期天数", "count"),
    _F("completed_at", "完成时间", "datetime"),
    _F("cancelled_at", "关闭时间", "datetime"),
    _F("created_time", "创建时间", "datetime"),
    _F("updated_time", "最后更新", "datetime"),
)
_COMPLETED_WORK_FIELDS = (
    _F("fact_id", "记录编号", "text"),
    _F("fact_type", "事实类型", "category"),
    _F("source_group", "来源分组", "category"),
    _F("occurred_at", "发生时间", "datetime"),
    _F("customer", "客户", "text"),
    _F("attribution", "归属信息", "text"),
    _F("title", "标题", "text"),
    _F("payload", "详情内容", "text"),
)
_COMMITMENT_FIELDS = (
    _F("public_id", "业务 ID", "text"),
    _F("customer_id", "客户", "relation", "customer"),
    _F("title", "标题", "text"),
    _F("content", "内容", "text"),
    _F("commitment_type", "承诺类型", "category"),
    _F("status", "状态", "status"),
    _F("owner_id", "负责人", "owner"),
    _F("due_at", "承诺到期时间", "datetime"),
    _F("created_time", "创建时间", "datetime"),
)


@dataclass(frozen=True)
class RecordObject:
    """One registered record object and everything an adapter needs to query it safely."""

    resource: CRMResource
    label: str
    path: str
    pagination: Pagination
    response: TypeAdapter[Any]
    items_key: str | None
    id_field: str
    display_field: str
    # The one field declaration; ``fields`` (names, types, capabilities) is derived from it together with the
    # page's own list catalog, so a new field is registered once.
    specs: tuple[_FieldSpec, ...]
    default_sort: str
    access: ObjectAccess
    business_date: str
    verify_route: str
    catalog: ListQueryCatalog | None = None
    params: Mapping[str, ParamField] = field(default_factory=lambda: MappingProxyType({}))
    legacy_sorts: frozenset[str] = frozenset()
    # The query parameter that scopes the object to one customer; required for customer-scoped objects.
    customer_param: str | None = None
    customer_required: bool = False
    default_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    # Served by the existing 2.0 adapter for that endpoint (customer-scoped lists), reused unchanged.
    legacy_adapter: bool = False
    field_aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    filter_aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    mine_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    accessible_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    fields: tuple[RecordField, ...] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "fields",
            _resolve_fields(
                self.specs,
                catalog=self.catalog,
                params=self.params,
                legacy_sorts=self.legacy_sorts,
                customer_param=self.customer_param,
                filter_aliases=self.filter_aliases,
            ),
        )

    @property
    def projection(self) -> frozenset[str]:
        return frozenset(item.key for item in self.fields)

    @property
    def permissions(self) -> frozenset[str] | None:
        codes = (
            self.access.view_codes - {code for code in self.access.view_codes if code.endswith(":view:all")}
        ) | self.access.team_codes
        return codes or None

    def field(self, key: str) -> RecordField | None:
        for item in self.fields:
            if item.key == key:
                return item
        return None


def _resolve_fields(
    specs: Sequence[_FieldSpec],
    *,
    catalog: ListQueryCatalog | None,
    params: Mapping[str, ParamField],
    legacy_sorts: frozenset[str],
    customer_param: str | None,
    filter_aliases: Mapping[str, str] = MappingProxyType({}),
) -> tuple[RecordField, ...]:
    """Registered names and types plus the capabilities the page's own list catalog already declares."""

    fields: list[RecordField] = []
    for spec in specs:
        ops: set[str] = set()
        base_key = spec.catalog_key or spec.key
        aliased_key = filter_aliases.get(base_key, base_key)
        sortable = spec.key in legacy_sorts or aliased_key in legacy_sorts
        catalog_field = catalog.get(aliased_key) if catalog is not None else None
        if catalog_field is not None:
            if catalog_field.supports_filtering():
                by_type = RECORD_OPERATOR_BY_TYPE.get(catalog_field.type, {})
                ops |= {op for op, mapped in by_type.items() if mapped in catalog_field.ops()}
            sortable = sortable or catalog_field.supports_sorting()
        for key in (spec.key, base_key, aliased_key):
            param = params.get(key)
            if param is not None:
                ops |= set(param.ops)
        if spec.key == customer_param:
            ops.add("eq")
        fields.append(
            RecordField(
                key=spec.key,
                label=spec.label,
                kind=spec.kind,  # type: ignore[arg-type]
                catalog_key=spec.catalog_key,
                filter_ops=frozenset(sorted(ops)),  # type: ignore[arg-type]
                sortable=sortable,
                entity=spec.entity,  # type: ignore[arg-type]
                view_codes=spec.view_codes,
            )
        )
    return tuple(fields)


_OPPORTUNITY_PARAMS = MappingProxyType(
    {
        "status": _P("status", _EQ),
        "customer_id": _P("customer_id", _EQ, legacy_only=False),
        "owner_id": _P("owner_id", _IN, legacy_only=False),
        "stage_name": _P("stage_name", _EQ),
        "license_type": _P("license_type", _EQ),
        "purchase_type": _P("purchase_type", _EQ),
        "expected_closing_date": _P("expected_closing_date", _RANGE, split_range=True),
    }
)
_CONTRACT_PARAMS = MappingProxyType(
    {
        "status": _P("status", _EQ),
        "customer_id": _P("customer_id", _EQ, legacy_only=False),
        "owner_id": _P("owner_id", _IN, legacy_only=False),
        "contract_number": _P("contract_number", _TEXT),
        "signing_date": _P("signing_date", _RANGE, split_range=True),
        "effective_date": _P("effective_date", _RANGE, split_range=True),
        "expiry_date": _P("expiry_date", _RANGE, split_range=True),
    }
)
_PLAN_PARAMS = MappingProxyType(
    {
        "status": _P("status", _EQ),
        "owner_id": _P("owner_id", _IN),
        "due_date": _P("due_date", _RANGE, split_range=True),
    }
)
_PAYMENT_PARAMS = MappingProxyType(
    {
        "contract_id": _P("contract_id", _EQ),
        "payment_plan_id": _P("payment_plan_id", _EQ),
        "creator_id": _P("creator_id", _EQ),
        "confirmation_status": _P("confirmation_status", _EQ),
        "payment_date": _P("payment_date", _RANGE, split_range=True),
        "created_time": _P("created_time", _RANGE, split_range=True),
    }
)
_INVOICE_PARAMS = MappingProxyType(
    {
        "status": _P("status", _EQ),
        "customer_id": _P("customer_id", _EQ),
        "contract_id": _P("contract_id", _EQ),
        "payment_plan_id": _P("payment_plan_id", _EQ),
        "invoice_type": _P("invoice_type", _EQ),
        "applicant_id": _P("applicant_id", _EQ),
        "created_time": _P("created_time", _RANGE, split_range=True),
    }
)
_LEAD_PARAMS = MappingProxyType(
    {
        "status": _P("status", _EQ),
        "source": _P("source_public_id", _EQ),
        "city": _P("city", _EQ),
        "owner_id": _P("owner_id", _IN, legacy_only=False),
    }
)
_APPROVAL_PARAMS = MappingProxyType(
    {
        "tab": _P("tab", _EQ, legacy_only=False),
        "business_type": _P("business_type", _EQ),
        "status": _P("status", _EQ),
        "created_time": _P("created_time", _RANGE, split_range=True),
    }
)

RECORD_OBJECTS: Mapping[str, RecordObject] = MappingProxyType(
    {
        "customer": RecordObject(
            resource="customer",
            label="客户",
            path="/v1/customers/",
            pagination="skip_limit",
            response=TypeAdapter(PaginatedResponse[CustomerListResponse]),
            items_key="items",
            id_field="public_id",
            display_field="account_name",
            specs=_CUSTOMER_FIELDS,
            default_sort="created_time",
            access=_CUSTOMER_ACCESS,
            business_date="created_time",
            verify_route="Customers",
            catalog=CUSTOMERS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "industry": _P("industry", _EQ),
                    "city": _P("city", _EQ),
                    "company_scale": _P("company_scale", _EQ),
                    "source": _P("source_public_id", _EQ),
                    "owner_id": _P("owner_id", _IN, legacy_only=False),
                }
            ),
            legacy_sorts=frozenset(
                {"account_name", "city", "status", "industry", "created_time", "last_modified_time", "owner_id"}
            ),
            field_aliases=MappingProxyType({"acquisition_source": "source"}),
            accessible_params=MappingProxyType({"scope": "accessible"}),
        ),
        "opportunity": RecordObject(
            resource="opportunity",
            label="商机",
            path="/v1/opportunities/",
            pagination="skip_limit",
            response=TypeAdapter(PaginatedResponse[OpportunityListResponse]),
            items_key="items",
            id_field="public_id",
            display_field="opportunity_name",
            specs=_OPPORTUNITY_FIELDS,
            default_sort="created_time",
            access=_own_all("opportunity"),
            business_date="actual_closing_date",
            verify_route="Opportunities",
            catalog=OPPORTUNITIES_LIST_QUERY_CATALOG,
            params=_OPPORTUNITY_PARAMS,
            legacy_sorts=frozenset(
                {
                    "created_time",
                    "opportunity_name",
                    "customer_name",
                    "total_amount",
                    "status",
                    "license_type",
                    "purchase_type",
                    "expected_closing_date",
                    "stage_name",
                    "owner_id",
                }
            ),
            customer_param="customer_id",
            field_aliases=MappingProxyType({"current_stage_name": "stage_name"}),
            filter_aliases=MappingProxyType({"actual_closing_date": "expected_closing_date"}),
        ),
        "contract": RecordObject(
            resource="contract",
            label="合同",
            path="/v1/contracts/",
            pagination="skip_limit",
            response=TypeAdapter(PaginatedResponse[ContractListResponse]),
            items_key="items",
            id_field="id",
            display_field="contract_name",
            specs=_CONTRACT_FIELDS,
            default_sort="created_time",
            access=_own_all("contract"),
            business_date="signing_date",
            verify_route="Contracts",
            catalog=CONTRACTS_LIST_QUERY_CATALOG,
            params=_CONTRACT_PARAMS,
            legacy_sorts=frozenset(_CONTRACT_PARAMS) - {"customer_id", "owner_id"},
            customer_param="customer_id",
        ),
        "payment_plan": RecordObject(
            resource="payment_plan",
            label="回款计划",
            path="/v1/payments/payment-plans",
            pagination="page_size",
            response=TypeAdapter(PaginatedResponse[PaymentPlanResponse]),
            items_key="items",
            id_field="id",
            display_field="plan_number",
            specs=_PLAN_FIELDS,
            default_sort="due_date",
            access=_own_all("payment"),
            business_date="due_date",
            verify_route="PaymentPlans",
            catalog=PAYMENT_PLANS_LIST_QUERY_CATALOG,
            params=_PLAN_PARAMS,
            legacy_sorts=frozenset(_PLAN_PARAMS) - {"owner_id"},
            mine_params=MappingProxyType({"me": "true"}),
        ),
        "payment": RecordObject(
            resource="payment",
            label="回款",
            path="/v1/payments/payment-records",
            pagination="page_size",
            response=TypeAdapter(PaymentRecordListResponse),
            items_key="items",
            id_field="id",
            display_field="record_number",
            specs=_PAYMENT_FIELDS,
            default_sort="payment_date",
            access=_own_all("payment"),
            business_date="payment_date",
            verify_route="PaymentRecords",
            catalog=PAYMENT_RECORDS_LIST_QUERY_CATALOG,
            params=_PAYMENT_PARAMS,
            legacy_sorts=frozenset(
                {
                    "record_number",
                    "customer_name",
                    "contract_name",
                    "actual_amount",
                    "payment_date",
                    "confirmation_status",
                    "created_time",
                }
            ),
            mine_params=MappingProxyType({"me": "true"}),
        ),
        "invoice": RecordObject(
            resource="invoice",
            label="发票",
            path="/invoice-applications",
            pagination="skip_limit",
            response=TypeAdapter(InvoicePage),
            items_key="items",
            id_field="id",
            display_field="application_number",
            specs=_INVOICE_FIELDS,
            default_sort="created_time",
            access=_own_all("invoice"),
            business_date="created_time",
            verify_route="Invoices",
            catalog=INVOICES_LIST_QUERY_CATALOG,
            params=_INVOICE_PARAMS,
            legacy_sorts=frozenset(
                {
                    "application_number",
                    "invoice_type",
                    "invoice_amount",
                    "invoice_title_text",
                    "status",
                    "created_time",
                    "issued_time",
                }
            ),
            customer_param="customer_id",
            mine_params=MappingProxyType({"me": "true"}),
        ),
        "license": RecordObject(
            resource="license",
            label="授权",
            path="/v1/license-applications/",
            pagination="plain",
            response=TypeAdapter(list[LicenseApplicationResponse]),
            items_key=None,
            id_field="id",
            display_field="application_number",
            specs=_LICENSE_FIELDS,
            default_sort="created_time",
            access=_CUSTOMER_ACCESS,
            business_date="created_time",
            verify_route="Customers",
            params=MappingProxyType({"opportunity_id": _P("opportunity_id", _EQ)}),
            customer_param="customer_id",
            customer_required=True,
        ),
        "invoice_title": RecordObject(
            resource="invoice_title",
            label="开票抬头",
            path="/invoice-titles",
            pagination="plain",
            response=TypeAdapter(InvoiceTitleListResponse),
            items_key="invoice_titles",
            id_field="id",
            display_field="title",
            specs=_INVOICE_TITLE_FIELDS,
            default_sort="created_time",
            access=_INVOICE_TITLE_ACCESS,
            business_date="created_time",
            verify_route="Customers",
            customer_param="customer_id",
            customer_required=True,
        ),
        "lead": RecordObject(
            resource="lead",
            label="线索",
            path="/v1/leads/",
            pagination="skip_limit",
            response=TypeAdapter(PaginatedResponse[LeadListResponse]),
            items_key="items",
            id_field="public_id",
            display_field="lead_name",
            specs=_LEAD_FIELDS,
            default_sort="created_time",
            access=_own_all("lead"),
            business_date="created_time",
            verify_route="Leads",
            catalog=LEADS_LIST_QUERY_CATALOG,
            params=_LEAD_PARAMS,
            legacy_sorts=frozenset(
                {"lead_name", "city", "company_scale", "status", "created_time", "last_modified_time", "owner_id"}
            ),
        ),
        "business_journey": RecordObject(
            resource="business_journey",
            label="业务旅程",
            path="/v1/business-journeys",
            pagination="skip_limit",
            response=TypeAdapter(PaginatedResponse[BusinessJourneyListItem]),
            items_key="items",
            id_field="public_id",
            display_field="name",
            specs=_JOURNEY_FIELDS,
            default_sort="last_event_at",
            access=_JOURNEY_ACCESS,
            business_date="last_event_at",
            verify_route="BusinessJourneys",
            catalog=BUSINESS_JOURNEYS_LIST_QUERY_CATALOG,
            params=MappingProxyType({"tab": _P("tab", _EQ, legacy_only=False)}),
        ),
        "approval": RecordObject(
            resource="approval",
            label="审批",
            path="/v1/approvals",
            pagination="page_size",
            response=TypeAdapter(ApprovalGenericListResponse),
            items_key="items",
            id_field="id",
            display_field="entity_name",
            specs=_APPROVAL_FIELDS,
            default_sort="created_time",
            access=_APPROVAL_ACCESS,
            business_date="created_time",
            verify_route="ApprovalCenter",
            catalog=APPROVALS_LIST_QUERY_CATALOG,
            params=_APPROVAL_PARAMS,
            legacy_sorts=frozenset({"created_time"}),
            default_params=MappingProxyType({"tab": "pending"}),
        ),
        "product": RecordObject(
            resource="product",
            label="产品",
            path="/v1/products/",
            pagination="plain",
            response=TypeAdapter(list[ProductResponse]),
            items_key=None,
            id_field="public_id",
            display_field="name",
            specs=_PRODUCT_FIELDS,
            default_sort="id",
            access=_PRODUCT_ACCESS,
            business_date="created_time",
            verify_route="SettingsProducts",
            params=MappingProxyType({"is_active": _P("is_active", _EQ)}),
        ),
    }
)


# The closed vocabularies of enum-like filter parameters the list endpoints accept, with the label a
# salesperson reads; the catalog hands them to the model so an enum filter is chosen, not guessed.
FILTER_VOCABULARY: Mapping[tuple[str, str], tuple[tuple[str, str], ...]] = MappingProxyType(
    {
        ("follow_up_task", "due_window"): (
            (FOLLOW_UP_TASK_DUE_WINDOW_TODAY, "今天到期"),
            (FOLLOW_UP_TASK_DUE_WINDOW_TOMORROW, "明天到期"),
            (FOLLOW_UP_TASK_DUE_WINDOW_THIS_WEEK, "本周到期"),
            (FOLLOW_UP_TASK_DUE_WINDOW_NEXT_WEEK, "下周到期"),
            (FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE, "已逾期"),
        ),
        ("approval", "tab"): (
            ("pending", "待我审批"),
            ("processed", "我已处理"),
            ("submitted", "我提交的"),
            ("cc", "抄送我的"),
        ),
    }
)

_LEGACY_SPECS: Mapping[str, tuple[tuple[_FieldSpec, ...], str, str, bool]] = MappingProxyType(
    {
        # resource: (fields, business date, verify route, customer required)
        "contact": (_CONTACT_FIELDS, "created_time", "Customers", True),
        "deployment_info": (_DEPLOYMENT_FIELDS, "created_time", "Customers", True),
        "customer_activity": (_ACTIVITY_FIELDS, "occurred_at", "Customers", True),
        "follow_up_task": (_TASK_FIELDS, "due_at", "CustomerTracking", False),
        "completed_work": (_COMPLETED_WORK_FIELDS, "occurred_at", "CustomerTracking", False),
    }
)
_LEGACY_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "contact": "联系人",
        "deployment_info": "部署信息",
        "customer_activity": "客户活动",
        "follow_up_task": "跟进任务",
        "completed_work": "已完成工作",
    }
)


def _legacy_object(resource: str) -> RecordObject:
    """Lists the 2.0 adapters already serve; capabilities come from the query catalog."""

    definition = CRMQueryCatalog().resolve(resource)  # type: ignore[arg-type]
    specs, business_date, verify_route, customer_required = _LEGACY_SPECS[resource]
    params = MappingProxyType(
        {key: _P(key, frozenset(ops), legacy_only=False) for key, ops in definition.filterable_fields.items()}
    )
    access = (
        _TASK_ACCESS
        if resource == "follow_up_task"
        else _COMPLETED_WORK_ACCESS
        if resource == "completed_work"
        else _CUSTOMER_ACCESS
    )
    display_field = {
        "contact": "name",
        "deployment_info": "deployment_name",
        "customer_activity": "title",
        "follow_up_task": "title",
        "completed_work": "title",
    }[resource]
    return RecordObject(
        resource=cast("CRMResource", resource),
        label=_LEGACY_LABELS[resource],
        path="",
        pagination="skip_limit",
        response=TypeAdapter(list[dict[str, object]]),
        items_key=None,
        id_field={"follow_up_task": "public_id", "completed_work": "fact_id"}.get(resource, "id"),
        display_field=display_field,
        specs=specs,
        default_sort=next(iter(definition.sortable_fields), business_date),
        access=access,
        business_date=business_date,
        verify_route=verify_route,
        params=params,
        legacy_sorts=frozenset(definition.sortable_fields),
        customer_param="customer_id" if customer_required else None,
        customer_required=customer_required,
        legacy_adapter=True,
    )


LEGACY_RECORD_OBJECTS: Mapping[str, RecordObject] = MappingProxyType(
    {resource: _legacy_object(resource) for resource in _LEGACY_SPECS}
)

COMMITMENT_OBJECT = RecordObject(
    resource="sales_commitment",
    label="承诺",
    path="",
    pagination="skip_limit",
    response=None,  # type: ignore[arg-type]
    items_key=None,
    id_field="public_id",
    display_field="title",
    specs=_COMMITMENT_FIELDS,
    default_sort="due_at",
    access=ObjectAccess(view_codes=_CUSTOMER_VIEW, team_codes=_CUSTOMER_TEAM, member_access=True),
    business_date="due_at",
    verify_route="Customers",
    params=MappingProxyType({"status": _P("status", _EQ, legacy_only=False)}),
    customer_param="customer_id",
    customer_required=True,
)


def _is_people_label(label: str, fallback: str) -> bool:
    """A label people read: non-empty, not the raw key, and written in Chinese."""
    return bool(label.strip()) and label != fallback and any("\u4e00" <= ch <= "\u9fff" for ch in label)


def validate_record_registry(objects: Iterable[RecordObject]) -> None:
    """Startup self-check, in the spirit of ``SemanticRegistry``: a bad registration fails the import."""

    sensitive = {"server_license_code", "client_license_code", "bank_account", "contract_file_path"}
    for obj in objects:
        if not _is_people_label(obj.label, obj.resource):
            raise RecordRegistryError(f"{obj.resource}: object needs a Chinese label, got {obj.label!r}")
        # The rule object itself is the declaration; an object nobody may ever query has nothing to register.
        access = obj.access
        if not (access.view_codes or access.team_codes or access.all_or_nothing or access.team_denied_hint):
            raise RecordRegistryError(f"{obj.resource}: explicit visibility rule is required")
        unknown_codes = (obj.access.view_codes | obj.access.extra_codes | obj.access.team_codes) - CATALOG_CODES
        if unknown_codes:
            raise RecordRegistryError(f"{obj.resource}: unknown permission code {sorted(unknown_codes)}")
        if obj.business_date not in obj.projection:
            raise RecordRegistryError(f"{obj.resource}: business_date must be a registered field")
        if not obj.verify_route.strip():
            raise RecordRegistryError(f"{obj.resource}: verify_route is required")
        if obj.id_field not in obj.projection or obj.display_field not in obj.projection:
            raise RecordRegistryError(f"{obj.resource}: id_field and display_field must be registered fields")
        if obj.projection & sensitive:
            raise RecordRegistryError(f"{obj.resource}: sensitive fields must never be registered")
        keys: set[str] = set()
        for item in obj.fields:
            if item.key in keys:
                raise RecordRegistryError(f"{obj.resource}: duplicate field key {item.key}")
            keys.add(item.key)
            if not _is_people_label(item.label, item.key):
                raise RecordRegistryError(f"{obj.resource}.{item.key}: field needs a Chinese label, got {item.label!r}")
            if item.kind == "relation" and item.entity is None:
                raise RecordRegistryError(f"{obj.resource}.{item.key}: relation field must declare its target object")
            unknown = item.filter_ops - _RECORD_OPERATORS
            if unknown:
                raise RecordRegistryError(f"{obj.resource}.{item.key}: unknown record operator {sorted(unknown)}")
        business = obj.field(obj.business_date)
        if business is None or business.kind not in {"date", "datetime"}:
            raise RecordRegistryError(f"{obj.resource}.{obj.business_date}: business_date must be a date field")


def record_object(resource: str) -> RecordObject | None:
    return RECORD_OBJECTS.get(resource)


__all__ = [
    "COMMITMENT_OBJECT",
    "FILTER_VOCABULARY",
    "LEGACY_RECORD_OBJECTS",
    "RECORD_OBJECTS",
    "ParamField",
    "RecordObject",
    "record_object",
    "validate_record_registry",
]
