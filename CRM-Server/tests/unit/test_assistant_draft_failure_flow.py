"""CRM-336 end-to-end regression tests: Scheme A quote tolerance, fail-closed draft errors, and zero ghost drafts."""
# ruff: noqa: RUF001 -- Chinese user-facing copy under test.

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_crm_effect import AssistantCRMEffect
from app.models.assistant_settings import AssistantTeamConvention, AssistantUserPreference
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.product import Product
from app.models.team import Team, UserTeam
from app.models.user import User
from app.schemas.assistant_conversation import (
    ConversationReanswerRequest,
    ConversationRecordRef,
    ConversationTextRequest,
)
from app.services.agent.data.contracts import MeasureDefinition, MeasureResult
from app.services.agent.query.schemas import AggregateBucket, AggregateSeries, ProvenanceMetadata, VerifyRoute
from app.services.assistant.conversation import ConversationService
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.llm_contracts import (
    ActivityReading,
    ModelDraftAction,
    StructureDraftResult,
)
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.contracts import LoopNominationRoot
from app.services.assistant.loop.draft_tools import (
    DraftToolError,
    execute_draft_tool,
    list_active_drafts,
)
from app.services.assistant.loop.runner import QueryLoopRunner
from app.services.assistant.model_transport import AssistantLLMError
from app.services.assistant.quality_gate import QualityGateOutcome
from app.services.assistant.temporal_evidence import bind_action_quotes
from app.services.assistant.ui_projection import project_assistant_message
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(_type: Any, _compiler: Any, **kwargs: Any) -> str:
    return "INTEGER"

SAMPLE_WECHAT_OCR = (
    "聊天截图（应用不明），对话时间 9:45、10:14。对方（客户方）询问客户端前端是否支持单点登录、"
    "是否必须用邮箱，并说明公司内部使用域账户管理。我方答复：单点登录对接功能正在开发，当前版本暂不支持对接。"
    "对方询问私有部署后续如何更新版本，我方答复：我方发送新镜像，客户侧直接通过更新工具更新版本。"
    "对方回复“哦哦好的”确认。待验证事项：单点登录对接功能尚在开发、当前版本不可用；"
    "后续版本更新按“我方发新镜像+更新工具更新”执行。"
)

ALL_PERMS = frozenset(
    {
        "customer:view:all",
        "customer:follow_up:all",
        "customer:create",
        "opportunity:view:all",
        "payment:view:all",
    }
)
OWN_PERMS = frozenset({"customer:view:own", "customer:follow_up:own"})

@pytest.fixture
def env_db(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_indexes(conn, cursor, statement, parameters, context, executemany):
        return ("SELECT 1", ()) if statement.startswith("CREATE INDEX") else (statement, parameters)

    Base.metadata.create_all(
        engine,
        tables=[
            User.__table__,
            Team.__table__,
            UserTeam.__table__,
            Customer.__table__,
            CustomerMember.__table__,
            CustomerProduct.__table__,
            Contact.__table__,
            Product.__table__,
            AssistantCRMEffect.__table__,
            AssistantConversation.__table__,
            AssistantConversationEntry.__table__,
            AssistantTask.__table__,
            AssistantAction.__table__,
            AssistantRequest.__table__,
            AssistantTurn.__table__,
            AssistantTurnEvent.__table__,
            AssistantTeamConvention.__table__,
            AssistantUserPreference.__table__,
            AssistantUncoveredQuestion.__table__,
        ],
    )
    from types import SimpleNamespace

    permissions = [SimpleNamespace(code=code) for code in ALL_PERMS]
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *args: permissions,
    )
    session_local = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    db = session_local()
    now = business_now()
    db.add_all(
        [
            User(id=2, name="销售甲", email="sales@example.invalid"),
            User(id=3, name="销售乙", email="other@example.invalid"),
            Team(id=1, name="测试团队", code="T336", owner_id=2),
            UserTeam(user_id=2, team_id=1),
            UserTeam(user_id=3, team_id=1),
        ]
    )
    cust_owned = Customer(
        id=10,
        public_id="cus_owned0000000000000000000000010",
        team_id=1,
        account_name="星河云智科技有限公司",
        city="上海",
        owner_id="2",
        creator_id="2",
        created_time=now,
        last_modified_time=now,
    )
    cust_other = Customer(
        id=11,
        public_id="cus_other0000000000000000000000011",
        team_id=1,
        account_name="其他销售客户公司",
        city="上海",
        owner_id="3",
        creator_id="3",
        created_time=now,
        last_modified_time=now,
    )
    db.add_all([cust_owned, cust_other])
    conv = AssistantConversation(
        public_id="asc_crm336_test",
        team_id=1,
        user_id=2,
        title="CRM-336 测试",
        version=1,
    )
    db.add(conv)
    db.commit()
    try:
        yield db, conv, cust_owned, cust_other
    finally:
        db.close()
        engine.dispose()


