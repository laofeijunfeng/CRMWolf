"""Read-tool facade: permission-filtered catalog, audit rows, typed failures (CRM-292)."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.operation_log import OperationLog
from app.services.agent.data.catalog import build_data_catalog
from app.services.agent.data.contracts import (
    AggregateQuery,
    MeasureSpec,
    RecordQuery,
    RuleQuery,
    ThresholdCandidatesQuery,
)
from app.services.agent.data.tools import TOOL_NAMES, DataReadTools
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMQueryResult, QueryError
from app.services.agent.tools.base import AgentToolContext

ALL = frozenset(
    {
        "customer:view:all",
        "opportunity:view:all",
        "contract:view:all",
        "payment:view:all",
        "invoice:view:all",
        "lead:view:all",
        "product:view",
    }
)
OWN = frozenset(
    {
        "customer:view:own",
        "opportunity:view:own",
        "contract:view:own",
        "payment:view:own",
        "invoice:view:own",
        "lead:view:own",
    }
)


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        conn.execute(CreateTable(OperationLog.__table__))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] = ALL) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


class _Records:
    def __init__(self, error: QueryError | None = None) -> None:
        self.error = error

    async def execute(self, query: RecordQuery, context: AgentToolContext) -> CRMQueryResult:
        if self.error is not None:
            raise CRMQueryExecutionError(self.error)
        return CRMQueryResult(
            query_id="qry_1",
            resource=query.resource,
            status="SUCCESS",
            rows=[{"id": 1, "contract_name": " secret contract name "}],
            entity_refs=[],
            total=1,
        )


class _Measures:
    def run(self, query: AggregateQuery, context: AgentToolContext) -> object:
        raise CRMQueryExecutionError(QueryError(code="PERMISSION_DENIED", message="没有权限", retryable=False))


def test_catalog_shows_only_what_the_caller_may_see_with_the_right_scope() -> None:
    tools = DataReadTools

    own = tools.catalog(OWN)
    assert [o.resource for o in own.objects] == [
        "customer",
        "opportunity",
        "contract",
        "payment_plan",
        "payment",
        "lead",
        "business_journey",
        "invoice",
        "customer_activity",
        "license",
        "invoice_title",
        "approval",
        "contact",
        "deployment_info",
        "follow_up_task",
        "completed_work",
        "sales_commitment",
    ]
    # Every object is narrowed to the caller's own scope unless a ``:view:all`` grant says otherwise (CRM-305).
    assert {o.scope for o in own.objects} == {"own"}
    customer = next(o for o in own.objects if o.resource == "customer")
    assert customer.record_query, "customers are a queryable list again (2.0 parity)"
    contract = next(o for o in own.objects if o.resource == "contract")
    assert contract.aggregable and contract.record_query and contract.business_date == "signing_date"
    assert {r.key for r in (x for x in contract.fields if x.aggregable)} >= {"total_amount", "total_paid_amount"}
    assert "valid_contract" in contract.rules and "customer" in contract.relations
    assert contract.named_metrics[0].key == "contract_count"
    # Registered record fields ride along with the theme: Chinese names, real types, no internal keys.
    by_key = {f.key: f for f in contract.fields}
    assert by_key["contract_number"].label == "合同编号" and by_key["customer_name"].label == "客户名称"
    assert by_key["approval_phase"].kind == "status" and not by_key["approval_phase"].aggregable
    journey = next(o for o in own.objects if o.resource == "business_journey")
    assert journey.label == "业务旅程" and journey.scope == "own" and journey.business_date == "last_event_at"
    journey_fields = {f.key: f for f in journey.fields}
    assert journey_fields["name"].label == "旅程名称" and journey_fields["amount"].label == "商机金额"
    assert journey_fields["contract_amount"].label == "合同金额" and journey_fields["payment_progress"].label == "回款进度"
    assert all(f.label != f.key for f in journey.fields)

    all_view = tools.catalog(ALL)
    scopes = {o.resource: o.scope for o in all_view.objects}
    # Approvals and follow-up tasks never expose a team-wide view through the assistant; products are team data.
    assert {scopes[res] for res in ("customer", "opportunity", "contract", "payment_plan", "payment", "lead", "invoice", "business_journey", "product")} == {"all"}
    assert scopes["approval"] == "own" and scopes["follow_up_task"] == "own"

    # Scenario 4: an account that may only see products gets exactly the product object, nothing else.
    nobody = tools.catalog(frozenset({"product:view"}))
    assert [o.resource for o in nobody.objects] == ["product"]
    assert build_data_catalog(frozenset()).objects == []

    assert [r.key for r in all_view.rules] == [
        "valid_contract",
        "won_opportunity",
        "non_revoked_contract",
        "revoked_contract",
        "unpaid_plan",
        "confirmed_payment",
        "overdue_plan",
        "stalled_opportunity",
    ]
    assert all_view.measure_operators == ["count", "sum", "avg", "min", "max"]
    assert all_view.compare_periods == ["mom", "qoq", "yoy", "previous_period"]


def test_the_tool_surface_is_fixed() -> None:
    assert TOOL_NAMES == (
        "query_records",
        "aggregate",
        "get_timeline",
        "search_content",
        "get_rules",
        "suggest_thresholds",
    )


async def test_every_call_writes_one_audit_row_without_result_data() -> None:
    db = _session()
    tools = DataReadTools(records=_Records(), measures=_Measures())  # type: ignore[arg-type]

    await tools.query_records(RecordQuery(resource="contract", projection=["id", "contract_name"]), _ctx(db))
    with pytest.raises(CRMQueryExecutionError):
        await tools.aggregate(
            AggregateQuery(
                resource="contract", measures=[MeasureSpec(key="amount", operator="sum", field="total_amount")]
            ),
            _ctx(db),
        )
    tools.get_rules(RuleQuery(resource="contract"), _ctx(db))
    tools.suggest_thresholds(ThresholdCandidatesQuery(resource="contract", field="total_amount"), _ctx(db))

    rows = db.query(OperationLog).order_by(OperationLog.id).all()
    assert [row.content["tool"] for row in rows] == [
        "query_records",
        "aggregate",
        "get_rules",
        "suggest_thresholds",
    ]
    assert rows[0].event_type == "assistant_query" and rows[0].primary_resource_type == "assistant_data"
    assert rows[0].primary_resource_id == 11 and rows[0].team_id == 7 and rows[0].operator_id == "42"
    assert rows[0].content["row_count"] == 1 and rows[0].content["error_code"] is None
    assert rows[1].content["error_code"] == "PERMISSION_DENIED" and rows[1].content["measures"] == ["amount"]
    assert "secret contract name" not in str([row.content for row in rows])
    assert all("elapsed_ms" in row.content for row in rows)


def test_rules_can_be_narrowed_to_one_object() -> None:
    db = _session()
    tools = DataReadTools(records=_Records(), measures=_Measures())  # type: ignore[arg-type]
    assert [r.key for r in tools.get_rules(RuleQuery(resource="opportunity"), _ctx(db))] == [
        "won_opportunity",
        "stalled_opportunity",
    ]
    assert len(tools.get_rules(RuleQuery(), _ctx(db))) == 8


def test_threshold_candidates_come_from_the_registered_field() -> None:
    db = _session()
    tools = DataReadTools(records=_Records(), measures=_Measures())  # type: ignore[arg-type]
    result = tools.suggest_thresholds(ThresholdCandidatesQuery(resource="contract", field="total_amount"), _ctx(db))
    assert [c.label for c in result.candidates] == ["≥¥100万", "≥¥50万", "金额前 20%"]
    assert result.candidates[0].threshold.gte == Decimal(1000000)
    assert result.candidates[2].threshold.top_fraction == Decimal("0.2")
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        tools.suggest_thresholds(ThresholdCandidatesQuery(resource="contract", field="contract_name"), _ctx(db))
    assert excinfo.value.error.code == "QUERY_INVALID"
