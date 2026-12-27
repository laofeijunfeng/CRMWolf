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
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

from app.permissions.catalog import CATALOG_CODES
from app.services.agent.bi.rule_registry import rule_definition

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping
    from decimal import Decimal

    from app.services.agent.query.schemas import (
        AnalyticsValueFormat,
        CRMFilterOperator,
        CRMMetricOperator,
        CRMResource,
    )

DimensionKind: TypeAlias = Literal["category", "temporal", "entity"]
JoinCardinality: TypeAlias = Literal["many_to_one", "one_to_many"]
OwnPredicate: TypeAlias = Literal[
    "owner_or_member",
    "owner",
    "contract_owner",
    "contract_creator",
    "journey_visibility",
    "applicant",
    "customer_activity_visibility",
]
MetricBaseRule: TypeAlias = Literal[
    "valid_contract",
    "won_opportunity",
    "non_revoked_contract",
    "revoked_contract",
    "unpaid_plan",
    "confirmed_payment",
    "overdue_plan",
    "stalled_opportunity",
]
MetricMeasure: TypeAlias = Literal["approved_unpaid"]
MAX_PATH_HOPS = 3
_HIGH_CARDINALITY_KEYS = frozenset(
    {"name", "account_name", "public_id", "address", "notes", "remark", "description", "loss_reason"}
)
_HIGH_CARDINALITY_SUFFIXES = ("_number", "_name", "_attachment", "_file_path", "_url")
# Pipeline stage names come from the team's bounded stage configuration.
_BOUNDED_NAME_COLUMNS = frozenset({"current_stage_name"})
_CATEGORY_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"eq", "in", "not_in"})
_TEMPORAL_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"gte", "lte", "between"})
FieldKind: TypeAlias = Literal[
    "amount",
    "count",
    "date",
    "datetime",
    "status",
    "owner",
    "category",
    "relation",
    "text",
    "boolean",
]
# Only amount and count columns may be summed or averaged (ADR 0011: measures over registered fields).
AGGREGABLE_FIELD_KINDS: frozenset[str] = frozenset({"amount", "count"})
# Operator sets a registered field may expose; themes pick from these so filters stay a closed vocabulary.
_NUMERIC_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"gte", "lte", "between"})
NUMERIC_OPERATORS = _NUMERIC_OPERATORS
CATEGORY_OPERATORS = _CATEGORY_OPERATORS
TEMPORAL_OPERATORS = _TEMPORAL_OPERATORS
STATUS_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"eq", "in", "not_in"})
OWNER_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"eq", "in"})
TEXT_OPERATORS: frozenset[CRMFilterOperator] = frozenset({"eq", "contains"})
AMOUNT_OPERATORS: frozenset[CRMFilterOperator] = _NUMERIC_OPERATORS | {"eq"}
COUNT_OPERATORS: frozenset[CRMFilterOperator] = _NUMERIC_OPERATORS | {"eq"}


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
    entity: CRMResource | None = None
    # The column stores a team member's user id; the compiler resolves names inside the team.
    person: bool = False
    # Set when the column lives on one of the theme's declared derived tables instead of the model.
    source: str | None = None


@dataclass(frozen=True)
class FieldDefinition:
    """One registered column of an object: its meaning type, comparability and aggregation rights."""

    key: str
    label: str
    column: str
    kind: FieldKind
    filter_ops: frozenset[CRMFilterOperator] = frozenset()
    sortable: bool = False
    entity: CRMResource | None = None
    # The derived table (``DerivedTableDefinition.key``) that provides ``column``; ``None`` means a model column.
    source: str | None = None
    # Any one of these permission codes is required to filter, sort or aggregate this field (CRM-305).
    view_codes: frozenset[str] = frozenset()

    @property
    def aggregable(self) -> bool:
        return self.kind in AGGREGABLE_FIELD_KINDS

    @property
    def temporal(self) -> bool:
        return self.kind in {"date", "datetime"}


@dataclass(frozen=True)
class MetricDefinition:
    """One registered aggregate; specs must match operator and field exactly.

    A ``count`` without ``field`` counts rows; with ``field`` it counts that column's distinct
    values (a deduplicated entity count), which a time axis may never bucket.
    """

    key: str
    label: str
    operator: CRMMetricOperator
    value_format: AnalyticsValueFormat
    definition: str
    field: str | None = None
    base_rule: MetricBaseRule | None = None
    measure: MetricMeasure | None = None


@dataclass(frozen=True)
class DerivedMetric:
    """Ratio metric computed from a local numerator metric and a registered denominator metric."""

    key: str
    label: str
    definition: str
    numerator: str
    denominator: str
    value_format: AnalyticsValueFormat = "ratio"


