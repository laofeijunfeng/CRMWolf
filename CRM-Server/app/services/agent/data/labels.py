"""The one label source for the assistant (CRM-305): object and field names come from the registries.

Labels never depend on who is asking: the permission-filtered catalog decides what the model may see, and
this module only makes sure that whatever is shown — table header, process condition, source line —
carries the registered Chinese name instead of an internal key.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.objects import (
    COMMITMENT_OBJECT,
    LEGACY_RECORD_OBJECTS,
    RECORD_OBJECTS,
    RecordObject,
    validate_record_registry,
)

if TYPE_CHECKING:
    from collections.abc import Mapping


def all_record_objects() -> tuple[RecordObject, ...]:
    return (*RECORD_OBJECTS.values(), *LEGACY_RECORD_OBJECTS.values(), COMMITMENT_OBJECT)


# Startup self-check (CRM-305): a record object without a Chinese label, a field named like its key, a
# missing visibility rule or business date fails the import, exactly like a bad theme declaration.
validate_record_registry(all_record_objects())


@lru_cache(maxsize=1)
def _tables() -> tuple[Mapping[str, str], Mapping[tuple[str, str], str]]:
    objects: dict[str, str] = {}
    fields: dict[tuple[str, str], str] = {}
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        objects[theme.key] = theme.label
        for field in theme.fields:
            fields[(theme.key, field.key)] = field.label
        for dimension in theme.dimensions:
            fields[(theme.key, dimension.key)] = dimension.label
    for obj in all_record_objects():
        objects.setdefault(obj.resource, obj.label)
        for record_field in obj.fields:
            fields.setdefault((obj.resource, record_field.key), record_field.label)
    return objects, fields


def object_label(resource: str) -> str:
    return _tables()[0].get(resource, resource)


def field_label(resource: str, key: str) -> str:
    return _tables()[1].get((resource, key), key)


__all__ = ["all_record_objects", "field_label", "object_label"]