@pytest.fixture(autouse=True)
def _stub_model_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda db, team_id: ("https://x", "k", "fast-model"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr(runner_module, "team_disable_thinking", lambda db, team_id: True)


class _ScriptedTransport:
    def __init__(self, nominations: list[dict[str, object]]) -> None:
        self._nominations = list(nominations)
        self.calls = 0

    async def ainvoke_structured(self, **kwargs: Any) -> LoopNominationRoot:
        self.calls += 1
        item = self._nominations[min(self.calls - 1, len(self._nominations) - 1)]
        return LoopNominationRoot.model_validate(item)


class _PassGate:
    async def evaluate(self, db: Session, **kwargs: Any) -> QualityGateOutcome:
        return QualityGateOutcome(
            passed=True, score=None, reason="事实清晰完整", gap_field=None, question=None, detail={}
        )


class _ScriptedStructurer:
    def __init__(
        self,
        *,
        exc: Exception | None = None,
        delay: float = 0.0,
        actions: list[ModelDraftAction] | None = None,
    ) -> None:
        self.exc = exc
        self.delay = delay
        self.actions = actions or []
        self.structure_calls = 0

    async def read(self, db: Session, *, team_id: int, user_text: str) -> ActivityReading:
        return ActivityReading(kind="WECHAT_FOLLOW_UP")

    async def structure(self, db: Session, *, team_id: int, kind: str, user_text: str) -> StructureDraftResult:
        self.structure_calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.exc is not None:
            raise self.exc
        bound = bind_action_quotes(user_text, self.actions)
        body = (
            "单点登录诉求：客户询问客户端前端是否支持单点登录及域账号管理，我方说明开发中暂不支持。\n"
            "私有部署版本更新：客户询问升级方式，我方说明发新镜像后由客户通过更新工具更新，客户确认知悉。"
        )
        return StructureDraftResult(
            kind_confirmed=kind,
            content=body,
            customer_name="星河云智科技有限公司",
            next_action="",
            next_follow_time_text="",
            content_json={
                "content": body,
                "participants": {"internal": [], "customer": []},
                "action_items": [],
                "risks": [],
                "next_action": "",
                "next_follow_time_text": "",
                "next_action_absence_reason": "",
            },
            actions=bound,
            structuring_model="fast-model",
        )


def _draft_nomination(cust_pid: str | None = None) -> dict[str, object]:
    call: dict[str, object] = {
        "tool": "upsert_activity_draft",
        "source_text": SAMPLE_WECHAT_OCR,
    }
    if cust_pid is not None:
        call["customer_public_id"] = cust_pid
    return {"action": "call_tools", "calls": [call]}


@pytest.mark.asyncio
async def test_wechat_screenshot_sample_succeeds_in_one_step_with_scheme_a_degradation(env_db) -> None:
    db, conv, cust_owned, _ = env_db
    structurer = _ScriptedStructurer(
        actions=[
            ModelDraftAction(
                action_ref="punct",
                owner_role="SALES",
                action_text="发新镜像更新",
                action_status="PLANNED",
                evidence_quote='后续版本更新按"我方发新镜像 + 更新工具更新"执行',
                due="2026-12-31",
            ),
            ModelDraftAction(
                action_ref="paraphrased",
                owner_role="SALES",
                action_text="发新镜像给客户升级",
                action_status="PLANNED",
                evidence_quote="我方发送新镜像给客户通过更新工具升级",
                due="2026-12-31",
            ),
        ]
    )
    transport = _ScriptedTransport(
        [
            _draft_nomination(cust_owned.public_id),
            {"action": "answer", "text": "已整理好星河云智科技有限公司的微信跟进确认卡，请核对后点击确认写入。"},
        ]
    )
    runner = QueryLoopRunner(transport=transport)
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question=SAMPLE_WECHAT_OCR,
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_ok_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_owned.public_id,
    )

    assert result.kind == "answer"
    assert structurer.structure_calls == 1
    assert result.draft_task_public_id is not None
    task = db.query(AssistantTask).filter(AssistantTask.public_id == result.draft_task_public_id).one()
    assert task.status == AssistantTaskStatus.ACTIVE
    assert task.waiting_type == "CONFIRMATION"
    # Punctuation-variant quote is bound verbatim; paraphrased action is cleanly dropped (Scheme A).
    evidence = task.draft_json["content_json"].get("action_evidence", [])
    assert len(evidence) == 1
    assert evidence[0]["action"] == "发新镜像更新"
    assert evidence[0]["evidence_quote"] == "后续版本更新按“我方发新镜像+更新工具更新”执行"
    assert evidence[0]["evidence_quote"] in SAMPLE_WECHAT_OCR

