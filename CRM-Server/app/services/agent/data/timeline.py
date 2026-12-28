# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Cross-object timeline for a customer, opportunity or contract (CRM-292).

Sources are merged in Python over light ``(occurred_at, kind, id)`` rows so ordering and truncation stay
deterministic. Finance sources (contracts, payment plans, payment records, invoice events) are clipped
to the caller's permission codes and the clipping is named in the result, never silent.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import and_, exists, false, literal, or_, select

from app.crud.customer_timeline import TIMELINE_JOURNEY_EVENT_TYPES
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourneyEvent, DealJourneyEventType
from app.models.invoice import InvoiceApplication
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.procurement import OpportunityStageSnapshot
from app.models.sales_commitment import FollowUpTask, FollowUpTaskKind, FollowUpTaskStatus
from app.services.agent.bi.scope_guard import (
    can_view_contract_row,
    can_view_customer_row,
    can_view_opportunity_row,
    payment_plan_own_predicate,
    payment_record_own_predicate,
)
from app.services.agent.data.contracts import TimelineEntry, TimelineResult
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import EntityRef, QueryError, QueryErrorCode

if TYPE_CHECKING:
    from pydantic import JsonValue
    from sqlalchemy.orm import InstrumentedAttribute, Session
    from sqlalchemy.sql.elements import ColumnElement

    from app.services.agent.data.contracts import TimelineQuery
    from app.services.agent.tools.base import AgentToolContext

MAX_PER_SOURCE = 200

# One sentence per supported subject; a missing record and a hidden one read the same to the caller.
_SUBJECT_NOT_FOUND: dict[str, str] = {
    "customer": "客户不存在或不在当前权限范围内",
    "opportunity": "商机不存在或不在当前权限范围内",
    "contract": "合同不存在或不在当前权限范围内",
}
_OPPORTUNITY_EVENTS = frozenset(
    {
        DealJourneyEventType.OPPORTUNITY_CREATED,
        DealJourneyEventType.OPPORTUNITY_APPROVED,
        DealJourneyEventType.OPPORTUNITY_WON,
        DealJourneyEventType.OPPORTUNITY_LOST,
    }
)
_INVOICE_JOURNEY_EVENTS = frozenset(
    {
        DealJourneyEventType.INVOICE_APPLIED,
        DealJourneyEventType.INVOICE_ISSUED,
    }
)
_PAYMENT_PLAN_JOURNEY_EVENTS = frozenset(
    {
        DealJourneyEventType.PAYMENT_PLAN_CREATED,
    }
)
_PAYMENT_RECORD_JOURNEY_EVENTS = frozenset(
    {
        DealJourneyEventType.PAYMENT_RECEIVED,
        DealJourneyEventType.PAYMENT_CONFIRMED,
    }
)

_Row = tuple[datetime, str, int, TimelineEntry]


def _reject(code: QueryErrorCode, message: str) -> CRMQueryExecutionError:
    return CRMQueryExecutionError(QueryError(code=code, message=message, retryable=False))


def _s(value: object) -> str:
    """ORM columns are typed as ``Column[...]`` by the stubs; at runtime an instance holds the value."""

    return "" if value is None else str(value)


def _dt(value: object) -> datetime | None:
    """A datetime column value as-is; a date column value at midnight; anything else absent."""

    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    return None


