# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Record queries over existing list endpoints (CRM-292, decision Q3=B)."""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any, get_args, get_origin

import httpx
import pytest
from pydantic import BaseModel
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.customer import Customer, CustomerMember
from app.schemas.lead import LeadListResponse
from app.schemas.product import ProductResponse
from app.services.agent.data.adapters import ListAPIAdapter, decode_cursor, encode_cursor
from app.services.agent.data.contracts import RecordQuery
from app.services.agent.data.objects import RECORD_OBJECTS, RecordObject
from app.services.agent.data.records import RecordQueryEngine
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter, CRMSort, EntityRef
from app.services.agent.tools.api_client import CRMAPIClientError
from app.services.agent.tools.base import AgentToolContext


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


def _ctx(permissions: frozenset[str], user_id: int = 42, db: Session | None = None) -> AgentToolContext:
    return AgentToolContext(
        db=db,  # type: ignore[arg-type]
        team_id=7,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _minimal(model: type[BaseModel]) -> dict[str, Any]:
    """Fill every required field with a value of its annotation type."""

    data: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        if info.is_required():
            data[name] = _value(info.annotation)
    return data


def _value(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin is list:
        return []
    if get_args(annotation):
        return _value(next(a for a in get_args(annotation) if a is not type(None)))
    if annotation is str:
        return "x"
    if annotation is int:
        return 1
    if annotation is bool:
        return True
    if annotation is Decimal:
        return Decimal("1")
    if annotation is datetime:
        return datetime(2026, 12, 1, 9, 0, 0)
    if annotation is date:
        return date(2026, 12, 1)
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return _minimal(annotation)
    return None


class FakeApiClient:
    def __init__(self, payload: object, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls: list[dict[str, object]] = []

    async def request(
        self,
        method: str,
        path: str,
        authorization: str,
        *,
        params: dict[str, object] | None = None,
        json: dict[str, object] | None = None,
        idempotency_key: str | None = None,
    ) -> object:
        self.calls.append(
            {"method": method, "path": path, "authorization": authorization, "params": dict(params or {})}
        )
        if self.error is not None:
            raise self.error
        return self.payload


def _lead_rows(count: int) -> list[dict[str, Any]]:
    rows = []
    for idx in range(count):
        row = _minimal(LeadListResponse)
        row.update({"id": idx + 1, "public_id": f"lead_{idx + 1}", "lead_name": f"Lead {idx + 1}", "status": 1})
        rows.append(row)
    return rows


LEAD_PERMS = frozenset(
    {"lead:view:all", "customer:view:all", "product:view", "contract:view:all", "payment:view:all", "invoice:view:all"}
)


async def test_unified_protocol_sends_filters_and_sorts_json_with_skip_limit() -> None:
    client = FakeApiClient({"items": _lead_rows(2), "total": 2, "page": 1, "page_size": 20, "total_pages": 1})
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]

    result = await engine.execute(
        RecordQuery(
            resource="lead",
            projection=["public_id", "lead_name", "status"],
            filters=[
                CRMFilter(field="company_scale", operator="eq", value="50-200"),
                CRMFilter(field="city", operator="contains", value="上海"),
            ],
            sorts=[CRMSort(field="created_time", direction="desc")],
        ),
        _ctx(LEAD_PERMS),
    )

    params = client.calls[0]["params"]
    assert params["skip"] == 0 and params["limit"] == 20
    assert json.loads(params["filters"]) == [
        {"field": "company_scale", "op": "eq", "value": "50-200"},
        {"field": "city", "op": "contains", "value": "上海"},
    ]
    assert json.loads(params["sorts"]) == [{"field": "created_time", "direction": "desc"}]
    assert client.calls[0]["authorization"] == "Bearer signed-token"
    assert result.status == "SUCCESS" and result.total == 2 and result.next_cursor is None
    assert result.rows[0] == {"public_id": "lead_1", "lead_name": "Lead 1", "status": 1}
    assert result.entity_refs[0] == EntityRef(
        ref_id="eref_lead_lead_1", resource="lead", public_id="lead_1", display_name="Lead 1"
    )


async def test_legacy_only_filter_switches_the_whole_request_to_dedicated_parameters() -> None:
    client = FakeApiClient({"items": _lead_rows(1), "total": 1, "page": 1, "page_size": 20, "total_pages": 1})
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]

    await engine.execute(
        RecordQuery(
            resource="lead",
            projection=["public_id"],
            filters=[
                CRMFilter(field="status", operator="eq", value=1),
                CRMFilter(field="city", operator="eq", value="上海"),
            ],
            sorts=[CRMSort(field="lead_name", direction="asc")],
            scope="mine",
        ),
        _ctx(LEAD_PERMS),
    )

    params = client.calls[0]["params"]
    # Once a legacy-only parameter is in play the unified ``filters``/``sorts`` must not be sent at all,
    # or the endpoint would silently drop the legacy ones.
    assert "filters" not in params and "sorts" not in params
    assert params["status"] == 1 and params["city"] == "上海"
    assert params["owner_id"] == "42" and params["order_by"] == "lead_name" and params["order_dir"] == "asc"


async def test_date_range_filters_split_into_start_and_end_parameters() -> None:
    client = FakeApiClient({"items": [], "total": 0, "page": 1, "page_size": 20, "total_pages": 0})
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]

    await engine.execute(
        RecordQuery(
            resource="contract",
            projection=["id", "signing_date"],
            filters=[CRMFilter(field="signing_date", operator="between", value=["2026-12-01", "2026-12-17"])],
        ),
        _ctx(LEAD_PERMS),
    )

    params = client.calls[0]["params"]
    assert params["signing_date_start"] == "2026-12-01" and params["signing_date_end"] == "2026-12-17"
    assert params["order_by"] == "created_time" and params["order_dir"] == "desc"