@pytest.mark.asyncio
async def test_validation_failure_stops_in_step_one_emits_error_block_and_cleans_ghost_draft(env_db) -> None:
    db, conv, cust_owned, _ = env_db
    structurer = _ScriptedStructurer(exc=ValueError("empty content_json"))
    transport = _ScriptedTransport(
        [
            _draft_nomination(cust_owned.public_id),
            # Would retry identically if the server did not short-circuit.
            _draft_nomination(cust_owned.public_id),
        ]
    )
    runner = QueryLoopRunner(transport=transport)
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question=SAMPLE_WECHAT_OCR,
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_val_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_owned.public_id,
    )

    assert result.kind == "error"
    assert structurer.structure_calls == 1
    assert transport.calls == 1
    assert len(result.trace) == 2
    assert result.trace[0].status == "FAILED"
    assert result.trace[0].description == "草稿整理未通过校验，已停止本次整理，未写入系统。"
    assert result.trace[0].calls[0].source == "整理跟进草稿"
    assert result.trace[0].calls[0].error_code == "MODEL_OUTPUT_INVALID"
    assert result.trace[0].calls[0].error_message == "整理结果未通过校验，未写入 CRM。"
    assert result.trace[1].title == "整理回答"
    assert result.trace[1].status == "COMPLETED"
    assert result.blocks[0].type == "error"
    assert result.blocks[0].title == "跟进草稿未生成成功（未写入系统）"
    assert "客户动态" in result.blocks[0].message
    assert "客户追踪" not in result.blocks[0].message
    assert len(result.blocks[0].actions) == 1
    assert result.blocks[0].actions[0].type == "open_page"
    assert result.blocks[0].actions[0].page == "customer_activities"
    assert result.blocks[0].actions[0].customer_public_id == cust_owned.public_id
    assert any(a.type == "reanswer" for a in result.suggested_actions)
    assert result.loop_actions.get("draft_failure_retryable") is True
    assert list_active_drafts(db, conversation_id=conv.id, team_id=1, user_id=2) == []


