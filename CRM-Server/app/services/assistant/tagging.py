
"""Shared object/field/caliber/permission tagging for eval, trace and uncovered questions (CRM-307).

Every key here comes from the CRM-305 registries (record objects, semantic themes, business rules,
registered ambiguities and the permission catalog). Nothing invents a second taxonomy, and display
labels are always resolved on demand from the registries rather than duplicated into stored rows.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.permissions.catalog import CATALOG_CODES
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY
from app.services.agent.bi.rule_registry import RULES
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.labels import all_record_objects, field_label, object_label

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from app.services.assistant.loop.contracts import LoopNominationFlat, LoopToolCall, LoopTraceStep

MAX_OBJECTS = 16
MAX_FIELDS = 32
MAX_CALIBERS = 16
MAX_PERMISSIONS = 32
_KEY_LIMIT = 96

_BoundedKey = Annotated[str, Field(min_length=1, max_length=_KEY_LIMIT)]


def _dedupe(items: Iterable[str], limit: int) -> list[str]:
    seen: list[str] = []
    for raw in items:
        key = str(raw).strip()
        if not key or key in seen:
            continue
        seen.append(key[:_KEY_LIMIT])
        if len(seen) >= limit:
            break
    return seen


class CaseTags(BaseModel):
    """Declared object, field and caliber coverage of one evaluation case (permissions live on the case itself)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    objects: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_OBJECTS)
    fields: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_FIELDS)
    calibers: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_CALIBERS)

    @field_validator("objects", mode="before")
    @classmethod
    def _clean_objects(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_OBJECTS)

    @field_validator("fields", mode="before")
    @classmethod
    def _clean_fields(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_FIELDS)

    @field_validator("calibers", mode="before")
    @classmethod
    def _clean_calibers(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_CALIBERS)


