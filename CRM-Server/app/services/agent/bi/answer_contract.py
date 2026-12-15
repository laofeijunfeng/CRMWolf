"""Private BI question obligations. These are neither execution permission nor a UI contract."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.agent.bi.compiler import MAX_SERIES, AggregateCompiler, AggregateWindow, _is_date_column, shift_window
from app.services.agent.bi.relative_period import BIPeriod, period_filters, resolve_period
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator
from app.services.agent.query.schemas import (
    AnalyticsComparePeriod,
    AnalyticsTimeGrain,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    CRMResource,
    CRMSort,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.services.agent.bi.semantic_registry import DimensionDefinition, SemanticRegistry, ThemeDefinition


class BIRequestTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_keys: list[Annotated[str, Field(min_length=1, max_length=128)]] = Field(min_length=1, max_length=20)
    filters: list[CRMFilter] = Field(default_factory=list, max_length=50)
    group_by: list[str] = Field(default_factory=list, max_length=10)
    time_field: str | None = Field(default=None, min_length=1, max_length=128)
    time_grain: AnalyticsTimeGrain | None = None
    compare_period: AnalyticsComparePeriod | None = None
    scope: Literal["accessible", "mine", "team"] = "accessible"
    top_n: int | None = Field(default=None, ge=1, le=50)
    sorts: list[CRMSort] = Field(default_factory=list, max_length=10)
    # Relative time the model nominates; the server resolves it into one closed range per turn.
    period: BIPeriod | None = None

    @classmethod
    def from_spec(cls, spec: CRMQuerySpec) -> BIRequestTarget:
        """Used for the exact scope of a user-confirmed, server-issued action."""
        return cls(
            metric_keys=[m.key for m in spec.metrics], filters=spec.filters, group_by=spec.group_by,
            time_field=spec.time_field, time_grain=spec.time_grain, compare_period=spec.compare_period,
            scope=spec.scope, top_n=spec.top_n, sorts=spec.sorts,
        )


class BIRequestUnresolved(BaseModel):
    """A requirement the extractor could not map; the server verifies and classifies it."""

    phrase: str = Field(min_length=1, max_length=120)
    reason: Literal["unregistered_metric", "unclear_condition"] | None = None
    # Registered targets the model nominates as answerable neighbours; the server binds and validates them.
    follow_ups: list[BIRequestTarget] = Field(default_factory=list, max_length=3)


class BIRequestAmbiguity(BaseModel):
    """The model nominates one registered ambiguous term with the user's verbatim words."""

    key: str = Field(min_length=1, max_length=64)
    phrase: str = Field(min_length=1, max_length=120)


class BIRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Literal["report", "clarify", "attribution", "customer_context"]
    targets: list[BIRequestTarget] = Field(max_length=6)
    unresolved: list[BIRequestUnresolved] = Field(default_factory=list, max_length=6)
    ambiguities: list[BIRequestAmbiguity] = Field(default_factory=list, max_length=3)
    # The turn's relative time; a target's own period overrides it when metrics use different windows.
    period: BIPeriod | None = None


def _resolve_dimension(
    registry: SemanticRegistry, resource: CRMResource, field: str,
) -> tuple[ThemeDefinition, DimensionDefinition] | None:
    theme = registry.get(resource)
    if theme is not None and (dim := theme.dimension(field)) is not None:
        return theme, dim
    path = registry.resolve_path(resource, field)
    if path is not None and (dim := path.target.dimension(path.field)) is not None:
        return path.target, dim
    return None


def _dimension(registry: SemanticRegistry, resource: CRMResource, field: str) -> DimensionDefinition | None:
    resolved = _resolve_dimension(registry, resource, field)
    return resolved[1] if resolved is not None else None


def time_basis(spec: CRMQuerySpec, registry: SemanticRegistry) -> str | None:
    if spec.time_field is not None:
        return spec.time_field
    fields = {
        flt.field for flt in spec.filters
        if (dim := _dimension(registry, spec.resource, flt.field)) is not None and dim.kind == "temporal"
    }
    return next(iter(fields)) if len(fields) == 1 else None


