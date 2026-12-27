"""Daily record-level historical snapshot capture, query, and drilldown service (CRM-314).

Strict invariants:
1. Covers the 7 stateful CRM objects (Q3=A): ``opportunity``, ``business_journey``,
   ``lead``, ``customer``, ``contract``, ``payment_plan``, ``invoice``.
2. NEVER backfills or fabricates snapshots for dates before feature launch.
3. Multi-tenant isolation (``team_id``) and viewer RBAC (``own`` vs ``all``) are
   enforced identically on historical snapshot reads and drilldowns.
4. Once captured for a closed period, subsequent live mutations never alter
   closed period numbers; the in-progress ``当前`` bucket always reflects live data.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import func, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import IntegrityError

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerProduct
from app.models.dashboard import (
    DashboardDailySnapshot,
    DashboardSnapshotRun,
    DashboardSnapshotRunStatus,
)
from app.models.deal_journey import CustomerDealJourney
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead, LeadProduct, LeadStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan
from app.models.team import Team
from app.schemas.dashboard import (
    CURRENT_USER_SENTINEL,
    DashboardDrilldownColumn,
    DashboardDrilldownKpiCell,
    DashboardDrilldownRequest,
    DashboardDrilldownResponse,
    DashboardDrilldownRow,
    DashboardFilterCondition,
    DashboardGlobalFilters,
    DashboardHeaderBadge,
    DashboardObjectKey,
    DashboardQueryResponse,
    DashboardSeries,
    DashboardSeriesPoint,
    DashboardSummaryTableColumn,
    DashboardSummaryTableRow,
    DashboardTimeGrain,
    DashboardValueFormat,
    DashboardWidgetConfig,
)
from app.services.agent.bi.compiler import _iter_time_buckets
from app.services.agent.bi.executor import DEFAULT_QUERY_BUDGET_MS, run_readonly_statement
from app.services.agent.bi.scope_guard import resolve_scope
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.tools.base import AgentToolContext
from app.services.deal_journey_stage import (
    BOARD_STAGE_LABELS,
    BusinessJourneyContractSummary,
    BusinessJourneyInvoiceSummary,
    BusinessJourneyPaymentSummary,
    infer_active_opportunity_stage,
    infer_board_stage,
    load_invoice_summaries,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.engine import Connection
    from sqlalchemy.orm import Session

    from app.services.dashboard.query_engine import DashboardQueryEngine

logger = logging.getLogger(__name__)

SNAPSHOT_SUPPORTED_OBJECTS: tuple[DashboardObjectKey, ...] = (
    "opportunity",
    "business_journey",
    "lead",
    "customer",
    "contract",
    "payment_plan",
    "invoice",
)

DELETED_SPLIT_KEY = "__deleted__"
DELETED_SPLIT_LABEL = "已删除"

_OPP_STATUS_LABELS: dict[str, str] = {"0": "跟进中", "1": "已赢单", "2": "已输单"}
_CUST_STATUS_LABELS: dict[str, str] = {"0": "跟进中", "1": "已赢单", "2": "已输单", "3": "已失效"}
_LEAD_STATUS_LABELS: dict[str, str] = {
    "NEW": "新建",
    "FOLLOWING": "跟进中",
    "CONVERTED": "已转化",
    "INVALID": "无效",
}
_CONTRACT_STATUS_LABELS: dict[str, str] = {
    "DRAFT": "草稿",
    "PENDING_REVIEW": "审批中",
    "SIGNED": "已签署",
    "EFFECTIVE": "已签署",
    "EXPIRED": "已到期",
    "TERMINATED": "已终止",
    "REVOKED": "已撤销",
}
_PLAN_STATUS_LABELS: dict[str, str] = {
    "PENDING": "待登记",
    "PARTIAL": "部分回款",
    "COMPLETED": "已登记",
    "OVERDUE": "已逾期",
    "INVALIDATED": "已作废",
}
_INVOICE_STATUS_LABELS: dict[str, str] = {
    "DRAFT": "草稿",
    "PENDING_REVIEW": "待审批",
    "APPROVED": "已批准",
    "REJECTED": "已驳回",
    "ISSUED": "已开票",
}
_JOURNEY_STATUS_LABELS: dict[str, str] = {
    "ACTIVE": "进行中",
    "WON": "已赢单",
    "COMPLETED": "已完成",
    "LOST": "已输单",
    "ARCHIVED": "已归档",
}


def _to_decimal(val: object) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def _opp_stage_pair(opp: Opportunity) -> tuple[str, str]:
    if opp.status == OpportunityStatus.WON.value:
        return "won", "已赢单"
    if opp.status == OpportunityStatus.LOST.value:
        return "lost", "已输单"
    stage_key = infer_active_opportunity_stage(opp)
    return stage_key, BOARD_STAGE_LABELS.get(stage_key, "初期交流")


def _build_snapshot_rows(
    db: Session,
    *,
    team_id: int,
    object_key: DashboardObjectKey,
    snapshot_date: date,
    captured_at: datetime,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    if object_key == "opportunity":
        opps = db.query(Opportunity).filter(Opportunity.team_id == team_id).all()
        for opp in opps:
            st_key = str(opp.status)
            stage_key, stage_label = _opp_stage_pair(opp)
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(opp.id),
                    "record_public_id": opp.public_id,
                    "record_name": opp.opportunity_name or f"商机 #{opp.id}",
                    "customer_id": opp.customer_id,
                    "owner_id": str(opp.owner_id) if opp.owner_id is not None else None,
                    "product_id": opp.product_id,
                    "status_key": st_key,
                    "status_label": _OPP_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": stage_key,
                    "stage_label": stage_label,
                    "primary_amount": _to_decimal(opp.total_amount),
                    "secondary_amount": _to_decimal(opp.actual_amount),
                    "attributes_json": {
                        "purchase_type": opp.purchase_type,
                        "license_type": opp.license_type,
                        "approval_phase": opp.approval_phase,
                        "current_stage_name": opp.current_stage_name,
                        "procurement_method_id": opp.procurement_method_id,
                        "win_probability": opp.current_win_probability
                        if opp.current_win_probability is not None
                        else opp.win_probability,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "business_journey":
        journeys = db.query(CustomerDealJourney).filter(CustomerDealJourney.team_id == team_id).all()
        if not journeys:
            return rows
        journey_ids = [int(j.id) for j in journeys]
        opp_ids = [int(j.primary_opportunity_id) for j in journeys if j.primary_opportunity_id]
        cust_ids = [int(j.customer_id) for j in journeys if j.customer_id]
        opps_by_id: dict[int, Opportunity] = (
            {
                int(o.id): o
                for o in db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
                .all()
            }
            if opp_ids
            else {}
        )
        cust_owners: dict[int, str | None] = (
            {
                int(c_id): str(own) if own is not None else None
                for c_id, own in db.query(Customer.id, Customer.owner_id)
                .filter(Customer.team_id == team_id, Customer.id.in_(cust_ids))
                .all()
            }
            if cust_ids
            else {}
        )
        contract_rows = (
            db.query(
                Contract.deal_journey_id,
                func.count(Contract.id),
                func.coalesce(func.sum(Contract.total_amount), 0),
            )
            .filter(
                Contract.team_id == team_id,
                Contract.deleted_at.is_(None),
                Contract.deal_journey_id.in_(journey_ids),
            )
            .group_by(Contract.deal_journey_id)
            .all()
        )
        contract_map: dict[int, tuple[int, Decimal]] = {
            int(jid): (int(cnt or 0), Decimal(str(amt or 0)))
            for jid, cnt, amt in contract_rows
            if jid is not None
        }
        plan_rows = (
            db.query(
                Contract.deal_journey_id,
                func.count(PaymentPlan.id),
                func.coalesce(func.sum(PaymentPlan.planned_amount), 0),
            )
            .join(Contract, PaymentPlan.contract_id == Contract.id)
            .filter(
                PaymentPlan.team_id == team_id,
                Contract.team_id == team_id,
                Contract.deleted_at.is_(None),
                Contract.deal_journey_id.in_(journey_ids),
            )
            .group_by(Contract.deal_journey_id)
            .all()
        )
        plan_map: dict[int, tuple[int, Decimal]] = {
            int(jid): (int(cnt or 0), Decimal(str(amt or 0)))
            for jid, cnt, amt in plan_rows
            if jid is not None
        }
        inv_map = load_invoice_summaries(db, team_id, journey_ids)

        for j in journeys:
            jid = int(j.id)
            linked_opp = opps_by_id.get(int(j.primary_opportunity_id)) if j.primary_opportunity_id else None
            c_cnt, c_amt = contract_map.get(jid, (0, Decimal(0)))
            p_cnt, p_amt = plan_map.get(jid, (0, Decimal(0)))
            inv_sum = inv_map.get(
                jid,
                BusinessJourneyInvoiceSummary(
                    application_count=0, issued_count=0, applied_amount=0.0, issued_amount=0.0
                ),
            )
            stage_key = infer_board_stage(
                j,
                linked_opp,
                BusinessJourneyContractSummary(count=c_cnt, signed_count=c_cnt, amount=float(c_amt)),
                BusinessJourneyPaymentSummary(
                    plan_count=p_cnt,
                    record_count=0,
                    planned_amount=float(p_amt),
                    paid_amount=0.0,
                    remaining_amount=float(p_amt),
                ),
                inv_sum,
            )
            st_key = str(j.status)
            owner = (
                str(linked_opp.owner_id)
                if linked_opp is not None and linked_opp.owner_id is not None
                else cust_owners.get(int(j.customer_id))
                if j.customer_id
                else None
            )
            primary_amt = (
                _to_decimal(linked_opp.total_amount)
                if linked_opp is not None
                else (c_amt if c_cnt > 0 else None)
            )
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": jid,
                    "record_public_id": j.public_id,
                    "record_name": j.name or f"业务旅程 #{jid}",
                    "customer_id": j.customer_id,
                    "owner_id": owner,
                    "product_id": linked_opp.product_id if linked_opp is not None else None,
                    "status_key": st_key,
                    "status_label": _JOURNEY_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": stage_key,
                    "stage_label": BOARD_STAGE_LABELS.get(stage_key, stage_key),
                    "primary_amount": primary_amt,
                    "secondary_amount": c_amt if c_cnt > 0 else None,
                    "attributes_json": {},
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "lead":
        leads = db.query(Lead).filter(Lead.team_id == team_id).all()
        prod_links = (
            db.query(LeadProduct.lead_id, LeadProduct.product_id)
            .filter(LeadProduct.team_id == team_id)
            .all()
        )
        lead_prods: dict[int, list[int]] = {}
        for lid, pid in prod_links:
            lead_prods.setdefault(int(lid), []).append(int(pid))
        for lead in leads:
            st_name = lead.status.name if isinstance(lead.status, LeadStatus) else str(lead.status)
            pids = lead_prods.get(int(lead.id), [])
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(lead.id),
                    "record_public_id": lead.public_id,
                    "record_name": lead.lead_name or f"线索 #{lead.id}",
                    "customer_id": None,
                    "owner_id": str(lead.owner_id) if lead.owner_id is not None else None,
                    "product_id": pids[0] if pids else None,
                    "status_key": st_name,
                    "status_label": _LEAD_STATUS_LABELS.get(st_name, st_name),
                    "stage_key": st_name,
                    "stage_label": _LEAD_STATUS_LABELS.get(st_name, st_name),
                    "primary_amount": None,
                    "secondary_amount": None,
                    "attributes_json": {
                        "source": lead.source,
                        "city": lead.city,
                        "company_scale": lead.company_scale,
                        "product_ids": pids,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "customer":
        customers = db.query(Customer).filter(Customer.team_id == team_id).all()
        c_links = (
            db.query(CustomerProduct.customer_id, CustomerProduct.product_id)
            .filter(CustomerProduct.team_id == team_id)
            .all()
        )
        cust_prods: dict[int, list[int]] = {}
        for cid, pid in c_links:
            cust_prods.setdefault(int(cid), []).append(int(pid))
        for cust in customers:
            st_key = str(cust.status)
            pids = cust_prods.get(int(cust.id), [])
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(cust.id),
                    "record_public_id": cust.public_id,
                    "record_name": cust.account_name or f"客户 #{cust.id}",
                    "customer_id": int(cust.id),
                    "owner_id": str(cust.owner_id) if cust.owner_id is not None else None,
                    "product_id": pids[0] if pids else None,
                    "status_key": st_key,
                    "status_label": _CUST_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": st_key,
                    "stage_label": _CUST_STATUS_LABELS.get(st_key, st_key),
                    "primary_amount": None,
                    "secondary_amount": None,
                    "attributes_json": {
                        "industry": cust.industry,
                        "city": cust.city,
                        "product_ids": pids,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "contract":
        contracts = (
            db.query(Contract)
            .filter(Contract.team_id == team_id, Contract.deleted_at.is_(None))
            .all()
        )
        opp_prods: dict[int, int | None] = {
            int(oid): pid
            for oid, pid in db.query(Opportunity.id, Opportunity.product_id)
            .filter(Opportunity.team_id == team_id)
            .all()
        }
        for c in contracts:
            st_key = str(c.status)
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(c.id),
                    "record_public_id": str(c.id),
                    "record_name": c.contract_name or f"合同 #{c.id}",
                    "customer_id": c.customer_id,
                    "owner_id": str(c.owner_id) if c.owner_id is not None else None,
                    "product_id": opp_prods.get(int(c.opportunity_id)) if c.opportunity_id else None,
                    "status_key": st_key,
                    "status_label": _CONTRACT_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": st_key,
                    "stage_label": _CONTRACT_STATUS_LABELS.get(st_key, st_key),
                    "primary_amount": _to_decimal(c.total_amount),
                    "secondary_amount": None,
                    "attributes_json": {
                        "payment_status": c.payment_status,
                        "license_type": c.license_type,
                        "approval_phase": c.approval_phase,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "payment_plan":
        plans = (
            db.query(PaymentPlan, Contract.owner_id, Contract.customer_id, Opportunity.product_id)
            .outerjoin(
                Contract,
                (PaymentPlan.contract_id == Contract.id)
                & (Contract.team_id == team_id)
                & (Contract.deleted_at.is_(None)),
            )
            .outerjoin(
                Opportunity,
                (Contract.opportunity_id == Opportunity.id) & (Opportunity.team_id == team_id),
            )
            .filter(PaymentPlan.team_id == team_id)
            .all()
        )
        for plan, c_owner, c_cust, o_prod in plans:
            st_key = str(plan.status)
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(plan.id),
                    "record_public_id": str(plan.id),
                    "record_name": plan.plan_number or plan.stage_name or f"回款计划 #{plan.id}",
                    "customer_id": c_cust,
                    "owner_id": str(c_owner) if c_owner is not None else None,
                    "product_id": o_prod,
                    "status_key": st_key,
                    "status_label": _PLAN_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": st_key,
                    "stage_label": _PLAN_STATUS_LABELS.get(st_key, st_key),
                    "primary_amount": _to_decimal(plan.planned_amount),
                    "secondary_amount": None,
                    "attributes_json": {
                        "due_date": plan.due_date.isoformat() if plan.due_date else None,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    if object_key == "invoice":
        invoices = (
            db.query(InvoiceApplication, Opportunity.product_id)
            .outerjoin(
                Opportunity,
                (InvoiceApplication.opportunity_id == Opportunity.id) & (Opportunity.team_id == team_id),
            )
            .filter(InvoiceApplication.team_id == team_id)
            .all()
        )
        for inv, o_prod in invoices:
            st_key = str(inv.status)
            rows.append(
                {
                    "team_id": team_id,
                    "object_key": object_key,
                    "snapshot_date": snapshot_date,
                    "record_id": int(inv.id),
                    "record_public_id": str(inv.id),
                    "record_name": inv.application_number or inv.invoice_title_text or f"发票申请 #{inv.id}",
                    "customer_id": inv.customer_id,
                    "owner_id": str(inv.applicant_id) if inv.applicant_id is not None else None,
                    "product_id": o_prod,
                    "status_key": st_key,
                    "status_label": _INVOICE_STATUS_LABELS.get(st_key, st_key),
                    "stage_key": st_key,
                    "stage_label": _INVOICE_STATUS_LABELS.get(st_key, st_key),
                    "primary_amount": _to_decimal(inv.invoice_amount),
                    "secondary_amount": None,
                    "attributes_json": {
                        "invoice_type": inv.invoice_type,
                        "approval_phase": inv.approval_phase,
                    },
                    "captured_at": captured_at,
                }
            )
        return rows

    return rows


def capture_team_object_snapshot(
    db: Session,
    *,
    team_id: int,
    object_key: DashboardObjectKey,
    snapshot_date: date,
    force: bool = False,
) -> int:
    """Idempotently capture one team's record-level daily snapshot for one object."""
    if object_key not in SNAPSHOT_SUPPORTED_OBJECTS:
        return 0

    existing_run = (
        db.query(DashboardSnapshotRun)
        .filter(
            DashboardSnapshotRun.team_id == team_id,
            DashboardSnapshotRun.object_key == object_key,
            DashboardSnapshotRun.snapshot_date == snapshot_date,
        )
        .first()
    )
    if existing_run is not None and existing_run.status == DashboardSnapshotRunStatus.COMPLETED and not force:
        return int(existing_run.record_count)

    now = business_now()
    if existing_run is None:
        run = DashboardSnapshotRun(
            team_id=team_id,
            object_key=object_key,
            snapshot_date=snapshot_date,
            status=DashboardSnapshotRunStatus.RUNNING,
            record_count=0,
            started_at=now,
        )
        db.add(run)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing_run = (
                db.query(DashboardSnapshotRun)
                .filter(
                    DashboardSnapshotRun.team_id == team_id,
                    DashboardSnapshotRun.object_key == object_key,
                    DashboardSnapshotRun.snapshot_date == snapshot_date,
                )
                .first()
            )
            if existing_run is not None and existing_run.status == DashboardSnapshotRunStatus.COMPLETED and not force:
                return int(existing_run.record_count)
            run = existing_run  # type: ignore[assignment]
            if run is None:
                return 0
    else:
        run = existing_run
        run.status = DashboardSnapshotRunStatus.RUNNING
        run.started_at = now
        run.error_message = None
        db.flush()

    try:
        rows = _build_snapshot_rows(
            db,
            team_id=team_id,
            object_key=object_key,
            snapshot_date=snapshot_date,
            captured_at=now,
        )
        db.query(DashboardDailySnapshot).filter(
            DashboardDailySnapshot.team_id == team_id,
            DashboardDailySnapshot.object_key == object_key,
            DashboardDailySnapshot.snapshot_date == snapshot_date,
        ).delete(synchronize_session=False)

        if rows:
            db.bulk_insert_mappings(DashboardDailySnapshot, rows)  # type: ignore[arg-type]

        run.status = DashboardSnapshotRunStatus.COMPLETED
        run.record_count = len(rows)
        run.completed_at = business_now()
        run.error_message = None
        db.commit()
        return len(rows)
    except Exception as exc:
        db.rollback()
        logger.exception(
            "每日历史快照留底失败: team_id=%s object_key=%s snapshot_date=%s",
            team_id,
            object_key,
            snapshot_date,
        )
        failed_run = (
            db.query(DashboardSnapshotRun)
            .filter(
                DashboardSnapshotRun.team_id == team_id,
                DashboardSnapshotRun.object_key == object_key,
                DashboardSnapshotRun.snapshot_date == snapshot_date,
            )
            .first()
        )
        if failed_run is None:
            failed_run = DashboardSnapshotRun(
                team_id=team_id,
                object_key=object_key,
                snapshot_date=snapshot_date,
                status=DashboardSnapshotRunStatus.FAILED,
                record_count=0,
                started_at=now,
                error_message=str(exc)[:1000],
            )
            db.add(failed_run)
        else:
            failed_run.status = DashboardSnapshotRunStatus.FAILED
            failed_run.error_message = str(exc)[:1000]
        db.commit()
        return 0


