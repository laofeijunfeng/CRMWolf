# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Payment plan and payment record themes."""

from __future__ import annotations

from app.models.payment import PaymentPlan, PaymentRecord
from app.services.agent.bi.semantic_registry import (
    AMOUNT_OPERATORS,
    CATEGORY_OPERATORS,
    OWNER_OPERATORS,
    STATUS_OPERATORS,
    TEMPORAL_OPERATORS,
    TEXT_OPERATORS,
    DerivedMetric,
    DimensionDefinition,
    FieldDefinition,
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
    DimensionDefinition("contract", "合同", "contract_id", kind="entity", entity="contract"),
    DimensionDefinition("payment_plan", "回款计划", "id", kind="entity", entity="payment_plan"),
)

_PLAN_FIELDS = (
    FieldDefinition("plan_number", "计划编号", "plan_number", "text", TEXT_OPERATORS),
    FieldDefinition("stage_name", "阶段", "stage_name", "category", CATEGORY_OPERATORS),
    FieldDefinition("planned_amount", "计划回款金额", "planned_amount", "amount", AMOUNT_OPERATORS, sortable=True),
    FieldDefinition("due_date", "计划回款日期", "due_date", "date", TEMPORAL_OPERATORS),
    FieldDefinition("status", "回款计划状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("contract_id", "合同", "contract_id", "relation", OWNER_OPERATORS, entity="contract"),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS),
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
        MetricDefinition(
            "overdue_amount",
            "逾期未回款金额",
            "sum",
            "money",
            "有效合同下逾期回款计划的未核销金额合计（扣除已审批回款）",
            field="planned_amount",
            base_rule="overdue_plan",
            measure="approved_unpaid",
        ),
        MetricDefinition(
            "outstanding_amount",
            "待回款金额",
            "sum",
            "money",
            "有效合同下未完成回款计划的未核销金额合计（扣除已审批回款；与客户列表「待回款金额」同一口径）",
            field="planned_amount",
            base_rule="unpaid_plan",
            measure="approved_unpaid",
        ),
        MetricDefinition(
            "overdue_contract_count",
            "逾期合同数",
            "count",
            "number",
            "有效合同下存在逾期未核销回款计划的合同数（按合同去重）",
            field="contract_id",
            base_rule="overdue_plan",
        ),
    ),
    joins=(
        JoinDefinition("contract", "many_to_one", "contract_id", "id"),
        JoinDefinition("payment", "one_to_many", "id", "payment_plan_id"),
    ),
    public_id_column="id",
    display_column="plan_number",
    business_date="due_date",
    fields=_PLAN_FIELDS,
)

_RECORD_DIMENSIONS = (
    DimensionDefinition("confirmation_status", "确认状态", "confirmation_status"),
    DimensionDefinition("creator_id", "登记人", "creator_id", person=True),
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

_RECORD_FIELDS = (
    FieldDefinition("record_number", "回款记录编号", "record_number", "text", TEXT_OPERATORS),
    FieldDefinition("actual_amount", "回款金额", "actual_amount", "amount", AMOUNT_OPERATORS, sortable=True),
    FieldDefinition("renewal_amount", "续费金额", "renewal_amount", "amount", AMOUNT_OPERATORS),
    FieldDefinition("expansion_amount", "扩容金额", "expansion_amount", "amount", AMOUNT_OPERATORS),
    FieldDefinition("payment_date", "回款日期", "payment_date", "date", TEMPORAL_OPERATORS),
    FieldDefinition("confirmed_time", "确认入账时间", "confirmed_time", "datetime", TEMPORAL_OPERATORS),
    FieldDefinition("confirmation_status", "确认状态", "confirmation_status", "status", STATUS_OPERATORS),
    FieldDefinition("approval_phase", "审批阶段", "approval_phase", "status", STATUS_OPERATORS),
    FieldDefinition("creator_id", "登记人", "creator_id", "owner", OWNER_OPERATORS),
    FieldDefinition(
        "payment_plan_id",
        "回款计划",
        "payment_plan_id",
        "relation",
        OWNER_OPERATORS,
        entity="payment_plan",
    ),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS),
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
        MetricDefinition("payment_amount_total", "回款金额", "sum", "money", "实际回款金额合计", field="actual_amount"),
        MetricDefinition(
            "payment_avg_amount", "平均回款金额", "avg", "money", "实际回款金额平均值", field="actual_amount"
        ),
        MetricDefinition(
            "confirmed_payment_amount",
            "已确认回款金额",
            "sum",
            "money",
            "财务已确认入账的回款金额合计（与销售看板口径一致；个人范围按合同创建人过滤）",
            field="actual_amount",
            base_rule="confirmed_payment",
        ),
    ),
    joins=(JoinDefinition("payment_plan", "many_to_one", "payment_plan_id", "id"),),
    business_date="payment_date",
    derived_metrics=(
        DerivedMetric(
            key="payment_rate",
            label="回款率",
            definition="已确认回款金额 / 看板合同金额（分母为 0 时返回空）",
            numerator="confirmed_payment_amount",
            denominator="dashboard_contract_amount",
        ),
    ),
    fields=_RECORD_FIELDS,
)
