"""Deterministic SQLAlchemy aggregate compiler for the BI semantic layer."""
# ruff: noqa: RUF001

from __future__ import annotations

import calendar
import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import Date, DateTime, and_, asc, case, desc, func, select

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.team import UserTeam
from app.models.user import User
from app.services.agent.bi.formatting import format_display
from app.services.agent.bi.rule_registry import rule_clause, rule_definition
from app.services.agent.bi.scope_guard import ScopeResolution, apply_theme_scope
from app.services.agent.bi.semantic_registry import DimensionDefinition
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyValidator
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    AnalyticsComparePeriod,
    AnalyticsComparisonKind,
    AnalyticsTimeGrain,
    AnalyticsValueFormat,
    ComparisonDelta,
    CRMFilter,
    CRMQuerySpec,
    EntityRef,
    QueryError,
    QueryWarning,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from sqlalchemy.sql import ColumnElement, Subquery

    from app.services.agent.bi.semantic_registry import (
        DerivedMetric,
        FieldDefinition,
        JoinDefinition,
        MetricBaseRule,
        MetricDefinition,
        SemanticRegistry,
        ThemeDefinition,
    )
    from app.services.agent.query.schemas import CRMFilterOperator

MAX_BUCKETS = 100
MAX_SERIES = 10
MAX_FETCH_ROWS = 20_000
_NULL_BUCKET: tuple[str, str] = ("__null__", "未设置")
_TOTAL_BUCKET: tuple[str, str] = ("total", "合计")
PERSON_NAME_PLACEHOLDER = "未知成员"


@dataclass(frozen=True, slots=True)
class AggregateWindow:
    """Closed or half-open temporal window extracted from query filters."""

    field: str
    start: datetime | None
    end_exclusive: datetime | None

    @property
    def is_closed(self) -> bool:
        return self.start is not None and self.end_exclusive is not None

    @property
    def end_inclusive_date(self) -> date | None:
        if self.end_exclusive is None:
            return None
        return (self.end_exclusive - timedelta(microseconds=1)).date()


@dataclass(frozen=True, slots=True)
class CompiledAggregate:
    """Normalized output of ``AggregateCompiler.run`` before provenance assembly."""

    series: list[AggregateSeries]
    comparisons: list[ComparisonDelta]
    warnings: list[QueryWarning]
    actual_grain: AnalyticsTimeGrain | None
    window: AggregateWindow | None
    row_count: int
    empty: bool



@dataclass(frozen=True, slots=True)
class _ResolvedField:
    """Resolved local or dotted dimension with its concrete many_to_one join hops."""

    theme: ThemeDefinition
    dimension: DimensionDefinition
    hops: tuple[JoinDefinition, ...] = ()
    # Set when the path names a registered amount/count column rather than a dimension (threshold filters).
    numeric: FieldDefinition | None = None

@dataclass(slots=True)
class _MetricAcc:
    """Mutable accumulator for rolling up SQL aggregate rows into buckets."""

    operator: str
    value: Decimal | None = None
    sum_val: Decimal = Decimal(0)
    count_val: int = 0

    def add(self, primary: Decimal | None, count: int | None = None) -> None:
        if self.operator == "count":
            inc = primary if primary is not None else Decimal(0)
            self.value = (self.value or Decimal(0)) + inc
        elif self.operator == "sum":
            if primary is not None:
                self.value = (self.value or Decimal(0)) + primary
        elif self.operator == "avg":
            if primary is not None and count:
                self.sum_val += primary
                self.count_val += count
        elif self.operator == "min":
            if primary is not None and (self.value is None or primary < self.value):
                self.value = primary
        elif self.operator == "max":
            if primary is not None and (self.value is None or primary > self.value):
                self.value = primary

    def finalize(self) -> Decimal | None:
        if self.operator in ("count", "sum"):
            return self.value if self.value is not None else Decimal(0)
        if self.operator == "avg":
            return (self.sum_val / Decimal(self.count_val)) if self.count_val > 0 else None
        return self.value


@dataclass(frozen=True, slots=True)
class _ResolvedMetric:
    alias: str
    label: str
    value_format: AnalyticsValueFormat
    metric: MetricDefinition
    derived: DerivedMetric | None = None
    denom_theme: ThemeDefinition | None = None
    denom_metric: MetricDefinition | None = None


def bucket_key(d: date, grain: AnalyticsTimeGrain) -> tuple[str, str]:
    """Return ``(key, label)`` for a calendar date at the requested grain."""

    if grain == "day":
        text = d.isoformat()
        return text, text
    if grain == "week":
        iso = d.isocalendar()
        text = f"{iso.year:04d}-W{iso.week:02d}"
        return text, text
    if grain == "month":
        text = f"{d.year:04d}-{d.month:02d}"
        return text, text
    if grain == "quarter":
        quarter = (d.month - 1) // 3 + 1
        text = f"{d.year:04d}-Q{quarter}"
        return text, text
    text = f"{d.year:04d}"
    return text, text


def _iter_time_buckets(start_date: date, end_date: date, grain: AnalyticsTimeGrain) -> list[tuple[str, str]]:
    if end_date < start_date:
        return []
    buckets: list[tuple[str, str]] = []
    if grain == "day":
        cur = start_date
        while cur <= end_date:
            buckets.append(bucket_key(cur, "day"))
            cur += timedelta(days=1)
        return buckets
    if grain == "week":
        cur = start_date - timedelta(days=start_date.weekday())
        while cur <= end_date:
            buckets.append(bucket_key(cur, "week"))
            cur += timedelta(days=7)
        return buckets
    if grain == "month":
        year, month = start_date.year, start_date.month
        while date(year, month, 1) <= end_date:
            text = f"{year:04d}-{month:02d}"
            buckets.append((text, text))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return buckets
    if grain == "quarter":
        year = start_date.year
        quarter = (start_date.month - 1) // 3 + 1
        while date(year, (quarter - 1) * 3 + 1, 1) <= end_date:
            text = f"{year:04d}-Q{quarter}"
            buckets.append((text, text))
            year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)
        return buckets
    year = start_date.year
    while date(year, 1, 1) <= end_date:
        text = f"{year:04d}"
        buckets.append((text, text))
        year += 1
    return buckets


def coarsen_grain(grain: AnalyticsTimeGrain, start: datetime, end_exclusive: datetime) -> AnalyticsTimeGrain:
    """Coarsen ``day -> week -> month`` until at most 100 buckets remain, or reject."""

    start_date = start.date()
    end_date = (end_exclusive - timedelta(microseconds=1)).date()
    current: AnalyticsTimeGrain = grain
    while len(_iter_time_buckets(start_date, end_date, current)) > MAX_BUCKETS:
        if current == "day":
            current = "week"
        elif current == "week":
            current = "month"
        else:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_LIMIT_EXCEEDED",
                    message=f"time axis exceeds {MAX_BUCKETS} buckets at grain {current}",
                    retryable=False,
                )
            )
    return current


def _shift_months(dt: datetime, months: int) -> datetime:
    total_months = dt.year * 12 + (dt.month - 1) + months
    year, month0 = divmod(total_months, 12)
    month = month0 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def shift_window(window: AggregateWindow, compare_period: AnalyticsComparePeriod) -> AggregateWindow:
    """Shift a closed ``AggregateWindow`` to its comparison period."""

    if window.start is None or window.end_exclusive is None:
        raise CRMQueryExecutionError(
            QueryError(
                code="QUERY_INVALID",
                message="compare_period requires a closed temporal window",
                retryable=False,
            )
        )
    if compare_period == "previous_period":
        span = window.end_exclusive - window.start
        return AggregateWindow(field=window.field, start=window.start - span, end_exclusive=window.start)
    offset = {"mom": -1, "qoq": -3, "yoy": -12}[compare_period]
    return AggregateWindow(
        field=window.field,
        start=_shift_months(window.start, offset),
        end_exclusive=_shift_months(window.end_exclusive, offset),
    )


def _to_decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _to_date(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])