def capture_team_snapshots(
    db: Session,
    *,
    team_id: int,
    snapshot_date: date,
    force: bool = False,
) -> dict[str, int]:
    """Capture all 7 supported objects for one team on ``snapshot_date``."""
    summary: dict[str, int] = {}
    for obj_key in SNAPSHOT_SUPPORTED_OBJECTS:
        summary[obj_key] = capture_team_object_snapshot(
            db,
            team_id=team_id,
            object_key=obj_key,
            snapshot_date=snapshot_date,
            force=force,
        )
    return summary


def capture_all_teams_for_date(
    db: Session,
    *,
    snapshot_date: date,
    force: bool = False,
) -> dict[str, int]:
    """Capture daily snapshots for every team in the database."""
    team_ids = [int(tid) for (tid,) in db.query(Team.id).order_by(Team.id.asc()).all()]
    total_captured = 0
    failed = 0
    for tid in team_ids:
        for obj_key in SNAPSHOT_SUPPORTED_OBJECTS:
            cnt = capture_team_object_snapshot(
                db,
                team_id=tid,
                object_key=obj_key,
                snapshot_date=snapshot_date,
                force=force,
            )
            total_captured += cnt
    return {"teams": len(team_ids), "records": total_captured, "failed": failed}


def catch_up_missed_snapshots(
    db: Session,
    *,
    now: datetime | None = None,
    capture_hour: int = 23,
    capture_minute: int = 55,
) -> dict[str, int]:
    """Startup catch-up strictly on/after existing launch date (NEVER backfills pre-launch)."""
    current = now or business_now()
    today = current.date()
    yesterday = today - timedelta(days=1)
    past_cutoff_today = (current.hour, current.minute) >= (capture_hour, capture_minute)

    team_ids = [int(tid) for (tid,) in db.query(Team.id).order_by(Team.id.asc()).all()]
    caught_up = 0
    for tid in team_ids:
        for obj_key in SNAPSHOT_SUPPORTED_OBJECTS:
            min_date = (
                db.query(func.min(DashboardSnapshotRun.snapshot_date))
                .filter(
                    DashboardSnapshotRun.team_id == tid,
                    DashboardSnapshotRun.object_key == obj_key,
                    DashboardSnapshotRun.status == DashboardSnapshotRunStatus.COMPLETED,
                )
                .scalar()
            )
            # Catch up yesterday ONLY if feature already had a completed snapshot on/before yesterday.
            if min_date is not None and min_date <= yesterday:
                y_done = (
                    db.query(DashboardSnapshotRun.id)
                    .filter(
                        DashboardSnapshotRun.team_id == tid,
                        DashboardSnapshotRun.object_key == obj_key,
                        DashboardSnapshotRun.snapshot_date == yesterday,
                        DashboardSnapshotRun.status == DashboardSnapshotRunStatus.COMPLETED,
                    )
                    .first()
                )
                if y_done is None:
                    capture_team_object_snapshot(
                        db, team_id=tid, object_key=obj_key, snapshot_date=yesterday
                    )
                    caught_up += 1
            if past_cutoff_today:
                t_done = (
                    db.query(DashboardSnapshotRun.id)
                    .filter(
                        DashboardSnapshotRun.team_id == tid,
                        DashboardSnapshotRun.object_key == obj_key,
                        DashboardSnapshotRun.snapshot_date == today,
                        DashboardSnapshotRun.status == DashboardSnapshotRunStatus.COMPLETED,
                    )
                    .first()
                )
                if t_done is None:
                    capture_team_object_snapshot(
                        db, team_id=tid, object_key=obj_key, snapshot_date=today
                    )
                    caught_up += 1
    return {"teams": len(team_ids), "caught_up": caught_up}