class TagSet(BaseModel):
    """Structured tag snapshot carried by a trace tool call or an uncovered-question row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    objects: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_OBJECTS)
    fields: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_FIELDS)
    calibers: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_CALIBERS)
    permissions: list[_BoundedKey] = Field(default_factory=list, max_length=MAX_PERMISSIONS)

    @field_validator("objects", mode="before")
    @classmethod
    def _clean_objects(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_OBJECTS)

    @field_validator("fields", mode="before")
    @classmethod
    def _clean_fields(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_FIELDS)

    @field_validator("calibers", mode="before")
    @classmethod
    def _clean_calibers(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_CALIBERS)

    @field_validator("permissions", mode="before")
    @classmethod
    def _clean_permissions(cls, value: object) -> list[str]:
        return _dedupe(value if isinstance(value, (list, tuple, set)) else [], MAX_PERMISSIONS)

    @property
    def is_empty(self) -> bool:
        return not (self.objects or self.fields or self.calibers or self.permissions)


@lru_cache(maxsize=1)
def _registry_index() -> tuple[
    frozenset[str],
    frozenset[str],
    frozenset[str],
    Mapping[str, frozenset[str]],
    Mapping[str, str],
]:
    objects: set[str] = set()
    fields: set[str] = set()
    calibers: set[str] = set()
    perms_by_object: dict[str, set[str]] = {}
    caliber_labels: dict[str, str] = {}

    for theme in DATA_SEMANTIC_REGISTRY.themes():
        objects.add(theme.key)
        for item in theme.fields:
            fields.add(f"{theme.key}.{item.key}")
        for dim in theme.dimensions:
            fields.add(f"{theme.key}.{dim.key}")
        for metric in theme.metrics:
            key = f"metric:{metric.key}"
            calibers.add(key)
            caliber_labels[key] = metric.label
        for derived in theme.derived_metrics:
            key = f"metric:{derived.key}"
            calibers.add(key)
            caliber_labels[key] = derived.label

    for obj in all_record_objects():
        objects.add(obj.resource)
        for record_field in obj.fields:
            fields.add(f"{obj.resource}.{record_field.key}")
            if record_field.view_codes:
                perms_by_object.setdefault(obj.resource, set()).update(record_field.view_codes)
        access = obj.access
        codes = set(access.view_codes) | set(access.team_codes) | set(access.extra_codes)
        if codes:
            perms_by_object.setdefault(obj.resource, set()).update(codes)

    for rule_key, rule in RULES.items():
        key = f"rule:{rule_key}"
        calibers.add(key)
        caliber_labels[key] = rule.label

    for amb_key, amb in AMBIGUITY_REGISTRY.items():
        key = f"ambiguity:{amb_key}"
        calibers.add(key)
        caliber_labels[key] = amb.term

    frozen_perms = {obj: frozenset(codes & CATALOG_CODES) for obj, codes in perms_by_object.items()}
    return (
        frozenset(objects),
        frozenset(fields),
        frozenset(calibers),
        frozen_perms,
        caliber_labels,
    )


def registered_objects() -> frozenset[str]:
    return _registry_index()[0]


def registered_fields() -> frozenset[str]:
    return _registry_index()[1]


def registered_calibers() -> frozenset[str]:
    return _registry_index()[2]


def relevant_permissions(objects: Iterable[str], permission_codes: Iterable[str]) -> list[str]:
    """Effective permissions for ``objects``: user's held codes intersected with the objects' registered codes.

    Keeping only object-relevant codes avoids repeating 30+ user permissions on every tool call and avoids
    silently truncating admin roles.
    """
    held = {code for code in permission_codes if code in CATALOG_CODES}
    if not held:
        return []
    perms_by_object = _registry_index()[3]
    relevant: set[str] = set()
    for obj in objects:
        relevant.update(perms_by_object.get(obj, frozenset()))
    if not relevant:
        return []
    return sorted(held & relevant)[:MAX_PERMISSIONS]


def _extract_aggregate_tags(query: object) -> tuple[list[str], list[str], list[str]]:
    resource = getattr(query, "resource", None)
    if not isinstance(resource, str) or not resource:
        return [], [], []
    objects = [resource]
    raw_fields: list[str] = []
    raw_calibers: list[str] = []

    def add_field(name: object) -> None:
        if isinstance(name, str) and name:
            raw_fields.append(f"{resource}.{name}")

    def add_rule(rule: object) -> None:
        if isinstance(rule, str) and rule:
            raw_calibers.append(f"rule:{rule}")

    for measure in getattr(query, "measures", ()) or ():
        add_field(getattr(measure, "field", None))
        add_rule(getattr(measure, "rule", None))
    for ratio in getattr(query, "ratios", ()) or ():
        for side in (getattr(ratio, "numerator", None), getattr(ratio, "denominator", None)):
            if side is not None:
                add_field(getattr(side, "field", None))
                add_rule(getattr(side, "rule", None))
    for flt in getattr(query, "filters", ()) or ():
        add_field(getattr(flt, "field", None))
    for dim in getattr(query, "group_by", ()) or ():
        add_field(dim)
    add_field(getattr(query, "time_field", None))
    threshold = getattr(query, "threshold", None)
    if threshold is not None:
        add_field(getattr(threshold, "field", None))
    return objects, raw_fields, raw_calibers


def _extract_call_raw(call: LoopToolCall) -> tuple[list[str], list[str], list[str]]:
    tool = call.tool
    q: Any = getattr(call, "query", None)
    if tool == "aggregate":
        return _extract_aggregate_tags(q)
    if tool == "query_chart":
        cfg = getattr(call, "config", None)
        if cfg is None:
            return [], [], []
        obj = cfg.object_key
        fields: list[str] = []
        calibers: list[str] = []
        for fname in (cfg.metric_field, cfg.primary_dimension, cfg.secondary_dimension, cfg.stage_field):
            if isinstance(fname, str) and fname:
                fields.append(f"{obj}.{fname}")
        for cond in cfg.filters.conditions:
            if cond.field:
                fields.append(f"{obj}.{cond.field}")
        if cfg.standard_metric:
            calibers.append(f"metric:{cfg.standard_metric}")
        if cfg.base_rule:
            calibers.append(f"rule:{cfg.base_rule}")
        return [obj], fields, calibers
    if tool == "query_records" and q is not None:
        objects = [q.resource]
        if q.related_to is not None:
            objects.append(q.related_to.resource)
        fields = [f"{q.resource}.{flt.field}" for flt in q.filters]
        fields.extend(f"{q.resource}.{sort.field}" for sort in q.sorts)
        fields.extend(f"{q.resource}.{col}" for col in (getattr(q, "projection", None) or ()))
        return objects, fields, []
    if tool == "get_timeline" and q is not None:
        return [q.subject.resource], [], []
    if tool == "search_content" and q is not None:
        if q.customer_public_id:
            return ["customer"], [], []
        return [], [], []
    if tool == "get_rules" and q is not None:
        res = q.resource
        return ([res] if res else []), [], []
    if tool == "suggest_thresholds" and q is not None:
        return [q.resource], [f"{q.resource}.{q.field}"], []
    return [], [], []


def _filter_registered(
    objects: Iterable[str], fields: Iterable[str], calibers: Iterable[str]
) -> tuple[list[str], list[str], list[str]]:
    valid_objects, valid_fields, valid_calibers, _, _ = _registry_index()
    clean_objects = _dedupe((o for o in objects if o in valid_objects), MAX_OBJECTS)
    clean_fields = _dedupe((f for f in fields if f in valid_fields), MAX_FIELDS)
    clean_calibers = _dedupe((c for c in calibers if c in valid_calibers), MAX_CALIBERS)
    return clean_objects, clean_fields, clean_calibers


def tags_for_call(
    call: LoopToolCall,
    result: object | None = None,
    *,
    permission_codes: Iterable[str] = (),
) -> TagSet:
    """Derive a validated TagSet from one tool call and (optionally) its typed result."""
    raw_objects, raw_fields, raw_calibers = _extract_call_raw(call)
    provenance = getattr(result, "provenance", None)
    if provenance is not None:
        metric_key = getattr(provenance, "metric_key", None)
        if isinstance(metric_key, str) and metric_key:
            raw_calibers.append(f"metric:{metric_key}")
    objects, fields, calibers = _filter_registered(raw_objects, raw_fields, raw_calibers)
    permissions = relevant_permissions(objects, permission_codes)
    return TagSet(objects=objects, fields=fields, calibers=calibers, permissions=permissions)


def tags_for_nomination(nomination: LoopNominationFlat) -> CaseTags:
    """Extract registered objects, fields and calibers referenced by one scripted nomination."""
    raw_objects: list[str] = []
    raw_fields: list[str] = []
    raw_calibers: list[str] = []

    if nomination.action == "call_tools":
        for call in nomination.calls:
            o, f, c = _extract_call_raw(call)
            raw_objects.extend(o)
            raw_fields.extend(f)
            raw_calibers.extend(c)
    elif nomination.action == "ask":
        if nomination.ask_kind == "threshold" and nomination.query is not None:
            o, f, c = _extract_aggregate_tags(nomination.query)
            raw_objects.extend(o)
            raw_fields.extend(f)
            raw_calibers.extend(c)
            if nomination.threshold_field:
                raw_fields.append(f"{nomination.query.resource}.{nomination.threshold_field}")
        elif nomination.ask_kind == "registered_ambiguity" and nomination.ambiguity_key:
            raw_calibers.append(f"ambiguity:{nomination.ambiguity_key}")

    objects, fields, calibers = _filter_registered(raw_objects, raw_fields, raw_calibers)
    return CaseTags(objects=objects, fields=fields, calibers=calibers)


def tags_for_trace(
    steps: Sequence[LoopTraceStep],
    *,
    permission_codes: Iterable[str] = (),
) -> TagSet:
    """Aggregate call tags across all steps of a loop trace (used when recording uncovered questions)."""
    raw_objects: list[str] = []
    raw_fields: list[str] = []
    raw_calibers: list[str] = []
    raw_permissions: list[str] = []
    for step in steps:
        for call in step.calls:
            call_tags = getattr(call, "tags", None)
            if call_tags is None:
                continue
            if isinstance(call_tags, dict):
                raw_objects.extend(call_tags.get("objects") or ())
                raw_fields.extend(call_tags.get("fields") or ())
                raw_calibers.extend(call_tags.get("calibers") or ())
                raw_permissions.extend(call_tags.get("permissions") or ())
            else:
                raw_objects.extend(call_tags.objects)
                raw_fields.extend(call_tags.fields)
                raw_calibers.extend(call_tags.calibers)
                raw_permissions.extend(call_tags.permissions)
    objects, fields, calibers = _filter_registered(raw_objects, raw_fields, raw_calibers)
    permissions = _dedupe(
        raw_permissions if raw_permissions else relevant_permissions(objects, permission_codes),
        MAX_PERMISSIONS,
    )
    return TagSet(objects=objects, fields=fields, calibers=calibers, permissions=permissions)


def validate_case_tags(tags: CaseTags, permissions: Sequence[str] = ()) -> list[str]:
    """Validate declared case tags against CRM-305 registries; returns error strings (empty when valid)."""
    valid_objects, valid_fields, valid_calibers, _, _ = _registry_index()
    errors: list[str] = []
    unknown_objects = sorted(set(tags.objects) - valid_objects)
    if unknown_objects:
        errors.append(f"unknown objects: {unknown_objects}")
    unknown_fields = sorted(set(tags.fields) - valid_fields)
    if unknown_fields:
        errors.append(f"unknown fields: {unknown_fields}")
    unknown_calibers = sorted(set(tags.calibers) - valid_calibers)
    if unknown_calibers:
        errors.append(f"unknown calibers: {unknown_calibers}")
    unknown_perms = sorted(set(permissions) - CATALOG_CODES)
    if unknown_perms:
        errors.append(f"unknown permissions: {unknown_perms}")
    return errors


def validate_registry_ref(ref: str) -> bool:
    """True when ``ref`` names a registered object, field (``resource.field``) or caliber in CRM-305."""
    cleaned = ref.strip()
    if not cleaned:
        return False
    valid_objects, valid_fields, valid_calibers, _, _ = _registry_index()
    return cleaned in valid_objects or cleaned in valid_fields or cleaned in valid_calibers


def tag_label(dimension: str, key: str) -> str:
    """Resolve the Chinese display label for a tag key from CRM-305 registries."""
    if dimension == "object":
        return object_label(key)
    if dimension == "field" and "." in key:
        resource, field_key = key.split(".", 1)
        return f"{object_label(resource)}·{field_label(resource, field_key)}"
    if dimension == "caliber":
        return _registry_index()[4].get(key, key)
    return key


__all__ = [
    "MAX_CALIBERS",
    "MAX_FIELDS",
    "MAX_OBJECTS",
    "MAX_PERMISSIONS",
    "CaseTags",
    "TagSet",
    "registered_calibers",
    "registered_fields",
    "registered_objects",
    "relevant_permissions",
    "tag_label",
    "tags_for_call",
    "tags_for_nomination",
    "tags_for_trace",
    "validate_case_tags",
    "validate_registry_ref",
]
