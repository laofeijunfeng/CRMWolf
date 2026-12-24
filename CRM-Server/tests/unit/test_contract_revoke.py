"""CRM-216 contract revoke: request, blockers, TOCTOU, approval, invalidation, and unblocking."""
from __future__ import annotations

import asyncio
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):  # noqa: ARG001
    return "INTEGER"


from app.api import contracts as contracts_api  # noqa: E402
from app.constants.approval_phase import ApprovalPhase  # noqa: E402
from app.constants.business_types import ALL_BUSINESS_TYPES, BusinessType  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.crud.approval import approval_crud  # noqa: E402
from app.crud.contract import contract_crud  # noqa: E402
from app.crud.contract_revoke import PENDING_GUARD  # noqa: E402
from app.crud.payment import payment_plan_crud  # noqa: E402
from app.models.approval import (  # noqa: E402
    Approval,
    ApprovalAction,
    ApprovalFlow,
    ApprovalNode,
    ApprovalParticipant,
    ApprovalRecord,
    ApprovalStatus,
)
from app.models.contract import Contract, ContractStatus, PaymentStatus  # noqa: E402
from app.models.contract_change import ContractChangeRequest  # noqa: E402
from app.models.contract_revoke import ContractRevokeRequest  # noqa: E402
from app.models.customer import Customer  # noqa: E402
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress  # noqa: E402
from app.models.deal_journey import (  # noqa: E402
    CustomerDealJourney,
    CustomerDealJourneyEvent,
    DealJourneyStatus,
)
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus  # noqa: E402
from app.models.license_application import LicenseApplication, LicenseApplicationStatus  # noqa: E402
from app.models.opportunity import Opportunity, OpportunityStatus  # noqa: E402
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord  # noqa: E402
from app.models.role import Role  # noqa: E402
from app.models.user import User, UserStatus  # noqa: E402
from app.models.user_role import UserRole  # noqa: E402
from app.schemas.approval import ApprovalActionRequest  # noqa: E402
from app.services import approval_transaction_manager as manager_module  # noqa: E402
from app.services import contract_revoke as contract_revoke_module  # noqa: E402
from app.services.approval_transaction_manager import approval_transaction_manager  # noqa: E402
from app.services.contract_change import ContractChangeError, contract_change_service  # noqa: E402
from app.services.contract_revoke import (  # noqa: E402
    ContractNotFoundError,
    ContractRevokeAttachment,
    ContractRevokeError,
    contract_revoke_service,
)
from app.services.deal_journey_service import deal_journey_service  # noqa: E402
from app.services.file_storage import FileStorageService  # noqa: E402
from app.services.opportunity_presenter import opportunity_loss_unavailable_reason  # noqa: E402

TEAM_ID = 1
SALES_DIRECTOR_ROLE = 11
OTHER_TEAM_ID = 2
CREATOR_ID = "7"
OTHER_USER_ID = "8"