# ------------------------------------------------------------------ Read-only Snapshot Query Helpers


def get_snapshot_start_date(
    conn: Connection,
    team_id: int,
    object_key: DashboardObjectKey,
) -> date | None:
    if object_key not in SNAPSHOT_SUPPORTED_OBJECTS:
        return None
    if not sa_inspect(conn).has_table(DashboardSnapshotRun.__tablename__):
        return None
    stmt = select(func.min(DashboardSnapshotRun.snapshot_date)).where(
        DashboardSnapshotRun.team_id == team_id,
        DashboardSnapshotRun.object_key == object_key,
        DashboardSnapshotRun.status == DashboardSnapshotRunStatus.COMPLETED,
    )
    rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    if not rows or rows[0][0] is None:
        return None
    raw = rows[0][0]
    if isinstance(raw, date):
        return raw
    return date.fromisoformat(str(raw)[:10])


def _load_completed_snapshot_dates(
    conn: Connection,
    team_id: int,
    object_key: DashboardObjectKey,
) -> list[date]:
    if not sa_inspect(conn).has_table(DashboardSnapshotRun.__tablename__):
        return []
    stmt = (
        select(DashboardSnapshotRun.snapshot_date)
        .where(
            DashboardSnapshotRun.team_id == team_id,
            DashboardSnapshotRun.object_key == object_key,
            DashboardSnapshotRun.status == DashboardSnapshotRunStatus.COMPLETED,
        )
        .order_by(DashboardSnapshotRun.snapshot_date.asc())
    )
    rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    out: list[date] = []
    for (raw,) in rows:
        if isinstance(raw, date):
            out.append(raw)
        elif raw is not None:
            out.append(date.fromisoformat(str(raw)[:10]))
    return out


def _default_snapshot_window(grain: DashboardTimeGrain, anchor_today: date) -> tuple[date, date]:
    if grain == "week":
        return anchor_today - timedelta(days=83), anchor_today
    if grain == "quarter":
        return anchor_today - timedelta(days=364), anchor_today
    if grain == "year":
        return date(anchor_today.year - 2, 1, 1), anchor_today
    # Default month grain: last 6 calendar months ending anchor_today (matches Figure 1)
    y = anchor_today.year
    m = anchor_today.month - 5
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1), anchor_today


def _resolve_snapshot_window(
    engine: DashboardQueryEngine,
    config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    grain: DashboardTimeGrain,
    business_date_field: str,
    anchor_today: date,
) -> tuple[date, date]:
    win = engine._resolve_active_window(config, global_filters, business_date_field, anchor_today)
    if win is not None:
        return win[0], min(win[1], anchor_today)
    return _default_snapshot_window(grain, anchor_today)


