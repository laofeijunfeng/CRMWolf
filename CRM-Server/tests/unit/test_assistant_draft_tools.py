# ruff: noqa: RUF001 -- Chinese user-facing copy.
"""Sales Assistant 3.5 Draft-as-Tool invariants: entity drafts, activity edits, discard/inspect, and loop guards."""

from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

from app.core.database import Base
from app.models.acquisition_source import AcquisitionSource
from app.models.assistant import AssistantAction, AssistantTask, AssistantTaskStatus
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_crm_effect import AssistantCRMEffect
from app.models.assistant_turn import AssistantRequest, AssistantTurn, AssistantTurnEvent
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.deployment import DeploymentInfo
from app.models.opportunity import Opportunity, OpportunityStage
from app.models.procurement import ProcurementMethod, ProcurementStageTemplate
from app.models.product import Product, ProductModule
from app.models.team import Team, UserTeam
from app.models.user import User
from app.services.assistant.confirmation import build_activity_confirmation, persist_activity_confirmation
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ActivityReading, StructureDraftResult
from app.services.assistant.loop.contracts import (
    DiscardDraftCall,
    InspectDraftCall,
    UpsertActivityDraftCall,
    UpsertEntityDraftCall,
)
from app.services.assistant.loop.draft_tools import (
    DraftToolError,
    execute_draft_tool,
    is_heavy_draft_call,
    list_active_drafts,
)
from app.services.assistant.loop.prompt import build_static_prompt
from app.services.assistant.loop.runner import QueryLoopRunner
from app.services.assistant.quality_gate import QualityGateOutcome, StubQualityGate
from app.services.assistant.task_state import load_authority, load_draft, load_waiting
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_as_int(element, compiler, **kwargs):
    return "INTEGER"


ALL_PERMS = frozenset(
    {
        "customer:view:own",
        "customer:create",
        "customer:contact_manage:own",
        "customer:billing_edit:own",
        "invoice:title:create",
        "customer:deployment_manage:own",
        "opportunity:create",
        "opportunity:view:own",
        "customer:follow_up:own",
    }
)


@pytest.fixture
def draft_db(tmp_path, monkeypatch):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'draft-tools.db'}",
        connect_args={"check_same_thread": False},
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
            AcquisitionSource.__table__,
            DeploymentInfo.__table__,
            ProcurementStageTemplate.__table__,
            ProcurementMethod.__table__,
            Product.__table__,
            ProductModule.__table__,
            OpportunityStage.__table__,
            Opportunity.__table__,
            AssistantCRMEffect.__table__,
            AssistantConversation.__table__,
            AssistantConversationEntry.__table__,
            AssistantTask.__table__,
            AssistantAction.__table__,
            AssistantRequest.__table__,
            AssistantTurn.__table__,
            AssistantTurnEvent.__table__,
        ],
    )
    permissions = [SimpleNamespace(code=code) for code in ALL_PERMS]
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *args: permissions,
    )
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = factory()
    conv = AssistantConversation(
        public_id="acv_test_drafts",
        team_id=1,
        user_id=2,
        title="草稿测试会话",
    )
    session.add_all(
        [
            User(id=2, name="销售甲", email="sales2@example.invalid"),
            User(id=9, name="销售乙", email="sales9@example.invalid"),
            Team(id=1, name="测试团队", code="DFT01", owner_id=2),
            UserTeam(user_id=2, team_id=1),
            UserTeam(user_id=9, team_id=1),
            Customer(
                id=10,
                team_id=1,
                account_name="睿狐科技",
                public_id="cus_ruihu",
                city="上海",
                creator_id="2",
                owner_id="2",
            ),
            Contact(
                id=20,
                team_id=1,
                customer_id=10,
                name="李明",
                mobile="13900139000",
                position="技术总监",
            ),
            ProcurementMethod(
                id=50,
                team_id=1,
                code="DIRECT",
                name="直接采购",
                sort_order=1,
                created_by="2",
                is_active=True,
            ),
            ProcurementStageTemplate(
                id=70,
                team_id=1,
                procurement_method_id=50,
                template_code="NEED_CONFIRM",
                stage_name="需求确认",
                win_probability=30,
                sort_order=1,
                is_default_start=True,
                created_by="2",
            ),
            Product(
                id=60,
                public_id="prd_crm",
                team_id=1,
                code="CRM_ENT",
                name="CRMWolf企业版",
                created_by="2",
                is_active=True,
            ),
            ProductModule(
                id=61,
                team_id=1,
                product_id=60,
                code="CORE",
                name="核心模块",
                module_role="BASE",
                is_active=True,
                created_by="2",
            ),
            OpportunityStage(
                id=100,
                team_id=1,
                procurement_method_id=50,
                stage_code="NEED_CONFIRM",
                stage_name="需求确认",
                sort_order=1,
                win_probability=30,
                is_default_start=True,
                is_active=True,
            ),
            Opportunity(
                id=30,
                team_id=1,
                customer_id=10,
                public_id="opp_existing",
                opportunity_number="OPP-001",
                opportunity_name="二期扩容项目",
                product_id=60,
                procurement_method_id=50,
                procurement_stage_id=100,
                user_count=100,
                unit_price=5000,
                license_type="SUBSCRIPTION",
                purchase_type="EXPANSION",
                expected_closing_date=date(2027, 3, 31),
                current_stage_name="需求确认",
                total_amount=500000,
                owner_id="2",
                creator_id="2",
                status="OPEN",
            ),
            conv,
        ]
    )
    session.commit()
    try:
        yield session, conv
    finally:
        session.close()
        engine.dispose()


