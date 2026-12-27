"""Permission-filtered metadata catalog the loop hands to the model each turn (ADR 0011 §3, CRM-292)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.services.agent.bi.rule_registry import RULES
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.adapters import COMMITMENT_OBJECT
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
from app.services.agent.data.objects import (
    FILTER_VOCABULARY,
    LEGACY_RECORD_OBJECTS,
    RECORD_OBJECTS,
    RecordObject,
)

if TYPE_CHECKING:
    from app.services.agent.query.schemas import AnalyticsComparePeriod, AnalyticsTimeGrain, CRMResource

MEASURE_OPERATORS: tuple[MeasureOperator, ...] = ("count", "sum", "avg", "min", "max")
TIME_GRAINS: tuple[AnalyticsTimeGrain, ...] = ("day", "week", "month", "quarter", "year")
COMPARE_PERIODS: tuple[AnalyticsComparePeriod, ...] = ("mom", "qoq", "yoy", "previous_period")


def _record_field_metadata(obj: RecordObject) -> tuple[dict[str, list[str]], set[str]]:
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
    return filterable, sortable


def _vocab_values(resource: str, key: str, alias: str | None = None) -> list[CatalogValue]:
    raw = FILTER_VOCABULARY.get((resource, key))
    if raw is None and alias is not None:
        raw = FILTER_VOCABULARY.get((resource, alias))
    return [CatalogValue(value=value, label=label) for value, label in (raw or ())]


def _record_object_entry(obj: RecordObject, permission_codes: frozenset[str]) -> CatalogObject | None:
    if obj.permissions is not None and not obj.permissions & permission_codes:
        return None
    # An object whose grant has no ``:view:all`` variant (team master data) is all-or-nothing.
    all_codes = {code for code in (obj.permissions or ()) if code.endswith(":view:all")}
    filterable, sortable = _record_field_metadata(obj)
    # A parameter that only filters (跟进任务的 due_window, 审批的 tab) is listed too: the model can only
    # filter by what the catalog names.
    fields = [
        CatalogField(
            key=key,
            label=key,
            kind="attribute" if key in obj.projection else "filter",
            aggregable=False,
            filter_ops=filterable.get(key, []),
            sortable=key in sortable,
            values=_vocab_values(obj.resource, key),
        )
        for key in sorted(set(obj.projection) | set(obj.params))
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


def _readable(permissions: frozenset[str], own: str, all_: str) -> bool:
    return bool({own, all_} & permissions)


def build_data_catalog(permission_codes: frozenset[str]) -> DataCatalog:
    objects: list[CatalogObject] = []
    denied: dict[CRMResource, str] = {}
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        if not _readable(permission_codes, theme.own_permission, theme.all_permission):
            denied.setdefault(theme.key, theme.label)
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
                values=_vocab_values(
                    theme.key,
                    item.key,
                    record.field_aliases.get(item.key) if record is not None else None,
                ),
            )
            for item in theme.fields
        ]
        if record is not None:
            filterable, sortable = _record_field_metadata(record)
            covered = {item.key for item in theme.fields} | set(record.field_aliases.values())
            extra_keys = sorted(
                (set(record.params) | ({record.customer_param} if record.customer_param else set())) - covered
            )
            for key in extra_keys:
                fields.append(
                    CatalogField(
                        key=key,
                        label=key,
                        kind="attribute" if key in record.projection else "filter",
                        aggregable=False,
                        filter_ops=filterable.get(key, []),
                        sortable=key in sortable,
                        values=_vocab_values(theme.key, key),
                    )
                )
        dimensions = [CatalogDimension(key=item.key, label=item.label, kind=item.kind) for item in theme.dimensions]
        named = [
            CatalogMeasure(
                key=metric.key,
                label=metric.label,
                definition=metric.definition,
                operator=metric.operator,
                field=metric.field,
            )
            for metric in theme.metrics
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
