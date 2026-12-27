"""The page creates wired to the command ledger (CRM-306): one operation, one record, a result a retry can read.

The business writes are stubbed; what is under test is the contract around them: a request that names an
operation commits its record together with the write, a retry reads that record instead of writing again,
the same key with another payload is a conflict, and a request without headers keeps the old response.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api import customers as customers_api
from app.api import leads as leads_api
from app.api import payments as payments_api
from app.core.database import Base
from app.models.command_execution import CommandExecution
from app.models.customer import Customer
from app.schemas.customer import CustomerResponse
from app.schemas.lead import LeadResponse
from app.schemas.payment import PaymentPlanResponse


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


CUSTOMER = {"account_name": "云杉科技", "city": "上海", "product_public_id": "prod_crm"}
LEAD = {"lead_name": "睿狐科技", "city": "杭州", "contact_name": "王工", "contact_phone": "13800000000",
        "source_public_id": "src_online", "product_public_id": "prod_crm"}
PLANS = {"plans": [
    {"stage_name": "首付款", "planned_amount": 60000, "due_date": "2027-01-31"},
    {"stage_name": "尾款", "planned_amount": 40000, "due_date": "2027-06-30"},
]}
COMMAND_HEADERS = {
    "X-Operation-Id": "op_create_0001", "Idempotency-Key": "key_create_0001", "X-Correlation-Id": "corr_0001",
}


@pytest.fixture
def harness(monkeypatch):
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[CommandExecution.__table__, Customer.__table__])
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    monkeypatch.setattr(
        "app.core.deps.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [
            SimpleNamespace(code="customer:create"),
            SimpleNamespace(code="lead:create"),
            SimpleNamespace(code="payment:plan:create"),
        ],
    )
    writes = SimpleNamespace(customers=[], leads=[], plans=[])

    def create_customer(db, *, obj_in, creator_id, team_id, operator_name, commit=True):
        writes.customers.append((obj_in.account_name, commit))
        row = Customer(
            team_id=team_id, public_id=f"cus_{len(writes.customers)}", account_name=obj_in.account_name,
            city=obj_in.city, creator_id=creator_id,
        )
        db.add(row)
        db.flush()
        if commit:
            db.commit()
        return row

    monkeypatch.setattr(customers_api.customer_crud, "create", create_customer)
    monkeypatch.setattr(
        customers_api, "customer_name_conflict_error",
        lambda _db, name, _team_id, **_kwargs: (
            "客户名称已存在" if any(n == name for n, _ in writes.customers) else None
        ),
    )
    monkeypatch.setattr(
        customers_api,
        "customer_lifecycle_post_commit_coordinator",
        SimpleNamespace(prepare_in_transaction=lambda *_args, **_kwargs: None, kick=lambda _work: []),
    )
    monkeypatch.setattr(
        customers_api,
        "_customer_response",
        lambda _db, customer: CustomerResponse.model_construct(
            id=customer.public_id, public_id=customer.public_id, account_name=customer.account_name
        ),
    )

    def create_lead(db, obj_in, creator_id, team_id, *, import_by_name=False, commit=True):
        writes.leads.append((obj_in.lead_name, commit))
        return SimpleNamespace(public_id=f"lead_{len(writes.leads)}", lead_name=obj_in.lead_name)

    monkeypatch.setattr(leads_api.lead_crud, "create", create_lead)
    # The name guards stay real (they read what the writes above produced): a retry that lost its response
    # must get past them from the operation's record, while a second create under a taken name is still refused.
    monkeypatch.setattr(
        leads_api.lead_crud, "get_by_name",
        lambda _db, name, _team_id: object() if any(n == name for n, _ in writes.leads) else None,
    )
    monkeypatch.setattr(
        leads_api.customer_crud, "get_by_name",
        lambda _db, name, _team_id: object() if any(n == name for n, _ in writes.customers) else None,
    )
    monkeypatch.setattr(
        leads_api,
        "_build_lead_response",
        lambda _db, lead: LeadResponse.model_construct(public_id=lead.public_id, lead_name=lead.lead_name),
    )

    def batch_create(db, contract_id, plans_data, creator_id, team_id, *, commit=True):
        writes.plans.append((contract_id, len(plans_data), commit))
        return [SimpleNamespace(id=10 + index) for index in range(len(plans_data))]

    monkeypatch.setattr(payments_api.payment_plan_crud, "batch_create", batch_create)
    writes.contract_status = "SIGNED"
    monkeypatch.setattr(
        payments_api, "check_contract_edit_permission",
        lambda contract_id, *_args, **_kwargs: SimpleNamespace(id=contract_id, status=writes.contract_status),
    )
    monkeypatch.setattr("app.crud.contract_revoke.contract_revoke_crud.get_pending", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(payments_api, "_invoice_view", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(payments_api, "_attach_payment_plan_trade_party_names", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        payments_api, "_payment_plan_response",
        lambda plan, _invoice_view: PaymentPlanResponse.model_construct(id=plan.id),
    )

    app = FastAPI()
    for router in (customers_api.router, leads_api.router, payments_api.router):
        app.include_router(router)
    app.dependency_overrides[customers_api.get_db] = lambda: session
    app.dependency_overrides[customers_api.get_current_user_team] = lambda: 1
    app.dependency_overrides[customers_api.get_current_active_user] = lambda: SimpleNamespace(id=7, name="销售")
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, db=session, writes=writes)
    app.dependency_overrides.clear()
    session.close()
    engine.dispose()


def _ledger(db) -> list[CommandExecution]:
    return db.execute(select(CommandExecution).order_by(CommandExecution.id)).scalars().all()


CREATE_CASES = [
    ("customer", "/v1/customers/", CUSTOMER, "CUSTOMER_CREATE", "customers", "data"),
    ("lead", "/v1/leads/", LEAD, "LEAD_CREATE", "leads", "data"),
    ("plans", "/v1/payments/contracts/7/payment-plans", PLANS, "PAYMENT_PLAN_CREATE", "plans", "data"),
]


@pytest.mark.parametrize(("kind", "path", "payload", "command_type", "writes", "data_key"), CREATE_CASES,
                         ids=[case[0] for case in CREATE_CASES])
def test_a_create_that_names_an_operation_records_its_result_with_the_write(harness, kind, path, payload,
                                                                            command_type, writes, data_key):
    response = harness.client.post(path, json=payload, headers=COMMAND_HEADERS)

    assert response.status_code == 201
    body = response.json()
    assert (body["operation_id"], body["status"], body["command_type"]) == ("op_create_0001", "SUCCEEDED", command_type)
    assert body[data_key], "the created record is in the result a retry reads back"
    [row] = _ledger(harness.db)
    assert (row.command_type, row.status, row.idempotency_key) == (command_type, "SUCCEEDED", "key_create_0001")
    [written] = getattr(harness.writes, writes)
    # The write is staged; the endpoint commits it together with the record.
    assert (written[0], written[-1]) == (getattr(harness.writes, writes)[0][0], False)


def test_the_created_records_are_in_the_result(harness):
    lead_headers = {**COMMAND_HEADERS, "X-Operation-Id": "op_lead_0001", "Idempotency-Key": "key_lead_0001"}
    plan_headers = {**COMMAND_HEADERS, "X-Operation-Id": "op_plans_0001", "Idempotency-Key": "key_plans_0001"}
    customer = harness.client.post("/v1/customers/", json=CUSTOMER, headers=COMMAND_HEADERS).json()
    lead = harness.client.post("/v1/leads/", json=LEAD, headers=lead_headers).json()
    plans = harness.client.post("/v1/payments/contracts/7/payment-plans", json=PLANS, headers=plan_headers).json()

    assert customer["data"]["id"] == "cus_1" and customer["resource"]["type"] == "CUSTOMER"
    assert lead["data"]["id"] == "lead_1" and lead["resource"]["type"] == "LEAD"
    assert [item["id"] for item in plans["data"]] == [10, 11]
    assert [effect["public_id"] for effect in plans["effects"]] == ["10", "11"]


@pytest.mark.parametrize(("kind", "path", "payload", "command_type", "writes", "data_key"), CREATE_CASES,
                         ids=[case[0] for case in CREATE_CASES])
def test_a_retry_of_the_same_operation_reads_the_first_result_and_writes_nothing_new(harness, kind, path, payload,
                                                                                    command_type, writes, data_key):
    first = harness.client.post(path, json=payload, headers=COMMAND_HEADERS).json()
    count_before = len(getattr(harness.writes, writes))

    again = harness.client.post(path, json=payload, headers=COMMAND_HEADERS)

    assert again.status_code == 201
    assert again.json() == first
    assert len(getattr(harness.writes, writes)) == count_before, "the same operation never writes twice"
    assert len(_ledger(harness.db)) == 1


def test_a_retry_reads_the_first_result_even_if_the_contract_changed_meanwhile(harness):
    path = next(case[1] for case in CREATE_CASES if case[0] == "plans")
    first = harness.client.post(path, json=PLANS, headers=COMMAND_HEADERS)
    assert first.status_code == 201
    harness.writes.contract_status = "REVOKED"

    again = harness.client.post(path, json=PLANS, headers=COMMAND_HEADERS)

    assert again.status_code == 201 and again.json() == first.json()
    assert len(harness.writes.plans) == 1, "the same operation never writes twice"


def test_a_second_create_under_a_taken_name_is_still_refused_and_leaves_no_record(harness):
    harness.client.post("/v1/customers/", json=CUSTOMER, headers=COMMAND_HEADERS)

    second = harness.client.post(
        "/v1/customers/", json=CUSTOMER,
        headers={**COMMAND_HEADERS, "X-Operation-Id": "op_another", "Idempotency-Key": "key_another"},
    )

    assert second.status_code == 400 and "已存在" in second.json()["detail"]
    assert len(_ledger(harness.db)) == 1
    assert [name for name, _commit in harness.writes.customers] == ["云杉科技"]


def test_the_same_key_with_another_payload_is_a_conflict_and_writes_nothing(harness):
    harness.client.post("/v1/customers/", json=CUSTOMER, headers=COMMAND_HEADERS)

    other = harness.client.post("/v1/customers/", json={**CUSTOMER, "account_name": "另一家公司"},
                                headers=COMMAND_HEADERS)

    # The refusal names the operation that already holds the key: the caller reads that result back.
    assert other.status_code == 409
    assert other.json()["detail"] == {"operation_id": "op_create_0001", "message": "幂等键已用于其他请求"}
    assert [name for name, _commit in harness.writes.customers] == ["云杉科技"]


def test_a_refused_write_leaves_no_record_behind_so_the_next_attempt_starts_clean(harness, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise HTTPException(status_code=400, detail="客户名称已存在")

    monkeypatch.setattr(customers_api, "_ensure_customer_name_available", refuse)

    refused = harness.client.post("/v1/customers/", json=CUSTOMER, headers=COMMAND_HEADERS)

    assert refused.status_code == 400 and refused.json()["detail"] == "客户名称已存在"
    assert "operation_id" not in refused.json(), "a definite refusal is an ordinary error, not an unknown outcome"
    assert _ledger(harness.db) == [] and harness.writes.customers == []


def test_without_command_headers_the_response_keeps_its_shape_and_no_record_is_kept(harness):
    response = harness.client.post("/v1/customers/", json=CUSTOMER)

    assert response.status_code == 201
    assert response.json()["account_name"] == "云杉科技"
    assert "operation_id" not in response.json()
    assert _ledger(harness.db) == []
    # The customer write is staged and the endpoint commits it, as it always did; nothing is recorded.
    assert harness.writes.customers == [("云杉科技", False)]


def test_malformed_command_headers_are_refused_before_any_write(harness):
    long_key = {**COMMAND_HEADERS, "Idempotency-Key": "k" * 129}
    too_long = harness.client.post("/v1/leads/", json=LEAD, headers=long_key)

    assert too_long.status_code == 400 and "Idempotency-Key" in too_long.json()["detail"]
    assert harness.writes.leads == [] and _ledger(harness.db) == []
