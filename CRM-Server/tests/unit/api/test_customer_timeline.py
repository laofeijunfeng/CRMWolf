# ruff: noqa: RUF001 -- Chinese test fixtures and labels.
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

from app.api import business_journeys as journey_api
from app.api import customer_timeline as timeline_api
from app.constants.approval_phase import ApprovalPhase
from app.core import database, deps
from app.core.database import Base
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneyStatus,
)
from app.models.internal_discussion import DiscussionNotification, InternalDiscussion
from app.models.opportunity import Opportunity
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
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
        UserTeam.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        Contact.__table__,
        CustomerProduct.__table__,
        Product.__table__,
        Opportunity.__table__,
        Contract.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        CustomerActivity.__table__,
        InternalDiscussion.__table__,
        DiscussionNotification.__table__,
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
    active_user = {"current": SimpleNamespace(id=1, name="销售张", status="active")}
    db.add(User(id=1, email="sales@example.com", name="销售张", status=UserStatus.ACTIVE))
    db.add(UserTeam(user_id=1, team_id=1))
    perm_codes = [
        "customer:view:all",
        "customer:view:own",
        "opportunity:view:all",
        "opportunity:view:own",
        "contract:view:all",
        "contract:view:own",
    ]
    perms: dict[str, Permission] = {}
    for idx, code in enumerate(perm_codes, start=1):
        resource, action = code.split(":", 1)
        perm = Permission(id=idx, name=code, code=code, resource=resource, action=action, is_active=True)
        db.add(perm)
        perms[code] = perm
    sales_role = Role(id=1, name="销售", team_id=1)
    db.add(sales_role)
    db.flush()
    for code in ("customer:view:own", "opportunity:view:own", "contract:view:own"):
        db.add(RolePermission(role_id=sales_role.id, permission_id=perms[code].id))
    db.add(UserRole(user_id=1, role_id=sales_role.id, team_id=1))
    db.commit()

    def _check_view(customer_id, team_id, current_user, db):
        found = db.query(Customer).filter(Customer.public_id == customer_id, Customer.team_id == team_id).first()
        if found is None:
            raise HTTPException(status_code=404, detail="客户不存在")
        return found

    monkeypatch.setattr(timeline_api, "check_customer_view_permission", _check_view)

    app = FastAPI()
    app.include_router(timeline_api.router)
    app.include_router(journey_api.router)
    app.dependency_overrides[database.get_db] = lambda: db
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: active_user["current"]

    def _set_user(user_obj):
        active_user["current"] = user_obj

    with TestClient(app) as client:
        yield SimpleNamespace(client=client, db=db, perms=perms, set_user=_set_user)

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
    title: str | None = None,
    creator_id: str = "1",
    is_valid: bool | None = None,
    next_action: str | None = None,
    next_follow_time: datetime | None = None,
    content_json: str | None = None,
) -> CustomerActivity:
    activity = CustomerActivity(
        team_id=team_id,
        customer_id=customer.id,
        deal_journey_id=journey.id if journey is not None else None,
        activity_kind=CustomerActivityKind.PHONE_FOLLOW_UP,
        title=title,
        source_content=source_content,
        summary=summary,
        brief_summary=brief_summary,
        occurred_at=at,
        creator_id=creator_id,
        owner_id="1",
        effectiveness_is_valid=is_valid,
        next_action=next_action,
        next_follow_time=next_follow_time,
        content_json=content_json,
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
    summary: str | None = None,
) -> CustomerDealJourneyEvent:
    event = CustomerDealJourneyEvent(
        team_id=team_id,
        deal_journey_id=journey.id,
        customer_id=journey.customer_id,
        event_type=event_type,
        event_time=at,
        source_type="contract",
        actor_id=actor_id,
        summary=summary if summary is not None else f"{event_type} 摘要",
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
    assert body["counts"] == {"all": 4, "activity": 2, "discussion": 0, "journey": 2}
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
    assert body["counts"] == {"all": 1, "activity": 0, "discussion": 0, "journey": 1}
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
    assert body["counts"] == {"all": 1, "activity": 0, "discussion": 0, "journey": 1}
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
    assert past_end["counts"] == {"all": 6, "activity": 3, "discussion": 0, "journey": 3}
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


def test_keyword_matches_activity_text_and_milestone_summary_within_team(env):
    customer = seed_customer(env, suffix="A")
    journey = seed_journey(env, customer, suffix="A")
    by_title = seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), title="报价沟通")
    by_brief = seed_activity(env, customer, at=datetime(2026, 5, 2, 9, 0), brief_summary="王总要报价单。")
    by_summary = seed_activity(env, customer, at=datetime(2026, 5, 3, 9, 0), summary="讨论报价细节。")
    by_source = seed_activity(env, customer, at=datetime(2026, 5, 4, 9, 0), source_content="客户催报价")
    seed_activity(env, customer, at=datetime(2026, 5, 5, 9, 0), source_content="问候一下")
    seed_activity(env, customer, at=datetime(2026, 5, 6, 9, 0), team_id=2, source_content="他队报价")
    event = seed_event(env, journey, at=datetime(2026, 5, 7, 9, 0), summary="已发送报价")
    seed_event(env, journey, at=datetime(2026, 5, 8, 9, 0), summary="合同签署")

    body = get_timeline(env, customer, keyword=" 报价 ").json()

    assert [item["id"] for item in body["items"]] == [
        f"event:{event.id}",
        f"activity:{by_source.id}",
        f"activity:{by_summary.id}",
        f"activity:{by_brief.id}",
        f"activity:{by_title.id}",
    ]
    assert body["counts"] == {"all": 5, "activity": 4, "discussion": 0, "journey": 1}
    assert [(option["public_id"], option["count"]) for option in body["journey_options"]] == [(journey.public_id, 1)]
    assert body["unfiltered_total"] == 7


