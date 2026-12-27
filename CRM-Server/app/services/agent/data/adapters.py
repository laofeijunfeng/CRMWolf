# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Record adapters over each object's existing list endpoint (CRM-292, decision Q3=B).

Parity with the list page comes from calling the same endpoint with the caller's own credential: the
endpoint re-applies authentication, team scoping and ``:own`` predicates. One generic adapter serves
every object that speaks the unified ``filters``/``sorts`` protocol or legacy dedicated parameters;
plain customer-scoped lists are sliced locally; commitments have no endpoint and read their CRUD.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

import httpx
from pydantic import JsonValue, ValidationError

from app.crud.sales_commitment import SalesCommitmentCRUD
from app.models.customer import Customer
from app.services.agent.bi.scope_guard import can_view_customer_row
from app.services.agent.data.objects import ParamField, RecordObject
from app.services.agent.query.adapters import (
    CompletedWorkAPIAdapter,
    CRMQueryAdapter,
    CRMQueryAdapterResponseError,
    CustomerActivitiesAPIAdapter,
    CustomerContactsAPIAdapter,
    DeploymentInfosAPIAdapter,
    FollowUpTasksAPIAdapter,
)
from app.services.agent.query.catalog import CRMQueryCatalog, CRMQueryResourceDefinition
from app.services.agent.query.cursor import CRMQueryCursorError, decode_offset_cursor, encode_offset_cursor
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator, is_analytics_spec
from app.services.agent.query.schemas import CRMFilter, CRMQuerySpec, CRMSort, EntityRef, JsonDict, QueryError
from app.services.agent.tools.api_client import CRMAPIClientError, InternalCRMAPIClient
from app.utils.time import business_now

if TYPE_CHECKING:
    from app.core.list_query.catalog import ListQueryCatalog
    from app.services.agent.data.contracts import RecordQuery
    from app.services.agent.tools.base import AgentToolContext

MAX_PAGE = 50
_OP_BY_TYPE: dict[str, dict[str, str]] = {
    "text": {"eq": "eq", "neq": "neq", "contains": "contains", "is_null": "is_empty"},
    "enum": {"eq": "eq", "neq": "neq", "in": "in", "not_in": "not_in", "contains": "contains", "is_null": "is_empty"},
    "date": {"eq": "eq", "gte": "after", "lte": "before", "between": "between", "is_null": "is_empty"},
    "number": {
        "eq": "eq",
        "neq": "neq",
        "gt": "gt",
        "gte": "gte",
        "lt": "lt",
        "lte": "lte",
        "between": "between",
        "is_null": "is_empty",
    },
}


def _sortable_keys(catalog: ListQueryCatalog | None) -> frozenset[str]:
    if catalog is None:
        return frozenset()
    return frozenset(item.key for item in catalog.fields if item.supports_sorting())


def _supports_unified_filter(catalog: ListQueryCatalog | None, field: str, operator: str) -> bool:
    if catalog is None:
        return False
    catalog_field = catalog.get(field)
    if catalog_field is None:
        return False
    op = _OP_BY_TYPE.get(catalog_field.type, {}).get(operator)
    return op is not None and op in catalog_field.ops()


def reject(code: str, message: str, *, retryable: bool = False) -> CRMQueryExecutionError:
    return CRMQueryExecutionError(QueryError(code=code, message=message, retryable=retryable))  # type: ignore[arg-type]


@dataclass(frozen=True)
class RecordPage:
    rows: list[JsonDict]
    entity_refs: list[EntityRef]
    total: int | None
    next_cursor: str | None


def encode_cursor(offset: int, page_size: int) -> str:
    payload = json.dumps({"offset": offset, "page_size": page_size}, separators=(",", ":"), sort_keys=True)
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None, page_size: int) -> int:
    if cursor is None:
        return 0
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        offset, size = int(payload["offset"]), int(payload["page_size"])
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CRMQueryCursorError("invalid record query cursor") from exc
    if offset < 0 or size != page_size:
        raise CRMQueryCursorError("record query cursor does not match page_size")
    return offset


