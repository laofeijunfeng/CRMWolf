"""Customer theme: also the single declaration of the customer detail query."""

from __future__ import annotations

from types import MappingProxyType

from app.models.customer import Customer
from app.services.agent.bi.semantic_registry import (
    CATEGORY_OPERATORS,
    OWNER_OPERATORS,
    STATUS_OPERATORS,
    TEMPORAL_OPERATORS,
    TEXT_OPERATORS,
    DimensionDefinition,
    FieldDefinition,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)

_CUSTOMER_FIELDS = (
    FieldDefinition("public_id", "客户编号", "public_id", "text", TEXT_OPERATORS),
    FieldDefinition("account_name", "客户名称", "account_name", "text", TEXT_OPERATORS, sortable=True),
    FieldDefinition("industry", "行业", "industry", "category", CATEGORY_OPERATORS, sortable=True),
    FieldDefinition("city", "城市", "city", "category", CATEGORY_OPERATORS, sortable=True),
    FieldDefinition("company_scale", "公司规模", "company_scale", "category", CATEGORY_OPERATORS),
    FieldDefinition("acquisition_source", "客户来源", "source", "category", CATEGORY_OPERATORS),
    FieldDefinition("status", "客户状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("owner_id", "负责人", "owner_id", "owner", OWNER_OPERATORS),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition(
        "last_modified_time", "最后修改时间", "last_modified_time", "datetime", TEMPORAL_OPERATORS, sortable=True
    ),
    FieldDefinition("returned_time", "退回公海时间", "returned_time", "datetime", TEMPORAL_OPERATORS),
    FieldDefinition("license_expiry_date", "License 到期日", "license_expiry_date", "date", TEMPORAL_OPERATORS),
    FieldDefinition(
        "license_authorized_users", "License 授权人数", "license_authorized_users", "count", CATEGORY_OPERATORS
    ),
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
    fields=_CUSTOMER_FIELDS,
)
