"""Unit tests for CRM-318 backend inline-edit safety and 6 durable batch transfer endpoints."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import customers as customers_api
from app.api import leads as leads_api
from app.api import operations as operations_api
from app.api import opportunities as opportunities_api
from app.core.database import Base
from app.core.deps import (
    get_current_active_user,
    get_current_user_team,
)
from app.core.exceptions import ConflictException
from app.crud.lead import lead_crud
from app.crud.opportunity import opportunity_crud
from app.crud.permission import permission_crud
from app.models.acquisition_source import AcquisitionSource
from app.models.command_execution import CommandExecutionStatus
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.lead import Lead, LeadStatus
from app.models.operation_log import OperationLog
from app.models.opportunity import Opportunity
from app.models.team import Team, UserTeam
from app.models.user import User
from app.schemas.lead import LeadUpdate
from app.schemas.opportunity import OpportunityUpdate
from app.services import batch_transfer_service


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"

@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    renamed_indexes = []
    for table in Base.metadata.tables.values():
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()

@pytest.fixture
def seeded_env(db_session):
    """Seed 2 teams, 3 users, 1 active acquisition source, and team memberships."""
    u1 = User(id=101, email="owner@crm.local", name="林知微")
    u2 = User(id=102, email="sales@crm.local", name="陈思远")
    u3 = User(id=103, email="peer@crm.local", name="王明")
    db_session.add_all([u1, u2, u3])

    t1 = Team(id=1, name="华东大客户团队", code="TEAM01", owner_id=101)
    t2 = Team(id=2, name="华南隔离团队", code="TEAM02", owner_id=103)
    db_session.add_all([t1, t2])
    db_session.flush()

    db_session.add_all([
        UserTeam(team_id=1, user_id=101),
        UserTeam(team_id=1, user_id=102),
        UserTeam(team_id=1, user_id=103),
        UserTeam(team_id=2, user_id=103),
    ])

    src = AcquisitionSource(
        id=1,
        public_id="src_demo1",
        team_id=1,
        code="website",
        name="官网咨询",
        is_active=True,
        sort_order=1,
        created_by="101",
        updated_by="101",
    )
    db_session.add(src)
    db_session.commit()
    return {"u1": u1, "u2": u2, "u3": u3, "t1": t1, "t2": t2, "src": src}


def _make_lead(
    db_session,
    *,
    public_id: str,
    name: str,
    team_id: int = 1,
    owner_id: str | None = "101",
    status: LeadStatus = LeadStatus.FOLLOWING,
    version: int = 1,
) -> Lead:
    lead = Lead(
        public_id=public_id,
        lead_name=name,
        source="官网咨询",
        source_id=1,
        city="上海",
        contact_name="张三",
        contact_phone="13800000001",
        company_scale="201-500人",
        owner_id=owner_id,
        status=status,
        creator_id="101",
        team_id=team_id,
        version=version,
    )
    db_session.add(lead)
    db_session.commit()
    db_session.refresh(lead)
    return lead


def _make_customer(
    db_session,
    *,
    public_id: str,
    name: str,
    team_id: int = 1,
    owner_id: str | None = "103",
    status: int = 0,
    version: int = 1,
) -> Customer:
    customer = Customer(
        public_id=public_id,
        account_name=name,
        industry="ai",
        city="上海",
        company_scale="201-500人",
        source="官网咨询",
        source_id=1,
        status=status,
        owner_id=owner_id,
        creator_id="101",
        team_id=team_id,
        version=version,
    )
    db_session.add(customer)
    db_session.commit()
    db_session.refresh(customer)
    return customer


def _make_opportunity(
    db_session,
    *,
    public_id: str,
    opp_num: str,
    name: str,
    customer_id: int,
    team_id: int = 1,
    owner_id: str = "103",
    status: int = 0,
    approval_phase: str = "approved",
    total_amount: float = 600000.0,
    user_count: int = 100,
    license_type: str = "SUBSCRIPTION",
    subscription_years: int = 1,
    version: int = 1,
) -> Opportunity:
    opp = Opportunity(
        public_id=public_id,
        opportunity_number=opp_num,
        opportunity_name=name,
        customer_id=customer_id,
        total_amount=Decimal(str(total_amount)),
        user_count=user_count,
        unit_price=Decimal(str(total_amount / user_count / max(subscription_years, 1))),
        license_type=license_type,
        subscription_years=subscription_years,
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        win_probability=60,
        owner_id=owner_id,
        status=status,
        approval_phase=approval_phase,
        creator_id="101",
        team_id=team_id,
        version=version,
    )
    db_session.add(opp)
    db_session.commit()
    db_session.refresh(opp)
    return opp


def _make_contract(
    db_session,
    *,
    contract_number: str,
    customer_id: int,
    opportunity_id: int,
    team_id: int = 1,
    owner_id: str = "103",
    status: str = ContractStatus.DRAFT,
    approval_phase: str = "draft",
) -> Contract:
    contract = Contract(
        contract_number=contract_number,
        contract_name=f"合同-{contract_number}",
        customer_id=customer_id,
        opportunity_id=opportunity_id,
        user_count=100,
        total_amount=Decimal("500000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("5000.00"),
        owner_id=owner_id,
        status=status,
        approval_phase=approval_phase,
        creator_id="101",
        team_id=team_id,
    )
    db_session.add(contract)
    db_session.commit()
    db_session.refresh(contract)
    return contract


# =====================================================================
# 1. Lead & Opportunity Optimistic Lock + Lead Status Guard
# =====================================================================


def test_lead_update_optimistic_lock_and_status_guard(db_session, seeded_env):
    lead = _make_lead(db_session, public_id="lead_001", name="云杉线索", status=LeadStatus.NEW, version=2)

    # Valid update with matching expected_version succeeds & bumps version
    updated = lead_crud.update(
        db_session,
        lead,
        LeadUpdate(status=LeadStatus.FOLLOWING, city="杭州", expected_version=2),
    )
    assert updated.status == LeadStatus.FOLLOWING
    assert updated.city == "杭州"
    assert updated.version == 3

    # Stale expected_version raises ConflictException (mapped to HTTP 409)
    with pytest.raises(ConflictException, match="已被他人修改"):
        lead_crud.update(db_session, updated, LeadUpdate(city="南京", expected_version=2))
    db_session.refresh(updated)
    assert updated.city == "杭州"
    assert updated.version == 3

    # Direct status write to CONVERTED or INVALID is rejected
    with pytest.raises(ValueError, match="专用操作"):
        lead_crud.update(db_session, updated, LeadUpdate(status=LeadStatus.CONVERTED, expected_version=3))
    with pytest.raises(ValueError, match="专用操作"):
        lead_crud.update(db_session, updated, LeadUpdate(status=LeadStatus.INVALID, expected_version=3))

    # Already-converted lead cannot have status mutated via update()
    converted = _make_lead(db_session, public_id="lead_conv", name="已转化线索", status=LeadStatus.CONVERTED, version=1)
    with pytest.raises(ValueError, match="不支持直接修改状态"):
        lead_crud.update(db_session, converted, LeadUpdate(status=LeadStatus.FOLLOWING, expected_version=1))


def test_opportunity_update_optimistic_lock_and_unit_price_recalc(db_session, seeded_env):
    cust = _make_customer(db_session, public_id="cust_opp", name="华宇工业")
    opp = _make_opportunity(
        db_session,
        public_id="opp_001",
        opp_num="SJ-2026-001",
        name="华宇视觉二期",
        customer_id=cust.id,
        total_amount=800000.0,
        user_count=200,
        license_type="SUBSCRIPTION",
        subscription_years=1,
        version=3,
    )

    # Matching expected_version updates total_amount, recalculates unit_price, bumps version
    updated = opportunity_crud.update(
        db_session,
        opp,
        OpportunityUpdate(total_amount=900000.0, expected_version=3),
        operator_id="101",
    )
    assert float(updated.total_amount) == 900000.0
    assert float(updated.unit_price) == 4500.0
    assert updated.version == 4

    # Updating user_count recalculates unit_price again
    updated2 = opportunity_crud.update(
        db_session,
        updated,
        OpportunityUpdate(user_count=300, expected_version=4),
        operator_id="101",
    )
    assert updated2.user_count == 300
    assert float(updated2.unit_price) == 3000.0
    assert updated2.version == 5

    # Stale expected_version raises ConflictException without mutating
    with pytest.raises(ConflictException, match="已被他人修改"):
        opportunity_crud.update(
            db_session,
            updated2,
            OpportunityUpdate(total_amount=1000000.0, expected_version=4),
            operator_id="101",
        )
    db_session.refresh(updated2)
    assert float(updated2.total_amount) == 900000.0
    assert updated2.version == 5


# =====================================================================
# 2. Customer List current_user_access_level Projection
# =====================================================================


def test_build_customer_list_projects_current_user_access_level(db_session, seeded_env, monkeypatch):
    c_edit = _make_customer(db_session, public_id="cust_e", name="编辑协作客户", owner_id="103")
    c_view = _make_customer(db_session, public_id="cust_v", name="只读协作客户", owner_id="103")
    c_none = _make_customer(db_session, public_id="cust_n", name="无协作客户", owner_id="103")

    db_session.add_all([
        CustomerMember(team_id=1, customer_id=c_edit.id, user_id="102", member_role="SALES", access_level="EDIT", is_active=True, created_by="101"),
        CustomerMember(team_id=1, customer_id=c_view.id, user_id="102", member_role="SUPPORT", access_level="VIEW", is_active=True, created_by="101"),
    ])
    db_session.commit()

    responses = customers_api._build_customer_list_responses(
        db_session,
        [c_edit, c_view, c_none],
        team_id=1,
        permission_codes={"customer:view:all"},
        current_user_id="102",
    )
    by_id = {item.public_id: item for item in responses}
    assert by_id["cust_e"].current_user_access_level == "EDIT"
    assert by_id["cust_v"].current_user_access_level == "VIEW"
    assert by_id["cust_n"].current_user_access_level is None


# =====================================================================
# 3. Durable Batch Transfer / Return / Claim Service & HTTP Routes
# =====================================================================


def _build_batch_client(db_session, current_user: User, team_id: int, permission_codes: set[str], monkeypatch):
    app = FastAPI()
    app.include_router(customers_api.router)
    app.include_router(leads_api.router)
    app.include_router(operations_api.router)

    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda _db, _uid, _tid: [SimpleNamespace(code=c) for c in permission_codes],
    )
    monkeypatch.setattr(
        batch_transfer_service.outbound_notification_job_service,
        "queue_committed",
        lambda db, **kwargs: _record_notification(db, kwargs),
    )

    # Also patch inside owner_transfer_notification so transfer/assign notifications record cleanly
    from app.services import owner_transfer_notification

    monkeypatch.setattr(
        owner_transfer_notification.outbound_notification_job_service,
        "queue_committed",
        lambda db, **kwargs: _record_notification(db, kwargs),
    )

    app.dependency_overrides[customers_api.get_db] = lambda: db_session
    app.dependency_overrides[leads_api.get_db] = lambda: db_session
    app.dependency_overrides[operations_api.get_db] = lambda: db_session
    app.dependency_overrides[get_current_user_team] = lambda: team_id
    app.dependency_overrides[get_current_active_user] = lambda: current_user
    return TestClient(app)


_CAPTURED_NOTIFICATIONS: list[dict] = []


def _record_notification(_db, kwargs: dict) -> None:
    _CAPTURED_NOTIFICATIONS.append(kwargs)


def test_customer_batch_assign_partial_locked_contract_and_idempotent_replay(db_session, seeded_env, monkeypatch):
    _CAPTURED_NOTIFICATIONS.clear()
    u1, u2 = seeded_env["u1"], seeded_env["u2"]

    c1 = _make_customer(db_session, public_id="cust_1", name="云杉智算", owner_id="103", version=1)
    c2 = _make_customer(db_session, public_id="cust_2", name="华宇工业", owner_id="103", version=1)
    c3 = _make_customer(db_session, public_id="cust_3", name="鼎策精密制造", owner_id="103", version=1)
    c_other_team = _make_customer(db_session, public_id="cust_t2", name="他队客户", team_id=2, owner_id="103", version=1)

    # c1 has 1 following opp + 1 draft contract (both transferable)
    o1 = _make_opportunity(db_session, public_id="opp_c1", opp_num="SJ-01", name="云杉商机", customer_id=c1.id, owner_id="103", status=0)
    k1 = _make_contract(db_session, contract_number="HT-2026-001", customer_id=c1.id, opportunity_id=o1.id, owner_id="103", status=ContractStatus.DRAFT, approval_phase="draft")

    # c3 has 1 following opp + 1 pending_review locked contract (skipped!)
    o3 = _make_opportunity(db_session, public_id="opp_c3", opp_num="SJ-03", name="鼎策商机", customer_id=c3.id, owner_id="103", status=0)
    k3 = _make_contract(db_session, contract_number="HT-2026-089", customer_id=c3.id, opportunity_id=o3.id, owner_id="103", status=ContractStatus.PENDING_REVIEW, approval_phase="pending_review")

    client = _build_batch_client(
        db_session,
        current_user=u1,
        team_id=1,
        permission_codes={"customer:assign", "customer:view:all"},
        monkeypatch=monkeypatch,
    )

    payload = {
        "owner_id": str(u2.id),
        "transfer_scope": "customer_and_opportunities",
        "reason": "王明离职客户交接",
        "items": [
            {"id": c1.public_id, "expected_version": 1},
            {"id": c2.public_id, "expected_version": 99},  # stale version!
            {"id": c3.public_id, "expected_version": 1},
            {"id": c_other_team.public_id, "expected_version": 1},  # cross-team!
        ],
    }
    headers = {"X-Operation-Id": "op_batch_assign_1", "Idempotency-Key": "idem_batch_assign_1"}
    resp = client.post("/v1/customers/batch/assign", json=payload, headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["operation_id"] == "op_batch_assign_1"
    assert body["status"] == CommandExecutionStatus.PARTIAL

    data = body["data"]
    assert data["total_count"] == 4
    assert data["succeeded_count"] == 1
    assert data["partial_count"] == 1
    assert data["failed_count"] == 2

    items_by_id = {item["id"]: item for item in data["items"]}
    assert items_by_id["cust_1"]["status"] == "succeeded"
    assert items_by_id["cust_1"]["transferred_opportunities"] == 1
    assert items_by_id["cust_1"]["transferred_contracts"] == 1
    assert items_by_id["cust_1"]["version"] == 2

    assert items_by_id["cust_2"]["status"] == "failed"
    assert items_by_id["cust_2"]["code"] == "VERSION_CONFLICT"

    assert items_by_id["cust_3"]["status"] == "partial"
    assert items_by_id["cust_3"]["code"] == "LOCKED_CONTRACTS_SKIPPED"
    assert items_by_id["cust_3"]["transferred_opportunities"] == 1
    assert items_by_id["cust_3"]["transferred_contracts"] == 0
    assert items_by_id["cust_3"]["skipped_objects"][0]["public_id"] == "HT-2026-089"

    assert items_by_id["cust_t2"]["status"] == "failed"
    assert items_by_id["cust_t2"]["code"] == "NOT_FOUND"

    # Verify DB mutations & isolation
    db_session.refresh(c1)
    db_session.refresh(c2)
    db_session.refresh(c3)
    db_session.refresh(o1)
    db_session.refresh(k1)
    db_session.refresh(o3)
    db_session.refresh(k3)
    assert c1.owner_id == "102" and o1.owner_id == "102" and k1.owner_id == "102"
    assert c2.owner_id == "103" and c2.version == 1
    assert c3.owner_id == "102" and o3.owner_id == "102"
    assert k3.owner_id == "103"  # Locked contract MUST NOT be modified!

    # Operation logs written for c1 and c3 only
    logs = db_session.query(OperationLog).filter(OperationLog.event_type == "CUSTOMER_ASSIGNED").all()
    assert len(logs) == 2

    # Notifications queued with per-customer idempotency keys
    assert any("op_batch_assign_1:cust_1" in str(n.get("idempotency_key")) for n in _CAPTURED_NOTIFICATIONS)
    assert any("op_batch_assign_1:cust_3" in str(n.get("idempotency_key")) for n in _CAPTURED_NOTIFICATIONS)
    notif_count_after_first = len(_CAPTURED_NOTIFICATIONS)

    # Idempotent replay returns identical result without re-executing or bumping version
    replay_resp = client.post("/v1/customers/batch/assign", json=payload, headers=headers)
    assert replay_resp.status_code == 200
    assert replay_resp.json()["data"] == data
    db_session.refresh(c1)
    assert c1.version == 2
    assert len(_CAPTURED_NOTIFICATIONS) == notif_count_after_first

    # Poll /v1/operations/{operation_id} recovers the batch receipt
    poll_resp = client.get("/v1/operations/op_batch_assign_1")
    assert poll_resp.status_code == 200
    assert poll_resp.json()["data"] == data

    # Reusing same Idempotency-Key with different payload -> 409 IDEMPOTENCY_CONFLICT
    conflict_payload = {**payload, "reason": "不同原因"}
    conflict_resp = client.post(
        "/v1/customers/batch/assign",
        json=conflict_payload,
        headers={"X-Operation-Id": "op_batch_assign_2", "Idempotency-Key": "idem_batch_assign_1"},
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_batch_request_enforces_50_item_cap(db_session, seeded_env, monkeypatch):
    client = _build_batch_client(
        db_session,
        current_user=seeded_env["u1"],
        team_id=1,
        permission_codes={"customer:claim"},
        monkeypatch=monkeypatch,
    )
    too_many = {"items": [{"id": f"cust_{i}", "expected_version": 1} for i in range(51)]}
    resp = client.post("/v1/customers/batch/claim", json=too_many)
    assert resp.status_code == 422


def test_customer_batch_return_and_claim_per_item_permissions(db_session, seeded_env, monkeypatch):
    _CAPTURED_NOTIFICATIONS.clear()
    u2 = seeded_env["u2"]  # sales without customer:view:all

    c_own = _make_customer(db_session, public_id="cust_own", name="本人客户", owner_id="102", version=1)
    c_other = _make_customer(db_session, public_id="cust_other", name="他人客户", owner_id="103", version=1)
    c_pool = _make_customer(db_session, public_id="cust_pool", name="公海客户", owner_id=None, version=1)

    client = _build_batch_client(
        db_session,
        current_user=u2,
        team_id=1,
        permission_codes={"customer:return", "customer:claim", "customer:view:own"},
        monkeypatch=monkeypatch,
    )

    # Return: detailed_reason=None succeeds on own, FORBIDDEN on other's customer
    ret_resp = client.post(
        "/v1/customers/batch/return-to-pool",
        json={
            "return_reason": "长期未跟进",
            "detailed_reason": None,
            "items": [
                {"id": c_own.public_id, "expected_version": 1},
                {"id": c_other.public_id, "expected_version": 1},
            ],
        },
        headers={"X-Operation-Id": "op_cust_ret_1", "Idempotency-Key": "idem_cust_ret_1"},
    )
    assert ret_resp.status_code == 200
    ret_items = {item["id"]: item for item in ret_resp.json()["data"]["items"]}
    assert ret_items["cust_own"]["status"] == "succeeded"
    assert ret_items["cust_other"]["status"] == "failed"
    assert ret_items["cust_other"]["code"] == "FORBIDDEN"

    db_session.refresh(c_own)
    db_session.refresh(c_other)
    assert c_own.owner_id is None and c_own.return_reason == "长期未跟进"
    assert c_other.owner_id == "103"

    # Claim: claims c_pool and c_own (now in pool), fails on c_other (already claimed)
    claim_resp = client.post(
        "/v1/customers/batch/claim",
        json={
            "items": [
                {"id": c_pool.public_id, "expected_version": 1},
                {"id": c_other.public_id, "expected_version": 1},
            ]
        },
        headers={"X-Operation-Id": "op_cust_claim_1", "Idempotency-Key": "idem_cust_claim_1"},
    )
    assert claim_resp.status_code == 200
    claim_items = {item["id"]: item for item in claim_resp.json()["data"]["items"]}
    assert claim_items["cust_pool"]["status"] == "succeeded"
    assert claim_items["cust_other"]["status"] == "failed"
    assert claim_items["cust_other"]["code"] == "ALREADY_CLAIMED"
    db_session.refresh(c_pool)
    assert c_pool.owner_id == "102"


def test_lead_batch_assign_return_and_claim(db_session, seeded_env, monkeypatch):
    _CAPTURED_NOTIFICATIONS.clear()
    u1, u2 = seeded_env["u1"], seeded_env["u2"]

    l_new = _make_lead(db_session, public_id="lead_new", name="新线索", owner_id=None, status=LeadStatus.NEW, version=1)
    l_follow = _make_lead(db_session, public_id="lead_fol", name="跟进中线索", owner_id="103", status=LeadStatus.FOLLOWING, version=1)
    l_conv = _make_lead(db_session, public_id="lead_cv", name="已转化线索", owner_id="103", status=LeadStatus.CONVERTED, version=1)
    l_inv = _make_lead(db_session, public_id="lead_iv", name="无效线索", owner_id="103", status=LeadStatus.INVALID, version=1)

    client_mgr = _build_batch_client(
        db_session,
        current_user=u1,
        team_id=1,
        permission_codes={"lead:assign", "lead:return", "lead:claim", "lead:edit:all"},
        monkeypatch=monkeypatch,
    )

    # 1. Batch assign: l_new & l_follow succeed; l_conv & l_inv rejected with INVALID_STATE
    assign_resp = client_mgr.post(
        "/v1/leads/batch/assign",
        json={
            "owner_id": str(u2.id),
            "items": [
                {"id": l_new.public_id, "expected_version": 1},
                {"id": l_follow.public_id, "expected_version": 1},
                {"id": l_conv.public_id, "expected_version": 1},
                {"id": l_inv.public_id, "expected_version": 1},
            ],
        },
        headers={"X-Operation-Id": "op_lead_assign_1", "Idempotency-Key": "idem_lead_assign_1"},
    )
    assert assign_resp.status_code == 200
    a_items = {item["id"]: item for item in assign_resp.json()["data"]["items"]}
    assert a_items["lead_new"]["status"] == "succeeded"
    assert a_items["lead_fol"]["status"] == "succeeded"
    assert a_items["lead_cv"]["code"] == "INVALID_STATE"
    assert a_items["lead_iv"]["code"] == "INVALID_STATE"
    db_session.refresh(l_new)
    db_session.refresh(l_follow)
    assert l_new.owner_id == "102" and l_new.status == LeadStatus.FOLLOWING and l_new.version == 2
    assert l_follow.owner_id == "102" and l_follow.version == 2

    # 2. Batch return by u2 (lead:edit:own only) -> returns l_new, FORBIDDEN on l_other
    l_other = _make_lead(db_session, public_id="lead_oth", name="他人线索", owner_id="103", status=LeadStatus.FOLLOWING, version=1)
    client_sales = _build_batch_client(
        db_session,
        current_user=u2,
        team_id=1,
        permission_codes={"lead:return", "lead:claim", "lead:edit:own"},
        monkeypatch=monkeypatch,
    )
    ret_resp = client_sales.post(
        "/v1/leads/batch/return",
        json={
            "items": [
                {"id": l_new.public_id, "expected_version": 2},
                {"id": l_other.public_id, "expected_version": 1},
            ]
        },
        headers={"X-Operation-Id": "op_lead_ret_1", "Idempotency-Key": "idem_lead_ret_1"},
    )
    assert ret_resp.status_code == 200
    r_items = {item["id"]: item for item in ret_resp.json()["data"]["items"]}
    assert r_items["lead_new"]["status"] == "succeeded"
    assert r_items["lead_oth"]["code"] == "FORBIDDEN"
    db_session.refresh(l_new)
    assert l_new.owner_id is None and l_new.status == LeadStatus.NEW and l_new.version == 3

    # 3. Batch claim: claims l_new (public), rejects l_other (already claimed)
    claim_resp = client_sales.post(
        "/v1/leads/batch/claim",
        json={
            "items": [
                {"id": l_new.public_id, "expected_version": 3},
                {"id": l_other.public_id, "expected_version": 1},
            ]
        },
        headers={"X-Operation-Id": "op_lead_claim_1", "Idempotency-Key": "idem_lead_claim_1"},
    )
    assert claim_resp.status_code == 200
    c_items = {item["id"]: item for item in claim_resp.json()["data"]["items"]}
    assert c_items["lead_new"]["status"] == "succeeded"
    assert c_items["lead_oth"]["code"] == "ALREADY_CLAIMED"
    db_session.refresh(l_new)
    assert l_new.owner_id == "102" and l_new.status == LeadStatus.FOLLOWING and l_new.version == 4

    # Verify operation logs for all 3 lead batch actions
    lead_log_types = {
        log.event_type for log in db_session.query(OperationLog).filter(OperationLog.primary_resource_type == "LEAD").all()
    }
    assert {"LEAD_ASSIGNED", "LEAD_RETURNED_TO_POOL", "LEAD_CLAIMED"}.issubset(lead_log_types)


def test_inline_put_routes_return_409_on_stale_version_and_400_on_forbidden_state(db_session, seeded_env, monkeypatch):
    u1 = seeded_env["u1"]
    app = FastAPI()
    app.include_router(leads_api.router)
    app.include_router(opportunities_api.router)

    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda _db, _uid, _tid: [
            SimpleNamespace(code=c)
            for c in ("lead:edit:all", "lead:view:all", "opportunity:edit:all", "opportunity:view:all")
        ],
    )

    app.dependency_overrides[leads_api.get_db] = lambda: db_session
    app.dependency_overrides[opportunities_api.get_db] = lambda: db_session
    app.dependency_overrides[get_current_user_team] = lambda: 1
    app.dependency_overrides[get_current_active_user] = lambda: u1
    client = TestClient(app)

    # Lead PUT: 200 on matching version, 409 on stale version, 400 on direct CONVERTED write
    lead = _make_lead(db_session, public_id="lead_http_1", name="HTTP线索", owner_id="101", status=LeadStatus.NEW, version=1)
    ok_lead = client.put(f"/v1/leads/{lead.public_id}", json={"city": "深圳", "status": 1, "expected_version": 1})
    assert ok_lead.status_code == 200, ok_lead.text
    assert ok_lead.json()["version"] == 2

    stale_lead = client.put(f"/v1/leads/{lead.public_id}", json={"city": "广州", "expected_version": 1})
    assert stale_lead.status_code == 409
    assert "已被他人修改" in stale_lead.json()["detail"]

    bad_status = client.put(f"/v1/leads/{lead.public_id}", json={"status": 2, "expected_version": 2})
    assert bad_status.status_code == 400

    # Opportunity PUT: 200 recalculates unit_price & bumps version, 409 on stale version
    from app.utils.public_id import generate_public_id

    cust = _make_customer(db_session, public_id="cust_http_opp", name="HTTP商机客户", owner_id="101")
    opp = _make_opportunity(
        db_session,
        public_id=generate_public_id("opp"),
        opp_num="SJ-HTTP-1",
        name="HTTP商机",
        customer_id=cust.id,
        owner_id="101",
        status=0,
    )
    opp.version = 1
    opp.approval_phase = "approved"
    db_session.commit()

    ok_opp = client.put(
        f"/v1/opportunities/{opp.public_id}",
        json={"total_amount": 360000, "user_count": 120, "expected_version": 1},
    )
    assert ok_opp.status_code == 200, ok_opp.text
    body = ok_opp.json()
    assert body["version"] == 2

    assert float(body["unit_price"]) == 3000.0

    stale_opp = client.put(
        f"/v1/opportunities/{opp.public_id}",
        json={"total_amount": 400000, "expected_version": 1},
    )
    assert stale_opp.status_code == 409
    assert "已被他人修改" in stale_opp.json()["detail"]
    # Single-record assign on CONVERTED lead returns HTTP 400 (not 500), and unchanged status echo succeeds
    converted_lead = _make_lead(db_session, public_id="lead_http_conv", name="已转化线索", owner_id="101", status=LeadStatus.CONVERTED, version=1)
    echo_resp = client.put(f"/v1/leads/{converted_lead.public_id}", json={"city": "成都", "status": 2, "expected_version": 1})
    assert echo_resp.status_code == 200, echo_resp.text
    assert echo_resp.json()["city"] == "成都"
    assert echo_resp.json()["version"] == 2

    app2 = FastAPI()
    app2.include_router(leads_api.router)
    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda _db, _uid, _tid: [SimpleNamespace(code="lead:assign")],
    )
    app2.dependency_overrides[leads_api.get_db] = lambda: db_session
    app2.dependency_overrides[get_current_user_team] = lambda: 1
    app2.dependency_overrides[get_current_active_user] = lambda: u1
    assign_client = TestClient(app2)
    bad_assign = assign_client.post(f"/v1/leads/{converted_lead.public_id}/assign", json={"owner_id": str(seeded_env["u2"].id)})
    assert bad_assign.status_code == 400


def test_customer_inline_put_returns_populated_industry_info_and_enforces_version(
    db_session, seeded_env, monkeypatch
):
    from app.models.industry import Industry

    u1 = seeded_env["u1"]
    primary = Industry(level=1, code="finance", name="金融", sort_order=1, is_active=1)
    db_session.add(primary)
    db_session.flush()
    secondary = Industry(
        level=2,
        parent_id=primary.id,
        code="banking",
        name="银行",
        sort_order=1,
        is_active=1,
    )
    db_session.add(secondary)
    db_session.commit()

    cust = _make_customer(
        db_session,
        public_id="cust_inline_ind",
        name="行内行业客户",
        owner_id="101",
        version=1,
    )

    app = FastAPI()
    app.include_router(customers_api.router)
    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda _db, _uid, _tid: [
            SimpleNamespace(code=c)
            for c in ("customer:profile_edit:all", "customer:view:all")
        ],
    )
    app.dependency_overrides[customers_api.get_db] = lambda: db_session
    app.dependency_overrides[get_current_user_team] = lambda: 1
    app.dependency_overrides[get_current_active_user] = lambda: u1
    client = TestClient(app)

    resp = client.put(
        f"/v1/customers/{cust.public_id}",
        json={"industry": "banking", "expected_version": 1},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["industry"] == "banking"
    assert body["version"] == 2
    assert body["industry_info"] == {
        "code": "banking",
        "name": "金融/银行",
        "primary_code": "finance",
        "primary_name": "金融",
        "secondary_name": "银行",
    }

    stale = client.put(
        f"/v1/customers/{cust.public_id}",
        json={"city": "杭州", "expected_version": 1},
    )
    assert stale.status_code == 409
    assert "刷新" in stale.json()["detail"]
