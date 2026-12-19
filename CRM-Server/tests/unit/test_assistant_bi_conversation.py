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
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.assistant_conversation import ConversationDecision, ConversationReply
from app.services.agent.bi.answer_contract import BIRequest, BIRequestTarget
from app.services.agent.bi.executor import BIAnalyticsExecutor, run_readonly_statement
from app.services.agent.bi.orchestrator import (
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    BIPlanner,
    BIPlannerOutput,
)
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import CRMFilter, CRMMetric, CRMQuerySpec, QueryError
from app.services.agent.semantic_plan import AgentSemanticPlan
from app.services.agent.ui.schemas import ProcessBlock
from app.services.assistant.conversation import ConversationService
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.model_transport import AssistantLLMError
from app.services.file_storage import FileStorageService


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(_element, _compiler, **_kw):
    return "INTEGER"


class _StaticClassifier:
    def __init__(self, decision_obj: ConversationDecision) -> None:
        self._decision = decision_obj

    async def classify(self, *_args, **_kwargs) -> ConversationDecision:
        return self._decision


class _SequencePlanner:
    def __init__(self, outputs: list[BIPlannerOutput], *, requests: list[BIRequest]) -> None:
        self._outputs = outputs
        self._requests = requests
        self.plan_calls = 0
        self.extract_calls = 0

    async def plan(self, _db, **_kwargs) -> BIPlannerOutput:
        self.plan_calls += 1
        return self._outputs[min(self.plan_calls - 1, len(self._outputs) - 1)]

    async def extract_request(self, _db, **_kwargs) -> BIRequest:
        self.extract_calls += 1
        return self._requests[min(self.extract_calls - 1, len(self._requests) - 1)]


class _FakeSynthesizer:
    def __init__(self) -> None:
        self.calls = 0

    async def synthesize(self, _db, **_kwargs) -> str:
        self.calls += 1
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
            User,
            UserTeam,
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
    session.add(User(id=2, email="owner@example.com", name="王明"))
    session.add(UserTeam(user_id=2, team_id=1))
    session.flush()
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


class _ConversationClient(TestClient):
    """The owner's assistant panel: each conversation request names the conversation, as the Web host sends it."""

    def post(self, url, **kwargs):
        return super().post(url, **self._naming_conversation(url, kwargs))

    def stream(self, method, url, **kwargs):
        return super().stream(method, url, **self._naming_conversation(url, kwargs))

    def _naming_conversation(self, url, kwargs):
        """`open` finds the conversation; every other conversation request names the owner's latest."""
        if not url.startswith("/api/v1/assistant/conversation/") or url == "/api/v1/assistant/conversation/open":
            return kwargs
        return {
            **kwargs,
            "json": {"conversation_id": _open_conversation(self)["public_id"], **(kwargs.get("json") or {})},
        }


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
        yield _ConversationClient(app, headers={"Authorization": "Bearer test-token"}), bi_db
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


def _signing_report_request() -> BIRequest:
    return BIRequest(
        purpose="report",
        targets=[
            BIRequestTarget(
                metric_keys=["contract_total_amount"],
                filters=[_q1_window("signing_date")],
            )
        ],
    )


def _open_conversation(client: TestClient) -> dict:
    opened = client.post("/api/v1/assistant/conversation/open")
    assert opened.status_code == 200
    return opened.json()


def _open_version(client: TestClient) -> int:
    return int(_open_conversation(client)["version"])


def test_bi_route_refinement_replay_and_409_guards(bi_client):
    client, _db = bi_client
    planner = _SequencePlanner(
        [BIPlannerOutput(mode="query", query_spec=_contract_spec())],
        requests=[_signing_report_request()],
    )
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
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    assistant_msgs = [m for m in body["conversation"]["messages"] if m["role"] == "assistant"]
    ui = assistant_msgs[-1]["ui"]
    assert ui["schema_version"] == "crm.agent.ui.v1"
    refinements = [a for a in ui["suggested_actions"] if a["type"] == "query_refinement"]
    assert len(refinements) >= 1
    action_id = refinements[0]["action_id"]

    # Submitting the server-issued refinement executes without either model stage.
    ref_resp = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={"client_request_id": "req_bi_ref_1", "expected_version": version, "action_id": action_id},
    )
    assert ref_resp.status_code == 200
    refined = ref_resp.json()["conversation"]
    version = refined["version"]
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    refined_ui = refined["messages"][-1]["ui"]
    assert any(b["type"] in {"chart", "metric_group", "table"} for b in _display_blocks(refined_ui))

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
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)


def _install_bi_transport(monkeypatch, plan, request, *, executor=None, prompts=None):
    class Transport:
        async def ainvoke_structured(self, *, response_model, user_prompt, **_kwargs):
            prompt = json.loads(user_prompt) if prompts is not None or callable(request) else None
            if prompts is not None:
                prompts.append(prompt)
            output = plan if response_model is BIPlannerOutput else request
            if isinstance(output, AssistantLLMError):
                raise output
            if response_model is BIPlannerOutput:
                return output
            return response_model.model_validate(output(prompt) if callable(output) else output)

    planner_module = "app.services.agent.bi.orchestrator"
    monkeypatch.setattr(f"{planner_module}.team_model_credentials", lambda *_: ("unused", "unused", "unused"))
    monkeypatch.setattr(f"{planner_module}.team_output_mode", lambda *_: "json_object")
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=BIPlanner(transport=Transport()), executor=executor),
    )


def _display_blocks(ui):
    return [part for block in ui["blocks"] for part in (block["blocks"] if block["type"] == "composite" else [block])]


def _reply_and_replay_messages(client, text, *, version=None, request_id="req_coverage"):
    response = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": request_id,
            "expected_version": _open_version(client) if version is None else version,
            "text": text,
        },
    )
    assert response.status_code == 200
    reply = [m for m in response.json()["conversation"]["messages"] if m["role"] == "assistant"][-1]
    replay = next(m for m in _open_conversation(client)["messages"] if m["id"] == reply["id"])
    return reply, replay


def _reply_and_replay_blocks(client, text, **kwargs):
    for message in _reply_and_replay_messages(client, text, **kwargs):
        assert message["ui"]["schema_version"] == "crm.agent.ui.v1"
        yield _display_blocks(message["ui"])


def test_bi_missing_rate_is_disclosed_in_reply_and_replay(bi_client, monkeypatch):
    client, _db = bi_client
    signing = _contract_spec()
    plan = signing.model_copy(
        update={
            "metrics": [
                *signing.metrics,
                CRMMetric(key="contract_paid_amount", operator="sum", field="total_paid_amount"),
            ]
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=plan),
        {
            "purpose": "report",
            "targets": [
                {"metric_keys": ["contract_total_amount"], "filters": signing.filters},
                {
                    "metric_keys": ["payment_rate"],
                    "filters": [
                        {"field": "payment_date", "operator": "between", "value": ["2026-01-01", "2026-03-31"]},
                    ],
                },
            ],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "2026年第一季度的签约总额和按回款日期统计的回款率各是多少？"):
        values = _metric_values(blocks)
        assert values.get("contract_total_amount") == 180000.0
        assert any(b["type"] == "notice" and b["tone"] == "warning" and "回款率" in _notice_text([b]) for b in blocks)
        assert set(values) == {"contract_total_amount"}


def _metric_values(blocks):
    return {m["key"]: m["value"]["value"] for b in blocks if b["type"] == "metric_group" for m in b["metrics"]}


def _notice_text(blocks):
    """A notice's visible name and reason: the item name lives in the title."""
    return "\n".join(f"{b.get('title') or ''}\n{b['text']}" for b in blocks if b["type"] == "notice")


def _q1_window(field):
    return CRMFilter(field=field, operator="between", value=["2026-01-01", "2026-03-31"])


def _seed_receipt(db):
    db.add(
        PaymentPlan(
            id=31,
            team_id=1,
            contract_id=11,
            plan_number="PP-31",
            stage_name="首期",
            planned_amount=Decimal("180000"),
            due_date=date(2026, 3, 20),
            status=PaymentPlanStatus.PARTIAL,
        )
    )
    db.flush()
    db.add(
        PaymentRecord(
            id=41,
            team_id=1,
            payment_plan_id=31,
            record_number="PR-41",
            creator_id="2",
            actual_amount=Decimal("90000"),
            payment_date=date(2026, 3, 20),
            created_time=datetime(2026, 3, 20, 10),
            confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        )
    )
    db.commit()


def _confirmed_receipt_spec():
    key = "confirmed_payment_amount"
    return CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key=key, operator="sum", field="actual_amount")],
        projection=[key],
        filters=[_q1_window("payment_date")],
    )


@pytest.mark.parametrize("failure", ["planner-output", "extractor-output", "planner-timeout", "needs-choice", "denied"])
def test_bi_invalid_plan_recovery_requires_executable_report(bi_client, monkeypatch, failure):
    client, db = bi_client
    report = _signing_report_request()
    code = (
        AssistantFailureCode.UPSTREAM_TIMEOUT
        if failure == "planner-timeout"
        else AssistantFailureCode.MODEL_OUTPUT_INVALID
    )
    error = AssistantLLMError("structured inference failed", code=code)
    plan = error
    if failure == "extractor-output":
        report = error
        plan = BIPlannerOutput(mode="query", query_spec=_contract_spec())
    elif failure == "needs-choice":
        report = report.model_copy(update={"purpose": "clarify"})
    elif failure == "denied":
        monkeypatch.setattr("app.crud.permission.permission_crud.get_user_permissions", lambda *_args, **_kw: [])
    statements = []

    def runner(stmt, budget_ms):
        statements.append(stmt)
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    _install_bi_transport(monkeypatch, plan, report, executor=BIAnalyticsExecutor(runner=runner))
    for blocks in _reply_and_replay_blocks(client, "一季度签约总额是多少？"):
        if failure == "planner-output":
            assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
            assert not any(b["type"] == "error" for b in blocks)
        else:
            assert _metric_values(blocks) == {}
            assert any(b["type"] == "error" for b in blocks)
    assert len(statements) == (1 if failure == "planner-output" else 0)


