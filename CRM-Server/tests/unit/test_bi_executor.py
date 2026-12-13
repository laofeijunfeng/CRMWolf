"""Unit tests for BIAnalyticsExecutor guardrails, audit logging, and provenance."""

from __future__ import annotations

import logging
import time
from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentRecord
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.query.executor import CRMQueryExecutionError, DefaultCRMQueryExecutor
from app.services.agent.query.schemas import (
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
)
from app.services.agent.tools.base import AgentToolContext


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    for table in (
        Customer.__table__,
        CustomerMember.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(
    db: Session,
    *,
    permissions: frozenset[str] | None = None,
    deadline_at: float | None = None,
) -> AgentToolContext:
    perms = (
        permissions
        if permissions is not None
        else frozenset({"customer:view:all", "contract:view:all", "opportunity:view:all", "payment:view:all"})
    )
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=perms,
        workflow_id="wf_bi_test",
        deadline_at=deadline_at if deadline_at is not None else time.monotonic() + 5,
    )


class _MySQLError(Exception):
    def __init__(self, code: int, msg: str) -> None:
        super().__init__(code, msg)
        self.args = (code, msg)


@pytest.mark.asyncio
async def test_mysql_3024_maps_to_upstream_timeout_and_logs_audit(caplog: pytest.LogCaptureFixture) -> None:
    db = _make_session()
    ctx = _ctx(db)

    def _timeout_runner(_stmt, _budget_ms):
        raise OperationalError("SELECT 1", {}, _MySQLError(3024, "Query execution was interrupted"))

    executor = BIAnalyticsExecutor(runner=_timeout_runner)
    spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count"],
        metrics=[CRMMetric(key="contract_count", operator="count")],
    )

    with caplog.at_level(logging.INFO), pytest.raises(CRMQueryExecutionError) as exc_info:
        await executor.execute(spec, ctx)

    assert exc_info.value.error.code == "UPSTREAM_TIMEOUT"
    assert exc_info.value.error.retryable is True
    records = [r for r in caplog.records if r.getMessage() == "agent_bi_query"]
    assert len(records) == 1
    assert records[0].error_code == "UPSTREAM_TIMEOUT"
    assert records[0].operator_id == 42
    assert records[0].team_id == 7
    assert records[0].request_id == "wf_bi_test"


@pytest.mark.asyncio
async def test_exhausted_deadline_skips_runner() -> None:
    db = _make_session()
    ctx = _ctx(db, deadline_at=time.monotonic() - 1.0)
    called = False

    def _runner(_stmt, _budget_ms):
        nonlocal called
        called = True
        return []

    executor = BIAnalyticsExecutor(runner=_runner)
    spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count"],
        metrics=[CRMMetric(key="contract_count", operator="count")],
    )

    with pytest.raises(CRMQueryExecutionError) as exc_info:
        await executor.execute(spec, ctx)

    assert exc_info.value.error.code == "UPSTREAM_TIMEOUT"
    assert called is False


@pytest.mark.asyncio
async def test_executor_coarsens_grain_sets_provenance_and_audit(caplog: pytest.LogCaptureFixture) -> None:
    db = _make_session()
    db.add(
        Customer(
            id=1, team_id=7, public_id="cus_1", account_name="Acme", city="Shanghai", owner_id="42", creator_id="42"
        )
    )
    db.flush()
    db.add(
        Contract(
            id=10,
            team_id=7,
            customer_id=1,
            opportunity_id=1,
            contract_number="CON-10",
            contract_name="Acme Deal",
            status=ContractStatus.SIGNED,
            total_amount=Decimal("10000"),
            total_paid_amount=Decimal("0"),
            signing_date=date(2026, 2, 10),
            user_count=5,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("2000"),
            owner_id="42",
            creator_id="42",
            created_time=datetime(2026, 2, 10, 12, 0, 0),
        )
    )
    db.commit()

    ctx = _ctx(db, permissions=frozenset({"contract:view:all", "customer:view:own"}))
    executor = BIAnalyticsExecutor()
    spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count"],
        metrics=[CRMMetric(key="contract_count", operator="count")],
        filters=[
            CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-06-30"]),
            CRMFilter(field="license_type", operator="eq", value="SUBSCRIPTION"),
        ],
        time_field="signing_date",
        time_grain="day",
        scope="team",
    )

    with caplog.at_level(logging.INFO):
        result = await executor.execute(spec, ctx)

    assert result.status == "SUCCESS"
    assert result.executed_query.time_grain == "week"
    assert result.provenance.time_window is not None
    assert result.provenance.time_window.grain == "week"
    assert result.provenance.time_window.start == date(2026, 1, 1)
    assert result.provenance.time_window.end == date(2026, 6, 30)
    assert result.provenance.verify_route.name == "Contracts"
    assert result.provenance.verify_route.query["scope"] == "team"
    assert result.provenance.verify_route.query["license_type"] == "SUBSCRIPTION"
    records = [r for r in caplog.records if r.getMessage() == "agent_bi_query"]
    assert len(records) == 1
    assert records[0].error_code is None
    assert records[0].event_action == "execute"


@pytest.mark.asyncio
async def test_executor_truncates_over_100_categories_with_warning() -> None:
    db = _make_session()
    for idx in range(1, 106):
        db.add(
            Customer(
                id=idx,
                team_id=7,
                public_id=f"cus_{idx}",
                account_name=f"Cust {idx}",
                city="Shanghai",
                industry=f"Ind-{idx:03d}",
                owner_id="42",
                creator_id="42",
            )
        )
    db.commit()

    executor = BIAnalyticsExecutor()
    spec = CRMQuerySpec(
        resource="customer",
        projection=["industry", "customer_count"],
        metrics=[CRMMetric(key="customer_count", operator="count")],
        group_by=["industry"],
    )
    result = await executor.execute(spec, _ctx(db))
    assert len(result.series[0].buckets) == 100
    assert any(w.code == "RESULT_TRUNCATED" for w in result.warnings)


@pytest.mark.asyncio
async def test_default_query_executor_points_aggregate_queries_to_bi_executor() -> None:
    db = _make_session()
    executor = DefaultCRMQueryExecutor()
    spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count"],
        metrics=[CRMMetric(key="contract_count", operator="count")],
    )
    with pytest.raises(CRMQueryExecutionError) as exc_info:
        await executor.execute(spec, _ctx(db))
    assert exc_info.value.error.code == "QUERY_UNSUPPORTED"
    assert "BIAnalyticsExecutor" in exc_info.value.error.message