def _seed_frozen_activity_task(session: Session, conv: AssistantConversation) -> AssistantTask:
    now = business_now()
    customer = session.query(Customer).filter(Customer.public_id == "cus_ruihu").one()
    draft = TaskDraft(
        customer=DraftField(status="ACCEPTED", value=customer.account_name),
        content=DraftField(status="CANDIDATE", value="和客户讨论了年度续约方案和报价节奏"),
        next_action=DraftField(status="CANDIDATE", value="发正式报价单给张总"),
        next_follow_time=DraftField(status="CANDIDATE", value="2026-12-30"),
        content_json={
            "communication_time": "2026-12-26",
            "content": "和客户讨论了年度续约方案和报价节奏",
            "summary": "讨论年度续约方案和报价节奏",
        },
        source_segments=["今天和睿狐科技沟通了年度续约方案和报价节奏，下周三发正式报价单"],
        quality_score=DraftField(status="CANDIDATE", value="82"),
        score_reason="沟通主题、客户诉求和下一步清晰",
        score_detail={"completeness": 82},
        channel_kind="PHONE_CALL",
        channel_status="recognized",
    )
    task = AssistantTask(
        public_id="ast_act_edit_1",
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        task_kind="customer_activity",
        activity_kind="FOLLOW_UP",
        goal="记录睿狐科技跟进",
        status=AssistantTaskStatus.ACTIVE,
        version=1,
        draft_json=draft.model_dump(mode="json"),
        created_time=now,
        last_modified_time=now,
    )
    session.add(task)
    session.flush()
    command, waiting = build_activity_confirmation(
        task,
        draft=draft,
        customer=customer,
        next_follow_time=datetime(2026, 12, 30, 9, 0),
        next_follow_time_granularity="DATE",
    )
    updated, _ = persist_activity_confirmation(
        session, task, draft=draft, command=command, waiting=waiting
    )
    session.commit()
    return updated