def test_bi_merges_compatible_measures_before_using_either_slot(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    signing = _contract_spec()
    receipts = _confirmed_receipt_spec()
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            calls.append((spec, context.deadline_at))
            return await super().execute(spec, context)

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [
                BIRequestTarget.from_spec(signing),
                {"metric_keys": ["contract_count"], "filters": signing.filters},
                BIRequestTarget.from_spec(receipts),
            ],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约的合同总额、合同数及按回款日期的已确认回款金额"):
        assert _metric_values(blocks) == {
            "contract_total_amount": 180000.0,
            "contract_count": 1.0,
            "confirmed_payment_amount": 90000.0,
        }
        assert not any(b["type"] == "notice" and b["tone"] == "warning" for b in blocks)
    assert [[m.key for m in spec.metrics] for spec, _ in calls] == [
        ["contract_total_amount", "contract_count"],
        ["confirmed_payment_amount"],
    ]
    assert calls[0][1] == calls[1][1]


@pytest.mark.parametrize("first", ["planned-limit", "derived-limit", "isolated-limit", "upstream-timeout"])
def test_bi_only_an_independent_target_can_follow_query_local_limit(bi_client, monkeypatch, first):
    client, db = bi_client
    _seed_receipt(db)
    signing = _contract_spec()
    trend = signing.model_copy(
        update={
            "group_by": ["owner_id"],
            "top_n": 1,
            "time_field": "signing_date",
            "time_grain": "month",
        }
    )
    receipts = _confirmed_receipt_spec()
    code = "UPSTREAM_TIMEOUT" if first == "upstream-timeout" else "QUERY_LIMIT_EXCEEDED"
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            calls.append((spec, context.deadline_at))
            if spec.time_grain == "month":
                raise CRMQueryExecutionError(QueryError(code=code, message="query boundary", retryable=False))
            return await super().execute(spec, context)

    targets = [BIRequestTarget.from_spec(trend)]
    if first != "isolated-limit":
        targets.extend(
            [
                BIRequestTarget.from_spec(receipts),
                {
                    "metric_keys": ["contract_count"],
                    "filters": signing.filters,
                },
            ]
        )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(
            mode="query",
            query_spec=signing if first == "derived-limit" else trend,
        ),
        {"purpose": "report", "targets": targets},
        executor=Executor(),
    )
    question = "一季度签约金额按月、按负责人查首位"
    if len(targets) > 1:
        question += "，另查按回款日期的已确认回款金额和签约合同数"
    recover = first in {"planned-limit", "derived-limit"}
    for blocks in _reply_and_replay_blocks(client, question):
        if recover:
            assert _metric_values(blocks) == {"confirmed_payment_amount": 90000.0}
            notices = _notice_text(blocks)
            assert "超出查询上限" in notices
            assert "签约" in notices and "合同数" in notices
        else:
            assert _metric_values(blocks) == {}
            assert next(b for b in blocks if b["type"] == "error")["code"] == code
    assert [spec.resource for spec, _ in calls] == (["contract", "payment"] if recover else ["contract"])
    assert calls[0][0].top_n == 1
    assert all(deadline == calls[0][1] for _, deadline in calls)


@pytest.mark.parametrize("payment_revoked", [False, True], ids=["two-date-bases", "permission-changed"])
def test_bi_reopened_followup_keeps_both_date_bases_without_granting_access(bi_client, monkeypatch, payment_revoked):
    client, db = bi_client
    _seed_receipt(db)
    signing = _contract_spec()
    receipts = _confirmed_receipt_spec()
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(s) for s in (signing, receipts)],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约合同总额和按回款日期的已确认回款金额"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0, "confirmed_payment_amount": 90000.0}
    if payment_revoked:
        monkeypatch.setattr(
            "app.crud.permission.permission_crud.get_user_permissions",
            lambda *_args, **_kw: [
                SimpleNamespace(code="contract:view:all"),
            ],
        )

    def monthly(spec):
        return spec.model_copy(update={"time_grain": "month", "time_field": spec.filters[0].field})

    def extract_followup(prompt):
        history = prompt["prior_execution"]
        if isinstance(history, dict):
            history = [history]
        specs = [CRMQuerySpec.model_validate(item) for item in history]
        if payment_revoked:
            # A model can still propose a now-forbidden target; history cannot authorize it.
            specs = [signing, receipts]
        return {"purpose": "report", "targets": [BIRequestTarget.from_spec(monthly(spec)) for spec in specs]}

    prompts = []
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=monthly(signing)),
        extract_followup,
        prompts=prompts,
    )
    expected = {("signing_date", "contract_total_amount"): 180000.0}
    if not payment_revoked:
        expected["payment_date", "confirmed_payment_amount"] = 90000.0
    for blocks in _reply_and_replay_blocks(client, "把这两项都按月看", request_id="req_monthly_followup"):
        charts = [b for b in blocks if b["type"] == "chart"]
        assert {
            (chart["provenance"]["verify_route"]["query"]["time_field"], series["key"]): series["values"][-1]["value"]
            for chart in charts
            for series in chart["series"]
        } == expected
        assert all(
            [p["key"] for p in chart["points"]] == ["2026-01-01", "2026-02-01", "2026-03-01"] for chart in charts
        )
        assert any(b["type"] == "notice" and "已确认回款金额" in _notice_text([b]) for b in blocks) is payment_revoked
    extraction, planning = prompts
    assert extraction["confirmed_definitions"] == planning["active_analysis_context"]["locked_definitions"] == {}
    if payment_revoked:
        assert "confirmed_payment_amount" not in json.dumps(extraction["prior_execution"])
        assert "confirmed_payment_amount" not in json.dumps(planning["active_analysis_context"])


def test_bi_confirmed_payment_status_split_keeps_monthly_amounts_on_reopen(bi_client):
    client, db = bi_client
    _seed_receipt(db)
    # Registration and payment fall in different periods; the April payment must not leak into Q1.
    for record_id, paid, created, status, amount in (
        (42, date(2026, 2, 20), datetime(2026, 4, 1), PaymentConfirmationStatus.PENDING, 12000),
        (43, date(2026, 2, 25), datetime(2026, 4, 2), PaymentConfirmationStatus.CONFIRMED, 4000),
        (44, date(2026, 4, 2), datetime(2026, 3, 29), PaymentConfirmationStatus.PENDING, 7000),
    ):
        db.add(
            PaymentRecord(
                id=record_id,
                team_id=1,
                payment_plan_id=31,
                record_number=f"PR-{record_id}",
                creator_id="2",
                actual_amount=Decimal(amount),
                payment_date=paid,
                created_time=created,
                confirmation_status=status,
            )
        )
    db.commit()
    metric = "payment_amount_total"
    spec = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key=metric, operator="sum", field="actual_amount")],
        projection=[metric],
        filters=[_q1_window("payment_date")],
        time_field="payment_date",
        time_grain="month",
    )
    planner = _SequencePlanner(
        [BIPlannerOutput(mode="query", query_spec=spec)],
        requests=[BIRequest(purpose="report", targets=[BIRequestTarget.from_spec(spec)])],
    )
    executions = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, query, context):
            result = await super().execute(query, context)
            executions.append(result.executed_query)
            return result

    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner, executor=Executor()),
    )
    response = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_monthly_payment",
            "expected_version": _open_version(client),
            "text": "按月拆开看今年回款趋势",
        },
    )
    assert response.status_code == 200
    conversation = response.json()["conversation"]
    ui = conversation["messages"][-1]["ui"]
    chart = next(b for b in _display_blocks(ui) if b["type"] == "chart")
    assert [point["key"] for point in chart["points"]] == ["2026-01-01", "2026-02-01", "2026-03-01"]
    assert [v["value"] for v in chart["series"][0]["values"]] == [0.0, 16000.0, 90000.0]
    split = next(a for a in ui["suggested_actions"] if a["label"] == "按确认状态拆分")
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)

    response = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_payment_status_split",
            "expected_version": conversation["version"],
            "action_id": split["action_id"],
        },
    )
    assert response.status_code == 200
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    initial, executed = executions
    assert initial.group_by == []
    assert executed.group_by == ["confirmation_status"]
    assert executed.time_field == "payment_date" and executed.time_grain == "month"
    assert executed.filters == initial.filters

    reply = response.json()["conversation"]["messages"][-1]
    replay = next(m for m in _open_conversation(client)["messages"] if m["id"] == reply["id"])
    for message in (reply, replay):
        blocks = _display_blocks(message["ui"])
        table = next(b for b in blocks if b["type"] == "table")
        assert table["provenance"]["time_window"] == chart["provenance"]["time_window"]
        assert table["provenance"]["verify_route"]["query"]["time_field"] == "payment_date"
        assert "确认状态" in next(c["label"] for c in table["columns"] if c["key"] == "dim")
        assert [{cell["column_key"]: cell["value"]["value"] for cell in row["cells"]} for row in table["rows"]] == [
            {"dim": label, f"{metric}|CONFIRMED": confirmed, f"{metric}|PENDING": pending}
            for label, confirmed, pending in [
                ("2026-01", 0.0, 0.0),
                ("2026-02", 4000.0, 12000.0),
                ("2026-03", 90000.0, 0.0),
            ]
        ]
        assert not any(b["type"] == "notice" and b["tone"] == "warning" for b in blocks)


def test_bi_explicit_date_axis_is_not_rewritten_for_ratio(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    spec = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        filters=[_q1_window("payment_date")],
        projection=["payment_rate"],
        time_field="payment_date",
        time_grain="month",
        compare_period="mom",
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [
                {
                    "metric_keys": ["payment_rate"],
                    "filters": spec.filters,
                    "time_field": "payment_date",
                    "time_grain": "month",
                    "compare_period": "mom",
                }
            ],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "按回款日期看 2026 年一季度每月回款率及环比"):
        assert any(b["type"] == "notice" and b["tone"] == "warning" and "回款日期" in _notice_text([b]) for b in blocks)
        assert not any(b["type"] in {"chart", "metric_group", "table"} for b in blocks)


def test_bi_compatible_rate_is_supplemented_with_separate_registered_query(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    signing = _contract_spec()
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            calls.append((spec.resource, context))
            return await super().execute(spec, context)

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [
                {"metric_keys": ["contract_total_amount"], "filters": [_q1_window("signing_date")]},
                {"metric_keys": ["payment_rate"], "filters": [_q1_window("created_time")]},
            ],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "2026年一季度签约总额，以及按创建时间统计的回款率"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0, "payment_rate": 0.5}
        assert not any(b["type"] == "notice" and b["tone"] == "warning" for b in blocks)
    assert [resource for resource, _ in calls] == ["contract", "payment"]
    assert calls[0][1] is calls[1][1]


