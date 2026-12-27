"""Unified business-journey API contract tests."""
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

from app import main as app_main
from app.constants.approval_phase import ApprovalPhase
from app.core import database, deps
from app.core.database import Base
from app.crud.permission import permission_crud
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent, DealJourneyStatus
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceRedOffset,
    InvoiceReissueApplication,
    InvoiceTitle,
)
from app.models.opportunity import Opportunity, OpportunityProductModule
from app.models.payment import (
    PaymentConfirmationStatus,
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)
from app.models.product import Product, ProductModule
from app.models.user import User, UserStatus


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):  # noqa: ARG001
    return "INTEGER"


@pytest.fixture()
def api_env(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Customer.__table__,
        Contact.__table__,
        CustomerMember.__table__,
        CustomerProduct.__table__,
        Product.__table__,
        Opportunity.__table__,
        ProductModule.__table__,
        OpportunityProductModule.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceTitle.__table__,
        InvoiceApplication.__table__,
        InvoiceReissueApplication.__table__,
        InvoiceRedOffset.__table__,
    ]
    renamed_indexes = []
    for table in tables:
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name

    Session = sessionmaker(bind=engine)
    db = Session()
    current_user = SimpleNamespace(id=1, name="销售张", status="active")
    db.add_all(
        [
            User(id=1, email="sales@example.com", name="销售张", status=UserStatus.ACTIVE),
            User(id=2, email="other@example.com", name="销售李", status=UserStatus.ACTIVE),
        ]
    )
    db.commit()

    env = SimpleNamespace(
        db=db,
        current_user=current_user,
        permissions=["customer:view:all"],
        seed_index=0,
    )

    def _permission_stub(_db, _user_id, team_id=None):  # noqa: ARG001
        return [SimpleNamespace(code=code) for code in env.permissions]

    monkeypatch.setattr(permission_crud, "get_user_permissions", _permission_stub)

    app = FastAPI()
    app.include_router(app_main.api_router)
    app.dependency_overrides[database.get_db] = lambda: db
    app.dependency_overrides[deps.get_db] = lambda: db
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: current_user

    with TestClient(app) as client:
        env.client = client
        yield env

    db.close()
    engine.dispose()