@pytest.fixture
def db_session(monkeypatch, tmp_path):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerLegacySourceProgress.__table__,
        Opportunity.__table__,
        Contract.__table__,
        ApprovalFlow.__table__,
        ApprovalNode.__table__,
        Approval.__table__,
        ApprovalRecord.__table__,
        ApprovalParticipant.__table__,
        ContractChangeRequest.__table__,
        ContractRevokeRequest.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        LicenseApplication.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
    ]
    seen_index_names: set[str] = set()
    removed_indexes: list[tuple[object, object]] = []
    for table in tables:
        for index in list(table.indexes):
            if index.name in seen_index_names:
                table.indexes.discard(index)
                removed_indexes.append((table, index))
            else:
                seen_index_names.add(index.name)
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for table, index in removed_indexes:
            table.indexes.add(index)

    monkeypatch.setattr(
        manager_module.outbound_notification_job_service,
        "enqueue_pending_for_approval",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(contract_revoke_module, "file_storage_service", FileStorageService(base_dir=str(tmp_path)))
    session = sessionmaker(bind=engine)()
    session.add(User(id=7, email="creator@example.com", name="创建人", status=UserStatus.ACTIVE))
    session.add(User(id=8, email="other@example.com", name="他人", status=UserStatus.ACTIVE))
    session.add(User(id=9, email="reviewer@example.com", name="审批人", status=UserStatus.ACTIVE))
    role = Role(id=SALES_DIRECTOR_ROLE, team_id=TEAM_ID, name="销售总监", template_key="sales_director")
    session.add(role)
    session.flush()
    session.add(UserRole(user_id=9, role_id=role.id, team_id=TEAM_ID))
    session.add(Customer(id=1, team_id=TEAM_ID, account_name="测试客户", city="北京", creator_id=CREATOR_ID))
    session.add(
        Opportunity(
            id=1,
            team_id=TEAM_ID,
            opportunity_number="OPP-REV-001",
            opportunity_name="测试商机",
            customer_id=1,
            total_amount=Decimal("100000.00"),
            user_count=100,
            unit_price=Decimal("1000.00"),
            license_type="SUBSCRIPTION",
            purchase_type="NEW",
            expected_closing_date=date(2026, 6, 30),
            owner_id=CREATOR_ID,
            creator_id=CREATOR_ID,
            status=OpportunityStatus.WON.value,
        )
    )
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _make_flow(db, *, team_id=TEAM_ID, min_amount=1, max_amount=1_000_000, flow_code="CON_FLOW", nodes=1):
    flow = ApprovalFlow(
        team_id=team_id,
        flow_name=f"合同审批-{flow_code}",
        flow_code=flow_code,
        business_type=BusinessType.CONTRACT,
        min_amount=min_amount,
        max_amount=max_amount,
        is_active=1,
    )
    db.add(flow)
    db.flush()
    for order in range(1, nodes + 1):
        db.add(
            ApprovalNode(
                team_id=team_id,
                flow_id=flow.id,
                node_name=f"节点{order}",
                node_code=f"{flow_code}_N{order}",
                node_order=order,
                approver_roles=[SALES_DIRECTOR_ROLE],
                approver_users=[],
            )
        )
    db.commit()
    return flow


def _make_contract(db, *, team_id=TEAM_ID, total_amount="100000.00", contract_number="CON-REV-001", **overrides):
    values = dict(
        team_id=team_id,
        contract_number=contract_number,
        contract_name=f"撤销测试合同-{contract_number}",
        customer_id=1,
        opportunity_id=1,
        signing_contact_id=1,
        user_count=10,
        total_amount=Decimal(total_amount),
        license_type="SUBSCRIPTION",
        subscription_years=2,
        standard_unit_price=Decimal("5000.00"),
        status=ContractStatus.SIGNED,
        approval_phase=ApprovalPhase.APPROVED.value,
        owner_id=CREATOR_ID,
        creator_id=CREATOR_ID,
    )
    values.update(overrides)
    contract = Contract(**values)
    db.add(contract)
    db.commit()
    db.refresh(contract)
    return contract


def _make_plan(db, contract: Contract, *, status: PaymentPlanStatus = PaymentPlanStatus.PENDING, amount: str = "50000.00", plan_number: str | None = None):
    plan = PaymentPlan(
        team_id=contract.team_id,
        contract_id=contract.id,
        plan_number=plan_number or f"PLAN-{contract.id}-{db.query(PaymentPlan).count() + 1}",
        stage_name="首付款",
        planned_amount=Decimal(amount),
        due_date=date(2026, 6, 1),
        status=status,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return plan


def _decide(db, revoke, action):
    approval = approval_crud.get_pending_by_entity(db, BusinessType.CONTRACT_REVOKE, revoke.id, TEAM_ID)
    assert approval is not None
    request = ApprovalActionRequest(action=action, comment="意见", updated_time=approval.updated_time)
    return approval_crud.approve(db, approval, request, approver_id="9", approver_name="审批人")


def test_business_type_registered():
    assert BusinessType.CONTRACT_REVOKE == "CONTRACT_REVOKE"
    assert BusinessType.CONTRACT_REVOKE not in ALL_BUSINESS_TYPES


def test_revoke_lifecycle_approves_and_invalidates_unpaid_plans(db_session):
    _make_flow(db_session)
    contract = _make_contract(db_session)
    pending_plan = _make_plan(db_session, contract, status=PaymentPlanStatus.PENDING)
    overdue_plan = _make_plan(db_session, contract, status=PaymentPlanStatus.OVERDUE)

    revoke = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=contract.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="客户项目取消，双方书面确认终止签约",
        attachment=ContractRevokeAttachment(
            filename="confirm.pdf",
            content=b"%PDF-1.4 test",
            content_type="application/pdf",
        ),
    )
    assert revoke.approval_phase == ApprovalPhase.PENDING_REVIEW.value
    assert revoke.pending_guard == PENDING_GUARD
    assert revoke.attachment_name == "confirm.pdf"
    assert revoke.fulfillment_snapshot_json["pending_payment_plan_count"] == 2

    approval = approval_crud.get_pending_by_entity(
        db_session,
        BusinessType.CONTRACT_REVOKE,
        revoke.id,
        TEAM_ID,
    )
    assert approval is not None
    assert approval.status == ApprovalStatus.PENDING

    _decide(db_session, revoke, ApprovalAction.APPROVE)

    db_session.refresh(contract)
    db_session.refresh(revoke)
    db_session.refresh(pending_plan)
    db_session.refresh(overdue_plan)

    assert contract.status == ContractStatus.REVOKED
    assert contract.revoked_at is not None
    assert revoke.approval_phase == ApprovalPhase.APPROVED.value
    assert revoke.pending_guard is None
    assert revoke.applied_at is not None
    assert pending_plan.status == PaymentPlanStatus.INVALIDATED
    assert overdue_plan.status == PaymentPlanStatus.INVALIDATED

    # Invalidated plans remain terminal even when update_status runs
    payment_plan_crud.update_status(db_session, pending_plan)
    db_session.refresh(pending_plan)
    assert pending_plan.status == PaymentPlanStatus.INVALIDATED


def test_revoke_approval_completes_the_journey_whose_other_contract_is_paid(db_session):
    """CRM-311 acceptance 3: the revoke leaves the journey's contract scope, so the
    journey completes the moment the revoke takes effect, not at the next payment."""
    _make_flow(db_session)
    journey = CustomerDealJourney(
        team_id=TEAM_ID, customer_id=1, primary_opportunity_id=1, name="撤销后完成",
        status=DealJourneyStatus.WON,
    )
    db_session.add(journey)
    db_session.commit()
    paid = _make_contract(
        db_session, contract_number="CON-PAID-1", deal_journey_id=journey.id,
        payment_status=PaymentStatus.COMPLETED,
    )
    blocking = _make_contract(db_session, contract_number="CON-BLOCK-1", deal_journey_id=journey.id)
    _make_plan(db_session, blocking)
    assert deal_journey_service.refresh_closure_status(db_session, journey.id).status == DealJourneyStatus.WON
    db_session.commit()

    revoke = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=blocking.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="合同签错，重新签署",
    )
    _decide(db_session, revoke, ApprovalAction.APPROVE)

    db_session.refresh(blocking)
    db_session.refresh(journey)
    assert blocking.status == ContractStatus.REVOKED
    assert paid.payment_status == PaymentStatus.COMPLETED
    assert journey.status == DealJourneyStatus.COMPLETED
    assert journey.closed_at is not None


