from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.api import contracts as contracts_api
from app.api import deployment as deployment_api
from app.api import license_application as license_application_api
from app.api import opportunities as opportunities_api
from app.api import payments as payments_api
from app.constants.approval_phase import ApprovalPhase
from app.models.contract import ContractStatus
from app.models.license_application import LicenseApplicationStatus
from app.models.payment import PaymentPlanStatus
from app.schemas.contract import ContractCreate, ContractInternalCreate
from app.schemas.deployment import DeploymentInfoInternalCreate

from app.schemas.license_application import LicenseApplicationInternalCreate

class _RequestData(SimpleNamespace):
    """Small Pydantic-model stand-in for API inputs used by these unit tests."""

    def model_copy(self, *, update=None):
        values = vars(self).copy()
        values.update(update or {})
        return type(self)(**values)


def _customer() -> SimpleNamespace:
    return SimpleNamespace(
        id=101,
        public_id="cus_101",
        account_name="越秀金融",
        industry=None,
        city="广州",
        address=None,
        company_scale=None,
        status=1,
        owner_id="9",
    )


def _opportunity_relation() -> SimpleNamespace:
    return SimpleNamespace(
        id=301,
        public_id="opp_301",
        opportunity_name="企业版采购",
        owner_id="9",
        purchase_type="NEW",
    )


def _opportunity() -> SimpleNamespace:
    return SimpleNamespace(
        id=301,
        public_id="opp_301",
        opportunity_number="OPP-301",
        team_id=2,
        customer_id=101,
        trade_party_customer_id=None,
        opportunity_name="企业版采购",
        approval_phase=ApprovalPhase.APPROVED.value,
        current_stage_name="POC",
        current_stage_snapshot_id=None,
        current_win_probability=60,
        total_amount=Decimal("120000"),
        user_count=100,
        unit_price=Decimal("1200"),
        subscription_years=1,
        decision_maker_count=2,
        expected_closing_date=date(2026, 12, 31),
        procurement_stage_id=3,
        win_probability=60,
        purchase_type="NEW",
        license_type="SUBSCRIPTION",
        owner_id="9",
        creator_id="9",
        status=0,
        deal_journey_id=None,
        loss_reason=None,
        actual_amount=None,
        actual_closing_date=None,
        created_time=datetime(2026, 8, 29, 10, 0),
        last_modified_time=datetime(2026, 8, 29, 10, 0),
        version=1,
        procurement_method_id=2,
    )


def _contract() -> SimpleNamespace:
    return SimpleNamespace(
        id=401,
        team_id=2,
        customer_id=101,
        opportunity_id=301,
        contract_name="企业版采购合同",
        contract_number="HT-2026-001",
        status=ContractStatus.DRAFT,
        approval_phase=ApprovalPhase.DRAFT.value,
        payment_status="UNPAID",
        total_amount=Decimal("120000"),
        standard_unit_price=Decimal("1200"),
        user_count=100,
        license_type="SUBSCRIPTION",
        subscription_years=1,
        signing_contact_id=201,
        owner_id="9",
        creator_id="9",
        created_time=datetime(2026, 8, 29, 10, 0),
        last_modified_time=datetime(2026, 8, 29, 10, 0),
        signing_date=None,
        effective_date=None,
        expiry_date=None,
        contract_file_path=None,
        contract_file_name=None,
        contract_file_size=None,
        contract_file_mime_type=None,
        customer=_customer(),
        opportunity=_opportunity_relation(),
    )


def _payment_plan() -> SimpleNamespace:
    return SimpleNamespace(
        id=501,
        team_id=2,
        contract_id=401,
        stage_name="首付款",
        plan_number="PLAN-001",
        planned_amount=Decimal("50000"),
        due_date=date(2026, 9, 1),
        notes=None,
        status=PaymentPlanStatus.PENDING,
        created_time=datetime(2026, 8, 29, 10, 0),
        last_modified_time=datetime(2026, 8, 29, 10, 0),
        paid_amount=Decimal("0"),
        remaining_amount=Decimal("50000"),
        invoice_count=0,
        invoiced_amount=Decimal("0"),
        contract=_contract(),
        payment_records=[],
    )


