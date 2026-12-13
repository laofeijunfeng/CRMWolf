"""Gated MySQL 8 integration tests for BIAnalyticsExecutor read-only and timeout guardrails."""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError

from app.services.agent.bi.executor import run_readonly_statement
from app.services.agent.query.executor import CRMQueryExecutionError

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_MYSQL_INTEGRATION") != "1",
    reason="Set RUN_MYSQL_INTEGRATION=1 with a MySQL 8 DATABASE_URL to run MySQL BI integration tests",
)


def _mysql_engine():
    pytest.importorskip("pymysql")
    url = os.getenv("MYSQL_TEST_URL") or os.getenv("DATABASE_URL")
    if not url or not url.startswith("mysql"):
        pytest.skip("MYSQL_TEST_URL / DATABASE_URL is not configured for MySQL")
    return create_engine(url, pool_pre_ping=True)


def test_mysql_max_execution_time_triggers_upstream_timeout() -> None:
    engine = _mysql_engine()
    try:
        stmt = select(text("SLEEP(0.2)"))
        with pytest.raises(CRMQueryExecutionError) as exc_info:
            run_readonly_statement(engine, stmt, budget_ms=1)
        assert exc_info.value.error.code == "UPSTREAM_TIMEOUT"
        assert exc_info.value.error.retryable is True
    finally:
        engine.dispose()


def test_mysql_read_only_transaction_rejects_writes() -> None:
    engine = _mysql_engine()
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            with pytest.raises(OperationalError):
                conn.exec_driver_sql("CREATE TEMPORARY TABLE _bi_ro_probe (id INT)")
            conn.rollback()
    finally:
        engine.dispose()