def test_revoke_permissions_and_cross_team(db_session):
    _make_flow(db_session)
    contract = _make_contract(db_session)

    can_other, reason_other, _ = contract_revoke_service.evaluate_request_eligibility(db_session, contract, OTHER_USER_ID)
    assert can_other is False
    assert reason_other is not None

    with pytest.raises(ContractRevokeError):
        contract_revoke_service.create_request(
            db_session,
            team_id=TEAM_ID,
            contract_id=contract.id,
            actor_id=OTHER_USER_ID,
            actor_name="其他用户",
            reason="他人越权尝试撤销",
        )

    with pytest.raises(ContractNotFoundError):
        contract_revoke_service.create_request(
            db_session,
            team_id=OTHER_TEAM_ID,
            contract_id=contract.id,
            actor_id=CREATOR_ID,
            actor_name="测试销售",
            reason="跨团队尝试撤销",
        )


def test_revoke_blocked_by_fulfillment_and_status(db_session):
    _make_flow(db_session)

    # Draft contract cannot be revoked
    draft_contract = _make_contract(
        db_session,
        contract_number="CON-DRAFT",
        status=ContractStatus.DRAFT,
        approval_phase=ApprovalPhase.DRAFT.value,
    )
    can, reason, _ = contract_revoke_service.evaluate_request_eligibility(db_session, draft_contract, CREATOR_ID)
    assert can is False and reason is not None

    # Payment record blocks revoke
    c_pay = _make_contract(db_session, contract_number="CON-PAY")
    plan = _make_plan(db_session, c_pay)
    db_session.add(
        PaymentRecord(
            team_id=TEAM_ID,
            payment_plan_id=plan.id,
            record_number="PAY-001",
            actual_amount=Decimal("1000.00"),
            payment_date=date(2026, 2, 1),
            creator_id=CREATOR_ID,
            approval_phase=ApprovalPhase.APPROVED.value,
        )
    )
    db_session.commit()
    can, reason, snap = contract_revoke_service.evaluate_request_eligibility(db_session, c_pay, CREATOR_ID)
    assert can is False
    assert snap.payment_record_count == 1
    assert "回款" in (reason or "")

    # Invoice application blocks revoke
    c_inv = _make_contract(db_session, contract_number="CON-INV")
    inv_plan = _make_plan(db_session, c_inv)
    db_session.add(
        InvoiceApplication(
            team_id=TEAM_ID,
            contract_id=c_inv.id,
            customer_id=1,
            opportunity_id=1,
            payment_plan_id=inv_plan.id,
            application_number="INV-001",
            invoice_amount=Decimal("1000.00"),
            invoice_type="VAT_NORMAL",
            status=InvoiceApplicationStatus.DRAFT,
            applicant_id=CREATOR_ID,
            invoice_title_type="COMPANY",
            invoice_title_text="测试客户",
            invoice_taxpayer_id="91110000000000000X",
        )
    )
    db_session.commit()
    can, reason, snap = contract_revoke_service.evaluate_request_eligibility(db_session, c_inv, CREATOR_ID)
    assert can is False
    assert snap.invoice_count == 1
    assert "开票" in (reason or "")

    # License application blocks revoke
    c_lic = _make_contract(db_session, contract_number="CON-LIC")
    db_session.add(
        LicenseApplication(
            team_id=TEAM_ID,
            contract_id=c_lic.id,
            customer_id=1,
            application_number="LIC-001",
            license_type="OFFICIAL",
            authorized_users=10,
            status=LicenseApplicationStatus.DRAFT,
            applicant_id=CREATOR_ID,
        )
    )
    db_session.commit()
    can, reason, snap = contract_revoke_service.evaluate_request_eligibility(db_session, c_lic, CREATOR_ID)
    assert can is False
    assert snap.license_count == 1
    assert "License" in (reason or "")

    # Pending contract change blocks revoke
    c_chg = _make_contract(db_session, contract_number="CON-CHG")
    db_session.add(
        ContractChangeRequest(
            team_id=TEAM_ID,
            contract_id=c_chg.id,
            creator_id=CREATOR_ID,
            reason="金额变更",
            change_items_json=[{"key": "contract_amount", "old_value": "100000.00", "new_value": "120000.00"}],
            approval_phase=ApprovalPhase.PENDING_REVIEW.value,
            pending_guard=PENDING_GUARD,
        )
    )
    db_session.commit()
    can, reason, snap = contract_revoke_service.evaluate_request_eligibility(db_session, c_chg, CREATOR_ID)
    assert can is False
    assert snap.pending_change_count == 1
    assert "变更" in (reason or "")


