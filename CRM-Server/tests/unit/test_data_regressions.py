# ruff: noqa: RUF001 -- Chinese fixtures and copy use native punctuation.
"""Regressions from the clean-room review (round 1): each test pins one observable contract."""

from __future__ import annotations

import time
from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.operation_log import OperationLog
from app.services.agent.bi.relative_period import BIPeriod
from app.services.agent.data.adapters import RecordPage
from app.services.agent.data.content_search import ContentSearchEngine
from app.services.agent.data.contracts import (
    AggregateQuery,
    ContentSearchQuery,
    MeasureSpec,
    RatioSpec,
    RecordQuery,
    ThresholdSpec,
)
from app.services.agent.data.measures import MeasureEngine
from app.services.agent.data.records import RecordQueryEngine
from app.services.agent.data.tools import DataReadTools
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter, CRMQueryResult, EntityRef
from app.services.agent.tools.base import AgentToolContext
from tests.unit.test_data_content_search import _Embedding, _Qdrant
from tests.unit.test_data_golden_eval import _ctx as _measure_ctx
from tests.unit.test_data_golden_eval import _seed
from tests.unit.test_data_golden_eval import _session as _measure_session
from tests.unit.test_data_records import _minimal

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


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


def _session(tables: tuple[object, ...]) -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(table))  # type: ignore[arg-type]
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] = ALL, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


# --------------------------------------------------------------------------- F-1


class _ContactsClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def request(
        self, method: str, path: str, authorization: str, *, params=None, json=None, idempotency_key=None
    ):
        self.calls.append({"path": path, "params": dict(params or {})})
        return [
            {
                "id": 1,
                "customer_id": "5",
                "name": "周航",
                "gender": 1,
                "position": "IT负责人",
                "is_decision_maker": True,
                "mobile": "13900002222",
                "email": None,
                "wechat_id": None,
                "remark": None,
                "reports_to": None,
                "is_primary": True,
                "created_time": "2026-12-01T00:00:00",
            }
        ]


async def test_customer_scoped_lists_reach_the_foundation_through_the_existing_adapters() -> None:
    db = _session((Customer.__table__, CustomerMember.__table__))
    db.add(
        Customer(
            id=5,
            team_id=7,
            public_id="cus_a",
            account_name="Alpha",
            city="上海",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.commit()
    client = _ContactsClient()
    engine = RecordQueryEngine(api_client=client)  # type: ignore[arg-type]

    result = await engine.execute(
        RecordQuery(
            resource="contact",
            projection=["id", "name", "position"],
            related_to=EntityRef(
                ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha"
            ),
        ),
        _ctx(db),
    )

    assert result.status == "SUCCESS" and result.rows == [{"id": 1, "name": "周航", "position": "IT负责人"}]
    assert client.calls[0]["path"] == "/v1/customers/5/contacts"
    assert result.entity_refs[0].resource == "contact"

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.execute(
            RecordQuery(
                resource="contact",
                projection=["id"],
                related_to=EntityRef(
                    ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha"
                ),
            ),
            _ctx(db, frozenset({"customer:view:own"}), user_id=99),
        )
    assert excinfo.value.error.code == "PERMISSION_DENIED"

    catalog = DataReadTools.catalog(frozenset({"customer:view:own"}))
    contact = next(o for o in catalog.objects if o.resource == "contact")
    assert contact.record_query and not contact.aggregable and "customer_id" in {f.key for f in contact.fields}


# --------------------------------------------------------------------------- F-2


async def test_audit_row_survives_a_rollback_of_the_callers_session() -> None:
    db = _session((OperationLog.__table__,))
    tools = DataReadTools(records=_Records())  # type: ignore[arg-type]

    await tools.query_records(RecordQuery(resource="contract", projection=["id"]), _ctx(db))
    db.rollback()

    with Session(db.get_bind()) as fresh:
        rows = fresh.query(OperationLog).all()
    assert [row.content["tool"] for row in rows] == ["query_records"]


class _Records:
    async def execute(self, query: RecordQuery, context: AgentToolContext) -> CRMQueryResult:
        return CRMQueryResult(query_id="qry_1", resource=query.resource, status="SUCCESS", rows=[{"id": 1}], total=1)


# --------------------------------------------------------------------------- F-3


def test_ten_plain_measures_run_as_one_statement() -> None:
    db = _measure_session()
    _seed(db)
    query = AggregateQuery(
        resource="contract",
        measures=[
            MeasureSpec(key=f"m{i}", operator="sum", field=column)
            for i, column in enumerate(("total_amount", "total_paid_amount") * 5)
        ],
    )

    result = MeasureEngine().run(query, _measure_ctx(db))

    assert len(result.series) == 10 and len(result.executed_queries) == 1
    assert result.series[0].buckets[0].value == Decimal("8200000")  # every contract, no rule


# --------------------------------------------------------------------------- F-4


def test_threshold_universe_honours_a_filter_on_a_related_object() -> None:
    db = _measure_session()
    _seed(db)

    result = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同金额占比",
                    numerator=MeasureSpec(key="big", operator="sum", field="total_amount", rule="valid_contract"),
                    denominator=MeasureSpec(key="all", operator="sum", field="total_amount", rule="valid_contract"),
                )
            ],
            filters=[CRMFilter(field="customer.industry", operator="eq", value="SaaS")],
            threshold=ThresholdSpec(field="total_amount", top_fraction=Decimal("0.5")),
            period=BIPeriod(unit="year", offset=0),
        ),
        _measure_ctx(db),
    )

    # SaaS valid contracts are 300k and 2M; the top half of that universe is the 2M contract alone.
    assert result.resolved_threshold is not None and result.resolved_threshold.gte == Decimal(2000000)
    assert result.series[0].buckets[0].value == Decimal(2000000) / Decimal(2300000)