@pytest.mark.asyncio
async def test_upsert_entity_draft_creates_form_card_without_committing_to_crm(draft_db) -> None:
    session, conv = draft_db
    contact_count_before = session.query(Contact).count()

    exec_res = await execute_draft_tool(
        UpsertEntityDraftCall(
            tool="upsert_entity_draft",
            entity_kind="contact_create",
            customer_name="睿狐科技",
            fields={"name": "王敏", "position": "采购经理", "mobile": "13800138000"},
            source_text="睿狐科技新增联系人王敏，采购经理，手机13800138000",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
    )

    assert exec_res.card_issued is True
    assert exec_res.task_public_id is not None
    assert exec_res.payload["status"] == "READY_TO_CONFIRM"
    assert exec_res.payload["waiting_type"] == "ENTITY_FORM"
    assert exec_res.payload["bound_customer"] == {"public_id": "cus_ruihu", "name": "睿狐科技"}
    # Invariant: draft tool NEVER writes directly to CRM tables.
    assert session.query(Contact).count() == contact_count_before


@pytest.mark.asyncio
async def test_upsert_entity_draft_intercepts_duplicate_customer_and_opportunity(draft_db) -> None:
    session, conv = draft_db

    dup_customer = await execute_draft_tool(
        UpsertEntityDraftCall(
            tool="upsert_entity_draft",
            entity_kind="customer_create",
            fields={"account_name": "睿狐科技"},
            source_text="新建客户睿狐科技",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
    )
    assert dup_customer.payload["duplicate_found"] is True
    assert dup_customer.payload["waiting_type"] == "OBJECT_SELECTION"

    dup_opp = await execute_draft_tool(
        UpsertEntityDraftCall(
            tool="upsert_entity_draft",
            entity_kind="opportunity_create",
            customer_public_id="cus_ruihu",
            fields={"name": "二期扩容项目", "amount": 500000},
            source_text="给睿狐科技新建商机二期扩容项目",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
    )
    assert dup_opp.payload["duplicate_found"] is True
    assert dup_opp.payload["waiting_type"] == "OBJECT_SELECTION"


@pytest.mark.asyncio
async def test_upsert_entity_draft_enforces_rbac_and_readonly_and_owner_isolation(draft_db) -> None:
    session, conv = draft_db

    with pytest.raises(DraftToolError) as denied:
        await execute_draft_tool(
            UpsertEntityDraftCall(
                tool="upsert_entity_draft",
                entity_kind="customer_create",
                fields={"account_name": "新星科技"},
            ),
            db=session,
            team_id=1,
            user_id=2,
            permission_codes=frozenset({"customer:view:own"}),
            conversation_id=conv.id,
            allow_write=True,
        )
    assert denied.value.code == "PERMISSION_DENIED"

    with pytest.raises(DraftToolError) as readonly:
        await execute_draft_tool(
            UpsertEntityDraftCall(
                tool="upsert_entity_draft",
                entity_kind="customer_create",
                fields={"account_name": "新星科技"},
            ),
            db=session,
            team_id=1,
            user_id=2,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=False,
        )
    assert readonly.value.code == "WRITE_NOT_ALLOWED"

    created = await execute_draft_tool(
        UpsertEntityDraftCall(
            tool="upsert_entity_draft",
            entity_kind="customer_create",
            fields={"account_name": "星河数据"},
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
    )
    assert created.task_public_id is not None
    # Another user in the same team cannot inspect or modify user 2's draft.
    with pytest.raises(DraftToolError) as foreign:
        await execute_draft_tool(
            InspectDraftCall(tool="inspect_draft", draft_id=created.task_public_id),
            db=session,
            team_id=1,
            user_id=9,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=True,
        )
    assert foreign.value.code == "NOT_FOUND"


@pytest.mark.asyncio
async def test_upsert_activity_draft_rescores_resigns_and_fails_closed_below_60(draft_db) -> None:
    session, conv = draft_db
    task = _seed_frozen_activity_task(session, conv)
    old_action_id = load_waiting(task).action_id  # type: ignore[union-attr]

    # Passing score (>= 60): updates communication_time + summary, re-signs frozen card.
    res = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            draft_id=task.public_id,
            communication_time="昨天",
            summary="讨论年度续约价格和分期付款方案",
            quote="把沟通时间改成昨天，摘要改成讨论年度续约价格和分期付款方案",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=True,
                score=88,
                reason="关键细节完整",
                detail={"completeness": 88},
                gap_field=None,
                question=None,
            )
        ),
    )
    assert res.card_issued is True
    assert res.payload["status"] == "READY_TO_CONFIRM"
    assert res.payload["quality_score"] == "88"
    assert res.payload["action_id"] != old_action_id
    session.refresh(task)
    assert load_draft(task).quality_score.value == "88"

    # Failing score (< 60): MUST withdraw confirmation card and ask quality gap.
    low = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            draft_id=task.public_id,
            summary="聊了下",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=False,
                score=42,
                reason="内容过于简略",
                detail={"completeness": 42},
                gap_field="content",
                question="这次具体聊了哪些需求或异议？",
            )
        ),
    )
    assert low.payload["status"] == "DRAFTING"
    assert low.payload["quality_passed"] is False
    session.refresh(task)
    assert load_authority(task).frozen_activity_command is None
    assert load_waiting(task).type == "FIELD"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_discard_and_inspect_draft_lifecycle_and_active_drafts_prompt(draft_db) -> None:
    session, conv = draft_db
    task = _seed_frozen_activity_task(session, conv)

    active = list_active_drafts(session, conversation_id=conv.id, team_id=1, user_id=2)
    assert len(active) == 1
    assert active[0].draft_id == task.public_id
    assert active[0].state == "READY_TO_CONFIRM"

    static_json = build_static_prompt(
        question="把沟通时间改成昨天",
        permission_codes=ALL_PERMS,
        mode="answer",
        active_drafts=[item.model_dump(mode="json") for item in active],
        include_draft_tools=True,
    )
    assert task.public_id in static_json

    inspected = await execute_draft_tool(
        InspectDraftCall(tool="inspect_draft", draft_id=task.public_id),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=False,
    )
    assert inspected.card_issued is False
    assert inspected.payload["status"] == "READY_TO_CONFIRM"

    discarded = await execute_draft_tool(
        DiscardDraftCall(tool="discard_draft", draft_id=task.public_id, reason="用户取消"),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
    )
    assert discarded.discarded is True
    assert discarded.payload["status"] == "DISCARDED"
    session.refresh(task)
    assert task.status == AssistantTaskStatus.CANCELLED
    assert load_waiting(task) is None


