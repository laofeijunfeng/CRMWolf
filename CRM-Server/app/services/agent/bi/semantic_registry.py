"""Declarative BI semantic layer registry (ADR 0010).

Themes declare dimensions, metrics, joins, permissions and their detail-query
fields in one place. ``SemanticRegistry`` self-checks every declaration when it
is built, so a bad theme fails startup instead of producing wrong numbers.

This module must not import ``app.services.agent.query.catalog``: the catalog
derives its theme-backed resources from the registry.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, TypeAlias

from app.permissions.catalog import CATALOG_CODES

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from decimal import Decimal

    from app.services.agent.query.schemas import (
        AnalyticsValueFormat,
        CRMFilterOperator,
        CRMMetricOperator,
        CRMResource,
    )

DimensionKind: TypeAlias = Literal["category", "temporal"]
JoinCardinality: TypeAlias = Literal["many_to_one", "one_to_many"]
OwnPredicate: TypeAlias = Literal["owner_or_member", "owner", "contract_owner", "contract_creator"]
MetricBaseRule: TypeAlias = Literal["valid_contract", "won_opportunity"]

MAX_PATH_HOPS = 3
_HIGH_CARDINALITY_KEYS = frozenset(
    {"name", "account_name", "public_id", "address", "notes", "remark", "description", "loss_reason"}
)
_HIGH_CARDINALITY_SUFFIXES = ("_number", "_name", "_attachment", "_file_path", "_url")
# Pipeline stage names come from the team's bounded stage configuration.
_BOUNDED_NAME_COLUMNS = frozenset({"current_stage_name"})
_CATEGORY_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"eq", "in", "not_in"})
_TEMPORAL_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"gte", "lte", "between"})


class SemanticRegistryError(ValueError):
    """A theme declaration violates the semantic layer invariants."""


@dataclass(frozen=True)
class DimensionDefinition:
    """A low-cardinality grouping or time axis; free-text columns are never declared."""

    key: str
    label: str
    column: str
    kind: DimensionKind = "category"
    segments: tuple[tuple[str, str], ...] = ()
    upper_bounds: tuple[Decimal, ...] = ()


@dataclass(frozen=True)
class MetricDefinition:
    """One registered aggregate; specs must match operator and field exactly."""

    key: str
    label: str
    operator: CRMMetricOperator
    value_format: AnalyticsValueFormat
    definition: str
    field: str | None = None
    base_rule: MetricBaseRule | None = None


@dataclass(frozen=True)
class JoinDefinition:
    """An edge to another theme; only ``many_to_one`` edges are traversable."""

    target: CRMResource
    cardinality: JoinCardinality
    local_column: str
    target_column: str


@dataclass(frozen=True)
class ThemeQueryFields:
    """Detail-query capabilities the query catalog derives from the theme."""

    default_projection: tuple[str, ...]
    projection_fields: frozenset[str]
    filterable_fields: Mapping[str, frozenset[CRMFilterOperator]]
    sortable_fields: frozenset[str]
    relations: frozenset[str]
    default_scope: str = "accessible"
    allowed_scopes: frozenset[str] = frozenset({"accessible", "mine", "team"})

    @classmethod
    def from_dimensions(cls, dimensions: tuple[DimensionDefinition, ...]) -> ThemeQueryFields:
        """Fields for a theme with no detail adapter: its dimensions, nothing more."""

        keys = tuple(item.key for item in dimensions)
        return cls(
            default_projection=keys,
            projection_fields=frozenset(keys),
            filterable_fields=MappingProxyType(
                {
                    item.key: _TEMPORAL_OPERATORS if item.kind == "temporal" else _CATEGORY_OPERATORS
                    for item in dimensions
                }
            ),
            sortable_fields=frozenset(item.key for item in dimensions if item.kind == "temporal"),
            relations=frozenset(),
        )


@dataclass(frozen=True)
class ThemeDefinition:
    """One analytics theme: the single source for its BI and detail-query fields."""

    key: CRMResource
    label: str
    model: type
    adapter_key: str
    own_permission: str
    all_permission: str
    own_predicate: OwnPredicate
    verify_route_name: str
    query: ThemeQueryFields
    dimensions: tuple[DimensionDefinition, ...]
    metrics: tuple[MetricDefinition, ...]
    joins: tuple[JoinDefinition, ...] = ()
    _dimensions: Mapping[str, DimensionDefinition] = field(init=False, repr=False, compare=False)
    _metrics: Mapping[str, MetricDefinition] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_dimensions", MappingProxyType({item.key: item for item in self.dimensions}))
        object.__setattr__(self, "_metrics", MappingProxyType({item.key: item for item in self.metrics}))

    def dimension(self, key: str) -> DimensionDefinition | None:
        return self._dimensions.get(key)

    def metric(self, key: str) -> MetricDefinition | None:
        return self._metrics.get(key)

    @property
    def temporal_fields(self) -> frozenset[str]:
        return frozenset(item.key for item in self.dimensions if item.kind == "temporal")


@dataclass(frozen=True)
class ResolvedPath:
    """A whitelisted ``<theme>.<field>`` reference and the themes it joins through."""

    target: ThemeDefinition
    field: str
    hops: tuple[CRMResource, ...]


class SemanticRegistry:
    """Self-checked, immutable set of analytics themes."""

    def __init__(self, themes: Iterable[ThemeDefinition]) -> None:
        ordered = tuple(themes)
        by_key: dict[str, ThemeDefinition] = {}
        for theme in ordered:
            if theme.key in by_key:
                raise SemanticRegistryError(f"duplicate theme: {theme.key}")
            by_key[theme.key] = theme
        self._themes: Mapping[str, ThemeDefinition] = MappingProxyType(by_key)
        self._check(ordered)

    def themes(self) -> tuple[ThemeDefinition, ...]:
        return tuple(self._themes.values())

    def get(self, key: str) -> ThemeDefinition | None:
        return self._themes.get(key)

    def resolve_path(self, origin: CRMResource, path: str) -> ResolvedPath | None:
        """Resolve ``<target_theme>.<field>`` along the unique shortest many_to_one path."""
        target_key, separator, field_name = path.partition(".")
        if not separator or not field_name or "." in field_name:
            return None
        target = self.get(target_key)
        if target is None or target.key == origin:
            return None
        hops = self._shortest_path(origin, target.key)
        if hops is None:
            return None
        return ResolvedPath(target=target, field=field_name, hops=hops)

    def _shortest_path(self, origin: CRMResource, target: CRMResource) -> tuple[CRMResource, ...] | None:
        frontier: deque[tuple[CRMResource, ...]] = deque([(origin,)])
        found: list[tuple[CRMResource, ...]] = []
        while frontier:
            path = frontier.popleft()
            if found and len(path) >= len(found[0]):
                break
            if len(path) - 1 >= MAX_PATH_HOPS:
                continue
            for join in self._themes[path[-1]].joins:
                if join.cardinality != "many_to_one" or join.target in path:
                    continue
                extended = (*path, join.target)
                if join.target == target:
                    found.append(extended)
                else:
                    frontier.append(extended)
        if len(found) != 1:
            return None
        return found[0][1:]

    def _check(self, themes: tuple[ThemeDefinition, ...]) -> None:
        metric_keys: set[str] = set()
        for theme in themes:
            self._check_theme(theme)
            for metric in theme.metrics:
                if metric.key in metric_keys:
                    raise SemanticRegistryError(f"duplicate metric key: {metric.key}")
                metric_keys.add(metric.key)

    def _check_theme(self, theme: ThemeDefinition) -> None:
        for code in (theme.own_permission, theme.all_permission):
            if code not in CATALOG_CODES:
                raise SemanticRegistryError(f"{theme.key}: unknown permission code: {code}")
        if not theme.verify_route_name.strip():
            raise SemanticRegistryError(f"{theme.key}: verify_route_name is required")
        if not theme.metrics:
            raise SemanticRegistryError(f"{theme.key}: at least one metric is required")
        query = theme.query
        if not set(query.default_projection) <= query.projection_fields:
            raise SemanticRegistryError(f"{theme.key}: default projection must be declared projection fields")
        if query.default_scope not in query.allowed_scopes:
            raise SemanticRegistryError(f"{theme.key}: default scope must be an allowed scope")

        if len({item.key for item in theme.dimensions}) != len(theme.dimensions):
            raise SemanticRegistryError(f"{theme.key}: duplicate dimension key")
        for dimension in theme.dimensions:
            self._check_dimension(theme, dimension)

        if len({item.key for item in theme.metrics}) != len(theme.metrics):
            raise SemanticRegistryError(f"{theme.key}: duplicate metric key")
        for metric in theme.metrics:
            if (metric.operator == "count") != (metric.field is None):
                raise SemanticRegistryError(f"{theme.key}.{metric.key}: only count metrics omit field")
            if metric.field is not None:
                self._require_column(theme, theme.model, metric.field)

        for join in theme.joins:
            target = self._themes.get(join.target)
            if target is None:
                raise SemanticRegistryError(f"{theme.key}: join target is not registered: {join.target}")
            self._require_column(theme, theme.model, join.local_column)
            self._require_column(theme, target.model, join.target_column)

    def _check_dimension(self, theme: ThemeDefinition, dimension: DimensionDefinition) -> None:
        for name in {dimension.key, dimension.column}:
            if _is_high_cardinality(name):
                raise SemanticRegistryError(f"{theme.key}: high-cardinality dimension is not allowed: {name}")
        self._require_column(theme, theme.model, dimension.column)
        if dimension.upper_bounds and len(dimension.segments) != len(dimension.upper_bounds) + 1:
            raise SemanticRegistryError(f"{theme.key}.{dimension.key}: bucket segments must be bounds + 1")
        if dimension.kind == "temporal" and dimension.segments:
            raise SemanticRegistryError(f"{theme.key}.{dimension.key}: temporal dimensions cannot be bucketed")

    @staticmethod
    def _require_column(theme: ThemeDefinition, model: type, column: str) -> None:
        if not hasattr(model, column):
            raise SemanticRegistryError(f"{theme.key}: unknown column on {model.__name__}: {column}")


def _is_high_cardinality(name: str) -> bool:
    if name in _BOUNDED_NAME_COLUMNS:
        return False
    return name in _HIGH_CARDINALITY_KEYS or name.endswith(_HIGH_CARDINALITY_SUFFIXES)