def test_keyword_matches_author_names_and_stacks_with_type_and_journey(env):
    env.db.add(User(id=2, email="li@example.com", name="李经理", status=UserStatus.ACTIVE))
    env.db.add(UserTeam(user_id=2, team_id=1))
    env.db.commit()
    customer = seed_customer(env, suffix="A")
    first = seed_journey(env, customer, suffix="一")
    second = seed_journey(env, customer, suffix="二")
    in_first = seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), journey=first, creator_id="2")
    seed_activity(env, customer, at=datetime(2026, 5, 2, 9, 0), creator_id="2")
    seed_activity(env, customer, at=datetime(2026, 5, 3, 9, 0), journey=first)
    seed_event(env, first, at=datetime(2026, 5, 4, 9, 0), actor_id="2")
    seed_event(env, second, at=datetime(2026, 5, 5, 9, 0))

    body = get_timeline(env, customer, keyword="李经", type="activity", deal_journey_id=first.public_id).json()

    assert [item["id"] for item in body["items"]] == [f"activity:{in_first.id}"]
    assert body["counts"] == {"all": 2, "activity": 1, "discussion": 0, "journey": 1}
    assert [(option["public_id"], option["count"]) for option in body["journey_options"]] == [(first.public_id, 1)]
    assert body["unfiltered_total"] == 5


def test_keyword_treats_like_wildcards_literally(env):
    customer = seed_customer(env, suffix="A")
    percent = seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), source_content="折扣 50% 已确认")
    underscore = seed_activity(env, customer, at=datetime(2026, 5, 2, 9, 0), source_content="编号 A_1")
    seed_activity(env, customer, at=datetime(2026, 5, 3, 9, 0), source_content="折扣 500 编号 AB1")

    assert [item["id"] for item in get_timeline(env, customer, keyword="50%").json()["items"]] == [
        f"activity:{percent.id}"
    ]
    assert [item["id"] for item in get_timeline(env, customer, keyword="A_1").json()["items"]] == [
        f"activity:{underscore.id}"
    ]


def test_status_band_comes_from_latest_valid_activity_with_next_step_or_risks(env):
    customer = seed_customer(env, suffix="A")
    seed_activity(
        env,
        customer,
        at=datetime(2026, 5, 1, 9, 0),
        is_valid=True,
        next_action="发送报价",
        next_follow_time=datetime(2026, 5, 3, 10, 0),
    )
    # CRM-332: scoring is retired; latest activity with next_action or risks drives status_band.
    seed_activity(
        env,
        customer,
        at=datetime(2026, 5, 2, 9, 0),
        is_valid=None,
        next_action="发送报价",
        next_follow_time=datetime(2026, 5, 3, 10, 0),
    )
    seed_activity(env, customer, at=datetime(2026, 5, 3, 9, 0), is_valid=None, content_json='{"risks": [" "]}')

    band = get_timeline(env, customer, type="journey", keyword="无关").json()["status_band"]
    assert band == {
        "next_action": "发送报价",
        "next_follow_time": "2026-05-03T10:00:00",
        "is_overdue": True,
        "risks": [],
    }

    seed_activity(
        env,
        customer,
        at=datetime(2026, 5, 4, 9, 0),
        is_valid=True,
        content_json='{"risks": ["预算未批", 3]}',
    )
    band = get_timeline(env, customer).json()["status_band"]
    assert band == {"next_action": None, "next_follow_time": None, "is_overdue": False, "risks": ["预算未批"]}


