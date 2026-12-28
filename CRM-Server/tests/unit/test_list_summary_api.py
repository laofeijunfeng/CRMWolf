"""Integration-style SQLite unit tests for all 9 CRM-317 list summary endpoints."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.api.business_journeys import router as business_journeys_router
from app.api.contracts import router as contracts_router
from app.api.customers import router as customers_router
from app.api.follow_up_tasks import router as follow_up_tasks_router
from app.api.invoices import invoice_router
from app.api.leads import router as leads_router
from app.api.opportunities import router as opportunities_router
from app.api.payments import router as payments_router
from app.constants.approval_phase import ApprovalPhase
from app.core import deps
from app.models.acquisition_source import AcquisitionSource
from app.models.approval import Approval, ApprovalFlow, ApprovalNode, ApprovalParticipant, ApprovalRecord
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct, CustomerStatus
from app.models.customer_activity import CustomerActivity
from app.models.customer_identity_term import CustomerIdentityTerm
from app.models.customer_license import CustomerLicense
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.deployment import DeploymentInfo
from app.models.industry import Industry
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceRedOffset,
    InvoiceReissueApplication,
    InvoiceTitle,
    InvoiceType,
)
from app.models.lead import Lead, LeadProduct, LeadSource, LeadStatus
from app.models.license_application import LicenseApplication, LicenseApplicationStatus, LicenseType
from app.models.opportunity import Opportunity, OpportunityProductModule, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.procurement import ProcurementMethod
from app.models.product import Product
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskConfirmationCase,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
    SalesCommitment,
)
from app.models.user import User, UserStatus


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


TEST_TABLES = [
    User.__table__,
    Industry.__table__,
    AcquisitionSource.__table__,
    ProcurementMethod.__table__,
    Product.__table__,
    Lead.__table__,
    LeadProduct.__table__,
    Customer.__table__,
    CustomerMember.__table__,
    CustomerProduct.__table__,
    CustomerIdentityTerm.__table__,
    Contact.__table__,
    CustomerActivity.__table__,
    DeploymentInfo.__table__,
    Opportunity.__table__,
    OpportunityProductModule.__table__,
    CustomerDealJourney.__table__,
    Contract.__table__,
    ApprovalFlow.__table__,
    ApprovalNode.__table__,
    Approval.__table__,
    ApprovalRecord.__table__,
    ApprovalParticipant.__table__,
    LicenseApplication.__table__,
    CustomerLicense.__table__,
    PaymentPlan.__table__,
    PaymentRecord.__table__,
    InvoiceTitle.__table__,
    InvoiceApplication.__table__,
    InvoiceReissueApplication.__table__,
    InvoiceRedOffset.__table__,
    SalesCommitment.__table__,
    FollowUpTask.__table__,
    FollowUpTaskConfirmationCase.__table__,
]


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    with engine.begin() as connection:
        for table in TEST_TABLES:
            connection.execute(CreateTable(table))
    Session = sessionmaker(bind=engine)
    session = Session()
    session.add_all([
        User(id=1, email="u1@example.com", name="销售甲", status=UserStatus.ACTIVE),
        User(id=2, email="u2@example.com", name="销售乙", status=UserStatus.ACTIVE),
        User(id=3, email="u3@example.com", name="其他团队成员", status=UserStatus.ACTIVE),
    ])
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def api_env(db_session, monkeypatch):
    import app.api.customers as customers_module

    test_session_factory = sessionmaker(bind=db_session.get_bind())
    monkeypatch.setattr(customers_module, "SessionLocal", test_session_factory)

    app = FastAPI()
    for router in (
        opportunities_router,
        business_journeys_router,
        customers_router,
        contracts_router,
        payments_router,
        leads_router,
        follow_up_tasks_router,
    ):
        app.include_router(router, prefix="/api")
    app.include_router(invoice_router, prefix="/api/v1")

    state = {
        "user": SimpleNamespace(id=1, name="销售甲", status="active", email="u1@example.com"),
        "team_id": 1,
        "perms": set(),
    }

    from app.crud.permission import permission_crud

    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda *args, **kwargs: [SimpleNamespace(code=code) for code in state["perms"]],
    )

    app.dependency_overrides[deps.get_db] = lambda: db_session
    app.dependency_overrides[deps.get_current_user_team] = lambda: state["team_id"]
    app.dependency_overrides[deps.get_current_active_user] = lambda: state["user"]

    def set_actor(user_id: int = 1, perms: set[str] | tuple[str, ...] = (), team_id: int = 1) -> None:
        state["user"] = SimpleNamespace(
            id=user_id,
            name=f"用户{user_id}",
            status="active",
            email=f"u{user_id}@example.com",
        )
        state["team_id"] = team_id
        state["perms"] = set(perms)

    with TestClient(app) as client:
        yield client, set_actor

    app.dependency_overrides.clear()


def _customer(
    db,
    *,
    id_: int,
    team_id: int = 1,
    name: str,
    owner_id: str | None = "1",
    city: str | None = "上海",
    license_expiry_date: date | None = None,
    license_is_permanent: bool = False,
) -> Customer:
    c = Customer(
        id=id_,
        team_id=team_id,
        public_id=f"cus_{id_:032d}",
        account_name=name,
        city=city,
        status=CustomerStatus.FOLLOWING.value,
        owner_id=owner_id,
        creator_id="1",
        license_expiry_date=license_expiry_date,
        license_is_permanent=license_is_permanent,
    )
    db.add(c)
    return c


def _opportunity(
    db,
    *,
    id_: int,
    customer_id: int,
    team_id: int = 1,
    name: str,
    owner_id: str = "1",
    total_amount: Decimal | None = Decimal("100.00"),
    user_count: int | None = 10,
    win_probability: int | None = 50,
    expected_closing_date: date | None = date(2026, 12, 31),
    status: int = OpportunityStatus.FOLLOWING.value,
    stage_name: str | None = "方案评估",
) -> Opportunity:
    opp = Opportunity(
        id=id_,
        public_id=f"opp_{id_:032d}",
        team_id=team_id,
        opportunity_number=f"OPP-{id_:04d}",
        opportunity_name=name,
        customer_id=customer_id,
        total_amount=total_amount,
        user_count=user_count,
        unit_price=Decimal("10.00"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        win_probability=win_probability,
        expected_closing_date=expected_closing_date,
        status=status,
        current_stage_name=stage_name,
        owner_id=owner_id,
        creator_id=owner_id,
    )
    db.add(opp)
    return opp


def _contract(
    db,
    *,
    id_: int,
    customer_id: int,
    opportunity_id: int = 1,
    team_id: int = 1,
    name: str,
    owner_id: str = "1",
    total_amount: Decimal = Decimal("1000.00"),
    standard_unit_price: Decimal | None = Decimal("100.00"),
    subscription_years: int | None = 1,
    user_count: int = 10,
    status: str = ContractStatus.SIGNED,
    payment_status: str = PaymentStatus.UNPAID,
    signing_date: date | None = date(2026, 6, 1),
) -> Contract:
    c = Contract(
        id=id_,
        team_id=team_id,
        contract_number=f"CT-{id_:04d}",
        contract_name=name,
        customer_id=customer_id,
        opportunity_id=opportunity_id,
        user_count=user_count,
        total_amount=total_amount,
        license_type="SUBSCRIPTION",
        standard_unit_price=standard_unit_price,
        subscription_years=subscription_years,
        signing_contact_id=1,
        signing_date=signing_date,
        status=status,
        approval_phase=ApprovalPhase.APPROVED.value,
        payment_status=payment_status,
        owner_id=owner_id,
        creator_id=owner_id,
    )
    db.add(c)
    return c


def test_opportunities_summary_metrics_pagination_parity_and_blank_text(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="客户一", owner_id="1")
    _customer(db_session, id_=2, name="外团队客户", owner_id="3", team_id=2)

    _opportunity(
        db_session,
        id_=1,
        customer_id=1,
        name="商机A",
        owner_id="1",
        total_amount=Decimal("100.50"),
        user_count=10,
        win_probability=40,
        expected_closing_date=date(2026, 11, 1),
        stage_name="需求确认",
    )
    _opportunity(
        db_session,
        id_=2,
        customer_id=1,
        name="商机B",
        owner_id="1",
        total_amount=Decimal("200.00"),
        user_count=30,
        win_probability=80,
        expected_closing_date=date(2026, 11, 20),
        stage_name="",  # blank text should count as empty
    )
    _opportunity(
        db_session,
        id_=3,
        customer_id=1,
        name="商机C",
        owner_id="2",
        total_amount=Decimal("300.00"),
        user_count=20,
        win_probability=60,
        expected_closing_date=date(2026, 12, 15),
        stage_name=None,
    )
    # Cross-team opportunity must never be counted
    _opportunity(
        db_session,
        id_=4,
        customer_id=2,
        team_id=2,
        name="外团队商机",
        owner_id="3",
        total_amount=Decimal("99999.00"),
        user_count=500,
        win_probability=100,
    )
    db_session.commit()

    # view:all sees 3 records in team 1
    set_actor(user_id=1, perms={"opportunity:view:all"})
    summary_all = client.post("/api/v1/opportunities/summary", json={"tab": "all", "filters": []})
    assert summary_all.status_code == 200, summary_all.text
    body = summary_all.json()
    assert body["total"] == 3
    assert body["hidden_columns"] == []

    amt = body["columns"]["total_amount"]
    assert amt["kind"] == "currency"
    assert amt["sum"] == pytest.approx(600.5)
    assert amt["avg"] == pytest.approx(200.17)
    assert amt["max"] == pytest.approx(300.0)
    assert amt["min"] == pytest.approx(100.5)
    assert amt["filled_count"] == 3
    assert amt["empty_count"] == 0

    uc = body["columns"]["user_count"]
    assert uc["kind"] == "number"
    assert uc["sum"] == pytest.approx(60.0)
    assert uc["avg"] == pytest.approx(20.0)
    assert uc["max"] == pytest.approx(30.0)
    assert uc["min"] == pytest.approx(10.0)
    assert uc["filled_count"] == 3
    assert uc["empty_count"] == 0

    wp = body["columns"]["win_probability"]
    assert wp["kind"] == "percent"
    assert wp["sum"] == pytest.approx(180.0)
    assert wp["avg"] == pytest.approx(60.0)
    assert wp["max"] == pytest.approx(80.0)
    assert wp["min"] == pytest.approx(40.0)

    ecd = body["columns"]["expected_closing_date"]
    assert ecd["kind"] == "date"
    assert ecd["filled_count"] == 3
    assert ecd["empty_count"] == 0
    assert ecd["sum"] is None

    # Blank text ("") and NULL both counted as empty for text columns with treats_blank_as_empty
    stage = body["columns"]["stage_name"]
    assert stage["kind"] == "text"
    assert stage["filled_count"] == 1
    assert stage["empty_count"] == 2

    # Pagination parity: page 1 and page 2 list totals both match summary.total
    page1 = client.get("/api/v1/opportunities/", params={"skip": 0, "limit": 1})
    page2 = client.get("/api/v1/opportunities/", params={"skip": 1, "limit": 1})
    assert page1.status_code == 200
    assert page2.status_code == 200
    assert len(page1.json()["items"]) == 1
    assert len(page2.json()["items"]) == 1
    assert page1.json()["total"] == body["total"]
    assert page2.json()["total"] == body["total"]

    # Multi-role scoping: same filter under view:own (without :export) returns only user 1's 2 rows
    set_actor(user_id=1, perms={"opportunity:view:own"})
    summary_own = client.post("/api/v1/opportunities/summary", json={"tab": "all", "filters": []})
    assert summary_own.status_code == 200, summary_own.text
    own_body = summary_own.json()
    assert own_body["total"] == 2
    assert own_body["columns"]["total_amount"]["sum"] == pytest.approx(300.5)


def test_summary_empty_result_and_all_null_numeric_column(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="客户一", owner_id="1")
    _opportunity(
        db_session,
        id_=1,
        customer_id=1,
        name="进行中商机",
        owner_id="1",
        total_amount=Decimal("500.00"),
        user_count=10,
    )
    # Two contracts with nullable numeric column subscription_years=None across all rows
    _contract(
        db_session,
        id_=1,
        customer_id=1,
        opportunity_id=1,
        name="全空年限合同A",
        owner_id="1",
        total_amount=Decimal("500.00"),
        subscription_years=None,
    )
    _contract(
        db_session,
        id_=2,
        customer_id=1,
        opportunity_id=1,
        name="全空年限合同B",
        owner_id="1",
        total_amount=Decimal("700.00"),
        subscription_years=None,
    )
    db_session.commit()

    set_actor(user_id=1, perms={"opportunity:view:own", "contract:view:own"})

    # All-NULL numeric column -> sum/avg/max/min are None, empty_count == total, filled_count == 0
    resp_all_null = client.post("/api/v1/contracts/summary", json={"tab": "all", "filters": []})
    assert resp_all_null.status_code == 200
    years = resp_all_null.json()["columns"]["subscription_years"]
    assert years == {
        "kind": "number",
        "sum": None,
        "avg": None,
        "max": None,
        "min": None,
        "empty_count": 2,
        "filled_count": 0,
    }

    # Empty result set -> total=0, numeric columns have None stats and 0 empty/filled counts
    resp_empty = client.post(
        "/api/v1/opportunities/summary",
        json={"tab": "won", "filters": []},
    )
    assert resp_empty.status_code == 200
    empty_body = resp_empty.json()
    assert empty_body["total"] == 0
    assert empty_body["columns"]["total_amount"] == {
        "kind": "currency",
        "sum": None,
        "avg": None,
        "max": None,
        "min": None,
        "empty_count": 0,
        "filled_count": 0,
    }

def test_business_journeys_summary_progress_and_metric_permission_gating(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="旅程客户A", owner_id="1")
    _customer(db_session, id_=2, name="旅程客户B", owner_id="1")

    # Journey 1: WON opp (50%) + SIGNED contract (20%) + COMPLETED payment (20%) = 90%
    opp1 = _opportunity(
        db_session,
        id_=1,
        customer_id=1,
        name="旅程商机1",
        owner_id="1",
        total_amount=Decimal("1000.00"),
        win_probability=100,
        status=OpportunityStatus.WON.value,
    )
    # Journey 2: ACTIVE opp with 40% win_probability -> 50 * 40 // 100 = 20%
    opp2 = _opportunity(
        db_session,
        id_=2,
        customer_id=2,
        name="旅程商机2",
        owner_id="1",
        total_amount=Decimal("500.00"),
        win_probability=40,
        status=OpportunityStatus.FOLLOWING.value,
    )
    db_session.flush()

    j1 = CustomerDealJourney(
        id=1,
        team_id=1,
        public_id="dj_00000000000000000000000000000001",
        customer_id=1,
        primary_opportunity_id=opp1.id,
        name="旅程一",
        status=DealJourneyStatus.WON,
        started_at=datetime(2026, 5, 1, 10, 0, 0),
        last_event_at=datetime(2026, 6, 1, 10, 0, 0),
    )
    j2 = CustomerDealJourney(
        id=2,
        team_id=1,
        public_id="dj_00000000000000000000000000000002",
        customer_id=2,
        primary_opportunity_id=opp2.id,
        name="旅程二",
        status=DealJourneyStatus.ACTIVE,
        started_at=datetime(2026, 5, 2, 10, 0, 0),
        last_event_at=datetime(2026, 6, 2, 10, 0, 0),
    )
    db_session.add_all([j1, j2])
    db_session.flush()

    c1 = _contract(
        db_session,
        id_=1,
        customer_id=1,
        opportunity_id=opp1.id,
        name="旅程合同1",
        owner_id="1",
        total_amount=Decimal("1000.00"),
        status=ContractStatus.SIGNED,
        payment_status=PaymentStatus.COMPLETED,
    )
    c1.deal_journey_id = j1.id
    db_session.flush()
    plan1 = PaymentPlan(
        id=1,
        team_id=1,
        contract_id=c1.id,
        deal_journey_id=j1.id,
        plan_number="PP-J1",
        stage_name="全款",
        planned_amount=Decimal("1000.00"),
        due_date=date(2026, 6, 15),
        status=PaymentPlanStatus.COMPLETED,
    )
    db_session.add(plan1)
    db_session.flush()
    db_session.add(PaymentRecord(
        id=1,
        team_id=1,
        payment_plan_id=plan1.id,
        deal_journey_id=j1.id,
        record_number="PR-J1",
        actual_amount=Decimal("1000.00"),
        payment_date=date(2026, 6, 10),
        confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        approval_phase=ApprovalPhase.APPROVED.value,
        creator_id="1",
    ))
    db_session.commit()

    # User WITHOUT contract:view:* or payment:view:* -> restricted metric columns hidden
    set_actor(user_id=1, perms={"customer:view:own", "opportunity:view:own"})
    restricted_resp = client.post("/api/v1/business-journeys/summary", json={"tab": "all", "filters": []})
    assert restricted_resp.status_code == 200, restricted_resp.text
    r_body = restricted_resp.json()
    assert r_body["total"] == 2
    assert set(r_body["hidden_columns"]) == {
        "contract_amount",
        "payment_remaining_amount",
        "payment_progress",
    }
    for hidden_col in ("contract_amount", "payment_remaining_amount", "payment_progress"):
        assert hidden_col not in r_body["columns"]
    assert r_body["columns"]["amount"]["sum"] == pytest.approx(1500.0)
    progress = r_body["columns"]["cumulative_progress_percent"]
    assert progress["kind"] == "percent"
    assert progress["sum"] == pytest.approx(110.0)
    assert progress["avg"] == pytest.approx(55.0)
    assert progress["max"] == pytest.approx(90.0)
    assert progress["min"] == pytest.approx(20.0)
    assert progress["filled_count"] == 2
    assert progress["empty_count"] == 0

    # Filtering by unauthorized metric column is rejected with 403
    forbidden_filter = client.post(
        "/api/v1/business-journeys/summary",
        json={
            "tab": "all",
            "filters": [{"field": "contract_amount", "op": "gte", "value": 100}],
        },
    )
    assert forbidden_filter.status_code == 403

    # User WITH contract:view:own and payment:view:own sees all metric columns
    set_actor(
        user_id=1,
        perms={"customer:view:own", "opportunity:view:own", "contract:view:own", "payment:view:own"},
    )
    full_resp = client.post("/api/v1/business-journeys/summary", json={"tab": "all", "filters": []})
    assert full_resp.status_code == 200, full_resp.text
    f_body = full_resp.json()
    assert f_body["hidden_columns"] == []
    assert f_body["columns"]["contract_amount"]["sum"] == pytest.approx(1000.0)
    assert f_body["columns"]["payment_remaining_amount"]["sum"] == pytest.approx(0.0)
    assert f_body["columns"]["payment_progress"]["max"] == pytest.approx(100.0)


def test_customers_summary_tabs_and_q3a_metric_permission_gating(api_env, db_session):
    client, set_actor = api_env
    owned = _customer(
        db_session,
        id_=1,
        name="我的大客户",
        owner_id="1",
        city="北京",
        license_expiry_date=None,
        license_is_permanent=True,  # permanent -> filled, NOT empty
    )
    collab = _customer(
        db_session,
        id_=2,
        name="协作客户",
        owner_id="2",
        city="",  # blank text -> empty
        license_expiry_date=None,
        license_is_permanent=False,
    )
    _customer(db_session, id_=3, name="他人客户", owner_id="2", city="深圳")
    _customer(db_session, id_=4, name="公海客户", owner_id=None, city="杭州")
    _customer(db_session, id_=5, name="外团队客户", owner_id="3", team_id=2, city="广州")
    db_session.flush()

    db_session.add(CustomerMember(
        team_id=1, customer_id=collab.id, user_id="1", is_active=True, created_by="2"
    ))
    _opportunity(
        db_session,
        id_=1,
        customer_id=owned.id,
        name="客户1在途商机",
        owner_id="1",
        total_amount=Decimal("2500.00"),
        status=OpportunityStatus.FOLLOWING.value,
    )
    c1 = _contract(
        db_session,
        id_=1,
        customer_id=owned.id,
        opportunity_id=1,
        name="客户1有效合同",
        owner_id="1",
        total_amount=Decimal("4000.00"),
        status=ContractStatus.SIGNED,
    )
    c1.total_paid_amount = Decimal("1500.00")
    db_session.flush()
    pp1 = PaymentPlan(
        id=1,
        team_id=1,
        contract_id=c1.id,
        plan_number="PP-C1",
        stage_name="一期款",
        planned_amount=Decimal("4000.00"),
        due_date=date(2026, 12, 31),
        status=PaymentPlanStatus.PARTIAL,
    )
    db_session.add(pp1)
    db_session.flush()
    db_session.add(PaymentRecord(
        id=1,
        team_id=1,
        payment_plan_id=pp1.id,
        record_number="PR-C1",
        actual_amount=Decimal("1500.00"),
        payment_date=date(2026, 6, 10),
        confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        approval_phase=ApprovalPhase.APPROVED.value,
        creator_id="1",
    ))
    db_session.commit()

    # Tab coverage under customer:view:own + opportunity:view:own (WITHOUT contract/payment perms)
    set_actor(user_id=1, perms={"customer:view:own", "opportunity:view:own"})
    all_resp = client.post("/api/v1/customers/summary", json={"tab": "all", "filters": []})
    assert all_resp.status_code == 200, all_resp.text
    all_body = all_resp.json()
    # User 1 owns cus 1 and collaborates on cus 2
    assert all_body["total"] == 2
    assert all_body["columns"]["license_expiry_date"]["filled_count"] == 1
    assert all_body["columns"]["license_expiry_date"]["empty_count"] == 1
    assert all_body["columns"]["city"]["filled_count"] == 1
    assert all_body["columns"]["city"]["empty_count"] == 1
    assert all_body["columns"]["open_opportunity_amount"]["sum"] == pytest.approx(2500.0)

    expected_hidden = {
        "total_contract_amount",
        "contract_count",
        "last_contract_signed_date",
        "total_paid_amount",
        "pending_payment_amount",
        "overdue_payment_amount",
        "payment_health_status",
    }
    assert expected_hidden == set(all_body["hidden_columns"])
    for key in expected_hidden:
        assert key not in all_body["columns"]

    # Collaborated tab sees only cus 2
    collab_resp = client.post("/api/v1/customers/summary", json={"tab": "collaborated", "filters": []})
    assert collab_resp.status_code == 200
    assert collab_resp.json()["total"] == 1

    # Public tab sees only cus 4
    public_resp = client.post("/api/v1/customers/summary", json={"tab": "public", "filters": []})
    assert public_resp.status_code == 200
    assert public_resp.json()["total"] == 1

    # Q3=A: GET /api/v1/customers/ and GET /api/v1/customers/{id} mask contract & payment metrics to None
    list_resp = client.get("/api/v1/customers/")
    assert list_resp.status_code == 200, list_resp.text
    owned_list_item = next(item for item in list_resp.json()["items"] if item["public_id"] == owned.public_id)
    assert owned_list_item["open_opportunity_amount"] == pytest.approx(2500.0)
    for key in expected_hidden:
        assert owned_list_item[key] is None

    detail_resp = client.get(f"/api/v1/customers/{owned.public_id}")
    assert detail_resp.status_code == 200, detail_resp.text
    detail_body = detail_resp.json()
    assert detail_body["open_opportunity_amount"] == pytest.approx(2500.0)
    for key in expected_hidden:
        assert detail_body[key] is None

    # Q3=A: Filtering, sorting, and exporting by unauthorized metric columns all return 403
    filter_summary_403 = client.post(
        "/api/v1/customers/summary",
        json={"tab": "all", "filters": [{"field": "total_contract_amount", "op": "gte", "value": 100}]},
    )
    assert filter_summary_403.status_code == 403

    filter_list_403 = client.get(
        "/api/v1/customers/",
        params={"filters": json.dumps([{"field": "total_paid_amount", "op": "gte", "value": 100}])},
    )
    assert filter_list_403.status_code == 403

    sort_list_403 = client.get(
        "/api/v1/customers/",
        params={"sorts": json.dumps([{"field": "total_contract_amount", "direction": "desc"}])},
    )
    assert sort_list_403.status_code == 403

    # Export endpoint with customer:export but still lacking contract:view:* returns 403
    set_actor(user_id=1, perms={"customer:view:own", "customer:export"})
    export_403 = client.post(
        "/api/v1/customers/export",
        json={
            "fields": ["account_name", "total_contract_amount"],
            "tab": "all",
            "filters": [],
            "sorts": [],
        },
    )
    assert export_403.status_code == 403

    # With full permissions, /summary, list, and detail expose contract & payment metrics
    set_actor(
        user_id=1,
        perms={"customer:view:all", "opportunity:view:all", "contract:view:all", "payment:view:all"},
    )
    full_summary = client.post("/api/v1/customers/summary", json={"tab": "all", "filters": []})
    assert full_summary.status_code == 200
    full_body = full_summary.json()
    assert full_body["total"] == 4  # all 4 team-1 customers (excludes team 2)
    assert full_body["hidden_columns"] == []
    assert full_body["columns"]["total_contract_amount"]["sum"] == pytest.approx(4000.0)
    assert full_body["columns"]["total_paid_amount"]["sum"] == pytest.approx(1500.0)
    assert full_body["columns"]["pending_payment_amount"]["sum"] == pytest.approx(2500.0)

    full_list = client.get("/api/v1/customers/")
    assert full_list.status_code == 200
    full_list_item = next(item for item in full_list.json()["items"] if item["public_id"] == owned.public_id)
    assert full_list_item["total_contract_amount"] == pytest.approx(4000.0)
    assert full_list_item["total_paid_amount"] == pytest.approx(1500.0)

    full_detail = client.get(f"/api/v1/customers/{owned.public_id}")
    assert full_detail.status_code == 200
    assert full_detail.json()["total_contract_amount"] == pytest.approx(4000.0)
    assert full_detail.json()["total_paid_amount"] == pytest.approx(1500.0)


def test_contracts_summary_permanent_license_counts_as_filled(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="合同客户", owner_id="1")

    c1 = _contract(
        db_session,
        id_=1,
        customer_id=1,
        name="永久授权合同",
        owner_id="1",
        total_amount=Decimal("5000.00"),
        standard_unit_price=Decimal("250.00"),
        subscription_years=None,
        user_count=20,
        status=ContractStatus.SIGNED,
    )
    c2 = _contract(
        db_session,
        id_=2,
        customer_id=1,
        name="有期授权合同",
        owner_id="1",
        total_amount=Decimal("3000.00"),
        standard_unit_price=Decimal("150.00"),
        subscription_years=2,
        user_count=20,
        status=ContractStatus.SIGNED,
    )
    _contract(
        db_session,
        id_=3,
        customer_id=1,
        name="草稿无授权合同",
        owner_id="1",
        total_amount=Decimal("2000.00"),
        standard_unit_price=Decimal("200.00"),
        subscription_years=1,
        user_count=10,
        status=ContractStatus.DRAFT,
    )
    db_session.flush()

    # Permanent official issued license (expiry_date=None, is_permanent=True) -> filled_count!
    db_session.add(LicenseApplication(
        id=1,
        team_id=1,
        application_number="LIC-001",
        customer_id=1,
        contract_id=c1.id,
        expiry_date=None,
        is_permanent=True,
        license_type=LicenseType.OFFICIAL,
        authorized_users=50,
        status=LicenseApplicationStatus.ISSUED,
        approval_phase=ApprovalPhase.APPROVED.value,
        applicant_id="1",
    ))
    # Dated official issued license -> filled_count!
    db_session.add(LicenseApplication(
        id=2,
        team_id=1,
        application_number="LIC-002",
        customer_id=1,
        contract_id=c2.id,
        expiry_date=date(2028, 1, 1),
        is_permanent=False,
        license_type=LicenseType.OFFICIAL,
        authorized_users=30,
        status=LicenseApplicationStatus.ISSUED,
        approval_phase=ApprovalPhase.APPROVED.value,
        applicant_id="1",
    ))
    # Contract 3 has no issued official license -> empty_count!
    db_session.commit()

    set_actor(user_id=1, perms={"contract:view:own"})  # no :export required
    resp = client.post("/api/v1/contracts/summary", json={"tab": "all", "filters": []})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    assert body["columns"]["total_amount"]["sum"] == pytest.approx(10000.0)
    assert body["columns"]["license_expiry_date"]["filled_count"] == 2
    assert body["columns"]["license_expiry_date"]["empty_count"] == 1
    # license_authorized_users prefers issued official license (50, 30) and falls back to contract.user_count (10)
    assert body["columns"]["license_authorized_users"]["sum"] == pytest.approx(90.0)

    # SIGNED tab only includes c1 and c2 -> both have license_expiry_date filled (1 permanent + 1 dated)
    signed_resp = client.post("/api/v1/contracts/summary", json={"tab": "SIGNED", "filters": []})
    assert signed_resp.status_code == 200
    signed_body = signed_resp.json()
    assert signed_body["total"] == 2
    assert signed_body["columns"]["license_expiry_date"]["filled_count"] == 2
    assert signed_body["columns"]["license_expiry_date"]["empty_count"] == 0


def test_payment_plans_and_records_and_invoices_summaries(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="回款客户1", owner_id="1")
    _customer(db_session, id_=2, name="回款客户2", owner_id="2")

    c1 = _contract(db_session, id_=1, customer_id=1, name="合同1", owner_id="1", total_amount=Decimal("6000.00"))
    c2 = _contract(db_session, id_=2, customer_id=2, name="合同2", owner_id="2", total_amount=Decimal("4000.00"))
    db_session.flush()

    pp1 = PaymentPlan(
        id=1,
        team_id=1,
        contract_id=c1.id,
        plan_number="PP-001",
        stage_name="首付款",
        planned_amount=Decimal("1000.00"),
        due_date=date(2026, 7, 1),
        status=PaymentPlanStatus.COMPLETED,
    )
    pp2 = PaymentPlan(
        id=2,
        team_id=1,
        contract_id=c1.id,
        plan_number="PP-002",
        stage_name="",  # blank text -> empty
        planned_amount=Decimal("2000.00"),
        due_date=date(2026, 7, 15),
        status=PaymentPlanStatus.PENDING,
    )
    pp3 = PaymentPlan(
        id=3,
        team_id=1,
        contract_id=c2.id,
        plan_number="PP-003",
        stage_name="他人合同款",
        planned_amount=Decimal("4000.00"),
        due_date=date(2026, 8, 1),
        status=PaymentPlanStatus.PENDING,
    )
    db_session.add_all([pp1, pp2, pp3])
    db_session.flush()

    db_session.add_all([
        PaymentRecord(
            id=1,
            team_id=1,
            payment_plan_id=pp1.id,
            record_number="PR-001",
            actual_amount=Decimal("1000.00"),
            renewal_amount=Decimal("600.00"),
            expansion_amount=Decimal("400.00"),
            renewal_headcount=12,
            expansion_headcount=8,
            payment_date=date(2026, 7, 2),
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            approval_phase=ApprovalPhase.APPROVED.value,
            creator_id="1",
        ),
        PaymentRecord(
            id=2,
            team_id=1,
            payment_plan_id=pp3.id,
            record_number="PR-002",
            actual_amount=Decimal("1500.00"),
            renewal_amount=None,
            expansion_amount=None,
            renewal_headcount=None,
            expansion_headcount=None,
            payment_date=date(2026, 8, 2),
            confirmation_status=PaymentConfirmationStatus.PENDING,
            approval_phase=ApprovalPhase.DRAFT.value,
            creator_id="2",
        ),
    ])

    db_session.add_all([
        InvoiceApplication(
            id=1,
            team_id=1,
            application_number="INV-001",
            customer_id=1,
            contract_id=c1.id,
            opportunity_id=1,
            payment_plan_id=pp1.id,
            invoice_amount=Decimal("1000.00"),
            invoice_type=InvoiceType.VAT_NORMAL,
            status=InvoiceApplicationStatus.ISSUED,
            applicant_id="1",
            invoice_title_id=1,
            invoice_title_type="COMPANY",
            invoice_title_text="测试公司A",
            invoice_taxpayer_id="TAX-A",
            issued_time=datetime(2026, 7, 5, 10, 0, 0),
        ),
        InvoiceApplication(
            id=2,
            team_id=1,
            application_number="INV-002",
            customer_id=1,
            contract_id=c1.id,
            opportunity_id=1,
            payment_plan_id=pp2.id,
            invoice_amount=Decimal("500.00"),
            invoice_type=InvoiceType.VAT_SPECIAL,
            status=InvoiceApplicationStatus.PENDING_REVIEW,
            applicant_id="1",
            invoice_title_id=1,
            invoice_title_type="COMPANY",
            invoice_title_text="测试公司A",
            invoice_taxpayer_id="TAX-A",
            issued_time=None,
        ),
        InvoiceApplication(
            id=3,
            team_id=1,
            application_number="INV-003",
            customer_id=2,
            contract_id=c2.id,
            opportunity_id=1,
            payment_plan_id=pp3.id,
            invoice_amount=Decimal("4000.00"),
            invoice_type=InvoiceType.VAT_NORMAL,
            status=InvoiceApplicationStatus.ISSUED,
            applicant_id="2",
            invoice_title_id=2,
            invoice_title_type="COMPANY",
            invoice_title_text="测试公司B",
            invoice_taxpayer_id="TAX-B",
            issued_time=datetime(2026, 8, 5, 10, 0, 0),
        ),
    ])
    db_session.commit()

    # 1. Payment plans: view:own (without :export) vs view:all
    set_actor(user_id=1, perms={"payment:view:own"})
    pp_own = client.post("/api/v1/payments/payment-plans/summary", json={"tab": "all", "filters": []})
    assert pp_own.status_code == 200, pp_own.text
    assert pp_own.json()["total"] == 2
    assert pp_own.json()["columns"]["planned_amount"]["sum"] == pytest.approx(3000.0)
    assert pp_own.json()["columns"]["due_date"]["filled_count"] == 2
    assert pp_own.json()["columns"]["due_date"]["empty_count"] == 0
    assert pp_own.json()["columns"]["stage_name"]["filled_count"] == 1
    assert pp_own.json()["columns"]["stage_name"]["empty_count"] == 1

    set_actor(user_id=1, perms={"payment:view:all"})
    pp_all = client.post("/api/v1/payments/payment-plans/summary", json={"tab": "pending", "filters": []})
    assert pp_all.status_code == 200
    assert pp_all.json()["total"] == 2
    assert pp_all.json()["columns"]["planned_amount"]["sum"] == pytest.approx(6000.0)

    # 2. Payment records: including extra_specs (renewal/expansion amount & headcount)
    set_actor(user_id=1, perms={"payment:view:own"})
    pr_own = client.post("/api/v1/payments/payment-records/summary", json={"tab": "all", "filters": []})
    assert pr_own.status_code == 200, pr_own.text
    pr_own_body = pr_own.json()
    assert pr_own_body["total"] == 1
    assert pr_own_body["columns"]["actual_amount"]["sum"] == pytest.approx(1000.0)
    assert pr_own_body["columns"]["renewal_amount"]["sum"] == pytest.approx(600.0)
    assert pr_own_body["columns"]["expansion_amount"]["sum"] == pytest.approx(400.0)
    assert pr_own_body["columns"]["renewal_headcount"]["sum"] == pytest.approx(12.0)
    assert pr_own_body["columns"]["expansion_headcount"]["sum"] == pytest.approx(8.0)

    set_actor(user_id=1, perms={"payment:view:all"})
    pr_all = client.post("/api/v1/payments/payment-records/summary", json={"tab": "all", "filters": []})
    assert pr_all.status_code == 200
    assert pr_all.json()["total"] == 2
    assert pr_all.json()["columns"]["actual_amount"]["sum"] == pytest.approx(2500.0)
    assert pr_all.json()["columns"]["expansion_amount"]["empty_count"] == 1
    assert pr_all.json()["columns"]["expansion_amount"]["filled_count"] == 1

    # 3. Invoice applications: view:own (without :export) vs view:all + tab="invoiced"
    set_actor(user_id=1, perms={"invoice:view:own"})
    inv_own = client.post("/api/v1/invoice-applications/summary", json={"tab": "all", "filters": []})
    assert inv_own.status_code == 200, inv_own.text
    inv_own_body = inv_own.json()
    assert inv_own_body["total"] == 2
    assert inv_own_body["columns"]["invoice_amount"]["sum"] == pytest.approx(1500.0)
    assert inv_own_body["columns"]["issued_time"]["filled_count"] == 1
    assert inv_own_body["columns"]["issued_time"]["empty_count"] == 1

    set_actor(user_id=1, perms={"invoice:view:all"})
    inv_invoiced = client.post("/api/v1/invoice-applications/summary", json={"tab": "invoiced", "filters": []})
    assert inv_invoiced.status_code == 200
    assert inv_invoiced.json()["total"] == 2
    assert inv_invoiced.json()["columns"]["invoice_amount"]["sum"] == pytest.approx(5000.0)


def test_leads_summary_all_and_public_tabs_and_scoping(api_env, db_session):
    client, set_actor = api_env
    db_session.add_all([
        Lead(
            id=1,
            team_id=1,
            public_id="lead_00000000000000000000000000000001",
            lead_name="我的线索A",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="上海",
            contact_name="张三",
            contact_phone="13800000001",
            owner_id="1",
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=2,
            team_id=1,
            public_id="lead_00000000000000000000000000000002",
            lead_name="我的线索B",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="",  # blank text -> empty
            contact_name="李四",
            contact_phone="",  # blank text -> empty
            owner_id="1",
            creator_id="1",
            status=LeadStatus.FOLLOWING.value,
        ),
        Lead(
            id=3,
            team_id=1,
            public_id="lead_00000000000000000000000000000003",
            lead_name="他人线索",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="北京",
            contact_name="王五",
            contact_phone="13800000003",
            owner_id="2",
            creator_id="2",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=4,
            team_id=1,
            public_id="lead_00000000000000000000000000000004",
            lead_name="公海线索",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="成都",
            contact_name="赵六",
            contact_phone="",  # blank text -> empty
            owner_id=None,
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=5,
            team_id=2,
            public_id="lead_00000000000000000000000000000005",
            lead_name="外团队线索",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="广州",
            contact_name="钱七",
            contact_phone="13800000005",
            owner_id="3",
            creator_id="3",
            status=LeadStatus.NEW.value,
        ),
    ])
    db_session.commit()

    # view:own (without :export) sees user 1's 2 leads
    set_actor(user_id=1, perms={"lead:view:own"})
    own_resp = client.post("/api/v1/leads/summary", json={"tab": "all", "filters": []})
    assert own_resp.status_code == 200, own_resp.text
    own_body = own_resp.json()
    assert own_body["total"] == 2
    assert own_body["columns"]["city"]["filled_count"] == 1
    assert own_body["columns"]["city"]["empty_count"] == 1
    assert own_body["columns"]["contact_phone"]["filled_count"] == 1
    assert own_body["columns"]["contact_phone"]["empty_count"] == 1

    # public tab sees only team 1's unowned lead
    pub_resp = client.post("/api/v1/leads/summary", json={"tab": "public", "filters": []})
    assert pub_resp.status_code == 200, pub_resp.text
    assert pub_resp.json()["total"] == 1
    assert pub_resp.json()["columns"]["contact_phone"]["empty_count"] == 1

    # view:all sees all 4 leads in team 1 (excludes team 2)
    set_actor(user_id=1, perms={"lead:view:all"})
    all_resp = client.post("/api/v1/leads/summary", json={"tab": "all", "filters": []})
    assert all_resp.status_code == 200
    assert all_resp.json()["total"] == 4

def test_follow_up_tasks_summary_scoped_to_current_owner(api_env, db_session):
    client, set_actor = api_env
    _customer(db_session, id_=1, name="跟进客户A", owner_id="1")
    _customer(db_session, id_=2, name="跟进客户B", owner_id="2")

    db_session.add_all([
        FollowUpTask(
            id=1,
            public_id="fut_00000000000000000000000000000001",
            team_id=1,
            customer_id=1,
            owner_id="1",
            creator_id="1",
            title="回访报价",
            description="发送最新报价单",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 10, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:1",
            task_hash="hash_1",
        ),
        FollowUpTask(
            id=2,
            public_id="fut_00000000000000000000000000000002",
            team_id=1,
            customer_id=1,
            owner_id="1",
            creator_id="1",
            title="",  # empty title + None description -> tracking_content empty
            description=None,
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 12, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:2",
            task_hash="hash_2",
        ),
        FollowUpTask(
            id=3,
            public_id="fut_00000000000000000000000000000003",
            team_id=1,
            customer_id=1,
            owner_id="1",
            creator_id="1",
            title="已完成跟进",
            description="已确认",
            status=FollowUpTaskStatus.COMPLETED,
            due_at=datetime(2026, 9, 1, 10, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:3",
            task_hash="hash_3",
        ),
        # Another owner's task in same team -> MUST NOT appear for user 1
        FollowUpTask(
            id=4,
            public_id="fut_00000000000000000000000000000004",
            team_id=1,
            customer_id=2,
            owner_id="2",
            creator_id="2",
            title="他人任务",
            description="不应可见",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 11, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:4",
            task_hash="hash_4",
        ),
    ])
    db_session.commit()

    set_actor(user_id=1, perms={"customer:view:all"})

    # Default tab="open" returns user 1's 2 open tasks only
    open_resp = client.post("/api/v1/follow-up-tasks/summary", json={"tab": "open", "filters": []})
    assert open_resp.status_code == 200, open_resp.text
    open_body = open_resp.json()
    assert open_body["total"] == 2
    assert open_body["columns"]["tracking_time"]["kind"] == "date"
    assert open_body["columns"]["tracking_time"]["filled_count"] == 2
    assert open_body["columns"]["tracking_time"]["empty_count"] == 0
    assert open_body["columns"]["tracking_content"]["filled_count"] == 1
    assert open_body["columns"]["tracking_content"]["empty_count"] == 1
    assert open_body["columns"]["status_label"]["filled_count"] == 2

    # tab="all" returns user 1's 3 tasks (still excluding user 2's task)
    all_resp = client.post("/api/v1/follow-up-tasks/summary", json={"tab": "all", "filters": []})
    assert all_resp.status_code == 200
    assert all_resp.json()["total"] == 3


def test_summary_base_view_permission_gates(api_env, db_session):
    client, set_actor = api_env
    c1 = _customer(db_session, id_=1, name="客户A", owner_id="1")
    _customer(db_session, id_=2, name="公海客户", owner_id=None)
    _opportunity(db_session, id_=1, customer_id=c1.id, name="商机A", owner_id="1")
    db_session.add_all([
        Lead(
            id=1,
            team_id=1,
            public_id="lead_00000000000000000000000000000101",
            lead_name="线索A",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="上海",
            contact_name="张三",
            contact_phone="13800000101",
            owner_id="1",
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=2,
            team_id=1,
            public_id="lead_00000000000000000000000000000102",
            lead_name="公海线索",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="北京",
            contact_name="李四",
            contact_phone="13800000102",
            owner_id=None,
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        CustomerMember(
            id=1,
            team_id=1,
            customer_id=c1.id,
            user_id="2",
            member_role="COLLABORATOR",
            access_level="VIEW",
            is_active=True,
            created_by="1",
        ),
    ])
    db_session.commit()

    # Zero-permission user and user with unrelated permission get 403 on all 3 endpoints
    for perms in (set(), {"contract:view:own"}):
        set_actor(user_id=1, perms=perms)
        assert client.post("/api/v1/opportunities/summary", json={"tab": "all", "filters": []}).status_code == 403
        assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": []}).status_code == 403
        assert client.post("/api/v1/leads/summary", json={"tab": "public", "filters": []}).status_code == 403
        assert client.post("/api/v1/customers/summary", json={"tab": "all", "filters": []}).status_code == 403
        assert client.post("/api/v1/customers/summary", json={"tab": "collaborated", "filters": []}).status_code == 403
        assert client.post("/api/v1/customers/summary", json={"tab": "public", "filters": []}).status_code == 403

    # Claim-only permission unlocks public tab only
    set_actor(user_id=1, perms={"lead:claim"})
    assert client.post("/api/v1/leads/summary", json={"tab": "public", "filters": []}).status_code == 200
    assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": []}).status_code == 403

    set_actor(user_id=1, perms={"customer:claim"})
    assert client.post("/api/v1/customers/summary", json={"tab": "public", "filters": []}).status_code == 200
    assert client.post("/api/v1/customers/summary", json={"tab": "all", "filters": []}).status_code == 403

    # Active CustomerMember without customer:view:* can summarize collaborated/all customers, not public
    set_actor(user_id=2, perms=set())
    collab_resp = client.post("/api/v1/customers/summary", json={"tab": "collaborated", "filters": []})
    assert collab_resp.status_code == 200, collab_resp.text
    assert collab_resp.json()["total"] == 1
    all_collab_resp = client.post("/api/v1/customers/summary", json={"tab": "all", "filters": []})
    assert all_collab_resp.status_code == 200, all_collab_resp.text
    assert all_collab_resp.json()["total"] == 1
    assert client.post("/api/v1/customers/summary", json={"tab": "public", "filters": []}).status_code == 403


def test_summary_filter_bounds_reject_oversized_payloads(api_env):
    client, set_actor = api_env
    set_actor(user_id=1, perms={"lead:view:all"})

    # > 50 filters -> 422
    too_many = [{"field": "lead_name", "op": "contains", "value": "a"} for _ in range(51)]
    assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": too_many}).status_code == 422

    # String value > 500 chars -> 422
    long_str = [{"field": "lead_name", "op": "contains", "value": "x" * 501}]
    assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": long_str}).status_code == 422

    # List value > 200 items -> 422
    long_list = [{"field": "status", "op": "in", "value": ["NEW"] * 201}]
    assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": long_list}).status_code == 422

    # List value containing a string element > 500 chars -> 422
    long_list_elem = [{"field": "status", "op": "in", "value": ["ok", "y" * 501]}]
    assert client.post("/api/v1/leads/summary", json={"tab": "all", "filters": long_list_elem}).status_code == 422


def test_follow_up_tasks_summary_scoped_by_customer_id(api_env, db_session):
    client, set_actor = api_env
    cus_a = _customer(db_session, id_=1, name="客户甲", owner_id="1")
    cus_b = _customer(db_session, id_=2, name="客户乙", owner_id="1")
    cus_other = _customer(db_session, id_=3, name="他人客户", owner_id="2")
    db_session.add_all([
        FollowUpTask(
            id=11,
            public_id="fut_00000000000000000000000000000011",
            team_id=1,
            customer_id=cus_a.id,
            owner_id="1",
            creator_id="1",
            title="跟进甲1",
            description="内容",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 10, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:11",
            task_hash="hash_11",
        ),
        FollowUpTask(
            id=12,
            public_id="fut_00000000000000000000000000000012",
            team_id=1,
            customer_id=cus_a.id,
            owner_id="1",
            creator_id="1",
            title="",
            description=None,
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 11, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:12",
            task_hash="hash_12",
        ),
        FollowUpTask(
            id=13,
            public_id="fut_00000000000000000000000000000013",
            team_id=1,
            customer_id=cus_b.id,
            owner_id="1",
            creator_id="1",
            title="跟进乙1",
            description="内容",
            status=FollowUpTaskStatus.OPEN,
            due_at=datetime(2026, 9, 12, 14, 0, 0),
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="act:13",
            task_hash="hash_13",
        ),
    ])
    db_session.commit()

    set_actor(user_id=1, perms={"customer:view:own"})

    # Scoped to cus_a: total=2, 1 filled + 1 empty tracking_content
    resp_a = client.post(
        "/api/v1/follow-up-tasks/summary",
        json={"tab": "open", "customer_id": cus_a.public_id, "filters": []},
    )
    assert resp_a.status_code == 200, resp_a.text
    body_a = resp_a.json()
    assert body_a["total"] == 2
    assert body_a["columns"]["tracking_content"]["filled_count"] == 1
    assert body_a["columns"]["tracking_content"]["empty_count"] == 1

    # Scoped to cus_b: total=1, 1 filled + 0 empty tracking_content
    resp_b = client.post(
        "/api/v1/follow-up-tasks/summary",
        json={"tab": "open", "customer_id": cus_b.public_id, "filters": []},
    )
    assert resp_b.status_code == 200, resp_b.text
    body_b = resp_b.json()
    assert body_b["total"] == 1
    assert body_b["columns"]["tracking_content"]["filled_count"] == 1
    assert body_b["columns"]["tracking_content"]["empty_count"] == 0

    # Invisible customer -> 403; nonexistent customer -> 400
    assert client.post(
        "/api/v1/follow-up-tasks/summary",
        json={"tab": "open", "customer_id": cus_other.public_id, "filters": []},
    ).status_code == 403
    assert client.post(
        "/api/v1/follow-up-tasks/summary",
        json={"tab": "open", "customer_id": "cus_99999999999999999999999999999999", "filters": []},
    ).status_code == 400


def test_list_query_text_contains_escapes_like_wildcards(api_env, db_session):
    client, set_actor = api_env
    db_session.add_all([
        Lead(
            id=21,
            team_id=1,
            public_id="lead_00000000000000000000000000000021",
            lead_name="普通线索",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="上海",
            contact_name="联系人A",
            contact_phone="13800000021",
            owner_id="1",
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=22,
            team_id=1,
            public_id="lead_00000000000000000000000000000022",
            lead_name="折扣50%专享",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="北京",
            contact_name="联系人B",
            contact_phone="13800000022",
            owner_id="1",
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
        Lead(
            id=23,
            team_id=1,
            public_id="lead_00000000000000000000000000000023",
            lead_name="vip_01",
            source=LeadSource.WEBSITE_INQUIRY.value,
            city="深圳",
            contact_name="联系人C",
            contact_phone="13800000023",
            owner_id="1",
            creator_id="1",
            status=LeadStatus.NEW.value,
        ),
    ])
    db_session.commit()

    set_actor(user_id=1, perms={"lead:view:all"})

    pct_resp = client.post(
        "/api/v1/leads/summary",
        json={"tab": "all", "filters": [{"field": "lead_name", "op": "contains", "value": "%"}]},
    )
    assert pct_resp.status_code == 200, pct_resp.text
    assert pct_resp.json()["total"] == 1

    underscore_resp = client.post(
        "/api/v1/leads/summary",
        json={"tab": "all", "filters": [{"field": "lead_name", "op": "contains", "value": "_"}]},
    )
    assert underscore_resp.status_code == 200, underscore_resp.text
    assert underscore_resp.json()["total"] == 1

    not_pct_resp = client.post(
        "/api/v1/leads/summary",
        json={"tab": "all", "filters": [{"field": "lead_name", "op": "not_contains", "value": "%"}]},
    )
    assert not_pct_resp.status_code == 200, not_pct_resp.text
    assert not_pct_resp.json()["total"] == 2


def test_business_journeys_summary_batches_progress_calculation(api_env, db_session, monkeypatch):
    import app.api.business_journeys as bj_module

    monkeypatch.setattr(bj_module, "_PROGRESS_BATCH_SIZE", 2)
    client, set_actor = api_env
    cus = _customer(db_session, id_=1, name="批处理客户", owner_id="1")
    for idx, win_prob in enumerate((20, 40, 60, 80, 100), start=1):
        opp = _opportunity(
            db_session,
            id_=idx,
            customer_id=cus.id,
            name=f"批处理商机{idx}",
            owner_id="1",
            win_probability=win_prob,
            status=OpportunityStatus.WON.value if win_prob == 100 else OpportunityStatus.FOLLOWING.value,
        )
        db_session.add(
            CustomerDealJourney(
                id=idx,
                public_id=f"dj_{idx:032d}",
                team_id=1,
                customer_id=cus.id,
                primary_opportunity_id=opp.id,
                name=f"旅程{idx}",
                status=DealJourneyStatus.WON if win_prob == 100 else DealJourneyStatus.ACTIVE,
                started_at=datetime(2026, 5, idx, 10, 0, 0),
                last_event_at=datetime(2026, 6, idx, 10, 0, 0),
            )
        )
    db_session.commit()

    set_actor(user_id=1, perms={"customer:view:all", "opportunity:view:all"})
    resp = client.post("/api/v1/business-journeys/summary", json={"tab": "all", "filters": []})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Progress values: 10, 20, 30, 40, 50 -> sum=150, avg=30, min=10, max=50
    assert body["total"] == 5
    prog = body["columns"]["cumulative_progress_percent"]
    assert prog["sum"] == 150.0
    assert prog["avg"] == 30.0
    assert prog["min"] == 10.0
    assert prog["max"] == 50.0
