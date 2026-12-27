"""Permission-filtered metadata catalog the loop hands to the model each turn (ADR 0011 §3, CRM-292)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

from app.services.agent.bi.rule_registry import RULES
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    CatalogDenied,
    CatalogDimension,
    CatalogField,
    CatalogMeasure,
    CatalogObject,
    CatalogValue,
    DataCatalog,
    MeasureOperator,
    RuleInfo,
)
from app.services.agent.data.labels import all_record_objects
from app.services.agent.data.objects import FILTER_VOCABULARY, RECORD_OBJECTS, RecordObject

if TYPE_CHECKING:
    from app.services.agent.query.schemas import AnalyticsComparePeriod, AnalyticsTimeGrain, CRMResource

MEASURE_OPERATORS: tuple[MeasureOperator, ...] = ("count", "sum", "avg", "min", "max")
TIME_GRAINS: tuple[AnalyticsTimeGrain, ...] = ("day", "week", "month", "quarter", "year")
COMPARE_PERIODS: tuple[AnalyticsComparePeriod, ...] = ("mom", "qoq", "yoy", "previous_period")


_FILTER_PARAM_LABELS: dict[str, str] = {
    "due_window": "到期范围",
    "tab": "列表页签",
    "window": "时间范围",
    "customer_id": "客户",
    "customer_name": "客户名称",
    "tracking_content": "追踪内容",
    "status_label": "状态说明",
    "tracking_time": "追踪时间",
    "keyword": "关键词",
}


def _vocab_values(resource: str, key: str, alias: str | None = None) -> list[CatalogValue]:
    raw = FILTER_VOCABULARY.get((resource, key))
    if raw is None and alias is not None:
        raw = FILTER_VOCABULARY.get((resource, alias))
    return [CatalogValue(value=value, label=label) for value, label in (raw or ())]


def _extra_filter_fields(obj: RecordObject, covered: set[str]) -> list[CatalogField]:
    """Parameters that only filter (跟进任务的 due_window, 审批的 tab) so the model can name them."""

    extra_keys = sorted(
        (set(obj.params) | ({obj.customer_param} if obj.customer_param else set())) - covered
    )
    result: list[CatalogField] = []
    for key in extra_keys:
        param = obj.params.get(key)
        filter_ops = sorted(param.ops) if param is not None else (["eq"] if key == obj.customer_param else [])
        result.append(
            CatalogField(
                key=key,
                label=_FILTER_PARAM_LABELS.get(key, key),
                kind="filter",
                aggregable=False,
                filter_ops=filter_ops,
                sortable=key in obj.legacy_sorts,
                entity="customer" if key == obj.customer_param else None,
                values=_vocab_values(obj.resource, key),
            )
        )
    return result


def _record_object_entry(obj: RecordObject, permission_codes: frozenset[str]) -> CatalogObject | None:
    """One record-only object as the caller may see it: every fact comes from the registration."""

    if not obj.access.allows(permission_codes):
        return None
    fields = [
        CatalogField(
            key=item.key,
            label=item.label,
            kind=item.kind,
            # Record-only objects stay detail-only this round (decision Q4=A); the field type still says what it is.
            aggregable=False,
            filter_ops=sorted(item.filter_ops),
            sortable=item.sortable,
            entity=item.entity,
            values=_vocab_values(obj.resource, item.key),
        )
        for item in obj.fields
        if not item.view_codes or item.view_codes & permission_codes
    ]
    fields.extend(_extra_filter_fields(obj, {item.key for item in obj.fields}))
    relations = {item.entity for item in obj.fields if item.entity}
    if obj.customer_param:
        relations.add("customer")
    return CatalogObject(
        resource=obj.resource,
        label=obj.label,
        aggregable=False,
        record_query=True,
        scope=cast("Literal['all', 'own']", obj.access.catalog_scope(permission_codes)),
        business_date=obj.business_date,
        fields=fields,
        dimensions=[],
        named_metrics=[],
        rules=[rule.key for rule in RULES.values() if obj.resource in rule.applies_to],
        relations=sorted(relations),
    )

def build_data_catalog(permission_codes: frozenset[str]) -> DataCatalog:
    objects: list[CatalogObject] = []
    denied: dict[CRMResource, str] = {}
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        if not theme.has_view(permission_codes):
            denied.setdefault(theme.key, theme.label)
            continue
        record = RECORD_OBJECTS.get(theme.key)
        theme_keys = {item.key for item in theme.fields}
        fields = [
            CatalogField(
                key=item.key,
                label=item.label,
                kind=item.kind,
                aggregable=item.aggregable,
                filter_ops=sorted(item.filter_ops),
                sortable=item.sortable,
                entity=item.entity,
                values=_vocab_values(
                    theme.key,
                    item.key,
                    record.field_aliases.get(item.key) if record is not None else None,
                ),
            )
            # A field guarded by a view permission the caller lacks is not offered at all (CRM-305).
            for item in theme.fields
            if not item.view_codes or item.view_codes & permission_codes
        ]
        if record is not None:
            # Projection-only fields (names, summaries, the journey metrics) are registered on the record
            # object; they are filterable and sortable there but never aggregable.
            fields.extend(
                CatalogField(
                    key=item.key,
                    label=item.label,
                    kind=item.kind,
                    aggregable=False,
                    filter_ops=sorted(item.filter_ops),
                    sortable=item.sortable,
                    entity=item.entity,
                    values=_vocab_values(theme.key, item.key),
                )
                for item in record.fields
                if item.key not in theme_keys and (not item.view_codes or item.view_codes & permission_codes)
            )
            covered = theme_keys | {item.key for item in record.fields} | set(record.field_aliases.values())
            fields.extend(_extra_filter_fields(record, covered))
        dimensions = [CatalogDimension(key=item.key, label=item.label, kind=item.kind) for item in theme.dimensions]
        hidden = {item.key for item in theme.fields if item.view_codes and not item.view_codes & permission_codes}
        named = [
            CatalogMeasure(
                key=metric.key,
                label=metric.label,
                definition=metric.definition,
                operator=metric.operator,
                field=metric.field,
            )
            for metric in theme.metrics
            if metric.field not in hidden
        ]
        # A derived metric is called the way its numerator is; the compiler resolves both sides from the key.
        for derived in theme.derived_metrics:
            numerator = theme.metric(derived.numerator)
            named.append(
                CatalogMeasure(
                    key=derived.key,
                    label=derived.label,
                    definition=derived.definition,
                    operator=numerator.operator if numerator is not None else "count",
                    field=numerator.field if numerator is not None else None,
                )
            )
        relation_set = {join.target for join in theme.joins if join.cardinality == "many_to_one"}
        if record is not None and record.customer_param:
            relation_set.add("customer")
        relations: list[str] = sorted(relation_set)
        objects.append(
            CatalogObject(
                resource=theme.key,
                label=theme.label,
                aggregable=True,
                record_query=record is not None,
                scope="all" if theme.has_team(permission_codes) else "own",
                business_date=theme.business_date,
                fields=fields,
                dimensions=dimensions,
                named_metrics=named,
                rules=[rule.key for rule in RULES.values() if theme.key in rule.applies_to],
                relations=relations,
            )
        )
    # Objects that are also themes were already emitted above (with aggregation); the rest are record-only.
    for obj in all_record_objects():
        if DATA_SEMANTIC_REGISTRY.get(obj.resource) is not None:
            continue
        entry = _record_object_entry(obj, permission_codes)
        if entry is not None:
            objects.append(entry)
        else:
            denied.setdefault(obj.resource, obj.label)
    rules = [
        RuleInfo(key=rule.key, label=rule.label, definition=rule.definition, applies_to=sorted(rule.applies_to))
        for rule in RULES.values()
    ]
    return DataCatalog(
        objects=objects,
        denied=[CatalogDenied(resource=key, label=label) for key, label in sorted(denied.items())],
        rules=rules,
        measure_operators=list(MEASURE_OPERATORS),
        time_grains=list(TIME_GRAINS),
        compare_periods=list(COMPARE_PERIODS),
    )


__all__ = ["DataCatalog", "build_data_catalog"]