class TimelineEngine:
    """Build one subject's timeline inside the caller's permissions."""

    def run(self, query: TimelineQuery, context: AgentToolContext) -> TimelineResult:
        db = context.db
        team_id = context.team_id
        uid = str(context.user_id)
        codes = context.permission_codes
        since = date.fromisoformat(query.since) if query.since else None
        until = date.fromisoformat(query.until) if query.until else None

        subject = query.subject
        customer_ids, opportunity_ids, contract_ids, clipped = self._resolve_subject(db, team_id, uid, codes, subject)

        since_dt = _dt(since) if since else None
        until_dt = _dt(until) if until else None
        window_start: datetime | None = since_dt
        window_end: datetime | None = until_dt + timedelta(days=1) if until_dt else None

        def in_window(value: object) -> bool:
            moment = _dt(value)
            if moment is None:
                return False
            if window_start is not None and moment < window_start:
                return False
            return not (window_end is not None and moment >= window_end)

        def window_clauses(column: ColumnElement[Any] | InstrumentedAttribute[Any]) -> list[ColumnElement[bool]]:
            clauses: list[ColumnElement[bool]] = [column.is_not(None)]
            if window_start is not None:
                clauses.append(column >= window_start)
            if window_end is not None:
                clauses.append(column < window_end)
            return clauses

        rows: list[_Row] = []
        customers_by_id: dict[int, Customer] = (
            {
                int(customer.id): customer
                for customer in db.query(Customer)
                .filter(Customer.team_id == team_id, Customer.id.in_(customer_ids))
                .all()
            }
            if customer_ids
            else {}
        )

        def customer_ref(customer_id: object) -> dict[str, JsonValue] | None:
            if not isinstance(customer_id, (int, str)) or not str(customer_id).isdigit():
                return None
            customer = customers_by_id.get(int(customer_id))
            return {"customer_public_id": _s(customer.public_id)} if customer is not None else None

        # Activities: every follow-up record and meeting minute of the subject's customers.
        if customer_ids:
            for row in (
                db.query(CustomerActivity)
                .filter(
                    CustomerActivity.team_id == team_id,
                    CustomerActivity.customer_id.in_(customer_ids),
                    *window_clauses(CustomerActivity.occurred_at),
                )
                .order_by(CustomerActivity.occurred_at.desc())
                .limit(MAX_PER_SOURCE)
                .all()
            ):
                occurred = _dt(row.occurred_at)
                title = _s(row.title) or _s(row.summary) or "跟进记录"
                if occurred is None:
                    continue
                rows.append(
                    (
                        occurred,
                        "activity",
                        int(row.id),
                        TimelineEntry(
                            id=f"activity:{row.id}",
                            occurred_at=occurred.isoformat(),
                            kind="activity",
                            title=title[:200],
                            description=(_s(row.brief_summary) or _s(row.summary))[:2000] or None,
                            entity_ref=EntityRef(
                                ref_id=f"eref_customer_activity_{row.id}"[:128],
                                resource="customer_activity",
                                public_id=str(row.id),
                                display_name=title[:200],
                                attributes=customer_ref(row.customer_id),
                            ),
                        ),
                    )
                )
            # Follow-up tasks: open ones sit at their due time; finished ones at the state change.
            for task in (
                db.query(FollowUpTask)
                .filter(
                    FollowUpTask.team_id == team_id,
                    FollowUpTask.customer_id.in_(customer_ids),
                    FollowUpTask.task_kind == FollowUpTaskKind.FOLLOW_UP,
                    or_(
                        *window_clauses(FollowUpTask.due_at),
                        *window_clauses(FollowUpTask.completed_at),
                        *window_clauses(FollowUpTask.cancelled_at),
                    ),
                )
                .order_by(FollowUpTask.created_time.desc())
                .limit(MAX_PER_SOURCE)
                .all()
            ):
                if task.status == FollowUpTaskStatus.COMPLETED and task.completed_at is not None:
                    at, title = _dt(task.completed_at), f"完成跟进任务：{_s(task.title)}"
                elif task.status == FollowUpTaskStatus.CANCELLED and task.cancelled_at is not None:
                    at, title = _dt(task.cancelled_at), f"取消跟进任务：{_s(task.title)}"
                else:
                    at, title = _dt(task.due_at), f"跟进任务到期：{_s(task.title)}"
                if at is None or not in_window(at):
                    continue
                public_id = _s(task.public_id)
                rows.append(
                    (
                        at,
                        "task",
                        int(task.id),
                        TimelineEntry(
                            id=f"task:{public_id}",
                            occurred_at=at.isoformat(),
                            kind="task",
                            title=title[:200],
                            description=_s(task.description)[:2000] if task.description else None,
                            entity_ref=EntityRef(
                                ref_id=f"eref_follow_up_task_{public_id}"[:128],
                                resource="follow_up_task",
                                public_id=public_id,
                                display_name=_s(task.title)[:200],
                                attributes=customer_ref(task.customer_id),
                            ),
                        ),
                    )
                )

        # Stage changes: gated on opportunity:view:*, with SQL-side :own filter before limit and batch Opportunity load.
        has_opp_all = "opportunity:view:all" in codes
        has_opp_own = "opportunity:view:own" in codes
        if has_opp_all or has_opp_own:
            if not has_opp_all:
                clipped.append("无 opportunity:view:all，仅展示本人负责商机的阶段与里程碑")
            if opportunity_ids:
                snaps = (
                    db.query(OpportunityStageSnapshot)
                    .join(Opportunity, Opportunity.id == OpportunityStageSnapshot.opportunity_id)
                    .filter(
                        Opportunity.team_id == team_id,
                        OpportunityStageSnapshot.opportunity_id.in_(opportunity_ids),
                        *window_clauses(OpportunityStageSnapshot.entered_at),
                        *([] if has_opp_all else [Opportunity.owner_id == uid]),
                    )
                    .order_by(OpportunityStageSnapshot.entered_at.desc())
                    .limit(MAX_PER_SOURCE)
                    .all()
                )
                snap_opp_ids = {int(snap.opportunity_id) for snap in snaps}
                opps_by_id: dict[int, Opportunity] = (
                    {
                        int(opp.id): opp
                        for opp in db.query(Opportunity)
                        .filter(Opportunity.team_id == team_id, Opportunity.id.in_(snap_opp_ids))
                        .all()
                    }
                    if snap_opp_ids
                    else {}
                )
                for snap in snaps:
                    occurred = _dt(snap.entered_at)
                    if occurred is None:
                        continue
                    opportunity = opps_by_id.get(int(snap.opportunity_id))
                    public_id = _s(opportunity.public_id) if opportunity else str(snap.opportunity_id)
                    rows.append(
                        (
                            occurred,
                            "stage",
                            int(snap.id),
                            TimelineEntry(
                                id=f"stage:{snap.id}",
                                occurred_at=occurred.isoformat(),
                                kind="stage",
                                title=f"商机阶段：{_s(snap.stage_name)}"[:200],
                                entity_ref=EntityRef(
                                    ref_id=f"eref_opportunity_{public_id}"[:128],
                                    resource="opportunity",
                                    public_id=public_id,
                                    display_name=(
                                        _s(opportunity.opportunity_name) if opportunity else _s(snap.stage_name)
                                    )[:200],
                                    attributes=customer_ref(opportunity.customer_id) if opportunity else None,
                                ),
                            ),
                        )
                    )
        else:
            clipped.append("无 opportunity:view:own，已略去商机阶段与里程碑")

        # Contracts: signing and revocation, with SQL-side :own filter before limit.
        has_contract_all = "contract:view:all" in codes
        has_contract_own = "contract:view:own" in codes
        contracts_by_id: dict[int, Contract] = {}
        if has_contract_all or has_contract_own:
            if not has_contract_all:
                clipped.append("无 contract:view:all，仅展示本人负责合同的签约与作废")
            contract_rows: list[Contract] = (
                db.query(Contract)
                .filter(
                    Contract.team_id == team_id,
                    Contract.deleted_at.is_(None),
                    Contract.id.in_(contract_ids) if contract_ids else false(),
                    *([] if has_contract_all else [Contract.owner_id == uid]),
                )
                .order_by(Contract.created_time.desc())
                .limit(MAX_PER_SOURCE)
                .all()
            )
            contracts_by_id.update({int(contract.id): contract for contract in contract_rows})
            for contract in contract_rows:
                for at, title in (
                    (_dt(contract.signing_date), f"合同签约：{_s(contract.contract_name)}"),
                    (_dt(contract.revoked_at), f"合同作废：{_s(contract.contract_name)}"),
                ):
                    if at is None or not in_window(at):
                        continue
                    rows.append(
                        (
                            at,
                            "contract",
                            int(contract.id),
                            TimelineEntry(
                                id=f"contract:{contract.id}:{at.isoformat()}",
                                occurred_at=at.isoformat(),
                                kind="contract",
                                title=title[:200],
                                description=f"合同金额 {contract.total_amount}",
                                entity_ref=EntityRef(
                                    ref_id=f"eref_contract_{contract.id}"[:128],
                                    resource="contract",
                                    public_id=str(contract.id),
                                    display_name=_s(contract.contract_name)[:200],
                                    attributes=customer_ref(contract.customer_id),
                                ),
                            ),
                        )
                    )
        else:
            clipped.append("无 contract:view:own，已略去合同签约与作废")

        # Payments: plans due and records received, with canonical :own predicates and batch lookups.
        has_pay_all = "payment:view:all" in codes
        has_pay_own = "payment:view:own" in codes
        if has_pay_all or has_pay_own:
            if not has_pay_all:
                clipped.append("无 payment:view:all，仅展示本人权限范围内的回款计划与记录")
            plan_rows: list[PaymentPlan] = (
                db.query(PaymentPlan)
                .join(Contract, Contract.id == PaymentPlan.contract_id)
                .filter(
                    Contract.team_id == team_id,
                    Contract.deleted_at.is_(None),
                    Contract.customer_id.in_(customer_ids) if customer_ids else false(),
                    *window_clauses(PaymentPlan.due_date),
                    # Scope before limit: an own-scope reader must not lose rows to a team-wide cap.
                    *([] if has_pay_all else [payment_plan_own_predicate(uid)]),
                )
                .order_by(PaymentPlan.due_date.desc())
                .limit(MAX_PER_SOURCE)
                .all()
            )
            record_rows: list[PaymentRecord] = (
                db.query(PaymentRecord)
                .join(PaymentPlan, PaymentPlan.id == PaymentRecord.payment_plan_id)
                .join(Contract, Contract.id == PaymentPlan.contract_id)
                .filter(
                    Contract.team_id == team_id,
                    Contract.deleted_at.is_(None),
                    Contract.customer_id.in_(customer_ids) if customer_ids else false(),
                    *window_clauses(PaymentRecord.payment_date),
                    *([] if has_pay_all else [payment_record_own_predicate(uid)]),
                )
                .order_by(PaymentRecord.payment_date.desc())
                .limit(MAX_PER_SOURCE)
                .all()
            )
            plans_by_id: dict[int, PaymentPlan] = {int(plan.id): plan for plan in plan_rows}
            missing_plan_ids = {int(record.payment_plan_id) for record in record_rows} - plans_by_id.keys()
            if missing_plan_ids:
                plans_by_id.update(
                    {
                        int(plan.id): plan
                        for plan in db.query(PaymentPlan)
                        .filter(PaymentPlan.team_id == team_id, PaymentPlan.id.in_(missing_plan_ids))
                        .all()
                    }
                )
            missing_contract_ids = {int(plan.contract_id) for plan in plans_by_id.values()} - contracts_by_id.keys()
            if missing_contract_ids:
                contracts_by_id.update(
                    {
                        int(contract.id): contract
                        for contract in db.query(Contract)
                        .filter(Contract.team_id == team_id, Contract.id.in_(missing_contract_ids))
                        .all()
                    }
                )
            for plan in plan_rows:
                plan_contract = contracts_by_id.get(int(plan.contract_id))
                at = _dt(plan.due_date)
                if at is None or not in_window(at):
                    continue
                rows.append(
                    (
                        at,
                        "payment_plan",
                        int(plan.id),
                        TimelineEntry(
                            id=f"payment_plan:{plan.id}",
                            occurred_at=at.isoformat(),
                            kind="payment_plan",
                            title=f"回款计划到期：{_s(plan.plan_number)}（{_s(plan.status)}）"[:200],
                            description=f"计划回款 {plan.planned_amount}",
                            entity_ref=EntityRef(
                                ref_id=f"eref_payment_plan_{plan.id}"[:128],
                                resource="payment_plan",
                                public_id=str(plan.id),
                                display_name=_s(plan.plan_number)[:200],
                                attributes=customer_ref(plan_contract.customer_id) if plan_contract else None,
                            ),
                        ),
                    )
                )
            for record in record_rows:
                record_plan = plans_by_id.get(int(record.payment_plan_id))
                record_contract = contracts_by_id.get(int(record_plan.contract_id)) if record_plan else None
                at = _dt(record.payment_date)
                if at is None or not in_window(at):
                    continue
                status = "已确认" if record.confirmation_status == "CONFIRMED" else "待确认"
                rows.append(
                    (
                        at,
                        "payment",
                        int(record.id),
                        TimelineEntry(
                            id=f"payment:{record.id}",
                            occurred_at=at.isoformat(),
                            kind="payment",
                            title=f"回款：{_s(record.record_number)} {record.actual_amount}（{status}）"[:200],
                            entity_ref=EntityRef(
                                ref_id=f"eref_payment_{record.id}"[:128],
                                resource="payment",
                                public_id=str(record.id),
                                display_name=_s(record.record_number)[:200],
                                attributes=customer_ref(record_contract.customer_id) if record_contract else None,
                            ),
                        ),
                    )
                )
        else:
            clipped.append("无 payment:view:own，已略去回款计划、回款记录与回款里程碑")

        # Journey events: gated and :own-filtered per module (opportunity / payment / invoice).
        if customer_ids:
            journey_clauses: list[ColumnElement[bool]] = []
            opp_types = _OPPORTUNITY_EVENTS & TIMELINE_JOURNEY_EVENT_TYPES
            if has_opp_all:
                journey_clauses.append(CustomerDealJourneyEvent.event_type.in_(opp_types))
            elif has_opp_own:
                journey_clauses.append(
                    and_(
                        CustomerDealJourneyEvent.event_type.in_(opp_types),
                        exists(
                            select(literal(1)).where(
                                Opportunity.team_id == team_id,
                                Opportunity.id == CustomerDealJourneyEvent.source_id,
                                Opportunity.owner_id == uid,
                            )
                        ),
                    )
                )

            pay_plan_types = _PAYMENT_PLAN_JOURNEY_EVENTS & TIMELINE_JOURNEY_EVENT_TYPES
            pay_rec_types = _PAYMENT_RECORD_JOURNEY_EVENTS & TIMELINE_JOURNEY_EVENT_TYPES
            if has_pay_all:
                journey_clauses.append(CustomerDealJourneyEvent.event_type.in_(pay_plan_types | pay_rec_types))
            elif has_pay_own:
                journey_clauses.append(
                    and_(
                        CustomerDealJourneyEvent.event_type.in_(pay_plan_types),
                        exists(
                            select(literal(1))
                            .select_from(PaymentPlan)
                            .join(Contract, Contract.id == PaymentPlan.contract_id)
                            .where(
                                Contract.team_id == team_id,
                                Contract.deleted_at.is_(None),
                                PaymentPlan.id == CustomerDealJourneyEvent.source_id,
                                payment_plan_own_predicate(uid),
                            )
                        ),
                    )
                )
                journey_clauses.append(
                    and_(
                        CustomerDealJourneyEvent.event_type.in_(pay_rec_types),
                        exists(
                            select(literal(1))
                            .select_from(PaymentRecord)
                            .join(PaymentPlan, PaymentPlan.id == PaymentRecord.payment_plan_id)
                            .join(Contract, Contract.id == PaymentPlan.contract_id)
                            .where(
                                Contract.team_id == team_id,
                                Contract.deleted_at.is_(None),
                                PaymentRecord.id == CustomerDealJourneyEvent.source_id,
                                payment_record_own_predicate(uid),
                            )
                        ),
                    )
                )

            inv_types = _INVOICE_JOURNEY_EVENTS & TIMELINE_JOURNEY_EVENT_TYPES
            has_inv_all = "invoice:view:all" in codes
            has_inv_own = "invoice:view:own" in codes
            if has_inv_all:
                journey_clauses.append(CustomerDealJourneyEvent.event_type.in_(inv_types))
            elif has_inv_own:
                clipped.append("无 invoice:view:all，仅展示本人申请的发票里程碑")
                journey_clauses.append(
                    and_(
                        CustomerDealJourneyEvent.event_type.in_(inv_types),
                        exists(
                            select(literal(1)).where(
                                InvoiceApplication.team_id == team_id,
                                InvoiceApplication.id == CustomerDealJourneyEvent.source_id,
                                InvoiceApplication.applicant_id == uid,
                            )
                        ),
                    )
                )
            else:
                clipped.append("无 invoice:view:own，已略去发票里程碑")

            if journey_clauses:
                for event in (
                    db.query(CustomerDealJourneyEvent)
                    .filter(
                        CustomerDealJourneyEvent.team_id == team_id,
                        CustomerDealJourneyEvent.customer_id.in_(customer_ids),
                        or_(*journey_clauses),
                        *window_clauses(CustomerDealJourneyEvent.event_time),
                    )
                    .order_by(CustomerDealJourneyEvent.event_time.desc())
                    .limit(MAX_PER_SOURCE)
                    .all()
                ):
                    occurred = _dt(event.event_time)
                    if occurred is None:
                        continue
                    rows.append(
                        (
                            occurred,
                            "journey_event",
                            int(event.id),
                            TimelineEntry(
                                id=f"event:{event.id}",
                                occurred_at=occurred.isoformat(),
                                kind="journey_event",
                                title=(_s(event.summary) or _s(event.event_type))[:200],
                                actor=_s(event.actor_id) or None,
                            ),
                        )
                    )
        rows.sort(key=lambda item: (item[0], item[2]), reverse=True)
        truncated = len(rows) > query.limit
        entries = [entry for _, _, _, entry in rows[: query.limit]]
        return TimelineResult(
            query_id=f"qry_{uuid4().hex}",
            subject=subject,
            entries=entries,
            scope_label=self._scope_label(codes, uid, customers_by_id),
            scope_clipped=bool(clipped),
            scope_clip_reason="；".join(dict.fromkeys(clipped))[:500] if clipped else None,
            truncated=truncated,
        )

    # -------------------------------------------------------------- subject

    def _resolve_subject(
        self,
        db: Session,
        team_id: int,
        uid: str,
        codes: frozenset[str],
        subject: EntityRef,
    ) -> tuple[list[int], list[int], list[int], list[str]]:
        clipped: list[str] = []
        if subject.resource == "business_journey":
            # Decision Q5=A (CRM-305): no journey timeline this round; the customer timeline is the alternative.
            raise _reject("QUERY_UNSUPPORTED", "业务旅程暂不支持时间线；可以改看该客户的时间线")
        found = self._visible_subject(db, team_id, uid, codes, subject)
        if found is None:
            if subject.resource not in _SUBJECT_NOT_FOUND:
                raise _reject("QUERY_INVALID", f"时间线只支持客户、商机或合同，不支持 {subject.resource}")
            raise _reject("PERMISSION_DENIED", _SUBJECT_NOT_FOUND[subject.resource])
        if isinstance(found, Customer):
            opportunity_ids = [
                int(row.id)
                for row in db.query(Opportunity.id)
                .filter(Opportunity.team_id == team_id, Opportunity.customer_id == found.id)
                .all()
            ]
            contract_ids = [
                int(row.id)
                for row in db.query(Contract.id)
                .filter(Contract.team_id == team_id, Contract.customer_id == found.id, Contract.deleted_at.is_(None))
                .all()
            ]
            return [int(found.id)], opportunity_ids, contract_ids, clipped
        if isinstance(found, Opportunity):
            contract_ids = [
                int(row.id)
                for row in db.query(Contract.id)
                .filter(
                    Contract.team_id == team_id,
                    Contract.opportunity_id == found.id,
                    Contract.deleted_at.is_(None),
                )
                .all()
            ]
            return [int(found.customer_id)], [int(found.id)], contract_ids, clipped
        contract_opportunity = (
            db.query(Opportunity)
            .filter(Opportunity.team_id == team_id, Opportunity.id == found.opportunity_id)
            .first()
            if found.opportunity_id
            else None
        )
        return (
            [int(found.customer_id)],
            [int(contract_opportunity.id)] if contract_opportunity else [],
            [int(found.id)],
            clipped,
        )

    @staticmethod
    def _visible_subject(
        db: Session, team_id: int, uid: str, codes: frozenset[str], subject: EntityRef
    ) -> Customer | Opportunity | Contract | None:
        """The record a subject names when the caller may see it; None hides a missing one exactly like a hidden one."""

        if subject.resource == "customer":
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.public_id == subject.public_id).first()
            )
            if customer is None or not TimelineEngine._can_view_customer(db, team_id, uid, codes, customer):
                return None
            return customer
        if subject.resource == "opportunity":
            opportunity = (
                db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.public_id == subject.public_id)
                .first()
            )
            if opportunity is None or not can_view_opportunity_row(uid, codes, opportunity):
                return None
            return opportunity
        if subject.resource == "contract":
            try:
                contract_id = int(subject.public_id)
            except ValueError as exc:
                raise _reject("QUERY_INVALID", "合同编号无效") from exc
            contract = (
                db.query(Contract)
                .filter(Contract.team_id == team_id, Contract.id == contract_id, Contract.deleted_at.is_(None))
                .first()
            )
            if contract is None or not can_view_contract_row(uid, codes, contract):
                return None
            return contract
        return None

    @staticmethod
    def _can_view_customer(db: Session, team_id: int, uid: str, codes: frozenset[str], customer: Customer) -> bool:
        return can_view_customer_row(db, team_id, uid, codes, customer)

    @staticmethod
    def _scope_label(codes: frozenset[str], uid: str, customers: dict[int, Customer]) -> str:
        if "customer:view:all" in codes:
            return "团队全部数据"
        return "仅本人" if all(c.owner_id == uid for c in customers.values()) else "本人参与的客户"


def resolve_visible_subject(
    db: Session,
    *,
    team_id: int,
    user_id: str,
    permission_codes: frozenset[str],
    subject: EntityRef,
) -> Customer | Opportunity | Contract:
    """The customer, opportunity or contract itself when the caller may see it (CRM-294).

    Raises PERMISSION_DENIED for anything the caller may not see, so callers never learn whether it exists.
    Only visibility is decided here: the timeline's related-id lookups are not made.
    """

    found = TimelineEngine()._visible_subject(db, team_id, user_id, permission_codes, subject)
    if found is None:
        raise _reject("PERMISSION_DENIED", "记录不存在或不在当前权限范围内")
    return found