def _strip_time_filters_for_stock(
    config: DashboardWidgetConfig,
    business_date_field: str,
) -> DashboardWidgetConfig:
    """Snapshot stock filters exclude period-axis relative_period conditions on business_date."""
    kept = [
        c
        for c in config.filters.conditions
        if not (c.field == business_date_field and c.operator in ("relative_period", "between"))
    ]
    return config.model_copy(
        update={
            "filters": config.filters.model_copy(update={"conditions": kept}),
        }
    )


def _snapshot_row_matches_condition(
    row: dict[str, Any],
    *,
    object_key: DashboardObjectKey,
    cond: DashboardFilterCondition,
    user_id: int,
    product_map: dict[int, tuple[str, str]],
    ever_entered_ids: dict[int, set[int]],
    cond_index: int,
) -> bool:
    op = cond.operator
    field = cond.field
    val = cond.value
    if val == CURRENT_USER_SENTINEL:
        val = str(user_id)
    elif isinstance(val, list):
        val = [str(user_id) if item == CURRENT_USER_SENTINEL else item for item in val]

    if op == "ever_entered":
        allowed = ever_entered_ids.get(cond_index, set())
        return int(row["record_id"]) in allowed

    if field == "product_id":
        attrs = row.get("attributes_json") or {}
        row_pids: set[int] = set()
        if row.get("product_id") is not None:
            row_pids.add(int(row["product_id"]))
        for extra_pid in attrs.get("product_ids") or []:
            row_pids.add(int(extra_pid))
        if op == "is_null":
            return len(row_pids) == 0
        if op == "is_not_null":
            return len(row_pids) > 0
        raw_vals = val if isinstance(val, list) else ([] if val is None else [val])
        by_pub = {pub: pid for pid, (pub, _) in product_map.items()}
        target_pids: set[int] = set()
        for rv in raw_vals:
            txt = str(rv).strip()
            if txt in by_pub:
                target_pids.add(by_pub[txt])
            elif txt.isdigit():
                target_pids.add(int(txt))
        if op in ("eq", "in"):
            return bool(row_pids & target_pids)
        if op in ("neq", "not_in"):
            return not bool(row_pids & target_pids)
        return True

    attrs = row.get("attributes_json") or {}
    if field == "status":
        cell: Any = row.get("status_key")
    elif field in ("current_stage_name", "stage_name"):
        cell = attrs.get("current_stage_name") or row.get("stage_label")
    elif field == "board_stage":
        cell = row.get("stage_key")
    elif field in ("owner_id", "applicant_id"):
        cell = row.get("owner_id")
    elif field in ("total_amount", "planned_amount", "invoice_amount"):
        cell = row.get("primary_amount")
    elif field == "actual_amount":
        cell = row.get("secondary_amount")
    else:
        cell = attrs.get(field)

    if op == "is_null":
        return cell is None or str(cell) == ""
    if op == "is_not_null":
        return cell is not None and str(cell) != ""

    if object_key == "contract" and field == "status":
        cell_str = ContractStatus.SIGNED if str(cell) == ContractStatus.EFFECTIVE else str(cell)
        if op == "eq":
            target = ContractStatus.SIGNED if str(val) == ContractStatus.EFFECTIVE else str(val)
            return cell_str == target
        if op == "neq":
            target = ContractStatus.SIGNED if str(val) == ContractStatus.EFFECTIVE else str(val)
            return cell_str != target
        if op == "in":
            items = val if isinstance(val, list) else [val]
            norm_items = {ContractStatus.SIGNED if str(i) == ContractStatus.EFFECTIVE else str(i) for i in items}
            return cell_str in norm_items
        if op == "not_in":
            items = val if isinstance(val, list) else [val]
            norm_items = {ContractStatus.SIGNED if str(i) == ContractStatus.EFFECTIVE else str(i) for i in items}
            return cell_str not in norm_items

    if op == "eq":
        return str(cell) == str(val)
    if op == "neq":
        return str(cell) != str(val)
    if op == "in":
        items = val if isinstance(val, list) else [val]
        return str(cell) in {str(i) for i in items}
    if op == "not_in":
        items = val if isinstance(val, list) else [val]
        return str(cell) not in {str(i) for i in items}
    if op == "contains":
        return str(val or "").lower() in str(cell or "").lower()
    if op in ("gt", "gte", "lt", "lte", "between"):
        if cell is None:
            return False
        try:
            num_cell = Decimal(str(cell))
            if op == "between" and isinstance(val, list) and len(val) == 2:
                return Decimal(str(val[0])) <= num_cell <= Decimal(str(val[1]))
            num_val = Decimal(str(val))
            if op == "gt":
                return num_cell > num_val
            if op == "gte":
                return num_cell >= num_val
            if op == "lt":
                return num_cell < num_val
            if op == "lte":
                return num_cell <= num_val
        except Exception:
            return False
    return True


def _row_metric_value(row: dict[str, Any], config: DashboardWidgetConfig) -> Decimal | None:
    if config.metric_op == "count":
        return Decimal(1)
    if config.metric_field == "actual_amount":
        return _to_decimal(row.get("secondary_amount"))
    if config.metric_op == "standard" and config.standard_metric:
        sm = config.standard_metric
        if "count" in sm:
            return Decimal(1)
        return _to_decimal(row.get("primary_amount"))
    return _to_decimal(row.get("primary_amount"))


def _aggregate_snapshot_rows(
    rows: Sequence[dict[str, Any]],
    config: DashboardWidgetConfig,
) -> Decimal | None:
    if config.metric_op == "count":
        return Decimal(len(rows))
    vals = [v for r in rows if (v := _row_metric_value(r, config)) is not None]
    if not vals:
        return Decimal(0) if config.metric_op in ("sum", "standard") else None
    if config.metric_op in ("sum", "standard"):
        return sum(vals, Decimal(0))
    if config.metric_op == "avg":
        return sum(vals, Decimal(0)) / Decimal(len(vals))
    if config.metric_op == "min":
        return min(vals)
    if config.metric_op == "max":
        return max(vals)
    return Decimal(len(rows))