def _composite_key(parts: Sequence[str]) -> str:
    joined = "|".join(parts)
    if len(joined) <= 128:
        return joined
    return "h_" + hashlib.sha1(joined.encode("utf-8")).hexdigest()


def _is_date_column(col: ColumnElement[Any]) -> bool:
    return isinstance(col.type, Date) and not isinstance(col.type, DateTime)


def _is_date_only_str(value: object) -> bool:
    return isinstance(value, str) and "T" not in value and " " not in value


def _comparison_kind(compare_period: AnalyticsComparePeriod) -> AnalyticsComparisonKind:
    return "year_over_year" if compare_period == "yoy" else "previous_period"


def _make_bucket(
    key: str,
    label: str,
    value: Decimal | None,
    value_format: AnalyticsValueFormat,
    entity_ref: EntityRef | None = None,
) -> AggregateBucket:
    display = format_display(value, value_format) if value is not None else None
    return AggregateBucket(
        key=key[:128],
        label=label[:200],
        value=value,
        display=display,
        entity_ref=entity_ref,
    )


class _PersonNameIndex:
    """Per-compile cache that maps person dimension keys to team member names.

    Labels are presentation only: keys, series keys and drilldown filters keep the
    stored user id so numbers and grouping stay identical. A failed lookup degrades
    to the placeholder instead of failing the aggregate.
    """

    def __init__(self, runner: Callable[[Any], Sequence[Any]], team_id: int) -> None:
        self._runner = runner
        self._team_id = team_id
        self._names: dict[str, str] = {}

    def resolve(self, keys: Sequence[str]) -> dict[str, str]:
        pending = [key for key in dict.fromkeys(keys) if key != _NULL_BUCKET[0] and key not in self._names]
        if pending:
            self._load(pending)
        resolved = {key: self._names[key] for key in keys if key in self._names}
        # Two unresolved members must stay distinguishable in the table and the chart.
        repeated = [key for key, label in resolved.items() if label == PERSON_NAME_PLACEHOLDER]
        for index, key in enumerate(repeated[1:], start=2):
            resolved[key] = f"{PERSON_NAME_PLACEHOLDER}（{index}）"
        return resolved

    def _load(self, keys: Sequence[str]) -> None:
        ids: dict[int, list[str]] = {}
        for key in keys:
            try:
                ids.setdefault(int(key), []).append(key)
            except ValueError:
                continue
        for key in keys:
            self._names[key] = PERSON_NAME_PLACEHOLDER
        if not ids:
            return
        stmt = (
            select(User.id, User.name)
            .join(UserTeam, UserTeam.user_id == User.id)
            .where(UserTeam.team_id == self._team_id, User.id.in_(sorted(ids)))
        )
        try:
            rows = self._runner(stmt)
            for row in rows:
                name = str(row[1]).strip() if row[1] is not None else ""
                if not name:
                    continue
                for key in ids.get(int(row[0]), ()):
                    self._names[key] = name[:200]
        except Exception:  # label enrichment must never fail the aggregate
            return


def _normalize_dim_value(
    raw: object,
    dim: DimensionDefinition,
    person_names: Mapping[str, str] | None = None,
) -> tuple[str, str]:
    if raw is None:
        return _NULL_BUCKET
    unwrapped = getattr(raw, "value", raw)
    key = str(unwrapped)
    if dim.segments:
        label_map = dict(dim.segments)
        return key, label_map.get(key, key)
    if dim.person and person_names is not None:
        return key, person_names.get(key, PERSON_NAME_PLACEHOLDER)
    return key, key


def _person_label_maps(
    group_resolved: Sequence[_ResolvedField],
    rows: Sequence[Any],
    names: _PersonNameIndex | None,
) -> list[dict[str, str]]:
    """Resolve display names for every person dimension among the grouped rows."""
    maps: list[dict[str, str]] = [{} for _ in group_resolved]
    if names is None:
        return maps
    for idx, resolved in enumerate(group_resolved):
        if not resolved.dimension.person:
            continue
        keys = [_normalize_dim_value(row[idx], resolved.dimension)[0] for row in rows]
        maps[idx] = names.resolve(keys)
    return maps


def _base_rule_clause(rule: MetricBaseRule | None) -> ColumnElement[bool] | None:
    if rule is None:
        return None
    return rule_clause(rule)