def test_bi_optional_query_failure_preserves_main_and_is_not_retried(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    signing = _contract_spec()
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            calls.append((spec.resource, context))
            if spec.resource == "payment":
                raise CRMQueryExecutionError(QueryError(code="UPSTREAM_TIMEOUT", message="timeout", retryable=True))
            return await super().execute(spec, context)

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [
                _signing_report_request().targets[0],
                {"metric_keys": ["payment_rate"], "filters": [_q1_window("created_time")]},
                {"metric_keys": ["confirmed_payment_amount"], "filters": [_q1_window("payment_date")]},
            ],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约总额、按创建时间的回款率和按回款日期的已确认金额"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
        notices = _notice_text(blocks)
        assert "回款率" in notices and "已确认回款金额" in notices
        assert not any(b["type"] == "error" for b in blocks)
    assert [resource for resource, _ in calls] == ["contract", "payment"]
    assert calls[0][1] is calls[1][1]


def test_bi_independent_comparisons_survive_combined_series_limit(bi_client, monkeypatch):
    client, _db = bi_client
    groups = [
        [
            CRMMetric(key="contract_total_amount", operator="sum", field="total_amount"),
            CRMMetric(key="contract_count", operator="count"),
            CRMMetric(key="contract_avg_amount", operator="avg", field="total_amount"),
        ],
        [
            CRMMetric(key="contract_paid_amount", operator="sum", field="total_paid_amount"),
            CRMMetric(key="dashboard_contract_amount", operator="sum", field="total_amount"),
            CRMMetric(key="dashboard_contract_count", operator="count"),
        ],
    ]
    specs = [
        _contract_spec().model_copy(
            update={
                "metrics": metrics,
                "projection": [m.key for m in metrics],
                "compare_period": "mom",
                "time_field": "signing_date",
            }
        )
        for metrics in groups
    ]
    oversized_plan = specs[0].model_copy(
        update={
            "metrics": [*groups[0], *groups[1]],
            "projection": [m.key for group in groups for m in group],
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=oversized_plan),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec) for spec in specs],
        },
    )
    expected = {
        "contract_total_amount": 180000.0,
        "contract_count": 1.0,
        "contract_avg_amount": 180000.0,
        "contract_paid_amount": 60000.0,
        "dashboard_contract_amount": 180000.0,
        "dashboard_contract_count": 1.0,
    }
    for blocks in _reply_and_replay_blocks(client, "按签约日期看一季度的合同金额、合同数等六项口径并环比"):
        tables = [b for b in blocks if b["type"] == "table"]
        assert len(tables) == 2
        values = {c["column_key"]: c["value"]["value"] for b in tables for c in b["rows"][0]["cells"]}
        assert {key: values[key] for key in expected} == expected
        assert all(f"{key}__mom" in values for key in expected)
        assert not any(b["type"] == "notice" and b["tone"] == "warning" for b in blocks)


def test_bi_denied_ratio_keeps_independently_answerable_payment_amount(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code="payment:view:all")],
    )
    window = [_q1_window("created_time")]
    keys = ["confirmed_payment_amount", "payment_rate"]
    plan = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key=key, operator="sum", field="actual_amount") for key in keys],
        filters=window,
        projection=keys,
    )
    prompts = []
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=plan),
        {
            "purpose": "report",
            "targets": [{"metric_keys": keys, "filters": window}],
        },
        prompts=prompts,
    )
    for blocks in _reply_and_replay_blocks(client, "按创建日期看一季度已确认回款金额和回款率"):
        assert _metric_values(blocks) == {"confirmed_payment_amount": 90000.0}
        assert any(b["type"] == "notice" and "回款率" in _notice_text([b]) for b in blocks)
    assert len(prompts) == 2
    for prompt in prompts:
        catalog = {theme["resource"]: theme for theme in prompt["semantic_catalog"]}
        assert set(catalog) == {"payment", "payment_plan"}
        assert not catalog["payment"]["derived_metrics"]
        assert not any(d["key"].startswith("contract.") for d in catalog["payment_plan"]["dimensions"])


@pytest.mark.parametrize(
    "sorts",
    [
        [{"field": "owner_id", "direction": "asc"}],
        [{"field": "contract_total_amount", "direction": "desc"}, {"field": "owner_id", "direction": "desc"}],
    ],
    ids=["group-key", "secondary-sort"],
)
def test_bi_explicit_unsupported_group_order_is_not_replaced_by_metric_order(bi_client, monkeypatch, sorts):
    client, _db = bi_client
    spec = CRMQuerySpec.model_validate(
        {
            **_contract_spec().model_dump(),
            "group_by": ["owner_id"],
            "top_n": 1,
            "sorts": sorts,
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [
                {
                    "metric_keys": ["contract_total_amount"],
                    "filters": spec.filters,
                    "group_by": spec.group_by,
                    "top_n": 1,
                    "sorts": spec.sorts,
                }
            ],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "按指定的负责人排序取第一位，查一季度合同金额"):
        assert not any(b["type"] in {"chart", "metric_group", "table"} for b in blocks)
        assert any(
            b["type"] == "notice" and "负责人" in _notice_text([b]) and "排序" in _notice_text([b]) for b in blocks
        )


@pytest.mark.parametrize("drift", [False, True], ids=["equivalent", "executed-axis-drift"])
def test_bi_equivalent_target_executes_once_and_rejects_actual_drift(bi_client, monkeypatch, drift):
    client, _db = bi_client
    plan = _contract_spec().model_copy(
        update={
            "filters": [
                *_contract_spec().filters,
                CRMFilter(field="status", operator="eq", value=ContractStatus.EFFECTIVE),
            ]
        }
    )
    target = BIRequestTarget(
        metric_keys=["contract_total_amount"],
        filters=[
            _q1_window("signing_date"),
            CRMFilter(field="status", operator="in", value=[ContractStatus.EFFECTIVE]),
        ],
    )
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            calls.append(spec)
            if not drift:
                return await super().execute(spec, context)
            # Real query with the wrong date field; the result is still nonempty.
            return await super().execute(
                spec.model_copy(
                    update={
                        "filters": [
                            flt.model_copy(update={"field": "created_time"}) if flt.field == "signing_date" else flt
                            for flt in spec.filters
                        ]
                    }
                ),
                context,
            )

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=plan),
        {
            "purpose": "report",
            "targets": [target],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约日期范围内的生效合同金额"):
        if drift:
            assert not any(b["type"] in {"chart", "metric_group", "table"} for b in blocks)
            # An unverifiable execution stays a limitation; it is not called an unanswerable request.
            assert not any(b["type"] == "notice" and b.get("title", "").startswith("没有回答：") for b in blocks)
            assert any(
                b["type"] == "notice" and "签约日期" in b["text"] and "未能按所请求的口径提供" in b["text"]
                for b in blocks
            )
        else:
            assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
            assert not any(b["type"] == "notice" and b["tone"] == "warning" for b in blocks)
    assert len(calls) == 1
    assert next(f.operator for f in calls[0].filters if f.field == "status") == "eq"


def test_bi_missing_result_does_not_retry_an_equivalent_merge(bi_client, monkeypatch):
    client, _db = bi_client
    spec = _contract_spec()
    count = CRMMetric(key="contract_count", operator="count", field=None)
    plan = spec.model_copy(update={"metrics": [*spec.metrics, count], "projection": [spec.metrics[0].key, count.key]})
    submitted = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, candidate, context):
            submitted.append(candidate)
            if len(submitted) == 1:
                candidate = candidate.model_copy(
                    update={"filters": [flt.model_copy(update={"field": "created_time"}) for flt in candidate.filters]}
                )
            return await super().execute(candidate, context)

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=plan),
        {
            "purpose": "report",
            "targets": [{"metric_keys": [m.key], "filters": spec.filters} for m in plan.metrics],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "按签约日期看一季度合同金额和合同数"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
        assert any(b["type"] == "notice" and "合同数" in _notice_text([b]) for b in blocks)
    assert [[metric.key for metric in spec.metrics] for spec in submitted] == [
        ["contract_total_amount", "contract_count"],
        ["contract_total_amount"],
    ]


@pytest.mark.parametrize("case", ["sum", "avg", "trend", "trend_avg"])
def test_bi_prior_numeric_values_survive_missing_current_observations(bi_client, monkeypatch, case):
    client, _db = bi_client
    metric = (
        CRMMetric(key="contract_avg_amount", operator="avg", field="total_amount")
        if case in {"avg", "trend_avg"}
        else _contract_spec().metrics[0]
    )
    spec = _contract_spec().model_copy(
        update={
            "metrics": [metric],
            "projection": [metric.key],
            "filters": [CRMFilter(field="signing_date", operator="between", value=["2026-04-01", "2026-04-30"])],
            "time_field": "signing_date",
            "time_grain": "month" if case.startswith("trend") else None,
            "compare_period": "mom",
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [
                {
                    "metric_keys": [metric.key],
                    "filters": spec.filters,
                    "time_field": "signing_date",
                    "time_grain": spec.time_grain,
                    "compare_period": "mom",
                }
            ],
        },
    )
    reply, replay = _reply_and_replay_messages(client, "按签约日期对比四月和三月的合同金额")
    assert reply["ui"] == replay["ui"] and reply["text"] == replay["text"]
    for message in (reply, replay):
        blocks = _display_blocks(message["ui"])
        if case == "trend":
            assert any(b["type"] == "notice" and "本期" in b["title"] for b in blocks)
            chart = next(b for b in blocks if b["type"] == "chart")
            prior = next(series for series in chart["series"] if series["role"] == "comparison")
            assert chart["points"][0]["key"] == "2026-04-01"
            assert chart["series"][0]["values"][0]["value"] == 0.0
            assert prior["values"][0]["value"] == 180000.0
        elif case == "trend_avg":
            assert any(b["type"] == "notice" and "本期" in b["title"] for b in blocks)
            assert not any(b["type"] == "chart" for b in blocks)  # Renderer would plot null at zero.
            table = next(b for b in blocks if b["type"] == "table")
            [row] = table["rows"]
            cells = {cell["column_key"]: cell["value"]["value"] for cell in row["cells"]}
            assert cells == {"dim": "2026-04", metric.key: None, f"{metric.key}__mom": 180000.0}
        else:
            table = next(b for b in blocks if b["type"] == "table")
            cells = {cell["column_key"]: cell["value"] for cell in table["rows"][0]["cells"]}
            assert cells[f"{metric.key}__mom"]["value"] == 180000.0
            assert not any(b["type"] == "notice" and "本期暂无" in b["title"] for b in blocks)
            if case == "avg":
                assert cells[metric.key]["value"] is None
                assert f"delta__{metric.key}" not in cells
            else:
                assert cells[metric.key]["value"] == 0.0
                assert cells[f"delta__{metric.key}"]["display"] == "-100.0%"
            labels = {col["key"]: col["label"] for col in table["columns"]}
            for key, cell in cells.items():
                if key != "dim":
                    assert f"{labels[key]}：{cell['display'] or '暂无可计算值'}" in message["text"]
        assert not any(b["type"] == "notice" and "未能" in b["text"] for b in blocks)


@pytest.mark.parametrize("resource", ["contract", "payment"], ids=["local", "dotted"])
def test_bi_current_rank_never_exposes_customers_outside_customer_scope(bi_client, monkeypatch, resource):
    client, db = bi_client
    if resource == "payment":
        _seed_receipt(db)
    db.get(Customer, 1).owner_id = "99"
    db.commit()
    grants = {f"{resource}:view:all", "contract:view:all", "customer:view:own"}
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code=code) for code in grants],
    )
    spec = (
        _contract_spec()
        if resource == "contract"
        else CRMQuerySpec(
            resource="payment",
            metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
            projection=["confirmed_payment_amount"],
            filters=[_q1_window("payment_date")],
        )
    )
    returned_ranks = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, query, context):
            result = await super().execute(query, context)
            if query.group_by:
                returned_ranks.append(result)
            return result

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "attribution",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
        executor=Executor(),
    )
    amount = 180000.0 if resource == "contract" else 90000.0
    prompt = "一季度签约总额和客户贡献" if resource == "contract" else "一季度已确认回款金额和客户贡献"
    for blocks in _reply_and_replay_blocks(client, prompt):
        assert _metric_values(blocks) == {spec.metrics[0].key: amount}
        rendered = json.dumps(blocks, ensure_ascii=False)
        assert "阿尔法科技" not in rendered and "cust_alpha" not in rendered
        assert not any(b["type"] == "table" for b in blocks)
        assert any(b["type"] == "notice" and "贡献" in b["text"] for b in blocks)
        steps = next(b["items"] for b in blocks if b["type"] == "process")
        assert {step["key"]: step["status"] for step in steps} == {
            "quant_primary": "COMPLETED",
            "quant_drilldown": "FAILED",
            "qual_activities": "SKIPPED",
            "synthesize": "SKIPPED",
        }
    [rank] = returned_ranks
    assert rank.executed_query.group_by == ["customer" if resource == "contract" else "contract.customer"]
    assert any(
        bucket.entity_ref and bucket.entity_ref.public_id == "cust_alpha"
        for series in rank.series
        for bucket in series.buckets
    )


