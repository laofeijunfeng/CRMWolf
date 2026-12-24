"""Permission-filtered metadata catalog the loop hands to the model each turn (ADR 0011 §3, CRM-292)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

from app.services.agent.bi.rule_registry import RULES
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    CatalogDimension,
    CatalogField,
    CatalogMeasure,
    CatalogObject,
    DataCatalog,
    MeasureOperator,
    RuleInfo,
)
from app.services.agent.data.labels import all_record_objects
from app.services.agent.data.objects import RECORD_OBJECTS, RecordObject

if TYPE_CHECKING:
    from app.services.agent.query.schemas import AnalyticsComparePeriod, AnalyticsTimeGrain

MEASURE_OPERATORS: tuple[MeasureOperator, ...] = ("count", "sum", "avg", "min", "max")
TIME_GRAINS: tuple[AnalyticsTimeGrain, ...] = ("day", "week", "month", "quarter", "year")
COMPARE_PERIODS: tuple[AnalyticsComparePeriod, ...] = ("mom", "qoq", "yoy", "previous_period")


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
        )
        for item in obj.fields
        if not item.view_codes or item.view_codes & permission_codes
    ]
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
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        if not theme.has_view(permission_codes):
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
                )
                for item in record.fields
                if item.key not in theme_keys and (not item.view_codes or item.view_codes & permission_codes)
            )
        dimensions = [CatalogDimension(key=item.key, label=item.label, kind=item.kind) for item in theme.dimensions]
        hidden = {item.key for item in theme.fields if item.view_codes and not item.view_codes & permission_codes}
        named = [
            CatalogMeasure(key=metric.key, label=metric.label, definition=metric.definition)
            for metric in theme.metrics
            if metric.field not in hidden
        ]
        named += [
            CatalogMeasure(key=metric.key, label=metric.label, definition=metric.definition)
            for metric in theme.derived_metrics
        ]
        relations: list[str] = sorted({join.target for join in theme.joins if join.cardinality == "many_to_one"})
        if record is not None and record.customer_param:
            relations.append("customer")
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
    rules = [
        RuleInfo(key=rule.key, label=rule.label, definition=rule.definition, applies_to=sorted(rule.applies_to))
        for rule in RULES.values()
    ]
    return DataCatalog(
        objects=objects,
        rules=rules,
        measure_operators=list(MEASURE_OPERATORS),
        time_grains=list(TIME_GRAINS),
        compare_periods=list(COMPARE_PERIODS),
    )


__all__ = ["DataCatalog", "build_data_catalog"]