@pytest.mark.asyncio
async def test_timeout_and_outer_wait_for_cancellation_clean_ghost_draft_and_show_warning_notice(
    env_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, conv, cust_owned, _ = env_db
    structurer = _ScriptedStructurer(delay=0.5)
    transport = _ScriptedTransport([_draft_nomination(cust_owned.public_id)])
    runner = QueryLoopRunner(transport=transport)
    # Force a very short intake timeout so outer asyncio.wait_for cancels the coroutine mid-flight.
    from types import SimpleNamespace

    monkeypatch.setattr(
        runner,
        "_settings",
        SimpleNamespace(
            ASSISTANT_LOOP_MAX_STEPS=4,
            ASSISTANT_LOOP_MAX_PARALLEL_READS=4,
            ASSISTANT_LOOP_TOOL_TIMEOUT_SECONDS=0.05,
            ASSISTANT_LOOP_DRAFT_TIMEOUT_SECONDS=0.08,
            ASSISTANT_LOOP_ACTIVITY_INTAKE_TIMEOUT_SECONDS=0.08,
            ASSISTANT_LOOP_BUDGET_SECONDS=5.0,
            ASSISTANT_LOOP_HEAVY_BUDGET_SECONDS=5.0,
            ASSISTANT_LOOP_MODEL_TIMEOUT_SECONDS=5.0,
        ),
    )

    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question=SAMPLE_WECHAT_OCR,
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_to_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_owned.public_id,
    )

    assert result.kind == "error"
    assert structurer.structure_calls == 1
    assert len(result.trace) == 2
    assert result.trace[0].calls[0].error_code == "UPSTREAM_TIMEOUT"
    assert result.blocks[0].type == "notice"
    assert result.blocks[0].tone == "warning"
    assert result.blocks[0].title == "跟进整理超时（未写入系统）"
    assert result.blocks[0].actions[0].type == "open_page"
    assert result.blocks[0].actions[0].page == "customer_activities"
    assert result.blocks[0].actions[0].customer_public_id == cust_owned.public_id
    assert list_active_drafts(db, conversation_id=conv.id, team_id=1, user_id=2) == []


@pytest.mark.asyncio
async def test_auth_failure_suppresses_reanswer_and_projects_admin_only_ai_config_action(env_db) -> None:
    db, conv, cust_owned, _ = env_db
    structurer = _ScriptedStructurer(
        exc=AssistantLLMError("bad api key", code=AssistantFailureCode.AUTHENTICATION_ERROR)
    )
    transport = _ScriptedTransport([_draft_nomination(cust_owned.public_id)])
    runner = QueryLoopRunner(transport=transport)
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question=SAMPLE_WECHAT_OCR,
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_auth_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_owned.public_id,
    )

    assert result.kind == "error"
    assert result.suggested_actions == []
    assert result.loop_actions.get("retryable") is False
    assert result.loop_actions.get("model_failure") == "AUTHENTICATION_ERROR"
    assert result.blocks[0].type == "error"
    assert result.blocks[0].code == "AUTHENTICATION_ERROR"
    assert result.blocks[0].actions == []
    assert list_active_drafts(db, conversation_id=conv.id, team_id=1, user_id=2) == []

    # Verify dynamic read-time projection grants 前往 AI 配置 only to admins.
    from app.schemas.assistant_conversation import ConversationMessage

    msg = ConversationMessage(
        id="acm_auth_1:reply",
        role="assistant",
        text=result.text,
        at="2026-12-30T10:00:00",
        query_ui={"blocks": [b.model_dump(mode="json") for b in result.blocks], "route": "QUERY"},
        loop_actions=result.loop_actions,
        process_steps=result.process_steps,
    )
    non_admin = project_assistant_message(msg, active_waiting=False, active_boundary=False, can_manage_ai_config=False)
    admin = project_assistant_message(msg, active_waiting=False, active_boundary=False, can_manage_ai_config=True)
    non_admin_err = next(b for b in non_admin.blocks if b.type == "error")
    admin_err = next(b for b in admin.blocks if b.type == "error")
    assert non_admin_err.actions == []
    assert len(admin_err.actions) == 1 and admin_err.actions[0].page == "ai_config"


@pytest.mark.asyncio
async def test_unauthorized_mentioned_customer_fails_closed_before_task_creation_or_llm(env_db) -> None:
    db, conv, _, cust_other = env_db
    structurer = _ScriptedStructurer()
    transport = _ScriptedTransport([_draft_nomination(cust_other.public_id)])
    runner = QueryLoopRunner(transport=transport)
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question=SAMPLE_WECHAT_OCR,
        permission_codes=OWN_PERMS,
        authorization="",
        entry_public_id="acm_perm_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_other.public_id,
    )

    assert structurer.structure_calls == 0
    assert result.kind == "error"
    assert result.blocks[0].type == "error"
    assert result.blocks[0].code == "PERMISSION_DENIED"
    assert result.blocks[0].actions == []
    assert result.suggested_actions == []
    assert "管理员" in result.blocks[0].message
    assert db.query(AssistantTask).count() == 0