def _predicate_signature(spec: CRMQuerySpec, registry: SemanticRegistry) -> frozenset[tuple[str, str, str]]:
    """Compare the intersection of bounds and, when applicable, the actual shifted window."""
    predicates: set[tuple[str, str, str]] = set()
    bounds: dict[str, dict[str, datetime]] = defaultdict(dict)
    date_fields: set[str] = set()
    basis = time_basis(spec, registry)
    theme = registry.get(spec.resource)
    for flt in spec.filters:
        resolved = _resolve_dimension(registry, spec.resource, flt.field)
        if resolved is not None and resolved[1].kind == "temporal":
            if flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
                parts = [("gte", flt.value[0]), ("lte", flt.value[1])]
            elif flt.operator in {"gte", "lte"}:
                parts = [(flt.operator, flt.value)]
            else:
                parts = []
            try:
                parsed = [
                    (op, (QueryPolicyValidator._parse_temporal(flt.field, val, "gte") if op == "gte"
                          else AggregateCompiler._parse_upper_exclusive(flt.field, val, "lte")))
                    for op, val in parts
                ]
            except (QueryPolicyError, OverflowError):
                parsed = []  # Invalid predicates do not acquire equivalence to valid bounds.
            if parsed:
                owner, dim = resolved
                uses_dates = _is_date_column(getattr(owner.model, dim.column))
                if uses_dates and theme is not None and flt.field == basis:
                    # A derived measure applies the same raw bounds to the denominator's column.
                    for metric in spec.metrics:
                        derived = theme.derived_metric(metric.key)
                        if derived is not None and (denominator := registry.metric_owner(derived.denominator)):
                            other = denominator[0].dimension(flt.field)
                            if other is None or not _is_date_column(getattr(denominator[0].model, other.column)):
                                uses_dates = False
                                break
                if uses_dates:
                    date_fields.add(flt.field)
                for op, bound in parsed:
                    existing = bounds[flt.field].get(op, bound)
                    bounds[flt.field][op] = (max if op == "gte" else min)(bound, existing)
                continue
        operator = flt.operator
        if operator == "in" and isinstance(flt.value, list) and len(flt.value) == 1 and flt.value[0] is not None:
            operator = "eq"
            value = json.dumps(flt.value[0], sort_keys=True, ensure_ascii=False)
        elif operator in {"in", "not_in"} and isinstance(flt.value, list):
            # Canonicalize each predicate, not the conjunction across predicates.
            members = sorted({json.dumps(item, sort_keys=True, ensure_ascii=False) for item in flt.value})
            value = json.dumps(members, ensure_ascii=False)
        else:
            value = json.dumps(flt.value, sort_keys=True, ensure_ascii=False)
        predicates.add((flt.field, operator, value))

    def add_window(field: str, prefix: str, start: datetime | None, exclusive_end: datetime | None) -> None:
        if start is not None:
            lower = start.date() if field in date_fields else start
            predicates.add((field, f"{prefix}:gte", lower.isoformat()))
        if exclusive_end is not None:
            upper = (exclusive_end - timedelta(microseconds=1)).date() if field in date_fields else exclusive_end
            predicates.add((field, f"{prefix}:lte", upper.isoformat()))

    for field, limits in bounds.items():
        start, end = limits.get("gte"), limits.get("lte")
        add_window(field, "bound", start, end)
        if start is not None and end is not None and field == basis and spec.compare_period is not None:
            try:
                shifted = shift_window(AggregateWindow(field, start, end), spec.compare_period)
                add_window(field, "comparison_bound", shifted.start, shifted.end_exclusive)
            except (CRMQueryExecutionError, OverflowError, ValueError):
                add_window(field, "unshiftable", start, end)
    return frozenset(predicates)


def _effective_top_n(spec: CRMQuerySpec, dims: tuple[DimensionDefinition | None, ...]) -> int | None:
    if spec.top_n is None and any(dim is not None and dim.kind == "entity" for dim in dims):
        return 10
    return spec.top_n


def supports_sort(spec: CRMQuerySpec) -> bool:
    # The compiler supports one metric ranking on grouped queries, then its own tie-breaker.
    return not spec.sorts or (
        bool(spec.group_by) and len(spec.sorts) == 1 and any(m.key == spec.sorts[0].field for m in spec.metrics)
    )


