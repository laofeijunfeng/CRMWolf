"""业务旅程派生指标的唯一口径源（CRM-305）。

合同金额、待回款金额、回款进度各在这里定义一次：合同、回款计划、回款记录的范围取
``customer_analysis_rules`` 的共享子句，待回款与回款进度只在 ``_payment_rollup`` 里计算。
页面加载（``load_journey_metrics``）、旅程列表筛排（``journey_metric_expression``）和业务旅程
主题聚合（``metric_source``）都从同一组构造函数取 SQL，所以页面和助手读到的永远是同一个数。

边界：没有合同时合同金额为空；没有回款计划时待回款金额与回款进度为空（不臆造百分比）；
计划金额为 0 时回款进度为空；待回款最低为 0，回款进度最高 100。
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, TypeAlias, cast

from sqlalchemy import and_, case, func, literal, select

from app.models.contract import Contract
from app.models.deal_journey import CustomerDealJourney
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentRecord
from app.services.customer_analysis_rules import (
    active_payment_plan_clause,
    confirmed_payment_record_clause,
    non_revoked_contract_clause,
)
from app.services.deal_journey_stage import BusinessJourneyContractSummary, BusinessJourneyPaymentSummary

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from sqlalchemy import ColumnElement, FromClause, InstrumentedAttribute, Select
    from sqlalchemy.orm import Session
    from sqlalchemy.sql.selectable import ScalarSelect

MetricColumn = Literal[
    "contract_count",
    "signed_count",
    "contract_amount",
    "plan_count",
    "record_count",
    "planned_amount",
    "paid_amount",
    "payment_remaining_amount",
    "payment_progress",
]
CONTRACT_METRIC_COLUMNS: frozenset[str] = frozenset({"contract_count", "signed_count", "contract_amount"})
# Scope a fact table to one journey: either ``deal_journey_id IN (...)`` or ``deal_journey_id == <outer row>``.
JourneyClause: TypeAlias = "Callable[[InstrumentedAttribute[Any]], ColumnElement[bool]]"

# 口径文字：助手的出处栏与口径工具都读这里，页面与助手同一句。
JOURNEY_METRIC_DEFINITIONS: dict[str, str] = {
    "contract_amount": "旅程下未删除、未撤销的合同金额合计（含草稿）；没有合同时为空",
    "payment_remaining_amount": (
        "旅程下未作废回款计划的计划金额，减去已确认入账的回款记录金额，最低为 0；没有回款计划时为空"
    ),
    "payment_progress": (
        "已确认入账的回款记录金额 ÷ 未作废回款计划的计划金额，取整百分比，最高 100%；"
        "没有回款计划或计划金额为 0 时为空"
    ),
    "amount": "旅程主商机的预计金额；没有主商机时为 0",
}

NO_CONTRACT = BusinessJourneyContractSummary(count=0, signed_count=0, amount=0)
NO_PAYMENT = BusinessJourneyPaymentSummary(
    plan_count=0, record_count=0, planned_amount=0, paid_amount=0, remaining_amount=0
)


@dataclass(frozen=True)
class JourneyMetrics:
    """一段旅程的合同与回款汇总，加上页面展示的三个派生值（没有依据时为空）。"""

    contract_summary: BusinessJourneyContractSummary
    payment_summary: BusinessJourneyPaymentSummary
    contract_amount: Decimal | None
    payment_remaining_amount: Decimal | None
    payment_progress: int | None


def empty_journey_metrics() -> JourneyMetrics:
    return JourneyMetrics(NO_CONTRACT, NO_PAYMENT, None, None, None)


def _these_journeys(journey_ids: Sequence[int]) -> JourneyClause:
    return lambda column: column.in_(journey_ids)


def _outer_journey(column: InstrumentedAttribute[Any]) -> ColumnElement[bool]:
    """Scope a fact row to the enclosing query's ``CustomerDealJourney`` row (correlated subquery)."""
    return cast("ColumnElement[bool]", column == CustomerDealJourney.id)


# ----------------------------------------------------------------- 合同汇总