@pytest.mark.asyncio
async def test_mode2_supplement_timeout_preserves_existing_active_draft(env_db) -> None:
    db, conv, cust_owned, _ = env_db
    now = business_now()
    existing = AssistantTask(
        public_id="ast_existing_mode2",
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        task_kind="customer_activity",
        status=AssistantTaskStatus.ACTIVE,
        goal="先前的沟通内容",
        draft_json={
            "content": {"status": "CANDIDATE", "value": "先前的沟通内容"},
            "source_segments": ["先前的沟通内容"],
        },
        authority_json={"customer_public_id": cust_owned.public_id},
        committed_json=[],
        version=1,
        created_time=now,
        last_modified_time=now,
    )
    db.add(existing)
    db.commit()

    from app.services.assistant.loop.contracts import UpsertActivityDraftCall

    with pytest.raises(DraftToolError) as exc_info:
        await execute_draft_tool(
            UpsertActivityDraftCall(
                tool="upsert_activity_draft",
                draft_id=existing.public_id,
                source_text="补充一段客户回复",
            ),
            db=db,
            team_id=1,
            user_id=2,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=True,
            structurer=_ScriptedStructurer(exc=TimeoutError("upstream timed out")),
            quality_gate=_PassGate(),
        )

    assert exc_info.value.code == "UPSTREAM_TIMEOUT"
    assert exc_info.value.customer_public_id == cust_owned.public_id
    db.refresh(existing)
    assert existing.status == AssistantTaskStatus.ACTIVE


@pytest.mark.asyncio
async def test_reanswer_retries_failed_draft_with_write_enabled_and_preserves_explicit_action(
    env_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, conv, cust_owned, _ = env_db
    failing_structurer = _ScriptedStructurer(exc=TimeoutError("timed out"))
    succeeding_structurer = _ScriptedStructurer()
    current_structurer: list[Any] = [failing_structurer]

    class _DynamicStructurer:
        async def read(self, db: Session, *, team_id: int, user_text: str) -> ActivityReading:
            return await current_structurer[0].read(db, team_id=team_id, user_text=user_text)

        async def structure(self, db: Session, *, team_id: int, kind: str, user_text: str) -> StructureDraftResult:
            return await current_structurer[0].structure(db, team_id=team_id, kind=kind, user_text=user_text)

    transport = _ScriptedTransport(
        [
            _draft_nomination(cust_owned.public_id),
            _draft_nomination(cust_owned.public_id),
            {"action": "answer", "text": "已整理完成，请点击确认写入。"},
        ]
    )
    service = ConversationService(
        loop_runner=QueryLoopRunner(transport=transport),
        structurer=_DynamicStructurer(),
        quality_gate=_PassGate(),
    )
    monkeypatch.setattr(service, "_user_permission_codes", lambda db, *, team_id, user_id: set(ALL_PERMS))

    first = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=conv.public_id,
            text=SAMPLE_WECHAT_OCR,
            explicit_action="customer_activity",
            records=[ConversationRecordRef(kind="customer", id=cust_owned.public_id, source="mention")],
            expected_version=conv.version,
            client_request_id="req_crm336_timeout_1",
        ),
    )
    failed_entry = db.query(AssistantConversationEntry).order_by(AssistantConversationEntry.id.desc()).first()
    assert failed_entry is not None
    assert failed_entry.command_json["loop_actions"]["draft_failure_retryable"] is True
    assert list_active_drafts(db, conversation_id=conv.id, team_id=1, user_id=2) == []

    # Model recovers; clicking 重新回答 retries draft creation cleanly with allow_write=True.
    current_structurer[0] = succeeding_structurer
    retried = await service.reanswer(
        db,
        team_id=1,
        user_id=2,
        request=ConversationReanswerRequest(
            conversation_id=conv.public_id,
            entry_id=failed_entry.public_id,
            mode="again",
            expected_version=first.conversation.version,
            client_request_id="req_crm336_reanswer_1",
        ),
    )
    assert retried.conversation.focused_task is not None
    assert retried.conversation.focused_task.waiting is not None
    assert retried.conversation.focused_task.waiting.type == "CONFIRMATION"
    # Re-answering must not emit a phantom empty user bubble before the retried assistant message.
    user_messages = [m for m in retried.conversation.messages if m.role == "user"]
    assert len(user_messages) == 1
    assert user_messages[0].text == SAMPLE_WECHAT_OCR


