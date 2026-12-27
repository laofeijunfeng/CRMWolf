# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Registered business rules that any measure or filter may reference (ADR 0011 §3, CRM-292).

A rule is declared once: a stable key, the objects it applies to, the user-facing definition and the
SQL clause. Clauses keep their single caliber source in ``customer_analysis_rules.py``; the BI layer
never copies a formula. The compiler reads this registry instead of a hard-coded rule chain.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING

from sqlalchemy import and_, exists, literal, select

from app.models.contract import Contract, ContractStatus
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.customer_analysis_rules import valid_contract_clause
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlalchemy.sql.elements import ColumnElement

    from app.services.agent.query.schemas import CRMResource

# Design spec v2.0 S26: an open opportunity with no new activity for this many days is "stalled".
STALLED_OPPORTUNITY_DAYS = 16

ClauseBuilder = Callable[[], "ColumnElement[bool]"]


@dataclass(frozen=True)
class RuleDefinition:
    """One registered business rule: which objects it applies to and the clause that enforces it."""

    key: str
    label: str
    definition: str
    applies_to: frozenset[CRMResource]
    clause: ClauseBuilder
    # Other objects the clause reads; the compiler joins them so the clause never fans rows out.
    requires: frozenset[CRMResource] = frozenset()


def _stalled_opportunity_clause() -> ColumnElement[bool]:
    cutoff = business_now() - timedelta(days=STALLED_OPPORTUNITY_DAYS)
    recent_activity = exists(
        select(literal(1)).where(
            CustomerActivity.team_id == Opportunity.team_id,
            CustomerActivity.customer_id == Opportunity.customer_id,
            CustomerActivity.occurred_at >= cutoff,
        )
    )
    return and_(Opportunity.status == OpportunityStatus.FOLLOWING.value, ~recent_activity)


RULES: Mapping[str, RuleDefinition] = MappingProxyType(
    {
        "valid_contract": RuleDefinition(
            key="valid_contract",
            label="有效合同",
            definition="非草稿、未撤销、未删除的合同",
            applies_to=frozenset({"contract"}),
            clause=valid_contract_clause,
        ),
        "won_opportunity": RuleDefinition(
            key="won_opportunity",
            label="赢单",
            definition="状态为赢单的商机",
            applies_to=frozenset({"opportunity"}),
            clause=lambda: Opportunity.status == OpportunityStatus.WON.value,
        ),
        "non_revoked_contract": RuleDefinition(
            key="non_revoked_contract",
            label="未作废合同",
            definition="未作废且未删除的合同（含草稿，与销售看板口径一致）",
            applies_to=frozenset({"contract"}),
            clause=lambda: and_(Contract.deleted_at.is_(None), Contract.status != ContractStatus.REVOKED),
        ),
        "revoked_contract": RuleDefinition(
            key="revoked_contract",
            label="作废合同",
            definition="已作废且未删除的合同",
            applies_to=frozenset({"contract"}),
            clause=lambda: and_(Contract.deleted_at.is_(None), Contract.status == ContractStatus.REVOKED),
        ),
        "unpaid_plan": RuleDefinition(
            key="unpaid_plan",
            label="待回款计划",
            definition="有效合同下尚未完成（待回款、已逾期、部分回款）的回款计划",
            applies_to=frozenset({"payment_plan"}),
            clause=lambda: and_(
                PaymentPlan.status.in_(
                    (PaymentPlanStatus.PENDING, PaymentPlanStatus.OVERDUE, PaymentPlanStatus.PARTIAL)
                ),
                valid_contract_clause(),
            ),
            requires=frozenset({"contract"}),
        ),
        "confirmed_payment": RuleDefinition(
            key="confirmed_payment",
            label="已确认回款",
            definition="财务已确认入账的回款记录",
            applies_to=frozenset({"payment"}),
            clause=lambda: PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED,
        ),
        "overdue_plan": RuleDefinition(
            key="overdue_plan",
            label="逾期计划",
            definition="有效合同下已逾期的回款计划",
            applies_to=frozenset({"payment_plan"}),
            clause=lambda: and_(PaymentPlan.status == PaymentPlanStatus.OVERDUE, valid_contract_clause()),
            requires=frozenset({"contract"}),
        ),
        "stalled_opportunity": RuleDefinition(
            key="stalled_opportunity",
            label="停滞商机",
            definition=f"在跟且 {STALLED_OPPORTUNITY_DAYS} 天以上没有新跟进的商机",
            applies_to=frozenset({"opportunity"}),
            clause=_stalled_opportunity_clause,
        ),
    }
)


def rule_definition(key: str) -> RuleDefinition:
    try:
        return RULES[key]
    except KeyError as exc:
        raise ValueError(f"unsupported metric base_rule: {key}") from exc


def rule_clause(key: str) -> ColumnElement[bool]:
    return rule_definition(key).clause()


def rules_for(resource: CRMResource) -> tuple[RuleDefinition, ...]:
    return tuple(rule for rule in RULES.values() if resource in rule.applies_to)