async def test_page_size_endpoints_turn_the_offset_cursor_into_a_page_number() -> None:
    client = FakeApiClient({"items": [], "total": 45, "page": 2, "page_size": 20, "total_pages": 3})
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]
    cursor = encode_cursor(20, 20)

    await engine.execute(RecordQuery(resource="payment_plan", projection=["id"], cursor=cursor), _ctx(LEAD_PERMS))

    assert client.calls[0]["params"]["page"] == 2 and client.calls[0]["params"]["page_size"] == 20

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(
            RecordQuery(resource="payment_plan", projection=["id"], cursor=encode_cursor(7, 20)), _ctx(LEAD_PERMS)
        )
    assert excinfo.value.error.code == "QUERY_INVALID"


async def test_plain_customer_scoped_lists_are_sliced_locally_and_need_a_customer() -> None:
    products = [{**_minimal(ProductResponse), "id": "prd_1", "public_id": "prd_1", "name": "CRMWolf"}]
    client = FakeApiClient(products)
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]

    result = await engine.execute(RecordQuery(resource="product", projection=["public_id", "name"]), _ctx(LEAD_PERMS))
    assert result.rows == [{"public_id": "prd_1", "name": "CRMWolf"}] and result.total == 1

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(RecordQuery(resource="license", projection=["id"]), _ctx(LEAD_PERMS))
    assert excinfo.value.error.code == "QUERY_INVALID" and "客户" in excinfo.value.error.message

    license_client = FakeApiClient([{**_minimal(_license_response()), "id": 5, "customer_id": "cus_a"}])
    engine = RecordQueryEngine(api_client=license_client)  # type: ignore[arg-type]
    result = await engine.execute(
        RecordQuery(
            resource="license",
            projection=["id", "application_number"],
            filters=[CRMFilter(field="customer_id", operator="eq", value="cus_a")],
            related_to=EntityRef(
                ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha"
            ),
        ),
        _ctx(LEAD_PERMS),
    )
    assert license_client.calls[0]["params"] == {"customer_id": "cus_a"}
    assert result.entity_refs[0].attributes == {"customer_public_id": "cus_a"}


def _license_response() -> type[BaseModel]:
    from app.schemas.license_application import LicenseApplicationResponse

    return LicenseApplicationResponse


async def test_withheld_fields_are_rejected_without_echoing_that_they_exist() -> None:
    engine = RecordQueryEngine(api_client=FakeApiClient([]))  # type: ignore[arg-type]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(
            RecordQuery(
                resource="license",
                projection=["server_license_code"],
                filters=[CRMFilter(field="customer_id", operator="eq", value="cus_a")],
            ),
            _ctx(LEAD_PERMS),
        )
    assert excinfo.value.error.code == "QUERY_INVALID"
    assert excinfo.value.error.message == "License 没有登记可返回的字段：server_license_code"


@pytest.mark.parametrize(
    ("permissions", "scope", "code"),
    [
        (frozenset({"customer:view:all"}), "accessible", "PERMISSION_DENIED"),
        (frozenset({"contract:view:own"}), "team", "PERMISSION_DENIED"),
    ],
)
async def test_scope_and_permissions_are_decided_before_any_request(
    permissions: frozenset[str], scope: str, code: str
) -> None:
    client = FakeApiClient({"items": [], "total": 0})
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(RecordQuery(resource="contract", projection=["id"], scope=scope), _ctx(permissions))  # type: ignore[arg-type]
    assert excinfo.value.error.code == code
    assert client.calls == []


@pytest.mark.parametrize(
    ("error", "code", "retryable"),
    [
        (CRMAPIClientError("forbidden", status_code=403), "PERMISSION_DENIED", False),
        (CRMAPIClientError("bad", status_code=422), "QUERY_INVALID", False),
        (httpx.TimeoutException("slow"), "UPSTREAM_TIMEOUT", True),
        (CRMAPIClientError("down", status_code=503), "UPSTREAM_UNAVAILABLE", True),
    ],
)
async def test_transport_failures_map_to_typed_errors(error: Exception, code: str, retryable: bool) -> None:
    engine = RecordQueryEngine(api_client=FakeApiClient(None, error))  # type: ignore[arg-type]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(RecordQuery(resource="contract", projection=["id"]), _ctx(LEAD_PERMS))
    assert excinfo.value.error.code == code and excinfo.value.error.retryable is retryable


