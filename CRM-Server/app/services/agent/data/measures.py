# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Generic measures over registered fields (ADR 0011 §3, CRM-292).

A measure is ``operator, field, rule``; a ratio is two measures over the same object divided per bucket.
The engine validates everything against the registry, materializes generic measures as synthetic metric
definitions, runs the existing aggregate compiler once per side, and does the ratio arithmetic on the
resulting series in ``Decimal``. The model never computes a number; it only names fields and operators.
"""

from __future__ import annotations

from contextlib import nullcontext
import math
import time
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4

from sqlalchemy import Select, func, select

from app.services.agent.bi.compiler import AggregateCompiler, AggregateWindow, CompiledAggregate
from app.services.agent.bi.executor import DEFAULT_QUERY_BUDGET_MS, readonly_connection, run_readonly_statement
from app.services.agent.bi.formatting import format_display, format_point_display
from app.services.agent.bi.relative_period import period_filters, resolve_period
from app.services.agent.bi.rule_registry import RULES, rule_clause, rule_definition
from app.services.agent.bi.scope_guard import resolve_scope, theme_visible
from app.services.agent.bi.semantic_registry import (
    DerivedMetric,
    MetricDefinition,
    SemanticRegistry,
    ThemeDefinition,
)
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    AggregateQuery,
    MeasureDefinition,
    MeasureResult,
    MeasureSpec,
    RatioSpec,
    ResolvedThreshold,
)
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator
from app.services.agent.query.schemas import (
    MAX_ANALYTICS_SPAN_DAYS,
    MAX_MONTHLY_TREND_SPAN_DAYS,
    AggregateBucket,
    AggregateSeries,
    AnalyticsComparisonKind,
    AnalyticsTimeWindow,
    ComparisonDelta,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    ProvenanceMetadata,
    QueryError,
    QueryErrorCode,
    QueryWarning,
    VerifyRoute,
)
from app.services.journey_metric_rules import JOURNEY_METRIC_DEFINITIONS
from app.utils.time import business_today

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from datetime import date

    from app.services.agent.bi.scope_guard import ScopeResolution
    from app.services.agent.bi.semantic_registry import DimensionDefinition, FieldDefinition
    from app.services.agent.data.contracts import ThresholdSpec
    from app.services.agent.query.schemas import (
        AnalyticsComparePeriod,
        AnalyticsTimeGrain,
        AnalyticsValueFormat,
    )
    from app.services.agent.tools.base import AgentToolContext

MAX_RATIO_GROUPS = 100
MAX_TOTAL_QUERIES = 8
THRESHOLD_CONFIRMED_SUFFIX = "门槛由你确认"
THRESHOLD_TEAM_SUFFIX = "门槛按团队登记口径"
_OPERATOR_WORDS = {"count": "去重计数", "sum": "合计", "avg": "平均值", "min": "最小值", "max": "最大值"}
_TEMPORAL_OPERATORS = frozenset({"gte", "lte", "between"})
_CATEGORY_OPERATORS = frozenset({"eq", "in", "not_in"})


def _reject(code: QueryErrorCode, message: str) -> CRMQueryExecutionError:
    return CRMQueryExecutionError(QueryError(code=code, message=message, retryable=False))


def _divide(numerator: Decimal | None, denominator: Decimal | None) -> Decimal | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def _sum(values: Iterable[Decimal | None]) -> Decimal:
    return sum((value for value in values if value is not None), Decimal(0))


def amount_label(value: Decimal) -> str:
    """``¥100万`` for round ten-thousands, otherwise the plain money display."""

    wan = Decimal(10_000)
    if value != 0 and value % wan == 0:
        return f"¥{(value / wan):g}万"
    return format_display(value, "money")


def _owns_time_field(theme: ThemeDefinition, key: str) -> bool:
    return theme.dimension(key) is not None or theme.field(key) is not None


# How a question names a relation column, mapped onto the registered key (see ``MeasureEngine._dimension``).
_DIMENSION_ALIASES = {"customer": "customer_id", "customer_name": "customer_id", "owner": "owner_id"}


def threshold_text(resource: str, threshold: ThresholdSpec, registry: SemanticRegistry = DATA_SEMANTIC_REGISTRY) -> str:
    """``合同金额 ≥ ¥100万`` or ``合同金额前 20%``: a threshold as a person reads it, named by the registry."""

    theme = registry.get(resource)
    field = theme.field(threshold.field) if theme is not None else None
    label = field.label if field is not None else threshold.field
    if threshold.gte is None:
        return f"{label}前 {float(threshold.top_fraction or 0):.0%}"
    return f"{label} ≥ {_bound_label(field.kind if field is not None else 'count', threshold.gte)}"


def validate_registered_query(query: AggregateQuery, registry: SemanticRegistry = DATA_SEMANTIC_REGISTRY) -> None:
    """Check a query against the registries without running it (CRM-306).

    The checks ``MeasureEngine.run`` applies before it compiles anything: the object has an aggregate theme,
    every measure side resolves to a registered field and rule, filters and groupings name registered fields
    or dimensions, and a threshold names a registered amount or count field. A caliber is checked this way
    when it is registered, so an approval can never point at something the query plane would refuse.
    """

    base = registry.get(query.resource)
    if base is None:
        raise _reject("QUERY_UNSUPPORTED", f"{query.resource} 没有登记聚合能力")
    engine = MeasureEngine(registry)
    materializer = _Materializer(base)
    sides = [
        *query.measures,
        *(ratio.numerator for ratio in query.ratios),
        *(ratio.denominator for ratio in query.ratios),
    ]
    for measure in sides:
        if measure.rule is not None and measure.rule not in RULES:
            raise _reject("QUERY_INVALID", f"口径规则已不再登记：{measure.rule}")
        try:
            materializer.define(measure, None)
        except ValueError as exc:
            # A rule retired after the approval is a registry lookup miss here, not a query refusal yet.
            raise _reject("QUERY_INVALID", f"口径规则已不再登记：{measure.rule}") from exc
    for flt in query.filters:
        engine._check_filter(base, flt)
    for key in query.group_by:
        engine._dimension(base, key)
    if query.threshold is not None:
        field = base.field(query.threshold.field)
        if field is None or not field.aggregable:
            raise _reject("QUERY_INVALID", f"{base.key} 没有登记金额或数量字段：{query.threshold.field}")


def mark_registered_threshold(result: MeasureResult) -> MeasureResult:
    """The same numbers with the threshold's source named as the team's registered caliber (CRM-306).

    The engine writes「门槛由你确认」when it resolves a threshold, which is true for a click and for a saved
    preference; a caliber the admin registered is neither, so its definitions and the provenance line say so.
    """

    definitions = [
        item.model_copy(
            update={"definition": item.definition.replace(THRESHOLD_CONFIRMED_SUFFIX, THRESHOLD_TEAM_SUFFIX)}
        )
        for item in result.definitions
    ]
    provenance = result.provenance
    if provenance is not None and provenance.metric_definition:
        provenance = provenance.model_copy(
            update={
                "metric_definition": provenance.metric_definition.replace(
                    THRESHOLD_CONFIRMED_SUFFIX, THRESHOLD_TEAM_SUFFIX
                )
            }
        )
    return result.model_copy(update={"definitions": definitions, "provenance": provenance})


class MeasureEngine:
    """Validate, compile, execute and explain generic measures for one object."""

    def __init__(
        self,
        registry: SemanticRegistry = DATA_SEMANTIC_REGISTRY,
        runner: Callable[[Any, int], Sequence[Any]] | None = None,
    ) -> None:
        self._registry = registry
        self._compiler = AggregateCompiler(registry)
        self._runner = runner

    def run(self, query: AggregateQuery, context: AgentToolContext) -> MeasureResult:
        base = self._registry.get(query.resource)
        if base is None:
            raise _reject("QUERY_UNSUPPORTED", f"{query.resource} 没有登记聚合能力")
        if not theme_visible(context, base):
            raise _reject("PERMISSION_DENIED", f"聚合 {base.key} 需要 {base.own_permission_text}")

        budget_ms = self._budget_ms(context)
        query = self._canonicalize_query(base, query)

        # A registered derived metric (回款率) is computed by the semantic-layer compiler, which knows its
        # numerator and its cross-theme denominator; the materializer only knows plain measures and would
        # otherwise append the same key as a synthetic metric and trip the registry's duplicate check.
        derived = [item for item in (base.derived_metric(measure.key) for measure in query.measures) if item]
        plain_measures = [measure for measure in query.measures if base.derived_metric(measure.key) is None]
        today = business_today()
        time_field, filters = self._bind_period(base, query, today, self._denominator_themes(base, derived))
        self._validate_shape(base, query, time_field, filters)
        self._check_field_access(base, query, filters, context)

        materializer = _Materializer(base)
        derived_defs: list[MetricDefinition] = []
        for item in derived:
            numerator = base.metric(item.numerator)
            assert numerator is not None
            derived_defs.append(
                MetricDefinition(
                    key=item.key,
                    label=item.label,
                    # The policy matches a derived metric's operator/field against its numerator's.
                    operator=numerator.operator,
                    field=numerator.field,
                    value_format=item.value_format,
                    definition=item.definition,
                )
            )
        for measure in plain_measures:
            materializer.define(measure, threshold=None)
        for ratio in query.ratios:
            materializer.define(ratio.numerator, None)
            materializer.define(ratio.denominator, None)

        # Every side shares group_by, filters and time axis, so one probe spec names every joined theme.
        probe = self._spec(query, filters, time_field, [*materializer.definitions.values(), *derived_defs], None)
        involved = self._compiler.involved_themes(probe)
        scope = resolve_scope(context, base, involved, query.scope)
        if query.ratios:
            universe_rule = materializer.definitions[query.ratios[0].denominator.key].base_rule
        elif plain_measures:
            rules = {materializer.definitions[measure.key].base_rule for measure in plain_measures}
            universe_rule = next(iter(rules)) if len(rules) == 1 else None
        else:
            universe_rule = None

        executed: list[CRMQuerySpec] = []
        series: list[AggregateSeries] = []
        comparisons: list[ComparisonDelta] = []
        warnings: list[QueryWarning] = []
        window = None
        row_count = 0
        grain = query.time_grain

        conn_cm = nullcontext(None) if self._runner is not None else readonly_connection(context.db)
        with conn_cm as active_conn:
            def _exec(stmt: Select[Any]) -> Sequence[Any]:
                if self._runner is not None:
                    return self._runner(stmt, budget_ms)
                return run_readonly_statement(context.db, stmt, budget_ms=budget_ms, conn=active_conn)

            # Resolve threshold BEFORE finalizing synthetic metric definitions so compiler inputs are never stale.
            threshold = self._resolve_threshold(base, query, filters, scope, universe_rule, self._compiler, _exec)
            definitions = [materializer.redefine(measure, threshold) for measure in plain_measures]
            for ratio in query.ratios:
                materializer.redefine(ratio.numerator, threshold)
                definitions.append(materializer.define_ratio(ratio, threshold))

            def run_side(metric_keys: list[str], side_filters: list[CRMFilter], top_n: int | None) -> CompiledAggregate:
                # The cap counts side statements only; a threshold's two pre-statements are budgeted separately.
                if len(executed) >= MAX_TOTAL_QUERIES:
                    raise _reject("QUERY_LIMIT_EXCEEDED", f"一次聚合最多执行 {MAX_TOTAL_QUERIES} 条查询")
                metrics = [materializer.definitions[key] for key in metric_keys]
                spec = self._spec(query, side_filters, time_field, metrics, top_n)
                executed.append(spec)
                return self._compiler.run(spec, scope, _exec, extra_metrics=materializer.synthetic)

            threshold_filters = (
                [CRMFilter(field=threshold.field, operator="gte", value=_json_number(threshold.gte))]
                if threshold is not None
                else []
            )
            if derived:
                # One statement for every derived metric; the compiler resolves numerator and denominator themes.
                if len(executed) >= MAX_TOTAL_QUERIES:
                    raise _reject("QUERY_LIMIT_EXCEEDED", f"一次聚合最多执行 {MAX_TOTAL_QUERIES} 条查询")
                spec = self._spec(query, filters, time_field, derived_defs, query.top_n)
                executed.append(spec)
                compiled = self._compiler.run(spec, scope, _exec)
                series.extend(compiled.series)
                comparisons.extend(compiled.comparisons)
                warnings.extend(compiled.warnings)
                definitions.extend(
                    MeasureDefinition(key=item.key, label=item.label[:60], definition=item.definition)
                    for item in derived
                )
                window, row_count, grain = compiled.window, compiled.row_count, compiled.actual_grain
            if plain_measures:
                plain_filters = [*filters, *threshold_filters]
                compiled = run_side([measure.key for measure in plain_measures], plain_filters, query.top_n)
                series.extend(compiled.series)
                comparisons.extend(compiled.comparisons)
                warnings.extend(compiled.warnings)
                window = window or compiled.window
                row_count = max(row_count, compiled.row_count)
                grain = compiled.actual_grain
            for ratio in query.ratios:
                numerator_filters = [*filters, *ratio.numerator_filters, *threshold_filters]
                num = run_side([ratio.numerator.key], numerator_filters, None)
                den = run_side([ratio.denominator.key], filters, None)
                ratio_series, ratio_delta, truncated = self._ratio_series(ratio, num, den, query.compare_period)
                if query.top_n is not None and len(ratio_series[0].buckets) > query.top_n:
                    ratio_series = self._trim_series(ratio_series, query.top_n)
                    truncated = True
                if truncated:
                    warnings.append(
                        QueryWarning(
                            code="RESULT_TRUNCATED",
                            message=f"分组结果超过上限，已截断保留前 {query.top_n or MAX_RATIO_GROUPS} 项",
                            resource=query.resource,
                        )
                    )
                series.extend(ratio_series)
                if ratio_delta is not None:
                    comparisons.append(ratio_delta)
                window = window or num.window
                row_count = max(row_count, num.row_count)

        empty = not series or all(bucket.value is None for item in series for bucket in item.buckets)
        provenance = self._provenance(query, base, definitions, window, grain, scope)
        return MeasureResult(
            query_id=f"qry_{uuid4().hex}",
            resource=query.resource,
            status="EMPTY" if empty else "SUCCESS",
            series=series,
            comparisons=comparisons,
            definitions=definitions,
            provenance=provenance,
            resolved_threshold=threshold,
            warnings=warnings,
            executed_queries=executed,
        )
    def _spec(
        self,
        query: AggregateQuery,
        filters: list[CRMFilter],
        time_field: str | None,
        metrics: list[MetricDefinition],
        top_n: int | None,
    ) -> CRMQuerySpec:
        return CRMQuerySpec(
            resource=query.resource,
            projection=[*query.group_by, *(metric.key for metric in metrics)],
            filters=filters,
            sorts=query.sorts,
            metrics=[CRMMetric(key=metric.key, operator=metric.operator, field=metric.field) for metric in metrics],
            group_by=query.group_by,
            scope=query.scope,
            time_grain=query.time_grain,
            time_field=time_field if (query.time_grain or query.compare_period) else None,
            compare_period=query.compare_period,
            top_n=top_n,
        )

    # ---------------------------------------------------------------- validation

    def _budget_ms(self, context: AgentToolContext) -> int:
        if context.deadline_at is None:
            return DEFAULT_QUERY_BUDGET_MS
        remaining = int((context.deadline_at - time.monotonic()) * 1000)
        if remaining <= 0:
            raise _reject("UPSTREAM_TIMEOUT", "查询预算已用尽")
        return min(DEFAULT_QUERY_BUDGET_MS, remaining)

    def _bind_period(
        self,
        base: ThemeDefinition,
        query: AggregateQuery,
        today: date,
        denominator_themes: tuple[ThemeDefinition, ...] = (),
    ) -> tuple[str | None, list[CRMFilter]]:
        if query.period is None:
            return query.time_field, list(query.filters)
        target = query.time_field or base.business_date
        if target is None:
            raise _reject("QUERY_INVALID", f"{base.key} 没有登记业务日期，请指定时间字段")
        if denominator_themes and not all(_owns_time_field(theme, target) for theme in denominator_themes):
            # 回款率 divides payments by contracts: the period must be a date both themes own, and the
            # dashboard's parity case registers that as created_time. The model naming the theme's own
            # default date is the same as naming none; any other date the denominator lacks is refused
            # with the dates that work, never reinterpreted.
            if (query.time_field is not None and query.time_field != base.business_date) or not all(
                _owns_time_field(theme, "created_time") for theme in (base, *denominator_themes)
            ):
                shared = sorted(base.temporal_fields.intersection(*(t.temporal_fields for t in denominator_themes)))
                raise _reject(
                    "QUERY_INVALID",
                    f"回款率的时间范围要按两个对象都有的日期统计，可用：{'、'.join(shared)}",
                )
            target = "created_time"
        start, end = resolve_period(query.period, today)
        # The server-owned period replaces any model date on the same field (CRM-286).
        filters = [flt for flt in query.filters if flt.field != target]
        filters.extend(period_filters(target, start, end))
        return target, filters

    def _denominator_themes(self, base: ThemeDefinition, derived: list[DerivedMetric]) -> tuple[ThemeDefinition, ...]:
        """The other themes whose metrics the derived ratios divide by."""

        themes = []
        for item in derived:
            owner = self._registry.metric_owner(item.denominator)
            if owner is not None and owner[0].key != base.key:
                themes.append(owner[0])
        return tuple(themes)

    def _canonical_dimension_key(self, base: ThemeDefinition, key: str) -> str:
        if "." in key or base.dimension(key) is not None:
            return key
        alias = _DIMENSION_ALIASES.get(key)
        if alias is not None and base.dimension(alias) is not None:
            return alias
        if key in {"customer_id", "customer_name"} and base.dimension("customer") is not None:
            return "customer"
        return key

    def _canonicalize_query(self, base: ThemeDefinition, query: AggregateQuery) -> AggregateQuery:
        group_by = [self._canonical_dimension_key(base, key) for key in query.group_by]
        filters = [
            flt.model_copy(update={"field": self._canonical_dimension_key(base, flt.field)}) for flt in query.filters
        ]
        measure_keys = {m.key for m in query.measures} | {r.key for r in query.ratios}
        sorts = [
            sort.model_copy(
                update={
                    "field": sort.field
                    if sort.field in measure_keys
                    else self._canonical_dimension_key(base, sort.field)
                }
            )
            for sort in query.sorts
        ]
        ratios = [
            ratio.model_copy(
                update={
                    "numerator_filters": [
                        flt.model_copy(update={"field": self._canonical_dimension_key(base, flt.field)})
                        for flt in ratio.numerator_filters
                    ]
                }
            )
            for ratio in query.ratios
        ]
        time_field = self._canonical_dimension_key(base, query.time_field) if query.time_field is not None else None
        return query.model_copy(
            update={
                "group_by": group_by,
                "filters": filters,
                "sorts": sorts,
                "ratios": ratios,
                "time_field": time_field,
            }
        )

    def _validate_shape(
        self, base: ThemeDefinition, query: AggregateQuery, time_field: str | None, filters: list[CRMFilter]
    ) -> None:
        for flt in filters:
            self._check_filter(base, flt)
        for ratio in query.ratios:
            for flt in ratio.numerator_filters:
                self._check_filter(base, flt)
        for key in query.group_by:
            self._dimension(base, key)
        if len(set(query.group_by)) != len(query.group_by):
            raise _reject("QUERY_INVALID", "group_by 维度不能重复")
        if any(self._dimension(base, key).kind == "entity" for key in query.group_by) and query.top_n is None:
            raise _reject("QUERY_INVALID", "按对象分组时必须指定 top_n")
        if query.top_n is not None and not query.group_by:
            raise _reject("QUERY_INVALID", "top_n 需要同时指定 group_by")
        output_fields = {*query.group_by, *(m.key for m in query.measures), *(r.key for r in query.ratios)}
        for sort in query.sorts:
            if sort.field not in output_fields:
                raise _reject("QUERY_INVALID", f"排序字段必须是分组或度量：{sort.field}")
        if query.time_grain is None and query.compare_period is None:
            if time_field is not None and query.period is None and time_field not in {f.field for f in filters}:
                raise _reject("QUERY_INVALID", "time_field 只在 time_grain 或 compare_period 时使用")
            return
        if time_field is None:
            raise _reject("QUERY_INVALID", "time_grain 和 compare_period 需要时间字段")
        dimension = self._dimension(base, time_field)
        if dimension.kind != "temporal":
            raise _reject("QUERY_INVALID", f"time_field 必须是 {base.key} 的时间维度：{time_field}")
        window_filters = [flt for flt in filters if flt.field == time_field]
        closed = (
            any(flt.operator == "between" for flt in window_filters)
            or {flt.operator for flt in window_filters} >= _TEMPORAL_OPERATORS
        )
        if not closed:
            raise _reject("QUERY_INVALID", f"时间轴需要 {time_field} 上的闭区间")
        limit = MAX_MONTHLY_TREND_SPAN_DAYS if query.time_grain == "month" else MAX_ANALYTICS_SPAN_DAYS
        self._check_span(time_field, window_filters, limit)

    def _check_span(self, field: str, window_filters: list[CRMFilter], limit: int) -> None:
        parse = QueryPolicyValidator._parse_temporal
        try:
            between = next((f for f in window_filters if f.operator == "between"), None)
            if between is not None and isinstance(between.value, list) and len(between.value) == 2:
                starts, ends = parse(field, between.value[0], "between"), parse(field, between.value[1], "between")
            else:
                lower = [parse(field, f.value, "gte") for f in window_filters if f.operator == "gte"]
                upper = [parse(field, f.value, "lte") for f in window_filters if f.operator == "lte"]
                if not lower or not upper:
                    return
                starts, ends = max(lower), min(upper)
        except QueryPolicyError as exc:
            raise _reject("QUERY_INVALID", f"时间范围无效：{field}") from exc
        if starts > ends:
            raise _reject("QUERY_INVALID", "时间范围起点不能晚于终点")
        if (ends - starts).days > limit:
            raise _reject("QUERY_LIMIT_EXCEEDED", f"时间范围超过 {limit} 天")

    @staticmethod
    def _check_field_access(
        base: ThemeDefinition, query: AggregateQuery, filters: list[CRMFilter], context: AgentToolContext
    ) -> None:
        """A field guarded by its own view permission may not be aggregated, filtered or thresholded without it."""
        codes = frozenset(context.permission_codes)
        measures = [
            *query.measures,
            *(ratio.numerator for ratio in query.ratios),
            *(ratio.denominator for ratio in query.ratios),
        ]
        referenced = [measure.field for measure in measures if measure.field is not None]
        referenced += [flt.field for flt in filters if base.dimension(flt.field) is None]
        if query.threshold is not None:
            referenced.append(query.threshold.field)
        for key in dict.fromkeys(referenced):
            field = base.field(key)
            if field is None or not field.view_codes or field.view_codes & codes:
                continue
            raise _reject(
                "PERMISSION_DENIED",
                f"按{field.label}计算或筛选需要 {' 或 '.join(sorted(field.view_codes))}",
            )

    def _dimension(self, base: ThemeDefinition, key: str) -> DimensionDefinition:
        if "." in key:
            resolved = self._registry.resolve_path(base.key, key)
            dimension = resolved.target.dimension(resolved.field) if resolved is not None else None
        else:
            dimension = base.dimension(key)
        if dimension is None:
            # 「按客户 / 按负责人」 is how the question names the owner column; the registered key is the id column.
            alias = _DIMENSION_ALIASES.get(key)
            if alias is not None:
                dimension = base.dimension(alias)
        if dimension is None:
            available = "、".join(item.key for item in base.dimensions)
            raise _reject("QUERY_INVALID", f"{base.key} 没有登记维度：{key}；可用维度：{available}")
        return dimension

    def _check_filter(self, base: ThemeDefinition, flt: CRMFilter) -> None:
        dimension = None
        if "." in flt.field or base.dimension(flt.field) is not None:
            dimension = self._dimension(base, flt.field)
        if dimension is not None:
            allowed = _TEMPORAL_OPERATORS if dimension.kind == "temporal" else _CATEGORY_OPERATORS
            if flt.operator not in allowed:
                raise _reject("QUERY_INVALID", f"{flt.field} 不支持算子 {flt.operator}")
            return
        field = base.field(flt.field)
        if field is None or not field.aggregable or flt.operator not in field.filter_ops:
            raise _reject("QUERY_INVALID", f"{base.key} 没有可筛选的登记字段：{flt.field}")
        if field.kind in {"amount", "count"}:
            self._check_numeric_value(base, field.key, flt)

    @staticmethod
    def _check_numeric_value(base: ThemeDefinition, key: str, flt: CRMFilter) -> None:
        """「¥100万」 is how the question writes an amount; the filter takes the plain number, else refuse.

        The SQL compiler converts these values with ``Decimal(...)``; a string it cannot convert used to
        surface as INTERNAL_ERROR and kill the whole aggregate (CRM-290 TC2906).
        """

        values = flt.value if isinstance(flt.value, list) else [flt.value]
        for value in values:
            if value is None or isinstance(value, bool):
                continue
            try:
                Decimal(str(value))
            except (InvalidOperation, ValueError):
                field = base.field(key)
                label = field.label if field is not None else key
                raise _reject("QUERY_INVALID", f"{label} 的筛选值要是纯数字（不要带 ¥、万 等单位）：{value}") from None

    # --------------------------------------------------------------- threshold

    def _resolve_threshold(
        self,
        base: ThemeDefinition,
        query: AggregateQuery,
        filters: list[CRMFilter],
        scope: ScopeResolution,
        universe_rule: str | None,
        compiler: AggregateCompiler,
        _exec: Callable[[Select[Any]], Sequence[Any]],
    ) -> ResolvedThreshold | None:
        spec = query.threshold
        if spec is None:
            return None
        field = base.field(spec.field)
        if field is None or not field.aggregable:
            raise _reject("QUERY_INVALID", f"{base.key} 没有登记金额或数量字段：{spec.field}")
        bound = _bound_label(field.kind, spec.gte) if spec.gte is not None else None
        if spec.gte is not None and bound is not None:
            return ResolvedThreshold(field=spec.field, gte=spec.gte, label=f"{field.label}≥{bound}")
        assert spec.top_fraction is not None
        # The universe obeys the same joins and scope as the sides, so a filter on a related object applies here too.
        threshold_path = compiler._resolve_field(base, spec.field)
        resolved_paths = [compiler._resolve_field(base, flt.field) for flt in filters]
        if threshold_path not in resolved_paths:
            resolved_paths = [*resolved_paths, threshold_path]
        from_clause, where, _paid = compiler._build_from_and_scope(base, scope, resolved_paths, [])
        col = compiler.column_expr(base, field.column)
        where = [*where, col.is_not(None), *compiler._filter_clauses(base, filters)]
        if universe_rule is not None:
            where.append(rule_clause(universe_rule))
        total = _exec(select(func.count(col)).select_from(from_clause).where(*where))
        count = int(total[0][0]) if total else 0
        if count == 0:
            raise _reject("QUERY_EMPTY", "当前范围内没有可用于计算门槛的记录")
        keep = max(1, math.ceil(count * float(spec.top_fraction)))
        if keep > 1:
            rows = _exec(
                select(col).select_from(from_clause).where(*where).order_by(col.desc()).limit(1).offset(keep - 1)
            )
        else:
            rows = _exec(select(func.max(col)).select_from(from_clause).where(*where))
        if not rows or rows[0][0] is None:
            raise _reject("QUERY_EMPTY", "当前范围内没有可用于计算门槛的记录")
        value = Decimal(str(rows[0][0]))
        noun = "金额" if field.kind == "amount" else field.label
        return ResolvedThreshold(
            field=spec.field,
            gte=value,
            label=f"{noun}前 {int(spec.top_fraction * 100)}%（≥{_bound_label(field.kind, value)}）",
            from_top_fraction=spec.top_fraction,
        )

    # ------------------------------------------------------------------ ratio

    def _ratio_series(
        self,
        ratio: RatioSpec,
        numerator: CompiledAggregate,
        denominator: CompiledAggregate,
        compare_period: AnalyticsComparePeriod | None,
    ) -> tuple[list[AggregateSeries], ComparisonDelta | None, bool]:
        series: list[AggregateSeries] = []
        totals: dict[str, tuple[Decimal, Decimal]] = {}
        truncated = False
        roles = ("primary", "comparison") if compare_period is not None else ("primary",)
        for role in roles:
            num_series = next((s for s in numerator.series if s.role == role), None)
            den_series = next((s for s in denominator.series if s.role == role), None)
            if num_series is None or den_series is None:
                continue
            # The denominator names the universe of groups; a group with no numerator rows is a true zero
            # for count/sum numerators, so「没有大合同的行业」reads 0% rather than a missing bucket.
            num_by_key = {bucket.key: bucket for bucket in num_series.buckets}
            zero_fills = ratio.numerator.operator in ("count", "sum")
            buckets = []
            for den_bucket in den_series.buckets:
                num_bucket = num_by_key.get(den_bucket.key)
                numerator_value = num_bucket.value if num_bucket is not None else (Decimal(0) if zero_fills else None)
                value = _divide(numerator_value, den_bucket.value)
                buckets.append(
                    AggregateBucket(
                        key=den_bucket.key,
                        label=den_bucket.label,
                        value=value,
                        display=_ratio_display(value),
                        entity_ref=den_bucket.entity_ref,
                    )
                )
            series.append(
                AggregateSeries(
                    key=ratio.key if role == "primary" else f"{ratio.key}__{compare_period}",
                    label=ratio.label if role == "primary" else f"{ratio.label}（对比）",
                    metric_key=ratio.key,
                    value_format="ratio",
                    role=cast("Any", role),
                    comparison_kind=num_series.comparison_kind if role == "comparison" else None,
                    buckets=buckets,
                )
            )
            totals[role] = (_sum(b.value for b in num_series.buckets), _sum(b.value for b in den_series.buckets))
            truncated = truncated or len(buckets) > MAX_RATIO_GROUPS
        delta = None
        if "primary" in totals and "comparison" in totals:
            current, previous = _divide(*totals["primary"]), _divide(*totals["comparison"])
            if current is not None and previous is not None:
                kind: AnalyticsComparisonKind = "year_over_year" if compare_period == "yoy" else "previous_period"
                change = (current - previous) / previous if previous != 0 else None
                delta = ComparisonDelta(
                    metric_key=ratio.key,
                    comparison_kind=kind,
                    absolute=current - previous,
                    absolute_display=format_point_display(current - previous),
                    ratio=change,
                    ratio_display=format_display(change, "ratio") if change is not None else None,
                )
        return series, delta, truncated

    def _trim_series(self, series: list[AggregateSeries], top_n: int) -> list[AggregateSeries]:
        ranked = sorted(
            series[0].buckets,
            key=lambda bucket: (bucket.value is None, -(bucket.value or Decimal(0)), bucket.key),
        )
        keep = {bucket.key for bucket in ranked[:top_n]}
        return [item.model_copy(update={"buckets": [b for b in item.buckets if b.key in keep]}) for item in series]

    # -------------------------------------------------------------- provenance

    def _provenance(
        self,
        query: AggregateQuery,
        theme: ThemeDefinition,
        definitions: list[MeasureDefinition],
        window: AggregateWindow | None,
        grain: AnalyticsTimeGrain | None,
        scope: ScopeResolution,
    ) -> ProvenanceMetadata:
        text = "；".join(f"{item.label}：{item.definition}" for item in definitions)
        time_window = None
        if (
            window is not None
            and window.is_closed
            and window.start is not None
            and window.end_inclusive_date is not None
        ):
            start_day, end_day = window.start.date(), window.end_inclusive_date
            time_window = AnalyticsTimeWindow(
                start=start_day,
                end=end_day,
                grain=grain or ("day" if (end_day - start_day).days <= MAX_ANALYTICS_SPAN_DAYS else "month"),
                label=f"{start_day.isoformat()} 至 {end_day.isoformat()}"[:50],
            )
        route_query: dict[str, str] = {"scope": scope.verify_route_scope(theme.key)}
        if window is not None:
            route_query["time_field"] = window.field[:64]
            if window.start is not None:
                route_query["start"] = window.start.date().isoformat()
            if window.end_inclusive_date is not None:
                route_query["end"] = window.end_inclusive_date.isoformat()
        for flt in query.filters:
            if len(route_query) >= 20:
                break
            if flt.operator == "eq" and flt.value is not None:
                route_query[flt.field[:64]] = str(flt.value)[:500]
            elif flt.operator == "in" and isinstance(flt.value, list):
                route_query[flt.field[:64]] = ",".join(str(item) for item in flt.value)[:500]
        return ProvenanceMetadata(
            metric_definition=text[:500],
            time_window=time_window,
            scope_label=scope.effective_scope_label,
            scope_clipped=scope.scope_clipped,
            scope_clip_reason=scope.clip_reason,
            verify_route=VerifyRoute(name=theme.verify_route_name, query=route_query),
        )


def _ratio_display(value: Decimal | None) -> str | None:
    return format_display(value, "ratio") if value is not None else None


def _bound_label(kind: str, value: Decimal) -> str:
    """Money thresholds read as ``¥100万``; count thresholds as plain numbers."""

    return amount_label(value) if kind == "amount" else f"{value:g}"


def _json_number(value: Decimal) -> int | float:
    """CRMFilter values are JSON: a Decimal travels as an int when whole, else as a float."""

    if value == value.to_integral_value():
        return int(value)
    return float(value)


class _Materializer:
    """Turns generic measures into synthetic metric definitions passed directly to AggregateCompiler."""

    def __init__(self, base: ThemeDefinition) -> None:
        self.base = base
        # Every measure key the query may run, named or synthetic; synthetic ones are passed via extra_metrics.
        self.definitions: dict[str, MetricDefinition] = {}
        self.synthetic: dict[str, MetricDefinition] = {}

    def define(self, measure: MeasureSpec, threshold: ResolvedThreshold | None) -> MeasureDefinition:
        existing = self.definitions.get(measure.key)
        if existing is not None:
            return MeasureDefinition(key=existing.key, label=existing.label, definition=existing.definition)
        column = self._column(measure)
        named = self.base.metric(measure.key)
        if named is not None:
            if (measure.operator, column) != (named.operator, named.field):
                raise _reject("QUERY_INVALID", f"{measure.key} 已是登记指标，请直接使用其口径")
            definition = named
        else:
            definition = self._synthetic_definition(measure, column, threshold)
            self.synthetic[measure.key] = definition
        self.definitions[measure.key] = definition
        return MeasureDefinition(key=definition.key, label=definition.label, definition=definition.definition)

    def redefine(self, measure: MeasureSpec, threshold: ResolvedThreshold | None) -> MeasureDefinition:
        """Same measure, now with the resolved threshold in its caliber text."""
        existing = self.definitions[measure.key]
        column = self._column(measure)
        if measure.key in self.synthetic:
            definition = self._synthetic_definition(measure, column, threshold)
            self.synthetic[measure.key] = definition
            self.definitions[measure.key] = definition
            return MeasureDefinition(key=definition.key, label=definition.label, definition=definition.definition)
        if threshold is not None:
            text = f"{existing.definition}（{threshold.label}）；{THRESHOLD_CONFIRMED_SUFFIX}"
            return MeasureDefinition(key=existing.key, label=existing.label, definition=text[:300])
        return MeasureDefinition(key=existing.key, label=existing.label, definition=existing.definition)

    def define_ratio(self, ratio: RatioSpec, threshold: ResolvedThreshold | None) -> MeasureDefinition:
        numerator, denominator = self.definitions[ratio.numerator.key], self.definitions[ratio.denominator.key]
        text = f"{ratio.label}：{numerator.definition} / {denominator.definition}"
        if threshold is not None:
            text = f"{text}；{THRESHOLD_CONFIRMED_SUFFIX}"
        return MeasureDefinition(key=ratio.key, label=ratio.label, definition=text[:300])
    def _column(self, measure: MeasureSpec) -> str | None:
        if measure.field is None:
            if measure.operator != "count":
                raise _reject("QUERY_INVALID", f"{measure.operator} 需要指定字段")
            return None
        field = self.base.field(measure.field)
        # ``count`` over a column is a distinct count and may name any registered column (a relation too);
        # sum/avg/min/max need an amount or count column.
        if field is None or (measure.operator != "count" and not field.aggregable):
            available = "、".join(item.key for item in self.base.fields if item.aggregable)
            raise _reject(
                "QUERY_INVALID", f"{self.base.key} 没有登记可聚合字段：{measure.field}；可聚合的字段：{available}"
            )
        return field.column

    def _synthetic_definition(
        self, measure: MeasureSpec, column: str | None, threshold: ResolvedThreshold | None
    ) -> MetricDefinition:
        field: FieldDefinition | None = None
        value_format: AnalyticsValueFormat = "number"
        if column is None:
            text, label = f"{self.base.label}数量", f"{self.base.label}数"
        else:
            field = next(item for item in self.base.fields if item.column == column)
            value_format = "money" if field.kind == "amount" else "number"
            word = _OPERATOR_WORDS[measure.operator]
            text = f"{field.label}去重计数" if measure.operator == "count" else f"{field.label}{word}"
            label = f"{field.label}数" if measure.operator == "count" else f"{field.label}{word}"
            caliber = JOURNEY_METRIC_DEFINITIONS.get(field.key)
            if caliber is not None and measure.operator != "count":
                # A derived journey field's caliber is registered once; the caption names it instead of echoing
                # the label back (「待回款金额合计：待回款金额合计」 told the reader nothing).
                text = f"各旅程{field.label}的{word}；{field.label}：{caliber}"
            if measure.operator == "count" and field.kind == "relation":
                text, label = f"去重{field.label}数", f"{field.label}数"
        if measure.rule is not None:
            if measure.rule not in RULES:
                # A rule key the model made up (often a metric key) is a refused query, never a server fault.
                raise _reject("QUERY_INVALID", f"口径规则没有登记：{measure.rule}；可用的规则：{'、'.join(RULES)}")
            rule = rule_definition(measure.rule)
            if self.base.key not in rule.applies_to:
                raise _reject("QUERY_INVALID", f"口径规则 {rule.label} 不适用于{self.base.label}")
            text = rule.definition if column is None else f"{rule.label}的{text}"
            label = f"{rule.label}{label}"
        if threshold is not None and (measure.field == threshold.field or measure.field is None):
            text = f"{text}（{threshold.label}）"
        return MetricDefinition(
            key=measure.key,
            label=(measure.label or label)[:60],
            operator=measure.operator,
            value_format=value_format,
            definition=text[:300],
            field=column,
            base_rule=cast("Any", measure.rule),
        )
