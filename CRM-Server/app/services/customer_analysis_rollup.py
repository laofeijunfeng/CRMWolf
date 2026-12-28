"""客户多维分析批量聚合服务: 按页批量 GROUP BY, 避免 N+1 与默认列表子查询开销."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, case, func, select

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import date, datetime

    from sqlalchemy.orm import Session
from app.models.contract import Contract
from app.models.customer import Contact, Customer
from app.models.customer_activity import CustomerActivity
from app.models.deployment import DeploymentInfo
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.sales_commitment import FollowUpTask, FollowUpTaskKind, FollowUpTaskStatus
from app.services.customer_analysis_rules import (
    APPROVED_PHASE,
    LOST_OPPORTUNITY,
    NO,
    OPEN_OPPORTUNITY,
    WON_OPPORTUNITY,
    YES,
    PaymentHealth,
    classify_payment_health,
    days_until_license_expiry,
    touchpoint_window_start,
    valid_contract_clause,
)
from app.utils.time import business_now

BATCH_SIZE = 500
ZERO = Decimal("0")


def _to_decimal(value: object) -> Decimal:
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


@dataclass(frozen=True)
class CustomerAnalysisRollup:
    # 触达热度 (7)
    last_touchpoint_at: datetime | None = None
    days_since_last_touchpoint: int | None = None
    last_touchpoint_kind: str | None = None
    touchpoint_count_30d: int = 0
    last_touchpoint_summary: str | None = None
    avg_activity_score_30d: float | None = None
    has_overdue_followup: str = NO
    # 授权与续费 (2)
    days_until_license_expiry: int | None = None
    deployment_count: int = 0
    # 商机转化 (5)
    open_opportunity_count: int = 0
    open_opportunity_amount: Decimal = ZERO
    highest_opportunity_stage: str | None = None
    won_opportunity_count: int = 0
    lost_opportunity_count: int = 0
    # 合同与回款 (7)
    total_contract_amount: Decimal = ZERO
    contract_count: int = 0
    last_contract_signed_date: date | None = None
    total_paid_amount: Decimal = ZERO
    pending_payment_amount: Decimal = ZERO
    overdue_payment_amount: Decimal = ZERO
    payment_health_status: str = PaymentHealth.NONE
    # 关系覆盖 (2)
    contact_count: int = 0
    has_decision_maker: str = NO
    # 图表内部辅助字段(不直接输出到列表/详情 API)
    nearest_followup_at: datetime | None = None

    def to_response_dict(
        self,
        *,
        include_opportunity: bool = True,
        include_contract: bool = True,
        include_payment: bool = True,
    ) -> dict[str, Any]:
        return {
            "last_touchpoint_at": self.last_touchpoint_at,
            "days_since_last_touchpoint": self.days_since_last_touchpoint,
            "last_touchpoint_kind": self.last_touchpoint_kind,
            "touchpoint_count_30d": self.touchpoint_count_30d,
            "last_touchpoint_summary": self.last_touchpoint_summary,
            "avg_activity_score_30d": self.avg_activity_score_30d,
            "has_overdue_followup": self.has_overdue_followup,
            "days_until_license_expiry": self.days_until_license_expiry,
            "deployment_count": self.deployment_count,
            "open_opportunity_count": self.open_opportunity_count if include_opportunity else None,
            "open_opportunity_amount": float(round(self.open_opportunity_amount, 2)) if include_opportunity else None,
            "highest_opportunity_stage": self.highest_opportunity_stage if include_opportunity else None,
            "won_opportunity_count": self.won_opportunity_count if include_opportunity else None,
            "lost_opportunity_count": self.lost_opportunity_count if include_opportunity else None,
            "total_contract_amount": float(round(self.total_contract_amount, 2)) if include_contract else None,
            "contract_count": self.contract_count if include_contract else None,
            "last_contract_signed_date": self.last_contract_signed_date if include_contract else None,
            "total_paid_amount": float(round(self.total_paid_amount, 2)) if include_payment else None,
            "pending_payment_amount": float(round(self.pending_payment_amount, 2)) if include_payment else None,
            "overdue_payment_amount": float(round(self.overdue_payment_amount, 2)) if include_payment else None,
            "payment_health_status": self.payment_health_status if include_payment else None,
            "contact_count": self.contact_count,
            "has_decision_maker": self.has_decision_maker,
        }


def _load_batch(
    db: Session,
    team_id: int,
    batch: list[int],
    now: datetime,
    license_info: Mapping[int, tuple[date | None, bool]],
) -> dict[int, CustomerAnalysisRollup]:
    window_start = touchpoint_window_start(now)
    today = now.date()

    # 1a. 客户活动聚合
    activity_agg: dict[int, tuple[datetime | None, int, float | None]] = {}
    act_rows = db.execute(
        select(
            CustomerActivity.customer_id,
            func.max(CustomerActivity.occurred_at),
            func.sum(case((CustomerActivity.occurred_at >= window_start, 1), else_=0)),
            func.avg(
                case(
                    (
                        and_(
                            CustomerActivity.occurred_at >= window_start,
                            CustomerActivity.effectiveness_score.isnot(None),
                        ),
                        CustomerActivity.effectiveness_score,
                    ),
                    else_=None,
                )
            ),
        )
        .where(
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id.in_(batch),
        )
        .group_by(CustomerActivity.customer_id)
    ).all()
    for cid, last_occ, cnt_30d, avg_score in act_rows:
        if cid is None:
            continue
        activity_agg[int(cid)] = (
            last_occ,
            int(cnt_30d or 0),
            round(float(avg_score), 1) if avg_score is not None else None,
        )

    # 1b. 最新一条活动 (occurred_at DESC, id DESC)
    latest_subq = (
        select(
            CustomerActivity.customer_id.label("customer_id"),
            func.max(CustomerActivity.occurred_at).label("max_occ"),
        )
        .where(
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id.in_(batch),
        )
        .group_by(CustomerActivity.customer_id)
        .subquery()
    )
    latest_activity: dict[int, tuple[int, str | None, str | None, datetime | None]] = {}
    latest_rows = db.execute(
        select(
            CustomerActivity.customer_id,
            CustomerActivity.id,
            CustomerActivity.activity_kind,
            CustomerActivity.summary,
            CustomerActivity.next_follow_time,
        )
        .join(
            latest_subq,
            and_(
                CustomerActivity.customer_id == latest_subq.c.customer_id,
                CustomerActivity.occurred_at == latest_subq.c.max_occ,
            ),
        )
        .where(CustomerActivity.team_id == team_id)
    ).all()
    for cid, act_id, kind, summary, next_follow in latest_rows:
        if cid is None:
            continue
        cid_int = int(cid)
        act_id_int = int(act_id)
        prev = latest_activity.get(cid_int)
        if prev is None or act_id_int > prev[0]:
            latest_activity[cid_int] = (act_id_int, kind, summary, next_follow)

    # 2. 未关闭跟进任务最早到期时间
    min_open_task_due: dict[int, datetime] = {}
    task_rows = db.execute(
        select(FollowUpTask.customer_id, func.min(FollowUpTask.due_at))
        .where(
            FollowUpTask.team_id == team_id,
            FollowUpTask.customer_id.in_(batch),
            FollowUpTask.task_kind == FollowUpTaskKind.FOLLOW_UP,
            FollowUpTask.status == FollowUpTaskStatus.OPEN,
        )
        .group_by(FollowUpTask.customer_id)
    ).all()
    for cid, due_at in task_rows:
        if due_at is not None:
            min_open_task_due[int(cid)] = due_at

    # 3. 部署数量
    deployments: dict[int, int] = {}
    dep_rows = db.execute(
        select(DeploymentInfo.customer_id, func.count(DeploymentInfo.id))
        .where(
            DeploymentInfo.team_id == team_id,
            DeploymentInfo.customer_id.in_(batch),
        )
        .group_by(DeploymentInfo.customer_id)
    ).all()
    for cid, cnt in dep_rows:
        deployments[int(cid)] = int(cnt or 0)

    # 4a. 商机聚合
    opp_agg: dict[int, tuple[int, Decimal, int, int]] = {}
    opp_rows = db.execute(
        select(
            Opportunity.customer_id,
            func.sum(case((Opportunity.status == OPEN_OPPORTUNITY, 1), else_=0)),
            func.coalesce(
                func.sum(case((Opportunity.status == OPEN_OPPORTUNITY, Opportunity.total_amount), else_=0)),
                0,
            ),
            func.sum(case((Opportunity.status == WON_OPPORTUNITY, 1), else_=0)),
            func.sum(case((Opportunity.status == LOST_OPPORTUNITY, 1), else_=0)),
        )
        .where(
            Opportunity.team_id == team_id,
            Opportunity.customer_id.in_(batch),
        )
        .group_by(Opportunity.customer_id)
    ).all()
    for cid, open_cnt, open_amt, won_cnt, lost_cnt in opp_rows:
        opp_agg[int(cid)] = (
            int(open_cnt or 0),
            _to_decimal(open_amt),
            int(won_cnt or 0),
            int(lost_cnt or 0),
        )

    # 4b. 在途商机最高阶段 (COALESCE(current_win_probability, win_probability) DESC, id DESC)
    highest_stage: dict[int, tuple[int, int, str | None]] = {}
    stage_rows = db.execute(
        select(
            Opportunity.customer_id,
            Opportunity.id,
            Opportunity.current_stage_name,
            func.coalesce(Opportunity.current_win_probability, Opportunity.win_probability),
        ).where(
            Opportunity.team_id == team_id,
            Opportunity.customer_id.in_(batch),
            Opportunity.status == OPEN_OPPORTUNITY,
        )
    ).all()
    for cid, opp_id, stage_name, prob in stage_rows:
        cid_int = int(cid)
        key = (int(prob or 0), int(opp_id))
        prev_stage = highest_stage.get(cid_int)
        if prev_stage is None or key > (prev_stage[0], prev_stage[1]):
            highest_stage[cid_int] = (key[0], key[1], stage_name)

    # 5. 有效合同聚合
    contract_agg: dict[int, tuple[int, Decimal, date | None, Decimal]] = {}
    contract_rows = db.execute(
        select(
            Contract.customer_id,
            func.count(Contract.id),
            func.coalesce(func.sum(Contract.total_amount), 0),
            func.max(Contract.signing_date),
            func.coalesce(func.sum(Contract.total_paid_amount), 0),
        )
        .where(
            Contract.team_id == team_id,
            Contract.customer_id.in_(batch),
            valid_contract_clause(),
        )
        .group_by(Contract.customer_id)
    ).all()
    for cid, cnt, total_amt, last_signed, total_paid in contract_rows:
        contract_agg[int(cid)] = (
            int(cnt or 0),
            _to_decimal(total_amt),
            last_signed,
            _to_decimal(total_paid),
        )

    # 6. 逾期回款金额: OVERDUE 计划的 (planned_amount - 已审批通过实收) 之和
    approved_paid_subq = (
        select(
            PaymentRecord.payment_plan_id.label("plan_id"),
            func.coalesce(func.sum(PaymentRecord.actual_amount), 0).label("paid"),
        )
        .where(
            PaymentRecord.team_id == team_id,
            PaymentRecord.approval_phase == APPROVED_PHASE,
        )
        .group_by(PaymentRecord.payment_plan_id)
        .subquery()
    )
    overdue_agg: dict[int, Decimal] = {}
    overdue_rows = db.execute(
        select(
            Contract.customer_id,
            func.coalesce(
                func.sum(PaymentPlan.planned_amount - func.coalesce(approved_paid_subq.c.paid, 0)),
                0,
            ),
        )
        .select_from(PaymentPlan)
        .join(Contract, Contract.id == PaymentPlan.contract_id)
        .outerjoin(approved_paid_subq, approved_paid_subq.c.plan_id == PaymentPlan.id)
        .where(
            Contract.team_id == team_id,
            Contract.customer_id.in_(batch),
            valid_contract_clause(),
            PaymentPlan.team_id == team_id,
            PaymentPlan.status == PaymentPlanStatus.OVERDUE,
        )
        .group_by(Contract.customer_id)
    ).all()
    for cid, overdue_amt in overdue_rows:
        overdue_agg[int(cid)] = _to_decimal(overdue_amt)

    # 7. 联系人与决策人
    contact_agg: dict[int, tuple[int, bool]] = {}
    contact_rows = db.execute(
        select(
            Contact.customer_id,
            func.count(Contact.id),
            func.sum(case((Contact.is_decision_maker == 1, 1), else_=0)),
        )
        .where(
            Contact.team_id == team_id,
            Contact.customer_id.in_(batch),
        )
        .group_by(Contact.customer_id)
    ).all()
    for cid, cnt, dm_cnt in contact_rows:
        contact_agg[int(cid)] = (int(cnt or 0), int(dm_cnt or 0) > 0)

    # 组装结果
    result: dict[int, CustomerAnalysisRollup] = {}
    for cid in batch:
        last_occ, cnt_30d, avg_score = activity_agg.get(cid, (None, 0, None))
        days_since = (today - last_occ.date()).days if last_occ is not None else None
        latest = latest_activity.get(cid)
        last_kind = latest[1] if latest is not None else None
        last_summary = latest[2] if latest is not None else None
        latest_next_follow = latest[3] if latest is not None else None

        candidates = [dt for dt in (min_open_task_due.get(cid), latest_next_follow) if dt is not None]
        nearest_followup = min(candidates) if candidates else None
        has_overdue = YES if (nearest_followup is not None and nearest_followup < now) else NO

        lic_expiry, lic_perm = license_info.get(cid, (None, False))
        days_until_lic = days_until_license_expiry(lic_expiry, lic_perm, today)

        open_cnt, open_amt, won_cnt, lost_cnt = opp_agg.get(cid, (0, ZERO, 0, 0))
        top_stage = highest_stage[cid][2] if cid in highest_stage else None

        c_cnt, c_total, c_last_signed, c_paid = contract_agg.get(cid, (0, ZERO, None, ZERO))
        pending = c_total - c_paid
        overdue = overdue_agg.get(cid, ZERO)
        health = classify_payment_health(c_cnt, pending, overdue)

        ct_cnt, has_dm = contact_agg.get(cid, (0, False))

        result[cid] = CustomerAnalysisRollup(
            last_touchpoint_at=last_occ,
            days_since_last_touchpoint=days_since,
            last_touchpoint_kind=last_kind,
            touchpoint_count_30d=cnt_30d,
            last_touchpoint_summary=last_summary,
            avg_activity_score_30d=avg_score,
            has_overdue_followup=has_overdue,
            days_until_license_expiry=days_until_lic,
            deployment_count=deployments.get(cid, 0),
            open_opportunity_count=open_cnt,
            open_opportunity_amount=open_amt,
            highest_opportunity_stage=top_stage,
            won_opportunity_count=won_cnt,
            lost_opportunity_count=lost_cnt,
            total_contract_amount=c_total,
            contract_count=c_cnt,
            last_contract_signed_date=c_last_signed,
            total_paid_amount=c_paid,
            pending_payment_amount=pending,
            overdue_payment_amount=overdue,
            payment_health_status=health,
            contact_count=ct_cnt,
            has_decision_maker=YES if has_dm else NO,
            nearest_followup_at=nearest_followup,
        )
    return result


def load_customer_analysis_rollups(
    db: Session,
    team_id: int,
    customer_ids: Sequence[int],
    now: datetime | None = None,
    *,
    license_info: Mapping[int, tuple[date | None, bool]] | None = None,
) -> dict[int, CustomerAnalysisRollup]:
    """批量加载客户多维分析聚合数据, 每批最多 500 个客户."""
    unique_ids = list(dict.fromkeys(int(cid) for cid in customer_ids))
    if not unique_ids:
        return {}

    current_now = now or business_now()
    resolved_license: dict[int, tuple[date | None, bool]] = (
        dict(license_info) if license_info is not None else {}
    )
    if license_info is None:
        for i in range(0, len(unique_ids), BATCH_SIZE):
            batch = unique_ids[i : i + BATCH_SIZE]
            rows = db.execute(
                select(Customer.id, Customer.license_expiry_date, Customer.license_is_permanent).where(
                    Customer.team_id == team_id,
                    Customer.id.in_(batch),
                )
            ).all()
            for cid, expiry, is_perm in rows:
                resolved_license[int(cid)] = (expiry, bool(is_perm))

    result: dict[int, CustomerAnalysisRollup] = {}
    for i in range(0, len(unique_ids), BATCH_SIZE):
        batch = unique_ids[i : i + BATCH_SIZE]
        result.update(_load_batch(db, team_id, batch, current_now, resolved_license))
    return result