class _ScriptedTransport:
    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self._payloads = list(payloads)

    async def ainvoke_structured(self, *, response_model, **kwargs):
        payload = self._payloads.pop(0)
        return response_model.model_validate(payload)


@pytest.mark.asyncio
async def test_loop_enforces_mutation_cap_and_readonly_inspect_stays_readonly(draft_db, monkeypatch) -> None:
    session, conv = draft_db
    task = _seed_frozen_activity_task(session, conv)
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_model_credentials",
        lambda db, team_id: ("https://api.example.invalid", "k", "fake-model"),
    )
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_output_mode",
        lambda db, team_id: "json_object",
    )
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_disable_thinking",
        lambda db, team_id: False,
    )

    # 1. inspect_draft only -> read_only remains True, draft_task_public_id is None.
    inspect_runner = QueryLoopRunner(
        transport=_ScriptedTransport(  # type: ignore[arg-type]
            [
                {"action": "call_tools", "calls": [{"tool": "inspect_draft", "draft_id": task.public_id}]},
                {"action": "answer", "text": "当前草稿处于待确认状态。"},
            ]
        )
    )
    inspect_result = await inspect_runner.run(
        session,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="现在草稿什么状态",
        permission_codes=ALL_PERMS,
        authorization=None,
        entry_public_id="acm_inspect",
        enable_draft_tools=True,
        allow_write=True,
    )
    assert inspect_result.kind == "answer"
    assert inspect_result.read_only is True
    assert inspect_result.draft_task_public_id is None

    # 2. 3rd draft mutation in one turn hits DRAFT_MUTATION_LIMIT (max 2 per turn).
    cap_runner = QueryLoopRunner(
        transport=_ScriptedTransport(  # type: ignore[arg-type]
            [
                {
                    "action": "call_tools",
                    "calls": [
                        {
                            "tool": "upsert_entity_draft",
                            "entity_kind": "customer_create",
                            "fields": {"account_name": "新客户A"},
                        },
                        {
                            "tool": "upsert_entity_draft",
                            "entity_kind": "customer_create",
                            "fields": {"account_name": "新客户B"},
                        },
                    ],
                },
                {
                    "action": "call_tools",
                    "calls": [
                        {
                            "tool": "upsert_entity_draft",
                            "entity_kind": "customer_create",
                            "fields": {"account_name": "新客户C"},
                        }
                    ],
                },
                {"action": "answer", "text": "已准备好草稿，请确认后保存。"},
            ]
        )
    )
    cap_result = await cap_runner.run(
        session,
        team_id=1,
        user_id=2,
        conversation_id=conv.id,
        question="连续建三个客户",
        permission_codes=ALL_PERMS,
        authorization=None,
        entry_public_id="acm_cap",
        enable_draft_tools=True,
        allow_write=True,
    )
    assert cap_result.kind == "answer"
    assert cap_result.draft_task_public_id is not None
    assert cap_result.read_only is False
    # Step 2 (index 1) was rejected by DRAFT_MUTATION_LIMIT.
    assert cap_result.trace[1].status == "FAILED"
    assert cap_result.trace[1].rejected is True
    assert "上限" in (cap_result.trace[1].description or "")