@dataclass(frozen=True)
class JoinDefinition:
    """An edge to another theme; only ``many_to_one`` edges are traversable."""

    target: CRMResource
    cardinality: JoinCardinality
    local_column: str
    target_column: str


@dataclass(frozen=True)
class DerivedTableDefinition:
    """A grouped derived table left-joined to the theme: registered SQL expressions instead of model columns.

    ``build(team_id)`` returns one ``Select`` grouped by ``join_remote`` with exactly ``columns`` as value
    columns. The caliber stays in the owning rules module; the compiler only joins and reads columns.
    """

    key: str
    build: Callable[[int], Any]
    columns: frozenset[str]
    join_local: str = "id"
    join_remote: str = "deal_journey_id"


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
        """Fields for a theme with no detail adapter: its non-entity dimensions, nothing more."""

        usable = tuple(item for item in dimensions if item.kind != "entity")
        keys = tuple(item.key for item in usable)
        return cls(
            default_projection=keys,
            projection_fields=frozenset(keys),
            filterable_fields=MappingProxyType(
                {item.key: _TEMPORAL_OPERATORS if item.kind == "temporal" else _CATEGORY_OPERATORS for item in usable}
            ),
            sortable_fields=frozenset(item.key for item in usable if item.kind == "temporal"),
            relations=frozenset(),
        )