def test_bi_customer_table_answer_never_runs_a_rank_that_cannot_be_shown(bi_client, monkeypatch):
    client, _db = bi_client
    spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_paid_amount", operator="sum", field="total_paid_amount")],
        projection=["customer", "contract_paid_amount"],
        group_by=["customer"],
        time_field="signing_date",
        compare_period="previous_period",
        filters=[_q1_window("signing_date")],
    )
    calls = []

    class Executor(BIAnalyticsExecutor):
        async def execute(self, query, context):
            calls.append(query)
            return await super().execute(query, context)

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "attribution",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "一季度各客户的已回款金额为什么变化？哪些客户影响了回款？"):
        notices = "\n".join(b["text"] for b in blocks if b["type"] == "notice")
        assert any(b["type"] == "table" for b in blocks)
        assert "缺少与对比口径一致的两期客户数据" in notices
        # The customer table occupies the display slot; a hidden rank must not spend a query or
        # leave its own truncation notice behind.
        assert "仅供参考" not in notices and "已截断" not in notices
    assert [(query.group_by, query.compare_period) for query in calls] == [(["customer"], "previous_period")]


def test_bi_omitted_chart_series_is_disclosed_after_serialization(bi_client, monkeypatch):
    from app.services.agent.ui.composer import AgentUIComposer
    from app.services.agent.ui.schemas import ChartBlock

    client, _db = bi_client
    spec = _contract_spec().model_copy(
        update={
            "projection": ["contract_total_amount", "signing_date"],
            "time_field": "signing_date",
            "time_grain": "month",
            "compare_period": "mom",
        }
    )
    compose = AgentUIComposer.compose_bi_result

    def without_prior(self, orchestration):
        composition = compose(self, orchestration)
        composition.body.blocks = [
            block.model_copy(update={"series": [series for series in block.series if series.role != "comparison"]})
            if isinstance(block, ChartBlock)
            else block
            for block in composition.body.blocks
        ]
        return composition

    monkeypatch.setattr(AgentUIComposer, "compose_bi_result", without_prior)
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "看 2026 年一季度每月签约金额及环比"):
        chart = next(b for b in blocks if b["type"] == "chart")
        assert [s["key"] for s in chart["series"]] == ["contract_total_amount"]
        assert chart["points"][-1]["key"] == "2026-03-01"
        assert chart["series"][0]["values"][-1]["value"] == 180000.0
        assert any(b["type"] == "notice" and "合同金额的部分对比数据未能展示" in b["text"] for b in blocks)


@pytest.mark.parametrize("grouped", [False, True], ids=["same-unit", "grouped"])
def test_bi_comparative_trends_keep_all_primary_and_prior_cells(bi_client, monkeypatch, grouped):
    client, _db = bi_client
    measures = ["contract_total_amount", "contract_paid_amount"]
    spec = _contract_spec().model_copy(
        update={
            "metrics": [
                CRMMetric(key=measures[0], operator="sum", field="total_amount"),
                CRMMetric(key=measures[1], operator="sum", field="total_paid_amount"),
            ],
            "projection": measures,
            "group_by": ["owner_id"] if grouped else [],
            "time_field": "signing_date",
            "time_grain": "month",
            "compare_period": "mom",
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "一季度每月签约金额、合同已回款金额及环比"):
        table = next(b for b in blocks if b["type"] == "table")
        march = {c["column_key"]: c["value"]["value"] for c in table["rows"][-1]["cells"]}
        if grouped:
            assert {k: v for k, v in march.items() if k != "dim"} == {
                f"{measures[0]}|2": 180000.0,
                f"{measures[0]}|2|mom": 0.0,
                f"{measures[1]}|2": 60000.0,
                f"{measures[1]}|2|mom": 0.0,
            }
            assert any(b["type"] == "notice" and "仅覆盖本期返回的分组" in b["text"] for b in blocks)
        else:
            assert {k: v for k, v in march.items() if k != "dim"} == {
                measures[0]: 180000.0,
                f"{measures[0]}__mom": 0.0,
                measures[1]: 60000.0,
                f"{measures[1]}__mom": 0.0,
            }
        assert not any(b["type"] == "notice" and "未能展示" in b["text"] for b in blocks)


@pytest.mark.parametrize("executor_output", ["complete", "missing-prior", "reordered-priors"])
def test_bi_long_group_keys_keep_only_provable_prior_series(bi_client, monkeypatch, executor_output):
    client, db = bi_client
    city = "X" * 22
    db.get(Customer, 1).city = city
    # The compiler keeps the group token but hashes both keys of a long stage; the short stage
    # stays recoverable, so one result mixes both key families.
    for i, stage, month, amount in (
        (1, "A" * 90, 3, 300),
        (2, "A" * 90, 2, 120),
        (3, "B" * 90, 3, 200),
        (4, "B" * 90, 2, 80),
        (5, "C", 3, 50),
        (6, "C", 2, 20),
    ):
        db.add(
            Opportunity(
                team_id=1,
                customer_id=1,
                opportunity_number=f"TEST-TREND-{i}",
                opportunity_name=f"商机 {i}",
                current_stage_name=stage,
                total_amount=Decimal(amount),
                user_count=1,
                unit_price=Decimal(amount),
                license_type="SUBSCRIPTION",
                purchase_type="NEW",
                expected_closing_date=date(2026, month, 10),
                owner_id="2",
                creator_id="2",
                created_time=datetime(2026, month, 10, 10),
            )
        )
    db.commit()
    metric = "opportunity_total_amount"
    spec = CRMQuerySpec(
        resource="opportunity",
        projection=[metric],
        metrics=[CRMMetric(key=metric, operator="sum", field="total_amount")],
        group_by=["current_stage_name", "customer.city"],
        time_field="created_time",
        time_grain="month",
        compare_period="mom",
        filters=[CRMFilter(field="created_time", operator="between", value=["2026-03-01", "2026-03-31"])],
    )

    class Executor(BIAnalyticsExecutor):
        async def execute(self, spec, context):
            result = await super().execute(spec, context)
            assert len(result.series) == 6 and sum(s.key.startswith("h_") for s in result.series) == 4
            if executor_output == "missing-prior":
                return result.model_copy(update={"series": result.series[:-1]})
            if executor_output == "reordered-priors":
                return result.model_copy(update={"series": [*result.series[:3], *reversed(result.series[3:])]})
            return result

    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
        executor=Executor(),
    )
    for blocks in _reply_and_replay_blocks(client, "按当前阶段和客户城市拆分三月商机金额，按月并环比"):
        table = next(b for b in blocks if b["type"] == "table")
        labels = {col["key"]: col["label"] for col in table["columns"] if col["key"] != "dim"}
        values = {
            labels[c["column_key"]]: c["value"]["value"] for c in table["rows"][0]["cells"] if c["column_key"] in labels
        }
        a, b = f"{'A' * 90} / {city} · 商机金额", f"{'B' * 90} / {city} · 商机金额"
        c = f"C / {city} · 商机金额"
        expected = {a: 300.0, b: 200.0, c: 50.0}
        if executor_output == "complete":
            expected.update({f"{a}（对比）": 120.0, f"{b}（对比）": 80.0, f"{c}（对比）": 20.0})
        elif executor_output == "reordered-priors":
            # Order no longer proves the hashed pairs; a recoverable key still proves its own.
            expected[f"{c}（对比）"] = 20.0
        assert values == expected
        assert any(b["type"] == "notice" and "部分对比数据未能展示" in b["text"] for b in blocks) is (
            executor_output != "complete"
        )


def test_bi_serialized_wrong_category_action_is_withheld_without_losing_result(bi_client, monkeypatch):
    from app.services.agent.ui.composer import AgentUIComposer
    from app.services.agent.ui.schemas import ChartBlock

    client, db = bi_client
    spec = _contract_spec().model_copy(update={"group_by": ["status"]})
    compose = AgentUIComposer.compose_bi_result
    removed = []
    queries = []

    def runner(stmt, budget_ms):
        queries.append(stmt)
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    def replace_action(self, orchestration):
        composition = compose(self, orchestration)
        chart = next(b for b in composition.body.blocks if isinstance(b, ChartBlock))
        [category] = chart.categories
        removed.append(orchestration.drilldown_action_ids[category.key])
        chart.categories = [category.model_copy(update={"drilldown_action_id": "ref_wrong_category"})]
        return composition

    monkeypatch.setattr(AgentUIComposer, "compose_bi_result", replace_action)
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
        executor=BIAnalyticsExecutor(runner=runner),
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约金额按状态拆分"):
        chart = next(b for b in blocks if b["type"] == "chart")
        assert chart["series"][0]["values"][0]["value"] == 180000.0
        assert chart["categories"][0].get("drilldown_action_id") is None
        assert chart.get("drilldown_action_template") is None
    before = len(queries)
    response = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_removed_drilldown",
            "expected_version": _open_version(client),
            "action_id": removed[0],
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ACTION_INVALID"
    assert before > 0 and len(queries) == before


def test_bi_display_cap_keeps_verified_chart_and_limitations(bi_client, monkeypatch):
    from app.services.agent.ui.composer import AgentUIComposer
    from app.services.agent.ui.schemas import TextBlock

    client, db = bi_client
    spec = _contract_spec().model_copy(update={"group_by": ["status"]})
    compose = AgentUIComposer.compose_bi_result
    issued_ids = set()
    prompts = []
    queries = []

    def runner(stmt, budget_ms):
        queries.append(stmt)
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    def overfilled_composition(self, orchestration):
        composition = compose(self, orchestration)
        issued_ids.update(orchestration.drilldown_action_ids.values())
        parts = [TextBlock(id=f"b_extra_{i}", type="text", format="plain", text=f"补充说明 {i}") for i in range(28)]
        return composition.__class__(
            body=composition.body.model_copy(update={"blocks": [*parts, *composition.body.blocks]}),
            content=composition.content,
        )

    monkeypatch.setattr(AgentUIComposer, "compose_bi_result", overfilled_composition)
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [
                BIRequestTarget.from_spec(spec),
                {
                    "metric_keys": ["payment_rate"],
                    "filters": [_q1_window("payment_date").model_dump(mode="json")],
                },
            ],
        },
        executor=BIAnalyticsExecutor(runner=runner),
        prompts=prompts,
    )
    response = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_cap_chart",
            "expected_version": _open_version(client),
            "text": "一季度签约金额按状态拆分，同时看按回款日期的回款率",
        },
    )
    assert response.status_code == 200
    reply = response.json()["conversation"]["messages"][-1]
    reopened = next(message for message in _open_conversation(client)["messages"] if message["id"] == reply["id"])
    assert reply["ui"] == reopened["ui"]
    assert reply["text"] == reopened["text"]
    [action_id] = issued_ids
    for message in (reply, reopened):
        blocks = _display_blocks(message["ui"])
        chart = next(block for block in blocks if block["type"] == "chart")
        assert chart["series"][0]["values"][0]["value"] == 180000.0
        assert chart["categories"][0]["drilldown_action_id"] == action_id
        assert any(b["type"] == "notice" and "回款率" in _notice_text([b]) for b in blocks)
        assert "回款率" in message["text"] and "补充说明 27" not in message["text"]
    before = len(queries)
    refined = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_visible_drilldown",
            "expected_version": _open_version(client),
            "action_id": action_id,
        },
    )
    assert refined.status_code == 200
    assert len(prompts) == 2
    # An entity drilldown can also resolve labels with a separate read-only SELECT.
    assert sum("GROUP BY" in stmt.compile().string for stmt in queries[before:]) == 1


