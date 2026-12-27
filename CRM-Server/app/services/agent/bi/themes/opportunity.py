# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Opportunity theme."""

from __future__ import annotations

from app.models.opportunity import Opportunity
from app.services.agent.bi.semantic_registry import (
    AMOUNT_OPERATORS,
    CATEGORY_OPERATORS,
    COUNT_OPERATORS,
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
from app.services.customer_analysis_rules import (
    AMOUNT_BAND_SEGMENTS,
    AMOUNT_BAND_UPPER_BOUNDS,
    LICENSE_TYPE_SEGMENTS,
)

_DIMENSIONS = (
    DimensionDefinition("status", "状态", "status"),
    DimensionDefinition("purchase_type", "采购类型", "purchase_type"),
    DimensionDefinition("license_type", "授权模式", "license_type", segments=LICENSE_TYPE_SEGMENTS),
    DimensionDefinition("current_stage_name", "当前阶段", "current_stage_name"),
    DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
    DimensionDefinition("product_id", "所属产品", "product_id"),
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

_FIELDS = (
    FieldDefinition("public_id", "业务 ID", "public_id", "text", TEXT_OPERATORS),
    FieldDefinition("opportunity_number", "商机编号", "opportunity_number", "text", TEXT_OPERATORS),
    FieldDefinition("opportunity_name", "商机名称", "opportunity_name", "text", TEXT_OPERATORS, sortable=True),
    FieldDefinition("customer_id", "客户", "customer_id", "relation", OWNER_OPERATORS, entity="customer"),
    FieldDefinition("product_id", "产品", "product_id", "relation", OWNER_OPERATORS, entity="product"),
    FieldDefinition("total_amount", "预计金额", "total_amount", "amount", AMOUNT_OPERATORS, sortable=True),
    FieldDefinition("actual_amount", "成交金额", "actual_amount", "amount", AMOUNT_OPERATORS),
    FieldDefinition("unit_price", "单价", "unit_price", "amount", AMOUNT_OPERATORS),
    FieldDefinition("user_count", "用户数", "user_count", "count", COUNT_OPERATORS),
    FieldDefinition("subscription_years", "订阅年限", "subscription_years", "count", COUNT_OPERATORS),
    FieldDefinition("decision_maker_count", "决策人数", "decision_maker_count", "count", COUNT_OPERATORS),
    FieldDefinition("win_probability", "赢率", "win_probability", "count", COUNT_OPERATORS),
    FieldDefinition("status", "状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("approval_phase", "审批", "approval_phase", "status", STATUS_OPERATORS),
    FieldDefinition("purchase_type", "采购类型", "purchase_type", "category", CATEGORY_OPERATORS),
    FieldDefinition("license_type", "授权模式", "license_type", "category", CATEGORY_OPERATORS),
    FieldDefinition("current_stage_name", "当前阶段", "current_stage_name", "category", CATEGORY_OPERATORS),
    FieldDefinition("owner_id", "负责人", "owner_id", "owner", OWNER_OPERATORS),
    FieldDefinition("expected_closing_date", "预计成交日期", "expected_closing_date", "date", TEMPORAL_OPERATORS),
    FieldDefinition("actual_closing_date", "实际成交日期", "actual_closing_date", "date", TEMPORAL_OPERATORS),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition(
        "last_modified_time", "最后修改时间", "last_modified_time", "datetime", TEMPORAL_OPERATORS, sortable=True
    ),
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
            "opportunity_customer_count",
            "商机客户数",
            "count",
            "number",
            "有商机的客户数，按客户去重",
            field="customer_id",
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
    derived_metrics=(
        DerivedMetric(
            key="opportunities_per_customer",
            label="每客户平均商机数",
            definition="商机数 / 有商机的客户数，客户按去重计数；分母为 0 时返回空",
            numerator="opportunity_count",
            denominator="opportunity_customer_count",
            value_format="decimal",
        ),
    ),
    public_id_column="public_id",
    display_column="opportunity_name",
    business_date="actual_closing_date",
    fields=_FIELDS,
)
