"""Read-only BI analytics executor with timeout guardrails, provenance, and audit logging."""
# ruff: noqa: RUF001

from __future__ import annotations

import logging
from contextlib import contextmanager
import time
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from app.services.agent.bi.compiler import AggregateCompiler, AggregateWindow, _comparison_kind, _composite_key
from app.services.agent.bi.scope_guard import ScopeResolution, resolve_scope
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator, is_analytics_spec
from app.services.agent.query.schemas import (
    MAX_ANALYTICS_SPAN_DAYS,
    AnalyticsTimeGrain,
    AnalyticsTimeWindow,
    CRMAnalyticsResult,
    CRMQuerySpec,
    ProvenanceMetadata,
    QueryError,
    VerifyRoute,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from sqlalchemy.orm import Session
    from sqlalchemy.sql import Select

    from app.services.agent.bi.semantic_registry import SemanticRegistry, ThemeDefinition
    from app.services.agent.query.schemas import AggregateSeries, AnalyticsComparePeriod
    from app.services.agent.tools.base import AgentToolContext

logger = logging.getLogger(__name__)

DEFAULT_QUERY_BUDGET_MS = 5000
_MYSQL_TIMEOUT_ERRNO = 3024


def _map_db_error(exc: SQLAlchemyError) -> CRMQueryExecutionError:
    if isinstance(exc, OperationalError):
        args = getattr(exc.orig, "args", None)
        if args and len(args) > 0 and args[0] == _MYSQL_TIMEOUT_ERRNO:
            return CRMQueryExecutionError(
                QueryError(
                    code="UPSTREAM_TIMEOUT",
                    message="analytics query timed out",
                    retryable=True,
                )
            )
    return CRMQueryExecutionError(
        QueryError(
            code="UPSTREAM_UNAVAILABLE",
            message="analytics database query failed",
            retryable=True,
        )
    )


def _resolve_engine(bind: Engine | Connection | Session) -> Engine:
    if isinstance(bind, Engine):
        return bind
    if isinstance(bind, Connection):
        return bind.engine
    bound = bind.get_bind()
    return bound.engine if isinstance(bound, Connection) else bound


@contextmanager
def readonly_connection(bind: Engine | Connection | Session) -> Iterator[Connection]:
    """Open one dedicated read-only connection/transaction and always roll back on exit."""

    engine = _resolve_engine(bind)
    try:
        with engine.connect() as conn:
            try:
                if conn.dialect.name == "mysql":
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                yield conn
            finally:
                conn.rollback()
    except SQLAlchemyError as exc:
        raise _map_db_error(exc) from exc


def _execute_on_readonly_conn(
    conn: Connection,
    statement: Select[Any],
    *,
    budget_ms: int,
) -> Sequence[Any]:
    stmt = statement
    if conn.dialect.name == "mysql":
        stmt = statement.prefix_with(
            f"/*+ MAX_EXECUTION_TIME({int(budget_ms)}) */",
            dialect="mysql",
        )
    return conn.execute(stmt).all()


def run_readonly_statement(
    bind: Engine | Connection | Session,
    statement: Select[Any],
    *,
    budget_ms: int,
    conn: Connection | None = None,
) -> Sequence[Any]:
    """Execute ``statement`` on a read-only connection, reusing ``conn`` when provided."""

    if conn is not None:
        try:
            return _execute_on_readonly_conn(conn, statement, budget_ms=budget_ms)
        except SQLAlchemyError as exc:
            raise _map_db_error(exc) from exc

    with readonly_connection(bind) as dedicated:
        try:
            return _execute_on_readonly_conn(dedicated, statement, budget_ms=budget_ms)
        except SQLAlchemyError as exc:
            raise _map_db_error(exc) from exc

def _series_shape(series: Sequence[AggregateSeries]) -> tuple[tuple[str | None, ...], ...]:
    return tuple(
        (
            item.key, item.metric_key, item.role, item.comparison_kind, item.value_format,
            tuple(bucket.key for bucket in item.buckets),
        )
        for item in series
    )


def bind_comparison_series(result: CRMAnalyticsResult, period: AnalyticsComparePeriod | None) -> None:
    """Bind current/prior series identities while the compiler's emission order is intact.

    Both halves leave the compiler in the same ranked-group-then-metric order, but a hashed
    composite key hides that order from every later reader. Recoverable keys must agree with
    the positional pairing, or nothing is bound.
    """

    series = result.series
    split = sum(item.role == "primary" for item in series)
    if (
        period is None or not split or split + split != len(series)
        or any(item.role != "primary" for item in series[:split])
        or len({item.key for item in series}) != len(series)
    ):
        return
    kind = _comparison_kind(period)
    pairs: list[tuple[str, str]] = []
    for current, prior in zip(series[:split], series[split:], strict=True):
        metric = current.metric_key
        if (
            prior.metric_key != metric or prior.value_format != current.value_format
            or prior.comparison_kind != kind
        ):
            return
        if current.key.startswith(f"{metric}|"):
            agrees = _composite_key([metric, current.key[len(metric) + 1:], period]) == prior.key
        else:
            # A prior key is always longer than its current key, so a hashed current implies a
            # hashed prior; grouped trends emit no other key family.
            agrees = current.key.startswith("h_") and prior.key.startswith("h_")
        if not agrees:
            return
        pairs.append((current.key, prior.key))
    result._comparison_pairs = tuple(pairs)
    result._series_shape = _series_shape(series)


def bound_comparison_pairs(result: CRMAnalyticsResult) -> tuple[tuple[str, str], ...] | None:
    """Return the bound pairs only while the series keep their complete compiler shape."""

    pairs = result._comparison_pairs
    if pairs is None or result._series_shape != _series_shape(result.series):
        return None
    return pairs


def _build_provenance(
    spec: CRMQuerySpec,
    base_theme: ThemeDefinition,
    scope: ScopeResolution,
    actual_grain: AnalyticsTimeGrain | None,
    window: AggregateWindow | None,
) -> ProvenanceMetadata:
    parts: list[str] = []
    for metric_spec in spec.metrics:
        derived = base_theme.derived_metric(metric_spec.key)
        if derived is not None:
            parts.append(f"{derived.label}：{derived.definition}")
        else:
            metric = base_theme.metric(metric_spec.key)
            assert metric is not None
            parts.append(f"{metric.label}：{metric.definition}")
    metric_definition = "；".join(parts)[:500]

    time_window: AnalyticsTimeWindow | None = None
    if window is not None and window.is_closed:
        assert window.start is not None and window.end_inclusive_date is not None
        start_d = window.start.date()
        end_d = window.end_inclusive_date
        if actual_grain is not None:
            grain: AnalyticsTimeGrain = actual_grain
        else:
            grain = "day" if (end_d - start_d).days <= MAX_ANALYTICS_SPAN_DAYS else "month"
        time_window = AnalyticsTimeWindow(
            start=start_d,
            end=end_d,
            grain=grain,
            label=f"{start_d.isoformat()} 至 {end_d.isoformat()}"[:50],
        )

    route_query: dict[str, str] = {"scope": scope.verify_route_scope(base_theme.key)}
    if window is not None:
        route_query["time_field"] = window.field[:500]
        if window.start is not None:
            route_query["start"] = window.start.date().isoformat()
        if window.end_inclusive_date is not None:
            route_query["end"] = window.end_inclusive_date.isoformat()

    for flt in spec.filters:
        if len(route_query) >= 20:
            break
        key = flt.field[:64]
        if flt.operator == "eq" and flt.value is not None:
            route_query[key] = str(flt.value)[:500]
        elif flt.operator == "in" and isinstance(flt.value, list):
            route_query[key] = ",".join(str(item) for item in flt.value)[:500]

    return ProvenanceMetadata(
        metric_definition=metric_definition,
        time_window=time_window,
        scope_label=scope.effective_scope_label,
        scope_clipped=scope.scope_clipped,
        scope_clip_reason=scope.clip_reason,
        verify_route=VerifyRoute(name=base_theme.verify_route_name, query=route_query),
    )


class BIAnalyticsExecutor:
    """Validate, scope-guard, compile, execute, and audit deterministic BI aggregate queries."""

    def __init__(
        self,
        validator: QueryPolicyValidator | None = None,
        registry: SemanticRegistry | None = None,
        runner: Callable[[Any, int], Sequence[Any]] | None = None,
    ) -> None:
        self._registry = registry or DEFAULT_SEMANTIC_REGISTRY
        self._validator = validator or QueryPolicyValidator(registry=self._registry)
        self._compiler = AggregateCompiler(self._registry)
        self._runner = runner

    async def execute(self, spec: CRMQuerySpec, context: AgentToolContext) -> CRMAnalyticsResult:
        started = time.monotonic()
        error_code: str | None = None
        themes: list[str] = [spec.resource]
        effective_scope: str = spec.scope
        scope_clipped = False
        row_count = 0
        time_window_str: str | None = None

        try:
            try:
                validated = self._validator.validate(spec, context)
            except QueryPolicyError as exc:
                raise CRMQueryExecutionError(exc.error) from exc

            if not is_analytics_spec(validated):
                raise CRMQueryExecutionError(
                    QueryError(
                        code="QUERY_INVALID",
                        message="BIAnalyticsExecutor only accepts aggregate specs with metrics",
                        retryable=False,
                    )
                )

            if context.deadline_at is None:
                budget_ms = DEFAULT_QUERY_BUDGET_MS
            else:
                remaining_ms = int((context.deadline_at - time.monotonic()) * 1000)
                if remaining_ms <= 0:
                    raise CRMQueryExecutionError(
                        QueryError(
                            code="UPSTREAM_TIMEOUT",
                            message="analytics query deadline exceeded before execution",
                            retryable=True,
                        )
                    )
                budget_ms = min(DEFAULT_QUERY_BUDGET_MS, remaining_ms)

            base_theme = self._registry.get(validated.resource)
            assert base_theme is not None
            involved = self._compiler.involved_themes(validated)
            themes = [theme.key for theme in involved]
            scope = resolve_scope(context, base_theme, involved, validated.scope)
            effective_scope = scope.effective_scope_label
            scope_clipped = scope.scope_clipped

            injected_runner = self._runner

            if injected_runner is not None:
                def _exec(stmt: Select[Any]) -> Sequence[Any]:
                    try:
                        return injected_runner(stmt, budget_ms)
                    except CRMQueryExecutionError:
                        raise
                    except SQLAlchemyError as exc:
                        raise _map_db_error(exc) from exc

                compiled = self._compiler.run(validated, scope, _exec)
            else:
                with readonly_connection(context.db) as conn:
                    def _exec(stmt: Select[Any]) -> Sequence[Any]:
                        return run_readonly_statement(context.db, stmt, budget_ms=budget_ms, conn=conn)

                    compiled = self._compiler.run(validated, scope, _exec)
            row_count = compiled.row_count
            if compiled.window is not None and compiled.window.is_closed:
                assert compiled.window.start is not None and compiled.window.end_inclusive_date is not None
                time_window_str = (
                    f"{compiled.window.start.date().isoformat()}..{compiled.window.end_inclusive_date.isoformat()}"
                )

            executed_query = validated.model_copy(update={"time_grain": compiled.actual_grain})
            provenance = _build_provenance(
                validated,
                base_theme,
                scope,
                compiled.actual_grain,
                compiled.window,
            )
            result = CRMAnalyticsResult(
                query_id=f"qry_{uuid4().hex}",
                resource=validated.resource,
                status="EMPTY" if compiled.empty else "SUCCESS",
                executed_query=executed_query,
                series=compiled.series,
                comparisons=compiled.comparisons,
                provenance=provenance,
                warnings=compiled.warnings,
            )
            bind_comparison_series(result, validated.compare_period)
            return result
        except CRMQueryExecutionError as exc:
            error_code = exc.error.code
            raise
        finally:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            logger.info(
                "agent_bi_query",
                extra={
                    "event_type": "bi_query",
                    "event_action": "execute",
                    "resource_type": spec.resource,
                    "operator_id": context.user_id,
                    "user_id": context.user_id,
                    "team_id": context.team_id,
                    "request_id": context.action_id or context.workflow_id or str(context.session_id),
                    "themes": themes,
                    "metrics": [m.key for m in spec.metrics],
                    "dimensions": list(spec.group_by),
                    "time_window": time_window_str,
                    "effective_scope": effective_scope,
                    "scope_clipped": scope_clipped,
                    "elapsed_ms": elapsed_ms,
                    "row_count": row_count,
                    "error_code": error_code,
                },
            )