def test_bi_only_projected_suggestions_are_executable(bi_client, monkeypatch):
    from app.services.agent.bi import orchestrator as bi

    client, db = bi_client
    build_actions = bi.build_refinement_actions
    offered_ids = []
    prompts = []
    queries = []

    def runner(stmt, budget_ms):
        queries.append(stmt)
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    def issue_more_actions(*args, **kwargs):
        suggested, issued, drilldowns, template = build_actions(*args, **kwargs)
        first = suggested[0]
        record = issued[first.action_id]
        for i in range(6 - len(suggested)):
            action_id = f"{first.action_id}_{i}"
            suggested.append(first.model_copy(update={"action_id": action_id}))
            issued[action_id] = record.model_copy(update={"action_id": action_id})
        offered_ids[:] = [action.action_id for action in suggested]
        return [first, *suggested], issued, drilldowns, template

    monkeypatch.setattr(bi, "build_refinement_actions", issue_more_actions)
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=_contract_spec()),
        _signing_report_request().model_dump(mode="json"),
        executor=BIAnalyticsExecutor(runner=runner),
        prompts=prompts,
    )
    response = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_cap_suggestions",
            "expected_version": _open_version(client),
            "text": "一季度签约金额",
        },
    )
    assert response.status_code == 200
    reply = response.json()["conversation"]["messages"][-1]
    reopened = next(message for message in _open_conversation(client)["messages"] if message["id"] == reply["id"])
    for message in (reply, reopened):
        assert [a["action_id"] for a in message["ui"]["suggested_actions"]] == offered_ids[:5]
        assert _metric_values(_display_blocks(message["ui"])) == {"contract_total_amount": 180000.0}
        metadata = message["ui"]["metadata"]
        assert isinstance(metadata["analysis_context_chips"], list)
    before = len(queries)
    omitted = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_omitted_suggestion",
            "expected_version": _open_version(client),
            "action_id": offered_ids[5],
        },
    )
    assert omitted.status_code == 409
    assert omitted.json()["detail"]["code"] == "ACTION_INVALID"
    assert len(queries) == before and len(prompts) == 2


def test_bi_many_disclosures_survive_with_metrics_in_reply_and_reopen(bi_client, monkeypatch):
    from app.services.agent.ui import _bi_evidence

    client, _db = bi_client
    audit = _bi_evidence.audit_bi_blocks
    limitations = tuple(f"测试限制 {number:02d}：" + "说明" * 600 for number in range(40))

    def with_many_limitations(result, blocks):
        retained, notices = audit(result, blocks)
        return retained, (*notices, *limitations, limitations[0])

    monkeypatch.setattr(_bi_evidence, "audit_bi_blocks", with_many_limitations)
    _install_bi_transport(
        monkeypatch, BIPlannerOutput(mode="query", query_spec=_contract_spec()), _signing_report_request()
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约金额"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
        text = "\n".join(b["text"] for b in blocks if b["type"] == "notice")
        assert all(text.count(limitation) == 1 for limitation in limitations)


@pytest.mark.parametrize("via_refinement", [False, True], ids=["text", "confirmed-action"])
def test_bi_top_category_comparison_does_not_treat_hidden_prior_group_as_zero(bi_client, monkeypatch, via_refinement):
    client, db = bi_client
    original = db.get(Contract, 11)
    for contract_id, signed, owner_id, amount in ((12, date(2026, 2, 10), "2", 100), (13, date(2026, 2, 11), "7", 200)):
        db.add(
            Contract(
                id=contract_id,
                team_id=1,
                customer_id=1,
                opportunity_id=10,
                contract_number=f"HT-{contract_id}",
                contract_name=f"测试合同{contract_id}",
                user_count=1,
                total_amount=Decimal(amount),
                status=ContractStatus.EFFECTIVE,
                license_type=original.license_type,
                standard_unit_price=original.standard_unit_price,
                signing_date=signed,
                created_time=datetime.combine(signed, datetime.min.time()),
                owner_id=owner_id,
                creator_id=original.creator_id,
            )
        )
    db.commit()
    spec = _contract_spec().model_copy(
        update={
            "group_by": ["owner_id"],
            "top_n": 1,
            "time_field": "signing_date",
            "compare_period": None if via_refinement else "previous_period",
            "filters": [CRMFilter(field="signing_date", operator="between", value=["2026-03-01", "2026-03-31"])],
        }
    )
    prompts = []
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
        prompts=prompts,
    )
    question = "按签约日期看三月排名第一的负责人的合同金额"
    if via_refinement:
        initial = client.post(
            "/api/v1/assistant/conversation/messages",
            json={
                "client_request_id": "req_top_owner",
                "expected_version": _open_version(client),
                "text": question,
            },
        )
        assert initial.status_code == 200
        conversation = initial.json()["conversation"]
        compare = next(
            a for a in conversation["messages"][-1]["ui"]["suggested_actions"] if a["label"] == "对比上一周期"
        )
        response = client.post(
            "/api/v1/assistant/conversation/refinement",
            json={
                "client_request_id": "req_top_owner_compare",
                "expected_version": conversation["version"],
                "action_id": compare["action_id"],
            },
        )
        assert response.status_code == 200
        reply = response.json()["conversation"]["messages"][-1]
        reopen = next(m for m in _open_conversation(client)["messages"] if m["id"] == reply["id"])
        displays = (_display_blocks(message["ui"]) for message in (reply, reopen))
    else:
        displays = _reply_and_replay_blocks(client, f"{question}，并对比上一周期")
    for blocks in displays:
        chart = next(b for b in blocks if b["type"] == "chart")
        assert chart["series"][0]["values"][0]["value"] == 180000.0
        assert [s["role"] for s in chart["series"]] == ["primary"]
        assert any(b["type"] == "notice" and "上期分组" in b["text"] for b in blocks)
    assert len(prompts) == 2


@pytest.mark.parametrize("owner", ["2", 2], ids=["typed-equality", "coerced-equality"])
def test_bi_categorical_prior_zero_requires_a_proven_group_bound(bi_client, monkeypatch, owner):
    client, _db = bi_client
    key = "contract_count"
    spec = _contract_spec().model_copy(
        update={
            "metrics": [CRMMetric(key=key, operator="count")],
            "projection": [key],
            "group_by": ["owner_id"],
            "top_n": 1,
            "time_field": "signing_date",
            "compare_period": "previous_period",
            "filters": [
                CRMFilter(field="signing_date", operator="between", value=["2026-03-01", "2026-03-31"]),
                CRMFilter(field="owner_id", operator="eq", value=owner),
            ],
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
    )
    proves_bound = isinstance(owner, str)
    for blocks in _reply_and_replay_blocks(client, "指定负责人三月签约合同数，并对比上一周期"):
        chart = next(b for b in blocks if b["type"] == "chart")
        expected = [("primary", 1.0), ("comparison", 0.0)] if proves_bound else [("primary", 1.0)]
        assert [(s["role"], s["values"][0]["value"]) for s in chart["series"]] == expected
        assert any(b["type"] == "notice" and "上期分组" in b["text"] for b in blocks) is not proves_bound


def test_bi_single_legal_clarification_option_is_not_a_card_but_a_named_item_with_a_way_forward(bi_client, monkeypatch):
    client, db = bi_client
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code="contract:view:all")],
    )
    blocked = CRMQuerySpec(
        resource="payment_plan",
        metrics=[CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")],
        projection=["overdue_amount"],
    )
    plan = BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title="确认业绩口径",
            prompt="要查询哪种业绩？",
            options=[
                BIClarificationOption(
                    value="signed",
                    label="合同签约金额",
                    locked_definition="合同签约金额",
                    query_spec=_contract_spec(),
                ),
                BIClarificationOption(
                    value="overdue", label="逾期金额", locked_definition="逾期金额", query_spec=blocked
                ),
            ],
        ),
    )
    queries = []

    def runner(stmt, budget_ms):
        queries.append(stmt)
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    _install_bi_transport(
        monkeypatch,
        plan,
        {"purpose": "clarify", "targets": []},
        executor=BIAnalyticsExecutor(runner=runner),
    )
    for blocks in _reply_and_replay_blocks(client, "看看 2026 年一季度的业绩"):
        text = json.dumps(blocks, ensure_ascii=False)
        # One executable candidate is not a choice: no card and no option-less "please confirm" sentence.
        assert not any(b["type"] in {"chart", "metric_group", "table", "interaction"} for b in blocks)
        assert "尚未执行查询" not in text and "目前只有" not in text and "请先确认分析口径" not in text
        notice = next(b for b in blocks if b["type"] == "notice")
        assert notice["title"].endswith("看看 2026 年一季度的业绩")
        assert "有几种统计口径" in notice["text"]
        # The executable candidate is offered, plus a server-derived sibling so there are two ways forward;
        # the blocked one never appears.
        assert [action["label"] for action in notice["actions"]] == ["合同签约金额", "合同金额按合同金额段"]
        assert "逾期金额" not in text
    assert queries == []


def test_bi_original_question_wins_over_attachment_text_in_reply_and_replay(bi_client, monkeypatch, tmp_path):
    client, _db = bi_client
    attachment_text = "截图里的指标是合同数量。"
    count_target = BIRequestTarget(metric_keys=["contract_count"], filters=[_q1_window("signing_date")])
    count_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_count", operator="count")],
        projection=["contract_count"],
        filters=[_q1_window("signing_date")],
    )

    class Planner(_SequencePlanner):
        async def extract_request(self, db, *, text, **kwargs):
            if attachment_text in text:
                return BIRequest(purpose="report", targets=[count_target])
            return await super().extract_request(db, text=text, **kwargs)

    class Vision:
        async def extract(self, _db, **_kwargs):
            return attachment_text

    monkeypatch.setattr(api, "file_storage_service", FileStorageService(base_dir=str(tmp_path)))
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(
            planner=Planner(
                [BIPlannerOutput(mode="query", query_spec=count_spec)],
                requests=[_signing_report_request()],
            )
        ),
        vision_extractor=Vision(),
    )
    upload = client.post(
        "/api/v1/assistant/attachments",
        files={"file": ("report.png", b"\x89PNG\r\n\x1a\n" + bytes(32), "image/png")},
    )
    assert upload.status_code == 200
    response = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_bi_attachment",
            "expected_version": _open_version(client),
            "text": "2026年一季度签约总金额是多少？",
            "attachments": [upload.json()],
        },
    )
    assert response.status_code == 200
    for conversation in (response.json()["conversation"], _open_conversation(client)):
        blocks = _display_blocks(conversation["messages"][-1]["ui"])
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}


