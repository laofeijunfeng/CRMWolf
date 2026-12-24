"""Business journey theme (CRM-305): the journey list page's four metrics, aggregable under the page rule.

The three derived metrics and the opportunity amount come from ``journey_metric_rules`` — the single
caliber source the page endpoints read — joined as grouped derived tables. Visibility is the page's own
predicate (customer owner, opportunity owner or active customer member), and each contract / payment
field names the view permission it needs.
"""

from __future__ import annotations

from app.models.deal_journey import CustomerDealJourney
from app.services.agent.bi.semantic_registry import (
    AMOUNT_OPERATORS,
    COUNT_OPERATORS,
    OWNER_OPERATORS,
    STATUS_OPERATORS,
    TEMPORAL_OPERATORS,
    TEXT_OPERATORS,
    DerivedTableDefinition,
    DimensionDefinition,
    FieldDefinition,
    FieldKind,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.journey_metric_rules import metric_source

_CONTRACT_VIEW = frozenset({"contract:view:own", "contract:view:all"})
_PAYMENT_VIEW = frozenset({"payment:view:own", "payment:view:all"})

_DIMENSIONS = (
    DimensionDefinition("status", "状态", "status"),
    DimensionDefinition("customer", "客户", "customer_id", kind="entity", entity="customer"),
    DimensionDefinition("started_at", "开始时间", "started_at", kind="temporal"),
    DimensionDefinition("closed_at", "结束时间", "closed_at", kind="temporal"),
    DimensionDefinition("last_event_at", "最近动态", "last_event_at", kind="temporal"),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
)

_SOURCES = (
    DerivedTableDefinition(
        key="opportunity",
        build=lambda team_id: metric_source("opportunity", team_id),
        columns=frozenset({"amount"}),
    ),
    DerivedTableDefinition(
        key="contract",
        build=lambda team_id: metric_source("contract", team_id),
        columns=frozenset({"contract_count", "signed_count", "contract_amount"}),
    ),
    DerivedTableDefinition(
        key="payment",
        build=lambda team_id: metric_source("payment", team_id),
        columns=frozenset(
            {
                "plan_count",
                "record_count",
                "planned_amount",
                "paid_amount",
                "payment_remaining_amount",
                "payment_progress",
            }
        ),
    ),
)

_DERIVED_LABELS: dict[str, str] = {
    "contract_count": "合同数",
    "signed_count": "已签合同数",
    "contract_amount": "合同金额",
    "plan_count": "回款计划数",
    "record_count": "回款记录数",
    "planned_amount": "计划回款金额",
    "paid_amount": "已回款金额",
    "payment_remaining_amount": "待回款金额",
    "payment_progress": "回款进度",
}
_DERIVED_COUNTS = frozenset({"contract_count", "signed_count", "plan_count", "record_count", "payment_progress"})


def _derived_field(key: str, source: str, view_codes: frozenset[str]) -> FieldDefinition:
    """A contract / payment field names the view permission a filter, sort or aggregate needs."""
    kind: FieldKind = "count" if key in _DERIVED_COUNTS else "amount"
    operators = COUNT_OPERATORS if kind == "count" else AMOUNT_OPERATORS
    return FieldDefinition(key, _DERIVED_LABELS[key], key, kind, operators, source=source, view_codes=view_codes)


_FIELDS = (
    FieldDefinition("public_id", "业务 ID", "public_id", "text", TEXT_OPERATORS),
    FieldDefinition("name", "旅程名称", "name", "text", TEXT_OPERATORS, sortable=True),
    FieldDefinition("status", "状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("customer_id", "客户", "customer_id", "relation", OWNER_OPERATORS, entity="customer"),
    FieldDefinition("started_at", "开始时间", "started_at", "datetime", TEMPORAL_OPERATORS),
    FieldDefinition("closed_at", "结束时间", "closed_at", "datetime", TEMPORAL_OPERATORS),
    FieldDefinition("last_event_at", "最近动态", "last_event_at", "datetime", TEMPORAL_OPERATORS),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS),
    # Derived from the primary opportunity (no extra permission: the journey rule already gates visibility).
    FieldDefinition("amount", "商机金额", "amount", "amount", AMOUNT_OPERATORS, source="opportunity"),
    # Derived from contracts; the contract view permission is required to filter or aggregate them.
    *(_derived_field(key, "contract", _CONTRACT_VIEW) for key in ("contract_count", "signed_count", "contract_amount")),
    # Derived from payment plans and confirmed records; the payment view permission gates them.
    *(
        _derived_field(key, "payment", _PAYMENT_VIEW)
        for key in (
            "plan_count",
            "record_count",
            "planned_amount",
            "paid_amount",
            "payment_remaining_amount",
            "payment_progress",
        )
    ),
)

BUSINESS_JOURNEY_THEME = ThemeDefinition(
    key="business_journey",
    label="业务旅程",
    model=CustomerDealJourney,
    adapter_key="bi_compiler",
    own_permission="customer:view:own",
    all_permission="customer:view:all",
    extra_own_permissions=("customer:view:all", "opportunity:view:own", "opportunity:view:all"),
    extra_team_permissions=("opportunity:view:all",),
    own_predicate="journey_visibility",
    verify_route_name="BusinessJourneys",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(
        MetricDefinition("journey_count", "旅程数", "count", "number", "可见业务旅程数量"),
        MetricDefinition(
            "journey_amount_total",
            "商机金额合计",
            "sum",
            "money",
            "各旅程主商机预计金额的合计；没有主商机的旅程按 0 计",
            field="amount",
        ),
        MetricDefinition(
            "journey_contract_count_total",
            "合同数合计",
            "sum",
            "number",
            "各旅程未删除、未撤销合同（含草稿）的份数合计",
            field="contract_count",
        ),
        MetricDefinition(
            "journey_contract_amount_total",
            "合同金额合计",
            "sum",
            "money",
            "各旅程未删除、未撤销合同（含草稿）的金额合计；没有合同的旅程不计入",
            field="contract_amount",
        ),
        MetricDefinition(
            "journey_planned_amount_total",
            "计划回款金额合计",
            "sum",
            "money",
            "各旅程未作废回款计划的计划金额合计",
            field="planned_amount",
        ),
        MetricDefinition(
            "journey_paid_amount_total",
            "已回款金额合计",
            "sum",
            "money",
            "各旅程已确认入账回款记录的金额合计",
            field="paid_amount",
        ),
        MetricDefinition(
            "journey_payment_remaining_total",
            "待回款金额合计",
            "sum",
            "money",
            "各旅程未作废回款计划金额减去已确认入账回款后的合计（最低为 0）；"
            "没有回款计划的旅程不计入",
            field="payment_remaining_amount",
        ),
        MetricDefinition(
            "journey_payment_progress_avg",
            "平均回款进度",
            "avg",
            "number",
            "各旅程回款进度（取整百分比）的平均值；没有回款计划的旅程不参与",
            field="payment_progress",
        ),
    ),
    joins=(
        JoinDefinition("customer", "many_to_one", "customer_id", "id"),
        JoinDefinition("opportunity", "many_to_one", "primary_opportunity_id", "id"),
    ),
    derived_tables=_SOURCES,
    public_id_column="public_id",
    display_column="name",
    business_date="last_event_at",
    fields=_FIELDS,
)