async def test_an_invalid_upstream_payload_is_an_internal_error_not_a_fake_empty_result() -> None:
    engine = RecordQueryEngine(api_client=FakeApiClient({"items": "nope"}))  # type: ignore[arg-type]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(RecordQuery(resource="contract", projection=["id"]), _ctx(LEAD_PERMS))
    assert excinfo.value.error.code == "INTERNAL_ERROR"


async def test_unregistered_objects_and_relations_are_unsupported() -> None:
    engine = RecordQueryEngine(api_client=FakeApiClient([]))  # type: ignore[arg-type]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(RecordQuery(resource="completed_work", projection=["id"]), _ctx(LEAD_PERMS))
    assert excinfo.value.error.code == "QUERY_UNSUPPORTED"

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(
            RecordQuery(
                resource="product",
                projection=["id"],
                related_to=EntityRef(
                    ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha"
                ),
            ),
            _ctx(LEAD_PERMS),
        )
    assert excinfo.value.error.code == "QUERY_INVALID"


def test_every_registered_object_declares_a_safe_projection_and_consistent_fields() -> None:
    for obj in RECORD_OBJECTS.values():
        assert obj.id_field in obj.projection and obj.display_field in obj.projection, obj.resource
        assert not obj.projection & {"server_license_code", "client_license_code", "bank_account"}, obj.resource
        for param_field in obj.params:
            assert (
                param_field not in {"customer_id"} or obj.customer_param == "customer_id" or obj.resource == "invoice"
            )


def test_cursor_round_trip_rejects_page_size_drift() -> None:
    assert decode_cursor(encode_cursor(40, 20), 20) == 40
    from app.services.agent.query.cursor import CRMQueryCursorError

    with pytest.raises(CRMQueryCursorError):
        decode_cursor(encode_cursor(40, 20), 10)


def test_list_adapter_plan_is_pure_until_executed() -> None:
    obj = RECORD_OBJECTS["opportunity"]
    adapter = ListAPIAdapter(FakeApiClient([]))  # type: ignore[arg-type]
    plan = adapter._plan(
        RecordQuery(
            resource="opportunity",
            projection=["id"],
            filters=[CRMFilter(field="expected_closing_date", operator="gte", value="2026-12-01")],
            scope="mine",
        ),
        obj,
        _ctx(frozenset({"opportunity:view:own"})),
    )
    params, sorts = plan
    assert params["expected_closing_date_start"] == "2026-12-01"
    assert params["owner_id"] == "42" and params["order_by"] == "created_time"
    assert sorts == []
    assert isinstance(obj, RecordObject)


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.execute(CreateTable(Customer.__table__))
        conn.execute(CreateTable(CustomerMember.__table__))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


class _Commitment:
    public_id = "scm_1"
    title = "给出部署方案"
    content = "12-17 前"
    commitment_type = "FOLLOW_UP"
    status = "OPEN"
    owner_id = "42"
    due_at = datetime(2026, 12, 17, 18, 0, 0)
    created_time = datetime(2026, 12, 10, 9, 0, 0)


class _FakeCrud:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def list_for_customer(self, db: Session, **kwargs: object) -> tuple[list[_Commitment], int]:
        self.calls.append(kwargs)
        return [_Commitment()], 1


async def test_commitments_read_their_crud_within_customer_visibility() -> None:
    from app.services.agent.data.adapters import COMMITMENT_OBJECT, CommitmentAdapter

    db = _session()
    db.add(
        Customer(
            id=1,
            team_id=7,
            public_id="cus_a",
            account_name="Alpha",
            city="Shanghai",
            industry="SaaS",
            owner_id="7",
            creator_id="7",
        )
    )
    db.commit()
    crud = _FakeCrud()
    adapter = CommitmentAdapter(crud)  # type: ignore[arg-type]

    page = await adapter.execute(
        RecordQuery(
            resource="sales_commitment",
            projection=["public_id", "title"],
            filters=[CRMFilter(field="customer_id", operator="eq", value="cus_a")],
        ),
        _ctx(frozenset({"customer:view:own"}), user_id=7, db=db),
        COMMITMENT_OBJECT,
    )
    assert page.rows == [{"public_id": "scm_1", "title": "给出部署方案"}]
    assert page.entity_refs[0].attributes == {"customer_public_id": "cus_a"}

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await adapter.execute(
            RecordQuery(
                resource="sales_commitment",
                projection=["public_id"],
                filters=[CRMFilter(field="customer_id", operator="eq", value="cus_a")],
            ),
            _ctx(frozenset({"customer:view:own"}), user_id=99, db=db),
            COMMITMENT_OBJECT,
        )
    assert excinfo.value.error.code == "PERMISSION_DENIED"
    assert len(crud.calls) == 1