def semantic_axes(spec: CRMQuerySpec, registry: SemanticRegistry) -> tuple:
    """Registered query meaning, including the compiler's effective grouping order."""
    groups = tuple(dict.fromkeys(spec.group_by))
    dims = tuple(_dimension(registry, spec.resource, group) for group in groups)
    top_n = _effective_top_n(spec, dims)
    ranking = None
    if not supports_sort(spec):
        ranking = ("unsupported", tuple((sort.field, sort.direction) for sort in spec.sorts))
    elif groups and spec.metrics:
        segmented = spec.time_grain is None and top_n is None and len(dims) == 1 and bool(dims[0] and dims[0].segments)
        if segmented and not spec.sorts:
            ranking = ("registered_segments", spec.metrics[0].key)
        elif spec.sorts:
            sort = spec.sorts[0]
            ranking = (sort.field, sort.direction)
        else:
            ranking = (spec.metrics[0].key, "desc")
    return (
        spec.resource, _predicate_signature(spec, registry), time_basis(spec, registry),
        spec.time_grain, spec.compare_period, groups, spec.scope, top_n, ranking,
    )


def series_demand(spec: CRMQuerySpec) -> int:
    return len({metric.key for metric in spec.metrics}) * (2 if spec.compare_period else 1)


def _trend_group_cap(spec: CRMQuerySpec, registry: SemanticRegistry) -> int | None:
    if not spec.group_by or spec.time_grain is None or not spec.metrics:
        return None
    cap = MAX_SERIES // series_demand(spec)
    top_n = _effective_top_n(spec, tuple(_dimension(registry, spec.resource, field) for field in spec.group_by))
    return min(cap, top_n) if top_n is not None else cap


def same_axes(left: CRMQuerySpec, right: CRMQuerySpec, registry: SemanticRegistry) -> bool:
    return (
        semantic_axes(left, registry) == semantic_axes(right, registry)
        and _trend_group_cap(left, registry) == _trend_group_cap(right, registry)
    )

def period_time_field(spec: CRMQuerySpec, theme: ThemeDefinition, registry: SemanticRegistry) -> str | None:
    """The business date a relative period binds to: the spec's own date axis, else the theme's."""

    derived = [d for m in spec.metrics if (d := theme.derived_metric(m.key)) is not None]
    if derived:
        allowed = set(theme.temporal_fields)
        for item in derived:
            owner = registry.metric_owner(item.denominator)
            if owner is not None:
                allowed &= set(owner[0].temporal_fields)
        if not allowed:
            return None
        # A derived measure applies the same bounds to the denominator's column (see sanitize_bi_query_spec).
        return "created_time" if "created_time" in allowed else sorted(allowed)[0]
    return theme.business_date or next(iter(sorted(theme.temporal_fields)), None)


def bind_period(
    spec: CRMQuerySpec,
    period: BIPeriod | None,
    registry: SemanticRegistry,
    *,
    today: date | None = None,
    time_field: str | None = None,
) -> CRMQuerySpec:
    """Replace the date arithmetic the model used to do: one nominated period, one closed range.

    A period overrides any date filters on the same field; explicit dates on other fields stay.
    """

    if period is None:
        return spec
    theme = registry.get(spec.resource)
    if theme is None:
        return spec
    field = time_field or spec.time_field or period_time_field(spec, theme, registry)
    dimension = theme.dimension(field) if field is not None else None
    if field is None or dimension is None or dimension.kind != "temporal":
        return spec
    start, end = resolve_period(period, today=today)
    filters = [flt for flt in spec.filters if flt.field != field]
    spec = spec.model_copy(update={"filters": [*filters, *period_filters(field, start, end)]})
    if spec.time_grain is not None or spec.compare_period is not None:
        spec = spec.model_copy(update={"time_field": field})
    return spec