def _payment_record() -> SimpleNamespace:
    plan = _payment_plan()
    return SimpleNamespace(
        id=601,
        team_id=2,
        payment_plan_id=501,
        payment_plan=plan,
        record_number="PAY-001",
        actual_amount=Decimal("50000"),
        actual_payer_name="越秀金融",
        payment_date=date(2026, 9, 10),
        proof_attachment=None,
        notes=None,
        confirmation_status="PENDING",
        approval_phase=ApprovalPhase.DRAFT.value,
        approval_id=None,
        approval=None,
        creator_id="9",
        creator_name="张三",
        commission_member_id="9",
        commission_member_name="张三",
        created_time=datetime(2026, 8, 29, 10, 0),
        invoice_title_text=None,
        owner_name=None,
    )


def _deployment_info() -> SimpleNamespace:
    return SimpleNamespace(
        id=901,
        team_id=2,
        customer_id=101,
        deployment_name="生产环境",
        server_address="https://crm.example.com",
        authorized_users=200,
        is_default=True,
        created_time=datetime(2026, 8, 29, 10, 0),
        last_modified_time=datetime(2026, 8, 29, 10, 0),
        customer=_customer(),
    )


def _license_application() -> SimpleNamespace:
    return SimpleNamespace(
        id=1001,
        team_id=2,
        customer_id=101,
        application_number="LIC-202608-001",
        deployment_info_id=901,
        contract_id=401,
        product_id=None,
        product_name="Apifox",
        product=None,
        authorized_users=80,
        expiry_date=date(2027, 8, 2),
        is_permanent=False,
        license_type="OFFICIAL",
        enterprise_id=None,
        supported_modules="desktop,web",
        server_license_code=None,
        client_license_code=None,
        remark="正式授权",
        status=LicenseApplicationStatus.DRAFT,
        approval_phase=ApprovalPhase.DRAFT.value,
        applicant_id="9",
        approver_id=None,
        approved_time=None,
        approval_id=None,
        license_code=None,
        created_time=datetime(2026, 8, 29, 10, 0),
        last_modified_time=datetime(2026, 8, 29, 10, 0),
        customer=_customer(),
        deployment_info=_deployment_info(),
        contract=_contract(),
        opportunity=None,
    )


class _FakeQuery:
    def __init__(self, value=None):
        self.value = value

    def options(self, *args, **kwargs):
        return self

    def filter(self, *criteria):
        return self

    def first(self):
        return self.value


class _FakeResult:
    def __init__(self, value=None):
        self.value = value

    def first(self):
        return self.value


class _FakeDb:
    def __init__(self) -> None:
        self.events: list[str] = []
        self.committed = False
        self.rolled_back = False

    def delete(self, obj) -> None:
        self.deleted = obj

    def commit(self) -> None:
        self.events.append("commit")
        self.committed = True

    def refresh(self, obj) -> None:
        self.refreshed = obj

    def rollback(self) -> None:
        self.rolled_back = True

    def query(self, model):
        return _FakeQuery(_customer())

    def execute(self, statement, params=None):
        sql = str(statement)
        if "FROM crm_customers" in sql:
            return _FakeResult(("cus_101", "越秀金融"))
        if "FROM crm_opportunities" in sql:
            return _FakeResult(("opp_301", "企业版采购", "NEW"))
        return _FakeResult()


class _FakeUploadFile:
    filename = "contract.pdf"
    content_type = "application/pdf"

    async def read(self) -> bytes:
        return b"contract"