def _contract_columns() -> dict[str, Any]:
    """合同汇总的三个聚合列：份数、已签份数、金额（没有合同时金额为空）。"""
    count = func.count(Contract.id)
    # Every column is labelled with its registry key so the compiler can address it by name.
    return {
        "contract_count": count.label("contract_count"),
        "signed_count": func.sum(case((Contract.signing_date.isnot(None), 1), else_=0)).label("signed_count"),
        "contract_amount": case(
            (count > 0, func.coalesce(func.sum(Contract.total_amount), 0)), else_=None
        ).label("contract_amount"),
    }


def _contract_scope(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> list[ColumnElement[bool]]:
    """一份合同属于旅程汇总的范围：团队、旅程、未删除且未撤销。分组与逐行两种形态共用。"""
    return [
        team_clause,
        Contract.deal_journey_id.isnot(None),
        journey_clause(Contract.deal_journey_id),
        non_revoked_contract_clause(),
    ]


def journey_contract_conditions(*, team_id: int, journey_ids: Sequence[int]) -> list[ColumnElement[bool]]:
    """Contracts that belong to the given journeys: the one scope every reader of "this journey's contracts" uses.

    The board contract summary, cumulative progress and the closure status (CRM-311) all read contracts
    through this scope: same team, linked to the journey, not deleted, not revoked. A revoked contract no
    longer blocks the journey from completing. Trade-party contracts keep the journey's customer
    (``trade_party_customer_id`` is a separate column), so they are never excluded here.
    """

    return _contract_scope(Contract.team_id == team_id, _these_journeys(list(journey_ids)))


def contract_metric_source(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> Select[Any]:
    """按旅程分组的合同汇总；没有合同的旅程不出现在结果里。"""
    return (
        select(Contract.deal_journey_id.label("deal_journey_id"), *_contract_columns().values())
        .where(*_contract_scope(team_clause, journey_clause))
        .group_by(Contract.deal_journey_id)
    )


# ----------------------------------------------------------------- 回款汇总


def _plan_scope(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> list[ColumnElement[bool]]:
    """一份回款计划属于旅程汇总的范围：团队、旅程、未作废。分组、派生表与逐行三种形态共用。"""
    return [
        team_clause,
        PaymentPlan.deal_journey_id.isnot(None),
        journey_clause(PaymentPlan.deal_journey_id),
        active_payment_plan_clause(),
    ]


def _record_scope(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> list[ColumnElement[bool]]:
    """一条回款记录属于旅程汇总的范围：团队、旅程、已确认入账。"""
    return [
        team_clause,
        PaymentRecord.deal_journey_id.isnot(None),
        journey_clause(PaymentRecord.deal_journey_id),
        confirmed_payment_record_clause(),
    ]


def _plan_totals(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> Select[Any]:
    return (
        select(
            PaymentPlan.deal_journey_id.label("deal_journey_id"),
            func.count(PaymentPlan.id).label("plan_count"),
            func.coalesce(func.sum(PaymentPlan.planned_amount), 0).label("planned_amount"),
        )
        .where(*_plan_scope(team_clause, journey_clause))
        .group_by(PaymentPlan.deal_journey_id)
    )


def _record_totals(team_clause: ColumnElement[bool], journey_clause: JourneyClause) -> Select[Any]:
    return (
        select(
            PaymentRecord.deal_journey_id.label("deal_journey_id"),
            func.count(PaymentRecord.id).label("record_count"),
            func.coalesce(func.sum(PaymentRecord.actual_amount), 0).label("paid_amount"),
        )
        .where(*_record_scope(team_clause, journey_clause))
        .group_by(PaymentRecord.deal_journey_id)
    )


def _payment_columns(
    plan_count: ColumnElement[Any],
    record_count: ColumnElement[Any],
    planned: ColumnElement[Any],
    paid: ColumnElement[Any],
    *,
    labelled: bool,
) -> dict[str, Any]:
    """六个回款列；待回款金额与回款进度只在这里计算，分组形态与逐行形态共用。"""
    has_plan = plan_count > 0
    # SQLite's scalar ``max(a, b)`` / ``min(a, b)`` have no MySQL equivalent (``MAX`` is aggregate-only there),
    # so floors and caps are CASE expressions that read the same on both engines.
    remaining = planned - paid
    progress = func.round(paid / planned * 100)
    columns: dict[str, Any] = {
        "plan_count": plan_count,
        "record_count": record_count,
        "planned_amount": planned,
        "paid_amount": paid,
        "payment_remaining_amount": case(
            (has_plan, case((remaining < 0, literal(0)), else_=remaining)), else_=None
        ),
        "payment_progress": case(
            (and_(has_plan, planned > 0), case((progress > 100, literal(100)), else_=progress)),
            else_=None,
        ),
    }
    if labelled:
        # Grouped columns carry their registry key so the compiler can address them by name.
        columns = {key: value.label(key) for key, value in columns.items()}
    return columns


def _payment_rollup(
    journey: FromClause,
    team_id: int,
    journey_clause: JourneyClause,
) -> tuple[Any, dict[str, Any]]:
    """分组形态：计划与已确认回款各自分组后左连接到旅程行。"""

    # The inner totals are FROM-clause derived tables: they take the team as a literal, never the outer row.
    team_value = literal(team_id)
    plans = _plan_totals(PaymentPlan.team_id == team_value, journey_clause).subquery("journey_plan_totals")
    records = _record_totals(PaymentRecord.team_id == team_value, journey_clause).subquery("journey_record_totals")
    from_clause = journey.outerjoin(plans, plans.c.deal_journey_id == journey.c.id).outerjoin(
        records, records.c.deal_journey_id == journey.c.id
    )
    columns = _payment_columns(
        func.coalesce(plans.c.plan_count, 0),
        func.coalesce(records.c.record_count, 0),
        func.coalesce(plans.c.planned_amount, 0),
        func.coalesce(records.c.paid_amount, 0),
        labelled=True,
    )
    return from_clause, columns


def _payment_scalar_columns(team_id: int) -> dict[str, Any]:
    """逐行形态：四个相关标量聚合，各自只读当前旅程那一行（走 ``deal_journey_id`` 索引）。

    MySQL 不允许 FROM 里的派生表引用外层列，所以列表筛排不能复用分组形态：否则每评估一行都要把全团队的
    计划与记录重新分组一次。谓词仍取同一组 ``_plan_scope`` / ``_record_scope``，派生值仍取 ``_payment_columns``。
    """

    def one(value: ColumnElement[Any], scope: list[ColumnElement[bool]]) -> ScalarSelect[Any]:
        # Explicit correlation: without it the middle SELECT (which has no FROM) lets the engine put the journey
        # table into the inner FROM as a cross join instead of reading the enclosing row.
        return select(value).where(*scope).correlate(CustomerDealJourney).scalar_subquery()

    plan_scope = _plan_scope(PaymentPlan.team_id == team_id, _outer_journey)
    record_scope = _record_scope(PaymentRecord.team_id == team_id, _outer_journey)
    return _payment_columns(
        one(func.count(PaymentPlan.id), plan_scope),
        one(func.count(PaymentRecord.id), record_scope),
        one(func.coalesce(func.sum(PaymentPlan.planned_amount), 0), plan_scope),
        one(func.coalesce(func.sum(PaymentRecord.actual_amount), 0), record_scope),
        labelled=False,
    )


# ---------------------------------------------------------- 主题聚合用的派生表


def metric_source(kind: Literal["contract", "payment", "opportunity"], team_id: int) -> Select[Any]:
    """聚合用的分组派生表：只取本团队的数据，由调用方按 ``deal_journey_id`` 左连接到旅程表。"""
    if kind == "contract":
        return contract_metric_source(
            Contract.team_id == team_id, lambda column: column.isnot(None)
        )
    journey = CustomerDealJourney.__table__
    if kind == "opportunity":
        # 商机金额取主商机的预计金额，没有主商机按 0（与页面 ``_opportunity_amount`` 一致）。
        return (
            select(
                journey.c.id.label("deal_journey_id"),
                func.coalesce(Opportunity.total_amount, 0).label("amount"),
            )
            .select_from(
                journey.outerjoin(
                    Opportunity,
                    and_(
                        Opportunity.id == journey.c.primary_opportunity_id,
                        Opportunity.team_id == team_id,
                    ),
                )
            )
            .where(journey.c.team_id == team_id)
        )
    from_clause, columns = _payment_rollup(journey, team_id, lambda column: column.isnot(None))
    return (
        select(journey.c.id.label("deal_journey_id"), *columns.values())
        .select_from(from_clause)
        .where(journey.c.team_id == team_id)
    )


# ------------------------------------------------- 列表筛排用的相关标量表达式


def journey_metric_expression(column: MetricColumn, team_id: int) -> ScalarSelect[Any]:
    """旅程列表筛选、排序用的标量子查询：与 ``load_journey_metrics`` 同一组谓词和派生值。

    只在条件里引用外层的 ``CustomerDealJourney`` 行（MySQL 不允许 FROM 里的派生表引用外层列），每个内层聚合
    都按当前旅程走索引。不能用在分组聚合的查询里。
    """
    if column in CONTRACT_METRIC_COLUMNS:
        scope = _contract_scope(Contract.team_id == team_id, _outer_journey)
        return select(_contract_columns()[column]).where(*scope).scalar_subquery()
    return select(_payment_scalar_columns(team_id)[column]).correlate(CustomerDealJourney).scalar_subquery()


# ------------------------------------------------------------------- 加载


def _summary_float(value: Decimal | None) -> float:
    return float(value or 0)


def load_journey_metrics(db: Session, team_id: int, journey_ids: Sequence[int]) -> dict[int, JourneyMetrics]:
    """按旅程编号批量加载合同与回款指标；没有任何合同、计划或已确认回款的旅程不出现在结果里。"""
    if not journey_ids:
        return {}
    contracts: dict[int, tuple[int, int, Decimal]] = {}
    for journey_id, count, signed_count, amount in db.execute(
        contract_metric_source(Contract.team_id == team_id, _these_journeys(journey_ids))
    ).all():
        if journey_id is not None:
            contracts[int(journey_id)] = (int(count or 0), int(signed_count or 0), Decimal(str(amount or 0)))
    payments: dict[int, tuple[int, int, Decimal, Decimal, Decimal | None, int | None]] = {}
    journey = CustomerDealJourney.__table__
    from_clause, columns = _payment_rollup(journey, team_id, _these_journeys(journey_ids))
    statement = (
        select(journey.c.id, *columns.values())
        .select_from(from_clause)
        .where(journey.c.team_id == team_id, journey.c.id.in_(journey_ids))
    )
    for row in db.execute(statement).all():
        plan_count, record_count, planned, paid, plan_remaining, plan_progress = row[1:]
        payments[int(row[0])] = (
            int(plan_count or 0),
            int(record_count or 0),
            Decimal(str(planned or 0)),
            Decimal(str(paid or 0)),
            None if plan_remaining is None else Decimal(str(plan_remaining)),
            None if plan_progress is None else int(Decimal(str(plan_progress))),
        )

    result: dict[int, JourneyMetrics] = {}
    for journey_id in journey_ids:
        contract = contracts.get(journey_id)
        payment = payments.get(journey_id)
        if payment is not None and payment[0] == 0 and payment[1] == 0:
            payment = None
        if contract is None and payment is None:
            continue
        contract_summary = (
            NO_CONTRACT
            if contract is None
            else BusinessJourneyContractSummary(
                count=contract[0], signed_count=contract[1], amount=_summary_float(contract[2])
            )
        )
        remaining: Decimal | None = None
        progress: int | None = None
        payment_summary = NO_PAYMENT
        if payment is not None:
            remaining = payment[4]
            progress = payment[5]
            payment_summary = BusinessJourneyPaymentSummary(
                plan_count=payment[0],
                record_count=payment[1],
                planned_amount=_summary_float(payment[2]),
                paid_amount=_summary_float(payment[3]),
                remaining_amount=_summary_float(remaining),
            )
        result[journey_id] = JourneyMetrics(
            contract_summary=contract_summary,
            payment_summary=payment_summary,
            contract_amount=contract[2] if contract is not None else None,
            payment_remaining_amount=remaining,
            payment_progress=progress,
        )
    return result


__all__ = [
    "CONTRACT_METRIC_COLUMNS",
    "JOURNEY_METRIC_DEFINITIONS",
    "NO_CONTRACT",
    "NO_PAYMENT",
    "JourneyMetrics",
    "contract_metric_source",
    "empty_journey_metrics",
    "journey_contract_conditions",
    "journey_metric_expression",
    "load_journey_metrics",
    "metric_source",
]
