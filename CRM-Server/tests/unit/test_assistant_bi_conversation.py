"""End-to-end tests for BI Analytics conversation routing, refinement, clarification, and SSE streaming."""
# ruff: noqa: RUF001

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import assistant as api
from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentRecord
from app.schemas.assistant_conversation import ConversationDecision
from app.services.agent.bi.orchestrator import (
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    BIPlannerOutput,
)
from app.services.agent.query.schemas import CRMFilter, CRMMetric, CRMQuerySpec
from app.services.agent.semantic_plan import AgentSemanticPlan
from app.services.assistant.conversation import ConversationService


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(_element, _compiler, **_kw):
    return "INTEGER"


class _StaticClassifier:
    def __init__(self, decision_obj: ConversationDecision) -> None:
        self._decision = decision_obj

    async def classify(self, *_args, **_kwargs) -> ConversationDecision:
        return self._decision


class _SequencePlanner:
    def __init__(self, outputs: list[BIPlannerOutput]) -> None:
        self._outputs = list(outputs)
        self.calls: int = 0

    async def plan(self, _db, **_kwargs) -> BIPlannerOutput:
        self.calls += 1
        return self._outputs[min(self.calls - 1, len(self._outputs) - 1)]


class _FakeSynthesizer:
    async def synthesize(self, _db, **_kwargs) -> str:
        return "主要受阿尔法科技预算审批延迟影响。"


def _bi_decision() -> ConversationDecision:
    return ConversationDecision(
        semantic_plan=AgentSemanticPlan(
            speech_act="ASK_FACT",
            business_object="CONTRACT",
            operation="READ",
            query_kind="BI_ANALYTICS",
            confidence=0.95,
        ),
        route="QUERY",
        boundary="NEW",
        task_relation="NEW_TASK",
        confidence=0.95,
    )


@pytest.fixture
def bi_db(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        model.__table__
        for model in (
            AssistantTask,
            AssistantAction,
            AssistantRequest,
            AssistantTurn,
            AssistantTurnEvent,
            AssistantConversation,
            AssistantConversationEntry,
            Customer,
            CustomerMember,
            CustomerActivity,
            Opportunity,
            Contract,
            PaymentPlan,
            PaymentRecord,
        )
    ]
    renamed = []
    for table in tables:
        for idx in table.indexes:
            if idx.name:
                renamed.append((idx, idx.name))
                idx.name = f"{table.name}_{idx.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for idx, orig in renamed:
            idx.name = orig

    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [
            SimpleNamespace(code="customer:view:all"),
            SimpleNamespace(code="contract:view:all"),
            SimpleNamespace(code="opportunity:view:all"),
            SimpleNamespace(code="payment:view:all"),
        ],
    )
    session = sessionmaker(bind=engine, autoflush=False, autocommit=False)()
    session.add(
        Customer(
            id=1,
            public_id="cust_alpha",
            team_id=1,
            owner_id="2",
            creator_id="2",
            account_name="阿尔法科技",
            industry="软件",
            city="上海",
        )
    )
    session.flush()
    session.add(
        Contract(
            id=11,
            team_id=1,
            customer_id=1,
            opportunity_id=10,
            contract_number="HT-2026-11",
            contract_name="阿尔法年度合同",
            total_amount=Decimal("180000.00"),
            total_paid_amount=Decimal("60000.00"),
            status=ContractStatus.EFFECTIVE,
            signing_date=date(2026, 3, 10),
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("18000"),
            owner_id="2",
            creator_id="2",
            created_time=datetime(2026, 3, 10, 10, 0, 0),
        )
    )
    session.add(
        CustomerActivity(
            id=21,
            team_id=1,
            customer_id=1,
            creator_id="2",
            owner_id="2",
            activity_kind="FOLLOW_UP",
            occurred_at=datetime(2026, 3, 15, 10, 0, 0),
            summary="阿尔法科技预算审批延迟。",
            source_content="阿尔法科技预算审批延迟。",
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def bi_client(bi_db, monkeypatch):
    from app.core import deps
    from app.core.database import get_db
    from app.main import app

    user = SimpleNamespace(id=2, team_id=1)
    app.dependency_overrides[deps.get_current_active_user] = lambda: user
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1

    def _get_db():
        yield bi_db

    app.dependency_overrides[get_db] = _get_db
    original_service = api._conversation_service
    try:
        yield TestClient(app, headers={"Authorization": "Bearer test-token"}), bi_db
    finally:
        api._conversation_service = original_service
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(deps.get_current_active_user, None)
        app.dependency_overrides.pop(deps.get_current_user_team, None)


def _contract_spec() -> CRMQuerySpec:
    return CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-01-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        projection=["contract_total_amount"],
    )

def _open_version(client: TestClient) -> int:
    opened = client.post("/api/v1/assistant/conversation/open")
    assert opened.status_code == 200
    return int(opened.json()["version"])



def test_bi_route_refinement_replay_and_409_guards(bi_client):
    client, _db = bi_client
    planner = _SequencePlanner([BIPlannerOutput(mode="query", query_spec=_contract_spec())])
    orchestrator = BIAnalyticsOrchestrator(planner=planner)
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=orchestrator,
    )

    version = _open_version(client)
    resp = client.post(
        "/api/v1/assistant/conversation/messages",
        json={"client_request_id": "req_bi_001", "expected_version": version, "text": "今年一季度合同金额多少"},
    )
    assert resp.status_code == 200
    body = resp.json()
    version = body["conversation"]["version"]
    assert planner.calls == 1
    assistant_msgs = [m for m in body["conversation"]["messages"] if m["role"] == "assistant"]
    ui = assistant_msgs[-1]["ui"]
    assert ui["schema_version"] == "crm.agent.ui.v1"
    refinements = [a for a in ui["suggested_actions"] if a["type"] == "query_refinement"]
    assert len(refinements) >= 1
    action_id = refinements[0]["action_id"]

    # Deterministic refinement replay must NOT call the planner LLM again
    ref_resp = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={"client_request_id": "req_bi_ref_1", "expected_version": version, "action_id": action_id},
    )
    assert ref_resp.status_code == 200
    version = ref_resp.json()["conversation"]["version"]
    assert planner.calls == 1

    # Re-submitting the same consumed action_id returns HTTP 409 ACTION_ALREADY_CONSUMED
    dup_resp = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={"client_request_id": "req_bi_ref_2", "expected_version": version, "action_id": action_id},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["detail"]["code"] == "ACTION_ALREADY_CONSUMED"

    # Unknown action_id returns HTTP 409 ACTION_INVALID
    bad_resp = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={"client_request_id": "req_bi_ref_3", "expected_version": version, "action_id": "ref_nonexistent"},
    )
    assert bad_resp.status_code == 409
    assert bad_resp.json()["detail"]["code"] == "ACTION_INVALID"


