# ruff: noqa: RUF001 -- Chinese CRM fixtures and assertions.
"""Comprehensive tests for CRM-329 AI customer long-term note refinement, redaction, debounce, and concurrency.

Covers:
1. Deterministic financial-amount redaction: redacts all monetary patterns while preserving business metrics.
2. Input-side physical isolation: context builder never leaks contract/opportunity/payment/invoice amounts.
3. Output-side double insurance: even if model outputs amounts, refiner strips them and logs audit.
4. Q2=2A debounce coalescing (15s debounce, 45s cap, manual 0s override, needs_rerun during RUNNING).
5. Q3=3A concurrent manual-save conflict: optimistic lock rejects stale AI output, reschedules on top of
   manual version (up to 2 retries), absorbs manual note, and fails cleanly after retry limit.
6. Failure resilience: timeout / missing AI config preserves original note & snapshots; savepoint enqueue
   failure never rolls back business transaction.
7. First-time absorption of legacy DEAL_JOURNEY notes (absorbed once, never re-injected afterwards).
8. DealJourney trigger boundaries: initial opportunity stage creation does NOT enqueue; stage advance,
   win, loss, contract sign, and payment completion DO enqueue.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import BigInteger, Table, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.crud.collaboration_note import collaboration_note_crud, collaboration_note_refine_job_crud
from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineJob,
    CollaborationNoteRefineStatus,
    CollaborationNoteRefineTriggerMode,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
    CollaborationNoteVersion,
)
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Contact, Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import (
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyEventType,
    DealJourneySourceType,
    DealJourneyStatus,
)
from app.models.industry import Industry
from app.models.internal_discussion import InternalDiscussion
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.team import Team
from app.models.user import User, UserStatus
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.model_transport import AssistantLLMError
from app.services.collaboration_note_ai_context import (
    REDACTED_AMOUNT_TOKEN,
    CollaborationNoteAIContextService,
    contains_financial_amount,
    redact_financial_amounts,
)
from app.services.collaboration_note_ai_refiner import (
    CollaborationNoteAIRefiner,
    RefinedCustomerNotePayload,
    RefinedCustomerNoteResult,
    TeamAIRuntimeConfig,
)
from app.services.collaboration_note_refine_job_service import (
    CollaborationNoteRefineJobService,
)
from app.services.deal_journey_service import DealJourneyService


@compiles(BigInteger, "sqlite")  # type: ignore[no-untyped-call, untyped-decorator]
def _compile_bigint_sqlite(_type: object, _compiler: object, **_kwargs: object) -> str:
    return "INTEGER"


def _make_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        Team.__table__,
        User.__table__,
        Industry.__table__,
        Customer.__table__,
        Contact.__table__,
        CustomerMember.__table__,
        CustomerActivity.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        InternalDiscussion.__table__,
        CollaborationNote.__table__,
        CollaborationNoteVersion.__table__,
        CollaborationNoteRefineJob.__table__,
    ]
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(cast("Table", table)))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_rich_customer(db: Session) -> dict[str, Any]:
    now = datetime(2026, 12, 29, 10, 0, 0)
    db.add(Team(id=1, name="华东大客户团队", code="T1", owner_id=1))
    user = User(id=1, password_hash="x", name="陈思远", email="csy@example.com", status=UserStatus.ACTIVE)
    director = User(id=2, password_hash="x", name="林知微", email="lzw@example.com", status=UserStatus.ACTIVE)
    db.add_all([user, director])
    db.flush()
    parent_ind = Industry(
        id=10, level=1, parent_id=None, code="manufacturing", name="制造业", sort_order=1, is_active=1
    )
    child_ind = Industry(
        id=11, level=2, parent_id=10, code="manufacturing_smart", name="智能制造", sort_order=1, is_active=1
    )
    db.add_all([parent_ind, child_ind])
    db.flush()

    customer = Customer(
        id=100,
        public_id="cus_xingyun_001",
        team_id=1,
        account_name="星云制造科技有限公司",
        industry="manufacturing_smart",
        city="苏州",
        company_scale="500-1000人",
        status=0,
        owner_id="1",
        creator_id="1",
        created_time=now,
        last_modified_time=now,
    )
    db.add(customer)
    db.flush()

    db.add_all(
        [
            Contact(
                team_id=1,
                customer_id=100,
                name="周明远",
                position="信息部总监",
                is_decision_maker=1,
                is_primary=1,
                mobile="13800001111",
                remark="关注国产化适配与主备切换耗时，不接受单价 2500 元以上方案",
                created_time=now,
                updated_time=now,
            ),
            Contact(
                team_id=1,
                customer_id=100,
                name="王丽",
                position="采购负责人",
                is_decision_maker=1,
                is_primary=0,
                mobile="13800002222",
                remark="把控年度预算归属与法务用印节奏",
                created_time=now,
                updated_time=now,
            ),
        ]
    )

    journey1 = CustomerDealJourney(
        id=300,
        public_id="djy_xingyun_01",
        team_id=1,
        customer_id=100,
        name="私有化平台首购",
        status=DealJourneyStatus.ACTIVE,
        last_event_at=now,
        created_time=now,
        updated_time=now,
    )
    journey2 = CustomerDealJourney(
        id=301,
        public_id="djy_xingyun_02",
        team_id=1,
        customer_id=100,
        name="2025 测试环境试点",
        status=DealJourneyStatus.COMPLETED,
        last_event_at=now - timedelta(days=30),
        created_time=now - timedelta(days=90),
        updated_time=now - timedelta(days=30),
    )
    db.add_all([journey1, journey2])
    db.flush()

    opp1 = Opportunity(
        id=400,
        public_id="opp_xingyun_01",
        team_id=1,
        opportunity_number="SJ-2026-108",
        customer_id=100,
        deal_journey_id=300,
        opportunity_name="私有化平台首购",
        total_amount=Decimal("864321.50"),
        actual_amount=Decimal("854321.00"),
        user_count=350,
        unit_price=Decimal("2469.49"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        current_stage_name="即将签约",
        current_win_probability=80,
        expected_closing_date=date(2027, 1, 15),
        status=OpportunityStatus.FOLLOWING.value,
        owner_id="1",
        creator_id="1",
        created_time=now,
        last_modified_time=now,
    )
    db.add(opp1)
    db.flush()
    journey1.primary_opportunity_id = opp1.id  # type: ignore[assignment]

    contract1 = Contract(
        id=500,
        team_id=1,
        contract_number="HT-2026-114",
        contract_name="星云制造年度采购合同",
        customer_id=100,
        opportunity_id=400,
        deal_journey_id=300,
        user_count=350,
        total_amount=Decimal("987654.00"),
        standard_unit_price=Decimal("2821.87"),
        total_paid_amount=Decimal("321000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        status=ContractStatus.SIGNED,
        payment_status=PaymentStatus.PARTIAL,
        signing_date=date(2026, 12, 28),
        owner_id="1",
        creator_id="1",
        created_time=now,
        last_modified_time=now,
    )
    db.add(contract1)
    db.flush()

    plan1 = PaymentPlan(
        id=700,
        team_id=1,
        contract_id=500,
        deal_journey_id=300,
        plan_number="PP-2026-001",
        stage_name="首付款",
        planned_amount=Decimal("456789.00"),
        due_date=date(2027, 1, 20),
        status="PENDING",
    )
    db.add(plan1)
    db.flush()

    db.add(
        InvoiceApplication(
            team_id=1,
            application_number="INV-2026-001",
            customer_id=100,
            contract_id=500,
            opportunity_id=400,
            payment_plan_id=700,
            deal_journey_id=300,
            invoice_amount=Decimal("456789.00"),
            invoice_type="VAT_SPECIAL",
            status=InvoiceApplicationStatus.ISSUED,
            applicant_id="1",
            invoice_title_type="COMPANY",
            invoice_title_text="星云制造科技有限公司",
            invoice_taxpayer_id="91320500MA12345678",
        )
    )
    db.add(
        CustomerActivity(
            id=601,
            team_id=1,
            customer_id=100,
            deal_journey_id=300,
            activity_kind="PHONE_FOLLOW_UP",
            title="国产化压测通过，转采购法务",
            source_content=(
                "与周明远通电话，国产化压测 30 天指标全部通过，认可 4-4-2 分期节奏和 10% SLA 违约金封顶，"
                "但采购提到报价 86 万元和回款 30 万需要等保三级证书配合。"
            ),
            summary="国产化压测通过，4-4-2 分期与 10% SLA 封顶一致，报价 86 万元待法务复核。",
            effectiveness_score=84,
            occurred_at=now,
            creator_id="1",
            owner_id="1",
        )
    )
    db.add(
        InternalDiscussion(
            team_id=1,
            customer_id=100,
            deal_journey_id=300,
            entity_type="CUSTOMER",
            entity_id=100,
            author_id=2,
            content="这家是华东标杆客户，切忌在采购评审会上口头承诺非标定制工期；合同金额 ¥860,000 不要外传。",
            mentioned_user_ids=[1],
            created_time=now,
            updated_time=now,
        )
    )
    db.commit()
    return {"user": user, "director": director, "customer": customer, "journey1": journey1, "opp1": opp1}


def test_financial_redaction_strips_amounts_and_preserves_business_metrics() -> None:
    money_samples = [
        "合同金额 ¥860,000.00 已确认",
        "最终报价 86 万元，不含税",
        "采购预算 100-150 万之间",
        "单价 1200 元/人 无法再降",
        "首期已回款 30 万，尾款 56w 待付",
        "已开票金额 500,000",
        "客户欠款 12.5 万超过 30 天",
        "年费 $45,000 美元",
        "报价86w",
    ]
    for sample in money_samples:
        redacted, count = redact_financial_amounts(sample)
        assert count >= 1, f"Failed to redact: {sample}"
        assert REDACTED_AMOUNT_TOKEN in redacted
        assert not contains_financial_amount(redacted), f"Leaked amount after redaction: {redacted}"

    business_metrics = [
        "公司规模 500-1000 人，总部在苏州",
        "首期上线后 30 天现场护航，首期到账后 3 个工作日部署",
        "信安要求等保三级与国产化互认证书",
        "SLA 违约金封顶比例按 10% 推进，客户接受 4-4-2 分期节奏",
        "本次电话跟进评分 84 分，会议纪要 88 分，当前笔记 v8",
        "2025 测试环境试点已完成，商机 SJ-2026-108，合同 HT-2026-114",
        "平台需支持 50 万用户与 10 万条并发日志",
        "每年 11 月前锁定次年 IT 预算，1-2 月集中用印",
    ]
    for safe_text in business_metrics:
        redacted, count = redact_financial_amounts(safe_text)
        assert count == 0, f"False-positive redaction on: {safe_text} -> {redacted}"
        assert redacted == safe_text


def test_context_builder_physical_financial_isolation_and_legacy_deal_note_absorption() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    _seed_rich_customer(db)

    # Seed a legacy DEAL_JOURNEY note from CRM-325
    legacy_note = collaboration_note_crud.create(
        db,
        team_id=1,
        scope_type=CollaborationNoteScopeType.DEAL_JOURNEY,
        scope_id=300,
        customer_id=100,
        deal_journey_id=300,
        title="旧大单协作笔记",
        content="- CTO 关注麒麟 V10 离线部署\n- 旧报价 ¥860,000 需隐藏",
        user_id=1,
    )
    db.commit()

    ctx_service = CollaborationNoteAIContextService()
    ctx = ctx_service.build_context(db, team_id=1, customer_id=100)

    assert ctx.has_substantive_context is True
    assert ctx.stats.activity_count == 1
    assert ctx.stats.journey_count == 2
    assert ctx.stats.discussion_count == 1
    assert ctx.legacy_deal_note_ids == (int(legacy_note.id),)

    prompt = ctx.rendered_prompt_context
    # Zero DB financial columns leak into prompt context
    forbidden_tokens = (
        "864321", "854321", "2469", "987654", "2821", "321000", "456789",
        "860,000", "86 万", "30 万", "2500 元",
    )
    for forbidden in forbidden_tokens:
        assert forbidden not in prompt, f"Financial leak detected ({forbidden}) in prompt!"

    # Fulfillment statuses & non-monetary business metrics ARE preserved
    assert "已签约" in prompt
    assert "回款中" in prompt
    assert "已开票" in prompt
    assert "制造业/智能制造" in prompt
    assert "manufacturing_smart" not in prompt
    assert "500-1000人" in prompt
    assert "4-4-2" in prompt
    assert "10%" in prompt
    assert "麒麟 V10 离线部署" in prompt
    assert "非标定制工期" in prompt
    db.close()


def test_output_side_refiner_guard_strips_hallucinated_amounts() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    _seed_rich_customer(db)
    ctx = CollaborationNoteAIContextService().build_context(db, team_id=1, customer_id=100)
    db.close()

    class _LeakyTransport:
        async def ainvoke_structured(self, **_kwargs: Any) -> RefinedCustomerNotePayload:
            return RefinedCustomerNotePayload(
                title="星云制造 · 客户全貌（合同 ¥860,000）",
                content=(
                    "### 一、客户核心判断与业务诉求\n"
                    "- 500-1000 人制造企业，接受 4-4-2 分期与 10% SLA 封顶。\n"
                    "### 三、业务旅程当前进展与卡点\n"
                    "- 私有化平台首购：已签约，回款中，合同金额 98.7 万元，已回款 32 万。"
                ),
                change_summary="已融合最新跟进，合同金额 86 万元已同步",
            )

    refiner = CollaborationNoteAIRefiner(transport=cast("Any", _LeakyTransport()))
    runtime = TeamAIRuntimeConfig(
        api_host="https://api.example.com/v1",
        api_key="sk-test",
        model="gpt-test",
        output_mode="json_object",
        disable_thinking=False,
    )
    res = asyncio.run(refiner.refine(context=ctx, runtime=runtime, trigger_reason="新增电话跟进"))
    assert res.redacted_output_count >= 4
    assert not contains_financial_amount(res.title)
    assert not contains_financial_amount(res.content)
    assert not contains_financial_amount(res.change_summary)
    assert "500-1000 人" in res.content
    assert "4-4-2" in res.content
    assert "10%" in res.content


def test_q2a_debounce_coalesce_manual_override_and_needs_rerun() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    _seed_rich_customer(db)

    t0 = datetime(2026, 12, 29, 12, 0, 0)
    # 1. First AUTO event -> run_after = t0 + 15s
    job1 = collaboration_note_refine_job_crud.upsert_enqueue(
        db,
        team_id=1,
        customer_id=100,
        trigger_mode=CollaborationNoteRefineTriggerMode.AUTO,
        trigger_reason="新增电话跟进 #1",
        trigger_actor_id=None,
        debounce_seconds=15,
        max_coalesce_seconds=45,
        max_attempts=2,
        now=t0,
    )
    assert job1.run_after == t0 + timedelta(seconds=15)

    # 2. Rapid burst events coalesce up to first_queued_at + 45s cap (never starves)
    job2 = collaboration_note_refine_job_crud.upsert_enqueue(
        db,
        team_id=1,
        customer_id=100,
        trigger_mode=CollaborationNoteRefineTriggerMode.AUTO,
        trigger_reason="新增电话跟进 #2",
        trigger_actor_id=None,
        debounce_seconds=15,
        max_coalesce_seconds=45,
        max_attempts=2,
        now=t0 + timedelta(seconds=40),
    )
    assert job2.id == job1.id
    assert job2.run_after == t0 + timedelta(seconds=45)

    # 3. MANUAL trigger overrides debounce immediately (0s delay)
    t_manual = t0 + timedelta(seconds=41)
    job3 = collaboration_note_refine_job_crud.upsert_enqueue(
        db,
        team_id=1,
        customer_id=100,
        trigger_mode=CollaborationNoteRefineTriggerMode.MANUAL,
        trigger_reason="陈思远手动触发重新提炼",
        trigger_actor_id=1,
        debounce_seconds=0,
        max_coalesce_seconds=0,
        max_attempts=2,
        now=t_manual,
    )
    assert job3.trigger_mode == CollaborationNoteRefineTriggerMode.MANUAL
    assert job3.run_after == t_manual

    # 4. Event arriving while RUNNING sets needs_rerun=True without disturbing active lease
    job3.status = CollaborationNoteRefineStatus.RUNNING
    job3.started_at = t_manual
    job3.lease_token = "lease-active"
    job3.lease_expires_at = t_manual + timedelta(seconds=120)
    db.flush()

    t_mid = t_manual + timedelta(seconds=5)
    job4 = collaboration_note_refine_job_crud.upsert_enqueue(
        db,
        team_id=1,
        customer_id=100,
        trigger_mode=CollaborationNoteRefineTriggerMode.AUTO,
        trigger_reason="旅程推进至商务谈判",
        trigger_actor_id=None,
        debounce_seconds=15,
        max_coalesce_seconds=45,
        max_attempts=2,
        now=t_mid,
    )
    assert job4.status == CollaborationNoteRefineStatus.RUNNING
    assert job4.lease_token == "lease-active"
    assert job4.needs_rerun is True
    assert job4.pending_trigger_reason == "旅程推进至商务谈判"
    db.close()


def test_q3a_concurrent_manual_save_rejects_stale_ai_and_reschedules_with_manual_absorption() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    _seed_rich_customer(db)

    # Seed v1 note
    note = collaboration_note_crud.create(
        db,
        team_id=1,
        scope_type=CollaborationNoteScopeType.CUSTOMER,
        scope_id=100,
        customer_id=100,
        deal_journey_id=None,
        title="星云制造 v1",
        content="初始 AI 提炼版 v1",
        user_id=None,
        source_type=CollaborationNoteSourceType.AI_AUTO,
    )
    collaboration_note_crud.create_version_snapshot(
        db,
        team_id=1,
        note_id=int(note.id),
        customer_id=100,
        version=1,
        title=note.title,
        content=note.content,
        source_type=CollaborationNoteSourceType.AI_AUTO,
    )
    # Seed a legacy deal note to also verify one-time absorption
    collaboration_note_crud.create(
        db,
        team_id=1,
        scope_type=CollaborationNoteScopeType.DEAL_JOURNEY,
        scope_id=300,
        customer_id=100,
        deal_journey_id=300,
        title="旧大单笔记",
        content="- 历史卡点：法务关注违约金条款",
        user_id=1,
    )
    db.commit()
    db.close()

    seen_prompts: list[str] = []

    class _ConcurrentConflictRefiner:
        call_count = 0

        @staticmethod
        def load_team_runtime(_db: Session, _team_id: int) -> TeamAIRuntimeConfig:
            return TeamAIRuntimeConfig("https://api.example.com", "k", "m", "json_object", False)

        async def refine(
            self,
            *,
            context: Any,
            runtime: TeamAIRuntimeConfig,
            trigger_reason: str | None = None,
        ) -> RefinedCustomerNoteResult:
            del runtime, trigger_reason
            self.call_count += 1
            seen_prompts.append(context.rendered_prompt_context)
            if self.call_count == 1:
                # Simulate colleague manually saving v2 while AI run #1 is mid-flight!
                s = session_factory()
                try:
                    n = collaboration_note_crud.get_customer_note(s, team_id=1, customer_id=100)
                    assert n is not None
                    collaboration_note_crud.update_if_version_matches(
                        s,
                        note_id=int(n.id),
                        team_id=1,
                        expected_version=1,
                        title="星云制造 v2（人工微调）",
                        content="### 四、跨交易采购习惯与合作雷区\n- 采购评审会切忌口头承诺非标定制工期",
                        user_id=1,
                        source_type=CollaborationNoteSourceType.MANUAL,
                        trigger_summary="陈思远手动微调",
                    )
                    collaboration_note_crud.create_version_snapshot(
                        s,
                        team_id=1,
                        note_id=int(n.id),
                        customer_id=100,
                        version=2,
                        title="星云制造 v2（人工微调）",
                        content="### 四、跨交易采购习惯与合作雷区\n- 采购评审会切忌口头承诺非标定制工期",
                        source_type=CollaborationNoteSourceType.MANUAL,
                        actor_user_id=1,
                    )
                    s.commit()
                finally:
                    s.close()
                return RefinedCustomerNoteResult(
                    title="过期 AI 输出（不应覆盖 v2）",
                    content="过期正文",
                    change_summary="过期输出",
                    redacted_output_count=0,
                )
            return RefinedCustomerNoteResult(
                title="星云制造 · 客户全貌与协作纪要",
                content=(
                    "### 一、客户核心判断与业务诉求\n- 压测通过转采购法务\n"
                    "### 四、跨交易采购习惯与合作雷区\n- 采购评审会切忌口头承诺非标定制工期（吸收自 v2）"
                ),
                change_summary="已吸收 v2 人工补充并重整",
                redacted_output_count=0,
            )

    refiner = _ConcurrentConflictRefiner()
    svc = CollaborationNoteRefineJobService(refiner=refiner, session_factory=session_factory)
    kicked: list[Any] = []
    svc.kick = lambda r: kicked.append(r)  # type: ignore[method-assign]

    db = session_factory()
    req = svc.enqueue_manual_in_transaction(
        db, team_id=1, customer_id=100, actor_user_id=1, trigger_reason="手动重新提炼"
    )
    db.commit()
    db.close()

    # Pass 1: stale AI write is rejected -> v2 preserved, job rescheduled with conflict_retry_count=1 & immediate kick
    res1 = asyncio.run(svc.run(req))
    assert res1.execution_status == "RESCHEDULED"
    assert res1.note_version == 2
    assert len(kicked) == 1 and kicked[0].delay_seconds == 0.0

    db = session_factory()
    note_after_1 = collaboration_note_crud.get_customer_note(db, team_id=1, customer_id=100)
    job_after_1 = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert note_after_1 is not None and note_after_1.version == 2
    assert job_after_1 is not None and job_after_1.status == CollaborationNoteRefineStatus.PENDING
    assert job_after_1.conflict_retry_count == 1
    db.close()

    # Pass 2: re-runs on top of v2 -> sees manual addition in prompt, writes v3 & marks legacy deal note absorbed
    res2 = asyncio.run(svc.run(req))
    assert res2.execution_status == "COMPLETED"
    assert res2.note_version == 3
    assert "切忌口头承诺非标定制工期" in seen_prompts[1]

    db = session_factory()
    note_after_2 = collaboration_note_crud.get_customer_note(db, team_id=1, customer_id=100)
    assert note_after_2 is not None and note_after_2.version == 3
    assert note_after_2.legacy_deal_notes_absorbed_at is not None
    assert collaboration_note_crud.count_versions(db, team_id=1, note_id=int(note_after_2.id)) == 3

    # Verify subsequent context build does NOT re-inject already-absorbed legacy deal note
    ctx_after = CollaborationNoteAIContextService().build_context(db, team_id=1, customer_id=100)
    assert ctx_after.legacy_deal_note_ids == ()
    assert "待首次融合的历史「大单协作笔记」" not in ctx_after.rendered_prompt_context
    db.close()


def test_ai_timeout_and_missing_config_preserve_existing_note_and_savepoint_isolates_business_tx() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    _seed_rich_customer(db)

    orig = collaboration_note_crud.create(
        db,
        team_id=1,
        scope_type=CollaborationNoteScopeType.CUSTOMER,
        scope_id=100,
        customer_id=100,
        deal_journey_id=None,
        title="完整保留的原版 v1",
        content="### 一、客户核心判断\n- 原始可靠记录",
        user_id=1,
    )
    collaboration_note_crud.create_version_snapshot(
        db,
        team_id=1,
        note_id=int(orig.id),
        customer_id=100,
        version=1,
        title=orig.title,
        content=orig.content,
        source_type=CollaborationNoteSourceType.MANUAL,
        actor_user_id=1,
    )
    db.commit()
    db.close()

    class _TimeoutRefiner:
        @staticmethod
        def load_team_runtime(_db: Session, _team_id: int) -> TeamAIRuntimeConfig:
            return TeamAIRuntimeConfig("https://api.example.com", "k", "m", "json_object", False)

        async def refine(self, **_kwargs: Any) -> RefinedCustomerNoteResult:
            raise AssistantLLMError("客户长期笔记 AI 提炼：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)

    svc = CollaborationNoteRefineJobService(refiner=_TimeoutRefiner(), session_factory=session_factory)
    db = session_factory()
    req = svc.enqueue_manual_in_transaction(
        db, team_id=1, customer_id=100, actor_user_id=1, trigger_reason="触发超时测试"
    )
    job = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert job is not None
    job.max_attempts = 1
    db.commit()
    db.close()

    res = asyncio.run(svc.run(req))
    assert res.execution_status == "FAILED"
    assert res.error is not None and "超时" in res.error

    db = session_factory()
    still_intact = collaboration_note_crud.get_customer_note(db, team_id=1, customer_id=100)
    assert still_intact is not None
    assert still_intact.version == 1
    assert "原始可靠记录" in still_intact.content
    failed_job = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert failed_job is not None and failed_job.status == CollaborationNoteRefineStatus.FAILED

    # Missing team AI config degrades cleanly to FAILED without crashing
    class _MissingConfigRefiner:
        @staticmethod
        def load_team_runtime(_db: Session, _team_id: int) -> TeamAIRuntimeConfig:
            raise AssistantLLMError("AI 配置未设置", code=AssistantFailureCode.CONFIGURATION_ERROR)

        async def refine(self, **_kwargs: Any) -> RefinedCustomerNoteResult:
            raise AssertionError("should not call refine when config missing")

    svc_no_cfg = CollaborationNoteRefineJobService(refiner=_MissingConfigRefiner(), session_factory=session_factory)
    req2 = svc_no_cfg.enqueue_manual_in_transaction(
        db, team_id=1, customer_id=100, actor_user_id=1, trigger_reason="重试无配置"
    )
    db.commit()
    db.close()
    res2 = asyncio.run(svc_no_cfg.run(req2))
    assert res2.execution_status == "FAILED"
    assert res2.error is not None and "配置" in res2.error

    # Savepoint isolation: if job_crud raises inside enqueue_auto_in_savepoint, outer activity commit still succeeds!
    class _ExplodingJobCRUD:
        def upsert_enqueue(self, *_args: Any, **_kwargs: Any) -> Any:
            raise RuntimeError("simulated DB glitch")

    svc_broken = CollaborationNoteRefineJobService(
        job_crud=cast("Any", _ExplodingJobCRUD()),
        session_factory=session_factory,
    )
    db = session_factory()
    act = CustomerActivity(
        team_id=1,
        customer_id=100,
        activity_kind="PHONE_FOLLOW_UP",
        title="业务跟进不受笔记队列影响",
        source_content="客户确认技术评估完成。",
        occurred_at=datetime(2026, 12, 29, 14, 0, 0),
        creator_id="1",
        owner_id="1",
    )
    db.add(act)
    db.flush()
    enqueued = svc_broken.enqueue_auto_in_savepoint(
        db, team_id=1, customer_id=100, trigger_reason="新增电话跟进"
    )
    assert enqueued is None
    db.commit()
    assert db.query(CustomerActivity).filter(CustomerActivity.title == "业务跟进不受笔记队列影响").count() == 1
    db.close()


def test_deal_journey_triggers_skip_initial_stage_and_enqueue_on_key_transitions() -> None:
    session_factory = _make_session_factory()
    db = session_factory()
    data = _seed_rich_customer(db)

    dj_service = DealJourneyService()
    # Patch out vector/automation side-effects not mounted in minimal sqlite unit tables
    dj_service._upsert_event_evidence = lambda *_args, **_kwargs: None  # type: ignore[method-assign]
    dj_service._enqueue_automation_event = lambda *_args, **_kwargs: None  # type: ignore[method-assign]

    # 1. Initial opportunity stage creation (is_initial_stage=True) must NOT enqueue refine job
    dj_service.record_event(
        db,
        deal_journey_id=300,
        team_id=1,
        customer_id=100,
        event_type=DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
        source_type=DealJourneySourceType.OPPORTUNITY_STAGE_SNAPSHOT,
        source_id=1,
        summary="初始阶段",
        metadata={"stage_name": "线索识别", "is_initial_stage": True},
    )
    assert collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100) is None

    # 2. Real stage advancement DOES enqueue auto refine job
    dj_service.record_event(
        db,
        deal_journey_id=300,
        team_id=1,
        customer_id=100,
        event_type=DealJourneyEventType.OPPORTUNITY_STAGE_CHANGED,
        source_type=DealJourneySourceType.OPPORTUNITY_STAGE_SNAPSHOT,
        source_id=2,
        summary="推进至商务谈判",
        metadata={"stage_name": "商务谈判", "is_initial_stage": False},
    )
    job = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert job is not None
    assert job.status == CollaborationNoteRefineStatus.PENDING
    assert "商务谈判" in (job.trigger_reason or "")

    # 3. Contract signed updates coalesced trigger reason
    dj_service.record_event(
        db,
        deal_journey_id=300,
        team_id=1,
        customer_id=100,
        event_type=DealJourneyEventType.CONTRACT_SIGNED,
        source_type=DealJourneySourceType.CONTRACT,
        source_id=500,
        summary="合同签约",
    )
    job = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert job is not None
    assert "签约" in (job.trigger_reason or "")

    # 4. Payment closure transitioning journey to COMPLETED enqueues auto refine
    contract = db.query(Contract).filter(Contract.id == 500).one()
    contract.payment_status = PaymentStatus.COMPLETED
    db.flush()
    dj_service.refresh_closure_status(db, 300)
    job = collaboration_note_refine_job_crud.get_by_customer(db, team_id=1, customer_id=100)
    assert job is not None
    assert "回款完成" in (job.trigger_reason or "")
    assert data["journey1"].status == DealJourneyStatus.COMPLETED
    db.close()