def test_status_band_is_absent_without_a_qualifying_valid_activity(env):
    customer = seed_customer(env, suffix="A")
    seed_activity(env, customer, at=datetime(2026, 5, 1, 9, 0), is_valid=None, content_json='{"risks": [" "]}')
    seed_activity(env, customer, at=datetime(2026, 5, 2, 9, 0), is_valid=None, content_json="not json")
    seed_activity(env, customer, at=datetime(2026, 5, 3, 9, 0), is_valid=None, next_action="他队", team_id=2)

    assert get_timeline(env, customer).json()["status_band"] is None

def seed_contract(
    env,
    customer: Customer,
    *,
    journey: CustomerDealJourney,
    number: str = "HT-2026-089",
    owner_id: str = "1",
) -> Contract:
    contract = Contract(
        team_id=1,
        contract_number=number,
        contract_name=f"合同{number}",
        customer_id=customer.id,
        opportunity_id=journey.primary_opportunity_id,
        deal_journey_id=journey.id,
        user_count=50,
        license_type="SUBSCRIPTION",
        standard_unit_price=Decimal("9600"),
        total_amount=Decimal("480000"),
        status=ContractStatus.SIGNED,
        owner_id=owner_id,
        creator_id=owner_id,
    )
    env.db.add(contract)
    env.db.commit()
    env.db.refresh(contract)
    return contract


def seed_discussion(
    env,
    customer: Customer,
    *,
    entity_type: str,
    entity_id: int,
    at: datetime,
    content: str,
    author_id: int = 1,
    deal_journey_id: int | None = None,
    parent_id: int | None = None,
) -> InternalDiscussion:
    disc = InternalDiscussion(
        team_id=1,
        customer_id=customer.id,
        deal_journey_id=deal_journey_id,
        entity_type=entity_type,
        entity_id=entity_id,
        parent_id=parent_id,
        author_id=author_id,
        content=content,
        mentioned_user_ids=[],
        created_time=at,
        updated_time=at,
    )
    env.db.add(disc)
    env.db.commit()
    env.db.refresh(disc)
    return disc


def _add_role_user(env, *, user_id: int, name: str, role_code: str, perm_codes: list[str]) -> User:
    user = User(id=user_id, email=f"{role_code}_{user_id}@example.com", name=name, status=UserStatus.ACTIVE)
    env.db.add(user)
    env.db.add(UserTeam(user_id=user_id, team_id=1))
    role = Role(id=100 + user_id, name=name, team_id=1)
    env.db.add(role)
    env.db.flush()
    for code in perm_codes:
        env.db.add(RolePermission(role_id=role.id, permission_id=env.perms[code].id))
    env.db.add(UserRole(user_id=user_id, role_id=role.id, team_id=1))
    env.db.commit()
    return user