@pytest.mark.asyncio
async def test_mark_opportunity_lost_triggers_business_object_intelligence(monkeypatch) -> None:
    opportunity = _opportunity()
    scheduled = []

    monkeypatch.setattr(
        opportunities_api,
        "check_opportunity_edit_permission",
        lambda opportunity_id, team_id, current_user, db: opportunity,
    )
    monkeypatch.setattr(opportunities_api, "_ensure_opportunity_approved", lambda db, opportunity, team_id: None)
    monkeypatch.setattr(
        opportunities_api.opportunity_crud, "mark_as_lost", lambda db, db_obj, lose_data, actor_id: opportunity
    )
    monkeypatch.setattr(opportunities_api.customer_crud, "get_by_id", lambda db, customer_id, team_id: _customer())

    def fake_side_effects(db, changed_opportunity, *, actor_id, loss_reason):
        scheduled.append((changed_opportunity, actor_id, loss_reason))

    monkeypatch.setattr(opportunities_api, "enqueue_opportunity_loss_side_effects", fake_side_effects)

    result = await opportunities_api.mark_opportunity_as_lost(
        301,
        SimpleNamespace(loss_reason="预算取消"),
        team_id=2,
        current_user=SimpleNamespace(id=9),
        db=_FakeDb(),
    )

    assert result.id == "opp_301"
    assert scheduled == [(opportunity, "9", "预算取消")]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_value", "approval_phase", "detail"),
    [
        (0, "approved", "只能从赢单商机创建合同"),
        (1, "pending_review", "商机审批通过后才能创建合同"),
    ],
)
async def test_create_contract_rejects_opportunity_that_cannot_create(
    monkeypatch, status_value, approval_phase, detail,
) -> None:
    monkeypatch.setattr(
        contracts_api, "check_customer_view_permission", lambda customer_id, team_id, current_user, db: _customer()
    )
    monkeypatch.setattr(
        contracts_api,
        "_get_opportunity_by_public_id_or_404",
        lambda db, opportunity_id, team_id: SimpleNamespace(
            id=301, customer_id=101, trade_party_customer_id=None, status=status_value, approval_phase=approval_phase,
        ),
    )
    monkeypatch.setattr(
        contracts_api.contact_crud, "get_by_id", lambda db, contact_id, team_id: SimpleNamespace(customer_id=101)
    )
    monkeypatch.setattr(
        contracts_api,
        "_parse_contract_payload",
        lambda contract_payload: ContractCreate(
            customer_id="cus_101",
            opportunity_id="opp_301",
            signing_contact_id=201,
            contract_name="企业版采购合同",
            user_count=100,
            total_amount=Decimal("120000"),
            license_type="SUBSCRIPTION",
            subscription_years=1,
        ),
    )
    created = []
    monkeypatch.setattr(contracts_api.contract_crud, "create", lambda **kwargs: created.append(kwargs))

    with pytest.raises(contracts_api.HTTPException) as exc:
        await contracts_api.create_contract(
            contract_payload="{}",
            file=_FakeUploadFile(),
            team_id=2,
            current_user=SimpleNamespace(id=9, name="张三"),
            db=_FakeDb(),
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == detail
    assert created == []


@pytest.mark.asyncio
async def test_create_contract_resolves_public_ids_into_internal_create(monkeypatch) -> None:
    contract = _contract()
    captured = []

    monkeypatch.setattr(
        contracts_api, "check_customer_view_permission", lambda customer_id, team_id, current_user, db: _customer()
    )
    monkeypatch.setattr(
        contracts_api,
        "_get_opportunity_by_public_id_or_404",
        lambda db, opportunity_id, team_id: SimpleNamespace(
            id=301, customer_id=101, trade_party_customer_id=None, status=1, approval_phase="approved",
        ),
    )
    monkeypatch.setattr(
        contracts_api.contact_crud, "get_by_id", lambda db, contact_id, team_id: SimpleNamespace(customer_id=101)
    )
    monkeypatch.setattr(
        contracts_api,
        "_parse_contract_payload",
        lambda contract_payload: ContractCreate(
            customer_id="cus_101",
            opportunity_id="opp_301",
            signing_contact_id=201,
            contract_name="企业版采购合同",
            user_count=100,
            total_amount=Decimal("120000"),
            license_type="SUBSCRIPTION",
            subscription_years=2,
            signing_date=date(2026, 9, 15),
            effective_date=date(2026, 10, 1),
            owner_id="owner-42",
        ),
    )

    def capture_create(**kwargs):
        captured.append(kwargs["obj_in"])
        return contract

    monkeypatch.setattr(contracts_api.contract_crud, "create", capture_create)
    monkeypatch.setattr(
        contracts_api, "_lock_created_contract_for_file_commit", lambda db, contract, **kwargs: contract,
    )
    monkeypatch.setattr(contracts_api.file_storage_service, "save_contract_file", lambda **kwargs: "/contracts/401.pdf")
    monkeypatch.setattr(contracts_api.ApprovalService, "submit_for_approval", lambda db, contract_id: None)

    result = await contracts_api.create_contract(
        contract_payload="{}",
        file=_FakeUploadFile(),
        team_id=2,
        current_user=SimpleNamespace(id=9, name="张三"),
        db=_FakeDb(),
    )

    assert isinstance(captured[0], ContractInternalCreate)
    assert captured[0].contract_name == "企业版采购合同"
    assert captured[0].customer_id == 101
    assert captured[0].opportunity_id == 301
    assert captured[0].signing_contact_id == 201
    assert captured[0].user_count == 100
    assert captured[0].total_amount == Decimal("120000")
    assert captured[0].license_type.value == "SUBSCRIPTION"
    assert captured[0].subscription_years == 2
    assert captured[0].signing_date == date(2026, 9, 15)
    assert captured[0].effective_date == date(2026, 10, 1)
    assert captured[0].owner_id == "owner-42"
    assert result.customer_id == "cus_101"
    assert result.opportunity_id == "opp_301"


@pytest.mark.asyncio
async def test_create_contract_value_error_has_no_post_create_side_effect(monkeypatch) -> None:
    side_effects = []
    monkeypatch.setattr(
        contracts_api, "check_customer_view_permission", lambda customer_id, team_id, current_user, db: _customer()
    )
    monkeypatch.setattr(
        contracts_api,
        "_get_opportunity_by_public_id_or_404",
        lambda db, opportunity_id, team_id: SimpleNamespace(
            id=301, customer_id=101, trade_party_customer_id=None, status=1, approval_phase="approved",
        ),
    )
    monkeypatch.setattr(
        contracts_api.contact_crud, "get_by_id", lambda db, contact_id, team_id: SimpleNamespace(customer_id=101)
    )
    monkeypatch.setattr(
        contracts_api,
        "_parse_contract_payload",
        lambda contract_payload: ContractCreate(
            customer_id="cus_101",
            opportunity_id="opp_301",
            signing_contact_id=201,
            contract_name="企业版采购合同",
            user_count=100,
            total_amount=Decimal("120000"),
            license_type="SUBSCRIPTION",
            subscription_years=1,
        ),
    )
    monkeypatch.setattr(
        contracts_api.contract_crud,
        "create",
        lambda **kwargs: (_ for _ in ()).throw(ValueError("该商机已创建合同")),
    )
    monkeypatch.setattr(
        contracts_api.file_storage_service,
        "save_contract_file",
        lambda **kwargs: side_effects.append("stored"),
    )
    monkeypatch.setattr(
        contracts_api.ApprovalService,
        "submit_for_approval",
        lambda db, contract_id: side_effects.append("approved"),
    )

    with pytest.raises(contracts_api.HTTPException) as exc:
        await contracts_api.create_contract(
            contract_payload="{}",
            file=_FakeUploadFile(),
            team_id=2,
            current_user=SimpleNamespace(id=9, name="张三"),
            db=_FakeDb(),
        )

    assert exc.value.status_code == 400
    assert exc.value.detail == "该商机已创建合同"
    assert side_effects == []


@pytest.mark.asyncio
async def test_create_payment_record_triggers_business_object_intelligence(monkeypatch) -> None:
    record = _payment_record()
    db = _FakeDb()

    execution = SimpleNamespace(operation_id="op_test_payment", status="PENDING")
    monkeypatch.setattr(
        payments_api.command_execution_service,
        "begin",
        lambda *args, **kwargs: (db.events.append("command") or execution, False),
    )

    def finish_command(session, command, **kwargs):
        assert session is db
        assert command is execution
        session.events.append("receipt")
        return command

    monkeypatch.setattr(
        payments_api.command_execution_service,
        "succeed",
        finish_command,
    )

    monkeypatch.setattr(
        payments_api, "check_payment_view_permission", lambda plan_id, team_id, current_user, db: record.payment_plan
    )
    monkeypatch.setattr(payments_api, "_validate_payment_commission_member", lambda *args, **kwargs: None)

    def create_record(session, *args, commit=True, **kwargs):
        assert session is db
        session.events.append("record")
        if commit:
            session.commit()
        return record

    monkeypatch.setattr(payments_api.payment_record_crud, "create", create_record)

    result = await payments_api.create_payment_record(
        501,
        SimpleNamespace(commission_member_id="9"),
        team_id=2,
        current_user=SimpleNamespace(id=9, name="张三"),
        db=db,
    )

    assert result.id == 601
    assert db.events == ["command", "record", "receipt", "commit"]


def test_deployment_info_converts_public_customer_id(monkeypatch) -> None:
    deployment = _deployment_info()
    captured = {}

    def fake_create(db, team_id, obj_in):
        captured["obj_in"] = obj_in
        return deployment

    monkeypatch.setattr(
        deployment_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(deployment_api, "create_deployment_info", fake_create)

    result = deployment_api.create_deployment(
        _RequestData(
            customer_id="cus_101",
            deployment_name="生产环境",
            server_address="https://crm.example.com",
            authorized_users=200,
            is_default=True,
        ),
        team_id=2,
        current_user=SimpleNamespace(id=9),
        db=_FakeDb(),
    )

    assert isinstance(captured["obj_in"], DeploymentInfoInternalCreate)
    assert captured["obj_in"].customer_id == 101
    assert result.customer_id == "cus_101"


def test_deployment_value_error(monkeypatch) -> None:

    monkeypatch.setattr(
        deployment_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(
        deployment_api,
        "create_deployment_info",
        lambda db, team_id, obj_in: (_ for _ in ()).throw(ValueError("部署信息创建失败")),
    )

    with pytest.raises(deployment_api.HTTPException) as exc_info:
        deployment_api.create_deployment(
            _RequestData(
                customer_id="cus_101",
                deployment_name="生产环境",
                server_address="https://crm.example.com",
                authorized_users=200,
                is_default=True,
            ),
            team_id=2,
            current_user=SimpleNamespace(id=9),
            db=_FakeDb(),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "部署信息创建失败"


def test_create_license_application_converts_public_customer_id_to_internal_schema(monkeypatch):
    captured = []
    application = _license_application()

    monkeypatch.setattr(
        license_application_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(
        license_application_api,
        "create_license_application",
        lambda db, team_id, obj_in, applicant_id: captured.append(obj_in) or application,
    )

    result = license_application_api.create_application(
        _RequestData(
            customer_id="cus_101",
            deployment_info_id=901,
            contract_id=401,
            opportunity_id=None,
            product_public_id="prd_1",
            license_type="OFFICIAL",
            authorized_users=80,
            expiry_date=date(2027, 8, 2),
            is_permanent=False,
            remark="正式授权",
        ),
        team_id=2,
        current_user=SimpleNamespace(id=9),
        db=object(),
    )

    assert result.id == 1001
    assert len(captured) == 1
    assert isinstance(captured[0], LicenseApplicationInternalCreate)
    assert captured[0].customer_id == 101
    assert captured[0].product_public_id == "prd_1"


def test_create_license_application_value_error_returns_bad_request_without_enqueue(monkeypatch):

    def fake_create(db, team_id, obj_in, applicant_id):
        raise ValueError("部署信息不存在或不属于该客户")

    monkeypatch.setattr(
        license_application_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(
        license_application_api,
        "create_license_application",
        fake_create,
    )

    with pytest.raises(license_application_api.HTTPException) as exc_info:
        license_application_api.create_application(
            _RequestData(
                customer_id="cus_101",
                deployment_info_id=901,
                contract_id=401,
                opportunity_id=None,
                product_public_id="prd_1",
                license_type="OFFICIAL",
                authorized_users=80,
                expiry_date=date(2027, 8, 2),
                is_permanent=False,
                remark="正式授权",
            ),
            team_id=2,
            current_user=SimpleNamespace(id=9),
            db=object(),
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == "部署信息不存在或不属于该客户"


def test_create_license_application_converts_public_opportunity_id_to_internal_schema(monkeypatch):
    captured = []
    application = _license_application()
    application.opportunity = SimpleNamespace(id=301, public_id="opp_301", customer_id=101)

    monkeypatch.setattr(
        license_application_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(
        license_application_api.opportunity_crud,
        "get_by_public_id",
        lambda db, public_id, team_id=None: application.opportunity,
    )
    monkeypatch.setattr(
        license_application_api,
        "create_license_application",
        lambda db, team_id, obj_in, applicant_id: captured.append(obj_in) or application,
    )

    result = license_application_api.create_application(
        _RequestData(
            customer_id="cus_101",
            opportunity_id="opp_301",
            deployment_info_id=901,
            contract_id=401,
            product_public_id="prd_1",
            license_type="OFFICIAL",
            authorized_users=80,
            expiry_date=date(2027, 8, 2),
            is_permanent=False,
            remark="正式授权",
        ),
        team_id=2,
        current_user=SimpleNamespace(id=9),
        db=object(),
    )

    assert captured[0].opportunity_id == 301
    assert result.opportunity_id == "opp_301"


def test_create_license_application_rejects_opportunity_of_another_customer(monkeypatch):
    monkeypatch.setattr(
        license_application_api,
        "check_customer_right",
        lambda customer_id, team_id, current_user, db, right: _customer(),
    )
    monkeypatch.setattr(
        license_application_api.opportunity_crud,
        "get_by_public_id",
        lambda db, public_id, team_id=None: SimpleNamespace(id=301, public_id="opp_301", customer_id=999),
    )

    with pytest.raises(license_application_api.HTTPException) as exc_info:
        license_application_api.create_application(
            _RequestData(
                customer_id="cus_101",
                opportunity_id="opp_301",
                deployment_info_id=901,
                contract_id=401,
                product_public_id="prd_1",
                license_type="OFFICIAL",
                authorized_users=80,
                expiry_date=date(2027, 8, 2),
                is_permanent=False,
                remark="正式授权",
            ),
            team_id=2,
            current_user=SimpleNamespace(id=9),
            db=object(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "商机不存在"



@pytest.mark.asyncio
async def test_update_opportunity_deal_journey_passes_expected_version_and_returns_new_version(monkeypatch) -> None:
    journey_public_id = "djy_" + "b" * 32
    opportunity = _opportunity()
    opportunity.public_id = "opp_301"
    opportunity.opportunity_number = "OPP-301"
    opportunity.deal_journey_id = 11
    opportunity.created_time = datetime(2026, 8, 29, 10, 0)
    opportunity.last_modified_time = datetime(2026, 8, 29, 10, 0)
    opportunity.version = 7
    customer = SimpleNamespace(
        public_id="cus_101",
        account_name="越秀金融",
        industry=None,
        city="广州",
        address=None,
        company_scale=None,
        status=1,
        owner_id="9",
    )
    journey = SimpleNamespace(
        id=22,
        public_id=journey_public_id,
        team_id=2,
        customer_id=101,
    )
    db = _FakeDb()
    received = {}

    monkeypatch.setattr(opportunities_api, "_ensure_opportunity_not_pending", lambda db, opportunity, team_id: None)
    monkeypatch.setattr(opportunities_api.customer_crud, "get_by_id", lambda db, customer_id, team_id: customer)

    from app.crud.deal_journey import deal_journey_crud
    from app.services import deal_journey_service as deal_journey_module

    monkeypatch.setattr(
        deal_journey_crud,
        "get_by_public_id",
        lambda db, public_id, team_id, customer_id=None: journey if public_id == journey_public_id else None,
    )
    monkeypatch.setattr(
        deal_journey_crud,
        "get_by_id",
        lambda db, journey_id, team_id: journey if journey_id == 22 else None,
        raising=False,
    )

    def fake_associate(db, db_opportunity, **kwargs):
        received.update(kwargs)
        db_opportunity.deal_journey_id = kwargs["deal_journey_id"]
        db_opportunity.version += 1
        return SimpleNamespace(id=kwargs["deal_journey_id"], public_id=journey_public_id)

    monkeypatch.setattr(deal_journey_module.deal_journey_service, "associate_opportunity", fake_associate)

    result = await opportunities_api.update_opportunity_deal_journey(
        "opp_301",
        opportunities_api.OpportunityDealJourneyUpdate(
            deal_journey_id=journey_public_id,
            expected_version=7,
        ),
        db_opportunity=opportunity,
        current_user=SimpleNamespace(id=9),
        db=db,
    )

    assert received == {"deal_journey_id": 22, "actor_id": "9", "expected_version": 7}
    assert opportunity.deal_journey_id == 22
    assert result.deal_journey_id == journey_public_id
    assert result.version == 8
    assert db.committed is True


@pytest.mark.asyncio
async def test_update_opportunity_deal_journey_maps_stale_version_to_conflict(monkeypatch) -> None:
    journey_public_id = "djy_" + "b" * 32
    opportunity = _opportunity()
    db = _FakeDb()
    monkeypatch.setattr(opportunities_api, "_ensure_opportunity_not_pending", lambda db, opportunity, team_id: None)

    from app.crud.deal_journey import deal_journey_crud
    from app.services import deal_journey_service as deal_journey_module

    monkeypatch.setattr(
        deal_journey_crud,
        "get_by_public_id",
        lambda db, public_id, team_id, customer_id=None: SimpleNamespace(
            id=22,
            public_id=journey_public_id,
            team_id=2,
            customer_id=101,
        ),
    )

    def fake_associate(db, db_opportunity, **kwargs):
        raise deal_journey_module.OpportunityDealJourneyConflictError(
            opportunity_id=301, expected_version=7, current_version=8
        )

    monkeypatch.setattr(deal_journey_module.deal_journey_service, "associate_opportunity", fake_associate)

    with pytest.raises(opportunities_api.HTTPException) as exc_info:
        await opportunities_api.update_opportunity_deal_journey(
            "opp_301",
            opportunities_api.OpportunityDealJourneyUpdate(
                deal_journey_id=journey_public_id,
                expected_version=7,
            ),
            db_opportunity=opportunity,
            current_user=SimpleNamespace(id=9),
            db=db,
        )

    assert exc_info.value.status_code == 409
    assert exc_info.value.detail["code"] == "OPPORTUNITY_VERSION_CONFLICT"
    assert exc_info.value.detail["details"]["current_version"] == 8
    assert db.rolled_back is True


@pytest.mark.asyncio
async def test_update_opportunity_deal_journey_rejects_internal_id(monkeypatch) -> None:
    opportunity = _opportunity()
    db = _FakeDb()
    monkeypatch.setattr(opportunities_api, "_ensure_opportunity_not_pending", lambda db, opportunity, team_id: None)

    from app.services import deal_journey_service as deal_journey_module

    called: list[tuple] = []

    def fake_associate(*args, **kwargs):
        called.append((args, kwargs))

    monkeypatch.setattr(deal_journey_module.deal_journey_service, "associate_opportunity", fake_associate)

    with pytest.raises(opportunities_api.HTTPException) as exc_info:
        await opportunities_api.update_opportunity_deal_journey(
            "opp_301",
            opportunities_api.OpportunityDealJourneyUpdate(deal_journey_id="22", expected_version=7),
            db_opportunity=opportunity,
            current_user=SimpleNamespace(id=9),
            db=db,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "业务旅程不存在"
    assert called == []
