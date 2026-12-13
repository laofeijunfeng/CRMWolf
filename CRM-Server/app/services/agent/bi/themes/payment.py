"""Payment plan and payment record themes."""

from __future__ import annotations

from app.models.payment import PaymentPlan, PaymentRecord
from app.services.agent.bi.semantic_registry import (
    DimensionDefinition,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.customer_analysis_rules import AMOUNT_BAND_SEGMENTS, AMOUNT_BAND_UPPER_BOUNDS

_PLAN_DIMENSIONS = (
    DimensionDefinition("status", "回款计划状态", "status"),
    DimensionDefinition("due_date", "计划回款日期", "due_date", kind="temporal"),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
)

PAYMENT_PLAN_THEME = ThemeDefinition(
    key="payment_plan",
    label="回款计划",
    model=PaymentPlan,
    adapter_key="bi_compiler",
    own_permission="payment:view:own",
    all_permission="payment:view:all",
    own_predicate="contract_owner",
    verify_route_name="PaymentPlans",
    query=ThemeQueryFields.from_dimensions(_PLAN_DIMENSIONS),
    dimensions=_PLAN_DIMENSIONS,
    metrics=(
        MetricDefinition("payment_plan_count", "回款计划数", "count", "number", "回款计划数量"),
        MetricDefinition(
            "planned_amount_total", "计划回款金额", "sum", "money", "计划回款金额合计", field="planned_amount"
        ),
    ),
    joins=(
        JoinDefinition("contract", "many_to_one", "contract_id", "id"),
        JoinDefinition("payment", "one_to_many", "id", "payment_plan_id"),
    ),
)

_RECORD_DIMENSIONS = (
    DimensionDefinition("confirmation_status", "确认状态", "confirmation_status"),
    DimensionDefinition("creator_id", "登记人", "creator_id"),
    DimensionDefinition(
        "amount_band",
        "回款金额段",
        "actual_amount",
        segments=AMOUNT_BAND_SEGMENTS,
        upper_bounds=AMOUNT_BAND_UPPER_BOUNDS,
    ),
    DimensionDefinition("payment_date", "回款日期", "payment_date", kind="temporal"),
    DimensionDefinition("confirmed_time", "确认入账时间", "confirmed_time", kind="temporal"),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
)

PAYMENT_THEME = ThemeDefinition(
    key="payment",
    label="回款",
    model=PaymentRecord,
    adapter_key="bi_compiler",
    own_permission="payment:view:own",
    all_permission="payment:view:all",
    own_predicate="contract_creator",
    verify_route_name="PaymentRecords",
    query=ThemeQueryFields.from_dimensions(_RECORD_DIMENSIONS),
    dimensions=_RECORD_DIMENSIONS,
    metrics=(
        MetricDefinition("payment_count", "回款笔数", "count", "number", "回款记录数量"),
        MetricDefinition(
            "payment_amount_total", "回款金额", "sum", "money", "实际回款金额合计", field="actual_amount"
        ),
        MetricDefinition(
            "payment_avg_amount", "平均回款金额", "avg", "money", "实际回款金额平均值", field="actual_amount"
        ),
    ),
    joins=(JoinDefinition("payment_plan", "many_to_one", "payment_plan_id", "id"),),
)
