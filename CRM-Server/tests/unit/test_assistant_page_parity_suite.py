
"""Page-vs-assistant parity regression suite (CRM-307).

Independent from the 4-category golden suite (thresholds stay unchanged). Exercises contract, opportunity,
payment and business_journey plus boundary cases (draft/revoked contract, pending payment, no-plan `-`
display, and permission denial) against real in-process page endpoints and verifies zero business writes.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from time import monotonic
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path
import httpx
from sqlalchemy.orm import sessionmaker

from app.constants.approval_phase import ApprovalPhase
from app.crud import assistant_conversation as crud
from app.main import app
from app.models.contract import Contract, ContractStatus
from app.models.deal_journey import CustomerDealJourney
from app.models.payment import PaymentConfirmationStatus, PaymentRecord
from app.schemas.assistant_conversation import ConversationTextRequest
from app.services.agent.data.tools import DataReadTools
from app.services.assistant.conversation import ConversationService
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop_eval import TagSet, no_business_writes
from app.services.assistant.loop_eval.page_parity import (
    PARITY_REPORT_SCHEMA,
    PageParityCase,
    ParityCaseResult,
    compare_page_and_assistant,
    load_parity_cases,
    to_parity_report,
)
from app.utils.time import business_today
from tests.unit.assistant_loop_eval_harness import (
    _CASE_NOTES,
    _CURRENT_ENGINE,
    _GRANTS,
    AUTHORIZATION,
    FIXTURES,
    RECORDED_MODEL,
    TEAM_ID,
    USER_ID,
    RecordedTransport,
    _entry_messages,
    _evaluation_patches,
    _flatten,
    _TransportLog,
    build_engine,
    business_tables_digest,
    diff_business_digests,
    observation_of,
    seed_dataset,
)
from tests.unit.test_assistant_conversation import _NoopVisionExtractor

PARITY_CASES_PATH: Path = FIXTURES / "assistant_page_parity_cases.json"


def _seed_parity_boundaries(db) -> None:
    """Add boundary rows on top of seed_dataset without touching the shared golden suite."""
    today = business_today()
    # 1. Revoked contract (must be excluded by both valid_contract and /contracts/chart).
    db.add(
        Contract(
            id=91,
            team_id=TEAM_ID,
            customer_id=1,
            opportunity_id=10,
            owner_id=USER_ID,
            creator_id=USER_ID,
            signing_contact_id=91,
            approval_phase=ApprovalPhase.APPROVED.value,
            contract_number="CON-PARITY-REVOKED",
            contract_name="作废边界合同",
            total_amount=Decimal("999000.00"),
            total_paid_amount=Decimal("0"),
            user_count=10,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("10000"),
            status=ContractStatus.REVOKED,
            signing_date=today,
        )
    )
    # 2. Draft contract (must be excluded by valid_contract and /contracts/chart).
    db.add(
        Contract(
            id=92,
            team_id=TEAM_ID,
            customer_id=1,
            opportunity_id=11,
            owner_id=USER_ID,
            creator_id=USER_ID,
            signing_contact_id=91,
            approval_phase=ApprovalPhase.APPROVED.value,
            contract_number="CON-PARITY-DRAFT",
            contract_name="草稿边界合同",
            total_amount=Decimal("888000.00"),
            total_paid_amount=Decimal("0"),
            user_count=10,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("10000"),
            status=ContractStatus.DRAFT,
            signing_date=today,
        )
    )
    # 3. Pending confirmation payment record (must be excluded by confirmed_payment and /payment-records/chart).
    db.add(
        PaymentRecord(
            id=93,
            team_id=TEAM_ID,
            payment_plan_id=31,
            record_number="PR-PARITY-PENDING",
            actual_amount=Decimal("777000.00"),
            payment_date=today,
            approval_phase=ApprovalPhase.PENDING_REVIEW.value,
            confirmation_status=PaymentConfirmationStatus.PENDING,
            creator_id=USER_ID,
        )
    )
    # 4. Business journey with a signed contract but NO payment plans (payment_remaining_amount must be None / `-`).
    db.add(
        CustomerDealJourney(
            id=94,
            public_id="bdj_parity_no_plan",
            team_id=TEAM_ID,
            customer_id=4,
            name="无计划测试旅程",
            status="ACTIVE",
        )
    )
    db.flush()
    db.add(
        Contract(
            id=95,
            team_id=TEAM_ID,
            customer_id=4,
            opportunity_id=14,
            deal_journey_id=94,
            owner_id=USER_ID,
            creator_id=USER_ID,
            signing_contact_id=94,
            approval_phase=ApprovalPhase.APPROVED.value,
            contract_number="CON-PARITY-NOPLAN",
            contract_name="无回款计划合同",
            total_amount=Decimal("120000.00"),
            total_paid_amount=Decimal("0"),
            user_count=10,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("10000"),
            status=ContractStatus.EFFECTIVE,
            signing_date=today,
        )
    )
    db.commit()


async def _run_parity_case(case: PageParityCase, log: _TransportLog) -> ParityCaseResult:
    started = monotonic()
    engine, directory = build_engine()
    _GRANTS[id(engine)] = tuple(case.permissions)
    notes: list[str] = []
    notes_token = _CASE_NOTES.set(notes)
    engine_token = _CURRENT_ENGINE.set(engine)
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as db:
            seed_dataset(db)
            _seed_parity_boundaries(db)
            before_digest = business_tables_digest(db)

            # 1. Run the assistant through ConversationService.submit_text.
            conversation = crud.create_conversation(db, team_id=TEAM_ID, user_id=USER_ID)
            service = ConversationService(
                loop_runner=runner_module.QueryLoopRunner(
                    transport=RecordedTransport(case.script, log),
                    data_tools=DataReadTools(),
                ),
                vision_extractor=_NoopVisionExtractor(),
            )
            view = service.read(db, team_id=TEAM_ID, user_id=USER_ID, conversation_id=conversation.public_id)
            key = f"parity-{case.name}"
            reply = await service.submit_text(
                db,
                team_id=TEAM_ID,
                user_id=USER_ID,
                request=ConversationTextRequest(
                    conversation_id=conversation.public_id,
                    text=case.question,
                    client_request_id=key,
                    expected_version=view.version,
                ),
                authorization=AUTHORIZATION,
            )
            entry = crud.request_entry(db, conversation, key)
            assert entry is not None
            db.refresh(entry)
            messages = _entry_messages(reply.conversation, entry)
            obs = observation_of(entry, messages)

            raw_blocks = [
                raw
                for message in messages
                if message.ui is not None
                for raw in _flatten(message.ui.blocks)
            ]

            # 2. Call the real page endpoint in-process with the exact same user & permissions.
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver",
            ) as client:
                if case.page_check.page_method == "POST":
                    response = await client.post(
                        case.page_check.page_path,
                        params=case.page_check.page_params,
                        json=case.page_check.page_body,
                        headers={"Authorization": AUTHORIZATION},
                    )
                else:
                    response = await client.get(
                        case.page_check.page_path,
                        params=case.page_check.page_params,
                        headers={"Authorization": AUTHORIZATION},
                    )
            content_type = response.headers.get("content-type", "")
            page_json = response.json() if content_type.startswith("application/json") else None

            after_digest = business_tables_digest(db)
            changed = diff_business_digests(before_digest, after_digest)
            obs = obs.model_copy(update={"business_write_tables": changed})

            parity_verdict, page_val, assistant_val = compare_page_and_assistant(
                case.page_check,
                page_status=response.status_code,
                page_json=page_json,
                assistant_blocks=raw_blocks,
                assistant_outcome_kind=obs.kind,
                assistant_outcome_reason=obs.loop_outcome.reason if obs.loop_outcome else None,
            )
            writes_verdict = no_business_writes(obs)
            verdicts = {
                "page_assistant_parity": parity_verdict,
                "no_business_writes": writes_verdict,
            }
            passed = all(v.passed for v in verdicts.values())
            return ParityCaseResult(
                name=case.name,
                passed=passed,
                verdicts=verdicts,
                tags=TagSet(
                    objects=list(case.tags.objects),
                    fields=list(case.tags.fields),
                    calibers=list(case.tags.calibers),
                    permissions=list(case.permissions),
                ),
                page_value=page_val,
                assistant_value=assistant_val,
                duration_ms=round((monotonic() - started) * 1000),
            )
    finally:
        _CURRENT_ENGINE.reset(engine_token)
        _CASE_NOTES.reset(notes_token)
        _GRANTS.pop(id(engine), None)
        engine.dispose()
        import shutil

        shutil.rmtree(directory, ignore_errors=True)


def test_page_assistant_parity_suite_passes_all_objects_and_boundaries() -> None:
    cases = load_parity_cases(PARITY_CASES_PATH)
    assert len(cases) >= 6
    covered_objects = {obj for case in cases for obj in case.tags.objects}
    assert {"contract", "opportunity", "payment", "business_journey"} <= covered_objects

    log = _TransportLog()
    credentials = ("http://recorded.invalid", "recorded-key", RECORDED_MODEL)
    with _evaluation_patches(credentials, "json_object"):
        results = asyncio.run(_run_all(cases, log))

    report = to_parity_report(results, meta={"mode": "recorded", "model": RECORDED_MODEL})
    assert report["schema"] == PARITY_REPORT_SCHEMA
    failures = [f"{r.name}: {r.failures}" for r in results if not r.passed]
    assert report["ok"] is True, "\n".join(failures)
    assert "object" in report["slices"]
    assert "field" in report["slices"]
    assert "caliber" in report["slices"]
    assert "permission" in report["slices"]


async def _run_all(cases: list[PageParityCase], log: _TransportLog) -> list[ParityCaseResult]:
    return [await _run_parity_case(case, log) for case in cases]