@pytest.mark.asyncio
async def test_hybrid_read_and_failed_draft_preserves_read_results_and_blocks_second_draft_call(env_db) -> None:
    db, conv, cust_owned, _ = env_db

    class _FakeDataTools:
        def execute_sync(self, tool_name: str, query: Any, context: Any) -> MeasureResult:
            return MeasureResult(
                query_id="qry_1",
                resource="payment",
                status="SUCCESS",
                series=[
                    AggregateSeries(
                        key="amount",
                        label="回款金额",
                        metric_key="amount",
                        value_format="money",
                        role="primary",
                        buckets=[AggregateBucket(key="2026-12", label="2026-12", value=Decimal("100"), display="¥100")],
                    )
                ],
                definitions=[MeasureDefinition(key="amount", label="回款金额", definition="口径")],
                provenance=ProvenanceMetadata(
                    metric_definition="口径",
                    time_window=None,
                    scope_label="全团队",
                    scope_clipped=False,
                    verify_route=VerifyRoute(name="PaymentRecords"),
                ),
            )

    structurer = _ScriptedStructurer(exc=ValueError("bad draft output"))
    transport = _ScriptedTransport(
        [
            {
                "action": "call_tools",
                "calls": [
                    {
                        "tool": "aggregate",
                        "query": {
                            "resource": "payment",
                            "measures": [{"key": "amount", "operator": "sum", "field": "actual_amount"}],
                        },
                    }
                ],
            },
            _draft_nomination(cust_owned.public_id),
            # Planner attempts to retry failed draft tool -> must be rejected by server!
            _draft_nomination(cust_owned.public_id),
            {"action": "answer", "text": "已查到本期回款金额。"},
        ]
    )
    runner = QueryLoopRunner(transport=transport, data_tools=_FakeDataTools())
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="查本月回款并记跟进",
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_hybrid_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
        mentioned_customer_public_id=cust_owned.public_id,
    )

    assert structurer.structure_calls == 1
    assert any(step.rejected and "不再重复调用" in (step.description or "") for step in result.trace)
    assert any(b.type == "metric_group" for b in result.blocks)
    assert any(b.type == "error" and b.code == "MODEL_OUTPUT_INVALID" for b in result.blocks)
    assert result.loop_actions.get("draft_failure_retryable") is True


@pytest.mark.asyncio
async def test_read_only_tool_internal_error_masking_remains_unchanged(env_db) -> None:
    db, conv, _, _ = env_db

    class _ExplodingDataTools:
        def execute_sync(self, tool_name: str, query: Any, context: Any) -> Any:
            raise RuntimeError("SELECT secret_sql FROM payment_records WHERE id=1")

    transport = _ScriptedTransport(
        [
            {
                "action": "call_tools",
                "calls": [
                    {
                        "tool": "aggregate",
                        "query": {
                            "resource": "payment",
                            "measures": [{"key": "amount", "operator": "sum", "field": "actual_amount"}],
                        },
                    }
                ],
            },
            {"action": "answer", "text": "暂时未能查到回款数据。"},
        ]
    )
    runner = QueryLoopRunner(transport=transport, data_tools=_ExplodingDataTools())
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="查本月回款",
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_ro_1",
        allow_write=False,
        enable_draft_tools=False,
    )

    assert result.trace[0].status == "FAILED"
    assert result.trace[0].description == "这一步查询失败，请稍后重试。"
    assert result.trace[0].calls[0].error_code == "INTERNAL_ERROR"
    assert result.trace[0].calls[0].error_message == "查询执行出错，请稍后重试"
    assert "secret_sql" not in (result.trace[0].calls[0].error_message or "")