class ListAPIAdapter:
    """Generic adapter driven by a ``RecordObject`` registration."""

    def __init__(self, api_client: InternalCRMAPIClient) -> None:
        self._api_client = api_client

    async def execute(self, query: RecordQuery, context: AgentToolContext, obj: RecordObject) -> RecordPage:
        offset = decode_cursor(query.cursor, query.page_size)
        params, sorts_json = self._plan(query, obj, context)
        if obj.pagination == "skip_limit":
            params["skip"] = offset
            params["limit"] = query.page_size
        elif obj.pagination == "page_size":
            if offset % query.page_size:
                raise reject("QUERY_INVALID", "分页游标与 page_size 不匹配")
            params["page"] = offset // query.page_size + 1
            params["page_size"] = query.page_size
        if sorts_json:
            params["sorts"] = json.dumps(sorts_json, ensure_ascii=False, separators=(",", ":"))

        try:
            payload = await self._api_client.request("GET", obj.path, context.authorization, params=params)
        except CRMAPIClientError as exc:
            raise self._map_api_error(exc) from exc
        except httpx.TimeoutException as exc:
            raise reject("UPSTREAM_TIMEOUT", "CRM 列表接口查询超时", retryable=True) from exc
        try:
            obj.response.validate_python(payload)
        except ValidationError as exc:
            raise reject("INTERNAL_ERROR", "CRM 列表接口返回了无效响应") from exc

        data: dict[str, Any] = cast("dict[str, Any]", payload) if isinstance(payload, dict) else {}
        items = payload if obj.items_key is None else data.get(obj.items_key, [])
        if not isinstance(items, list):
            raise reject("INTERNAL_ERROR", "CRM 列表接口返回了无效响应")
        total = data.get("total")
        total = int(total) if isinstance(total, int) else None

        if obj.pagination == "plain":
            page_items = items[offset : offset + query.page_size]
            total = len(items)
            consumed = offset + len(page_items)
        else:
            page_items = items
            consumed = offset + len(page_items)

        rows: list[JsonDict] = [
            {
                field: cast("JsonDict", item).get(field if field in item else obj.field_aliases.get(field, field))
                for field in query.projection
            }
            for item in page_items
            if isinstance(item, dict)
        ]
        refs = [self._ref(obj, item) for item in page_items if isinstance(item, dict)]
        more = total is not None and consumed < total and bool(page_items)
        return RecordPage(rows, refs, total, encode_cursor(consumed, query.page_size) if more else None)

    # ------------------------------------------------------------------ planning

    @staticmethod
    def _api_filter_field(obj: RecordObject, field: str) -> str:
        mapped = obj.field_aliases.get(field, field)
        return obj.filter_aliases.get(mapped, mapped)

    def _plan(
        self, query: RecordQuery, obj: RecordObject, context: AgentToolContext
    ) -> tuple[dict[str, object], list[dict[str, str]]]:
        params: dict[str, object] = {**obj.default_params}
        catalog = obj.catalog
        has_view_all = obj.permissions is not None and any(
            code.endswith(":view:all") and code in context.permission_codes for code in obj.permissions
        )
        mine_uses_dedicated_param = bool(obj.mine_params) or (bool(obj.accessible_params) and not has_view_all)
        needs_unified = any(
            not (
                (api_field := self._api_filter_field(obj, flt.field)) in obj.params
                and flt.operator in obj.params[api_field].ops
            )
            and not (api_field == obj.customer_param and flt.operator == "eq")
            and _supports_unified_filter(catalog, api_field, flt.operator)
            for flt in query.filters
        ) or any(
            (api_sort := self._api_filter_field(obj, sort.field)) in _sortable_keys(catalog)
            and api_sort not in obj.legacy_sorts
            for sort in query.sorts
        )
        # The endpoint switches to the unified branch as soon as ``filters`` or ``sorts`` is present and then
        # silently ignores most legacy parameters, so a request is either unified or legacy, never both.
        legacy = (
            any(
                (api_field := self._api_filter_field(obj, flt.field)) in obj.params
                and flt.operator in obj.params[api_field].ops
                and obj.params[api_field].legacy_only
                and (not needs_unified or not _supports_unified_filter(catalog, api_field, flt.operator))
                for flt in query.filters
            )
            or any(
                (api_sort := self._api_filter_field(obj, sort.field)) not in _sortable_keys(catalog)
                and api_sort in obj.legacy_sorts
                for sort in query.sorts
            )
            or (
                query.scope == "mine"
                and not mine_uses_dedicated_param
                and (catalog is None or catalog.get("owner_id") is None)
                and "owner_id" in obj.params
                and obj.params["owner_id"].legacy_only
            )
        )
        unified_filters: list[dict[str, object]] = []
        for flt in query.filters:
            api_field = self._api_filter_field(obj, flt.field)
            param = obj.params.get(api_field)
            if (
                param is not None
                and flt.operator in param.ops
                and (legacy or not param.legacy_only or not _supports_unified_filter(catalog, api_field, flt.operator))
            ):
                params.update(self._param_value(param, flt.operator, flt.value))
                continue

            if api_field == obj.customer_param and flt.operator == "eq" and isinstance(flt.value, str):
                params[obj.customer_param] = flt.value
                continue

            catalog_field = catalog.get(api_field) if catalog is not None else None
            if catalog_field is None:
                raise reject("QUERY_INVALID", f"{obj.label} 没有可筛选的登记字段：{flt.field}")
            if legacy:
                raise reject("QUERY_INVALID", f"{flt.field} 不能与只支持旧参数的筛选同时使用")
            op = _OP_BY_TYPE.get(catalog_field.type, {}).get(flt.operator)
            if op is None or op not in catalog_field.ops():
                raise reject("QUERY_INVALID", f"{flt.field} 不支持算子 {flt.operator}")
            unified_filters.append({"field": api_field, "op": op, "value": flt.value})
        if query.scope == "accessible" and obj.accessible_params:
            params.update(obj.accessible_params)
        elif query.scope == "mine":
            if obj.mine_params:
                params.update(obj.mine_params)
            elif obj.accessible_params and not has_view_all:
                params.update(obj.accessible_params)
            elif not legacy and catalog is not None and catalog.get("owner_id") is not None:
                unified_filters.append({"field": "owner_id", "op": "eq", "value": str(context.user_id)})
            elif "owner_id" in obj.params:
                params[obj.params["owner_id"].param] = str(context.user_id)
            else:
                raise reject("QUERY_INVALID", f"{obj.label} 不支持仅本人范围")
        sorts: list[dict[str, str]] = []
        for sort in query.sorts:
            api_sort = self._api_filter_field(obj, sort.field)
            if not legacy and catalog is not None and api_sort in _sortable_keys(catalog):
                sorts.append({"field": api_sort, "direction": sort.direction})
            elif api_sort in obj.legacy_sorts:
                params.setdefault("order_by", api_sort)
                params.setdefault("order_dir", "asc" if sort.direction == "asc" else "desc")
            else:
                raise reject("QUERY_INVALID", f"{obj.label} 不支持按 {sort.field} 排序")
        if catalog is not None and not legacy:
            if unified_filters:
                params["filters"] = json.dumps(unified_filters, ensure_ascii=False, separators=(",", ":"))
            if not sorts and not query.sorts and catalog.default_sorts:
                sorts = [{"field": s.field, "direction": s.direction} for s in catalog.default_sorts]
        elif obj.pagination != "plain" or query.sorts:
            params.setdefault("order_by", obj.default_sort)
            params.setdefault("order_dir", "desc")
        return params, sorts
    @staticmethod
    def _param_value(param: ParamField, operator: str, value: object) -> dict[str, object]:
        if param.split_range:
            if operator == "between":
                if not isinstance(value, list) or len(value) != 2:
                    raise reject("QUERY_INVALID", "between 筛选需要两个值")
                return {f"{param.param}_start": value[0], f"{param.param}_end": value[1]}
            if operator == "gte":
                return {f"{param.param}_start": value}
            return {f"{param.param}_end": value}
        if operator in {"in", "not_in"}:
            if not isinstance(value, list):
                raise reject("QUERY_INVALID", f"{operator} 筛选需要数组")
            return {param.param: ",".join(str(item) for item in value)}
        return {param.param: value}

    @staticmethod
    def _ref(obj: RecordObject, item: dict[str, Any]) -> EntityRef:
        public_id = str(item.get(obj.id_field) or "")
        display = str(item.get(obj.display_field) or public_id or "记录")[:200]
        attributes: dict[str, JsonValue] | None = None
        customer_id = item.get("customer_id")
        if isinstance(customer_id, str) and customer_id:
            attributes = {"customer_public_id": customer_id}
        return EntityRef(
            ref_id=f"eref_{obj.resource}_{public_id}"[:128],
            resource=obj.resource,
            public_id=public_id[:128] or "unknown",
            display_name=display,
            attributes=attributes,
        )

    @staticmethod
    def _map_api_error(error: CRMAPIClientError) -> CRMQueryExecutionError:
        if error.status_code == 403:
            return reject("PERMISSION_DENIED", f"没有查看权限：{error.message}")
        if error.status_code in {400, 404, 422}:
            return reject("QUERY_INVALID", error.message)
        if error.status_code == 408:
            return reject("UPSTREAM_TIMEOUT", "CRM 列表接口查询超时", retryable=True)
        if error.status_code == 429 or (error.status_code is not None and error.status_code >= 500):
            return reject("UPSTREAM_UNAVAILABLE", "CRM 列表接口暂时不可用", retryable=True)
        return reject("INTERNAL_ERROR", "CRM 列表接口查询失败")