def test_bi_s5_clarification_submission_freezes_card(bi_client):
    client, db = bi_client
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
    planner = _SequencePlanner([clarify_out], requests=[BIRequest(purpose="clarify", targets=[])])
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
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    version = resp1.json()["conversation"]["version"]
    msg1 = [m for m in resp1.json()["conversation"]["messages"] if m["role"] == "assistant"][-1]
    interaction = next(b for b in msg1["ui"]["blocks"] if b["type"] == "interaction")
    assert interaction["state"] == "ACTIVE"
    submit_action_id = interaction["submit_action_id"]
    assert submit_action_id

    # Submit the clarification without either model stage.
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
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    assistant_msgs = [m for m in resp2.json()["conversation"]["messages"] if m["role"] == "assistant"]
    assert len(assistant_msgs) == 2

    # First assistant message's clarification card is now frozen as SUBMITTED without submit_action_id
    frozen_interaction = next(b for b in assistant_msgs[0]["ui"]["blocks"] if b["type"] == "interaction")
    assert frozen_interaction["state"] == "SUBMITTED"
    assert frozen_interaction["submit_action_id"] is None
    assert frozen_interaction["submitted_values"] == {"choice": "contract_amount"}

    # Second assistant message has the analytics result
    assert any(b["type"] == "metric_group" for b in assistant_msgs[1]["ui"]["blocks"])

    replay = _open_conversation(client)
    version = replay["version"]
    stored_msg = next(m for m in replay["messages"] if m["id"] == msg1["id"])
    stored_interaction = next(b for b in stored_msg["ui"]["blocks"] if b["type"] == "interaction")
    assert stored_interaction["state"] == "SUBMITTED"
    assert stored_interaction["submit_action_id"] is None
    assert stored_interaction["submitted_values"] == {"choice": "contract_amount"}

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

    unknown = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_clarify_unknown",
            "expected_version": _open_version(client),
            "submit_action_id": "clarify_nonexistent",
            "value": "contract_amount",
        },
    )
    assert unknown.status_code == 409
    assert unknown.json()["detail"]["code"] == "ACTION_INVALID"
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)

    pending = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_clarify_unselected",
            "expected_version": _open_version(client),
            "text": "再看看一季度业绩",
        },
    )
    assert pending.status_code == 200
    pending_msg = pending.json()["conversation"]["messages"][-1]
    pending_interaction = next(b for b in pending_msg["ui"]["blocks"] if b["type"] == "interaction")
    assert pending_interaction["state"] == "ACTIVE"
    assert pending_interaction["submit_action_id"]

    # Seed the historical unselected state; there is no unselected-freeze endpoint.
    entry = db.query(AssistantConversationEntry).filter_by(client_request_id="req_clarify_unselected").one()
    entry.command_json = {
        **entry.command_json,
        "query_ui": {**entry.command_json["query_ui"], "clarification_frozen": True},
    }
    db.commit()

    replay = _open_conversation(client)
    stored_msg = next(m for m in replay["messages"] if m["id"] == pending_msg["id"])
    stored_interaction = next(b for b in stored_msg["ui"]["blocks"] if b["type"] == "interaction")
    assert stored_interaction["state"] == "READ_ONLY"
    assert stored_interaction["submit_action_id"] is None
    assert not stored_interaction["submitted_values"]
    assert (planner.plan_calls, planner.extract_calls) == (2, 2)


@pytest.mark.parametrize("reject_drilldown", [False, True], ids=["rank-only", "drilldown-rejected"])
def test_bi_sse_stream_emits_process_blocks_and_final_reply(bi_client, monkeypatch, reject_drilldown):
    client, db = bi_client
    # March already has a signed contract; give its comparison period real data too.
    db.add(
        Contract(
            team_id=1,
            customer_id=1,
            opportunity_id=10,
            contract_number="HT-2026-02",
            contract_name="阿尔法二月合同",
            total_amount=Decimal("240000"),
            status=ContractStatus.EFFECTIVE,
            signing_date=date(2026, 2, 10),
            user_count=10,
            license_type="standard",
            standard_unit_price=Decimal("24000"),
            owner_id="2",
            creator_id="2",
        )
    )
    db.commit()
    march = CRMFilter(field="signing_date", operator="between", value=["2026-03-01", "2026-03-31"])
    spec = _contract_spec().model_copy(
        update={
            "filters": [march],
            "time_field": "signing_date",
            "time_grain": "month",
            "compare_period": "mom",
        }
    )
    request = BIRequest(
        purpose="attribution",
        targets=[
            BIRequestTarget(
                metric_keys=["contract_total_amount"],
                filters=[march],
                time_field="signing_date",
                time_grain="month",
                compare_period="mom",
            )
        ],
    )
    planner = _SequencePlanner(
        [BIPlannerOutput(mode="query", query_spec=spec)],
        requests=[request],
    )

    class Executor(BIAnalyticsExecutor):
        async def execute(self, query, context):
            if reject_drilldown and query.group_by:
                raise CRMQueryExecutionError(
                    QueryError(
                        code="PERMISSION_DENIED",
                        message="customer drilldown not authorized",
                        retryable=False,
                    )
                )
            return await super().execute(query, context)

    activity_reads = []

    def record_activity_read(*_args, **kwargs):
        activity_reads.append(kwargs)
        return []

    monkeypatch.setattr(
        "app.services.agent.bi.orchestrator.read_authorized_customer_activities",
        record_activity_read,
    )
    synthesizer = _FakeSynthesizer()
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner, executor=Executor(), synthesizer=synthesizer),
    )

    version = _open_version(client)
    with client.stream(
        "POST",
        "/api/v1/assistant/conversation/messages/stream",
        json={
            "client_request_id": "req_sse_001",
            "expected_version": version,
            "text": "按签约日期看，2026年3月签约总额为什么比2月低，哪些客户有贡献？",
        },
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

    assert events and events[-1][0] == "reply"
    assert all(name in {"accepted", "process"} for name, _ in events[:-1])
    process_events = [ProcessBlock.model_validate(payload) for name, payload in events[:-1] if name == "process"]
    assert len(process_events) >= 2
    reply = ConversationReply.model_validate(events[-1][1])
    assert reply.conversation.version > version
    message = reply.conversation.messages[-1]
    assert message.role == "assistant" and message.ui is not None
    assert message.ui.schema_version == "crm.agent.ui.v1"
    assert message.ui.state == "final" and message.ui.metadata.route == "QUERY"

    streamed_statuses = [{item.key: item.status for item in block.items} for block in process_events]
    expected_statuses = {
        "quant_primary": "COMPLETED",
        "quant_drilldown": "FAILED" if reject_drilldown else "SKIPPED",
        "qual_activities": "SKIPPED",
        "synthesize": "SKIPPED",
    }
    assert streamed_statuses[-1] == expected_statuses
    for statuses in streamed_statuses:
        assert statuses.get("quant_drilldown") != "COMPLETED"
        for key in ("qual_activities", "synthesize"):
            assert statuses[key] in {"PENDING", "SKIPPED"}
    assert activity_reads == []
    assert synthesizer.calls == 0

    entry = db.query(AssistantConversationEntry).filter_by(client_request_id="req_sse_001").one()
    assert {step["key"]: step["status"] for step in entry.command_json["process_steps"]} == expected_statuses

    replay = _open_conversation(client)
    stored_msg = next(m for m in replay["messages"] if m["id"] == message.id)
    for ui in (events[-1][1]["conversation"]["messages"][-1]["ui"], stored_msg["ui"]):
        blocks = _display_blocks(ui)
        process = next(b for b in blocks if b["type"] == "process")
        assert {item["key"]: item["status"] for item in process["items"]} == expected_statuses
        chart = next(b for b in blocks if b["type"] == "chart")
        assert [point["key"] for point in chart["points"]] == ["2026-03-01"]
        assert [(series["key"], series["values"][0]["value"]) for series in chart["series"]] == [
            ("contract_total_amount", 180000.0),
            ("contract_total_amount__mom", 240000.0),
        ]
        assert any(b["type"] == "notice" and b["tone"] == "warning" and "贡献" in b["text"] for b in blocks)
        rank = next((b for b in blocks if b["type"] == "table"), None)
        if reject_drilldown:
            assert rank is None
        else:
            assert rank is not None
            assert [col["key"] for col in rank["columns"]] == ["dim", "contract_total_amount"]
            assert [
                (row["cells"][0]["entity_ref"]["public_id"], row["cells"][1]["value"]["value"]) for row in rank["rows"]
            ] == [("cust_alpha", 180000.0)]


def test_judge_intent_routes_moderate_confidence_bi_analytics_for_downstream_clarification():
    from app.services.assistant.intent import judge_intent

    moderate = _bi_decision().model_copy(
        update={
            "confidence": 0.65,
            "semantic_plan": _bi_decision().semantic_plan.model_copy(update={"confidence": 0.65}),
        }
    )
    verdict = judge_intent(moderate.semantic_plan, moderate.confidence)
    assert verdict.route == "bi_analytics"

    too_low = _bi_decision().model_copy(
        update={
            "confidence": 0.4,
            "semantic_plan": _bi_decision().semantic_plan.model_copy(update={"confidence": 0.4}),
        }
    )
    assert judge_intent(too_low.semantic_plan, too_low.confidence).route == "refuse"


def test_bi_clarification_card_hides_prior_conditions_and_shows_range(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    previous_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[_q1_window("signing_date")],
        projection=["contract_total_amount"],
    )
    # First turn answers normally, establishing prior analysis context in the conversation.
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=previous_spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(previous_spec)],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约总额是多少"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
    assert any(
        b["type"] == "analysis_context" for b in _display_blocks(_open_conversation(client)["messages"][-1]["ui"])
    )

    clarify_out = BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title="确认业绩口径",
            prompt="“业绩”有2种统计口径，请选择：",
            options=[
                BIClarificationOption(
                    value="signed_amount",
                    label="有效合同签约额",
                    description="按已签约合同总金额",
                    locked_definition="有效合同签约额",
                    query_spec=CRMQuerySpec(
                        resource="contract",
                        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                        filters=[
                            CRMFilter(field="signing_date", operator="between", value=["2026-03-01", "2026-03-31"])
                        ],
                        projection=["contract_total_amount"],
                    ),
                ),
                BIClarificationOption(
                    value="paid_amount",
                    label="已确认回款额",
                    description="按实际已确认回款",
                    locked_definition="已确认回款额",
                    query_spec=CRMQuerySpec(
                        resource="payment",
                        metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
                        filters=[
                            CRMFilter(field="payment_date", operator="between", value=["2026-03-01", "2026-03-31"])
                        ],
                        projection=["confirmed_payment_amount"],
                    ),
                ),
            ],
        ),
    )
    _install_bi_transport(monkeypatch, clarify_out, {"purpose": "clarify", "targets": []})
    reply, replay = _reply_and_replay_messages(client, "看看本月业绩", request_id="req_clarify_hidden_ctx_turn")
    for message in (reply, replay):
        blocks = _display_blocks(message["ui"])
        assert not any(block["type"] == "analysis_context" for block in blocks)
        assert not message["ui"]["metadata"].get("analysis_context_chips")
        card = next(block for block in blocks if block["type"] == "interaction")
        assert card["state"] == "ACTIVE"
        assert card["hint"] == ("单选，点击即查。时间范围 2026-03-01~03-31；上一轮的筛选条件不会带入本次查询。")
        assert [opt["label"] for opt in card["options"]] == ["有效合同签约额", "已确认回款额"]
        assert "已沿用上轮筛选" not in json.dumps(message["ui"], ensure_ascii=False)

    # Selecting an option still answers directly and freezes the card on reopen.
    current = _open_conversation(client)
    active = next(
        block
        for message in current["messages"]
        if message.get("ui")
        for block in _display_blocks(message["ui"])
        if block["type"] == "interaction" and block["state"] == "ACTIVE"
    )
    submit = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_clarify_hidden_ctx",
            "expected_version": current["version"],
            "submit_action_id": active["submit_action_id"],
            "value": "paid_amount",
        },
    )
    assert submit.status_code == 200
    reopened = _open_conversation(client)
    frozen = next(
        block
        for message in reopened["messages"]
        if message.get("ui")
        for block in _display_blocks(message["ui"])
        if block["type"] == "interaction"
    )
    assert frozen["state"] == "SUBMITTED" and frozen["submit_action_id"] is None
    result_blocks = _display_blocks(reopened["messages"][-1]["ui"])
    assert _metric_values(result_blocks) == {"confirmed_payment_amount": 90000.0}


