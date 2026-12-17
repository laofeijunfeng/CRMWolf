"""Lead theme (CRM-292 data foundation; not part of the 2.0 default registry)."""

from __future__ import annotations

from app.models.lead import Lead
from app.services.agent.bi.semantic_registry import (
    CATEGORY_OPERATORS,
    OWNER_OPERATORS,
    STATUS_OPERATORS,
    TEMPORAL_OPERATORS,
    TEXT_OPERATORS,
    DimensionDefinition,
    FieldDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)

_DIMENSIONS = (
    DimensionDefinition("status", "线索状态", "status"),
    DimensionDefinition("company_scale", "团队规模", "company_scale"),
    DimensionDefinition("city", "所在城市", "city"),
    DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    DimensionDefinition("last_modified_time", "最后修改时间", "last_modified_time", kind="temporal"),
)

_FIELDS = (
    FieldDefinition("public_id", "线索编号", "public_id", "text", TEXT_OPERATORS),
    FieldDefinition("lead_name", "线索名称", "lead_name", "text", TEXT_OPERATORS, sortable=True),
    FieldDefinition("contact_name", "联系人", "contact_name", "text", TEXT_OPERATORS),
    FieldDefinition("contact_phone", "联系人手机", "contact_phone", "text", TEXT_OPERATORS),
    FieldDefinition("city", "所在城市", "city", "category", CATEGORY_OPERATORS),
    FieldDefinition("company_scale", "团队规模", "company_scale", "category", CATEGORY_OPERATORS),
    FieldDefinition("source", "线索来源", "source", "category", CATEGORY_OPERATORS),
    FieldDefinition("status", "线索状态", "status", "status", STATUS_OPERATORS),
    FieldDefinition("owner_id", "负责人", "owner_id", "owner", OWNER_OPERATORS),
    FieldDefinition("created_time", "创建时间", "created_time", "datetime", TEMPORAL_OPERATORS, sortable=True),
    FieldDefinition(
        "last_modified_time", "最后修改时间", "last_modified_time", "datetime", TEMPORAL_OPERATORS, sortable=True
    ),
)

LEAD_THEME = ThemeDefinition(
    key="lead",
    label="线索",
    model=Lead,
    adapter_key="bi_compiler",
    own_permission="lead:view:own",
    all_permission="lead:view:all",
    own_predicate="owner",
    verify_route_name="Leads",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(MetricDefinition("lead_count", "线索数", "count", "number", "可见线索数量"),),
    public_id_column="public_id",
    display_column="lead_name",
    business_date="created_time",
    fields=_FIELDS,
)