# --------------------------------------------------------------------------- F-5


async def test_keyword_search_limits_rows_in_sql_not_in_python() -> None:
    db = _session((Customer.__table__, CustomerMember.__table__, CustomerActivity.__table__))
    db.add(
        Customer(
            id=1,
            team_id=7,
            public_id="cus_a",
            account_name="Alpha",
            city="上海",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.flush()
    db.add_all(
        CustomerActivity(
            id=i,
            team_id=7,
            customer_id=1,
            title=f"跟进 {i}",
            source_content="客户提到数据安全",
            activity_kind="phone",
            occurred_at=datetime(2026, 12, 1 + i % 20, 10, 0, 0),
            owner_id="42",
            creator_id="42",
        )
        for i in range(150)
    )
    db.commit()
    statements: list[str] = []
    engine = db.get_bind()
    assert engine is not None
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, statement, *_: statements.append(statement))  # type: ignore[arg-type]
    search = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=_Qdrant(enabled=False))  # type: ignore[arg-type]

    result = await search.run(ContentSearchQuery(query="数据安全", mode="keyword", limit=5), _ctx(db))

    assert len(result.hits) == 5
    assert any("LIMIT" in statement for statement in statements if "crm_customer_activities" in statement)


# --------------------------------------------------------------------------- F-6


async def test_team_scope_on_an_object_without_a_view_all_variant_is_allowed() -> None:
    class _Products:
        async def request(
            self, method: str, path: str, authorization: str, *, params=None, json=None, idempotency_key=None
        ):
            return []

    engine = RecordQueryEngine(api_client=_Products())  # type: ignore[arg-type]
    result = await engine.execute(
        RecordQuery(resource="product", projection=["id"], scope="team"),
        _ctx(db=_session(()), permissions=frozenset({"product:view"})),
    )
    assert result.status == "EMPTY"


# --------------------------------------------------------------------------- F-7


def test_threshold_labels_follow_the_field_kind() -> None:
    db = _measure_session()
    _seed(db)

    count = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同占比",
                    numerator=MeasureSpec(key="big", operator="count"),
                    denominator=MeasureSpec(key="all", operator="count"),
                )
            ],
            threshold=ThresholdSpec(field="user_count", gte=Decimal(100)),
        ),
        _measure_ctx(db),
    )
    assert count.resolved_threshold is not None and count.resolved_threshold.label == "用户数≥100"

    fraction = MeasureEngine().run(
        AggregateQuery(
            resource="contract",
            ratios=[
                RatioSpec(
                    key="big_share",
                    label="大合同占比",
                    numerator=MeasureSpec(key="big", operator="count"),
                    denominator=MeasureSpec(key="all", operator="count"),
                )
            ],
            threshold=ThresholdSpec(field="user_count", top_fraction=Decimal("0.5")),
        ),
        _measure_ctx(db),
    )
    assert fraction.resolved_threshold is not None
    assert (
        fraction.resolved_threshold.label.startswith("用户数前 50%（≥") and "¥" not in fraction.resolved_threshold.label
    )


