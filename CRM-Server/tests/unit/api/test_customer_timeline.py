"""Customer-detail unified timeline API contract tests (CRM-262)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import customer_timeline as timeline_api
from app.constants.approval_phase import ApprovalPhase
from app.core import database, deps
from app.core.database import Base
from app.models.customer import Contact, Customer, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneyStatus,
)
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.models.user import User, UserStatus
from app.services.customer_activity_kinds import CustomerActivityKind


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture()
def env(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Customer.__table__,
        Contact.__table__,
        CustomerProduct.__table__,
        Product.__table__,
        Opportunity.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        CustomerActivity.__table__,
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

    db = sessionmaker(bind=engine)()
    current_user = SimpleNamespace(id=1, name="销售张", status="active")
    db.add(User(id=1, email="sales@example.com", name="销售张", status=UserStatus.ACTIVE))
    db.commit()

    def _check_view(customer_id, team_id, current_user, db):
        found = db.query(Customer).filter(Customer.public_id == customer_id, Customer.team_id == team_id).first()
        if found is None:
            raise HTTPException(status_code=404, detail="客户不存在")
        return found

    monkeypatch.setattr(timeline_api, "check_customer_view_permission", _check_view)

    app = FastAPI()
    app.include_router(timeline_api.router)
    app.dependency_overrides[database.get_db] = lambda: db
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: current_user

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, db=db)

    db.close()
    engine.dispose()


def seed_customer(env, *, suffix: str, team_id: int = 1) -> Customer:
    customer = Customer(team_id=team_id, account_name=f"客户{suffix}", city="上海", owner_id="1", creator_id="1")
    env.db.add(customer)
    env.db.commit()
    env.db.refresh(customer)
    return customer


def seed_journey(env, customer: Customer, *, suffix: str) -> CustomerDealJourney:
    created_time = datetime(2026, 3, 1, 10, 0, 0)
    opportunity = Opportunity(
        team_id=1,
        opportunity_number=f"OPP-{suffix}",
        opportunity_name=f"商机{suffix}",
        customer_id=customer.id,
        total_amount=Decimal("10000"),
        user_count=10,
        unit_price=Decimal("1000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2026, 6, 30),
        owner_id="1",
        creator_id="1",
        approval_phase=ApprovalPhase.DRAFT.value,
        created_time=created_time,
    )
    env.db.add(opportunity)
    env.db.flush()
    journey = CustomerDealJourney(
        team_id=1,
        customer_id=customer.id,
        primary_opportunity_id=opportunity.id,
        name=f"旅程{suffix}",
        status=DealJourneyStatus.ACTIVE,
        started_at=created_time,
        last_event_at=created_time,
    )
    env.db.add(journey)
    env.db.commit()
    env.db.refresh(journey)
    return journey


def seed_activity(
    env,
    customer: Customer,
    *,
    at: datetime,
    journey: CustomerDealJourney | None = None,
    team_id: int = 1,
    summary: str | None = None,
    brief_summary: str | None = None,
    source_content: str = "原始跟进记录",
) -> CustomerActivity:
    activity = CustomerActivity(
        team_id=team_id,
        customer_id=customer.id,
        deal_journey_id=journey.id if journey is not None else None,
        activity_kind=CustomerActivityKind.PHONE_FOLLOW_UP,
        source_content=source_content,
        summary=summary,
        brief_summary=brief_summary,
        occurred_at=at,
        creator_id="1",
        owner_id="1",
    )
    env.db.add(activity)
    env.db.commit()
    env.db.refresh(activity)
    return activity


def seed_event(
    env,
    journey: CustomerDealJourney,
    *,
    at: datetime,
    event_type: str = DealJourneyEventType.CONTRACT_SIGNED,
    actor_id: str | None = "1",
    team_id: int = 1,
) -> CustomerDealJourneyEvent:
    event = CustomerDealJourneyEvent(
        team_id=team_id,
        deal_journey_id=journey.id,
        customer_id=journey.customer_id,
        event_type=event_type,
        event_time=at,
        source_type="contract",
        actor_id=actor_id,
        summary=f"{event_type} 摘要",
    )
    env.db.add(event)
    env.db.commit()
    env.db.refresh(event)
    return event


def get_timeline(env, customer: Customer, **params):
    return env.client.get(f"/v1/customers/{customer.public_id}/timeline", params=params)


def test_merges_newest_first_with_activity_winning_same_instant_ties(env):
    customer = seed_customer(env, suffix="A")
    journey = seed_journey(env, customer, suffix="A")
    older = seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), brief_summary="王总确认下周三复盘。")
    tied_activity = seed_activity(env, customer, at=datetime(2026, 5, 1, 10, 0), summary="第一句结论。第二句细节。")
    tied_event = seed_event(
        env, journey, at=datetime(2026, 5, 1, 10, 0), event_type=DealJourneyEventType.OPPORTUNITY_CREATED
    )
    newest_event = seed_event(env, journey, at=datetime(2026, 5, 1, 12, 0), actor_id="system")

    response = get_timeline(env, customer)

    assert response.status_code == 200
    body = response.json()
    assert [item["id"] for item in body["items"]] == [
        f"event:{newest_event.id}",
        f"activity:{tied_activity.id}",
        f"event:{tied_event.id}",
        f"activity:{older.id}",
    ]
    newest, tied, tied_milestone, oldest = body["items"]
    assert newest["kind"] == "journey_event"
    assert newest["operator_name"] is None
    assert newest["journey"] == {"public_id": journey.public_id, "name": "旅程A", "status": "ACTIVE"}
    assert tied_milestone["operator_name"] == "销售张"
    assert tied["activity"]["display_summary"] == "第一句结论。"
    assert tied["journey"] is None
    assert oldest["activity"]["display_summary"] == "王总确认下周三复盘。"
    assert oldest["activity"]["brief_summary"] == "王总确认下周三复盘。"
    assert body["counts"] == {"all": 4, "activity": 2, "journey": 2}
    assert body["total"] == 4


def test_excludes_bookkeeping_events_and_other_teams(env):
    customer = seed_customer(env, suffix="A")
    journey = seed_journey(env, customer, suffix="A")
    kept = seed_event(env, journey, at=datetime(2026, 5, 1, 10, 0))
    for event_type in (
        DealJourneyEventType.ACTIVITY_ADDED,
        DealJourneyEventType.FOLLOW_UP_ADDED,
        DealJourneyEventType.ASSOCIATION_CHANGED,
    ):
        seed_event(env, journey, at=datetime(2026, 5, 2, 10, 0), event_type=event_type)
    seed_event(env, journey, at=datetime(2026, 5, 3, 10, 0), team_id=2)
    seed_activity(env, customer, at=datetime(2026, 5, 3, 10, 0), team_id=2)

    body = get_timeline(env, customer).json()

    assert [item["id"] for item in body["items"]] == [f"event:{kept.id}"]
    assert body["counts"] == {"all": 1, "activity": 0, "journey": 1}
    assert body["unfiltered_total"] == 1


def test_counts_and_journey_options_follow_their_own_filter_axes(env):
    customer = seed_customer(env, suffix="A")
    first = seed_journey(env, customer, suffix="一")
    second = seed_journey(env, customer, suffix="二")
    seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), journey=first)
    seed_activity(env, customer, at=datetime(2026, 5, 2, 9, 0))
    seed_event(env, first, at=datetime(2026, 5, 3, 9, 0))
    second_event = seed_event(env, second, at=datetime(2026, 5, 4, 9, 0))

    body = get_timeline(env, customer, type="journey", deal_journey_id=second.public_id).json()
    assert [item["id"] for item in body["items"]] == [f"event:{second_event.id}"]
    assert body["total"] == 1
    # counts honor the journey filter and ignore type; unassigned activities drop out.
    assert body["counts"] == {"all": 1, "activity": 0, "journey": 1}
    # journey options honor type and ignore the journey filter, newest journey first.
    assert [(option["public_id"], option["count"]) for option in body["journey_options"]] == [
        (second.public_id, 1),
        (first.public_id, 1),
    ]
    assert body["unfiltered_total"] == 4

    body = get_timeline(env, customer, type="activity", deal_journey_id=second.public_id).json()
    assert body["items"] == []
    assert body["total"] == 0
    # The selected journey stays selectable even when the type leaves it empty.
    assert [(option["public_id"], option["count"]) for option in body["journey_options"]] == [
        (first.public_id, 1),
        (second.public_id, 0),
    ]


def test_offset_pages_never_repeat_and_past_end_keeps_aggregates(env):
    customer = seed_customer(env, suffix="A")
    journey = seed_journey(env, customer, suffix="A")
    same_instant = datetime(2026, 5, 1, 10, 0)
    for _ in range(3):
        seed_activity(env, customer, at=same_instant)
        seed_event(env, journey, at=same_instant)

    pages = [get_timeline(env, customer, skip=skip, limit=2).json() for skip in (0, 2, 4)]
    ids = [item["id"] for page in pages for item in page["items"]]
    assert len(ids) == 6
    assert len(set(ids)) == 6
    assert [page["page"] for page in pages] == [1, 2, 3]
    assert pages[0]["total_pages"] == 3

    past_end = get_timeline(env, customer, skip=10, limit=2).json()
    assert past_end["items"] == []
    assert past_end["total"] == 6
    assert past_end["counts"] == {"all": 6, "activity": 3, "journey": 3}
    assert [option["public_id"] for option in past_end["journey_options"]] == [journey.public_id]


def test_rejects_malformed_and_foreign_journey_filters(env):
    customer = seed_customer(env, suffix="A")
    other = seed_customer(env, suffix="B")
    foreign = seed_journey(env, other, suffix="B")

    malformed = get_timeline(env, customer, deal_journey_id="not-a-journey")
    assert malformed.status_code == 404
    assert malformed.json()["detail"] == "业务旅程不存在"

    foreign_response = get_timeline(env, customer, deal_journey_id=foreign.public_id)
    assert foreign_response.status_code == 404
    assert foreign_response.json()["detail"] == "业务旅程不存在"


def test_other_team_customer_is_not_found(env):
    customer = seed_customer(env, suffix="X", team_id=2)

    assert get_timeline(env, customer).status_code == 404