@pytest.mark.asyncio
async def test_all_six_entity_kinds_issue_draft_cards_via_upsert_entity_draft(draft_db) -> None:
    session, conv = draft_db
    cases = [
        ("customer_create", None, None, {"account_name": "云端智联", "city": "杭州"}),
        ("contact_create", "cus_ruihu", None, {"name": "陈静", "mobile": "13700137000"}),
        ("contact_supplement", "cus_ruihu", None, {"name": "李明", "email": "liming@ruihu.example"}),
        ("invoice_title_create", None, None, {"title": "睿狐科技", "taxpayer_id": "91310000MA1K3XYZ12"}),
        ("deployment_create", "cus_ruihu", None, {"deployment_name": "生产环境", "server_address": "10.0.0.10:8080"}),
        ("opportunity_create", "cus_ruihu", None, {"product": "CRMWolf企业版", "decision_maker_count": "3"}),
    ]
    for kind, cus_pid, cus_name, fields in cases:
        res = await execute_draft_tool(
            UpsertEntityDraftCall(
                tool="upsert_entity_draft",
                entity_kind=kind,  # type: ignore[arg-type]
                customer_public_id=cus_pid,
                customer_name=cus_name,
                fields=fields,
                source_text=f"请帮我处理{kind}",
            ),
            db=session,
            team_id=1,
            user_id=2,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=True,
        )
        assert res.card_issued is True, f"{kind} failed to issue card"
        assert res.payload["waiting_type"] == "ENTITY_FORM", f"{kind} got {res.payload}"


@pytest.mark.asyncio
async def test_conversation_service_projects_live_interaction_card_for_draft_tool(draft_db, monkeypatch) -> None:
    from app.models.assistant_settings import AssistantTeamConvention, AssistantUserPreference
    from app.schemas.assistant_conversation import ConversationTextRequest
    from app.services.assistant.conversation import ConversationService

    session, conv = draft_db
    engine = session.get_bind()
    Base.metadata.create_all(
        engine,
        tables=[AssistantTeamConvention.__table__, AssistantUserPreference.__table__],
    )
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_model_credentials",
        lambda db, team_id: ("https://api.example.invalid", "k", "fake-model"),
    )
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_output_mode",
        lambda db, team_id: "json_object",
    )
    monkeypatch.setattr(
        "app.services.assistant.loop.runner.team_disable_thinking",
        lambda db, team_id: False,
    )
    runner = QueryLoopRunner(
        transport=_ScriptedTransport(  # type: ignore[arg-type]
            [
                {
                    "action": "call_tools",
                    "calls": [
                        {
                            "tool": "upsert_entity_draft",
                            "entity_kind": "contact_create",
                            "customer_name": "睿狐科技",
                            "fields": {"name": "赵敏", "mobile": "13600136000"},
                            "source_text": "给睿狐科技新建联系人赵敏，手机13600136000",
                        }
                    ],
                },
                {"action": "answer", "text": "已为睿狐科技准备好新建联系人赵敏的表单草稿，请核对后保存。"},
            ]
        )
    )
    service = ConversationService(loop_runner=runner)
    reply = await service.submit_text(
        session,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            conversation_id=conv.public_id,
            text="给睿狐科技新建联系人赵敏，手机13600136000",
            client_request_id="req_draft_ui_1",
            expected_version=conv.version,
        ),
    )
    view = reply.conversation
    assert view.focused_task is not None
    assert view.focused_task.waiting is not None
    assert view.focused_task.waiting.type == "ENTITY_FORM"
    assistant_msg = next(msg for msg in reversed(view.messages) if msg.role == "assistant")
    assert assistant_msg.task is not None
    assert assistant_msg.task.public_id == view.focused_task.public_id
    assert assistant_msg.ui is not None
    block_types = [block.type for block in assistant_msg.ui.blocks]
    assert "interaction" in block_types


