# ruff: noqa: RUF001 -- Chinese briefing copy uses native punctuation.
"""Server-owned「今天我该关注什么」briefing (CRM-293).

The model only nominates the briefing. Every row and number is read from the registered rules/objects
under the caller's permissions; this is a fixed report, not a new generic data tool.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from sqlalchemy import func
from sqlalchemy.orm import sessionmaker

from app.models.assistant import AssistantTask
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentPlanStatus
from app.models.sales_commitment import FollowUpTask, FollowUpTaskKind, FollowUpTaskStatus
from app.services.agent.bi.rule_registry import STALLED_OPPORTUNITY_DAYS, rule_clause
from app.services.agent.query.schemas import EntityRef
from app.services.agent.ui.schemas import (
    AgentUIAction,
    AgentUIBlock,
    FocusTaskAction,
    NoticeBlock,
)
from app.services.assistant.loop.composer import compose_text_block, compose_today_focus_table
from app.services.assistant.task_state import load_waiting
from app.services.customer_analysis_rules import valid_contract_clause
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Query, Session

# How many rows each signal contributes to the table, and how many rows the table shows at all. The headline
# counts come from the full queries, never from these caps (PRD §12-M, CRM-290 TC1307).
MAX_PER_SOURCE = 10
MAX_FOCUS_ROWS = 20


@dataclass(frozen=True)
class TodayFocusResult:
    text: str
    blocks: list[AgentUIBlock] = field(default_factory=list)
    actions: list[AgentUIAction] = field(default_factory=list)
    links: list[dict[str, object]] = field(default_factory=list)


_SESSION_FACTORIES: WeakKeyDictionary[Any, sessionmaker[Session]] = WeakKeyDictionary()


def _session_for_engine(engine: Any) -> Session:
    try:
        factory = _SESSION_FACTORIES.get(engine)
        if factory is None:
            factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
            _SESSION_FACTORIES[engine] = factory
        return factory()
    except TypeError:
        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


class TodayFocusService:
    async def build(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
        authorization: str | None = None,
    ) -> TodayFocusResult:
        del authorization  # The briefing reads through a short-lived session under server-side scope.
        bind = db.get_bind()
        engine = bind.engine if hasattr(bind, "engine") else bind
        return await asyncio.to_thread(
            self._build_sync,
            engine,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
        )

    def _build_sync(
        self,
        engine: Any,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
    ) -> TodayFocusResult:
        db = _session_for_engine(engine)
        try:
            return self._build_with_session(
                db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
            )
        finally:
            db.close()

    def _build_with_session(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        permission_codes: frozenset[str],
    ) -> TodayFocusResult:
        now = business_now()
        rows: list[dict[str, Any]] = []
        actions: list[AgentUIAction] = []

        payment_readable = bool(permission_codes & {"payment:view:all", "payment:view:own"})
        payment_owner = (
            int(user_id)
            if "payment:view:own" in permission_codes and "payment:view:all" not in permission_codes
            else None
        )
        opportunity_readable = bool(permission_codes & {"opportunity:view:all", "opportunity:view:own"})
        opportunity_owner = (
            int(user_id)
            if "opportunity:view:own" in permission_codes and "opportunity:view:all" not in permission_codes
            else None
        )
        follow_up_owner = None if "follow_up_task:view:all" in permission_codes else str(user_id)

        payment_query = (
            db.query(PaymentPlan, Contract, Customer)
            .join(Contract, PaymentPlan.contract_id == Contract.id)
            .join(Customer, Contract.customer_id == Customer.id)
            .filter(
                PaymentPlan.team_id == team_id,
                PaymentPlan.status == PaymentPlanStatus.OVERDUE,
                valid_contract_clause(),
                *([] if payment_owner is None else [Contract.owner_id == payment_owner]),
            )
            if payment_readable
            else None
        )
        payment_rows = (
            payment_query.order_by(PaymentPlan.due_date.asc(), PaymentPlan.planned_amount.desc())
            .limit(MAX_PER_SOURCE)
            .all()
            if payment_query is not None
            else []
        )
        for plan, _contract, customer in payment_rows:
            remaining = max(Decimal("0"), Decimal(plan.planned_amount) - Decimal(plan.paid_amount))
            rows.append(
                {
                    "urgency": "已逾期",
                    "item": f"逾期未回款：{plan.stage_name}（{plan.plan_number}）",
                    "customer_name": customer.account_name,
                    "entity_ref": self._customer_ref(customer),
                    "due": f"{plan.due_date.isoformat()} 到期 · 未回款 {self._money(remaining)}",
                    "next": "去回款计划核对",
                    "sort": (0, plan.due_date.isoformat(), -float(remaining)),
                }
            )

        opportunity_query = (
            db.query(Opportunity, Customer)
            .join(Customer, Opportunity.customer_id == Customer.id)
            .filter(
                Opportunity.team_id == team_id,
                rule_clause("stalled_opportunity"),
                *([] if opportunity_owner is None else [Opportunity.owner_id == opportunity_owner]),
            )
            if opportunity_readable
            else None
        )
        opportunity_rows = (
            opportunity_query.order_by(Opportunity.last_modified_time.asc()).limit(MAX_PER_SOURCE).all()
            if opportunity_query is not None
            else []
        )
        for opportunity, customer in opportunity_rows:
            rows.append(
                {
                    "urgency": "停滞",
                    "item": f"停滞商机：{opportunity.opportunity_name}",
                    "customer_name": customer.account_name,
                    "entity_ref": self._customer_ref(customer),
                    "due": f"{STALLED_OPPORTUNITY_DAYS} 天以上没有新跟进",
                    "next": "去商机记录跟进",
                    "sort": (1, "", 0),
                }
            )

        follow_up_query = (
            db.query(FollowUpTask, Customer)
            .join(Customer, FollowUpTask.customer_id == Customer.id)
            .filter(
                FollowUpTask.team_id == team_id,
                FollowUpTask.task_kind == FollowUpTaskKind.FOLLOW_UP,
                FollowUpTask.status == FollowUpTaskStatus.OPEN,
                FollowUpTask.due_at <= now + timedelta(days=7),
                *([] if follow_up_owner is None else [FollowUpTask.owner_id == follow_up_owner]),
            )
        )
        follow_up_rows = follow_up_query.order_by(FollowUpTask.due_at.asc()).limit(MAX_PER_SOURCE).all()
        seen_commitments: set[int] = set()
        for task, customer in follow_up_rows:
            if task.commitment_id is not None:
                if task.commitment_id in seen_commitments:
                    continue
                seen_commitments.add(task.commitment_id)
            overdue = task.due_at <= now
            rows.append(
                {
                    "urgency": "已到期" if overdue else "临近",
                    "item": f"承诺到期：{task.title}",
                    "customer_name": customer.account_name,
                    "entity_ref": self._customer_ref(customer),
                    "due": task.due_at.isoformat(),
                    "next": "去客户追踪处理",
                    "sort": (0 if overdue else 1, task.due_at.isoformat(), 0),
                }
            )

        pending_query = db.query(AssistantTask).filter(
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTask.status == "ACTIVE",
            AssistantTask.waiting_type.isnot(None),
        )
        pending_tasks = pending_query.order_by(AssistantTask.last_modified_time.desc()).limit(MAX_PER_SOURCE).all()
        for task in pending_tasks:
            waiting = load_waiting(task)
            label = (waiting.prompt if waiting is not None else task.goal)[:80]
            rows.append(
                {
                    "urgency": "待处理",
                    "item": f"待处理卡片：{label}",
                    "customer_name": "",
                    "entity_ref": None,
                    "due": "等你确认或补充",
                    "next": "处理这张卡",
                    "sort": (2, "", 0),
                }
            )
            actions.append(
                FocusTaskAction(
                    type="focus_task",
                    action_id=f"focus_task_{task.public_id}",
                    label=f"处理：{label[:24]}",
                )
            )

        # The headline counts every signal, not the capped rows on screen (PRD §12-M: the total is the real count).
        # ``with_entities`` swaps the SELECT list in place; wrapping the query in a subquery would re-join the
        # counted entity and multiply the rows.
        def count(query: Query[Any]) -> int:
            return int(query.order_by(None).with_entities(func.count()).scalar() or 0)

        def due_tasks(query: Query[Any]) -> int:
            # One row per commitment, as in the table: tasks without a commitment plus distinct commitment ids.
            return count(query.filter(FollowUpTask.commitment_id.is_(None))) + int(
                query.order_by(None).with_entities(func.count(func.distinct(FollowUpTask.commitment_id))).scalar() or 0
            )

        # The four headline categories are the table's: 已逾期 is overdue payment plans, 承诺到期 is every
        # open task due within 7 days (those already past due included), so nothing is counted twice.
        overdue_total = count(payment_query) if payment_query is not None else 0
        stalled_total = count(opportunity_query) if opportunity_query is not None else 0
        due_total = due_tasks(follow_up_query)
        pending_total = count(pending_query)
        rows.sort(key=lambda row: row["sort"])
        total = int(overdue_total or 0) + int(stalled_total or 0) + int(due_total or 0) + int(pending_total or 0)
        rows = rows[:MAX_FOCUS_ROWS]
        counts = {
            "已逾期": int(overdue_total or 0),
            "停滞": int(stalled_total or 0),
            "承诺到期": int(due_total or 0),
            "待处理": int(pending_total or 0),
        }
        if not rows:
            return TodayFocusResult(
                text="今天没有需要特别关注的事项。",
                blocks=[
                    NoticeBlock(
                        id="b_focus_empty",
                        type="notice",
                        tone="success",
                        title="今天没有需要特别关注的事项",
                        text="暂无逾期回款、停滞商机、到期承诺或待处理草稿。",
                    ),
                ],
                actions=[],
                links=[{"page": "customers", "label": "去客户管理"}],
            )
        summary = "、".join(f"{key} {value}" for key, value in counts.items() if value)
        shown = f"（先列出最紧急的 {len(rows)} 项）" if total > len(rows) else ""
        text = f"今天有 {total} 项需要关注：{summary}，已按紧急程度排序。{shown}"
        blocks: list[AgentUIBlock] = [
            compose_text_block(text, block_id="b_focus_text"),
            compose_today_focus_table(rows, block_id="b_focus_table"),
        ]
        links: list[dict[str, object]] = [
            {"page": "customers", "label": "去客户管理"},
            {"page": "follow_up_tasks", "label": "去客户追踪"},
        ]
        return TodayFocusResult(text=text, blocks=blocks, actions=actions[:5], links=links)

    @staticmethod
    def _customer_ref(customer: Customer) -> EntityRef:
        return EntityRef(
            ref_id=f"eref_customer_{customer.public_id}"[:128],
            resource="customer",
            public_id=str(customer.public_id),
            display_name=customer.account_name[:200],
        )

    @staticmethod
    def _money(value: Decimal) -> str:
        return f"¥{value:,.0f}"


__all__ = ["TodayFocusResult", "TodayFocusService"]