def test_timeline_merges_discussions_with_strict_presales_contract_isolation(env):
    customer = seed_customer(env, suffix="星云")
    journey = seed_journey(env, customer, suffix="一期")
    contract = seed_contract(env, customer, journey=journey, number="HT-2026-089")
    presales = _add_role_user(
        env,
        user_id=2,
        name="陈思远",
        role_code="presales",
        perm_codes=["customer:view:all", "opportunity:view:all"],
    )

    act = seed_activity(env, customer, journey=journey, at=datetime(2026, 5, 1, 9, 0), brief_summary="正式电话跟进")
    cust_disc = seed_discussion(
        env,
        customer,
        entity_type="CUSTOMER",
        entity_id=customer.id,
        at=datetime(2026, 5, 1, 10, 0),
        content="客户采购窗口还剩两周",
        author_id=presales.id,
    )
    journey_disc = seed_discussion(
        env,
        customer,
        entity_type="DEAL_JOURNEY",
        entity_id=journey.id,
        deal_journey_id=journey.id,
        at=datetime(2026, 5, 1, 11, 0),
        content="高可用压测报告已定稿",
        author_id=presales.id,
    )
    seed_discussion(
        env,
        customer,
        entity_type="DEAL_JOURNEY",
        entity_id=journey.id,
        deal_journey_id=journey.id,
        parent_id=journey_disc.id,
        at=datetime(2026, 5, 1, 11, 30),
        content="收到，准备发采购复核违约金",
        author_id=1,
    )
    contract_disc = seed_discussion(
        env,
        customer,
        entity_type="CONTRACT",
        entity_id=contract.id,
        deal_journey_id=journey.id,
        at=datetime(2026, 5, 1, 12, 0),
        content="主合同第 4 条违约金上限 10%，金额 48 万",
        author_id=1,
    )

    # Sales (owner of customer, opp, contract) sees all 3 discussions + activity
    sales_body = get_timeline(env, customer).json()
    assert [item["id"] for item in sales_body["items"]] == [
        f"discussion:{contract_disc.public_id}",
        f"discussion:{journey_disc.public_id}",
        f"discussion:{cust_disc.public_id}",
        f"activity:{act.id}",
    ]
    assert sales_body["counts"] == {"all": 4, "activity": 1, "discussion": 3, "journey": 0}
    assert sales_body["items"][0]["discussion"]["source_badge"]["short_label"] == "历史来源：合同 HT-2026-089"
    assert sales_body["items"][1]["discussion"]["replies"][0]["content"] == "收到，准备发采购复核违约金"
    assert [(opt["public_id"], opt["count"]) for opt in sales_body["journey_options"]] == [(journey.public_id, 3)]

    # Keyword matches reply text and discussion author name
    kw_body = get_timeline(env, customer, keyword="违约金", type="discussion").json()
    assert [item["id"] for item in kw_body["items"]] == [
        f"discussion:{contract_disc.public_id}",
        f"discussion:{journey_disc.public_id}",
    ]
    author_body = get_timeline(env, customer, keyword="陈思远", type="discussion").json()
    assert [item["id"] for item in author_body["items"]] == [
        f"discussion:{journey_disc.public_id}",
        f"discussion:{cust_disc.public_id}",
    ]

    # Presales (NO contract permission, NOT collaborator) sees ZERO contract discussions and ZERO count leakage
    env.set_user(presales)
    pre_customer_body = get_timeline(env, customer).json()
    assert [item["id"] for item in pre_customer_body["items"]] == [
        f"discussion:{journey_disc.public_id}",
        f"discussion:{cust_disc.public_id}",
        f"activity:{act.id}",
    ]
    assert pre_customer_body["counts"] == {"all": 3, "activity": 1, "discussion": 2, "journey": 0}
    assert pre_customer_body["unfiltered_total"] == 3
    assert "HT-2026-089" not in str(pre_customer_body)
    assert "48 万" not in str(pre_customer_body)
    assert [(opt["public_id"], opt["count"]) for opt in pre_customer_body["journey_options"]] == [
        (journey.public_id, 2)
    ]

    # Journey timeline endpoint also hides contract discussion from presales and excludes customer-level discussion
    pre_journey_resp = env.client.get(f"/v1/business-journeys/{journey.public_id}/timeline")
    assert pre_journey_resp.status_code == 200
    pre_journey_body = pre_journey_resp.json()
    assert [item["id"] for item in pre_journey_body["items"]] == [
        f"discussion:{journey_disc.public_id}",
        f"activity:{act.id}",
    ]
    assert pre_journey_body["counts"] == {"all": 2, "activity": 1, "discussion": 1, "journey": 0}
    assert pre_journey_body["unfiltered_total"] == 2
    assert pre_journey_body["items"][0]["discussion"]["source_badge"]["short_label"] == "本旅程"


def test_business_journey_timeline_allows_opportunity_only_owner_and_scopes_status_band(env):
    customer = seed_customer(env, suffix="华东")
    j1 = seed_journey(env, customer, suffix="一期")
    j2 = seed_journey(env, customer, suffix="二期")
    opp_only = _add_role_user(
        env,
        user_id=3,
        name="仅商机销售",
        role_code="opp_only",
        perm_codes=["opportunity:view:own"],
    )
    # Transfer primary opp of j1 to opp_only (who has NO customer:view:* permission!)
    primary_opp = env.db.query(Opportunity).filter(Opportunity.id == j1.primary_opportunity_id).one()
    primary_opp.owner_id = str(opp_only.id)
    env.db.commit()

    seed_activity(
        env,
        customer,
        journey=j1,
        at=datetime(2026, 5, 1, 9, 0),
        is_valid=True,
        next_action="一期下周对齐压测",
    )
    seed_activity(
        env,
        customer,
        journey=j2,
        at=datetime(2026, 5, 2, 9, 0),
        is_valid=True,
        next_action="二期报价确认",
    )
    # Discussion newer than activity must never drive status_band
    seed_discussion(
        env,
        customer,
        entity_type="DEAL_JOURNEY",
        entity_id=j1.id,
        deal_journey_id=j1.id,
        at=datetime(2026, 5, 3, 9, 0),
        content="内部讨论不影响正式下一步",
        author_id=opp_only.id,
    )

    env.set_user(opp_only)
    resp = env.client.get(f"/v1/business-journeys/{j1.public_id}/timeline")
    assert resp.status_code == 200
    body = resp.json()
    assert body["counts"] == {"all": 2, "activity": 1, "discussion": 1, "journey": 0}
    assert body["status_band"]["next_action"] == "一期下周对齐压测"

    # j2 is NOT owned by opp_only -> 404 (same visibility as GET /v1/business-journeys/{id})
    forbidden_resp = env.client.get(f"/v1/business-journeys/{j2.public_id}/timeline")
    assert forbidden_resp.status_code == 404