def seed_journey(
    env,
    *,
    customer_owner: str = "1",
    opportunity_owner: str = "1",
    product_name: str | None = None,
    approval_phase: str = ApprovalPhase.APPROVED.value,
    status: str = DealJourneyStatus.ACTIVE,
    total_amount: str = "10000",
    actual_amount: str | None = None,
    win_probability: int = 20,
    created_time: datetime | None = None,
    expected_closing_date: date | None = None,
    last_event_at: datetime | None = None,
) -> CustomerDealJourney:
    env.seed_index += 1
    suffix = str(env.seed_index)
    customer = Customer(
        team_id=1,
        account_name=f"客户{suffix}",
        city="上海",
        owner_id=customer_owner,
        creator_id="1",
    )
    env.db.add(customer)
    env.db.flush()

    product = None
    if product_name is not None:
        product = Product(
            team_id=1,
            code=f"PRODUCT-{suffix}",
            name=product_name,
            created_by="1",
        )
        env.db.add(product)
        env.db.flush()

    created_time = created_time or datetime(2026, 3, env.seed_index, 10, 0, 0)
    opportunity = Opportunity(
        team_id=1,
        opportunity_number=f"OPP-{suffix}",
        opportunity_name=f"商机{suffix}",
        customer_id=customer.id,
        product_id=product.id if product is not None else None,
        total_amount=Decimal(total_amount),
        actual_amount=Decimal(actual_amount) if actual_amount is not None else None,
        user_count=10,
        unit_price=Decimal("1000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=expected_closing_date or date(2026, 9, env.seed_index),
        owner_id=opportunity_owner,
        creator_id="1",
        approval_phase=approval_phase,
        created_time=created_time,
        win_probability=win_probability,
    )
    env.db.add(opportunity)
    env.db.flush()

    journey = CustomerDealJourney(
        team_id=1,
        customer_id=customer.id,
        primary_opportunity_id=opportunity.id,
        name=f"旅程{suffix}",
        status=status,
        started_at=created_time,
        last_event_at=last_event_at or created_time,
    )
    env.db.add(journey)
    env.db.flush()
    opportunity.deal_journey_id = journey.id
    env.db.commit()
    env.db.refresh(journey)
    return journey


def seed_customer_member(
    env,
    *,
    customer_id: int,
    user_id: str,
    access_level: str,
    is_active: bool = True,
) -> CustomerMember:
    member = CustomerMember(
        team_id=1,
        customer_id=customer_id,
        user_id=user_id,
        member_role="PRESALES",
        access_level=access_level,
        created_by="1",
        is_active=is_active,
    )
    env.db.add(member)
    env.db.commit()
    return member


def test_detail_returns_journey_and_full_primary_opportunity(api_env):
    journey = seed_journey(api_env, product_name="Hifox CRM")

    response = api_env.client.get(f"/v1/business-journeys/{journey.public_id}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["journey"]["public_id"] == journey.public_id
    assert body["primary_opportunity"]["public_id"].startswith("opp_")
    assert body["primary_opportunity"]["deal_journey_id"] == journey.public_id
    assert body["primary_opportunity"]["customer_id"].startswith("cus_")
    assert body["primary_opportunity"]["customer_name"].startswith("客户")
    assert body["primary_opportunity"]["product_name"] == "Hifox CRM"


def test_detail_returns_null_primary_opportunity(api_env):
    journey = seed_journey(api_env)
    opportunity = api_env.db.query(Opportunity).filter(Opportunity.id == journey.primary_opportunity_id).one()
    opportunity.deal_journey_id = None
    journey.primary_opportunity_id = None
    api_env.db.commit()

    response = api_env.client.get(f"/v1/business-journeys/{journey.public_id}")

    assert response.status_code == 200, response.text
    assert response.json()["journey"]["public_id"] == journey.public_id
    assert response.json()["journey"]["primary_opportunity"] is None
    assert response.json()["primary_opportunity"] is None


def test_progress_agrees_across_business_and_customer_reads_without_changing_stage(api_env):
    journey = seed_journey(api_env)
    opportunity = api_env.db.get(Opportunity, journey.primary_opportunity_id)
    opportunity.status = 1
    customer = api_env.db.get(Customer, journey.customer_id)
    contract = Contract(
        team_id=1,
        contract_number="CONTRACT-PROGRESS",
        contract_name="已签署合同",
        customer_id=customer.id,
        opportunity_id=opportunity.id,
        deal_journey_id=journey.id,
        user_count=10,
        total_amount=Decimal("10000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("1000"),
        status=ContractStatus.SIGNED,
        payment_status=PaymentStatus.COMPLETED,
        total_paid_amount=Decimal("10000"),
        owner_id="1",
        creator_id="1",
    )
    api_env.db.add(contract)
    api_env.db.flush()
    plan = PaymentPlan(
        team_id=1,
        contract_id=contract.id,
        deal_journey_id=journey.id,
        plan_number="PLAN-PROGRESS",
        stage_name="全款",
        planned_amount=Decimal("10000"),
        due_date=date(2026, 9, 1),
        status="COMPLETED",
    )
    api_env.db.add(plan)
    api_env.db.flush()
    application = InvoiceApplication(
        team_id=1,
        application_number="INVOICE-PROGRESS",
        customer_id=customer.id,
        contract_id=contract.id,
        opportunity_id=opportunity.id,
        payment_plan_id=plan.id,
        deal_journey_id=journey.id,
        invoice_amount=Decimal("10000"),
        invoice_type="VAT_NORMAL",
        status=InvoiceApplicationStatus.ISSUED,
        applicant_id="1",
        invoice_title_type="COMPANY",
        invoice_title_text=customer.account_name,
        invoice_taxpayer_id="TAX-PROGRESS",
        invoice_file_path="invoices/progress.pdf",
    )
    api_env.db.add(application)
    api_env.db.commit()

    def assert_progress(expected, expected_stage="payment_processing"):
        paths = (
            "/v1/business-journeys",
            f"/v1/business-journeys/{journey.public_id}",
            f"/v1/customers/{customer.public_id}/deal-journeys",
            f"/v1/customers/{customer.public_id}/deal-journeys/{journey.public_id}",
        )
        bodies = []
        for path in paths:
            response = api_env.client.get(path)
            assert response.status_code == 200, response.text
            bodies.append(response.json())
        items = (bodies[0]["items"][0], bodies[1]["journey"], bodies[2][0], bodies[3])
        for item in items:
            assert item["public_id"] == journey.public_id
            assert type(item["cumulative_progress_percent"]) is int
            assert item["cumulative_progress_percent"] == expected
            assert item["current_board_stage"] == expected_stage

    assert_progress(100)

    api_env.db.add(InvoiceRedOffset(
        team_id=1,
        invoice_application_id=application.id,
        source_type="MANUAL",
        red_invoice_file_path="invoices/progress-red.pdf",
        created_by="1",
    ))
    api_env.db.commit()
    assert_progress(90)

    contract.status = ContractStatus.DRAFT
    contract.payment_status = PaymentStatus.UNPAID
    api_env.db.commit()
    assert_progress(50)
    reissue = InvoiceReissueApplication(
        team_id=1,
        application_number="REISSUE-PROGRESS",
        original_invoice_application_id=application.id,
        applicant_id="1",
        reason="替换发票",
        status="COMPLETED",
        approval_phase=ApprovalPhase.APPROVED.value,
        new_invoice_file_path="invoices/progress-replacement.pdf",
        invoice_title_type="COMPANY",
        invoice_title_text=customer.account_name,
        invoice_taxpayer_id="TAX-PROGRESS",
        invoice_amount=Decimal("10000"),
        invoice_type="VAT_NORMAL",
    )
    api_env.db.add(reissue)
    api_env.db.commit()
    assert_progress(60)

    reissue.status = "DRAFT"
    api_env.db.commit()
    assert_progress(50)

    reissue.status = "COMPLETED"
    api_env.db.commit()
    assert_progress(60)

    contract.status = ContractStatus.SIGNED
    api_env.db.commit()
    assert_progress(80)

    opportunity.status = 0
    api_env.db.commit()
    assert_progress(40)

    opportunity.current_win_probability = 80
    api_env.db.commit()
    assert_progress(70)

    journey.status = DealJourneyStatus.COMPLETED
    api_env.db.commit()
    # The status column changes the stage only; the number stays the milestone
    # sum (deal 40 + signed 20 + invoiced 10 + paid 0), as CRM-311 requires.
    assert_progress(70, "completed")


def test_fully_paid_journey_with_a_revoked_sibling_moves_to_the_completed_column(api_env):
    """Acceptance 2 + 3 of CRM-311 through the read APIs: the last confirmed payment
    completes the journey even though a revoked sibling contract is still unpaid,
    and the invoice gap stays visible as 90%."""
    journey = seed_journey(api_env, status=DealJourneyStatus.WON)
    opportunity = api_env.db.get(Opportunity, journey.primary_opportunity_id)
    opportunity.status = 1
    customer = api_env.db.get(Customer, journey.customer_id)
    contract_kwargs = {
        "team_id": 1,
        "customer_id": customer.id,
        "opportunity_id": opportunity.id,
        "deal_journey_id": journey.id,
        "user_count": 10,
        "total_amount": Decimal("10000"),
        "license_type": "SUBSCRIPTION",
        "subscription_years": 1,
        "standard_unit_price": Decimal("1000"),
        "owner_id": "1",
        "creator_id": "1",
    }
    paid = Contract(
        contract_number="CONTRACT-PAID",
        contract_name="已回清合同",
        status=ContractStatus.SIGNED,
        payment_status=PaymentStatus.COMPLETED,
        total_paid_amount=Decimal("10000"),
        signing_date=date(2026, 8, 1),
        **contract_kwargs,
    )
    revoked = Contract(
        contract_number="CONTRACT-REVOKED",
        contract_name="已撤销合同",
        status=ContractStatus.REVOKED,
        payment_status=PaymentStatus.UNPAID,
        **contract_kwargs,
    )
    api_env.db.add_all([paid, revoked])
    api_env.db.flush()
    plan = PaymentPlan(
        team_id=1,
        contract_id=paid.id,
        deal_journey_id=journey.id,
        plan_number="PLAN-PAID",
        stage_name="全款",
        planned_amount=Decimal("10000"),
        due_date=date(2026, 9, 1),
        status=PaymentPlanStatus.COMPLETED,
    )
    api_env.db.add(plan)
    api_env.db.flush()
    api_env.db.add(PaymentRecord(
        team_id=1,
        payment_plan_id=plan.id,
        deal_journey_id=journey.id,
        record_number="RECORD-PAID",
        actual_amount=Decimal("10000"),
        payment_date=date(2026, 9, 20),
        creator_id="1",
        confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        approval_phase=ApprovalPhase.APPROVED.value,
        confirmed_time=datetime(2026, 9, 20, 15, 30),
    ))
    api_env.db.commit()

    from app.services.deal_journey_service import deal_journey_service

    # The payment write path calls this; here it stands in for the approval.
    refreshed = deal_journey_service.refresh_closure_status(api_env.db, journey.id)
    api_env.db.commit()
    assert refreshed.status == DealJourneyStatus.COMPLETED

    api_env.permissions = ["customer:view:all", "contract:view:all", "payment:view:all"]
    board_body = api_env.client.get("/v1/business-journeys/board").json()
    completed = next(column for column in board_body["columns"] if column["key"] == "completed")
    assert [card["public_id"] for card in completed["cards"]] == [journey.public_id]
    assert completed["count"] == 1
    assert board_body["summary"]["completed_count"] == 1
    assert board_body["summary"]["active_count"] == 0

    list_body = api_env.client.get("/v1/business-journeys").json()
    item = next(item for item in list_body["items"] if item["public_id"] == journey.public_id)
    assert item["status"] == DealJourneyStatus.COMPLETED
    assert item["current_board_stage"] == "completed"
    assert item["current_board_stage_label"] == "已完成"
    assert item["cumulative_progress_percent"] == 90
    assert item["contract_summary"]["count"] == 1  # the revoked sibling is out of scope
    assert item["payment_summary"]["remaining_amount"] == 0.0
    assert item["closed_at"] == "2026-09-20T15:30:00"



def test_detail_requires_public_journey_id(api_env):
    journey = seed_journey(api_env)

    response = api_env.client.get(f"/v1/business-journeys/{journey.id}")

    assert response.status_code == 404
    assert response.json()["detail"] == "业务旅程不存在"


def _journey_public_ids(body: dict) -> set[str]:
    return {
        card["public_id"]
        for column in body["columns"]
        for card in column["cards"]
    }


def test_unapproved_primary_opportunity_appears_in_list_and_board(api_env):
    journey = seed_journey(
        api_env,
        approval_phase=ApprovalPhase.DRAFT.value,
        win_probability=20,
    )

    list_response = api_env.client.get("/v1/business-journeys")
    board_response = api_env.client.get("/v1/business-journeys/board")

    assert list_response.status_code == 200, list_response.text
    assert board_response.status_code == 200, board_response.text
    assert list_response.json()["items"][0]["public_id"] == journey.public_id
    assert list_response.json()["items"][0]["current_board_stage"] == "early_communication"
    card = next(card for column in board_response.json()["columns"] for card in column["cards"])
    assert card["public_id"] == journey.public_id
    assert card["current_board_stage"] == "early_communication"


def test_board_and_list_share_filtered_ids(api_env):
    seed_journey(api_env, product_name="Hifox")
    seed_journey(api_env, product_name="Apifox")
    params = {"filters": json.dumps([{"field": "product_name", "op": "eq", "value": "Hifox"}])}

    list_response = api_env.client.get("/v1/business-journeys", params=params)
    board_response = api_env.client.get("/v1/business-journeys/board", params=params)

    assert list_response.status_code == 200, list_response.text
    assert board_response.status_code == 200, board_response.text
    list_body = list_response.json()
    board_body = board_response.json()
    assert _journey_public_ids(board_body) == {item["public_id"] for item in list_body["items"]}
    assert board_body["summary"]["total_count"] == list_body["total"]


def test_board_uses_public_ids_and_unified_opportunity_amount(api_env):
    journey = seed_journey(api_env, total_amount="10000", actual_amount="7500")

    list_body = api_env.client.get("/v1/business-journeys").json()
    board_body = api_env.client.get("/v1/business-journeys/board").json()
    column = next(col for col in board_body["columns"] if col["cards"])
    card = column["cards"][0]

    assert card["public_id"] == journey.public_id
    assert "journey_id" not in card
    assert card["customer_id"].startswith("cus_")
    assert card["primary_opportunity"]["public_id"].startswith("opp_")
    assert card["amount"] == 10000.0
    assert column["amount"] == 10000.0
    assert board_body["summary"]["total_amount"] == 10000.0
    assert list_body["items"][0]["amount"] == 10000.0


def test_won_opportunity_total_amount_syncs_across_all_journey_views(api_env):
    won_journey = seed_journey(
        api_env,
        status=DealJourneyStatus.WON,
        total_amount="10000",
        actual_amount="7500",
    )
    other_journey = seed_journey(
        api_env,
        status=DealJourneyStatus.ACTIVE,
        total_amount="20000",
        actual_amount=None,
    )
    won_customer = api_env.db.get(Customer, won_journey.customer_id)
    won_opp = api_env.db.get(Opportunity, won_journey.primary_opportunity_id)

    # Edit won opportunity's current total_amount while historical actual_amount remains unchanged.
    won_opp.total_amount = Decimal("150000")
    api_env.db.commit()

    # List view + amount filter + amount sort
    list_body = api_env.client.get("/v1/business-journeys").json()
    list_amounts = {item["public_id"]: item["amount"] for item in list_body["items"]}
    assert list_amounts[won_journey.public_id] == 150000.0
    assert list_amounts[other_journey.public_id] == 20000.0

    filtered_new = api_env.client.get(
        "/v1/business-journeys",
        params={"filters": json.dumps([{"field": "amount", "op": "eq", "value": 150000}])},
    ).json()
    assert [item["public_id"] for item in filtered_new["items"]] == [won_journey.public_id]

    filtered_old_actual = api_env.client.get(
        "/v1/business-journeys",
        params={"filters": json.dumps([{"field": "amount", "op": "eq", "value": 7500}])},
    ).json()
    assert filtered_old_actual["items"] == []

    sorted_desc = api_env.client.get(
        "/v1/business-journeys",
        params={"sorts": json.dumps([{"field": "amount", "direction": "desc"}])},
    ).json()
    assert [item["public_id"] for item in sorted_desc["items"]] == [
        won_journey.public_id,
        other_journey.public_id,
    ]

    sorted_asc = api_env.client.get(
        "/v1/business-journeys",
        params={"sorts": json.dumps([{"field": "amount", "direction": "asc"}])},
    ).json()
    assert [item["public_id"] for item in sorted_asc["items"]] == [
        other_journey.public_id,
        won_journey.public_id,
    ]

    # Board view (card, column total, top summary)
    board_body = api_env.client.get("/v1/business-journeys/board").json()
    won_column = next(
        col
        for col in board_body["columns"]
        if any(card["public_id"] == won_journey.public_id for card in col["cards"])
    )
    won_card = next(card for card in won_column["cards"] if card["public_id"] == won_journey.public_id)
    assert won_card["amount"] == 150000.0
    assert won_column["amount"] == 150000.0
    assert board_body["summary"]["total_amount"] == 170000.0

    # Journey detail view
    detail_resp = api_env.client.get(f"/v1/business-journeys/{won_journey.public_id}")
    assert detail_resp.status_code == 200, detail_resp.text
    detail_body = detail_resp.json()
    assert detail_body["journey"]["amount"] == 150000.0
    assert float(detail_body["primary_opportunity"]["total_amount"]) == 150000.0

    # Customer detail deal journeys view
    customer_journeys_resp = api_env.client.get(f"/v1/customers/{won_customer.public_id}/deal-journeys")
    assert customer_journeys_resp.status_code == 200, customer_journeys_resp.text
    customer_journeys = customer_journeys_resp.json()
    assert len(customer_journeys) == 1
    assert customer_journeys[0]["amount"] == 150000.0

    # Chart view (summary total_amount and amount_band)
    chart_resp = api_env.client.get("/v1/business-journeys/chart")
    assert chart_resp.status_code == 200, chart_resp.text
    chart_body = chart_resp.json()
    assert chart_body["summary"]["total_amount"] == 170000.0
    amount_band_card = next(card for card in chart_body["cards"] if card["key"] == "amount_band")
    band_100k_500k = next(seg for seg in amount_band_card["segments"] if seg["key"] == "100k_500k")
    assert band_100k_500k["count"] == 1
    assert band_100k_500k["amount"] == 150000.0


def test_owner_options_contain_only_owners_present_in_visible_rows(api_env):
    seed_journey(api_env, customer_owner="1", opportunity_owner="1")
    seed_journey(api_env, customer_owner="2", opportunity_owner="2")
    api_env.permissions = ["customer:view:own", "opportunity:view:own"]

    response = api_env.client.get("/v1/business-journeys/owner-options")

    assert response.status_code == 200, response.text
    assert [owner["id"] for owner in response.json()["data"]] == ["1"]


def test_invalid_tab_returns_422(api_env):
    response = api_env.client.get("/v1/business-journeys", params={"tab": "unknown"})

    assert response.status_code == 422


@pytest.mark.parametrize(
    "params",
    [
        {"filters": json.dumps([{"field": "unknown", "op": "eq", "value": "x"}])},
        {"sorts": json.dumps([{"field": "unknown", "direction": "asc"}])},
    ],
)
def test_unknown_filter_or_sort_field_returns_400(api_env, params):
    response = api_env.client.get("/v1/business-journeys", params=params)

    assert response.status_code == 400


def test_list_pagination_uses_skip_based_page_formula(api_env):
    for _ in range(5):
        seed_journey(api_env)

    response = api_env.client.get("/v1/business-journeys", params={"skip": 2, "limit": 2})

    assert response.status_code == 200, response.text
    assert response.json()["total"] == 5
    assert response.json()["page"] == 2
    assert response.json()["page_size"] == 2
    assert response.json()["total_pages"] == 3


def test_board_limit_reports_untruncated_total(api_env):
    for _ in range(3):
        seed_journey(api_env)

    response = api_env.client.get("/v1/business-journeys/board", params={"limit": 1})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["summary"]["total_count"] == 3
    assert body["truncated"] is True
    assert sum(len(column["cards"]) for column in body["columns"]) == 1


def seed_three_date_cards(api_env):
    march = seed_journey(
        api_env,
        created_time=datetime(2026, 3, 15, 10, 0, 0),
        expected_closing_date=date(2026, 9, 30),
        last_event_at=datetime(2026, 8, 1, 9, 0, 0),
    )
    april = seed_journey(
        api_env,
        created_time=datetime(2026, 4, 15, 10, 0, 0),
        expected_closing_date=date(2026, 10, 15),
        last_event_at=datetime(2026, 8, 15, 9, 0, 0),
    )
    march_early_close = seed_journey(
        api_env,
        created_time=datetime(2026, 3, 20, 10, 0, 0),
        expected_closing_date=date(2026, 9, 10),
        last_event_at=datetime(2026, 7, 1, 9, 0, 0),
    )
    return march, april, march_early_close


def test_board_created_time_range_includes_both_boundary_days(api_env):
    march, april, march_early_close = seed_three_date_cards(api_env)
    params = {
        "filters": json.dumps(
            [
                {"field": "created_time", "op": "after", "value": "2026-03-01"},
                {"field": "created_time", "op": "before", "value": "2026-03-31"},
            ]
        )
    }

    response = api_env.client.get("/v1/business-journeys/board", params=params)

    assert response.status_code == 200, response.text
    assert _journey_public_ids(response.json()) == {march.public_id, march_early_close.public_id}
    assert april.public_id not in _journey_public_ids(response.json())


def test_board_expected_closing_date_range_is_inclusive(api_env):
    march, april, march_early_close = seed_three_date_cards(api_env)
    params = {
        "filters": json.dumps(
            [
                {"field": "expected_closing_date", "op": "after", "value": "2026-09-10"},
                {"field": "expected_closing_date", "op": "before", "value": "2026-09-30"},
            ]
        )
    }

    response = api_env.client.get("/v1/business-journeys/board", params=params)

    assert response.status_code == 200, response.text
    assert _journey_public_ids(response.json()) == {march.public_id, march_early_close.public_id}
    assert april.public_id not in _journey_public_ids(response.json())


def test_board_opportunity_dates_and_last_event_date_are_anded(api_env):
    march, april, march_early_close = seed_three_date_cards(api_env)
    params = {
        "filters": json.dumps(
            [
                {"field": "created_time", "op": "after", "value": "2026-03-01"},
                {"field": "created_time", "op": "before", "value": "2026-03-31"},
                {"field": "last_event_at", "op": "after", "value": "2026-08-01"},
                {"field": "last_event_at", "op": "before", "value": "2026-08-31"},
            ]
        )
    }

    response = api_env.client.get("/v1/business-journeys/board", params=params)

    assert response.status_code == 200, response.text
    assert _journey_public_ids(response.json()) == {march.public_id}
    assert april.public_id not in _journey_public_ids(response.json())
    assert march_early_close.public_id not in _journey_public_ids(response.json())


def test_cumulative_progress_range_filters_table_board_chart_and_segment_uniformly(api_env):
    j0 = seed_journey(api_env, win_probability=0)     # 0%
    j20 = seed_journey(api_env, win_probability=40)   # 20%
    j40 = seed_journey(api_env, win_probability=80)   # 40%
    j49 = seed_journey(api_env, win_probability=100)  # 49%
    params = {
        "filters": json.dumps(
            [{"field": "cumulative_progress_percent", "op": "between", "value": [20, 40]}]
        )
    }

    table_resp = api_env.client.get("/v1/business-journeys", params=params)
    assert table_resp.status_code == 200, table_resp.text
    table_body = table_resp.json()
    assert table_body["total"] == 2
    assert {item["public_id"] for item in table_body["items"]} == {j20.public_id, j40.public_id}

    board_resp = api_env.client.get("/v1/business-journeys/board", params=params)
    assert board_resp.status_code == 200, board_resp.text
    assert _journey_public_ids(board_resp.json()) == {j20.public_id, j40.public_id}

    chart_resp = api_env.client.get("/v1/business-journeys/chart", params=params)
    assert chart_resp.status_code == 200, chart_resp.text
    assert chart_resp.json()["summary"]["total_count"] == 2

    segment_resp = api_env.client.get(
        "/v1/business-journeys/chart/segment",
        params={**params, "card": "amount_band", "segment": "under_100k"},
    )
    assert segment_resp.status_code == 200, segment_resp.text
    segment_body = segment_resp.json()
    assert segment_body["total"] == 2
    assert {item["public_id"] for item in segment_body["items"]} == {j20.public_id, j40.public_id}
    assert j0.public_id not in {item["public_id"] for item in segment_body["items"]}
    assert j49.public_id not in {item["public_id"] for item in segment_body["items"]}


def test_cumulative_progress_range_combines_with_stage_and_rejects_invalid_inputs(api_env):
    j_early = seed_journey(api_env, win_probability=20)    # early_communication, 10%
    j_closing = seed_journey(api_env, win_probability=80)  # closing_soon, 40%
    combined_params = {
        "filters": json.dumps(
            [
                {"field": "stage", "op": "in", "value": ["closing_soon"]},
                {"field": "cumulative_progress_percent", "op": "between", "value": [10, 40]},
            ]
        )
    }

    resp = api_env.client.get("/v1/business-journeys", params=combined_params)
    assert resp.status_code == 200, resp.text
    assert [item["public_id"] for item in resp.json()["items"]] == [j_closing.public_id]
    assert j_early.public_id not in [item["public_id"] for item in resp.json()["items"]]

    for bad_filter in (
        {"field": "cumulative_progress_percent", "op": "between", "value": [-1, 50]},
        {"field": "cumulative_progress_percent", "op": "between", "value": [0, 101]},
        {"field": "cumulative_progress_percent", "op": "between", "value": [80, 50]},
        {"field": "cumulative_progress_percent", "op": "gte", "value": 50},
    ):
        bad_resp = api_env.client.get(
            "/v1/business-journeys",
            params={"filters": json.dumps([bad_filter])},
        )
        assert bad_resp.status_code == 400, f"Expected 400 for {bad_filter}, got {bad_resp.status_code}"

    sort_resp = api_env.client.get(
        "/v1/business-journeys",
        params={"sorts": json.dumps([{"field": "cumulative_progress_percent", "direction": "desc"}])},
    )
    assert sort_resp.status_code == 400


def seed_contract_plan_and_record(env, journey: CustomerDealJourney) -> None:
    """Seed a signed contract, a partly paid plan and one confirmed record on the journey."""
    opportunity = env.db.get(Opportunity, journey.primary_opportunity_id)
    customer = env.db.get(Customer, journey.customer_id)
    contract = Contract(
        team_id=1,
        contract_number="CONTRACT-SUMMARY",
        contract_name="已签合同",
        customer_id=customer.id,
        opportunity_id=opportunity.id,
        deal_journey_id=journey.id,
        user_count=10,
        total_amount=Decimal("548000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("1000"),
        status=ContractStatus.SIGNED,
        signing_date=date(2026, 8, 1),
        owner_id="1",
        creator_id="1",
    )
    env.db.add(contract)
    env.db.flush()
    plan = PaymentPlan(
        team_id=1,
        contract_id=contract.id,
        deal_journey_id=journey.id,
        plan_number="PLAN-SUMMARY",
        stage_name="首期",
        planned_amount=Decimal("548000"),
        due_date=date(2026, 9, 1),
        status=PaymentPlanStatus.PARTIAL,
    )
    env.db.add(plan)
    env.db.flush()
    env.db.add(
        PaymentRecord(
            team_id=1,
            payment_plan_id=plan.id,
            deal_journey_id=journey.id,
            record_number="RECORD-SUMMARY",
            actual_amount=Decimal("356000"),
            payment_date=date(2026, 9, 20),
            created_time=datetime(2026, 9, 20, 10),
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
            creator_id="1",
        )
    )
    env.db.commit()


def test_list_and_detail_expose_permission_gated_contract_and_payment_summaries(api_env):
    journey = seed_journey(api_env)
    seed_contract_plan_and_record(api_env, journey)

    empty_contract = {"count": 0, "signed_count": 0, "amount": 0.0}
    empty_payment = {
        "plan_count": 0,
        "record_count": 0,
        "planned_amount": 0.0,
        "paid_amount": 0.0,
        "remaining_amount": 0.0,
    }

    def summaries():
        item = api_env.client.get("/v1/business-journeys").json()["items"][0]
        detail = api_env.client.get(f"/v1/business-journeys/{journey.public_id}").json()
        return (
            item["contract_summary"],
            item["payment_summary"],
            detail["contract_summary"],
            detail["payment_summary"],
        )

    # Without contract/payment view permissions neither list nor detail emits numbers.
    api_env.permissions = ["customer:view:all"]
    assert summaries() == (empty_contract, empty_payment, empty_contract, empty_payment)

    # 两个权限各自独立生效。
    api_env.permissions = ["customer:view:all", "contract:view:own"]
    visible_contract = {"count": 1, "signed_count": 1, "amount": 548000.0}
    assert summaries() == (visible_contract, empty_payment, visible_contract, empty_payment)

    # 与看板卡片是同一份汇总。
    api_env.permissions = ["customer:view:all", "contract:view:own", "payment:view:own"]
    paid = {
        "plan_count": 1,
        "record_count": 1,
        "planned_amount": 548000.0,
        "paid_amount": 356000.0,
        "remaining_amount": 192000.0,
    }
    assert summaries() == (visible_contract, paid, visible_contract, paid)
    board = api_env.client.get("/v1/business-journeys/board").json()
    card = next(card for column in board["columns"] for card in column["cards"])
    assert (card["contract_summary"], card["payment_summary"]) == (visible_contract, paid)


def test_metric_fields_are_explicit_nulls_with_permission_markers(api_env):
    """三个派生值由服务端给出：有依据且有权查看才有数；被权限隐藏的指标组列在 hidden_metrics 里。"""
    journey = seed_journey(api_env)
    seed_contract_plan_and_record(api_env, journey)

    def metrics(path: str):
        body = api_env.client.get(path).json()
        if "columns" in body:
            items = [card for column in body["columns"] for card in column["cards"]]
        else:
            items = body["items"] if "items" in body else [body]
        return [
            (item["contract_amount"], item["payment_remaining_amount"], item["payment_progress"], item["hidden_metrics"])
            for item in items
        ]

    board_cards = "/v1/business-journeys/board"
    api_env.permissions = ["customer:view:all"]
    hidden = [(None, None, None, ["contract", "payment"])]
    assert metrics("/v1/business-journeys") == hidden
    assert metrics(f"/v1/business-journeys/{journey.public_id}") == hidden
    assert metrics(board_cards) == hidden

    api_env.permissions = ["customer:view:all", "contract:view:own"]
    assert metrics("/v1/business-journeys") == [(548000.0, None, None, ["payment"])]

    api_env.permissions = ["customer:view:all", "contract:view:own", "payment:view:own"]
    shown = [(548000.0, 192000.0, 65, [])]
    assert metrics("/v1/business-journeys") == shown
    assert metrics(f"/v1/business-journeys/{journey.public_id}") == shown
    assert metrics(board_cards) == shown


def test_journey_without_contract_or_plan_reports_null_not_zero(api_env):
    """没有合同、没有回款计划时三个值都是空，不是 0，也不算被权限隐藏。"""
    seed_journey(api_env)
    api_env.permissions = ["customer:view:all", "contract:view:all", "payment:view:all"]

    item = api_env.client.get("/v1/business-journeys").json()["items"][0]
    assert (item["contract_amount"], item["payment_remaining_amount"], item["payment_progress"]) == (None, None, None)
    assert item["hidden_metrics"] == []


def test_customer_collaborator_sees_contract_summary_without_contract_permission(api_env):
    """验收 3 (CRM-302): 旅程看板 / 列表 / 详情的合同统计对该客户的有效协作成员一并可见；回款统计不放开。"""
    journey = seed_journey(api_env, customer_owner="2", opportunity_owner="2")
    seed_contract_plan_and_record(api_env, journey)
    seed_customer_member(api_env, customer_id=journey.customer_id, user_id="1", access_level="VIEW")
    visible_contract = {"count": 1, "signed_count": 1, "amount": 548000.0}
    empty_contract = {"count": 0, "signed_count": 0, "amount": 0.0}
    empty_payment = {
        "plan_count": 0,
        "record_count": 0,
        "planned_amount": 0.0,
        "paid_amount": 0.0,
        "remaining_amount": 0.0,
    }
    api_env.permissions = []

    item = api_env.client.get("/v1/business-journeys").json()["items"][0]
    detail = api_env.client.get(f"/v1/business-journeys/{journey.public_id}").json()
    board = api_env.client.get("/v1/business-journeys/board").json()
    card = next(card for column in board["columns"] for card in column["cards"])
    for contract_summary, payment_summary in (
        (item["contract_summary"], item["payment_summary"]),
        (detail["contract_summary"], detail["payment_summary"]),
        (card["contract_summary"], card["payment_summary"]),
    ):
        assert contract_summary == visible_contract
        assert payment_summary == empty_payment

    # 停用成员后立即回到原有规则：旅程仍可见（这里靠客户查看权限），合同统计不再输出
    api_env.db.query(CustomerMember).filter_by(user_id="1").update({"is_active": False})
    api_env.db.commit()
    api_env.permissions = ["customer:view:all"]
    item = api_env.client.get("/v1/business-journeys").json()["items"][0]
    assert item["contract_summary"] == empty_contract


def test_customer_summary_ignores_membership_in_another_team(api_env):
    journey = seed_journey(api_env, customer_owner="2", opportunity_owner="2")
    seed_contract_plan_and_record(api_env, journey)
    member = seed_customer_member(api_env, customer_id=journey.customer_id, user_id="1", access_level="EDIT")
    member.team_id = 2
    api_env.db.commit()
    api_env.permissions = ["customer:view:all"]

    item = api_env.client.get("/v1/business-journeys").json()["items"][0]
    assert item["contract_summary"]["count"] == 0
