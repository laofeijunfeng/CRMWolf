# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Record query engine (CRM-292): validate a ``RecordQuery`` against the registration and dispatch."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from uuid import uuid4

from app.services.agent.data.adapters import (
    COMMITMENT_OBJECT,
    CommitmentAdapter,
    LegacyBridgeAdapter,
    ListAPIAdapter,
    RecordPage,
    reject,
)
from app.services.agent.data.objects import LEGACY_RECORD_OBJECTS, RECORD_OBJECTS, RecordObject
from app.services.agent.query.cursor import CRMQueryCursorError
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter, CRMQueryResult, QueryWarning
from app.services.agent.tools.api_client import InternalCRMAPIClient

if TYPE_CHECKING:
    from app.services.agent.data.contracts import RecordQuery
    from app.services.agent.tools.base import AgentToolContext

_RELATED_FIELD = {"customer": "customer_id", "contract": "contract_id", "payment_plan": "payment_plan_id"}
ALL_RECORD_OBJECTS: dict[str, RecordObject] = {
    **RECORD_OBJECTS,
    **LEGACY_RECORD_OBJECTS,
    "sales_commitment": COMMITMENT_OBJECT,
}


class RecordQueryEngine:
    """One entry point for every record object; adapters do the transport."""

    def __init__(self, api_client: InternalCRMAPIClient | None = None) -> None:
        client = api_client or InternalCRMAPIClient()
        self._list_adapter = ListAPIAdapter(client)
        self._commitment_adapter = CommitmentAdapter()
        self._legacy_adapter = LegacyBridgeAdapter(client)

    async def execute(self, query: RecordQuery, context: AgentToolContext) -> CRMQueryResult:
        obj = ALL_RECORD_OBJECTS.get(query.resource)
        if obj is None:
            raise reject("QUERY_UNSUPPORTED", f"{query.resource} 没有登记记录查询")
        self._check_permission(query, obj, context)
        filters = self._related_filters(query, obj)
        prepared = query.model_copy(update={"filters": [*query.filters, *filters]})
        self._check_projection(prepared, obj)
        if obj.customer_required and not any(
            flt.field == "customer_id" and flt.operator == "eq" and isinstance(flt.value, str) and flt.value
            for flt in prepared.filters
        ):
            raise reject("QUERY_INVALID", f"{obj.label} 只能按客户查询，请提供客户")
        try:
            if obj.resource == "sales_commitment":
                page = await self._commitment_adapter.execute(prepared, context, obj)
            elif obj.legacy_adapter:
                page = await self._legacy_adapter.execute(prepared, context, obj)
            else:
                page = await self._list_adapter.execute(prepared, context, obj)
        except CRMQueryCursorError as exc:
            raise reject("QUERY_INVALID", str(exc)) from exc
        status: Literal["SUCCESS", "EMPTY", "PARTIAL"] = (
            "EMPTY" if not page.rows else "PARTIAL" if page.next_cursor else "SUCCESS"
        )
        warnings = (
            [
                QueryWarning(
                    code="RESULT_TRUNCATED",
                    message=f"当前返回 {len(page.rows)} 条，共 {page.total} 条。",
                    resource=query.resource,
                )
            ]
            if page.next_cursor and page.total is not None
            else []
        )
        return CRMQueryResult(
            query_id=f"qry_{uuid4().hex}",
            resource=query.resource,
            status=status,
            rows=page.rows,
            entity_refs=page.entity_refs,
            total=page.total,
            next_cursor=page.next_cursor,
            applied_filters=prepared.filters,
            applied_sorts=query.sorts,
            warnings=warnings,
        )

    def _check_permission(self, query: RecordQuery, obj: RecordObject, context: AgentToolContext) -> None:
        if obj.permissions is not None and not obj.permissions & context.permission_codes:
            raise reject("PERMISSION_DENIED", f"没有查看{obj.label}的权限")
        if query.scope == "team":
            # A grant with no ``:view:all`` variant is team-wide by nature (team master data).
            all_codes = {code for code in (obj.permissions or ()) if code.endswith(":view:all")}
            if all_codes and not all_codes & context.permission_codes:
                raise reject("PERMISSION_DENIED", f"查看全团队{obj.label}需要 {sorted(all_codes)[0]}")

    def _related_filters(self, query: RecordQuery, obj: RecordObject) -> list[CRMFilter]:
        if query.related_to is None:
            return []
        field = _RELATED_FIELD.get(query.related_to.resource)
        if field is None:
            raise reject("QUERY_INVALID", f"{obj.label} 没有登记与{query.related_to.resource}的关联")
        known = field == obj.customer_param or field in obj.params
        known = known or (obj.catalog is not None and obj.catalog.get(field) is not None)
        if not known:
            raise reject("QUERY_INVALID", f"{obj.label} 没有登记与{query.related_to.resource}的关联")
        return [CRMFilter(field=field, operator="eq", value=query.related_to.public_id)]

    @staticmethod
    def _check_projection(query: RecordQuery, obj: RecordObject) -> None:
        leaked = [field for field in query.projection if field not in obj.projection]
        if leaked:
            # The caller supplied the name, so naming the first withheld field back teaches nothing new.
            raise reject("QUERY_INVALID", f"{obj.label} 没有登记可返回的字段：{leaked[0]}")


__all__ = ["ALL_RECORD_OBJECTS", "CRMQueryExecutionError", "RecordPage", "RecordQueryEngine"]
