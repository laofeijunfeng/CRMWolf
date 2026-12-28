"""Per-resource summary column catalogs derived from canonical ListQueryCatalogs."""

from __future__ import annotations

from app.core.list_query.catalogs.business_journeys import (
    BUSINESS_JOURNEYS_LIST_QUERY_CATALOG,
    JOURNEY_METRIC_FIELD_PERMISSIONS,
)
from app.core.list_query.catalogs.contracts import CONTRACTS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.customers import (
    CUSTOMER_METRIC_FIELD_PERMISSIONS,
    CUSTOMERS_LIST_QUERY_CATALOG,
)
from app.core.list_query.catalogs.follow_up_tasks import FOLLOW_UP_TASKS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.invoices import INVOICES_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.leads import LEADS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.opportunities import OPPORTUNITIES_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.payment_plans import PAYMENT_PLANS_LIST_QUERY_CATALOG
from app.core.list_query.catalogs.payment_records import PAYMENT_RECORDS_LIST_QUERY_CATALOG
from app.core.list_summary.types import SummaryColumnSpec, specs_from_catalog
from app.models.payment import PaymentRecord

OPPORTUNITIES_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    OPPORTUNITIES_LIST_QUERY_CATALOG,
    kind_map={
        "total_amount": "currency",
        "user_count": "number",
        "win_probability": "percent",
        "expected_closing_date": "date",
        "created_time": "date",
        "last_modified_time": "date",
        "opportunity_name": "text",
        "customer_name": "text",
        "product_name": "text",
        "stage_name": "text",
        "owner_id": "enum",
        "license_type": "enum",
        "purchase_type": "enum",
        "status": "enum",
        "approval_phase": "enum",
    },
)

BUSINESS_JOURNEYS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    BUSINESS_JOURNEYS_LIST_QUERY_CATALOG,
    kind_map={
        "amount": "currency",
        "contract_amount": "currency",
        "payment_remaining_amount": "currency",
        "payment_progress": "percent",
        "expected_closing_date": "date",
        "last_event_at": "date",
        "started_at": "date",
        "created_time": "date",
        "journey_name": "text",
        "customer_name": "text",
        "product_name": "text",
        "owner_id": "enum",
        "purchase_type": "enum",
        "status": "enum",
    },
    permission_map=JOURNEY_METRIC_FIELD_PERMISSIONS,
)

CUSTOMERS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    CUSTOMERS_LIST_QUERY_CATALOG,
    kind_map={
        "open_opportunity_amount": "currency",
        "total_contract_amount": "currency",
        "total_paid_amount": "currency",
        "pending_payment_amount": "currency",
        "overdue_payment_amount": "currency",
        "license_authorized_users": "number",
        "days_since_last_touchpoint": "number",
        "touchpoint_count_30d": "number",
        "avg_activity_score_30d": "number",
        "days_until_license_expiry": "number",
        "deployment_count": "number",
        "open_opportunity_count": "number",
        "won_opportunity_count": "number",
        "lost_opportunity_count": "number",
        "contract_count": "number",
        "contact_count": "number",
        "license_expiry_date": "date",
        "last_touchpoint_at": "date",
        "last_contract_signed_date": "date",
        "created_time": "date",
        "last_modified_time": "date",
        "returned_time": "date",
        "account_name": "text",
        "primary_contact_name": "text",
        "primary_contact_mobile": "text",
        "collaborators": "text",
        "city": "text",
        "default_procurement_method": "text",
        "product_name": "text",
        "creator": "text",
        "highest_opportunity_stage": "text",
        "owner_id": "enum",
        "company_scale": "enum",
        "status": "enum",
        "license_status": "enum",
        "source": "enum",
        "last_touchpoint_kind": "enum",
        "has_overdue_followup": "enum",
        "payment_health_status": "enum",
        "has_decision_maker": "enum",
    },
    permission_map=CUSTOMER_METRIC_FIELD_PERMISSIONS,
)

CONTRACTS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    CONTRACTS_LIST_QUERY_CATALOG,
    kind_map={
        "total_amount": "currency",
        "standard_unit_price": "currency",
        "subscription_years": "number",
        "license_authorized_users": "number",
        "license_expiry_date": "date",
        "signing_date": "date",
        "effective_date": "date",
        "expiry_date": "date",
        "created_time": "date",
        "contract_number": "text",
        "contract_name": "text",
        "customer_name": "text",
        "opportunity_name": "text",
        "license_type": "enum",
        "purchase_type": "enum",
        "status": "enum",
        "owner_id": "enum",
    },
)

PAYMENT_PLANS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    PAYMENT_PLANS_LIST_QUERY_CATALOG,
    kind_map={
        "planned_amount": "currency",
        "due_date": "date",
        "plan_number": "text",
        "stage_name": "text",
        "customer_name": "text",
        "contract_name": "text",
        "status": "enum",
    },
)

PAYMENT_RECORDS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    PAYMENT_RECORDS_LIST_QUERY_CATALOG,
    kind_map={
        "actual_amount": "currency",
        "payment_date": "date",
        "created_time": "date",
        "record_number": "text",
        "customer_name": "text",
        "actual_payer_name": "text",
        "invoice_title_text": "text",
        "contract_name": "text",
        "owner_name": "text",
        "commission_member_name": "text",
        "license_type": "enum",
        "purchase_type": "enum",
        "confirmation_status": "enum",
        "approval_status": "enum",
    },
    extra_specs=(
        SummaryColumnSpec(key="renewal_amount", kind="currency", expression=PaymentRecord.renewal_amount),
        SummaryColumnSpec(key="expansion_amount", kind="currency", expression=PaymentRecord.expansion_amount),
        SummaryColumnSpec(key="renewal_headcount", kind="number", expression=PaymentRecord.renewal_headcount),
        SummaryColumnSpec(key="expansion_headcount", kind="number", expression=PaymentRecord.expansion_headcount),
    ),
)

INVOICES_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    INVOICES_LIST_QUERY_CATALOG,
    kind_map={
        "invoice_amount": "currency",
        "created_time": "date",
        "issued_time": "date",
        "application_number": "text",
        "customer_name": "text",
        "contract_name": "text",
        "invoice_title_text": "text",
        "applicant_name": "text",
        "invoice_type": "enum",
        "status": "enum",
        "invoice_effective_status": "enum",
    },
)

LEADS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    LEADS_LIST_QUERY_CATALOG,
    kind_map={
        "created_time": "date",
        "last_modified_time": "date",
        "lead_name": "text",
        "contact_name": "text",
        "contact_phone": "text",
        "city": "text",
        "product_name": "text",
        "owner_id": "enum",
        "source": "enum",
        "company_scale": "enum",
        "status": "enum",
    },
)

FOLLOW_UP_TASKS_SUMMARY_SPECS: tuple[SummaryColumnSpec, ...] = specs_from_catalog(
    FOLLOW_UP_TASKS_LIST_QUERY_CATALOG,
    kind_map={
        "tracking_time": "date",
        "task_kind": "enum",
        "linked_entity_type": "enum",
        "customer_name": "text",
        "product_name": "text",
        "tracking_content": "text",
        "owner_id": "enum",
        "creator_id": "enum",
        "status_label": "enum",
    },
)