@dataclass(frozen=True)
class ThemeDefinition:
    """One analytics theme: the single source for its BI and detail-query fields."""

    key: CRMResource
    label: str
    model: type[Any]
    adapter_key: str
    own_permission: str
    all_permission: str
    own_predicate: OwnPredicate
    verify_route_name: str
    query: ThemeQueryFields
    dimensions: tuple[DimensionDefinition, ...]
    metrics: tuple[MetricDefinition, ...]
    joins: tuple[JoinDefinition, ...] = ()
    derived_metrics: tuple[DerivedMetric, ...] = ()
    public_id_column: str = "id"
    display_column: str | None = None
    # The date a relative period binds to when the question names no date field (CRM-286).
    business_date: str | None = None
    # Registered columns with their meaning type; generic measures and filters read only this (CRM-292).
    fields: tuple[FieldDefinition, ...] = ()
    # Grouped derived tables whose columns registered fields may name (CRM-305).
    derived_tables: tuple[DerivedTableDefinition, ...] = ()
    # Additional codes that grant the own / team-wide scope when one module code is not enough (CRM-305).
    extra_own_permissions: tuple[str, ...] = ()
    extra_team_permissions: tuple[str, ...] = ()
    _fields: Mapping[str, FieldDefinition] = field(init=False, repr=False, compare=False)
    _sources: Mapping[str, DerivedTableDefinition] = field(init=False, repr=False, compare=False)
    _dimensions: Mapping[str, DimensionDefinition] = field(init=False, repr=False, compare=False)
    _metrics: Mapping[str, MetricDefinition] = field(init=False, repr=False, compare=False)
    _derived: Mapping[str, DerivedMetric] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "_dimensions", MappingProxyType({item.key: item for item in self.dimensions}))
        object.__setattr__(self, "_metrics", MappingProxyType({item.key: item for item in self.metrics}))
        object.__setattr__(self, "_derived", MappingProxyType({item.key: item for item in self.derived_metrics}))
        object.__setattr__(self, "_fields", MappingProxyType({item.key: item for item in self.fields}))
        object.__setattr__(self, "_sources", MappingProxyType({item.key: item for item in self.derived_tables}))
        if self.business_date is not None:
            business_dimension = self._dimensions.get(self.business_date)
            if business_dimension is None or business_dimension.kind != "temporal":
                raise SemanticRegistryError(f"{self.key}: business_date must be a temporal dimension")

    def dimension(self, key: str) -> DimensionDefinition | None:
        return self._dimensions.get(key)

    def metric(self, key: str) -> MetricDefinition | None:
        return self._metrics.get(key)

    def derived_metric(self, key: str) -> DerivedMetric | None:
        return self._derived.get(key)

    def field(self, key: str) -> FieldDefinition | None:
        return self._fields.get(key)

    def source(self, key: str | None) -> DerivedTableDefinition | None:
        return None if key is None else self._sources.get(key)

    @property
    def own_codes(self) -> frozenset[str]:
        """Every code that grants at least the own scope (own and team-wide codes alike)."""
        return frozenset(
            {self.own_permission, self.all_permission, *self.extra_own_permissions, *self.extra_team_permissions}
        )

    @property
    def all_codes(self) -> frozenset[str]:
        return frozenset({self.all_permission, *self.extra_team_permissions})

    @property
    def own_permission_text(self) -> str:
        return " 或 ".join([self.own_permission, *self.extra_own_permissions])

    @property
    def all_permission_text(self) -> str:
        return " 或 ".join([self.all_permission, *self.extra_team_permissions])

    def has_view(self, permission_codes: frozenset[str]) -> bool:
        return bool(self.own_codes & permission_codes)

    def has_team(self, permission_codes: frozenset[str]) -> bool:
        return bool(self.all_codes & permission_codes)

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

    def metric_owner(self, key: str) -> tuple[ThemeDefinition, MetricDefinition] | None:
        return self._metric_owners.get(key)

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
        owners: dict[str, tuple[ThemeDefinition, MetricDefinition]] = {}
        for theme in themes:
            self._check_theme(theme)
            for metric in theme.metrics:
                if metric.key in metric_keys:
                    raise SemanticRegistryError(f"duplicate metric key: {metric.key}")
                metric_keys.add(metric.key)
                owners[metric.key] = (theme, metric)
        for theme in themes:
            for derived in theme.derived_metrics:
                if derived.key in metric_keys:
                    raise SemanticRegistryError(f"duplicate metric key: {derived.key}")
                metric_keys.add(derived.key)
                num_owner = owners.get(derived.numerator)
                if num_owner is None:
                    raise SemanticRegistryError(
                        f"{theme.key}.{derived.key}: unknown numerator metric: {derived.numerator}"
                    )
                if num_owner[0].key != theme.key:
                    raise SemanticRegistryError(
                        f"{theme.key}.{derived.key}: numerator must belong to {theme.key}: {derived.numerator}"
                    )
                if derived.denominator not in owners:
                    raise SemanticRegistryError(
                        f"{theme.key}.{derived.key}: unknown denominator metric: {derived.denominator}"
                    )
        self._metric_owners: Mapping[str, tuple[ThemeDefinition, MetricDefinition]] = MappingProxyType(owners)

    def _check_theme(self, theme: ThemeDefinition) -> None:
        for code in (*theme.own_codes, *theme.all_codes):
            if code not in CATALOG_CODES:
                raise SemanticRegistryError(f"{theme.key}: unknown permission code: {code}")
        for code in {code for item in theme.fields for code in item.view_codes}:
            if code not in CATALOG_CODES:
                raise SemanticRegistryError(f"{theme.key}: unknown field permission code: {code}")
        self._check_derived_tables(theme)
        if not theme.verify_route_name.strip():
            raise SemanticRegistryError(f"{theme.key}: verify_route_name is required")
        if not theme.metrics:
            raise SemanticRegistryError(f"{theme.key}: at least one metric is required")
        self._require_column(theme, theme.model, theme.public_id_column)
        if theme.display_column is not None:
            self._require_column(theme, theme.model, theme.display_column)
        query = theme.query
        if not set(query.default_projection) <= query.projection_fields:
            raise SemanticRegistryError(f"{theme.key}: default projection must be declared projection fields")
        if query.default_scope not in query.allowed_scopes:
            raise SemanticRegistryError(f"{theme.key}: default scope must be an allowed scope")

        if len({item.key for item in theme.dimensions}) != len(theme.dimensions):
            raise SemanticRegistryError(f"{theme.key}: duplicate dimension key")
        for dimension in theme.dimensions:
            self._check_dimension(theme, dimension)
        self._check_fields(theme)

        if len({item.key for item in theme.metrics}) != len(theme.metrics):
            raise SemanticRegistryError(f"{theme.key}: duplicate metric key")
        for metric in theme.metrics:
            if metric.operator != "count" and metric.field is None:
                raise SemanticRegistryError(f"{theme.key}.{metric.key}: value aggregates require a field")
            if metric.measure is not None and metric.operator != "sum":
                raise SemanticRegistryError(f"{theme.key}.{metric.key}: custom measure requires sum operator")
            if metric.field is not None and not self._is_derived_column(theme, metric.field):
                self._require_column(theme, theme.model, metric.field)
            if metric.base_rule is not None and theme.key not in rule_definition(metric.base_rule).applies_to:
                raise SemanticRegistryError(
                    f"{theme.key}.{metric.key}: rule {metric.base_rule} does not apply to {theme.key}"
                )

        for join in theme.joins:
            target = self._themes.get(join.target)
            if target is None:
                raise SemanticRegistryError(f"{theme.key}: join target is not registered: {join.target}")
            self._require_column(theme, theme.model, join.local_column)
            self._require_column(theme, target.model, join.target_column)

    def _check_fields(self, theme: ThemeDefinition) -> None:
        if len({item.key for item in theme.fields}) != len(theme.fields):
            raise SemanticRegistryError(f"{theme.key}: duplicate field key")
        columns: set[str] = set()
        for item in theme.fields:
            if item.source is not None:
                self._check_derived_field(theme, item)
            else:
                self._require_column(theme, theme.model, item.column)
            if item.kind == "relation" and item.entity is None:
                raise SemanticRegistryError(f"{theme.key}.{item.key}: relation field must declare its target object")
            if not (item.aggregable or item.temporal) and item.filter_ops & (NUMERIC_OPERATORS - {"between"}):
                raise SemanticRegistryError(f"{theme.key}.{item.key}: only amount/count/date fields allow gte/lte")
            columns.add(item.column)
        if not theme.fields:
            return
        # Once fields are registered they are the single declaration: every dimension must name a registered
        # column. A self entity dimension (the primary key) is the one exception.
        primary_key = {column.name for column in theme.model.__table__.primary_key.columns}
        for dimension in theme.dimensions:
            if dimension.column in primary_key:
                continue
            if dimension.column not in columns:
                raise SemanticRegistryError(
                    f"{theme.key}.{dimension.key}: dimension column is not a registered field: {dimension.column}"
                )

    def _check_dimension(self, theme: ThemeDefinition, dimension: DimensionDefinition) -> None:
        for name in {dimension.key, dimension.column}:
            if _is_high_cardinality(name):
                raise SemanticRegistryError(f"{theme.key}: high-cardinality dimension is not allowed: {name}")
        if dimension.source is not None:
            self._check_derived_field(
                theme,
                FieldDefinition(
                    dimension.key, dimension.label, dimension.column, "category", source=dimension.source
                ),
            )
        else:
            self._require_column(theme, theme.model, dimension.column)
        if dimension.upper_bounds and len(dimension.segments) != len(dimension.upper_bounds) + 1:
            raise SemanticRegistryError(f"{theme.key}.{dimension.key}: bucket segments must be bounds + 1")
        if dimension.kind == "temporal" and dimension.segments:
            raise SemanticRegistryError(f"{theme.key}.{dimension.key}: temporal dimensions cannot be bucketed")
        if dimension.kind == "entity":
            if dimension.entity is None:
                raise SemanticRegistryError(f"{theme.key}.{dimension.key}: entity dimension must declare target entity")
            target = self._themes.get(dimension.entity)
            if target is None:
                raise SemanticRegistryError(f"{theme.key}.{dimension.key}: unknown entity target: {dimension.entity}")
            if not target.display_column:
                raise SemanticRegistryError(
                    f"{theme.key}.{dimension.key}: entity target must declare display_column: {dimension.entity}"
                )
            if dimension.segments or dimension.upper_bounds:
                raise SemanticRegistryError(f"{theme.key}.{dimension.key}: entity dimensions cannot be bucketed")
        elif dimension.entity is not None:
            raise SemanticRegistryError(f"{theme.key}.{dimension.key}: non-entity dimension must not set entity")
        if dimension.person and (
            dimension.kind != "category" or dimension.segments or dimension.upper_bounds or dimension.entity
        ):
            raise SemanticRegistryError(
                f"{theme.key}.{dimension.key}: person dimensions must be plain category dimensions"
            )

    @staticmethod
    def _require_column(theme: ThemeDefinition, model: type, column: str) -> None:
        if not hasattr(model, column):
            raise SemanticRegistryError(f"{theme.key}: unknown column on {model.__name__}: {column}")

    def _is_derived_column(self, theme: ThemeDefinition, key: str) -> bool:
        item = theme.field(key)
        return item is not None and item.source is not None

    @staticmethod
    def _check_derived_tables(theme: ThemeDefinition) -> None:
        if len({table.key for table in theme.derived_tables}) != len(theme.derived_tables):
            raise SemanticRegistryError(f"{theme.key}: duplicate derived table key")
        for table in theme.derived_tables:
            if not hasattr(theme.model, table.join_local):
                raise SemanticRegistryError(f"{theme.key}: derived table {table.key} joins an unknown column")
            # Building the expression at startup is the self-check: a broken expression fails the import.
            selected = {column.key for column in table.build(0).selected_columns}
            missing = ({table.join_remote, *table.columns}) - selected
            if missing:
                raise SemanticRegistryError(f"{theme.key}: derived table {table.key} lacks columns {sorted(missing)}")

    def _check_derived_field(self, theme: ThemeDefinition, item: FieldDefinition) -> None:
        table = theme.source(item.source)
        if table is None:
            raise SemanticRegistryError(f"{theme.key}.{item.key}: unknown derived table {item.source}")
        if item.column not in table.columns:
            raise SemanticRegistryError(
                f"{theme.key}.{item.key}: column {item.column} is not provided by {item.source}"
            )
        if not item.aggregable:
            raise SemanticRegistryError(f"{theme.key}.{item.key}: derived fields must be amount or count")


def _is_high_cardinality(name: str) -> bool:
    if name in _BOUNDED_NAME_COLUMNS:
        return False
    return name in _HIGH_CARDINALITY_KEYS or name.endswith(_HIGH_CARDINALITY_SUFFIXES)