def test_bi_unregistered_item_notice_reply_and_replay(bi_client, monkeypatch):
    client, _db = bi_client
    signing = _contract_spec()
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [
                {"metric_keys": ["contract_total_amount"], "filters": signing.filters},
                {"metric_keys": ["大合同金额占比", "contract_total_amount"], "filters": signing.filters},
            ],
            "unresolved": [{"phrase": "大合同金额占比", "reason": "unregistered_metric"}],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "本季度合同总额和大合同金额占比"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
        notice = next(b for b in blocks if b["type"] == "notice" and b.get("title", "").startswith("没有回答："))
        assert notice["title"] == "没有回答：大合同金额占比"
        assert notice["text"] == "没有登记「大合同金额占比」这个指标或它的计算规则，所以没有给出数字。"
        # The answered metric's card precedes the unanswered notice.
        types = [b["type"] for b in blocks]
        assert types.index("metric_group") < blocks.index(notice)


def test_bi_permission_denied_target_is_named_without_numbers(bi_client, monkeypatch):
    client, _db = bi_client
    signing = _contract_spec()
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kw: [SimpleNamespace(code="contract:view:all")],
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=signing),
        {
            "purpose": "report",
            "targets": [
                {"metric_keys": ["contract_total_amount"], "filters": signing.filters},
                {"metric_keys": ["confirmed_payment_amount"], "filters": [_q1_window("payment_date")]},
            ],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "一季度签约总额和已确认回款金额"):
        assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
        notice = next(b for b in blocks if b["type"] == "notice" and b.get("title", "").startswith("没有回答："))
        assert "已确认回款金额" in notice["title"]
        assert notice["text"] == "没有「已确认回款金额」的查看权限。"
        # The denied item is named once; no other warning mentions it (no scope-clip disclosure leaks).
        assert not any(
            b.get("tone") == "warning"
            and b["type"] == "notice"
            and "回款" in b.get("text", "")
            and not str(b.get("id", "")).startswith(("b_notice_bi_unanswered_", "b_notice_bi_status_"))
            for b in blocks
        )


def test_bi_person_group_renders_member_name_in_reply_and_replay(bi_client, monkeypatch):
    client, db = bi_client
    db.add(
        Contract(
            id=12,
            team_id=1,
            customer_id=1,
            opportunity_id=10,
            contract_number="HT-2026-12",
            contract_name="阿尔法增购",
            total_amount=Decimal("60000"),
            total_paid_amount=Decimal("0"),
            status=ContractStatus.EFFECTIVE,
            signing_date=date(2026, 3, 20),
            user_count=5,
            license_type="standard",
            standard_unit_price=Decimal("12000"),
            owner_id="99",
            creator_id="99",
            created_time=datetime(2026, 3, 20, 10, 0, 0),
        )
    )
    db.commit()
    spec = _contract_spec().model_copy(
        update={
            "projection": ["signing_date", "contract_total_amount"],
            "group_by": ["owner_id"],
            "top_n": 10,
            "time_field": "signing_date",
            "time_grain": "month",
        }
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=spec),
        {
            "purpose": "report",
            "targets": [BIRequestTarget.from_spec(spec)],
        },
    )
    for blocks in _reply_and_replay_blocks(client, "近三个月签约金额按月趋势，并按负责人拆分"):
        table = next(b for b in blocks if b["type"] == "table")
        labels = {col["key"]: col["label"] for col in table["columns"]}
        assert set(labels.values()) >= {"王明 · 合同金额", "未知成员 · 合同金额"}
        assert not any(label.startswith(("2 ·", "99 ·")) for label in labels.values())
        assert "王明" in json.dumps(blocks, ensure_ascii=False)


def test_bi_clarification_option_denied_after_issue_names_unanswered_item(bi_client, monkeypatch):
    client, _db = bi_client
    _seed_receipt(_db)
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
                    locked_definition="合同签约金额",
                    query_spec=_contract_spec(),
                ),
                BIClarificationOption(
                    value="paid_amount",
                    label="已确认回款金额",
                    locked_definition="已确认回款金额",
                    query_spec=_confirmed_receipt_spec(),
                ),
            ],
        ),
    )
    _install_bi_transport(monkeypatch, clarify_out, {"purpose": "clarify", "targets": []})
    reply, _ = _reply_and_replay_messages(client, "看看本月业绩", request_id="req_clarify_revoke_issue")
    card = next(b for b in _display_blocks(reply["ui"]) if b["type"] == "interaction")
    assert card["state"] == "ACTIVE"

    # Permission is revoked after the card was issued; selection must not leak any number.
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kw: [SimpleNamespace(code="contract:view:all")],
    )
    current = _open_conversation(client)
    submit = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_clarify_revoke_submit",
            "expected_version": current["version"],
            "submit_action_id": card["submit_action_id"],
            "value": "paid_amount",
        },
    )
    assert submit.status_code == 200
    reply_msg = submit.json()["conversation"]["messages"][-1]
    blocks = _display_blocks(reply_msg["ui"])
    assert _metric_values(blocks) == {}
    notice = next(b for b in blocks if b["type"] == "notice" and b.get("title", "").startswith("没有回答："))
    assert "已确认回款金额" in notice["title"]
    assert notice["text"] == "没有「已确认回款金额」的查看权限。"
    reopened = _open_conversation(client)
    assert reopened["messages"][-1]["ui"] == reply_msg["ui"]


def test_bi_unregistered_only_request_replies_with_named_notice_and_no_numbers(bi_client, monkeypatch):
    client, _db = bi_client
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=_contract_spec()),
        {
            "purpose": "report",
            "targets": [{"metric_keys": ["大合同金额占比"], "filters": [_q1_window("signing_date")]}],
        },
    )
    for message in _reply_and_replay_messages(client, "本季度大合同金额占比多少", request_id="req_unregistered_only"):
        blocks = _display_blocks(message["ui"])
        assert not any(b["type"] in {"metric_group", "chart", "table"} for b in blocks)
        notice = next(b for b in blocks if b["type"] == "notice")
        assert notice["title"] == "这项没有回答：大合同金额占比"
        assert notice["text"] == "没有登记「大合同金额占比」这个指标或它的计算规则，所以没有给出数字。"
        assert "没有回答：大合同金额占比" in message["text"]
        assert "合同总额" not in message["text"] and "180000" not in message["text"]


def _two_option_card():
    count_spec = CRMQuerySpec(
        resource="contract",
        metrics=[CRMMetric(key="contract_count", operator="count", field=None)],
        filters=[
            CRMFilter(field="signing_date", operator="gte", value="2026-01-01"),
            CRMFilter(field="signing_date", operator="lte", value="2026-03-31"),
        ],
        projection=["contract_count"],
    )
    return BIPlannerOutput(
        mode="clarify",
        clarification=BIClarificationPlan(
            ambiguity_key="performance",
            title="确认业绩口径",
            prompt="请选择业绩口径：",
            options=[
                BIClarificationOption(
                    value="contract_amount",
                    label="合同签约金额",
                    locked_definition="合同签约金额",
                    query_spec=_contract_spec(),
                ),
                BIClarificationOption(
                    value="contract_count",
                    label="合同数量",
                    locked_definition="合同数量",
                    query_spec=count_spec,
                ),
            ],
        ),
    )


def test_bi_unselected_card_is_read_only_once_superseded_and_expires_by_ttl(bi_client):
    client, db = bi_client
    planner = _SequencePlanner(
        [_two_option_card(), BIPlannerOutput(mode="query", query_spec=_contract_spec())],
        requests=[BIRequest(purpose="report", targets=[]), _signing_report_request()],
    )
    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner),
    )
    resp1 = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_card_ttl_1",
            "expected_version": _open_version(client),
            "text": "看看一季度业绩",
        },
    )
    assert resp1.status_code == 200
    card_msg = [m for m in resp1.json()["conversation"]["messages"] if m["role"] == "assistant"][-1]
    card = next(b for b in card_msg["ui"]["blocks"] if b["type"] == "interaction")
    assert card["state"] == "ACTIVE"
    stored = db.query(AssistantConversationEntry).filter_by(client_request_id="req_card_ttl_1").one()
    # The expiry the projection reads is the one the record was issued with.
    assert (
        stored.command_json["query_ui"]["clarification_expires_at"]
        == stored.command_json["bi_clarification"]["expires_at"]
    )

    # The user asks something else without choosing: the old card folds to read-only on the server.
    resp2 = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_card_ttl_2",
            "expected_version": _open_version(client),
            "text": "再看看一季度合同金额",
        },
    )
    assert resp2.status_code == 200
    for messages in (
        [m for m in resp2.json()["conversation"]["messages"] if m["role"] == "assistant"],
        [m for m in _open_conversation(client)["messages"] if m["role"] == "assistant"],
    ):
        old_card = next(b for b in messages[0]["ui"]["blocks"] if b["type"] == "interaction")
        assert old_card["state"] == "READ_ONLY" and old_card["submit_action_id"] is None
    # The candidates were never consent: a crafted submit on the superseded card is refused.
    stale = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_card_ttl_stale",
            "expected_version": _open_version(client),
            "submit_action_id": card["submit_action_id"],
            "value": "contract_amount",
        },
    )
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "ACTION_EXPIRED"

    # Past its TTL, an unselected card is projected as EXPIRED and cannot be chosen anymore.
    stored.command_json = {
        **stored.command_json,
        "query_ui": {**stored.command_json["query_ui"], "clarification_expires_at": "2026-01-01T00:00:00+00:00"},
        "bi_clarification": {
            **stored.command_json["bi_clarification"],
            "expires_at": "2026-01-01T00:00:00+00:00",
        },
    }
    db.commit()
    replay = next(m for m in _open_conversation(client)["messages"] if m["id"] == card_msg["id"])
    expired = next(b for b in replay["ui"]["blocks"] if b["type"] == "interaction")
    assert expired["state"] == "EXPIRED" and expired["submit_action_id"] is None


