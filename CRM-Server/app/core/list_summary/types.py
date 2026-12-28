"""Summary column specs and catalog projection helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from sqlalchemy.orm import InstrumentedAttribute
    from sqlalchemy.sql.elements import ColumnElement

    from app.core.list_query.catalog import ListQueryCatalog
    from app.core.list_query.types import JoinSpec, ListQueryContext
    from app.schemas.list_summary import SummaryColumnKind
    SummaryExpression = ColumnElement[Any] | InstrumentedAttribute[Any]


NUMERIC_SUMMARY_KINDS: frozenset[str] = frozenset({"currency", "number", "percent"})


@dataclass(frozen=True, slots=True)
class SummaryColumnSpec:
    key: str
    kind: SummaryColumnKind
    expression: SummaryExpression | None = None
    expression_builder: Callable[[ListQueryContext], SummaryExpression | None] | None = None
    null_present_expression_builder: Callable[[ListQueryContext], ColumnElement[Any]] | None = None
    joins: tuple[JoinSpec, ...] = ()
    treats_blank_as_empty: bool = False
    required_any_permissions: tuple[str, ...] = ()

    def resolve_expression(self, context: ListQueryContext) -> SummaryExpression | None:
        if self.expression_builder is not None:
            return self.expression_builder(context)
        return self.expression


def specs_from_catalog(
    catalog: ListQueryCatalog,
    *,
    kind_map: Mapping[str, SummaryColumnKind],
    permission_map: Mapping[str, tuple[str, tuple[str, ...]]] | None = None,
    extra_specs: Sequence[SummaryColumnSpec] = (),
    exclude: set[str] | None = None,
) -> tuple[SummaryColumnSpec, ...]:
    """Derive summary column specs directly from a ListQueryCatalog so list/export/summary share one SQL source."""
    excluded = exclude or set()
    specs: list[SummaryColumnSpec] = []
    seen: set[str] = set()
    for key, kind in kind_map.items():
        if key in excluded or key in seen:
            continue
        field = catalog.get(key)
        if field is None:
            continue
        if field.expression is None and field.expression_builder is None:
            continue
        required_perms: tuple[str, ...] = ()
        if permission_map and key in permission_map:
            required_perms = tuple(permission_map[key][1])
        specs.append(
            SummaryColumnSpec(
                key=key,
                kind=kind,
                expression=field.expression,
                expression_builder=field.expression_builder,
                null_present_expression_builder=field.null_present_expression_builder,
                joins=tuple(field.joins),
                treats_blank_as_empty=field.treats_blank_as_empty(),
                required_any_permissions=required_perms,
            )
        )
        seen.add(key)

    for extra in extra_specs:
        if extra.key in excluded or extra.key in seen:
            continue
        specs.append(extra)
        seen.add(extra.key)

    return tuple(specs)
