"""Record objects of the data foundation (CRM-292): one registration per queryable list.

Each object names its existing list endpoint, how the endpoint pages, which response schema it
returns, which fields the unified ``filters``/``sorts`` protocol accepts (the list-query catalog the
page itself uses) and which filters only exist as dedicated legacy parameters. Adapters read this
registration; adding an object means adding one entry here and its tests. Projection whitelists keep
license codes, bank accounts and file paths out of every result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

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
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.query.catalog import CRMQueryCatalog
from app.utils.time import (
    FOLLOW_UP_TASK_DUE_WINDOW_NEXT_WEEK,
    FOLLOW_UP_TASK_DUE_WINDOW_OVERDUE,
    FOLLOW_UP_TASK_DUE_WINDOW_THIS_WEEK,
    FOLLOW_UP_TASK_DUE_WINDOW_TODAY,
    FOLLOW_UP_TASK_DUE_WINDOW_TOMORROW,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.core.list_query.catalog import ListQueryCatalog
    from app.services.agent.query.schemas import CRMResource

Pagination: TypeAlias = Literal["skip_limit", "page_size", "plain"]
_EQ = frozenset({"eq"})
_IN = frozenset({"eq", "in"})
_RANGE = frozenset({"gte", "lte", "between"})
_TEXT = frozenset({"eq", "contains"})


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
    projection: frozenset[str]
    default_sort: str
    # Any of these permission codes lets the caller query; ``None`` means the endpoint decides (customer scope).
    permissions: frozenset[str] | None
    catalog: ListQueryCatalog | None = None
    params: Mapping[str, ParamField] = field(default_factory=lambda: MappingProxyType({}))
    legacy_sorts: frozenset[str] = frozenset()
    # The query parameter that scopes the object to one customer; required for customer-scoped objects.
    customer_param: str | None = None
    customer_required: bool = False
    business_date: str | None = None
    verify_route: str | None = None
    default_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    # Served by the existing 2.0 adapter for that endpoint (customer-scoped lists), reused unchanged.
    legacy_adapter: bool = False
    field_aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    filter_aliases: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    mine_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    accessible_params: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


def _no(*fields: str) -> frozenset[str]:
    return frozenset(fields)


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
            projection=_no(
                "id",
                "public_id",
                "account_name",
                "industry",
                "city",
                "company_scale",
                "source",
                "acquisition_source",
                "owner_id",
                "status",
                "created_time",
                "last_modified_time",
            ),
            default_sort="created_time",
            permissions=frozenset({"customer:view:own", "customer:view:all"}),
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
            legacy_sorts=_no(
                "account_name", "city", "status", "industry", "created_time", "last_modified_time", "owner_id"
            ),
            business_date="created_time",
            verify_route="Customers",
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
            projection=_no(
                "id",
                "public_id",
                "opportunity_number",
                "opportunity_name",
                "customer_id",
                "customer_name",
                "product_name",
                "total_amount",
                "user_count",
                "unit_price",
                "license_type",
                "purchase_type",
                "status",
                "stage_name",
                "current_stage_name",
                "expected_closing_date",
                "actual_closing_date",
                "actual_amount",
                "owner_id",
                "approval_phase",
                "win_probability",
                "deal_journey_id",
                "created_time",
                "last_modified_time",
            ),
            default_sort="created_time",
            permissions=frozenset({"opportunity:view:own", "opportunity:view:all"}),
            catalog=OPPORTUNITIES_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "customer_id": _P("customer_id", _EQ, legacy_only=False),
                    "owner_id": _P("owner_id", _IN, legacy_only=False),
                    "stage_name": _P("stage_name", _EQ),
                    "license_type": _P("license_type", _EQ),
                    "purchase_type": _P("purchase_type", _EQ),
                    "expected_closing_date": _P("expected_closing_date", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no(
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
            ),
            customer_param="customer_id",
            business_date="actual_closing_date",
            verify_route="Opportunities",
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
            projection=_no(
                "id",
                "contract_number",
                "contract_name",
                "customer_id",
                "customer_name",
                "opportunity_id",
                "opportunity_name",
                "user_count",
                "total_amount",
                "license_type",
                "subscription_years",
                "standard_unit_price",
                "status",
                "approval_phase",
                "signing_date",
                "effective_date",
                "expiry_date",
                "owner_id",
                "created_time",
                "last_modified_time",
            ),
            default_sort="created_time",
            permissions=frozenset({"contract:view:own", "contract:view:all"}),
            catalog=CONTRACTS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "customer_id": _P("customer_id", _EQ, legacy_only=False),
                    "owner_id": _P("owner_id", _IN, legacy_only=False),
                    "contract_number": _P("contract_number", _TEXT),
                    "license_type": _P("license_type", _EQ),
                    "signing_date": _P("signing_date", _RANGE, split_range=True),
                    "effective_date": _P("effective_date", _RANGE, split_range=True),
                    "expiry_date": _P("expiry_date", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no(
                "created_time",
                "contract_number",
                "contract_name",
                "customer_name",
                "opportunity_name",
                "total_amount",
                "status",
                "signing_date",
                "effective_date",
                "expiry_date",
                "owner_id",
            ),
            customer_param="customer_id",
            business_date="signing_date",
            verify_route="Contracts",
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
            projection=_no(
                "id",
                "plan_number",
                "stage_name",
                "planned_amount",
                "paid_amount",
                "remaining_amount",
                "due_date",
                "status",
                "status_name",
                "contract_id",
                "contract_name",
                "customer_id",
                "customer_name",
                "opportunity_id",
                "opportunity_name",
                "owner_id",
                "owner_name",
                "created_time",
            ),
            default_sort="due_date",
            permissions=frozenset({"payment:view:own", "payment:view:all"}),
            catalog=PAYMENT_PLANS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "owner_id": _P("owner_id", _IN),
                    "due_date": _P("due_date", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no(
                "plan_number",
                "stage_name",
                "customer_name",
                "contract_name",
                "planned_amount",
                "due_date",
                "status",
                "created_time",
            ),
            business_date="due_date",
            verify_route="PaymentPlans",
            mine_params=MappingProxyType({"me": "true"}),
        ),
        "payment": RecordObject(
            resource="payment",
            label="回款记录",
            path="/v1/payments/payment-records",
            pagination="page_size",
            response=TypeAdapter(PaymentRecordListResponse),
            items_key="items",
            id_field="id",
            display_field="record_number",
            projection=_no(
                "id",
                "record_number",
                "actual_amount",
                "actual_payer_name",
                "payment_date",
                "payment_plan_id",
                "contract_id",
                "contract_name",
                "customer_id",
                "customer_name",
                "opportunity_id",
                "opportunity_name",
                "confirmation_status",
                "approval_phase",
                "creator_id",
                "creator_name",
                "created_time",
            ),
            default_sort="payment_date",
            permissions=frozenset({"payment:view:own", "payment:view:all"}),
            catalog=PAYMENT_RECORDS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "contract_id": _P("contract_id", _EQ),
                    "payment_plan_id": _P("payment_plan_id", _EQ),
                    "creator_id": _P("creator_id", _EQ),
                    "confirmation_status": _P("confirmation_status", _EQ),
                    "payment_date": _P("payment_date", _RANGE, split_range=True),
                    "created_time": _P("created_time", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no(
                "record_number",
                "customer_name",
                "contract_name",
                "actual_amount",
                "payment_date",
                "confirmation_status",
                "created_time",
            ),
            business_date="payment_date",
            verify_route="PaymentRecords",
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
            projection=_no(
                "id",
                "application_number",
                "customer_id",
                "customer_name",
                "contract_id",
                "contract_name",
                "opportunity_id",
                "opportunity_name",
                "payment_plan_id",
                "payment_plan_stage_name",
                "invoice_amount",
                "invoice_type",
                "status",
                "approval_phase",
                "applicant_id",
                "applicant_name",
                "invoice_title_text",
                "issued_time",
                "created_time",
            ),
            default_sort="created_time",
            permissions=frozenset({"invoice:view:own", "invoice:view:all"}),
            catalog=INVOICES_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "customer_id": _P("customer_id", _EQ),
                    "contract_id": _P("contract_id", _EQ),
                    "payment_plan_id": _P("payment_plan_id", _EQ),
                    "invoice_type": _P("invoice_type", _EQ),
                    "applicant_id": _P("applicant_id", _EQ),
                    "created_time": _P("created_time", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no(
                "application_number",
                "invoice_type",
                "invoice_amount",
                "invoice_title_text",
                "status",
                "created_time",
                "issued_time",
            ),
            customer_param="customer_id",
            business_date="created_time",
            verify_route="Invoices",
            mine_params=MappingProxyType({"me": "true"}),
        ),
        "license": RecordObject(
            resource="license",
            label="License",
            path="/v1/license-applications/",
            pagination="plain",
            response=TypeAdapter(list[LicenseApplicationResponse]),
            items_key=None,
            id_field="id",
            display_field="application_number",
            projection=_no(
                "id",
                "application_number",
                "customer_id",
                "customer_name",
                "deployment_info_id",
                "deployment_name",
                "contract_id",
                "contract_name",
                "opportunity_id",
                "product_name",
                "expiry_date",
                "is_permanent",
                "license_type",
                "authorized_users",
                "status",
                "approval_phase",
                "applicant_id",
                "created_time",
            ),
            default_sort="created_time",
            permissions=None,
            params=MappingProxyType({"opportunity_id": _P("opportunity_id", _EQ)}),
            customer_param="customer_id",
            customer_required=True,
            business_date="created_time",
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
            projection=_no("id", "title_type", "title", "taxpayer_id", "customer_id", "is_default", "created_time"),
            default_sort="created_time",
            permissions=None,
            customer_param="customer_id",
            customer_required=True,
            business_date="created_time",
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
            projection=_no(
                "id",
                "public_id",
                "lead_name",
                "city",
                "contact_name",
                "company_scale",
                "source",
                "owner_id",
                "status",
                "product_name",
                "created_time",
                "last_modified_time",
            ),
            default_sort="created_time",
            permissions=frozenset({"lead:view:own", "lead:view:all"}),
            catalog=LEADS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "status": _P("status", _EQ),
                    "source": _P("source_public_id", _EQ),
                    "city": _P("city", _EQ),
                    "owner_id": _P("owner_id", _IN, legacy_only=False),
                }
            ),
            legacy_sorts=_no(
                "lead_name", "city", "company_scale", "status", "created_time", "last_modified_time", "owner_id"
            ),
            business_date="created_time",
            verify_route="Leads",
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
            projection=_no(
                "id",
                "public_id",
                "name",
                "customer_id",
                "customer_name",
                "owner",
                "primary_opportunity_name",
                "product_name",
                "status",
                "current_board_stage",
                "current_board_stage_label",
                "amount",
                "purchase_type",
                "started_at",
                "closed_at",
                "last_event_at",
                "expected_closing_date",
                "created_time",
            ),
            default_sort="last_event_at",
            permissions=None,
            catalog=BUSINESS_JOURNEYS_LIST_QUERY_CATALOG,
            params=MappingProxyType({"tab": _P("tab", _EQ, legacy_only=False)}),
            customer_param=None,
            business_date="last_event_at",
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
            projection=_no(
                "id",
                "business_type",
                "business_id",
                "business_public_id",
                "application_number",
                "entity_name",
                "entity_amount",
                "status",
                "submitter_id",
                "submitter_name",
                "created_time",
                "updated_time",
                "overdue_hours",
            ),
            default_sort="created_time",
            permissions=None,
            catalog=APPROVALS_LIST_QUERY_CATALOG,
            params=MappingProxyType(
                {
                    "tab": _P("tab", _EQ, legacy_only=False),
                    "business_type": _P("business_type", _EQ),
                    "status": _P("status", _EQ),
                    "created_time": _P("created_time", _RANGE, split_range=True),
                }
            ),
            legacy_sorts=_no("created_time"),
            default_params=MappingProxyType({"tab": "pending"}),
            business_date="created_time",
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
            projection=_no("id", "public_id", "name", "description", "is_active", "created_time"),
            default_sort="id",
            permissions=frozenset({"product:view"}),
            params=MappingProxyType({"is_active": _P("is_active", _EQ)}),
            business_date="created_time",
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


def _legacy_object(resource: str, label: str, customer_required: bool) -> RecordObject:
    """Lists the 2.0 adapters already serve; fields come from the query catalog."""

    definition = CRMQueryCatalog().resolve(resource)  # type: ignore[arg-type]
    return RecordObject(
        resource=resource,  # type: ignore[arg-type]
        label=label,
        path="",
        pagination="skip_limit",
        response=TypeAdapter(list[dict[str, object]]),
        items_key=None,
        id_field={"follow_up_task": "public_id", "completed_work": "fact_id"}.get(resource, "id"),
        display_field={
            "contact": "name",
            "deployment_info": "deployment_name",
            "customer_activity": "title",
            "follow_up_task": "title",
            "completed_work": "title",
        }[resource],
        projection=frozenset(definition.projection_fields),
        default_sort=next(iter(definition.sortable_fields), "created_time"),
        permissions=None,
        params=MappingProxyType(
            {key: _P(key, frozenset(ops), legacy_only=False) for key, ops in definition.filterable_fields.items()}
        ),
        legacy_sorts=frozenset(definition.sortable_fields),
        customer_param="customer_id" if customer_required else None,
        customer_required=customer_required,
        business_date={
            "contact": "created_time",
            "deployment_info": "created_time",
            "customer_activity": "occurred_at",
            "follow_up_task": "tracking_time",
            "completed_work": "occurred_at",
        }.get(resource),
        legacy_adapter=True,
    )


LEGACY_RECORD_OBJECTS: Mapping[str, RecordObject] = MappingProxyType(
    {
        "contact": _legacy_object("contact", "联系人", True),
        "deployment_info": _legacy_object("deployment_info", "部署信息", True),
        "customer_activity": _legacy_object("customer_activity", "客户活动", True),
        "follow_up_task": _legacy_object("follow_up_task", "跟进任务", False),
        "completed_work": _legacy_object("completed_work", "已完成工作", False),
    }
)


def record_object(resource: str) -> RecordObject | None:
    return RECORD_OBJECTS.get(resource)


def validate_theme_record_consistency() -> None:
    """Assert every theme-backed RecordObject agrees with its ThemeDefinition permissions & business_date."""

    for theme in DATA_SEMANTIC_REGISTRY.themes():
        record = RECORD_OBJECTS.get(theme.key)
        if record is None:
            continue
        expected_perms = frozenset({theme.own_permission, theme.all_permission})
        if record.permissions != expected_perms:
            raise ValueError(
                f"RECORD_OBJECTS[{theme.key!r}].permissions={record.permissions!r} "
                f"does not match ThemeDefinition permissions {expected_perms!r}"
            )
        if record.business_date != theme.business_date:
            raise ValueError(
                f"RECORD_OBJECTS[{theme.key!r}].business_date={record.business_date!r} "
                f"does not match ThemeDefinition.business_date={theme.business_date!r}"
            )


validate_theme_record_consistency()
