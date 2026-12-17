"""The fixed read-tool surface of the 3.0 data foundation (CRM-292).

Six tools, and a new object never adds a seventh: 查对象(含看详情与看关联)、聚合(含比较两期)、看时间线、
搜内容、查口径规则、门槛候选. Every call is validated against the registration, runs inside the
caller's permissions, is audited, and fails with a typed ``QueryError`` instead of an empty result.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypeVar

from app.services.agent.bi.rule_registry import RULES
from app.services.agent.data.audit import QueryAudit
from app.services.agent.data.catalog import build_data_catalog
from app.services.agent.data.content_search import ContentSearchEngine
from app.services.agent.data.contracts import (
    AggregateQuery,
    ContentSearchQuery,
    ContentSearchResult,
    DataCatalog,
    MeasureResult,
    RecordQuery,
    RuleInfo,
    RuleQuery,
    ThresholdCandidatesQuery,
    ThresholdCandidatesResult,
    TimelineQuery,
    TimelineResult,
)
from app.services.agent.data.measures import MeasureEngine
from app.services.agent.data.records import RecordQueryEngine
from app.services.agent.data.thresholds import suggest_thresholds
from app.services.agent.data.timeline import TimelineEngine
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.tools.api_client import InternalCRMAPIClient

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.services.agent.query.schemas import CRMQueryResult
    from app.services.agent.tools.base import AgentToolContext

TOOL_NAMES: tuple[str, ...] = (
    "query_records",
    "aggregate",
    "get_timeline",
    "search_content",
    "get_rules",
    "suggest_thresholds",
)

T = TypeVar("T")


def _row_count(result: object) -> int | None:
    for attribute in ("rows", "entries", "hits", "candidates"):
        value = getattr(result, attribute, None)
        if isinstance(value, list):
            return len(value)
    return None


class DataReadTools:
    """One facade over the engines; the loop calls these by name and never imports an engine."""

    def __init__(
        self,
        records: RecordQueryEngine | None = None,
        measures: MeasureEngine | None = None,
        timeline: TimelineEngine | None = None,
        content_search: ContentSearchEngine | None = None,
    ) -> None:
        self._records = records or RecordQueryEngine(InternalCRMAPIClient())
        self._measures = measures or MeasureEngine()
        self._timeline = timeline or TimelineEngine()
        self._content_search = content_search or ContentSearchEngine()

    @staticmethod
    def catalog(permission_codes: frozenset[str]) -> DataCatalog:
        return build_data_catalog(permission_codes)

    async def query_records(self, query: RecordQuery, context: AgentToolContext) -> CRMQueryResult:
        audit = QueryAudit(
            context,
            "query_records",
            resource=query.resource,
            filters=[flt.field for flt in query.filters],
            scope=query.scope,
        )
        return await self._run(audit, context, lambda: self._records.execute(query, context))

    async def aggregate(self, query: AggregateQuery, context: AgentToolContext) -> MeasureResult:
        audit = QueryAudit(
            context,
            "aggregate",
            resource=query.resource,
            measures=[m.key for m in query.measures] + [r.key for r in query.ratios],
            dimensions=list(query.group_by),
            time_field=query.time_field,
            scope=query.scope,
            threshold_confirmed=query.threshold is not None,
        )

        def call() -> MeasureResult:
            return self._measures.run(query, context)

        return await self._run_sync(audit, context, call)

    async def get_timeline(self, query: TimelineQuery, context: AgentToolContext) -> TimelineResult:
        audit = QueryAudit(
            context,
            "get_timeline",
            resource=query.subject.resource,
            subject=query.subject.public_id,
            since=query.since,
            until=query.until,
        )

        def call() -> TimelineResult:
            return self._timeline.run(query, context)

        return await self._run_sync(audit, context, call)

    async def search_content(self, query: ContentSearchQuery, context: AgentToolContext) -> ContentSearchResult:
        audit = QueryAudit(
            context,
            "search_content",
            mode=query.mode,
            since=query.since,
            until=query.until,
            customer=query.customer_public_id,
        )
        return await self._run(audit, context, lambda: self._content_search.run(query, context))

    def get_rules(self, query: RuleQuery, context: AgentToolContext) -> list[RuleInfo]:
        audit = QueryAudit(context, "get_rules", resource=query.resource)
        rules = [
            RuleInfo(key=rule.key, label=rule.label, definition=rule.definition, applies_to=sorted(rule.applies_to))
            for rule in RULES.values()
            if query.resource is None or query.resource in rule.applies_to
        ]
        audit.finish(context.db, row_count=len(rules))
        return rules

    def suggest_thresholds(
        self, query: ThresholdCandidatesQuery, context: AgentToolContext
    ) -> ThresholdCandidatesResult:
        audit = QueryAudit(context, "suggest_thresholds", resource=query.resource, field=query.field)
        try:
            result = suggest_thresholds(query)
        except CRMQueryExecutionError as exc:
            audit.finish(context.db, error_code=exc.error.code)
            raise
        audit.finish(context.db, row_count=len(result.candidates))
        return result

    @staticmethod
    async def _run(audit: QueryAudit, context: AgentToolContext, call: Callable[[], Awaitable[T]]) -> T:
        try:
            result = await call()
        except CRMQueryExecutionError as exc:
            audit.finish(context.db, error_code=exc.error.code)
            raise
        audit.finish(context.db, row_count=_row_count(result))
        return result

    @staticmethod
    async def _run_sync(audit: QueryAudit, context: AgentToolContext, call: Callable[[], T]) -> T:
        async def invoke() -> T:
            return call()

        return await DataReadTools._run(audit, context, invoke)


__all__ = ["TOOL_NAMES", "CRMQueryExecutionError", "DataReadTools"]
