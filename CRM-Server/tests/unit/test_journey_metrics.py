"""Journey metric caliber boundaries (CRM-305): one definition feeds the page, list filters and the assistant."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney
from app.models.opportunity import Opportunity
from app.models.payment import (
    PaymentConfirmationStatus,
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)
from app.services.journey_metric_rules import (
    JOURNEY_METRIC_DEFINITIONS,
    MetricColumn,
    contract_metric_source,
    journey_metric_expression,
    load_journey_metrics,
    metric_source,
)
from tests.unit.api.test_business_journeys_api import api_env as _api_env  # pytest fixture, re-exported below
from tests.unit.api.test_business_journeys_api import seed_journey

api_env = _api_env

TEAM = 1


def _contract(env, journey: CustomerDealJourney, number: str, amount: str, *, status: str = ContractStatus.SIGNED,
              deleted: bool = False, team_id: int = TEAM) -> Contract:
    customer = env.db.get(Customer, journey.customer_id)
    opportunity = env.db.get(Opportunity, journey.primary_opportunity_id)
    contract = Contract(
        team_id=team_id,
        contract_number=f"CONTRACT-{number}",
        contract_name=f"合同{number}",
        customer_id=customer.id,
        opportunity_id=opportunity.id,
        deal_journey_id=journey.id if team_id == TEAM else None,
        user_count=10,
        total_amount=Decimal(amount),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("1000"),
        status=status,
        signing_date=date(2026, 8, 1) if status != ContractStatus.DRAFT else None,
        owner_id="1",
        creator_id="1",
    )
    if deleted:
        contract.deleted_at = datetime(2026, 9, 1)
    env.db.add(contract)
    env.db.flush()
    return contract


def _plan(env, journey: CustomerDealJourney, contract: Contract, number: str, amount: str, *,
          status: str = PaymentPlanStatus.PENDING, team_id: int = TEAM) -> PaymentPlan:
    plan = PaymentPlan(
        team_id=team_id,
        contract_id=contract.id,
        deal_journey_id=journey.id,
        plan_number=f"PLAN-{number}",
        stage_name="首期",
        planned_amount=Decimal(amount),
        due_date=date(2026, 9, 1),
        status=status,
    )
    env.db.add(plan)
    env.db.flush()
    return plan


def _record(env, journey: CustomerDealJourney, plan: PaymentPlan, number: str, amount: str, *,
            confirmation: str = PaymentConfirmationStatus.CONFIRMED) -> PaymentRecord:
    record = PaymentRecord(
        team_id=TEAM,
        payment_plan_id=plan.id,
        deal_journey_id=journey.id,
        record_number=f"RECORD-{number}",
        actual_amount=Decimal(amount),
        payment_date=date(2026, 9, 20),
        created_time=datetime(2026, 9, 20, 10),
        confirmation_status=confirmation,
        creator_id="1",
    )
    env.db.add(record)
    env.db.flush()
    return record


def _metrics(env, journey: CustomerDealJourney):
    env.db.commit()
    return load_journey_metrics(env.db, TEAM, [journey.id]).get(journey.id)


def test_crm301_samples_hold_for_one_definition(api_env):
    ningde = seed_journey(api_env)
    contract = _contract(api_env, ningde, "ND", "548000")
    plan = _plan(api_env, ningde, contract, "ND", "548000")
    _record(api_env, ningde, plan, "ND", "356000")
    shishun = seed_journey(api_env)
    _contract(api_env, shishun, "SS", "100000")

    ningde_metrics = _metrics(api_env, ningde)
    assert (ningde_metrics.contract_amount, ningde_metrics.payment_remaining_amount, ningde_metrics.payment_progress) == (
        Decimal("548000.0"),
        Decimal("192000.0"),
        65,
    )
    # 广西时顺：有合同、没排回款计划 → 合同金额有值，待回款与进度为空。
    shishun_metrics = _metrics(api_env, shishun)
    assert (shishun_metrics.contract_amount, shishun_metrics.payment_remaining_amount, shishun_metrics.payment_progress) == (
        Decimal("100000.0"),
        None,
        None,
    )


@pytest.mark.parametrize(
    ("plan_amount", "paid", "expected_remaining", "expected_progress"),
    [
        ("14300", "14300", Decimal("0"), 100),  # 已全额收回
        ("1000", "1200", Decimal("0"), 100),  # 超付封顶
        ("0", "0", Decimal("0"), None),  # 计划金额为 0，不臆造百分比
        ("50000", None, Decimal("50000"), 0),  # 已排计划、一分未回
        ("720000", "576000", Decimal("144000"), 80),  # 比亚迪
    ],
)
def test_payment_progress_boundaries(api_env, plan_amount, paid, expected_remaining, expected_progress):
    journey = seed_journey(api_env)
    contract = _contract(api_env, journey, "C1", "720000")
    plan = _plan(api_env, journey, contract, "P1", plan_amount)
    if paid is not None:
        _record(api_env, journey, plan, "R1", paid)
    metrics = _metrics(api_env, journey)
    assert metrics.payment_remaining_amount == expected_remaining
    assert metrics.payment_progress == expected_progress


def test_records_without_a_plan_do_not_invent_a_percentage(api_env):
    journey = seed_journey(api_env)
    contract = _contract(api_env, journey, "C1", "50000")
    plan = _plan(api_env, journey, contract, "P1", "90000", status=PaymentPlanStatus.INVALIDATED)
    _record(api_env, journey, plan, "R1", "90000")

    metrics = _metrics(api_env, journey)
    assert metrics.payment_summary.record_count == 1
    assert (metrics.payment_remaining_amount, metrics.payment_progress) == (None, None)


def test_contract_amount_counts_drafts_and_drops_revoked_or_deleted_contracts(api_env):
    """Q1=A：草稿计入；撤销与删除不计入。"""
    journey = seed_journey(api_env)
    _contract(api_env, journey, "DRAFT", "100", status=ContractStatus.DRAFT)
    _contract(api_env, journey, "SIGNED", "200")
    _contract(api_env, journey, "REVOKED", "400", status=ContractStatus.REVOKED)
    _contract(api_env, journey, "DELETED", "800", status=ContractStatus.DRAFT, deleted=True)

    metrics = _metrics(api_env, journey)
    assert metrics.contract_amount == Decimal("300.0")
    assert (metrics.contract_summary.count, metrics.contract_summary.signed_count) == (2, 1)


def test_invalidated_plans_and_unconfirmed_records_are_excluded(api_env):
    journey = seed_journey(api_env)
    contract = _contract(api_env, journey, "C1", "300")
    active = _plan(api_env, journey, contract, "ACTIVE", "100")
    _plan(api_env, journey, contract, "VOID", "50", status=PaymentPlanStatus.INVALIDATED)
    _record(api_env, journey, active, "CONFIRMED", "40")
    _record(api_env, journey, active, "PENDING", "30", confirmation=PaymentConfirmationStatus.PENDING)
    _record(api_env, journey, active, "DISPUTED", "20", confirmation=PaymentConfirmationStatus.DISPUTED)

    metrics = _metrics(api_env, journey)
    assert metrics.payment_summary.planned_amount == 100.0
    assert metrics.payment_summary.paid_amount == 40.0
    assert (metrics.payment_remaining_amount, metrics.payment_progress) == (Decimal("60.0"), 40)


def test_completed_plan_of_a_revoked_contract_stays_in_the_plan_total(api_env):
    """撤销只作废未完成的计划；已完成计划仍在计划金额里（现状口径，这次不改）。"""
    journey = seed_journey(api_env)
    contract = _contract(api_env, journey, "C1", "300", status=ContractStatus.REVOKED)
    _plan(api_env, journey, contract, "DONE", "80", status=PaymentPlanStatus.COMPLETED)

    metrics = _metrics(api_env, journey)
    assert metrics.contract_amount is None
    assert (metrics.payment_remaining_amount, metrics.payment_progress) == (Decimal("80.0"), 0)


def test_another_teams_rows_never_leak_into_the_rollup(api_env):
    journey = seed_journey(api_env)
    contract = _contract(api_env, journey, "C1", "300")
    _plan(api_env, journey, contract, "P1", "100")
    foreign = _contract(api_env, journey, "OTHER", "999", team_id=2)
    _plan(api_env, journey, foreign, "OTHER-P", "999", team_id=2)

    metrics = _metrics(api_env, journey)
    assert (metrics.contract_amount, metrics.payment_summary.planned_amount) == (Decimal("300.0"), 100.0)


def test_list_filter_expressions_read_the_same_values_as_the_loader(api_env):
    big = seed_journey(api_env)
    big_contract = _contract(api_env, big, "BIG", "548000")
    big_plan = _plan(api_env, big, big_contract, "BIG", "548000")
    _record(api_env, big, big_plan, "BIG", "356000")
    unpaid = seed_journey(api_env)
    unpaid_contract = _contract(api_env, unpaid, "UNPAID", "50000")
    _plan(api_env, unpaid, unpaid_contract, "UNPAID", "50000")
    no_plan = seed_journey(api_env)
    _contract(api_env, no_plan, "NOPLAN", "100000")
    api_env.db.commit()

    remaining = journey_metric_expression("payment_remaining_amount", TEAM)
    rows = (
        api_env.db.execute(
            select(CustomerDealJourney.id, remaining.label("remaining"))
            .where(CustomerDealJourney.team_id == TEAM, remaining >= 100000)
            .order_by(remaining.desc())
        )
        .all()
    )
    # 没有回款计划的旅程是空值，不会被「待回款 ≥ 10 万」当成 0 命中。
    assert [(row.id, row.remaining) for row in rows] == [(big.id, Decimal("192000.0"))]

    progress = journey_metric_expression("payment_progress", TEAM)
    contract_amount = journey_metric_expression("contract_amount", TEAM)
    listed = {
        row.id: (row.contract_amount, None if row.progress is None else int(row.progress))
        for row in api_env.db.execute(
            select(CustomerDealJourney.id, contract_amount.label("contract_amount"), progress.label("progress")).where(
                CustomerDealJourney.team_id == TEAM
            )
        ).all()
    }
    assert listed[big.id] == (Decimal("548000.0"), 65)
    assert listed[unpaid.id] == (Decimal("50000.0"), 0)
    assert listed[no_plan.id] == (Decimal("100000.0"), None)


def test_list_endpoint_filters_and_sorts_on_the_metric_columns(api_env):
    """Q3=A：旅程列表的三个金额列可筛选、可排序，数字与加载函数同源；空值不命中、排序时排在最后。"""
    big = seed_journey(api_env)
    big_contract = _contract(api_env, big, "BIG", "548000")
    big_plan = _plan(api_env, big, big_contract, "BIG", "548000")
    _record(api_env, big, big_plan, "BIG", "356000")
    small = seed_journey(api_env)
    small_contract = _contract(api_env, small, "SMALL", "50000")
    _plan(api_env, small, small_contract, "SMALL", "50000")
    bare = seed_journey(api_env)
    api_env.permissions = ["customer:view:all", "contract:view:own", "payment:view:own"]

    def names(**params):
        body = api_env.client.get("/v1/business-journeys", params=params).json()
        return [item["name"] for item in body["items"]]

    over_100k = json.dumps([{"field": "payment_remaining_amount", "op": "gte", "value": 100000}])
    assert names(filters=over_100k) == [big.name]
    nearly_done = json.dumps([{"field": "payment_progress", "op": "between", "value": [60, 100]}])
    assert names(filters=nearly_done) == [big.name]
    by_contract = json.dumps([{"field": "contract_amount", "direction": "desc"}])
    assert names(sorts=by_contract) == [big.name, small.name, bare.name]
    by_progress = json.dumps([{"field": "payment_progress", "direction": "asc"}])
    assert names(sorts=by_progress) == [small.name, big.name, bare.name]


def test_metric_filters_need_the_matching_view_permission(api_env):
    """没有合同 / 回款查看权限时，按金额筛选或排序被拒绝并写明所需权限，不能靠筛选结果反推金额。"""
    seed_journey(api_env)
    api_env.permissions = ["customer:view:all"]
    for params in (
        {"filters": json.dumps([{"field": "payment_remaining_amount", "op": "gte", "value": 1}])},
        {"sorts": json.dumps([{"field": "contract_amount", "direction": "desc"}])},
    ):
        response = api_env.client.get("/v1/business-journeys", params=params)
        assert response.status_code == 403
    response = api_env.client.get(
        "/v1/business-journeys", params={"filters": json.dumps([{"field": "payment_progress", "op": "gte", "value": 1}])}
    )
    assert "payment:view:own" in response.json()["detail"]
    board = api_env.client.get(
        "/v1/business-journeys/board", params={"sorts": json.dumps([{"field": "contract_amount", "direction": "asc"}])}
    )
    assert board.status_code == 403
    assert "contract:view:own" in board.json()["detail"]


def test_every_shown_metric_has_one_written_definition():
    # The four numbers the journey page shows; the assistant's provenance reads the same sentences.
    assert set(JOURNEY_METRIC_DEFINITIONS) == {
        "amount",
        "contract_amount",
        "payment_remaining_amount",
        "payment_progress",
    }


def _closes_before_any_top_level_comma(sql: str, open_index: int) -> bool:
    depth = 0
    for index in range(open_index, len(sql)):
        if sql[index] == "(":
            depth += 1
        elif sql[index] == ")":
            depth -= 1
            if depth == 0:
                return True
        elif sql[index] == "," and depth == 1:
            return False
    return False


def test_journey_metric_sql_stays_legal_on_mysql() -> None:
    """Production is MySQL, where MAX / MIN are aggregate-only: a SQLite-style scalar ``max(a, b)`` floor or cap is a 1064."""
    import re
    from typing import get_args

    from sqlalchemy.dialects import mysql

    statements = [
        contract_metric_source(Contract.team_id == TEAM, lambda column: column.isnot(None)),
        metric_source("contract", TEAM),
        metric_source("payment", TEAM),
        metric_source("opportunity", TEAM),
        *(journey_metric_expression(column, TEAM) for column in get_args(MetricColumn)),
    ]
    for statement in statements:
        compiled = str(statement.compile(dialect=mysql.dialect()))
        for match in re.finditer(r"\b(max|min)\(", compiled, flags=re.IGNORECASE):
            assert _closes_before_any_top_level_comma(compiled, match.end() - 1), compiled


def test_payment_metric_expressions_read_one_journey_not_the_whole_team() -> None:
    """A list sort evaluates the expression per candidate row: grouping the team's plans each time would not scale."""
    import re

    from sqlalchemy import select
    from sqlalchemy.dialects import mysql

    from app.models.deal_journey import CustomerDealJourney

    for column in ("payment_remaining_amount", "payment_progress", "planned_amount", "paid_amount"):
        expression = journey_metric_expression(column, TEAM)  # type: ignore[arg-type]
        # Compiled the way the list uses it: a scalar subquery inside the query over the journey rows.
        statement = select(CustomerDealJourney.id, expression.label("value")).where(CustomerDealJourney.team_id == TEAM)
        compiled = " ".join(str(statement.compile(dialect=mysql.dialect())).split())
        assert "GROUP BY" not in compiled.upper(), (column, compiled)
        # The journey table is only the outer FROM; every inner aggregate reads it through the correlated
        # column of the current row, so a cross join (whole team on every row) can never appear.
        table_mentions = re.findall(r"\b(?:FROM|JOIN) crm_customer_deal_journeys\b", compiled)
        assert len(table_mentions) == 1, compiled
        assert "crm_customer_deal_journeys.id" in compiled, column

