"""Customer theme: also the single declaration of the customer detail query."""

from __future__ import annotations

from types import MappingProxyType

from app.models.customer import Customer
from app.services.agent.bi.semantic_registry import (
    DimensionDefinition,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)

CUSTOMER_THEME = ThemeDefinition(
    key="customer",
    label="客户",
    model=Customer,
    adapter_key="customers_api",
    own_permission="customer:view:own",
    all_permission="customer:view:all",
    own_predicate="owner_or_member",
    verify_route_name="Customers",
    query=ThemeQueryFields(
        default_projection=("public_id", "account_name", "city", "industry", "status", "owner"),
        projection_fields=frozenset(
            {
                "public_id",
                "account_name",
                "city",
                "industry",
                "status",
                "owner",
                "owner_id",
                "acquisition_source",
                "company_scale",
                "created_time",
                "last_modified_time",
            }
        ),
        filterable_fields=MappingProxyType(
            {
                "public_id": frozenset({"eq"}),
                "account_name": frozenset({"eq", "contains"}),
                "city": frozenset({"eq", "in"}),
                "industry": frozenset({"eq", "in", "not_in"}),
                "status": frozenset({"eq", "in", "not_in"}),
                "owner_id": frozenset({"eq", "in"}),
                "acquisition_source": frozenset({"eq", "in"}),
                "company_scale": frozenset({"eq", "in"}),
                "created_time": frozenset({"gte", "lte", "between"}),
                "keyword": frozenset({"contains"}),
            }
        ),
        sortable_fields=frozenset({"created_time", "last_modified_time", "account_name", "city", "status"}),
        relations=frozenset({"contacts", "activities", "opportunities", "contracts", "payments", "invoices"}),
    ),
    dimensions=(
        DimensionDefinition("industry", "行业", "industry"),
        DimensionDefinition("city", "城市", "city"),
        DimensionDefinition("company_scale", "公司规模", "company_scale"),
        DimensionDefinition("status", "客户状态", "status"),
        DimensionDefinition("acquisition_source", "客户来源", "source"),
        DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
        DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    ),
    metrics=(MetricDefinition("customer_count", "客户数", "count", "number", "可见客户数量"),),
    joins=(
        JoinDefinition("opportunity", "one_to_many", "id", "customer_id"),
        JoinDefinition("contract", "one_to_many", "id", "customer_id"),
    ),
    public_id_column="public_id",
    display_column="account_name",
    business_date="created_time",
)
