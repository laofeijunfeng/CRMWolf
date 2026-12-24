"""客户多维分析口径: 列表筛选/排序的 SQL 与批量聚合共用的唯一规则源."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import ColumnElement, and_

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.opportunity import OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord

TOUCHPOINT_WINDOW_DAYS = 30
INVALID_CONTRACT_STATUSES = (ContractStatus.DRAFT, ContractStatus.REVOKED)
APPROVED_PHASE = ApprovalPhase.APPROVED.value
OPEN_OPPORTUNITY = OpportunityStatus.FOLLOWING.value
WON_OPPORTUNITY = OpportunityStatus.WON.value
LOST_OPPORTUNITY = OpportunityStatus.LOST.value
YES = "YES"
NO = "NO"
LICENSE_TYPE_SEGMENTS = (("SUBSCRIPTION", "订阅"), ("PERPETUAL", "买断"))
# 金额档: 单笔金额 (商机/合同/回款) 的分档; 上界含当档 (<=). 客户 LTV 档位是客户级合计, 规则不同.
AMOUNT_BAND_SEGMENTS = (
    ("under_100k", "10 万以下"),
    ("100k_500k", "10–50 万"),  # noqa: RUF001
    ("500k_1m", "50–100 万"),  # noqa: RUF001
    ("over_1m", "100 万以上"),
)
AMOUNT_BAND_UPPER_BOUNDS = (Decimal(100_000), Decimal(500_000), Decimal(1_000_000))


class PaymentHealth:
    OVERDUE = "OVERDUE"
    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    NONE = "NONE"


def touchpoint_window_start(now: datetime) -> datetime:
    return now - timedelta(days=TOUCHPOINT_WINDOW_DAYS)


def valid_contract_clause() -> ColumnElement[bool]:
    """有效合同: 非草稿、未撤销、未软删."""
    return and_(
        Contract.status.notin_(INVALID_CONTRACT_STATUSES),
        Contract.deleted_at.is_(None),
        Contract.revoked_at.is_(None),
    )


def non_revoked_contract_clause(contract: type[Contract] = Contract) -> ColumnElement[bool]:
    """未删除且未撤销的合同（含草稿）：业务旅程合同金额与销售看板的合同范围。

    ``contract`` lets a caller that resolves the model itself (the opportunity CRUD imports it lazily) build
    the same predicate over that class instead of the module-level one.
    """
    return and_(contract.deleted_at.is_(None), contract.status != ContractStatus.REVOKED)


def active_payment_plan_clause() -> ColumnElement[bool]:
    """未作废的回款计划。"""
    return PaymentPlan.status != PaymentPlanStatus.INVALIDATED


def confirmed_payment_record_clause() -> ColumnElement[bool]:
    """已确认入账的回款记录。"""
    return PaymentRecord.confirmation_status == PaymentConfirmationStatus.CONFIRMED


def amount_band_key(amount: Decimal) -> str:
    for (key, _label), upper_bound in zip(AMOUNT_BAND_SEGMENTS, AMOUNT_BAND_UPPER_BOUNDS, strict=False):
        if amount <= upper_bound:
            return key
    return AMOUNT_BAND_SEGMENTS[-1][0]


def classify_payment_health(contract_count: int, pending: Decimal, overdue: Decimal) -> str:
    """优先级: 有逾期 > 有待回款 > 已结清(有有效合同) > 无有效合同."""
    if overdue > 0:
        return PaymentHealth.OVERDUE
    if pending > 0:
        return PaymentHealth.PENDING
    if contract_count > 0:
        return PaymentHealth.COMPLETED
    return PaymentHealth.NONE


def days_until_license_expiry(expiry: date | None, is_permanent: bool, today: date) -> int | None:
    """永久授权与未授权为空; 已过期为负数."""
    if is_permanent or expiry is None:
        return None
    return (expiry - today).days
