"""Permission-filtered metadata catalog the loop hands to the model each turn (ADR 0011 §3, CRM-292)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.agent.bi.rule_registry import RULES
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.adapters import COMMITMENT_OBJECT
from app.services.agent.data.contracts import (
    CatalogDimension,
    CatalogField,
    CatalogMeasure,
    CatalogObject,
    DataCatalog,
    MeasureOperator,
    RuleInfo,
)
from app.services.agent.data.objects import LEGACY_RECORD_OBJECTS, RECORD_OBJECTS, RecordObject

if TYPE_CHECKING:
    from app.services.agent.query.schemas import AnalyticsComparePeriod, AnalyticsTimeGrain

MEASURE_OPERATORS: tuple[MeasureOperator, ...] = ("count", "sum", "avg", "min", "max")
TIME_GRAINS: tuple[AnalyticsTimeGrain, ...] = ("day", "week", "month", "quarter", "year")
COMPARE_PERIODS: tuple[AnalyticsComparePeriod, ...] = ("mom", "qoq", "yoy", "previous_period")


def _record_object_entry(obj: RecordObject, permission_codes: frozenset[str]) -> CatalogObject | None:
    if obj.permissions is not None and not obj.permissions & permission_codes:
        return None
    # An object whose grant has no ``:view:all`` variant (team master data) is all-or-nothing.
    all_codes = {code for code in (obj.permissions or ()) if code.endswith(":view:all")}
    catalog = obj.catalog
    filterable = (
        {item.key: sorted(item.ops()) for item in catalog.fields if item.supports_filtering()}
        if catalog is not None
        else {}
    )
    for key, param in obj.params.items():
        filterable.setdefault(key, sorted(param.ops))
    if obj.customer_param:
        filterable.setdefault(obj.customer_param, ["eq"])
    sortable = {item.key for item in catalog.fields if item.supports_sorting()} if catalog is not None else set()
    sortable |= set(obj.legacy_sorts)
    fields = [
        CatalogField(
            key=key,
            label=key,
            kind="attribute",
            aggregable=False,
            filter_ops=filterable.get(key, []),
            sortable=key in sortable,
        )
        for key in sorted(obj.projection)
    ]
    relations = ["customer"] if obj.customer_param else []
    return CatalogObject(
        resource=obj.resource,
        label=obj.label,
        aggregable=False,
        record_query=True,
        scope="all" if (not all_codes or all_codes & permission_codes) else "own",
        business_date=obj.business_date,
        fields=fields,
        dimensions=[],
        named_metrics=[],
        rules=[],
        relations=relations,
    )


def build_data_catalog(permission_codes: frozenset[str]) -> DataCatalog:
    objects: list[CatalogObject] = []
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        if not {theme.own_permission, theme.all_permission} & permission_codes:
            continue
        record = RECORD_OBJECTS.get(theme.key)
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
            for item in theme.fields
        ]
        dimensions = [CatalogDimension(key=item.key, label=item.label, kind=item.kind) for item in theme.dimensions]
        named = [
            CatalogMeasure(key=metric.key, label=metric.label, definition=metric.definition) for metric in theme.metrics
        ]
        named += [
            CatalogMeasure(key=metric.key, label=metric.label, definition=metric.definition)
            for metric in theme.derived_metrics
        ]
        relations: list[str] = sorted({join.target for join in theme.joins if join.cardinality == "many_to_one"})
        if record is not None and record.customer_param:
            relations.append("customer")
        all_codes = {theme.all_permission}
        objects.append(
            CatalogObject(
                resource=theme.key,
                label=theme.label,
                aggregable=True,
                record_query=record is not None,
                scope="all" if all_codes & permission_codes else "own",
                business_date=theme.business_date,
                fields=fields,
                dimensions=dimensions,
                named_metrics=named,
                rules=[rule.key for rule in RULES.values() if theme.key in rule.applies_to],
                relations=relations,
            )
        )
    # Objects that are also themes were already emitted above (with aggregation); the rest are record-only.
    for obj in (*RECORD_OBJECTS.values(), *LEGACY_RECORD_OBJECTS.values(), COMMITMENT_OBJECT):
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