class CommitmentAdapter:
    """Commitments have no list endpoint; their CRUD is the customer detail's data source."""

    def __init__(self, crud: SalesCommitmentCRUD | None = None) -> None:
        self._crud = crud or SalesCommitmentCRUD()

    async def execute(self, query: RecordQuery, context: AgentToolContext, obj: RecordObject) -> RecordPage:
        customer_id = self._customer_id(query)
        customer = (
            context.db.query(Customer)
            .filter(Customer.team_id == context.team_id, Customer.public_id == customer_id)
            .first()
        )
        if customer is None or not self._can_view(context, customer):
            raise reject("PERMISSION_DENIED", "客户不存在或不在当前权限范围内")
        offset = decode_cursor(query.cursor, query.page_size)
        statuses = [str(f.value) for f in query.filters if f.field == "status" and f.operator == "eq"]
        for flt in query.filters:
            if flt.field not in {"status", "customer_id"}:
                raise reject("QUERY_INVALID", f"承诺只支持按状态和客户筛选：{flt.field}")
        assert obj.resource == "sales_commitment"
        rows, total = self._crud.list_for_customer(
            context.db,
            team_id=context.team_id,
            customer_id=int(customer.id),
            statuses=statuses or None,
            owner_id=str(context.user_id) if query.scope == "mine" else None,
            skip=offset,
            limit=query.page_size,
        )
        items = [
            {
                "public_id": row.public_id,
                "customer_id": customer.public_id,
                "title": row.title,
                "content": row.content,
                "commitment_type": row.commitment_type,
                "status": row.status,
                "owner_id": row.owner_id,
                "due_at": row.due_at.isoformat() if row.due_at else None,
                "created_time": row.created_time.isoformat() if row.created_time else None,
            }
            for row in rows
        ]
        projected = [{field: item.get(field) for field in query.projection} for item in items]
        refs = [
            EntityRef(
                ref_id=f"eref_sales_commitment_{item['public_id']}"[:128],
                resource="sales_commitment",
                public_id=str(item["public_id"]),
                display_name=str(item["title"])[:200],
                attributes={"customer_public_id": customer.public_id},
            )
            for item in items
        ]
        more = offset + len(items) < total
        return RecordPage(
            cast("list[JsonDict]", projected),
            refs,
            total,
            encode_cursor(offset + len(items), query.page_size) if more else None,
        )

    @staticmethod
    def _customer_id(query: RecordQuery) -> str:
        for flt in query.filters:
            if flt.field == "customer_id" and flt.operator == "eq" and isinstance(flt.value, str):
                return flt.value
        if query.related_to is not None and query.related_to.resource == "customer":
            return query.related_to.public_id
        raise reject("QUERY_INVALID", "承诺只能按客户查询，请提供 customer_id")

    @staticmethod
    def _can_view(context: AgentToolContext, customer: Customer) -> bool:
        return can_view_customer_row(
            context.db,
            context.team_id,
            str(context.user_id),
            context.permission_codes,
            customer,
        )


