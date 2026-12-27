"""Customer trade-party deal-journey read API contract tests (CRM-289)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from test_business_journeys_api import api_env as api_env
from test_business_journeys_api import seed_contract_plan_and_record, seed_customer_member, seed_journey

from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.opportunity import Opportunity

PATH = "/v1/customers/{public_id}/trade-party-deal-journeys"
OWN_PATH = "/v1/customers/{public_id}/deal-journeys"


def trade_party_customer(env) -> tuple[Customer, CustomerDealJourney]:
    """An agent customer that owns one plain journey of its own."""
    own = seed_journey(env, customer_owner="1", opportunity_owner="1")
    customer = env.db.get(Customer, own.customer_id)
    assert customer is not None
    return customer, own


def sign_for(env, journey: CustomerDealJourney, customer: Customer | None) -> None:
    """Point the journey's primary opportunity at ``customer``; None resets it to its own customer."""
    opportunity = env.db.get(Opportunity, journey.primary_opportunity_id)
    assert opportunity is not None
    opportunity.trade_party_customer_id = customer.id if customer is not None else None
    env.db.commit()


def listed(env, customer: Customer) -> list[str]:
    response = env.client.get(PATH.format(public_id=customer.public_id))
    assert response.status_code == 200, response.text
    return [item["public_id"] for item in response.json()]


def test_lists_journeys_signing_for_customer_with_owning_customer_and_list_order(api_env):
    agent, _ = trade_party_customer(api_env)
    older = seed_journey(
        api_env, customer_owner="1", opportunity_owner="1", last_event_at=datetime(2026, 3, 1, 10, 0, 0)
    )
    lost = seed_journey(
        api_env,
        customer_owner="1",
        opportunity_owner="1",
        status=DealJourneyStatus.LOST,
        last_event_at=datetime(2026, 4, 1, 10, 0, 0),
    )
    won = seed_journey(
        api_env,
        customer_owner="1",
        opportunity_owner="1",
        status=DealJourneyStatus.WON,
        last_event_at=datetime(2026, 5, 1, 10, 0, 0),
    )
    for journey in (older, lost, won):
        sign_for(api_env, journey, agent)

    response = api_env.client.get(PATH.format(public_id=agent.public_id))

    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["public_id"] for item in body] == [won.public_id, lost.public_id, older.public_id]
    owner = api_env.db.get(Customer, lost.customer_id)
    assert owner is not None
    assert body[1]["id"] == lost.public_id
    assert body[1]["customer_id"] == owner.public_id
    assert body[1]["customer_name"] == owner.account_name
    assert body[1]["name"] == lost.name
    assert body[1]["status"] == DealJourneyStatus.LOST
    assert body[1]["current_board_stage"] == "lost"
    assert body[1]["current_board_stage_label"] == "已输单"
    assert body[1]["amount"] == 10000.0
    assert body[1]["purchase_type"] == "NEW"
    assert body[2]["current_board_stage_label"] == "初期交流"


def test_excludes_own_journeys_self_trade_party_and_archived(api_env):
    agent, own = trade_party_customer(api_env)
    self_signed = seed_journey(api_env, customer_owner="1", opportunity_owner="1")
    sign_for(api_env, self_signed, api_env.db.get(Customer, self_signed.customer_id))
    archived = seed_journey(
        api_env, customer_owner="1", opportunity_owner="1", status=DealJourneyStatus.ARCHIVED
    )
    sign_for(api_env, archived, agent)
    signed = seed_journey(api_env, customer_owner="1", opportunity_owner="1")
    sign_for(api_env, signed, agent)

    assert listed(api_env, agent) == [signed.public_id]

    # The customer's own journey list stays untouched: no signing journey leaks into it.
    own_response = api_env.client.get(OWN_PATH.format(public_id=agent.public_id))
    assert own_response.status_code == 200, own_response.text
    assert [item["public_id"] for item in own_response.json()] == [own.public_id]


def test_trade_party_change_moves_journey_between_customers(api_env):
    agent_a, _ = trade_party_customer(api_env)
    agent_c, _ = trade_party_customer(api_env)
    journey = seed_journey(api_env, customer_owner="1", opportunity_owner="1")

    sign_for(api_env, journey, agent_a)
    assert listed(api_env, agent_a) == [journey.public_id]
    assert listed(api_env, agent_c) == []

    sign_for(api_env, journey, agent_c)
    assert listed(api_env, agent_a) == []
    assert listed(api_env, agent_c) == [journey.public_id]

    sign_for(api_env, journey, None)
    assert listed(api_env, agent_a) == []
    assert listed(api_env, agent_c) == []