def target_specs(
    target: BIRequestTarget,
    registry: SemanticRegistry,
    *,
    today: date | None = None,
    default_period: BIPeriod | None = None,
) -> tuple[list[CRMQuerySpec], list[str]]:
    """Bind one nominated target to its registered owners; a target naming an unregistered metric is dropped whole."""

    by_resource: dict[CRMResource, list[CRMMetric]] = defaultdict(list)
    unregistered: list[str] = []
    for key in dict.fromkeys(target.metric_keys):
        owner = registry.metric_owner(key)
        if owner is None:
            for theme in registry.themes():
                derived = theme.derived_metric(key)
                if derived is not None and (num := theme.metric(derived.numerator)) is not None:
                    owner = (theme, num)
                    break
        if owner is None:
            unregistered.append(key)
            continue
        theme, metric = owner
        by_resource[theme.key].append(CRMMetric(key=key, field=metric.field, operator=metric.operator))
    if unregistered:
        return [], unregistered
    specs: list[CRMQuerySpec] = []
    for resource, metrics in by_resource.items():
        spec = CRMQuerySpec(
            resource=resource, metrics=metrics, projection=[m.key for m in metrics],
            **target.model_dump(exclude={"metric_keys", "period"}, mode="python", round_trip=True),
        )
        explicit_window = any(
            (resolved := _resolve_dimension(registry, resource, flt.field)) is not None
            and resolved[1].kind == "temporal"
            for flt in spec.filters
        )
        # An explicit date window the user gave wins over the turn's default period; only the
        # target's own period (a relative word the model attached to this very target) overrides it.
        period = target.period or (None if explicit_window else default_period)
        specs.append(bind_period(spec, period, registry, today=today, time_field=target.time_field))
    return specs, []


def requested_specs(
    request: BIRequest, registry: SemanticRegistry, *, prior: Sequence[CRMQuerySpec] = (),
    today: date | None = None,
) -> tuple[list[CRMQuerySpec], list[str]]:
    """Keep independent obligations, binding their metrics to registered owners before any merge.

    A target that names an unregistered metric is dropped whole: executing its registered
    siblings would answer a different question under the same label. When the question also
    carries an unmet requirement, a target that only repeats a prior execution is not an
    obligation of this question and is dropped too, so no unrelated number is presented.
    """
    specs: list[CRMQuerySpec] = []
    unregistered: list[str] = []
    for target in request.targets:
        bound, unknown = target_specs(target, registry, today=today, default_period=request.period)
        unregistered.extend(unknown)
        specs.extend(
            spec for spec in bound
            if not (request.unresolved and any(
                same_axes(spec, done, registry) and _same_metrics(spec, done) for done in prior
            ))
        )
    return specs, list(dict.fromkeys(unregistered))


def _same_metrics(left: CRMQuerySpec, right: CRMQuerySpec) -> bool:
    return {m.key: m for m in left.metrics} == {m.key: m for m in right.metrics}


_GRAIN_LABELS = {"day": "按天", "week": "按周", "month": "按月", "quarter": "按季度", "year": "按年"}
_COMPARE_LABELS = {"previous_period": "上一周期", "mom": "上月环比", "qoq": "上季环比", "yoy": "去年同期"}
_SCOPE_LABELS = {"accessible": "可见范围", "mine": "本人范围", "team": "全团队范围"}


def describe_request(spec: CRMQuerySpec, keys: list[str], registry: SemanticRegistry) -> str:
    theme = registry.get(spec.resource)
    metrics = [(theme.metric(key) or theme.derived_metric(key)) if theme is not None else None for key in keys]
    measures = "、".join(m.label for m in metrics if m is not None)
    axes: list[str] = []
    if (field := time_basis(spec, registry)) is not None:
        dim = _dimension(registry, spec.resource, field)
        axes.append(dim.label if dim is not None else "指定日期口径")
        for flt in spec.filters:
            if flt.field == field and flt.operator in {"between", "gte", "lte"}:
                # Show validated dates only, not arbitrary model-generated values.
                raw = flt.value if isinstance(flt.value, list) else [flt.value]
                try:
                    dates = [
                        QueryPolicyValidator._parse_temporal(field, item, flt.operator).date().isoformat()
                        for item in raw
                    ]
                except QueryPolicyError:
                    continue
                axes.append({"gte": "自 ", "lte": "至 ", "between": ""}[flt.operator] + " 至 ".join(dates))
    if spec.time_grain is not None:
        axes.append(_GRAIN_LABELS[spec.time_grain])
    if spec.compare_period is not None:
        axes.append(_COMPARE_LABELS[spec.compare_period])
    for group in spec.group_by:
        dim = _dimension(registry, spec.resource, group)
        axes.append(f"按{dim.label}分组" if dim is not None else "指定分组")
    if spec.scope != "accessible":
        axes.append(_SCOPE_LABELS[spec.scope])
    if spec.top_n is not None:
        axes.append(f"前 {spec.top_n} 项")
    if spec.sorts:
        axes.append("指定排序")
    if not measures:
        measures = "所请求的指标"
    return f"{measures}（{'，'.join(axes)}）" if axes else measures