class AggregateCompiler:
    """Compile validated BI ``CRMQuerySpec`` queries into tenant-scoped SQLAlchemy statements."""

    def __init__(self, registry: SemanticRegistry) -> None:
        self._registry = registry
        # Derived tables joined into the statement being compiled, keyed by ``DerivedTableDefinition.key``.
        # One compiler instance compiles one statement at a time, so this is reset for every FROM clause.
        self._derived: dict[str, Any] = {}
        self._base_key: str | None = None

    def involved_themes(self, spec: CRMQuerySpec) -> tuple[ThemeDefinition, ...]:
        """Return base theme plus every joined hop and derived denominator theme."""

        base_theme = self._registry.get(spec.resource)
        assert base_theme is not None
        ordered: list[ThemeDefinition] = [base_theme]
        seen: set[str] = {base_theme.key}

        paths: list[str] = [*spec.group_by, *(f.field for f in spec.filters)]
        if spec.time_field:
            paths.append(spec.time_field)

        for path in paths:
            resolved = self._resolve_field(base_theme, path)
            for hop in resolved.hops:
                target = self._registry.get(hop.target)
                assert target is not None
                if target.key not in seen:
                    seen.add(target.key)
                    ordered.append(target)
        for metric_spec in spec.metrics:
            derived = base_theme.derived_metric(metric_spec.key)
            if derived is not None:
                owner = self._registry.metric_owner(derived.denominator)
                assert owner is not None
                denom_theme, _ = owner
                if denom_theme.key not in seen:
                    seen.add(denom_theme.key)
                    ordered.append(denom_theme)

        return tuple(ordered)

    def _join_hops(self, origin: ThemeDefinition, hop_keys: tuple[str, ...]) -> tuple[JoinDefinition, ...]:
        joins: list[JoinDefinition] = []
        current = origin
        for target_key in hop_keys:
            join_def = next(
                (j for j in current.joins if j.target == target_key and j.cardinality == "many_to_one"),
                None,
            )
            if join_def is None:
                raise ValueError(f"missing many_to_one join from {current.key} to {target_key}")
            joins.append(join_def)
            next_theme = self._registry.get(target_key)
            if next_theme is None:
                raise ValueError(f"unknown theme: {target_key}")
            current = next_theme
        return tuple(joins)

    def _resolve_field(self, base_theme: ThemeDefinition, path: str) -> _ResolvedField:
        if "." in path:
            rp = self._registry.resolve_path(base_theme.key, path)
            if rp is None:
                raise ValueError(f"cannot resolve path {path!r} from theme {base_theme.key!r}")
            dim = rp.target.dimension(rp.field)
            if dim is None:
                raise ValueError(f"unknown dimension {rp.field!r} on theme {rp.target.key!r}")
            return _ResolvedField(
                theme=rp.target,
                dimension=dim,
                hops=self._join_hops(base_theme, rp.hops),
            )
        dim = base_theme.dimension(path)
        if dim is not None:
            return _ResolvedField(theme=base_theme, dimension=dim, hops=())
        field = base_theme.field(path)
        if field is not None and field.aggregable:
            return _ResolvedField(
                theme=base_theme,
                dimension=DimensionDefinition(key=field.key, label=field.label, column=field.column),
                numeric=field,
            )
        raise ValueError(f"unknown dimension {path!r} on theme {base_theme.key!r}")

    def run(
        self,
        spec: CRMQuerySpec,
        scope: ScopeResolution,
        runner: Callable[[Any], Sequence[Any]],
        *,
        extra_metrics: Mapping[str, MetricDefinition] | None = None,
    ) -> CompiledAggregate:
        """Compile and execute ``spec`` via ``runner``, returning normalized series and deltas."""

        base_theme = self._registry.get(spec.resource)
        assert base_theme is not None
        resolved_metrics = self._resolve_metrics(base_theme, spec, extra_metrics=extra_metrics)
        window = self._extract_window(base_theme, spec)
        warnings: list[QueryWarning] = []
        names = _PersonNameIndex(runner, scope.team_id)

        if spec.time_grain is not None and spec.time_field is not None:
            return self._run_time_axis(
                spec=spec,
                base_theme=base_theme,
                resolved_metrics=resolved_metrics,
                scope=scope,
                window=window,
                warnings=warnings,
                names=names,
                runner=runner,
            )
        return self._run_categorical_or_total(
            spec=spec,
            base_theme=base_theme,
            resolved_metrics=resolved_metrics,
            scope=scope,
            window=window,
            warnings=warnings,
            names=names,
            runner=runner,
        )

    def _resolve_metrics(
        self,
        base_theme: ThemeDefinition,
        spec: CRMQuerySpec,
        *,
        extra_metrics: Mapping[str, MetricDefinition] | None = None,
    ) -> list[_ResolvedMetric]:
        items: list[_ResolvedMetric] = []
        for metric_spec in spec.metrics:
            derived = base_theme.derived_metric(metric_spec.key)
            if derived is not None:
                num_metric = base_theme.metric(derived.numerator)
                assert num_metric is not None
                owner = self._registry.metric_owner(derived.denominator)
                assert owner is not None
                denom_theme, denom_metric = owner
                items.append(
                    _ResolvedMetric(
                        alias=derived.key,
                        label=derived.label,
                        value_format=derived.value_format,
                        metric=num_metric,
                        derived=derived,
                        denom_theme=denom_theme,
                        denom_metric=denom_metric,
                    )
                )
            else:
                metric = (
                    extra_metrics.get(metric_spec.key) if extra_metrics is not None else None
                ) or base_theme.metric(metric_spec.key)
                assert metric is not None
                items.append(
                    _ResolvedMetric(
                        alias=metric.key,
                        label=metric.label,
                        value_format=metric.value_format,
                        metric=metric,
                    )
                )
        return items

    def _extract_window(self, base_theme: ThemeDefinition, spec: CRMQuerySpec) -> AggregateWindow | None:
        temporal_filters: dict[str, list[CRMFilter]] = {}
        for flt in spec.filters:
            resolved = self._resolve_field(base_theme, flt.field)
            if resolved.dimension.kind == "temporal":
                temporal_filters.setdefault(flt.field, []).append(flt)

        target_field = spec.time_field
        if target_field is None and len(temporal_filters) == 1:
            target_field = next(iter(temporal_filters))
        if target_field is None or target_field not in temporal_filters:
            return None

        start: datetime | None = None
        end_exclusive: datetime | None = None
        for flt in temporal_filters[target_field]:
            if flt.operator == "gte":
                low = QueryPolicyValidator._parse_temporal(flt.field, flt.value, flt.operator)
                start = low if start is None or low > start else start
            elif flt.operator == "lte":
                high = self._parse_upper_exclusive(flt.field, flt.value, flt.operator)
                end_exclusive = high if end_exclusive is None or high < end_exclusive else end_exclusive
            elif flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
                low = QueryPolicyValidator._parse_temporal(flt.field, flt.value[0], flt.operator)
                high = self._parse_upper_exclusive(flt.field, flt.value[1], flt.operator)
                start = low if start is None or low > start else start
                end_exclusive = high if end_exclusive is None or high < end_exclusive else end_exclusive
        if start is None and end_exclusive is None:
            return None
        return AggregateWindow(field=target_field, start=start, end_exclusive=end_exclusive)

    @staticmethod
    def _parse_upper_exclusive(field: str, value: object, operator: CRMFilterOperator) -> datetime:
        parsed = QueryPolicyValidator._parse_temporal(field, value, operator)
        if _is_date_only_str(value):
            return parsed + timedelta(days=1)
        return parsed + timedelta(microseconds=1)

    def _build_from_and_scope(
        self,
        base_theme: ThemeDefinition,
        scope: ScopeResolution,
        resolved_paths: Sequence[_ResolvedField],
        metrics: Sequence[MetricDefinition],
    ) -> tuple[Any, list[ColumnElement[bool]], Any | None]:
        from_clause: Any = base_theme.model.__table__
        joined: set[str] = {base_theme.key}
        where_clauses: list[ColumnElement[bool]] = [apply_theme_scope(base_theme, scope)]
        self._derived = {}
        self._base_key = base_theme.key

        # 1. Inner joins for explicit dotted paths.
        for resolved in resolved_paths:
            src_theme = base_theme
            for hop in resolved.hops:
                target_theme = self._registry.get(hop.target)
                assert target_theme is not None
                if target_theme.key not in joined:
                    on_clauses: list[ColumnElement[bool]] = [
                        getattr(src_theme.model, hop.local_column) == getattr(target_theme.model, hop.target_column),
                        target_theme.model.team_id == scope.team_id,
                    ]
                    if target_theme.key == "contract":
                        on_clauses.append(Contract.deleted_at.is_(None))
                    from_clause = from_clause.join(target_theme.model.__table__, and_(*on_clauses))
                    joined.add(target_theme.key)
                    where_clauses.append(apply_theme_scope(target_theme, scope))
                src_theme = target_theme

        # 2. Optional LEFT OUTER JOIN to Contract for own-scope or a base rule that reads Contract.
        needs_contract = base_theme.key != "contract" and "contract" not in joined and (
            (
                scope.mode_for(base_theme.key) == "own"
                and base_theme.own_predicate in ("contract_owner", "contract_creator")
            )
            or any(
                m.base_rule is not None and "contract" in rule_definition(m.base_rule).requires for m in metrics
            )
        )
        if needs_contract:
            contract_rp = self._registry.resolve_path(base_theme.key, "contract.id")
            assert contract_rp is not None
            src_theme = base_theme
            for hop in self._join_hops(base_theme, contract_rp.hops):
                target_theme = self._registry.get(hop.target)
                assert target_theme is not None
                if target_theme.key not in joined:
                    on_clauses = [
                        getattr(src_theme.model, hop.local_column) == getattr(target_theme.model, hop.target_column),
                        target_theme.model.team_id == scope.team_id,
                    ]
                    if target_theme.key == "contract":
                        on_clauses.append(Contract.deleted_at.is_(None))
                    from_clause = from_clause.outerjoin(target_theme.model.__table__, and_(*on_clauses))
                    joined.add(target_theme.key)
                src_theme = target_theme

        # 3. Optional LEFT OUTER JOIN subquery for approved_unpaid measure.
        paid_subq: Any | None = None
        if any(m.measure == "approved_unpaid" for m in metrics):
            paid_subq = (
                select(
                    PaymentRecord.payment_plan_id.label("plan_id"),
                    func.coalesce(func.sum(PaymentRecord.actual_amount), 0).label("paid"),
                )
                .where(
                    PaymentRecord.team_id == scope.team_id,
                    PaymentRecord.approval_phase == ApprovalPhase.APPROVED.value,
                )
                .group_by(PaymentRecord.payment_plan_id)
                .subquery()
            )
            from_clause = from_clause.outerjoin(paid_subq, PaymentPlan.id == paid_subq.c.plan_id)

        # 4. Registered derived tables (CRM-305): grouped expressions left-joined to the base rows. Only the
        # tables whose columns this statement references are joined, so a plain count stays cheap.
        needed: set[str] = set()
        for metric in metrics:
            field = base_theme.field(metric.field) if metric.field else None
            if field is not None and field.source is not None:
                needed.add(field.source)
        for resolved in resolved_paths:
            if resolved.numeric is not None and resolved.numeric.source is not None:
                needed.add(resolved.numeric.source)
        for key in sorted(needed):
            table = base_theme.source(key)
            assert table is not None
            subquery = table.build(scope.team_id).subquery(f"derived_{base_theme.key}_{key}")
            from_clause = from_clause.outerjoin(
                subquery, getattr(base_theme.model, table.join_local) == subquery.c[table.join_remote]
            )
            self._derived[key] = subquery

        return from_clause, where_clauses, paid_subq

    def column_expr(self, theme: ThemeDefinition, column: str) -> ColumnElement[Any]:
        """A theme column as SQL: a joined derived-table column when the field is registered as derived."""
        if theme.key == self._base_key:
            field = theme.field(column)
            if field is not None and field.source is not None:
                return cast("ColumnElement[Any]", self._derived[field.source].c[column])
        return cast("ColumnElement[Any]", getattr(theme.model, column))

    def _dimension_expr(self, resolved: _ResolvedField) -> ColumnElement[Any]:
        col: ColumnElement[Any] = self.column_expr(resolved.theme, resolved.dimension.column)
        if resolved.dimension.upper_bounds:
            whens = [
                (col <= bound, seg_key)
                for (seg_key, _), bound in zip(
                    resolved.dimension.segments, resolved.dimension.upper_bounds, strict=False
                )
            ]
            return case(*whens, else_=resolved.dimension.segments[-1][0])
        return col

    def _filter_clauses(
        self,
        base_theme: ThemeDefinition,
        filters: Sequence[CRMFilter],
        window_override: AggregateWindow | None = None,
    ) -> list[ColumnElement[bool]]:
        clauses: list[ColumnElement[bool]] = []
        for flt in filters:
            if window_override is not None and flt.field == window_override.field:
                continue
            resolved = self._resolve_field(base_theme, flt.field)
            expr = self._dimension_expr(resolved)
            if resolved.numeric is not None:
                clauses.extend(self._numeric_filter_clauses(expr, flt))
            elif resolved.dimension.kind == "temporal":
                clauses.extend(self._temporal_filter_clauses(expr, flt))
            elif flt.operator == "eq":
                clauses.append(expr == flt.value)
            elif flt.operator == "in" and isinstance(flt.value, list):
                clauses.append(expr.in_(flt.value))
            elif flt.operator == "not_in" and isinstance(flt.value, list):
                clauses.append(expr.notin_(flt.value))

        if window_override is not None:
            resolved_win = self._resolve_field(base_theme, window_override.field)
            win_col = self.column_expr(resolved_win.theme, resolved_win.dimension.column)
            clauses.extend(self._window_clauses(win_col, window_override))
        return clauses

    @staticmethod
    def _numeric_filter_clauses(col: ColumnElement[Any], flt: CRMFilter) -> list[ColumnElement[bool]]:
        if flt.operator in {"gte", "lte", "eq"}:
            value = _to_decimal(flt.value)
            if value is None:
                raise ValueError(f"numeric filter requires a number: {flt.field}")
            return [{"gte": col >= value, "lte": col <= value, "eq": col == value}[flt.operator]]
        if flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
            low, high = _to_decimal(flt.value[0]), _to_decimal(flt.value[1])
            if low is None or high is None:
                raise ValueError(f"between filter requires two numbers: {flt.field}")
            return [col >= low, col <= high]
        raise ValueError(f"unsupported operator for numeric field {flt.field}: {flt.operator}")

    def _temporal_filter_clauses(self, col: ColumnElement[Any], flt: CRMFilter) -> list[ColumnElement[bool]]:
        is_date = _is_date_column(col)
        if flt.operator == "gte":
            low = QueryPolicyValidator._parse_temporal(flt.field, flt.value, flt.operator)
            return [col >= (low.date() if is_date else low)]
        if flt.operator == "lte":
            high_excl = self._parse_upper_exclusive(flt.field, flt.value, flt.operator)
            if is_date:
                return [col <= (high_excl - timedelta(microseconds=1)).date()]
            return [col < high_excl]
        if flt.operator == "between" and isinstance(flt.value, list) and len(flt.value) == 2:
            low = QueryPolicyValidator._parse_temporal(flt.field, flt.value[0], flt.operator)
            high_excl = self._parse_upper_exclusive(flt.field, flt.value[1], flt.operator)
            if is_date:
                return [col >= low.date(), col <= (high_excl - timedelta(microseconds=1)).date()]
            return [col >= low, col < high_excl]
        return []

    @staticmethod
    def _window_clauses(col: ColumnElement[Any], window: AggregateWindow) -> list[ColumnElement[bool]]:
        clauses: list[ColumnElement[bool]] = []
        is_date = _is_date_column(col)
        if window.start is not None:
            clauses.append(col >= (window.start.date() if is_date else window.start))
        if window.end_exclusive is not None:
            if is_date:
                clauses.append(col <= (window.end_exclusive - timedelta(microseconds=1)).date())
            else:
                clauses.append(col < window.end_exclusive)
        return clauses

    def _metric_select_exprs(
        self,
        base_theme: ThemeDefinition,
        metric: MetricDefinition,
        paid_subq: Subquery | None,
    ) -> list[Any]:
        rule = _base_rule_clause(metric.base_rule)
        pk = base_theme.model.id
        if metric.measure == "approved_unpaid":
            assert paid_subq is not None
            val_expr: Any = PaymentPlan.planned_amount - func.coalesce(paid_subq.c.paid, 0)
        elif metric.field:
            val_expr = self.column_expr(base_theme, metric.field)
        else:
            val_expr = pk

        if metric.operator == "count":
            # A count with a field counts that column's distinct values; otherwise it counts rows.
            counted = val_expr if metric.field else pk
            inner = case((rule, counted), else_=None) if rule is not None else counted
            return [func.count(func.distinct(inner))]
        if metric.operator == "sum":
            inner = case((rule, val_expr), else_=None) if rule is not None else val_expr
            return [func.sum(inner)]
        if metric.operator == "avg":
            inner = case((rule, val_expr), else_=None) if rule is not None else val_expr
            return [func.sum(inner), func.count(inner)]
        if metric.operator == "min":
            inner = case((rule, val_expr), else_=None) if rule is not None else val_expr
            return [func.min(inner)]
        if metric.operator == "max":
            inner = case((rule, val_expr), else_=None) if rule is not None else val_expr
            return [func.max(inner)]
        raise ValueError(f"unsupported metric operator: {metric.operator}")

    def _run_denominator_query(
        self,
        denom_theme: ThemeDefinition,
        denom_metric: MetricDefinition,
        scope: ScopeResolution,
        window: AggregateWindow | None,
        time_field: str | None,
        runner: Callable[[Any], Sequence[Any]],
    ) -> Sequence[Any]:
        resolved_paths: list[_ResolvedField] = []
        if time_field is not None:
            resolved_paths.append(self._resolve_field(denom_theme, time_field))
        from_clause, where_clauses, paid_subq = self._build_from_and_scope(
            denom_theme, scope, resolved_paths, [denom_metric]
        )
        if window is not None:
            win_resolved = self._resolve_field(denom_theme, window.field)
            col = self.column_expr(win_resolved.theme, win_resolved.dimension.column)
            where_clauses.extend(self._window_clauses(col, window))

        metric_exprs = self._metric_select_exprs(denom_theme, denom_metric, paid_subq)
        if time_field is not None:
            time_resolved = self._resolve_field(denom_theme, time_field)
            time_col = self.column_expr(time_resolved.theme, time_resolved.dimension.column)
            date_expr = func.date(time_col)
            stmt = (
                select(date_expr, *metric_exprs)
                .select_from(from_clause)
                .where(*where_clauses)
                .group_by(date_expr)
                .limit(MAX_FETCH_ROWS + 1)
            )
            rows = runner(stmt)
            if len(rows) > MAX_FETCH_ROWS:
                raise CRMQueryExecutionError(
                    QueryError(
                        code="QUERY_LIMIT_EXCEEDED",
                        message=f"query exceeded maximum intermediate row budget ({MAX_FETCH_ROWS})",
                        retryable=False,
                    )
                )
            return rows

        stmt = select(*metric_exprs).select_from(from_clause).where(*where_clauses)
        return runner(stmt)

    def _load_entity_refs(
        self,
        target_theme: ThemeDefinition,
        ids: set[int],
        scope: ScopeResolution,
        runner: Callable[[Any], Sequence[Any]],
    ) -> dict[int, EntityRef]:
        if not ids:
            return {}
        model = target_theme.model
        pub_col = getattr(model, target_theme.public_id_column)
        disp_col = getattr(model, target_theme.display_column) if target_theme.display_column else pub_col
        stmt = select(model.id, pub_col, disp_col).where(model.team_id == scope.team_id, model.id.in_(sorted(ids)))
        rows = runner(stmt)
        refs: dict[int, EntityRef] = {}
        for row in rows:
            row_id = int(row[0])
            pub = str(row[1]) if row[1] is not None else str(row_id)
            disp = str(row[2]) if row[2] is not None else pub
            refs[row_id] = EntityRef(
                ref_id=f"eref_{target_theme.key}_{pub}"[:128],
                resource=target_theme.key,
                public_id=pub[:128],
                display_name=disp[:200],
            )
        return refs

    def _run_time_axis(
        self,
        *,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow | None,
        warnings: list[QueryWarning],
        names: _PersonNameIndex,
        runner: Callable[[Any], Sequence[Any]],
    ) -> CompiledAggregate:
        assert spec.time_grain is not None and spec.time_field is not None
        if window is None or not window.is_closed:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_INVALID",
                    message="time_grain requires a closed temporal filter window",
                    retryable=False,
                )
            )
        assert window.start is not None and window.end_exclusive is not None
        actual_grain = coarsen_grain(spec.time_grain, window.start, window.end_exclusive)
        end_date = (window.end_exclusive - timedelta(microseconds=1)).date()
        time_buckets = _iter_time_buckets(window.start.date(), end_date, actual_grain)

        multiplier = 2 if spec.compare_period else 1
        if not spec.group_by:
            if len(resolved_metrics) * multiplier > MAX_SERIES:
                raise CRMQueryExecutionError(
                    QueryError(
                        code="QUERY_LIMIT_EXCEEDED",
                        message=f"query exceeds maximum {MAX_SERIES} series",
                        retryable=False,
                    )
                )
            cur_vals, cur_totals, raw_rows = self._execute_time_ungrouped(
                spec, base_theme, resolved_metrics, scope, window, actual_grain, time_buckets, runner
            )
            series: list[AggregateSeries] = []
            comparisons: list[ComparisonDelta] = []

            for rm in resolved_metrics:
                buckets = [
                    _make_bucket(b_key, b_label, cur_vals[rm.alias].get(b_key), rm.value_format)
                    for b_key, b_label in time_buckets
                ]
                series.append(
                    AggregateSeries(
                        key=rm.alias,
                        label=rm.label,
                        metric_key=rm.alias,
                        value_format=rm.value_format,
                        role="primary",
                        buckets=buckets,
                    )
                )

            if spec.compare_period is not None:
                prev_window = shift_window(window, spec.compare_period)
                assert prev_window.start is not None and prev_window.end_exclusive is not None
                prev_end = (prev_window.end_exclusive - timedelta(microseconds=1)).date()
                prev_time_buckets = _iter_time_buckets(prev_window.start.date(), prev_end, actual_grain)
                prev_vals, prev_totals, _ = self._execute_time_ungrouped(
                    spec, base_theme, resolved_metrics, scope, prev_window, actual_grain, prev_time_buckets, runner
                )
                comp_kind = _comparison_kind(spec.compare_period)
                for rm in resolved_metrics:
                    comp_buckets: list[AggregateBucket] = []
                    for idx, (cur_key, cur_label) in enumerate(time_buckets):
                        if idx < len(prev_time_buckets):
                            p_val = prev_vals[rm.alias].get(prev_time_buckets[idx][0])
                        else:
                            p_val = (
                                Decimal(0) if rm.metric.operator in ("count", "sum") and rm.derived is None else None
                            )
                        comp_buckets.append(_make_bucket(cur_key, cur_label, p_val, rm.value_format))
                    series.append(
                        AggregateSeries(
                            key=f"{rm.alias}__{spec.compare_period}",
                            label=f"{rm.label}（对比）",
                            metric_key=rm.alias,
                            value_format=rm.value_format,
                            role="comparison",
                            comparison_kind=comp_kind,
                            buckets=comp_buckets,
                        )
                    )
                    delta = self._build_delta(
                        rm.alias, rm.value_format, comp_kind, cur_totals[rm.alias], prev_totals[rm.alias]
                    )
                    if delta is not None:
                        comparisons.append(delta)

            return CompiledAggregate(
                series=series,
                comparisons=comparisons,
                warnings=warnings,
                actual_grain=actual_grain,
                window=window,
                row_count=raw_rows,
                empty=raw_rows == 0,
            )

        # Time axis + group_by: cap number of series groups.
        max_groups = MAX_SERIES // (len(resolved_metrics) * multiplier)
        if max_groups <= 0:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_LIMIT_EXCEEDED",
                    message=f"query exceeds maximum {MAX_SERIES} series",
                    retryable=False,
                )
            )
        group_cap = min(spec.top_n, max_groups) if spec.top_n is not None else max_groups

        cur_grouped, cur_group_totals, group_labels, raw_rows = self._execute_time_grouped(
            spec, base_theme, resolved_metrics, scope, window, actual_grain, runner, names
        )
        sort_alias = (
            spec.sorts[0].field
            if spec.sorts and any(rm.alias == spec.sorts[0].field for rm in resolved_metrics)
            else resolved_metrics[0].alias
        )
        sort_desc = not spec.sorts or spec.sorts[0].direction == "desc"

        ranked_groups = sorted(
            group_labels.keys(),
            key=lambda g_key: (
                -(cur_group_totals[g_key][sort_alias] or Decimal(0))
                if sort_desc
                else (cur_group_totals[g_key][sort_alias] or Decimal(0)),
                g_key,
            ),
        )
        if len(ranked_groups) > group_cap:
            ranked_groups = ranked_groups[:group_cap]
            warnings.append(
                QueryWarning(
                    code="RESULT_TRUNCATED",
                    message=f"趋势分组超过上限，已截断保留前 {group_cap} 组",
                    resource=base_theme.key,
                )
            )

        series = []
        comparisons = []
        for g_key in ranked_groups:
            g_label = group_labels[g_key]
            for rm in resolved_metrics:
                g_buckets = [
                    _make_bucket(
                        b_key,
                        b_label,
                        cur_grouped[g_key][rm.alias][b_key].finalize()
                        if b_key in cur_grouped[g_key][rm.alias]
                        else (Decimal(0) if rm.metric.operator in ("count", "sum") else None),
                        rm.value_format,
                    )
                    for b_key, b_label in time_buckets
                ]
                series.append(
                    AggregateSeries(
                        key=_composite_key([rm.alias, g_key]),
                        label=f"{g_label} · {rm.label}"[:200],
                        metric_key=rm.alias,
                        value_format=rm.value_format,
                        role="primary",
                        buckets=g_buckets,
                    )
                )

        if spec.compare_period is not None and ranked_groups:
            prev_window = shift_window(window, spec.compare_period)
            assert prev_window.start is not None and prev_window.end_exclusive is not None
            prev_end = (prev_window.end_exclusive - timedelta(microseconds=1)).date()
            prev_time_buckets = _iter_time_buckets(prev_window.start.date(), prev_end, actual_grain)
            prev_grouped, prev_group_totals, _, _ = self._execute_time_grouped(
                spec, base_theme, resolved_metrics, scope, prev_window, actual_grain, runner, None
            )
            comp_kind = _comparison_kind(spec.compare_period)
            for g_key in ranked_groups:
                g_label = group_labels[g_key]
                for rm in resolved_metrics:
                    comp_buckets = []
                    for idx, (cur_key, cur_label) in enumerate(time_buckets):
                        p_val = Decimal(0) if rm.metric.operator in ("count", "sum") else None
                        if idx < len(prev_time_buckets) and g_key in prev_grouped:
                            p_bkey = prev_time_buckets[idx][0]
                            if p_bkey in prev_grouped[g_key][rm.alias]:
                                p_val = prev_grouped[g_key][rm.alias][p_bkey].finalize()
                        comp_buckets.append(_make_bucket(cur_key, cur_label, p_val, rm.value_format))
                    series.append(
                        AggregateSeries(
                            key=_composite_key([rm.alias, g_key, spec.compare_period]),
                            label=f"{g_label} · {rm.label}（对比）"[:200],
                            metric_key=rm.alias,
                            value_format=rm.value_format,
                            role="comparison",
                            comparison_kind=comp_kind,
                            buckets=comp_buckets,
                        )
                    )
                    cur_tot = cur_group_totals[g_key][rm.alias]
                    prev_tot = prev_group_totals.get(g_key, {}).get(rm.alias)
                    delta = self._build_delta(rm.alias, rm.value_format, comp_kind, cur_tot, prev_tot)
                    if delta is not None:
                        comparisons.append(delta)

        return CompiledAggregate(
            series=series,
            comparisons=comparisons,
            warnings=warnings,
            actual_grain=actual_grain,
            window=window,
            row_count=raw_rows,
            empty=raw_rows == 0 or not series,
        )

    def _execute_time_ungrouped(
        self,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow,
        grain: AnalyticsTimeGrain,
        time_buckets: list[tuple[str, str]],
        runner: Callable[[Any], Sequence[Any]],
    ) -> tuple[dict[str, dict[str, Decimal | None]], dict[str, Decimal | None], int]:
        assert spec.time_field is not None
        time_resolved = self._resolve_field(base_theme, spec.time_field)
        filter_paths = [self._resolve_field(base_theme, f.field) for f in spec.filters]
        from_clause, where_clauses, paid_subq = self._build_from_and_scope(
            base_theme, scope, [time_resolved, *filter_paths], [rm.metric for rm in resolved_metrics]
        )
        where_clauses.extend(self._filter_clauses(base_theme, spec.filters, window_override=window))

        time_col = self.column_expr(time_resolved.theme, time_resolved.dimension.column)
        date_expr = func.date(time_col)

        select_exprs: list[Any] = [date_expr]
        metric_slices: list[tuple[_ResolvedMetric, int, int]] = []
        for rm in resolved_metrics:
            exprs = self._metric_select_exprs(base_theme, rm.metric, paid_subq)
            start_idx = len(select_exprs)
            select_exprs.extend(exprs)
            metric_slices.append((rm, start_idx, len(exprs)))

        stmt = (
            select(*select_exprs)
            .select_from(from_clause)
            .where(*where_clauses)
            .group_by(date_expr)
            .limit(MAX_FETCH_ROWS + 1)
        )
        rows = runner(stmt)
        if len(rows) > MAX_FETCH_ROWS:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_LIMIT_EXCEEDED",
                    message=f"query exceeded maximum intermediate row budget ({MAX_FETCH_ROWS})",
                    retryable=False,
                )
            )

        accs: dict[str, dict[str, _MetricAcc]] = {
            rm.alias: {b_key: _MetricAcc(rm.metric.operator) for b_key, _ in time_buckets}
            for rm in resolved_metrics
        }
        total_accs: dict[str, _MetricAcc] = {rm.alias: _MetricAcc(rm.metric.operator) for rm in resolved_metrics}

        for row in rows:
            row_date = _to_date(row[0])
            if row_date is None:
                continue
            b_key, _ = bucket_key(row_date, grain)
            for rm, idx, width in metric_slices:
                primary = _to_decimal(row[idx])
                cnt = int(row[idx + 1]) if width == 2 and row[idx + 1] is not None else None
                if b_key in accs[rm.alias]:
                    accs[rm.alias][b_key].add(primary, cnt)
                total_accs[rm.alias].add(primary, cnt)

        values: dict[str, dict[str, Decimal | None]] = {}
        totals: dict[str, Decimal | None] = {}

        for rm in resolved_metrics:
            if rm.derived is not None and rm.denom_theme is not None and rm.denom_metric is not None:
                denom_rows = self._run_denominator_query(
                    rm.denom_theme, rm.denom_metric, scope, window, spec.time_field, runner
                )
                denom_accs = {b_key: _MetricAcc(rm.denom_metric.operator) for b_key, _ in time_buckets}
                denom_total = _MetricAcc(rm.denom_metric.operator)
                for d_row in denom_rows:
                    d_date = _to_date(d_row[0])
                    if d_date is None:
                        continue
                    d_bkey, _ = bucket_key(d_date, grain)
                    d_val = _to_decimal(d_row[1])
                    d_cnt = int(d_row[2]) if len(d_row) > 2 and d_row[2] is not None else None
                    if d_bkey in denom_accs:
                        denom_accs[d_bkey].add(d_val, d_cnt)
                    denom_total.add(d_val, d_cnt)
                bucket_ratios: dict[str, Decimal | None] = {}
                for b_key, _ in time_buckets:
                    num = accs[rm.alias][b_key].finalize()
                    den = denom_accs[b_key].finalize()
                    bucket_ratios[b_key] = (num / den) if (num is not None and den is not None and den > 0) else None
                values[rm.alias] = bucket_ratios
                num_tot = total_accs[rm.alias].finalize()
                den_tot = denom_total.finalize()
                totals[rm.alias] = (
                    (num_tot / den_tot) if (num_tot is not None and den_tot is not None and den_tot > 0) else None
                )
            else:
                values[rm.alias] = {b_key: accs[rm.alias][b_key].finalize() for b_key, _ in time_buckets}
                totals[rm.alias] = total_accs[rm.alias].finalize()

        return values, totals, len(rows)

    def _execute_time_grouped(
        self,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow,
        grain: AnalyticsTimeGrain,
        runner: Callable[[Any], Sequence[Any]],
        names: _PersonNameIndex | None,
    ) -> tuple[
        dict[str, dict[str, dict[str, _MetricAcc]]],
        dict[str, dict[str, Decimal | None]],
        dict[str, str],
        int,
    ]:
        assert spec.time_field is not None
        time_resolved = self._resolve_field(base_theme, spec.time_field)
        group_resolved = [self._resolve_field(base_theme, g) for g in spec.group_by]
        filter_paths = [self._resolve_field(base_theme, f.field) for f in spec.filters]
        from_clause, where_clauses, paid_subq = self._build_from_and_scope(
            base_theme, scope, [time_resolved, *group_resolved, *filter_paths], [rm.metric for rm in resolved_metrics]
        )
        where_clauses.extend(self._filter_clauses(base_theme, spec.filters, window_override=window))

        group_exprs = [self._dimension_expr(r) for r in group_resolved]
        time_col = self.column_expr(time_resolved.theme, time_resolved.dimension.column)
        date_expr = func.date(time_col)

        select_exprs: list[Any] = [*group_exprs, date_expr]
        metric_slices: list[tuple[_ResolvedMetric, int, int]] = []
        for rm in resolved_metrics:
            exprs = self._metric_select_exprs(base_theme, rm.metric, paid_subq)
            start_idx = len(select_exprs)
            select_exprs.extend(exprs)
            metric_slices.append((rm, start_idx, len(exprs)))

        stmt = (
            select(*select_exprs)
            .select_from(from_clause)
            .where(*where_clauses)
            .group_by(*group_exprs, date_expr)
            .limit(MAX_FETCH_ROWS + 1)
        )
        rows = runner(stmt)
        if len(rows) > MAX_FETCH_ROWS:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_LIMIT_EXCEEDED",
                    message=f"query exceeded maximum intermediate row budget ({MAX_FETCH_ROWS})",
                    retryable=False,
                )
            )

        n_groups = len(group_resolved)
        person_maps = _person_label_maps(group_resolved, rows, names)
        grouped: dict[str, dict[str, dict[str, _MetricAcc]]] = {}
        group_total_accs: dict[str, dict[str, _MetricAcc]] = {}
        group_labels: dict[str, str] = {}

        for row in rows:
            parts_key: list[str] = []
            parts_label: list[str] = []
            for idx, r in enumerate(group_resolved):
                k, lbl = _normalize_dim_value(row[idx], r.dimension, person_maps[idx])
                parts_key.append(k)
                parts_label.append(lbl)
            g_key = _composite_key(parts_key)
            group_labels.setdefault(g_key, " / ".join(parts_label))

            row_date = _to_date(row[n_groups])
            if row_date is None:
                continue
            b_key, _ = bucket_key(row_date, grain)

            if g_key not in grouped:
                grouped[g_key] = {rm.alias: {} for rm in resolved_metrics}
                group_total_accs[g_key] = {rm.alias: _MetricAcc(rm.metric.operator) for rm in resolved_metrics}

            for rm, idx, width in metric_slices:
                primary = _to_decimal(row[idx])
                cnt = int(row[idx + 1]) if width == 2 and row[idx + 1] is not None else None
                b_acc = grouped[g_key][rm.alias].setdefault(b_key, _MetricAcc(rm.metric.operator))
                b_acc.add(primary, cnt)
                group_total_accs[g_key][rm.alias].add(primary, cnt)

        group_totals = {
            g_key: {rm.alias: group_total_accs[g_key][rm.alias].finalize() for rm in resolved_metrics}
            for g_key in group_total_accs
        }
        return grouped, group_totals, group_labels, len(rows)

    def _run_categorical_or_total(
        self,
        *,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow | None,
        warnings: list[QueryWarning],
        names: _PersonNameIndex,
        runner: Callable[[Any], Sequence[Any]],
    ) -> CompiledAggregate:
        multiplier = 2 if spec.compare_period else 1
        if len(resolved_metrics) * multiplier > MAX_SERIES:
            raise CRMQueryExecutionError(
                QueryError(
                    code="QUERY_LIMIT_EXCEEDED",
                    message=f"query exceeds maximum {MAX_SERIES} series",
                    retryable=False,
                )
            )

        if not spec.group_by:
            cur_vals, raw_rows = self._execute_total(spec, base_theme, resolved_metrics, scope, window, runner)
            series = [
                AggregateSeries(
                    key=rm.alias,
                    label=rm.label,
                    metric_key=rm.alias,
                    value_format=rm.value_format,
                    role="primary",
                    buckets=[_make_bucket(_TOTAL_BUCKET[0], _TOTAL_BUCKET[1], cur_vals[rm.alias], rm.value_format)],
                )
                for rm in resolved_metrics
            ]
            comparisons: list[ComparisonDelta] = []
            if spec.compare_period is not None:
                if window is None or not window.is_closed:
                    raise CRMQueryExecutionError(
                        QueryError(
                            code="QUERY_INVALID",
                            message="compare_period requires a closed temporal window",
                            retryable=False,
                        )
                    )
                prev_window = shift_window(window, spec.compare_period)
                prev_vals, _ = self._execute_total(spec, base_theme, resolved_metrics, scope, prev_window, runner)
                comp_kind = _comparison_kind(spec.compare_period)
                for rm in resolved_metrics:
                    series.append(
                        AggregateSeries(
                            key=f"{rm.alias}__{spec.compare_period}",
                            label=f"{rm.label}（对比）",
                            metric_key=rm.alias,
                            value_format=rm.value_format,
                            role="comparison",
                            comparison_kind=comp_kind,
                            buckets=[
                                _make_bucket(_TOTAL_BUCKET[0], _TOTAL_BUCKET[1], prev_vals[rm.alias], rm.value_format)
                            ],
                        )
                    )
                    delta = self._build_delta(
                        rm.alias, rm.value_format, comp_kind, cur_vals[rm.alias], prev_vals[rm.alias]
                    )
                    if delta is not None:
                        comparisons.append(delta)
            return CompiledAggregate(
                series=series,
                comparisons=comparisons,
                warnings=warnings,
                actual_grain=None,
                window=window,
                row_count=raw_rows,
                empty=raw_rows == 0,
            )

        # Categorical / entity group_by without time axis.
        bucket_keys, bucket_labels, bucket_entity_refs, cur_by_bucket, cur_totals, raw_rows, truncated = (
            self._execute_categorical(spec, base_theme, resolved_metrics, scope, window, runner, names)
        )
        if truncated:
            cap = min(spec.top_n, MAX_BUCKETS) if spec.top_n is not None else MAX_BUCKETS
            warnings.append(
                QueryWarning(
                    code="RESULT_TRUNCATED",
                    message=f"分组结果超过上限，已截断保留前 {cap} 项",
                    resource=base_theme.key,
                )
            )

        series = [
            AggregateSeries(
                key=rm.alias,
                label=rm.label,
                metric_key=rm.alias,
                value_format=rm.value_format,
                role="primary",
                buckets=[
                    _make_bucket(
                        b_key,
                        bucket_labels[b_key],
                        cur_by_bucket[b_key][rm.alias],
                        rm.value_format,
                        entity_ref=bucket_entity_refs.get(b_key),
                    )
                    for b_key in bucket_keys
                ],
            )
            for rm in resolved_metrics
        ]
        comparisons = []
        if spec.compare_period is not None:
            if window is None or not window.is_closed:
                raise CRMQueryExecutionError(
                    QueryError(
                        code="QUERY_INVALID",
                        message="compare_period requires a closed temporal window",
                        retryable=False,
                    )
                )
            prev_window = shift_window(window, spec.compare_period)
            _, _, _, prev_by_bucket, prev_totals, _, _ = self._execute_categorical(
                spec, base_theme, resolved_metrics, scope, prev_window, runner, None
            )
            comp_kind = _comparison_kind(spec.compare_period)
            for rm in resolved_metrics:
                default_val = Decimal(0) if rm.metric.operator in ("count", "sum") else None
                series.append(
                    AggregateSeries(
                        key=f"{rm.alias}__{spec.compare_period}",
                        label=f"{rm.label}（对比）",
                        metric_key=rm.alias,
                        value_format=rm.value_format,
                        role="comparison",
                        comparison_kind=comp_kind,
                        buckets=[
                            _make_bucket(
                                b_key,
                                bucket_labels[b_key],
                                prev_by_bucket.get(b_key, {}).get(rm.alias, default_val),
                                rm.value_format,
                                entity_ref=bucket_entity_refs.get(b_key),
                            )
                            for b_key in bucket_keys
                        ],
                    )
                )
                delta = self._build_delta(
                    rm.alias, rm.value_format, comp_kind, cur_totals[rm.alias], prev_totals[rm.alias]
                )
                if delta is not None:
                    comparisons.append(delta)

        return CompiledAggregate(
            series=series,
            comparisons=comparisons,
            warnings=warnings,
            actual_grain=None,
            window=window,
            row_count=raw_rows,
            empty=raw_rows == 0 or not bucket_keys,
        )

    def _execute_total(
        self,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow | None,
        runner: Callable[[Any], Sequence[Any]],
    ) -> tuple[dict[str, Decimal | None], int]:
        filter_paths = [self._resolve_field(base_theme, f.field) for f in spec.filters]
        from_clause, where_clauses, paid_subq = self._build_from_and_scope(
            base_theme, scope, filter_paths, [rm.metric for rm in resolved_metrics]
        )
        where_clauses.extend(self._filter_clauses(base_theme, spec.filters, window_override=window))

        select_exprs: list[Any] = []
        metric_slices: list[tuple[_ResolvedMetric, int, int]] = []
        for rm in resolved_metrics:
            exprs = self._metric_select_exprs(base_theme, rm.metric, paid_subq)
            start_idx = len(select_exprs)
            select_exprs.extend(exprs)
            metric_slices.append((rm, start_idx, len(exprs)))

        stmt = select(*select_exprs).select_from(from_clause).where(*where_clauses)
        rows = runner(stmt)
        row = rows[0] if rows else None

        values: dict[str, Decimal | None] = {}
        for rm, idx, width in metric_slices:
            acc = _MetricAcc(rm.metric.operator)
            if row is not None:
                primary = _to_decimal(row[idx])
                cnt = int(row[idx + 1]) if width == 2 and row[idx + 1] is not None else None
                acc.add(primary, cnt)
            num_val = acc.finalize()

            if rm.derived is not None and rm.denom_theme is not None and rm.denom_metric is not None:
                denom_rows = self._run_denominator_query(
                    rm.denom_theme, rm.denom_metric, scope, window, None, runner
                )
                d_acc = _MetricAcc(rm.denom_metric.operator)
                if denom_rows:
                    d_row = denom_rows[0]
                    d_primary = _to_decimal(d_row[0])
                    d_cnt = int(d_row[1]) if len(d_row) > 1 and d_row[1] is not None else None
                    d_acc.add(d_primary, d_cnt)
                den_val = d_acc.finalize()
                values[rm.alias] = (
                    (num_val / den_val) if (num_val is not None and den_val is not None and den_val > 0) else None
                )
            else:
                values[rm.alias] = num_val

        return values, len(rows)

    def _execute_categorical(
        self,
        spec: CRMQuerySpec,
        base_theme: ThemeDefinition,
        resolved_metrics: list[_ResolvedMetric],
        scope: ScopeResolution,
        window: AggregateWindow | None,
        runner: Callable[[Any], Sequence[Any]],
        names: _PersonNameIndex | None,
    ) -> tuple[
        list[str],
        dict[str, str],
        dict[str, EntityRef],
        dict[str, dict[str, Decimal | None]],
        dict[str, Decimal | None],
        int,
        bool,
    ]:
        group_resolved = [self._resolve_field(base_theme, g) for g in spec.group_by]
        filter_paths = [self._resolve_field(base_theme, f.field) for f in spec.filters]
        from_clause, where_clauses, paid_subq = self._build_from_and_scope(
            base_theme, scope, [*group_resolved, *filter_paths], [rm.metric for rm in resolved_metrics]
        )
        where_clauses.extend(self._filter_clauses(base_theme, spec.filters, window_override=window))

        group_exprs = [self._dimension_expr(r) for r in group_resolved]
        select_exprs: list[Any] = [*group_exprs]
        metric_slices: list[tuple[_ResolvedMetric, int, int]] = []
        metric_order_expr: dict[str, Any] = {}
        for rm in resolved_metrics:
            exprs = self._metric_select_exprs(base_theme, rm.metric, paid_subq)
            start_idx = len(select_exprs)
            select_exprs.extend(exprs)
            metric_slices.append((rm, start_idx, len(exprs)))
            if rm.metric.operator == "avg":
                metric_order_expr[rm.alias] = case((exprs[1] > 0, exprs[0] / exprs[1]), else_=None)
            else:
                metric_order_expr[rm.alias] = exprs[0]

        order_clauses: list[Any] = []
        if spec.sorts and spec.sorts[0].field in metric_order_expr:
            sort_expr = metric_order_expr[spec.sorts[0].field]
            order_clauses.append(desc(sort_expr) if spec.sorts[0].direction == "desc" else asc(sort_expr))
        else:
            order_clauses.append(desc(metric_order_expr[resolved_metrics[0].alias]))
        order_clauses.extend(asc(expr) for expr in group_exprs)

        cap = min(spec.top_n, MAX_BUCKETS) if spec.top_n is not None else MAX_BUCKETS
        stmt = (
            select(*select_exprs)
            .select_from(from_clause)
            .where(*where_clauses)
            .group_by(*group_exprs)
            .order_by(*order_clauses)
            .limit(cap + 1)
        )
        rows = list(runner(stmt))
        truncated = len(rows) > cap
        if truncated:
            rows = rows[:cap]

        # Resolve entity references if any group_by dimension is an entity dimension.
        entity_dim_idx: int | None = None
        entity_target: ThemeDefinition | None = None
        for idx, r in enumerate(group_resolved):
            if r.dimension.kind == "entity" and r.dimension.entity is not None:
                entity_dim_idx = idx
                entity_target = self._registry.get(r.dimension.entity)
                break

        entity_map: dict[int, EntityRef] = {}
        if entity_dim_idx is not None and entity_target is not None:
            raw_ids = {int(row[entity_dim_idx]) for row in rows if row[entity_dim_idx] is not None}
            entity_map = self._load_entity_refs(entity_target, raw_ids, scope, runner)

        person_maps = _person_label_maps(group_resolved, rows, names)
        bucket_keys: list[str] = []
        bucket_labels: dict[str, str] = {}
        bucket_entity_refs: dict[str, EntityRef] = {}
        by_bucket: dict[str, dict[str, Decimal | None]] = {}
        total_accs: dict[str, _MetricAcc] = {rm.alias: _MetricAcc(rm.metric.operator) for rm in resolved_metrics}

        for row in rows:
            parts_key: list[str] = []
            parts_label: list[str] = []
            row_entity_ref: EntityRef | None = None
            for idx, r in enumerate(group_resolved):
                raw_val = row[idx]
                if idx == entity_dim_idx and raw_val is not None and int(raw_val) in entity_map:
                    ref = entity_map[int(raw_val)]
                    row_entity_ref = ref
                    parts_key.append(ref.public_id)
                    parts_label.append(ref.display_name)
                else:
                    k, lbl = _normalize_dim_value(raw_val, r.dimension, person_maps[idx])
                    parts_key.append(k)
                    parts_label.append(lbl)
            b_key = _composite_key(parts_key)
            if b_key not in by_bucket:
                bucket_keys.append(b_key)
                bucket_labels[b_key] = " / ".join(parts_label)
                if row_entity_ref is not None:
                    bucket_entity_refs[b_key] = row_entity_ref
                by_bucket[b_key] = {}

            for rm, idx, width in metric_slices:
                acc = _MetricAcc(rm.metric.operator)
                primary = _to_decimal(row[idx])
                cnt = int(row[idx + 1]) if width == 2 and row[idx + 1] is not None else None
                acc.add(primary, cnt)
                by_bucket[b_key][rm.alias] = acc.finalize()
                total_accs[rm.alias].add(primary, cnt)

        # Fill declared segments for a single segmented dimension when top_n is not restricting output.
        if len(group_resolved) == 1 and group_resolved[0].dimension.segments and spec.top_n is None:
            seg_dim = group_resolved[0].dimension
            ordered_keys: list[str] = []
            for seg_key, seg_label in seg_dim.segments:
                ordered_keys.append(seg_key)
                bucket_labels[seg_key] = seg_label
                if seg_key not in by_bucket:
                    by_bucket[seg_key] = {
                        rm.alias: (Decimal(0) if rm.metric.operator in ("count", "sum") else None)
                        for rm in resolved_metrics
                    }
            for existing_key in bucket_keys:
                if existing_key not in ordered_keys:
                    ordered_keys.append(existing_key)
            if not spec.sorts:
                bucket_keys = ordered_keys
            else:
                for seg_key in ordered_keys:
                    if seg_key not in bucket_keys:
                        bucket_keys.append(seg_key)

        totals = {rm.alias: total_accs[rm.alias].finalize() for rm in resolved_metrics}
        return bucket_keys, bucket_labels, bucket_entity_refs, by_bucket, totals, len(rows), truncated

    @staticmethod
    def _build_delta(
        metric_key: str,
        value_format: AnalyticsValueFormat,
        comp_kind: AnalyticsComparisonKind,
        cur_total: Decimal | None,
        prev_total: Decimal | None,
    ) -> ComparisonDelta | None:
        if cur_total is None or prev_total is None:
            return None
        absolute = cur_total - prev_total
        ratio = (absolute / prev_total) if prev_total != 0 else None
        return ComparisonDelta(
            metric_key=metric_key,
            comparison_kind=comp_kind,
            absolute=absolute,
            absolute_display=format_display(absolute, value_format),
            ratio=ratio,
            ratio_display=format_display(ratio, "ratio") if ratio is not None else None,
        )
