# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Customer activity theme (CRM-313): follow-ups and meeting minutes inheriting customer visibility."""

from __future__ import annotations

from app.models.customer_activity import CustomerActivity
from app.services.agent.bi.semantic_registry import (
    CATEGORY_OPERATORS,
    COUNT_OPERATORS,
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
    DimensionDefinition("activity_kind", "活动类型", "activity_kind"),
    DimensionDefinition("effectiveness_is_valid", "是否有效跟进", "effectiveness_is_valid"),
    DimensionDefinition("submission_source", "提交来源", "submission_source"),
    DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
    DimensionDefinition("occurred_at", "发生时间", "occurred_at", kind="temporal"),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    DimensionDefinition("customer", "客户", "customer_id", kind="entity", entity="customer"),
)

_FIELDS = (
    FieldDefinition("customer_id", "客户", "customer_id", "relation", OWNER_OPERATORS, entity="customer"),
    FieldDefinition("activity_kind", "活动类型", "activity_kind", "category", CATEGORY_OPERATORS),
    FieldDefinition("title", "标题", "title", "text", TEXT_OPERATORS),
    FieldDefinition("submission_source", "提交来源", "submission_source", "category", CATEGORY_OPERATORS),
    FieldDefinition("processing_status", "整理状态", "processing_status", "status", STATUS_OPERATORS),
    FieldDefinition("effectiveness_score", "跟进评分", "effectiveness_score", "count", COUNT_OPERATORS),
    FieldDefinition(
        "effectiveness_is_valid", "是否有效跟进", "effectiveness_is_valid", "boolean", CATEGORY_OPERATORS
    ),
    FieldDefinition("owner_id", "负责人", "owner_id", "owner", OWNER_OPERATORS),
    FieldDefinition("creator_id", "创建人", "creator_id", "owner", OWNER_OPERATORS),
    FieldDefinition("occurred_at", "发生时间", "occurred_at", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition("updated_time", "最后更新", "updated_time", "datetime", TEMPORAL_OPERATORS),
)

CUSTOMER_ACTIVITY_THEME = ThemeDefinition(
    key="customer_activity",
    label="客户活动",
    model=CustomerActivity,
    adapter_key="customer_activities_api",
    own_permission="customer:view:own",
    all_permission="customer:view:all",
    own_predicate="customer_activity_visibility",
    verify_route_name="Customers",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(
        MetricDefinition("activity_count", "活动数", "count", "number", "可见客户活动数量（跟进记录/会议纪要）"),
        MetricDefinition(
            "activity_avg_score",
            "平均跟进评分",
            "avg",
            "decimal",
            "可见客户活动的最终评分均值",
            field="effectiveness_score",
        ),
    ),
    joins=(JoinDefinition("customer", "many_to_one", "customer_id", "id"),),
    public_id_column="id",
    display_column="title",
    business_date="occurred_at",
    fields=_FIELDS,
)