def _load_current_status_map(
    conn: Connection,
    team_id: int,
    object_key: DashboardObjectKey,
    record_ids: Sequence[int],
) -> dict[int, tuple[str, str]]:
    """Map live record_id -> (key, label) for snapshot_split_mode == 'current_status'."""
    if not record_ids:
        return {}
    ids = sorted(set(record_ids))
    out: dict[int, tuple[str, str]] = {}

    if object_key == "opportunity":
        stmt = select(
            Opportunity.id,
            Opportunity.status,
            Opportunity.current_win_probability,
            Opportunity.win_probability,
        ).where(Opportunity.team_id == team_id, Opportunity.id.in_(ids))
        for oid, st, cur_wp, wp in run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            if int(st) == OpportunityStatus.WON.value:
                out[int(oid)] = ("won", "已赢单")
            elif int(st) == OpportunityStatus.LOST.value:
                out[int(oid)] = ("lost", "已输单")
            else:
                eff_wp = cur_wp if cur_wp is not None else wp
                if eff_wp is None or int(eff_wp) < 50:
                    out[int(oid)] = ("early_communication", "初期交流")
                elif int(eff_wp) < 80:
                    out[int(oid)] = ("active_progress", "持续推进")
                else:
                    out[int(oid)] = ("closing_soon", "即将签约")
        return out

    if object_key == "business_journey":
        j_stmt = select(CustomerDealJourney.id, CustomerDealJourney.status).where(
            CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(ids)
        )
        for jid, st_j in run_readonly_statement(conn, j_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = str(st_j)
            out[int(jid)] = (k, _JOURNEY_STATUS_LABELS.get(k, k))
        return out

    if object_key == "lead":
        l_stmt = select(Lead.id, Lead.status).where(Lead.team_id == team_id, Lead.id.in_(ids))
        for lid, st_l in run_readonly_statement(conn, l_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = st_l.name if isinstance(st_l, LeadStatus) else str(st_l)
            out[int(lid)] = (k, _LEAD_STATUS_LABELS.get(k, k))
        return out

    if object_key == "customer":
        cu_stmt = select(Customer.id, Customer.status).where(Customer.team_id == team_id, Customer.id.in_(ids))
        for cid, st_cu in run_readonly_statement(conn, cu_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = str(st_cu)
            out[int(cid)] = (k, _CUST_STATUS_LABELS.get(k, k))
        return out

    if object_key == "contract":
        co_stmt = select(Contract.id, Contract.status).where(
            Contract.team_id == team_id, Contract.deleted_at.is_(None), Contract.id.in_(ids)
        )
        for cid, st_co in run_readonly_statement(conn, co_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = ContractStatus.SIGNED if str(st_co) == ContractStatus.EFFECTIVE else str(st_co)
            out[int(cid)] = (k, _CONTRACT_STATUS_LABELS.get(k, k))
        return out

    if object_key == "payment_plan":
        pp_stmt = select(PaymentPlan.id, PaymentPlan.status).where(
            PaymentPlan.team_id == team_id, PaymentPlan.id.in_(ids)
        )
        for pid, st_pp in run_readonly_statement(conn, pp_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = str(st_pp)
            out[int(pid)] = (k, _PLAN_STATUS_LABELS.get(k, k))
        return out

    if object_key == "invoice":
        inv_stmt = select(InvoiceApplication.id, InvoiceApplication.status).where(
            InvoiceApplication.team_id == team_id, InvoiceApplication.id.in_(ids)
        )
        for iid, st_iv in run_readonly_statement(conn, inv_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            k = str(st_iv)
            out[int(iid)] = (k, _INVOICE_STATUS_LABELS.get(k, k))
        return out
    return out


def _fetch_filtered_snapshot_rows_for_date(
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    scope_mode: Literal["own", "all"],
    object_key: DashboardObjectKey,
    snapshot_date: date,
    stock_config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    product_map: dict[int, tuple[str, str]],
    ever_entered_ids: dict[int, set[int]],
) -> list[dict[str, Any]]:
    stmt = select(
        DashboardDailySnapshot.record_id,
        DashboardDailySnapshot.record_public_id,
        DashboardDailySnapshot.record_name,
        DashboardDailySnapshot.customer_id,
        DashboardDailySnapshot.owner_id,
        DashboardDailySnapshot.product_id,
        DashboardDailySnapshot.status_key,
        DashboardDailySnapshot.status_label,
        DashboardDailySnapshot.stage_key,
        DashboardDailySnapshot.stage_label,
        DashboardDailySnapshot.primary_amount,
        DashboardDailySnapshot.secondary_amount,
        DashboardDailySnapshot.attributes_json,
    ).where(
        DashboardDailySnapshot.team_id == team_id,
        DashboardDailySnapshot.object_key == object_key,
        DashboardDailySnapshot.snapshot_date == snapshot_date,
    )
    if scope_mode == "own":
        stmt = stmt.where(DashboardDailySnapshot.owner_id == str(user_id))

    if global_filters.owner_ids:
        resolved_owners = [
            str(user_id) if oid == CURRENT_USER_SENTINEL else str(oid)
            for oid in global_filters.owner_ids
            if str(oid).strip()
        ]
        if resolved_owners:
            stmt = stmt.where(DashboardDailySnapshot.owner_id.in_(resolved_owners))

    raw_rows = run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
    by_pub = {pub: pid for pid, (pub, _) in product_map.items()}
    global_prod_ids: set[int] = set()
    for raw_pid in global_filters.product_ids:
        txt = str(raw_pid).strip()
        if txt in by_pub:
            global_prod_ids.add(by_pub[txt])
        elif txt.isdigit():
            global_prod_ids.add(int(txt))

    matched: list[dict[str, Any]] = []
    for r in raw_rows:
        row: dict[str, Any] = {
            "record_id": int(r[0]),
            "record_public_id": r[1],
            "record_name": r[2],
            "customer_id": int(r[3]) if r[3] is not None else None,
            "owner_id": str(r[4]) if r[4] is not None else None,
            "product_id": int(r[5]) if r[5] is not None else None,
            "status_key": r[6],
            "status_label": r[7],
            "stage_key": r[8],
            "stage_label": r[9],
            "primary_amount": _to_decimal(r[10]),
            "secondary_amount": _to_decimal(r[11]),
            "attributes_json": r[12] if isinstance(r[12], dict) else {},
        }
        if global_filters.product_ids:
            row_pids: set[int] = set()
            if row["product_id"] is not None:
                row_pids.add(row["product_id"])
            for ep in row["attributes_json"].get("product_ids") or []:
                row_pids.add(int(ep))
            if not (row_pids & global_prod_ids):
                continue

        if stock_config.filters.conditions:
            results = [
                _snapshot_row_matches_condition(
                    row,
                    object_key=object_key,
                    cond=cond,
                    user_id=user_id,
                    product_map=product_map,
                    ever_entered_ids=ever_entered_ids,
                    cond_index=idx,
                )
                for idx, cond in enumerate(stock_config.filters.conditions)
            ]
            ok = any(results) if stock_config.filters.logic == "or" else all(results)
            if not ok:
                continue
        matched.append(row)
    return matched


def _row_split_key_label(
    row: dict[str, Any],
    *,
    object_key: DashboardObjectKey,
    split_mode: Literal["none", "historical_status", "current_status"],
    current_status_map: dict[int, tuple[str, str]],
) -> tuple[str, str]:
    if split_mode == "none":
        return "__single__", "__single__"
    if split_mode == "historical_status":
        if object_key in ("opportunity", "business_journey"):
            k = str(row.get("stage_key") or row.get("status_key") or "__empty__")
            lbl = str(row.get("stage_label") or row.get("status_label") or "未填写")
            return k, lbl
        k = str(row.get("status_key") or "__empty__")
        if object_key == "contract" and k == ContractStatus.EFFECTIVE:
            k = ContractStatus.SIGNED
        lbl = str(row.get("status_label") or "未填写")
        return k, lbl
    # current_status
    live_pair = current_status_map.get(int(row["record_id"]))
    if live_pair is None:
        return DELETED_SPLIT_KEY, DELETED_SPLIT_LABEL
    return live_pair


def _live_current_rows_as_snapshot_dicts(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    stock_config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> list[dict[str, Any]]:
    """Read live current-stock records matching RBAC + non-time filters into snapshot-row shape."""
    theme = DATA_SEMANTIC_REGISTRY.get(stock_config.object_key)
    assert theme is not None
    stock_global = global_filters.model_copy(update={"date_preset": None, "start_date": None, "end_date": None})
    env = engine._build_env(
        db=db,
        team_id=team_id,
        user_id=user_id,
        permission_codes=permission_codes,
        theme=theme,
        config=stock_config,
        global_filters=stock_global,
        product_map=product_map,
        override_time_window=None,
        anchor_today=anchor_today,
    )
    obj = stock_config.object_key
    out: list[dict[str, Any]] = []

    if obj == "opportunity":
        stmt = (
            select(
                Opportunity.id,
                Opportunity.public_id,
                Opportunity.opportunity_name,
                Opportunity.customer_id,
                Opportunity.owner_id,
                Opportunity.product_id,
                Opportunity.status,
                Opportunity.current_win_probability,
                Opportunity.win_probability,
                Opportunity.total_amount,
                Opportunity.actual_amount,
                Opportunity.current_stage_name,
            )
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        for r in run_readonly_statement(conn, stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            st = int(r[6])
            if st == OpportunityStatus.WON.value:
                sk, sl = "won", "已赢单"
            elif st == OpportunityStatus.LOST.value:
                sk, sl = "lost", "已输单"
            else:
                wp = r[7] if r[7] is not None else r[8]
                if wp is None or int(wp) < 50:
                    sk, sl = "early_communication", "初期交流"
                elif int(wp) < 80:
                    sk, sl = "active_progress", "持续推进"
                else:
                    sk, sl = "closing_soon", "即将签约"
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[1]),
                    "record_name": str(r[2] or ""),
                    "customer_id": int(r[3]) if r[3] is not None else None,
                    "owner_id": str(r[4]) if r[4] is not None else None,
                    "product_id": int(r[5]) if r[5] is not None else None,
                    "status_key": str(st),
                    "status_label": _OPP_STATUS_LABELS.get(str(st), str(st)),
                    "stage_key": sk,
                    "stage_label": sl,
                    "primary_amount": _to_decimal(r[9]),
                    "secondary_amount": _to_decimal(r[10]),
                    "attributes_json": {"current_stage_name": r[11]},
                }
            )
        return out

    if obj == "business_journey":
        j_live_stmt = (
            select(
                CustomerDealJourney.id,
                CustomerDealJourney.public_id,
                CustomerDealJourney.name,
                CustomerDealJourney.customer_id,
                CustomerDealJourney.status,
                CustomerDealJourney.primary_opportunity_id,
            )
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        raw_j = run_readonly_statement(conn, j_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
        opp_ids = [int(r[5]) for r in raw_j if r[5] is not None]
        opp_info: dict[int, tuple[str | None, int | None, Decimal | None]] = {}
        if opp_ids:
            o_stmt = select(
                Opportunity.id, Opportunity.owner_id, Opportunity.product_id, Opportunity.total_amount
            ).where(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
            o_rows = run_readonly_statement(conn, o_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn)
            for oid, own, pid, amt in o_rows:
                opp_info[int(oid)] = (str(own) if own is not None else None, pid, _to_decimal(amt))
        for r in raw_j:
            own, pid, amt = opp_info.get(int(r[5]), (None, None, None)) if r[5] is not None else (None, None, None)
            st_str = str(r[4])
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[1]),
                    "record_name": str(r[2] or ""),
                    "customer_id": int(r[3]) if r[3] is not None else None,
                    "owner_id": own,
                    "product_id": pid,
                    "status_key": st_str,
                    "status_label": _JOURNEY_STATUS_LABELS.get(st_str, st_str),
                    "stage_key": st_str,
                    "stage_label": _JOURNEY_STATUS_LABELS.get(st_str, st_str),
                    "primary_amount": amt,
                    "secondary_amount": None,
                    "attributes_json": {},
                }
            )
        return out

    if obj == "lead":
        l_live_stmt = (
            select(Lead.id, Lead.public_id, Lead.lead_name, Lead.owner_id, Lead.status)
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        for r in run_readonly_statement(conn, l_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            st_lead = r[4].name if isinstance(r[4], LeadStatus) else str(r[4])
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[1]),
                    "record_name": str(r[2] or ""),
                    "customer_id": None,
                    "owner_id": str(r[3]) if r[3] is not None else None,
                    "product_id": None,
                    "status_key": st_lead,
                    "status_label": _LEAD_STATUS_LABELS.get(st_lead, st_lead),
                    "stage_key": st_lead,
                    "stage_label": _LEAD_STATUS_LABELS.get(st_lead, st_lead),
                    "primary_amount": None,
                    "secondary_amount": None,
                    "attributes_json": {},
                }
            )
        return out

    if obj == "customer":
        cu_live_stmt = (
            select(Customer.id, Customer.public_id, Customer.account_name, Customer.owner_id, Customer.status)
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        for r in run_readonly_statement(conn, cu_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            st_cust = str(r[4])
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[1]),
                    "record_name": str(r[2] or ""),
                    "customer_id": int(r[0]),
                    "owner_id": str(r[3]) if r[3] is not None else None,
                    "product_id": None,
                    "status_key": st_cust,
                    "status_label": _CUST_STATUS_LABELS.get(st_cust, st_cust),
                    "stage_key": st_cust,
                    "stage_label": _CUST_STATUS_LABELS.get(st_cust, st_cust),
                    "primary_amount": None,
                    "secondary_amount": None,
                    "attributes_json": {},
                }
            )
        return out

    if obj == "contract":
        co_live_stmt = (
            select(
                Contract.id,
                Contract.contract_name,
                Contract.customer_id,
                Contract.owner_id,
                Contract.status,
                Contract.total_amount,
            )
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        for r in run_readonly_statement(conn, co_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            st_con = ContractStatus.SIGNED if str(r[4]) == ContractStatus.EFFECTIVE else str(r[4])
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[0]),
                    "record_name": str(r[1] or ""),
                    "customer_id": int(r[2]) if r[2] is not None else None,
                    "owner_id": str(r[3]) if r[3] is not None else None,
                    "product_id": None,
                    "status_key": st_con,
                    "status_label": _CONTRACT_STATUS_LABELS.get(st_con, st_con),
                    "stage_key": st_con,
                    "stage_label": _CONTRACT_STATUS_LABELS.get(st_con, st_con),
                    "primary_amount": _to_decimal(r[5]),
                    "secondary_amount": None,
                    "attributes_json": {},
                }
            )
        return out

    if obj == "payment_plan":
        pp_live_stmt = (
            select(
                PaymentPlan.id,
                PaymentPlan.plan_number,
                PaymentPlan.stage_name,
                PaymentPlan.status,
                PaymentPlan.planned_amount,
            )
            .select_from(env.from_clause)
            .where(*env.base_where)
            .limit(20_000)
        )
        for r in run_readonly_statement(conn, pp_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
            st_pp = str(r[3])
            out.append(
                {
                    "record_id": int(r[0]),
                    "record_public_id": str(r[0]),
                    "record_name": str(r[1] or r[2] or f"回款计划 #{r[0]}"),
                    "customer_id": None,
                    "owner_id": None,
                    "product_id": None,
                    "status_key": st_pp,
                    "status_label": _PLAN_STATUS_LABELS.get(st_pp, st_pp),
                    "stage_key": st_pp,
                    "stage_label": _PLAN_STATUS_LABELS.get(st_pp, st_pp),
                    "primary_amount": _to_decimal(r[4]),
                    "secondary_amount": None,
                    "attributes_json": {},
                }
            )
        return out

    # invoice
    inv_live_stmt = (
        select(
            InvoiceApplication.id,
            InvoiceApplication.application_number,
            InvoiceApplication.invoice_title_text,
            InvoiceApplication.customer_id,
            InvoiceApplication.applicant_id,
            InvoiceApplication.status,
            InvoiceApplication.invoice_amount,
        )
        .select_from(env.from_clause)
        .where(*env.base_where)
        .limit(20_000)
    )
    for r in run_readonly_statement(conn, inv_live_stmt, budget_ms=DEFAULT_QUERY_BUDGET_MS, conn=conn):
        st_inv = str(r[5])
        out.append(
            {
                "record_id": int(r[0]),
                "record_public_id": str(r[0]),
                "record_name": str(r[1] or r[2] or f"发票申请 #{r[0]}"),
                "customer_id": int(r[3]) if r[3] is not None else None,
                "owner_id": str(r[4]) if r[4] is not None else None,
                "product_id": None,
                "status_key": st_inv,
                "status_label": _INVOICE_STATUS_LABELS.get(st_inv, st_inv),
                "stage_key": st_inv,
                "stage_label": _INVOICE_STATUS_LABELS.get(st_inv, st_inv),
                "primary_amount": _to_decimal(r[6]),
                "secondary_amount": None,
                "attributes_json": {},
            }
        )
    return out


def execute_historical_snapshot_query(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    config: DashboardWidgetConfig,
    global_filters: DashboardGlobalFilters,
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardQueryResponse:
    from app.services.dashboard.query_engine import (
        _normalize_target_value,
        format_dashboard_value,
    )
    from app.services.dashboard.stage_analytics import resolve_ever_entered_record_ids

    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    value_format: DashboardValueFormat = engine._resolve_value_format(theme, config)
    metric_label = engine._resolve_metric_label(theme, config)
    grain: DashboardTimeGrain = config.time_grain or "month"

    ctx = AgentToolContext(
        user_id=user_id,
        team_id=team_id,
        permission_codes=permission_codes,
        session_id=0,
        authorization="",
        db=db,
    )
    scope = resolve_scope(ctx, theme, [], "accessible")
    scope_mode: Literal["own", "all"] = "all" if theme.has_team(permission_codes) else "own"

    if config.object_key not in SNAPSHOT_SUPPORTED_OBJECTS:
        return DashboardQueryResponse(
            status="empty",
            object_key=config.object_key,
            object_label=theme.label,
            chart_type=config.chart_type,
            analysis_mode="historical_snapshot",
            value_format=value_format,
            metric_label=metric_label,
            time_grain=grain,
            scope_label=scope.effective_scope_label,
            scope_clipped=scope.scope_clipped,
            scope_clip_reason=scope.clip_reason,
            total_records=0,
        )

    business_date_field = theme.business_date or "created_time"
    win_start, win_end = _resolve_snapshot_window(
        engine, config, global_filters, grain, business_date_field, anchor_today
    )
    raw_buckets = _iter_time_buckets(win_start, win_end, grain)

    completed_dates = _load_completed_snapshot_dates(conn, team_id, config.object_key)
    snap_start_date = completed_dates[0] if completed_dates else None

    stock_config = _strip_time_filters_for_stock(config, business_date_field)
    ever_entered_ids: dict[int, set[int]] = {}
    for idx, cond in enumerate(stock_config.filters.conditions):
        if cond.operator == "ever_entered":
            ever_entered_ids[idx] = resolve_ever_entered_record_ids(
                conn,
                team_id=team_id,
                object_key=config.object_key,
                field=cond.field,
                raw_value=cond.value,
            )

    split_mode = config.snapshot_split_mode
    bucket_rows_by_key: dict[str, list[dict[str, Any]]] = {}
    bucket_meta: list[tuple[str, str, bool, bool]] = []  # (key, label, is_pre_snapshot, is_current)
    pre_snapshot_count = 0
    current_bucket_index: int | None = None
    all_record_ids_for_current_split: set[int] = set()

    for bk, blabel in raw_buckets:
        rng = engine._bucket_key_to_date_range(bk, grain)
        if rng is None:
            continue
        b_start, b_end = rng
        is_current = b_start <= anchor_today <= b_end
        if is_current:
            current_bucket_index = len(bucket_meta)
            live_rows = _live_current_rows_as_snapshot_dicts(
                engine,
                db,
                conn,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
                stock_config=stock_config,
                global_filters=global_filters,
                product_map=product_map,
                anchor_today=anchor_today,
            )
            bucket_rows_by_key[bk] = live_rows
            bucket_meta.append((bk, "当前", False, True))
            if split_mode == "current_status":
                all_record_ids_for_current_split.update(int(r["record_id"]) for r in live_rows)
            continue

        if snap_start_date is None or b_end < snap_start_date:
            pre_snapshot_count += 1
            bucket_meta.append((bk, blabel, True, False))
            continue

        in_bucket_dates = [d for d in completed_dates if b_start <= d <= b_end]
        if not in_bucket_dates:
            # No completed snapshot landed in this closed period: do not fabricate.
            bucket_meta.append((bk, blabel, False, False))
            bucket_rows_by_key[bk] = []
            continue

        chosen_date = in_bucket_dates[-1]
        snap_rows = _fetch_filtered_snapshot_rows_for_date(
            conn,
            team_id=team_id,
            user_id=user_id,
            scope_mode=scope_mode,
            object_key=config.object_key,
            snapshot_date=chosen_date,
            stock_config=stock_config,
            global_filters=global_filters,
            product_map=product_map,
            ever_entered_ids=ever_entered_ids,
        )
        bucket_rows_by_key[bk] = snap_rows
        bucket_meta.append((bk, blabel, False, False))
        if split_mode == "current_status":
            all_record_ids_for_current_split.update(int(r["record_id"]) for r in snap_rows)

    current_status_map = (
        _load_current_status_map(conn, team_id, config.object_key, sorted(all_record_ids_for_current_split))
        if split_mode == "current_status"
        else {}
    )

    # Compare previous period (single-series mode)
    prev_by_index: dict[int, Decimal | None] = {}
    if config.compare_previous and split_mode == "none" and snap_start_date is not None:
        prev_start, prev_end = engine._shift_date_window(win_start, win_end)
        prev_buckets = _iter_time_buckets(prev_start, prev_end, grain)
        if len(prev_buckets) > len(bucket_meta):
            prev_buckets = prev_buckets[-len(bucket_meta) :]
        for idx, (pbk, _) in enumerate(prev_buckets):
            prng = engine._bucket_key_to_date_range(pbk, grain)
            if prng is None:
                continue
            pb_start, pb_end = prng
            if pb_end < snap_start_date:
                prev_by_index[idx] = None
                continue
            p_dates = [d for d in completed_dates if pb_start <= d <= pb_end]
            if not p_dates:
                prev_by_index[idx] = None
                continue
            p_rows = _fetch_filtered_snapshot_rows_for_date(
                conn,
                team_id=team_id,
                user_id=user_id,
                scope_mode=scope_mode,
                object_key=config.object_key,
                snapshot_date=p_dates[-1],
                stock_config=stock_config,
                global_filters=global_filters,
                product_map=product_map,
                ever_entered_ids=ever_entered_ids,
            )
            prev_by_index[idx] = _aggregate_snapshot_rows(p_rows, config)

    # Assemble series definitions
    series_labels: dict[str, str] = {}
    series_order: list[str] = []
    if split_mode == "none":
        series_order = ["__single__"]
        series_labels["__single__"] = "本期" if config.compare_previous else metric_label
    else:
        for bk, _, is_pre, _ in bucket_meta:
            if is_pre:
                continue
            for r in bucket_rows_by_key.get(bk, []):
                sk, sl = _row_split_key_label(
                    r,
                    object_key=config.object_key,
                    split_mode=split_mode,
                    current_status_map=current_status_map,
                )
                if sk not in series_labels:
                    series_labels[sk] = sl
                    series_order.append(sk)
        if not series_order:
            series_order = ["__single__"]
            series_labels["__single__"] = metric_label

    target_dec = _normalize_target_value(config.target_value, value_format)
    out_series: list[DashboardSeries] = []
    grand_total = Decimal(0)
    latest_count = 0

    for sk in series_order:
        pts: list[DashboardSeriesPoint] = []
        for idx, (bk, blabel, is_pre, is_curr) in enumerate(bucket_meta):
            if is_pre:
                pts.append(
                    DashboardSeriesPoint(
                        bucket_key=bk,
                        bucket_label=blabel,
                        value=None,
                        display="无历史快照",
                        is_pre_snapshot=True,
                        is_current_period=False,
                    )
                )
                continue

            b_rows = bucket_rows_by_key.get(bk, [])
            if split_mode == "none" or sk == "__single__":
                cell_rows = b_rows
            else:
                cell_rows = [
                    r
                    for r in b_rows
                    if _row_split_key_label(
                        r,
                        object_key=config.object_key,
                        split_mode=split_mode,
                        current_status_map=current_status_map,
                    )[0]
                    == sk
                ]
            val = _aggregate_snapshot_rows(cell_rows, config) if bk in bucket_rows_by_key else None
            if is_curr:
                latest_count += len(cell_rows)
            if val is not None:
                grand_total += val
            prev_v = prev_by_index.get(idx) if split_mode == "none" else None
            t_rate = (
                round(float((val / target_dec) * Decimal(100)), 1)
                if (target_dec is not None and val is not None and split_mode == "none")
                else None
            )
            pts.append(
                DashboardSeriesPoint(
                    bucket_key=bk,
                    bucket_label=blabel,
                    value=float(val) if val is not None else None,
                    display=format_dashboard_value(val, value_format),
                    previous_value=float(prev_v) if prev_v is not None else None,
                    previous_display=format_dashboard_value(prev_v, value_format) if prev_v is not None else None,
                    target_rate=t_rate,
                    is_pre_snapshot=False,
                    is_current_period=is_curr,
                )
            )
        out_series.append(DashboardSeries(key=sk, label=series_labels[sk], points=pts))

    # Summary table
    summary_cols: list[DashboardSummaryTableColumn] = [
        DashboardSummaryTableColumn(key="bucket", label="周期", align="left", kind="dimension")
    ]
    if split_mode != "none" and series_order != ["__single__"]:
        for sk in series_order:
            summary_cols.append(
                DashboardSummaryTableColumn(key=sk, label=series_labels[sk], align="right", kind="series")
            )
        summary_cols.append(DashboardSummaryTableColumn(key="total", label="合计", align="right", kind="total"))
    else:
        summary_cols.append(
            DashboardSummaryTableColumn(key="__single__", label=metric_label, align="right", kind="total")
        )
        if config.compare_previous:
            summary_cols.append(DashboardSummaryTableColumn(key="previous", label="上期", align="right", kind="series"))
    if target_dec is not None:
        summary_cols.append(
            DashboardSummaryTableColumn(key="target_rate", label="目标达成", align="right", kind="target_rate")
        )

    summary_rows: list[DashboardSummaryTableRow] = []
    for idx, (bk, blabel, is_pre, _is_curr) in enumerate(bucket_meta):
        cells: dict[str, str] = {"bucket": blabel}
        num_cells: dict[str, float | None] = {}
        row_total = Decimal(0)
        row_has = False
        for s in out_series:
            pt = s.points[idx]
            cells[s.key] = pt.display
            num_cells[s.key] = pt.value
            if pt.value is not None:
                row_total += Decimal(str(pt.value))
                row_has = True
        if split_mode != "none" and series_order != ["__single__"]:
            cells["total"] = (
                "无历史快照" if is_pre else format_dashboard_value(row_total if row_has else None, value_format)
            )
            num_cells["total"] = float(row_total) if (row_has and not is_pre) else None
        elif config.compare_previous:
            pv = prev_by_index.get(idx)
            cells["previous"] = format_dashboard_value(pv, value_format) if pv is not None else "—"
            num_cells["previous"] = float(pv) if pv is not None else None
        t_rate_row: float | None = None
        t_met: bool | None = None
        if target_dec is not None:
            if row_has and not is_pre:
                t_rate_row = round(float((row_total / target_dec) * Decimal(100)), 1)
                t_met = t_rate_row >= 100.0
                cells["target_rate"] = f"{t_rate_row:.1f}%"
            else:
                cells["target_rate"] = "—"
        summary_rows.append(
            DashboardSummaryTableRow(
                bucket_key=bk,
                bucket_label=blabel,
                cells=cells,
                numeric_cells=num_cells,
                target_rate=t_rate_row,
                target_met=t_met,
            )
        )

    start_anchor = snap_start_date or anchor_today
    header_badge = DashboardHeaderBadge(
        label=f"{start_anchor.strftime('%m-%d')} 起留底",
        tone="neutral",
        dot=False,
    )
    total_records = max(latest_count, sum(len(v) for v in bucket_rows_by_key.values()))
    has_any_data = any(
        pt.value is not None and not pt.is_pre_snapshot
        for s in out_series
        for pt in s.points
    )
    has_filter = bool(config.filters.conditions or global_filters.owner_ids or global_filters.product_ids)
    status: Literal["ok", "empty", "filtered_empty", "permission_denied", "error"] = (
        "ok" if has_any_data else ("filtered_empty" if has_filter else "empty")
    )

    split_label_map = {
        "none": None,
        "historical_status": "按当时历史状态",
        "current_status": "按当前最新状态",
    }
    return DashboardQueryResponse(
        status=status,
        object_key=config.object_key,
        object_label=theme.label,
        chart_type=config.chart_type,
        analysis_mode="historical_snapshot",
        value_format=value_format,
        metric_label=metric_label,
        primary_dimension_label="周期",
        secondary_dimension_label=split_label_map[split_mode],
        time_grain=grain,
        series=out_series,
        bucket_keys=[bk for bk, _, _, _ in bucket_meta],
        bucket_labels=[bl for _, bl, _, _ in bucket_meta],
        summary_columns=summary_cols,
        summary_rows=summary_rows,
        target_value=float(target_dec) if target_dec is not None else None,
        target_display=format_dashboard_value(target_dec, value_format) if target_dec is not None else None,
        scope_label=scope.effective_scope_label,
        scope_clipped=scope.scope_clipped,
        scope_clip_reason=scope.clip_reason,
        header_badge=header_badge,
        snapshot_start_date=snap_start_date.isoformat() if snap_start_date is not None else None,
        pre_snapshot_count=pre_snapshot_count,
        current_bucket_index=current_bucket_index,
        total_records=total_records,
        fingerprint=engine._compute_fingerprint(total_records, grand_total),
    )


def execute_historical_snapshot_drilldown(
    engine: DashboardQueryEngine,
    db: Session,
    conn: Connection,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    req: DashboardDrilldownRequest,
    member_map: dict[str, str],
    product_map: dict[int, tuple[str, str]],
    anchor_today: date,
) -> DashboardDrilldownResponse:
    from app.services.dashboard.query_engine import EMPTY_BUCKET_LABEL, format_dashboard_value
    from app.services.dashboard.stage_analytics import resolve_ever_entered_record_ids

    config = req.config
    theme = DATA_SEMANTIC_REGISTRY.get(config.object_key)
    assert theme is not None
    grain: DashboardTimeGrain = config.time_grain or "month"
    ctx = AgentToolContext(
        user_id=user_id,
        team_id=team_id,
        permission_codes=permission_codes,
        session_id=0,
        authorization="",
        db=db,
    )
    scope = resolve_scope(ctx, theme, [], "accessible")
    scope_mode: Literal["own", "all"] = "all" if theme.has_team(permission_codes) else "own"
    business_date_field = theme.business_date or "created_time"
    stock_config = _strip_time_filters_for_stock(config, business_date_field)

    ever_entered_ids: dict[int, set[int]] = {}
    for idx, cond in enumerate(stock_config.filters.conditions):
        if cond.operator == "ever_entered":
            ever_entered_ids[idx] = resolve_ever_entered_record_ids(
                conn,
                team_id=team_id,
                object_key=config.object_key,
                field=cond.field,
                raw_value=cond.value,
            )

    bkey = req.bucket_key or ""
    rng = engine._bucket_key_to_date_range(bkey, grain) if bkey else None
    is_current = rng is not None and rng[0] <= anchor_today <= rng[1]

    rows: list[dict[str, Any]] = []
    badge_text: str | None = None
    if is_current or not bkey:
        rows = _live_current_rows_as_snapshot_dicts(
            engine,
            db,
            conn,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            stock_config=stock_config,
            global_filters=req.global_filters,
            product_map=product_map,
            anchor_today=anchor_today,
        )
        badge_text = "当前实时存量"
    elif rng is None:
        badge_text = "该周期无历史快照"
        rows = []
    else:
        completed_dates = _load_completed_snapshot_dates(conn, team_id, config.object_key)
        in_bucket = [d for d in completed_dates if rng[0] <= d <= rng[1]]
        if not in_bucket:
            badge_text = "该周期无历史快照"
            rows = []
        else:
            snap_date = in_bucket[-1]
            badge_text = f"快照日 {snap_date.isoformat()}"
            rows = _fetch_filtered_snapshot_rows_for_date(
                conn,
                team_id=team_id,
                user_id=user_id,
                scope_mode=scope_mode,
                object_key=config.object_key,
                snapshot_date=snap_date,
                stock_config=stock_config,
                global_filters=req.global_filters,
                product_map=product_map,
                ever_entered_ids=ever_entered_ids,
            )

    if req.series_key and req.series_key != "__single__" and config.snapshot_split_mode != "none":
        current_status_map = (
            _load_current_status_map(conn, team_id, config.object_key, [int(r["record_id"]) for r in rows])
            if config.snapshot_split_mode == "current_status"
            else {}
        )
        rows = [
            r
            for r in rows
            if _row_split_key_label(
                r,
                object_key=config.object_key,
                split_mode=config.snapshot_split_mode,
                current_status_map=current_status_map,
            )[0]
            == req.series_key
        ]

    rows.sort(key=lambda r: (-(r.get("primary_amount") or Decimal(0)), -int(r["record_id"])))
    total = len(rows)
    page_rows = rows[req.skip : req.skip + req.limit]

    # Customer lookup for subtitles
    cids = sorted({int(r["customer_id"]) for r in page_rows if r.get("customer_id") is not None})
    cust_map: dict[int, tuple[str, str]] = {}
    if cids:
        c_rows = run_readonly_statement(
            conn,
            select(Customer.id, Customer.public_id, Customer.account_name).where(
                Customer.team_id == team_id, Customer.id.in_(cids)
            ),
            budget_ms=DEFAULT_QUERY_BUDGET_MS,
            conn=conn,
        )
        cust_map = {int(cr[0]): (str(cr[1]), str(cr[2])) for cr in c_rows}

    amounts = [r["primary_amount"] for r in rows if r.get("primary_amount") is not None]
    sum_amt = sum(amounts, Decimal(0))
    avg_amt = (sum_amt / Decimal(len(amounts))) if amounts else None
    max_amt = max(amounts) if amounts else None

    summary_cells: list[DashboardDrilldownKpiCell] = [
        DashboardDrilldownKpiCell(key="count", label=f"命中{theme.label}", value=f"{total:,} 条", tone="default"),
    ]
    if amounts or config.object_key in ("opportunity", "contract", "payment_plan", "invoice"):
        summary_cells.extend(
            [
                DashboardDrilldownKpiCell(
                    key="sum", label="当时总额", value=format_dashboard_value(sum_amt, "money"), tone="brand"
                ),
                DashboardDrilldownKpiCell(
                    key="avg", label="单笔均值", value=format_dashboard_value(avg_amt, "money"), tone="default"
                ),
                DashboardDrilldownKpiCell(
                    key="max", label="单笔最高", value=format_dashboard_value(max_amt, "money"), tone="success"
                ),
            ]
        )

    columns = [
        DashboardDrilldownColumn(key="title", label=f"{theme.label} / 客户", width="minmax(200px, 2fr)"),
        DashboardDrilldownColumn(key="product", label="所属产品", width="minmax(90px, 0.9fr)"),
        DashboardDrilldownColumn(key="amount", label="当时金额", width="minmax(100px, 0.9fr)", align="right"),
        DashboardDrilldownColumn(key="stage", label="当时阶段 / 状态", width="minmax(104px, 0.9fr)"),
        DashboardDrilldownColumn(key="owner", label="负责人", width="minmax(76px, 0.75fr)"),
    ]

    items: list[DashboardDrilldownRow] = []
    for r in page_rows:
        cid = r.get("customer_id")
        cust_pub, cust_name = cust_map.get(int(cid), ("", "—")) if cid is not None else ("", "—")
        pid = r.get("product_id")
        prod_name = product_map.get(int(pid), ("", EMPTY_BUCKET_LABEL))[1] if pid is not None else EMPTY_BUCKET_LABEL
        amt = r.get("primary_amount")
        items.append(
            DashboardDrilldownRow(
                row_id=str(r.get("record_public_id") or r["record_id"]),
                entity_type=config.object_key,
                entity_id=str(r.get("record_public_id") or r["record_id"]),
                customer_id=cust_pub or None,
                title=str(r["record_name"]),
                subtitle=cust_name,
                cells={
                    "product": prod_name,
                    "amount": format_dashboard_value(amt, "money") if amt is not None else "—",
                    "stage": str(r.get("stage_label") or r.get("status_label") or EMPTY_BUCKET_LABEL),
                    "owner": member_map.get(str(r.get("owner_id") or ""), "—"),
                },
            )
        )

    label_prefix = req.bucket_label or ("当前" if is_current else bkey)
    title = f"{label_prefix} · {theme.label}历史存量" if label_prefix else f"{theme.label}历史存量明细"
    return DashboardDrilldownResponse(
        title=title,
        badge=badge_text,
        header_badge=DashboardHeaderBadge(label=badge_text, tone="neutral", dot=False) if badge_text else None,
        object_key=config.object_key,
        object_label=theme.label,
        total=total,
        skip=req.skip,
        limit=req.limit,
        sort_label="按当时金额降序",
        summary_cells=summary_cells,
        columns=columns,
        items=items,
        scope_clipped=scope.scope_clipped,
        scope_clip_reason=scope.clip_reason,
    )