def test_bi_s5_clarification_submission_freezes_card(bi_client):
    client, _db = bi_client
    clarify_out = BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title="确认业绩口径",
            prompt="请选择业绩口径：",
            options=[
                BIClarificationOption(
                    value="contract_amount",
                    label="合同签约金额",
                    description="按合同总额统计",
                    locked_definition="合同签约金额",
                    query_spec=_contract_spec(),
                ),
                BIClarificationOption(
                    value="contract_count",
                    label="合同数量",
                    description="按合同份数统计",
                    locked_definition="合同数量",
                    query_spec=CRMQuerySpec(
                        resource="contract",
                        metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
                        filters=[
                            CRMFilter(field="signing_date", operator="gte", value="2026-01-01"),
                            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
                        ],
                        projection=["contract_count"],
                    ),
                ),
            ],
        ),
    )
    planner = _SequencePlanner([clarify_out])
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner),
    )

    version = _open_version(client)
    resp1 = client.post(
        "/api/v1/assistant/conversation/messages",
        json={"client_request_id": "req_clarify_1", "expected_version": version, "text": "看看一季度业绩"},
    )
    assert resp1.status_code == 200
    version = resp1.json()["conversation"]["version"]
    msg1 = [m for m in resp1.json()["conversation"]["messages"] if m["role"] == "assistant"][-1]
    interaction = next(b for b in msg1["ui"]["blocks"] if b["type"] == "interaction")
    assert interaction["state"] == "ACTIVE"
    submit_action_id = interaction["submit_action_id"]
    assert submit_action_id

    # Submit clarification deterministically (no second planner call)
    resp2 = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_clarify_submit_1",
            "expected_version": version,
            "submit_action_id": submit_action_id,
            "value": "contract_amount",
        },
    )
    assert resp2.status_code == 200
    version = resp2.json()["conversation"]["version"]
    assert planner.calls == 1
    assistant_msgs = [m for m in resp2.json()["conversation"]["messages"] if m["role"] == "assistant"]
    assert len(assistant_msgs) == 2

    # First assistant message's clarification card is now frozen as SUBMITTED without submit_action_id
    frozen_interaction = next(b for b in assistant_msgs[0]["ui"]["blocks"] if b["type"] == "interaction")
    assert frozen_interaction["state"] == "SUBMITTED"
    assert frozen_interaction["submit_action_id"] is None
    assert frozen_interaction["submitted_values"] == {"value": "contract_amount"}

    # Second assistant message has the analytics result
    assert any(b["type"] == "metric_group" for b in assistant_msgs[1]["ui"]["blocks"])

    # Re-submitting the same clarification returns HTTP 409 ACTION_ALREADY_CONSUMED
    resp3 = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_clarify_submit_2",
            "expected_version": version,
            "submit_action_id": submit_action_id,
            "value": "contract_amount",
        },
    )
    assert resp3.status_code == 409
    assert resp3.json()["detail"]["code"] == "ACTION_ALREADY_CONSUMED"


def test_bi_sse_stream_emits_process_blocks_and_final_reply(bi_client):
    client, _db = bi_client
    planner = _SequencePlanner(
        [BIPlannerOutput(mode="attribution", query_spec=_contract_spec(), attribution_focus="签约下滑原因")]
    )
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner, synthesizer=_FakeSynthesizer()),
    )

    version = _open_version(client)
    with client.stream(
        "POST",
        "/api/v1/assistant/conversation/messages/stream",
        json={"client_request_id": "req_sse_001", "expected_version": version, "text": "为什么合同金额下降了"},
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        raw_text = "".join(resp.iter_text())

    events: list[tuple[str, dict]] = []
    current_event: str | None = None
    for line in raw_text.splitlines():
        if line.startswith("event: "):
            current_event = line.removeprefix("event: ").strip()
        elif line.startswith("data: ") and current_event is not None:
            events.append((current_event, json.loads(line.removeprefix("data: "))))
            current_event = None

    process_events = [payload for name, payload in events if name == "process"]
    reply_events = [payload for name, payload in events if name == "reply"]
    assert len(process_events) >= 2
    assert all(ev["type"] == "process" for ev in process_events)
    assert len(reply_events) == 1
    assert reply_events[0]["conversation"]["messages"][-1]["ui"]["schema_version"] == "crm.agent.ui.v1"