class _FakeActivityStructurer:
    """Deterministic KindStructurer for unit-testing Mode 1 create and Mode 2 supplement without LLM calls."""

    def __init__(self, *, kind: str = "PHONE_FOLLOW_UP", customer_name: str = "睿狐科技") -> None:
        self._kind = kind
        self._customer_name = customer_name

    async def read(self, db, *, team_id: int, user_text: str, question: str | None = None) -> ActivityReading:
        quote = user_text[:8] or "电话"
        return ActivityReading(kind=self._kind, confidence=0.95, evidence_quote=quote)  # type: ignore[arg-type]

    async def structure(self, db, *, team_id: int, kind: str, user_text: str) -> StructureDraftResult:
        normalized_kind = kind if kind in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"} else "FOLLOW_UP"
        return StructureDraftResult(
            kind_confirmed=normalized_kind,  # type: ignore[arg-type]
            customer_name=self._customer_name,
            content=user_text,
            next_action="发正式报价单给李总",
            brief_summary=user_text[:40],
            content_json={
                "content": user_text,
                "summary": user_text[:40],
                "next_action": "发正式报价单给李总",
                "next_follow_time_text": "",
                "next_action_absence_reason": "",
                "participants": {"internal": ["销售甲"], "customer": ["李明"]},
                "action_items": [],
                "risks": [],
            },
        )


@pytest.mark.asyncio
async def test_upsert_activity_draft_mode1_create_issues_ready_to_confirm_card(draft_db) -> None:
    session, conv = draft_db
    res = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            customer_name="睿狐科技",
            activity_kind="PHONE_FOLLOW_UP",
            source_text="今天和睿狐科技李总电话沟通了年度续约方案与报价节奏，预计下周发正式报价单。",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        structurer=_FakeActivityStructurer(),
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=True,
                score=86,
                reason="沟通主题、参与人与下一步清晰",
                detail={"completeness": 86},
                gap_field=None,
                question=None,
            )
        ),
    )

    assert res.card_issued is True
    assert res.task_public_id is not None
    assert res.payload["status"] == "READY_TO_CONFIRM"
    assert res.payload["waiting_type"] == "CONFIRMATION"
    assert res.payload["customer_name"] == "睿狐科技"
    assert res.payload["quality_score"] == "86"
    task = session.query(AssistantTask).filter(AssistantTask.public_id == res.task_public_id).one()
    assert task.status == AssistantTaskStatus.ACTIVE
    assert task.committed_json == []
    assert load_authority(task).frozen_activity_command is not None
    assert load_waiting(task).type == "CONFIRMATION"  # type: ignore[union-attr]