def test_toctou_recheck_blocks_approve_if_invoice_added_mid_flight(db_session):
    _make_flow(db_session)
    contract = _make_contract(db_session)
    plan = _make_plan(db_session, contract)

    revoke = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=contract.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="项目暂停撤销合同",
    )
    approval = approval_crud.get_pending_by_entity(
        db_session,
        BusinessType.CONTRACT_REVOKE,
        revoke.id,
        TEAM_ID,
    )
    assert approval is not None

    # Simulate concurrent invoice inserted after revoke submission
    db_session.add(
        InvoiceApplication(
            team_id=TEAM_ID,
            contract_id=contract.id,
            customer_id=1,
            opportunity_id=1,
            payment_plan_id=plan.id,
            application_number="INV-TOCTOU",
            invoice_amount=Decimal("5000.00"),
            invoice_type="VAT_NORMAL",
            status=InvoiceApplicationStatus.DRAFT,
            applicant_id=CREATOR_ID,
            invoice_title_type="COMPANY",
            invoice_title_text="测试客户",
            invoice_taxpayer_id="91110000000000000X",
        )
    )
    db_session.commit()

    with pytest.raises(ValueError, match="开票"):
        _decide(db_session, revoke, ApprovalAction.APPROVE)
    db_session.rollback()
    db_session.refresh(contract)
    db_session.refresh(plan)
    assert contract.status == ContractStatus.SIGNED
    assert plan.status == PaymentPlanStatus.PENDING