def test_record_page_is_plain_data() -> None:
    page = RecordPage(rows=[], entity_refs=[], total=0, next_cursor=None)
    assert page.total == 0


class _ListClient:
    def __init__(self, payload: object) -> None:
        self.payload = payload
        self.calls: list[tuple[str, dict[str, object]]] = []

    async def request(
        self, method: str, path: str, authorization: str, *, params=None, json=None, idempotency_key=None
    ):
        self.calls.append((path, dict(params or {})))
        return self.payload


async def test_deployment_activity_and_task_lists_cross_the_bridge_with_valid_payloads() -> None:
    from app.schemas.customer_activity import CustomerActivityResponse
    from app.schemas.deployment import DeploymentInfoResponse
    from app.schemas.sales_commitment import FollowUpTaskQueryItemResponse

    db = _session((Customer.__table__, CustomerMember.__table__))
    db.add(
        Customer(
            id=5,
            team_id=7,
            public_id="cus_a",
            account_name="Alpha",
            city="上海",
            industry="SaaS",
            owner_id="42",
            creator_id="42",
        )
    )
    db.commit()
    ref = EntityRef(ref_id="eref_customer_cus_a", resource="customer", public_id="cus_a", display_name="Alpha")

    activities = _ListClient([{**_minimal(CustomerActivityResponse), "id": 7, "customer_id": "5", "title": "电话跟进"}])
    result = await RecordQueryEngine(api_client=activities).execute(  # type: ignore[arg-type]
        RecordQuery(resource="customer_activity", projection=["id", "title"], related_to=ref), _ctx(db)
    )
    assert result.rows == [{"id": 7, "title": "电话跟进"}]
    assert activities.calls[0] == ("/v1/customer-activities/5", {"skip": 0, "limit": 20})
    assert result.entity_refs[0].resource == "customer_activity"

    deployments = _ListClient(
        [
            {
                **_minimal(DeploymentInfoResponse),
                "id": 3,
                "customer_id": "5",
                "deployment_name": "生产",
                "server_address": "https://crm.example.com",
            }
        ]
    )
    result = await RecordQueryEngine(api_client=deployments).execute(  # type: ignore[arg-type]
        RecordQuery(resource="deployment_info", projection=["id", "deployment_name"], related_to=ref), _ctx(db)
    )
    assert result.rows == [{"id": 3, "deployment_name": "生产"}] and deployments.calls[0][1] == {"customer_id": "5"}

    task = {
        **_minimal(FollowUpTaskQueryItemResponse),
        "id": "fut_1",
        "public_id": "fut_1",
        "title": "发方案",
        "status": "OPEN",
        "owner_id": "42",
        "creator_id": "42",
    }
    tasks = _ListClient(
        {
            "items": [task],
            "total": 1,
            "filters": {"status": "open", "owner_scope": "mine", "retrieval_mode": "structured"},
            "semantic_retrieval": {"status": "not_attempted"},
            "usage_policy": {"task_state_source": "mysql", "semantic_evidence_source": "qdrant", "rule": "r"},
        }
    )
    result = await RecordQueryEngine(api_client=tasks).execute(  # type: ignore[arg-type]
        RecordQuery(resource="follow_up_task", projection=["public_id", "title"]), _ctx(db)
    )
    # Follow-up tasks stay owner-scoped, exactly as the 2.0 tool promised; a team-wide ask is refused, not narrowed.
    assert result.rows == [{"public_id": "fut_1", "title": "发方案"}]
    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await RecordQueryEngine(api_client=tasks).execute(  # type: ignore[arg-type]
            RecordQuery(resource="follow_up_task", projection=["public_id"], scope="team"), _ctx(db)
        )
    assert excinfo.value.error.code == "PERMISSION_DENIED"
    assert tasks.calls[0][1].get("owner_scope") == "mine"
    assert result.entity_refs[0].resource == "follow_up_task"
