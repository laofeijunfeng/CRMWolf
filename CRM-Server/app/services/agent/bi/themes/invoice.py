
"""Invoice application theme (CRM-313): completes the 9-object unified BI semantic registry."""

from __future__ import annotations

from app.models.invoice import InvoiceApplication
from app.services.agent.bi.semantic_registry import (
    AMOUNT_OPERATORS,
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

_DIMENSIONS = (
    DimensionDefinition("status", "状态", "status"),
    DimensionDefinition("invoice_type", "发票类型", "invoice_type"),
    DimensionDefinition("approval_phase", "审批阶段", "approval_phase"),
    DimensionDefinition("applicant_id", "申请人", "applicant_id", person=True),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    DimensionDefinition("issued_time", "开票时间", "issued_time", kind="temporal"),
    DimensionDefinition("customer", "客户", "customer_id", kind="entity", entity="customer"),
    DimensionDefinition("contract", "合同", "contract_id", kind="entity", entity="contract"),
)

_FIELDS = (
    FieldDefinition("application_number", "申请单号", "application_number", "text", TEXT_OPERATORS),
    FieldDefinition("customer_id", "客户", "customer_id", "relation", OWNER_OPERATORS, entity="customer"),
    FieldDefinition("contract_id", "合同", "contract_id", "relation", OWNER_OPERATORS, entity="contract"),
    FieldDefinition("opportunity_id", "商机", "opportunity_id", "relation", OWNER_OPERATORS, entity="opportunity"),
    FieldDefinition(
        "payment_plan_id", "回款计划", "payment_plan_id", "relation", OWNER_OPERATORS, entity="payment_plan"
    ),
    FieldDefinition("invoice_amount", "开票金额", "invoice_amount", "amount", AMOUNT_OPERATORS, sortable=True),
    FieldDefinition("invoice_type", "发票类型", "invoice_type", "category", CATEGORY_OPERATORS),
    FieldDefinition("status", "状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("approval_phase", "审批阶段", "approval_phase", "status", STATUS_OPERATORS),
    FieldDefinition("applicant_id", "申请人", "applicant_id", "owner", OWNER_OPERATORS),
    FieldDefinition("invoice_title_text", "开票抬头", "invoice_title_text", "text", TEXT_OPERATORS),
    FieldDefinition("issued_time", "开票时间", "issued_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition(
        "last_modified_time", "最后修改时间", "last_modified_time", "datetime", TEMPORAL_OPERATORS, sortable=True
    ),
)

INVOICE_THEME = ThemeDefinition(
    key="invoice",
    label="发票",
    model=InvoiceApplication,
    adapter_key="bi_compiler",
    own_permission="invoice:view:own",
    all_permission="invoice:view:all",
    own_predicate="applicant",
    verify_route_name="Invoices",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(
        MetricDefinition("invoice_count", "发票数", "count", "number", "可见发票申请数量"),
        MetricDefinition(
            "invoice_amount_total", "开票金额", "sum", "money", "发票申请金额合计", field="invoice_amount"
        ),
        MetricDefinition(
            "invoice_avg_amount", "平均开票金额", "avg", "money", "发票申请金额平均值", field="invoice_amount"
        ),
    ),
    joins=(
        JoinDefinition("customer", "many_to_one", "customer_id", "id"),
        JoinDefinition("contract", "many_to_one", "contract_id", "id"),
        JoinDefinition("opportunity", "many_to_one", "opportunity_id", "id"),
        JoinDefinition("payment_plan", "many_to_one", "payment_plan_id", "id"),
    ),
    public_id_column="id",
    display_column="application_number",
    business_date="created_time",
    fields=_FIELDS,
)