def test_bi_clarification_transient_failure_keeps_the_choice_and_retries_without_a_new_card(bi_client):
    client, db = bi_client
    _seed_receipt(db)
    planner = _SequencePlanner([_two_option_card()], requests=[BIRequest(purpose="report", targets=[])])
    fail = {"now": True}

    def runner(stmt, budget_ms):
        if fail["now"]:
            raise CRMQueryExecutionError(QueryError(code="UPSTREAM_TIMEOUT", message="查询超时", retryable=True))
        return run_readonly_statement(db, stmt, budget_ms=budget_ms)

    api._conversation_service = ConversationService(
        classifier=_StaticClassifier(_bi_decision()),
        bi_orchestrator=BIAnalyticsOrchestrator(planner=planner, executor=BIAnalyticsExecutor(runner=runner)),
    )
    resp1 = client.post(
        "/api/v1/assistant/conversation/messages",
        json={
            "client_request_id": "req_card_retry_1",
            "expected_version": _open_version(client),
            "text": "看看一季度业绩",
        },
    )
    card = next(b for b in resp1.json()["conversation"]["messages"][-1]["ui"]["blocks"] if b["type"] == "interaction")
    resp2 = client.post(
        "/api/v1/assistant/conversation/clarification",
        json={
            "client_request_id": "req_card_retry_2",
            "expected_version": _open_version(client),
            "submit_action_id": card["submit_action_id"],
            "value": "contract_amount",
        },
    )
    assert resp2.status_code == 200
    assistant_msgs = [m for m in resp2.json()["conversation"]["messages"] if m["role"] == "assistant"]
    frozen = next(b for b in assistant_msgs[0]["ui"]["blocks"] if b["type"] == "interaction")
    assert frozen["state"] == "SUBMITTED" and frozen["submitted_values"] == {"choice": "contract_amount"}
    failed = assistant_msgs[-1]
    blocks = _display_blocks(failed["ui"])
    notice = next(b for b in blocks if b["type"] == "notice")
    assert notice["title"] == "查询没完成 · 可以重试"
    assert not any(b["type"] in {"interaction", "metric_group", "chart", "table"} for b in blocks)
    retry = next(a for a in failed["ui"]["suggested_actions"] if a["type"] == "retry")
    entry_id = failed["id"].removesuffix(":reply")
    assert retry["action_id"] == f"retry:{entry_id}"
    stored = db.query(AssistantConversationEntry).filter_by(public_id=entry_id).one()
    assert stored.command_json["clarification_retryable"] is True
    # An answer stored before card answers kept their question: its retry still re-asks that question.
    stored.command_json = {k: v for k, v in stored.command_json.items() if k != "effective_text"}
    db.commit()

    # The retry re-runs only the stored choice: no model stage, no new card.
    fail["now"] = False
    resp3 = client.post(
        f"/api/v1/assistant/conversation/entries/{entry_id}/retry",
        json={"expected_version": _open_version(client)},
    )
    assert resp3.status_code == 200
    assert (planner.plan_calls, planner.extract_calls) == (1, 1)
    blocks = _display_blocks(resp3.json()["conversation"]["messages"][-1]["ui"])
    assert _metric_values(blocks) == {"contract_total_amount": 180000.0}
    assert not any(b["type"] == "interaction" for b in blocks)
    db.refresh(stored)
    assert "clarification_retryable" not in stored.command_json
    # The card's answer is a read-only answer like any other: its turn is on record and it can be re-answered.
    actions = stored.command_json["loop_actions"]
    assert actions["read_only"] is True
    assert [action["type"] for action in actions["suggested_actions"]] == ["reanswer"] * 3
    assert stored.command_json["effective_text"] == "看看一季度业绩"
    shown = [(item["title"], item["status"]) for item in stored.command_json["process_steps"]]
    assert [(step["title"], step["status"]) for step in stored.command_json["loop_trace"]] == shown
    assert stored.command_json["loop_outcome"] == {"kind": "answer", "reason": None}
    assert any(
        m["role"] == "user" and m["reask_text"] == "看看一季度业绩" for m in resp3.json()["conversation"]["messages"]
    )
    # A finished result is not retryable again.
    again = client.post(
        f"/api/v1/assistant/conversation/entries/{entry_id}/retry",
        json={"expected_version": _open_version(client)},
    )
    assert again.status_code == 409


def test_bi_notice_follow_up_runs_through_the_refinement_endpoint(bi_client, monkeypatch):
    client, _db = bi_client
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="query", query_spec=_contract_spec()),
        {
            "purpose": "report",
            "targets": [],
            "unresolved": [
                {
                    "phrase": "大合同金额占比",
                    "reason": "unregistered_metric",
                    # No period: the seeded contract was signed in March, outside any current quarter.
                    "follow_ups": [
                        {"metric_keys": ["contract_total_amount"], "group_by": ["amount_band"]},
                        {"metric_keys": ["contract_count"], "group_by": ["amount_band"]},
                    ],
                }
            ],
        },
    )
    reply, replay = _reply_and_replay_messages(client, "本季度大合同金额占比多少", request_id="req_followups")
    for blocks in (_display_blocks(reply["ui"]), _display_blocks(replay["ui"])):
        status = next(b for b in blocks if b["id"] == "b_notice_bi_status_1")
        assert status["title"] == "这项没有回答：大合同金额占比"
        assert [action["label"] for action in status["actions"]] == ["合同金额按合同金额段", "合同数按合同金额段"]
        assert all(action["type"] == "query_refinement" for action in status["actions"])
        assert not any(b["type"] in {"metric_group", "chart", "table"} for b in blocks)
    action_id = status["actions"][0]["action_id"]
    run = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_followups_run",
            "expected_version": _open_version(client),
            "action_id": action_id,
        },
    )
    assert run.status_code == 200
    blocks = _display_blocks(run.json()["conversation"]["messages"][-1]["ui"])
    assert any(b["type"] in {"chart", "table"} for b in blocks)
    # One entry per follow-up; a second click is already consumed.
    dup = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_followups_again",
            "expected_version": _open_version(client),
            "action_id": action_id,
        },
    )
    assert dup.status_code == 409 and dup.json()["detail"]["code"] == "ACTION_ALREADY_CONSUMED"


def test_bi_payment_rate_attribution_evidence_persists_replays_and_refines(bi_client, monkeypatch):
    client, db = bi_client
    _seed_receipt(db)
    db.add(
        PaymentPlan(
            id=32,
            team_id=1,
            contract_id=11,
            plan_number="PP-32",
            stage_name="尾期",
            planned_amount=Decimal("90000"),
            due_date=date(2025, 6, 1),
            status=PaymentPlanStatus.OVERDUE,
        )
    )
    db.commit()
    rate_spec = CRMQuerySpec(
        resource="payment",
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        projection=["payment_rate"],
        filters=[_q1_window("created_time")],
        time_field="created_time",
        time_grain="month",
        compare_period="mom",
    )
    _install_bi_transport(
        monkeypatch,
        BIPlannerOutput(mode="attribution", query_spec=rate_spec),
        {
            "purpose": "attribution",
            "targets": [
                {
                    "metric_keys": ["payment_rate"],
                    "filters": rate_spec.filters,
                    "time_field": "created_time",
                    "time_grain": "month",
                    "compare_period": "mom",
                },
                {
                    "metric_keys": ["confirmed_payment_amount"],
                    "group_by": ["customer"],
                    "compare_period": "previous_period",
                },
            ],
        },
    )
    question = "一季度回款率为什么下降？哪些客户影响了回款？"
    for message in _reply_and_replay_messages(client, question, request_id="req_evidence"):
        blocks = _display_blocks(message["ui"])
        status = next(b for b in blocks if b["id"] == "b_notice_bi_status_1")
        assert status["title"] == "只给可核对的数据，不判断原因" and status.get("actions") in (None, [])
        trend = next(b for b in blocks if b["type"] == "table" and b["id"] == "b_table_1")
        assert trend["caption"] == "月度回款率与上期对比"
        overdue = next(b for b in blocks if b["type"] == "table" and b["id"] == "b_table_1_supplement")
        assert overdue["caption"] == "逾期未回款 Top 3 客户（点击客户可打开详情）"
        labels = {column["key"]: column["label"] for column in overdue["columns"]}
        row = {
            labels[cell["column_key"]]: (cell["value"]["display"], cell.get("entity_ref"))
            for cell in overdue["rows"][0]["cells"]
        }
        assert row["客户"][0] == "阿尔法科技"
        assert {key: row["客户"][1][key] for key in ("resource", "public_id", "display_name")} == {
            "resource": "customer",
            "public_id": "cust_alpha",
            "display_name": "阿尔法科技",
        }
        assert row["逾期金额"][0] == "¥90,000.00" and row["逾期合同"][0] == "1"
        assert row["最近跟进"][0] == "03-15·阿尔法科技预算审批延迟。"
        steps = next(b["items"] for b in blocks if b["type"] == "process")
        assert [(step["key"], step["status"]) for step in steps] == [
            ("route", "COMPLETED"),
            ("evidence_trend", "COMPLETED"),
            ("evidence_overdue", "COMPLETED"),
            ("attribution", "SKIPPED"),
        ]
        rendered = json.dumps(blocks, ensure_ascii=False)
        assert "因为" not in rendered and "导致" not in rendered
        follow_ups = [a for a in message["ui"]["suggested_actions"] if a["type"] == "query_refinement"]
        assert [action["label"] for action in follow_ups] == ["按负责人看逾期", "看逾期合同前 10"]
        action_id = follow_ups[0]["action_id"]
    run = client.post(
        "/api/v1/assistant/conversation/refinement",
        json={
            "client_request_id": "req_evidence_owner",
            "expected_version": _open_version(client),
            "action_id": action_id,
        },
    )
    assert run.status_code == 200
    refined = _display_blocks(run.json()["conversation"]["messages"][-1]["ui"])
    assert any(b["type"] in {"chart", "table"} for b in refined)
    assert not any(b["id"] == "b_notice_bi_status_1" and b["title"] == "只给可核对的数据，不判断原因" for b in refined)