def test_hides_journeys_the_viewer_cannot_see(api_env):
    api_env.permissions = ["customer:view:own"]
    agent, _ = trade_party_customer(api_env)
    hidden = seed_journey(api_env, customer_owner="2", opportunity_owner="2")
    sign_for(api_env, hidden, agent)
    visible = seed_journey(api_env, customer_owner="1", opportunity_owner="2")
    sign_for(api_env, visible, agent)

    assert listed(api_env, agent) == [visible.public_id]

    seed_customer_member(api_env, customer_id=hidden.customer_id, user_id="1", access_level="VIEW")
    assert set(listed(api_env, agent)) == {hidden.public_id, visible.public_id}


def test_ignores_rows_of_other_teams(api_env):
    agent, _ = trade_party_customer(api_env)
    foreign_customer = Customer(
        team_id=2, account_name="别队客户", city="上海", owner_id="1", creator_id="1"
    )
    api_env.db.add(foreign_customer)
    api_env.db.flush()
    opportunity = Opportunity(
        team_id=2,
        opportunity_number="OPP-T2",
        opportunity_name="别队商机",
        customer_id=foreign_customer.id,
        total_amount=Decimal("10000"),
        user_count=10,
        unit_price=Decimal("1000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2026, 9, 1),
        owner_id="1",
        creator_id="1",
        created_time=datetime(2026, 3, 1, 10, 0, 0),
    )
    api_env.db.add(opportunity)
    api_env.db.flush()
    journey = CustomerDealJourney(
        team_id=2,
        customer_id=foreign_customer.id,
        primary_opportunity_id=opportunity.id,
        name="别队旅程",
        status=DealJourneyStatus.ACTIVE,
        started_at=datetime(2026, 3, 1, 10, 0, 0),
        last_event_at=datetime(2026, 3, 1, 10, 0, 0),
    )
    api_env.db.add(journey)
    api_env.db.flush()
    opportunity.deal_journey_id = journey.id
    opportunity.trade_party_customer_id = agent.id
    api_env.db.commit()

    assert listed(api_env, agent) == []


def test_forbidden_without_customer_view_permission_and_404_for_unknown_customer(api_env):
    agent, _ = trade_party_customer(api_env)
    api_env.permissions = []

    response = api_env.client.get(PATH.format(public_id=agent.public_id))

    assert response.status_code == 403
    api_env.permissions = ["customer:view:all"]
    assert api_env.client.get(PATH.format(public_id="cus_unknown")).status_code == 404


def test_hides_contract_and_payment_summaries_without_view_permission(api_env):
    agent, _ = trade_party_customer(api_env)
    signed = seed_journey(api_env, customer_owner="1", opportunity_owner="1")
    seed_contract_plan_and_record(api_env, signed)
    sign_for(api_env, signed, agent)

    api_env.permissions = ["customer:view:all"]
    item = api_env.client.get(PATH.format(public_id=agent.public_id)).json()[0]
    assert item["contract_summary"]["count"] == 0
    assert item["payment_summary"]["remaining_amount"] == 0.0

    api_env.permissions = ["customer:view:all", "contract:view:all", "payment:view:all"]
    item = api_env.client.get(PATH.format(public_id=agent.public_id)).json()[0]
    assert item["contract_summary"]["amount"] == 548000.0
    assert item["payment_summary"]["remaining_amount"] == 192000.0


def test_contract_summary_follows_the_row_customers_membership_not_the_viewed_customer(api_env):
    """协作成员只看得到自己客户名下的合同统计：替其他客户签约的旅程按行客户判成员 (CRM-302)。"""
    agent, _ = trade_party_customer(api_env)
    signed = seed_journey(api_env, customer_owner="2", opportunity_owner="2")
    seed_contract_plan_and_record(api_env, signed)
    sign_for(api_env, signed, agent)
    seed_customer_member(api_env, customer_id=agent.id, user_id="1", access_level="EDIT")
    api_env.permissions = ["customer:view:all"]

    item = api_env.client.get(PATH.format(public_id=agent.public_id)).json()[0]
    assert item["contract_summary"]["count"] == 0

    seed_customer_member(api_env, customer_id=signed.customer_id, user_id="1", access_level="VIEW")
    item = api_env.client.get(PATH.format(public_id=agent.public_id)).json()[0]
    assert item["contract_summary"]["count"] == 1
    assert item["payment_summary"]["remaining_amount"] == 0.0