def test_reject_and_cancel_clear_pending_guard_and_allow_resubmit(db_session):
    _make_flow(db_session)
    contract = _make_contract(db_session)

    revoke1 = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=contract.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="第一次撤销原因",
    )
    # Duplicate pending revoke blocked
    with pytest.raises(ContractRevokeError):
        contract_revoke_service.create_request(
            db_session,
            team_id=TEAM_ID,
            contract_id=contract.id,
            actor_id=CREATOR_ID,
            actor_name="测试销售",
            reason="重复撤销申请",
        )

    # Pending revoke also blocks contract change
    with pytest.raises(ContractChangeError):
        contract_change_service.create_request(
            db_session,
            team_id=TEAM_ID,
            contract_id=contract.id,
            actor_id=CREATOR_ID,
            actor_name="测试销售",
            new_amount=Decimal("120000.00"),
            reason="变更金额",
        )

    _decide(db_session, revoke1, ApprovalAction.REJECT)
    db_session.refresh(revoke1)
    assert revoke1.approval_phase == ApprovalPhase.REJECTED.value
    assert revoke1.pending_guard is None

    # Can submit a second revoke and withdraw/cancel it
    revoke2 = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=contract.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="第二次撤销原因",
    )
    approval2 = approval_crud.get_pending_by_entity(
        db_session,
        BusinessType.CONTRACT_REVOKE,
        revoke2.id,
        TEAM_ID,
    )
    assert approval2 is not None
    approval_crud.cancel(db_session, approval2, user_id=CREATOR_ID)
    db_session.refresh(revoke2)
    db_session.refresh(contract)
    assert revoke2.approval_phase == ApprovalPhase.DRAFT.value
    assert revoke2.pending_guard is None
    assert contract.status == ContractStatus.SIGNED


def test_revoked_contract_unblocks_opportunity_for_loss_and_recontract(db_session):
    _make_flow(db_session)
    contract = _make_contract(db_session, opportunity_id=1)
    opp = db_session.query(Opportunity).filter(Opportunity.id == 1).first()

    # While SIGNED, opportunity cannot be marked lost and has an active contract
    assert opportunity_loss_unavailable_reason(db_session, opp, TEAM_ID) is not None
    assert contract_crud.get_by_opportunity_id(db_session, 1, TEAM_ID) is not None

    revoke = contract_revoke_service.create_request(
        db_session,
        team_id=TEAM_ID,
        contract_id=contract.id,
        actor_id=CREATOR_ID,
        actor_name="测试销售",
        reason="客户毁约",
    )
    _decide(db_session, revoke, ApprovalAction.APPROVE)
    # After REVOKED, opportunity is unblocked for loss and re-contracting
    assert opportunity_loss_unavailable_reason(db_session, opp, TEAM_ID) is None
    assert contract_crud.get_by_opportunity_id(db_session, 1, TEAM_ID) is None


def test_api_revoke_boundary_and_no_storage_path_leak(monkeypatch):
    def reject(*args, **kwargs):
        raise ContractRevokeError("该合同存在回款记录，无法撤销")

    monkeypatch.setattr(contracts_api.contract_revoke_service, "create_request", reject)
    with pytest.raises(HTTPException) as err:
        asyncio.run(
            contracts_api.create_contract_revoke(
                1, '{"reason":"客户取消"}', None, 1, SimpleNamespace(id=7), SimpleNamespace()
            )
        )
    assert err.value.status_code == 400

    def create(db, **kwargs):
        return SimpleNamespace(
            id=11,
            contract_id=1,
            creator_id="7",
            reason="客户取消",
            approval_phase="pending_review",
            fulfillment_snapshot_json={
                "payment_record_count": 0,
                "invoice_count": 0,
                "license_count": 0,
                "pending_change_count": 0,
                "pending_revoke_count": 0,
                "pending_payment_plan_count": 1,
            },
            attachment_name="proof.pdf",
            attachment_size=123,
            attachment_mime_type="application/pdf",
            attachment_path="/secret/private/proof.pdf",
            applied_at=None,
            created_time=datetime(2026, 12, 1),
            updated_time=datetime(2026, 12, 1),
        )

    monkeypatch.setattr(contracts_api.contract_revoke_service, "create_request", create)
    result = asyncio.run(
        contracts_api.create_contract_revoke(
            1, '{"reason":"客户取消"}', None, 1, SimpleNamespace(id=7), SimpleNamespace()
        )
    )
    dumped = result.model_dump()
    assert "attachment_path" not in dumped
    assert dumped["fulfillment_snapshot"]["pending_payment_plan_count"] == 1