@pytest.mark.asyncio
@pytest.mark.parametrize("activity_kind", ["PHONE_FOLLOW_UP", "ONLINE_MEETING"])
async def test_upsert_activity_draft_without_next_action_issues_confirmation_directly(
    draft_db, activity_kind: str
) -> None:
    class _NoNextActionStructurer(_FakeActivityStructurer):
        async def structure(self, db, *, team_id: int, kind: str, user_text: str) -> StructureDraftResult:
            res = await super().structure(db, team_id=team_id, kind=kind, user_text=user_text)
            return res.model_copy(
                update={
                    "next_action": "",
                    "content_json": {**res.content_json, "next_action": ""},
                }
            )

    session, conv = draft_db
    res = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            customer_name="睿狐科技",
            activity_kind=activity_kind,
            source_text="和睿狐科技李总完成首轮方案沟通，客户确认技术方案符合私有化安全要求，预算正在走内部审批。",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        structurer=_NoNextActionStructurer(kind=activity_kind),
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=True,
                score=84,
                reason="沟通事实、客户反馈与推进信息清晰",
                detail={"completeness": 84},
                gap_field=None,
                question=None,
            )
        ),
    )

    assert res.card_issued is True
    assert res.payload["status"] == "READY_TO_CONFIRM"
    assert res.payload["waiting_type"] == "CONFIRMATION"
    assert res.payload["quality_score"] == "84"
    task = session.query(AssistantTask).filter(AssistantTask.public_id == res.task_public_id).one()
    frozen = load_authority(task).frozen_activity_command
    assert frozen is not None
    assert frozen["next_action"] is None

@pytest.mark.asyncio
async def test_upsert_activity_draft_mode2_supplements_drafting_task_to_ready_to_confirm(draft_db) -> None:
    session, conv = draft_db
    structurer = _FakeActivityStructurer()

    # Step 1: Mode 1 create fails quality gate -> stays in DRAFTING with FIELD waiting, no frozen command.
    initial = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            customer_name="睿狐科技",
            activity_kind="PHONE_FOLLOW_UP",
            source_text="刚和睿狐科技聊了下",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        structurer=structurer,
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=False,
                score=44,
                reason="沟通细节过于简略",
                detail={"completeness": 44},
                gap_field="content",
                question="请补充本次沟通的具体需求、异议和下一步计划。",
            )
        ),
    )
    assert initial.task_public_id is not None
    assert initial.payload["status"] == "DRAFTING"
    assert initial.payload["waiting_type"] == "FIELD"
    task = session.query(AssistantTask).filter(AssistantTask.public_id == initial.task_public_id).one()
    assert load_authority(task).frozen_activity_command is None

    # Step 2: Mode 2 supplement fills gap on the same DRAFTING task -> re-scored and promoted to READY_TO_CONFIRM.
    supplemented = await execute_draft_tool(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft",
            draft_id=initial.task_public_id,
            source_text="补充：客户确认年度续约预算50万，关心私有化SLA，约定发正式报价单和SLA清单。",
            next_action="发正式报价单和SLA清单给李总",
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        structurer=structurer,
        quality_gate=StubQualityGate(
            QualityGateOutcome(
                passed=True,
                score=89,
                reason="补充后事实与下一步清晰完整",
                detail={"completeness": 89},
                gap_field=None,
                question=None,
            )
        ),
    )
    assert supplemented.task_public_id == initial.task_public_id
    assert supplemented.card_issued is True
    assert supplemented.payload["status"] == "READY_TO_CONFIRM"
    assert supplemented.payload["waiting_type"] == "CONFIRMATION"
    assert supplemented.payload["quality_score"] == "89"
    session.refresh(task)
    assert load_authority(task).frozen_activity_command is not None
    assert load_waiting(task).type == "CONFIRMATION"  # type: ignore[union-attr]


