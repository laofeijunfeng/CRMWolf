"""Opportunity theme."""

from __future__ import annotations

from app.models.opportunity import Opportunity
from app.services.agent.bi.semantic_registry import (
    DimensionDefinition,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.customer_analysis_rules import (
    AMOUNT_BAND_SEGMENTS,
    AMOUNT_BAND_UPPER_BOUNDS,
    LICENSE_TYPE_SEGMENTS,
)

_DIMENSIONS = (
    DimensionDefinition("status", "商机状态", "status"),
    DimensionDefinition("purchase_type", "购买类型", "purchase_type"),
    DimensionDefinition("license_type", "授权类型", "license_type", segments=LICENSE_TYPE_SEGMENTS),
    DimensionDefinition("current_stage_name", "当前阶段", "current_stage_name"),
    DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
    DimensionDefinition(
        "amount_band",
        "商机金额段",
        "total_amount",
        segments=AMOUNT_BAND_SEGMENTS,
        upper_bounds=AMOUNT_BAND_UPPER_BOUNDS,
    ),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    DimensionDefinition("expected_closing_date", "预计成交日期", "expected_closing_date", kind="temporal"),
    DimensionDefinition("actual_closing_date", "实际成交日期", "actual_closing_date", kind="temporal"),
    DimensionDefinition("customer", "客户", "customer_id", kind="entity", entity="customer"),
    DimensionDefinition("opportunity", "商机", "id", kind="entity", entity="opportunity"),
)

OPPORTUNITY_THEME = ThemeDefinition(
    key="opportunity",
    label="商机",
    model=Opportunity,
    adapter_key="bi_compiler",
    own_permission="opportunity:view:own",
    all_permission="opportunity:view:all",
    own_predicate="owner",
    verify_route_name="Opportunities",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(
        MetricDefinition("opportunity_count", "商机数", "count", "number", "可见商机数量"),
        MetricDefinition(
            "opportunity_total_amount", "商机金额", "sum", "money", "商机预计金额合计", field="total_amount"
        ),
        MetricDefinition(
            "opportunity_avg_amount", "平均商机金额", "avg", "money", "商机预计金额平均值", field="total_amount"
        ),
        MetricDefinition(
            "won_opportunity_count", "赢单数", "count", "number", "赢单商机数量", base_rule="won_opportunity"
        ),
        MetricDefinition(
            "won_amount",
            "赢单金额",
            "sum",
            "money",
            "赢单商机实际成交金额合计",
            field="actual_amount",
            base_rule="won_opportunity",
        ),
    ),
    joins=(
        JoinDefinition("customer", "many_to_one", "customer_id", "id"),
        JoinDefinition("contract", "one_to_many", "id", "opportunity_id"),
    ),
    public_id_column="public_id",
    display_column="opportunity_name",
    business_date="actual_closing_date",
)