@pytest.mark.asyncio
async def test_mode2_wait_for_cancellation_rolls_back_waiting_clear_and_preserves_customer_target(
    env_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    db, conv, cust_owned, _ = env_db
    now = business_now()
    waiting_payload = {
        "type": "FIELD",
        "field": "content",
        "question_id": "q_mode2_keep",
        "prompt": "请补充这次沟通的具体事实。",
    }
    existing = AssistantTask(
        public_id="ast_mode2_cancel_keep",
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        task_kind="customer_activity",
        status=AssistantTaskStatus.ACTIVE,
        waiting_type="FIELD",
        waiting_json=waiting_payload,
        goal="先前的沟通内容",
        draft_json={
            "content": {"status": "CANDIDATE", "value": "先前的沟通内容"},
            "source_segments": ["先前的沟通内容"],
        },
        authority_json={"customer_public_id": cust_owned.public_id},
        committed_json=[],
        version=1,
        created_time=now,
        last_modified_time=now,
    )
    db.add(existing)
    db.commit()

    structurer = _ScriptedStructurer(delay=0.5)
    transport = _ScriptedTransport(
        [
            {
                "action": "call_tools",
                "calls": [
                    {
                        "tool": "upsert_activity_draft",
                        "draft_id": existing.public_id,
                        "source_text": "补充一段客户新反馈",
                    }
                ],
            }
        ]
    )
    runner = QueryLoopRunner(transport=transport)
    from types import SimpleNamespace

    monkeypatch.setattr(
        runner,
        "_settings",
        SimpleNamespace(
            ASSISTANT_LOOP_MAX_STEPS=4,
            ASSISTANT_LOOP_MAX_PARALLEL_READS=4,
            ASSISTANT_LOOP_TOOL_TIMEOUT_SECONDS=0.05,
            ASSISTANT_LOOP_DRAFT_TIMEOUT_SECONDS=0.08,
            ASSISTANT_LOOP_ACTIVITY_INTAKE_TIMEOUT_SECONDS=0.08,
            ASSISTANT_LOOP_BUDGET_SECONDS=5.0,
            ASSISTANT_LOOP_HEAVY_BUDGET_SECONDS=5.0,
            ASSISTANT_LOOP_MODEL_TIMEOUT_SECONDS=5.0,
        ),
    )

    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="补充一段客户新反馈",
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_mode2_to_1",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
    )
    # Simulate ConversationService committing the failed loop reply afterwards.
    db.commit()

    assert result.kind == "error"
    assert result.blocks[0].type == "notice"
    assert result.blocks[0].actions[0].page == "customer_activities"
    assert result.blocks[0].actions[0].customer_public_id == cust_owned.public_id
    db.refresh(existing)
    assert existing.status == AssistantTaskStatus.ACTIVE
    assert existing.waiting_type == "FIELD"
    assert existing.waiting_json == waiting_payload


@pytest.mark.asyncio
async def test_mode1_failure_preserves_intake_resolved_customer_public_id(env_db) -> None:
    """When customer was matched by name during intake, failure fallback still links to that customer."""
    db, conv, cust_owned, _ = env_db
    structurer = _ScriptedStructurer(
        exc=AssistantLLMError("整理返回缺少正文", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
    )
    transport = _ScriptedTransport(
        [
            {
                "action": "call_tools",
                "calls": [
                    {
                        "tool": "upsert_activity_draft",
                        "source_text": "刚刚和星河云智科技有限公司沟通了单点登录排期",
                        "customer_name": "星河云智科技有限公司",
                    }
                ],
            }
        ]
    )
    runner = QueryLoopRunner(transport=transport)
    result = await runner.run(
        db,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="刚刚和星河云智科技有限公司沟通了单点登录排期",
        permission_codes=ALL_PERMS,
        authorization="",
        entry_public_id="acm_mode1_name_link",
        allow_write=True,
        enable_draft_tools=True,
        structurer=structurer,
        quality_gate=_PassGate(),
    )

    assert result.kind == "error"
    assert result.blocks[0].type == "error"
    assert result.blocks[0].actions[0].page == "customer_activities"
    assert result.blocks[0].actions[0].customer_public_id == cust_owned.public_id
    assert list_active_drafts(db, conversation_id=conv.id, team_id=1, user_id=2) == []
