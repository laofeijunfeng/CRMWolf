"""客户多维分析口径: 列表筛选/排序的 SQL 与批量聚合共用的唯一规则源."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import ColumnElement, and_

if TYPE_CHECKING:
    from decimal import Decimal
from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.opportunity import OpportunityStatus

TOUCHPOINT_WINDOW_DAYS = 30
INVALID_CONTRACT_STATUSES = (ContractStatus.DRAFT, ContractStatus.REVOKED)
APPROVED_PHASE = ApprovalPhase.APPROVED.value
OPEN_OPPORTUNITY = OpportunityStatus.FOLLOWING.value
WON_OPPORTUNITY = OpportunityStatus.WON.value
LOST_OPPORTUNITY = OpportunityStatus.LOST.value
YES = "YES"
NO = "NO"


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
