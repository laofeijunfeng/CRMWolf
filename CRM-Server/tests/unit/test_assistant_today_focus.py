# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Today-focus briefing: the headline counts every signal, the table shows the most urgent rows (PRD §12-M)."""

from __future__ import annotations

import time
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.assistant import AssistantTask
from app.models.contract import Contract
from app.models.customer import Customer
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentPlanStatus
from app.models.sales_commitment import FollowUpTask, FollowUpTaskStatus
from app.services.agent.tools.base import AgentToolContext
from app.services.assistant.loop.today_focus import TodayFocusService
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


ALL = frozenset(
    {
        "payment:view:all",
        "opportunity:view:all",
        "follow_up_task:view:all",
        "contract:view:all",
        "customer:view:all",
    }
)


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    from app.models.customer_activity import CustomerActivity

    for table in (
        Customer.__table__,
        CustomerActivity.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        FollowUpTask.__table__,
        AssistantTask.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=ALL,
        deadline_at=time.monotonic() + 5,
    )


def _seed(db: Session, due_tasks: int) -> None:
    db.add(
        Customer(id=1, team_id=7, public_id="cus_a", account_name="Alpha", city="上海", owner_id="42", creator_id="42")
    )
    db.add(
        Contract(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_id=1,
            contract_number="C-10",
            contract_name="POC",
            total_amount=Decimal("1000"),
            status="SIGNED",
            user_count=1,
            license_type="TRIAL",
            standard_unit_price=Decimal("1000"),
            owner_id="42",
            creator_id="42",
        )
    )
    for idx in range(12):
        db.add(
            PaymentPlan(
                id=100 + idx,
                team_id=7,
                contract_id=10,
                plan_number=f"PP-{100 + idx}",
                stage_name="尾款",
                status=PaymentPlanStatus.OVERDUE,
                planned_amount=Decimal("10"),
                due_date=business_now().date() - timedelta(days=1),
            )
        )
    for idx in range(due_tasks):
        db.add(
            FollowUpTask(
                id=200 + idx,
                team_id=7,
                customer_id=1,
                public_id=f"fut_{200 + idx}",
                title=f"承诺 {idx}",
                status=FollowUpTaskStatus.OPEN,
                owner_id="42",
                creator_id="42",
                source_type="MANUAL",
                source_key=f"sk-{idx}",
                task_hash=f"h{idx}",
                due_at=business_now() + timedelta(days=1),
            )
        )
    db.commit()


@pytest.mark.asyncio
async def test_headline_counts_every_signal_while_the_table_shows_the_most_urgent_rows() -> None:
    db = _session()
    _seed(db, due_tasks=30)

    result = await TodayFocusService().build(db, team_id=7, user_id=42, permission_codes=ALL)

    # 12 overdue plans + 30 due commitments = 42 signals; only 20 rows fit on screen.
    assert result.text.startswith("今天有 42 项需要关注：已逾期 12、承诺到期 30，已按紧急程度排序。")
    assert "先列出最紧急的 20 项" in result.text
    table = result.blocks[1]
    assert len(table.rows) == 20  # type: ignore[attr-defined]