def test_is_heavy_draft_call_classifies_tiered_timeout_correctly() -> None:
    # Mode 1 create (no draft_id) and Mode 2 supplement (non-empty source_text) use heavy 150s tier.
    assert is_heavy_draft_call(
        UpsertActivityDraftCall(tool="upsert_activity_draft", source_text="今天拜访了睿狐科技")
    ) is True
    assert is_heavy_draft_call(
        UpsertActivityDraftCall(tool="upsert_activity_draft", customer_name="睿狐科技")
    ) is True
    assert is_heavy_draft_call(
        UpsertActivityDraftCall(tool="upsert_activity_draft", draft_id="ast_1", source_text="补充具体报价细节")
    ) is True

    # Mode 3 whitelist edit (draft_id set, no source_text) and non-activity draft tools use standard tier.
    assert is_heavy_draft_call(
        UpsertActivityDraftCall(tool="upsert_activity_draft", draft_id="ast_1", summary="更新后的摘要")
    ) is False
    assert is_heavy_draft_call(
        UpsertActivityDraftCall(
            tool="upsert_activity_draft", draft_id="ast_1", source_text="   ", communication_time="昨天"
        )
    ) is False
    assert is_heavy_draft_call(
        UpsertEntityDraftCall(tool="upsert_entity_draft", entity_kind="customer_create")
    ) is False
    assert is_heavy_draft_call(DiscardDraftCall(tool="discard_draft", draft_id="ast_1")) is False
    assert is_heavy_draft_call(InspectDraftCall(tool="inspect_draft", draft_id="ast_1")) is False


@pytest.mark.asyncio
async def test_upsert_opportunity_draft_normalizes_chinese_purchase_type_and_detects_duplicate(draft_db) -> None:
    session, conv = draft_db
    res = await execute_draft_tool(
        UpsertEntityDraftCall(
            tool="upsert_entity_draft",
            entity_kind="opportunity_create",
            customer_name="睿狐科技",
            fields={
                "opportunity_name": "二期扩容项目",
                "purchase_type": "扩容增购",
                "user_count": 100,
            },
        ),
        db=session,
        team_id=1,
        user_id=2,
        permission_codes=ALL_PERMS,
        conversation_id=conv.id,
        allow_write=True,
        raw_question="给睿狐科技新建商机「二期扩容项目」100人",
    )
    assert res.task_public_id is not None
    assert res.payload["waiting_type"] == "OBJECT_SELECTION"
    assert res.payload["waiting_field"] == "entity_duplicate"
    task = session.query(AssistantTask).filter(AssistantTask.public_id == res.task_public_id).one()
    entity = load_draft(task).entity
    assert entity is not None
    assert entity.source_text == "给睿狐科技新建商机「二期扩容项目」100人"
    assert entity.submitted["opportunity_create"]["purchase_type"] == "EXPANSION"


@pytest.mark.asyncio
async def test_active_task_with_committed_activity_reports_committed_and_rejects_edits(draft_db) -> None:
    session, conv = draft_db
    task = _seed_frozen_activity_task(session, conv)
    # Simulate post-commit state: activity receipt written while task stays ACTIVE for follow-up proposals.
    task.committed_json = [{"kind": "customer_activity", "public_id": "1061"}]
    task.waiting_type = "FOLLOW_UP_DISPOSITION"
    task.waiting_field = "follow_up_disposition"
    task.waiting_json = {
        "type": "FOLLOW_UP_DISPOSITION",
        "field": "follow_up_disposition",
        "question_id": "q_disp_1",
        "prompt": "后续提案",
    }

    drafts = list_active_drafts(session, conversation_id=conv.id, team_id=1, user_id=2)
    assert any(d.draft_id == task.public_id and d.state == "COMMITTED" for d in drafts)

    with pytest.raises(DraftToolError) as exc_info:
        await execute_draft_tool(
            UpsertActivityDraftCall(
                tool="upsert_activity_draft",
                draft_id=task.public_id,
                communication_time="前天",
            ),
            db=session,
            team_id=1,
            user_id=2,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=True,
        )
    assert exc_info.value.code == "ALREADY_COMMITTED"
    assert "客户动态" in exc_info.value.message

    with pytest.raises(DraftToolError) as discard_exc:
        await execute_draft_tool(
            DiscardDraftCall(tool="discard_draft", draft_id=task.public_id),
            db=session,
            team_id=1,
            user_id=2,
            permission_codes=ALL_PERMS,
            conversation_id=conv.id,
            allow_write=True,
        )
    assert discard_exc.value.code == "ALREADY_COMMITTED"