COMMITMENT_OBJECT = RecordObject(
    resource="sales_commitment",
    label="承诺",
    path="",
    pagination="skip_limit",
    response=None,  # type: ignore[arg-type]
    items_key=None,
    id_field="public_id",
    display_field="title",
    projection=frozenset(
        {
            "public_id",
            "customer_id",
            "title",
            "content",
            "commitment_type",
            "status",
            "owner_id",
            "due_at",
            "created_time",
        }
    ),
    default_sort="due_at",
    permissions=None,
    customer_param="customer_id",
    customer_required=True,
    business_date="due_at",
)


class LegacyBridgeAdapter:
    """The lists the 2.0 adapters already serve reuse them unchanged: same endpoints, same parity.

    The bridge only translates contracts: ``RecordQuery`` in, the 2.0 policy validation, the existing
    adapter, ``RecordPage`` out. A customer ``related_to`` reference is resolved to the numeric id the
    endpoints expect.
    """

    def __init__(self, api_client: InternalCRMAPIClient) -> None:
        self._adapters: dict[str, CRMQueryAdapter] = {
            "contact": CustomerContactsAPIAdapter(api_client),
            "deployment_info": DeploymentInfosAPIAdapter(api_client),
            "customer_activity": CustomerActivitiesAPIAdapter(api_client),
            "follow_up_task": FollowUpTasksAPIAdapter(api_client),
            "completed_work": CompletedWorkAPIAdapter(api_client),
        }
        self._catalog = CRMQueryCatalog()
        self._validator = QueryPolicyValidator(self._catalog)

    async def execute(self, query: RecordQuery, context: AgentToolContext, obj: RecordObject) -> RecordPage:
        adapter = self._adapters.get(query.resource)
        if adapter is None:
            raise reject("QUERY_UNSUPPORTED", f"{obj.label} 没有登记记录查询")
        offset = decode_cursor(query.cursor, query.page_size)
        definition = self._catalog.resolve(query.resource)
        filters = list(query.filters)
        if query.related_to is not None and query.related_to.resource == "customer":
            filters = [flt for flt in filters if flt.field != "customer_id"]
            filters.append(
                CRMFilter(
                    field="customer_id",
                    operator="eq",
                    value=str(self._customer_id(context, query.related_to.public_id)),
                )
            )
        filters, sorts = self._translate(query, obj, definition, filters)
        scope = query.scope if query.scope in definition.allowed_scopes else definition.default_scope
        if query.scope == "team" and scope != "team":
            # Never narrow a team-wide request silently: say the object is owner-scoped instead.
            raise reject("PERMISSION_DENIED", f"{obj.label}只能按本人范围查询")
        # The 2.0 adapters build no refs for these lists; fetch the identity columns alongside so we can.
        identity = [field for field in (obj.id_field, obj.display_field) if field not in query.projection]
        spec = CRMQuerySpec(
            resource=query.resource,
            projection=[*query.projection, *identity],
            filters=filters,
            sorts=sorts,
            scope=scope,  # type: ignore[arg-type]
            page_size=query.page_size,
            cursor=encode_offset_cursor(offset) if offset else None,
        )
        try:
            validated = self._validator.validate(spec, context)
        except QueryPolicyError as exc:
            raise CRMQueryExecutionError(exc.error) from exc
        if is_analytics_spec(validated):
            raise reject("QUERY_INVALID", "记录查询不支持聚合")
        try:
            page = await adapter.execute(validated, context)
        except CRMAPIClientError as exc:
            raise ListAPIAdapter._map_api_error(exc) from exc
        except httpx.TimeoutException as exc:
            raise reject("UPSTREAM_TIMEOUT", "CRM 列表接口查询超时", retryable=True) from exc
        except CRMQueryAdapterResponseError as exc:
            raise reject("INTERNAL_ERROR", "CRM 列表接口返回了无效响应") from exc
        except CRMQueryCursorError as exc:
            raise reject("QUERY_INVALID", str(exc)) from exc
        next_cursor = None
        if page.next_cursor is not None:
            next_cursor = encode_cursor(decode_offset_cursor(page.next_cursor), query.page_size)
        refs = list(page.entity_refs) or [ListAPIAdapter._ref(obj, cast("dict[str, Any]", row)) for row in page.rows]
        rows = [{field: row.get(field) for field in query.projection} for row in page.rows]
        return RecordPage(rows, refs, page.total, next_cursor)

    @staticmethod
    def _translate(
        query: RecordQuery, obj: RecordObject, definition: CRMQueryResourceDefinition, filters: list[CRMFilter]
    ) -> tuple[list[CRMFilter], list[CRMSort]]:
        """Say the loop's question in the 2.0 lists' vocabulary.

        A list that only registers ``between`` on a date speaks closed ranges: ``gte`` is the same
        predicate with ``now`` as its upper end and ``lte`` with the epoch as its lower end. A list with
        no sortable fields is served newest-first, so a sort on its business date asks for nothing new.
        Anything else is left for the 2.0 policy to accept or refuse as before.
        """

        translated: list[CRMFilter] = []
        open_bounds: dict[str, list[JsonValue]] = {}
        for flt in filters:
            ops = definition.filterable_fields.get(flt.field, frozenset())
            if ops == frozenset({"between"}) and flt.operator in ("gte", "lte"):
                bound = open_bounds.setdefault(
                    flt.field, ["1970-01-01T00:00:00", business_now().isoformat(timespec="seconds")]
                )
                bound[0 if flt.operator == "gte" else 1] = flt.value
                continue
            translated.append(flt)
        for field, (low, high) in open_bounds.items():
            translated.append(CRMFilter(field=field, operator="between", value=[low, high]))
        if definition.sortable_fields:
            return translated, list(query.sorts)
        newest_first = {key for key in (obj.business_date, "created_time", obj.id_field) if key}
        return translated, [sort for sort in query.sorts if sort.field not in newest_first]

    @staticmethod
    def _customer_id(context: AgentToolContext, public_id: str) -> int:
        customer = (
            context.db.query(Customer)
            .filter(Customer.team_id == context.team_id, Customer.public_id == public_id)
            .first()
        )
        if customer is None or not CommitmentAdapter._can_view(context, customer):
            raise reject("PERMISSION_DENIED", "客户不存在或不在当前权限范围内")
        return int(customer.id)
