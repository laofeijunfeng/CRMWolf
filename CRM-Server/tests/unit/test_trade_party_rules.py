"""CRM-283 交易主体规则: 抬头归属按主体、合同继承商机快照、商机创建取客户默认。"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import DropIndex

from app.crud.contract import contract_crud
from app.crud.invoice import invoice_application_crud
from app.crud.opportunity import opportunity_crud
from app.models.approval import Approval
from app.models.contract import Contract
from app.models.contract_revoke import ContractRevokeRequest
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_trade_party import CustomerTradeParty
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent
from app.models.invoice import InvoiceApplication, InvoiceTitle
from app.models.license_application import LicenseApplication
from app.models.operation_log import OperationLog
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan
from app.models.permission import Permission
from app.models.procurement import OpportunityStageSnapshot
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.contract import ContractInternalCreate
from app.schemas.invoice import InvoiceApplicationCreate, InvoiceApplicationUpdate
from app.schemas.opportunity import LicenseTypeEnum, OpportunityCreate, PurchaseTypeEnum
from app.services.trade_party import effective_trade_party_id
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kwargs):
    return "INTEGER"


CUSTOMER_ID, AGENT_ID = 1, 2


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool)

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    tables = [
        Customer.__table__, Opportunity.__table__, Contract.__table__,
        CustomerDealJourney.__table__, CustomerDealJourneyEvent.__table__,
        InvoiceTitle.__table__, InvoiceApplication.__table__,
        CustomerTradeParty.__table__, PaymentPlan.__table__,
        Approval.__table__, ContractRevokeRequest.__table__, User.__table__,
        CustomerProduct.__table__, Product.__table__, OperationLog.__table__,
    ]
    from app.core.database import Base

    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    now = business_now()
    session.add_all([
        Customer(id=CUSTOMER_ID, team_id=1, account_name="蓝湖科技", city="上海", creator_id="1", created_time=now),
        Customer(id=AGENT_ID, team_id=1, account_name="云启信息", city="上海", creator_id="1", created_time=now),
        CustomerDealJourney(id=1, team_id=1, customer_id=1, name="Journey"),
        InvoiceTitle(
            id=1, team_id=1, customer_id=CUSTOMER_ID, title_type="COMPANY",
            title="蓝湖科技有限公司", taxpayer_id="TAX-CUSTOMER", created_time=now,
        ),
        InvoiceTitle(
            id=2, team_id=1, customer_id=AGENT_ID, title_type="COMPANY",
            title="云启信息技术有限公司", taxpayer_id="TAX-AGENT", is_default=True, created_time=now,
        ),
    ])
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _add_contract(db, *, contract_id: int, opportunity_id: int, trade_party_customer_id: int | None) -> Contract:
    contract = Contract(
        id=contract_id, team_id=1, contract_number=f"CT-{contract_id}", contract_name="Contract",
        customer_id=CUSTOMER_ID, opportunity_id=opportunity_id, deal_journey_id=1,
        trade_party_customer_id=trade_party_customer_id, user_count=10,
        total_amount=Decimal("1000"), license_type="SUBSCRIPTION", standard_unit_price=Decimal("100"),
        owner_id="1", creator_id="1", created_time=business_now(),
    )
    db.add(contract)
    db.flush()
    return contract


def _add_plan(db, *, plan_id: int, contract_id: int):
    db.add(PaymentPlan(
        id=plan_id, team_id=1, contract_id=contract_id, deal_journey_id=1, plan_number=f"PP-{plan_id}",
        stage_name="First", planned_amount=Decimal("1000"), due_date=date(2026, 10, 1), created_time=business_now(),
    ))
    db.flush()


def test_invoice_title_must_belong_to_the_trade_party(db):
    _add_contract(db, contract_id=1, opportunity_id=1, trade_party_customer_id=AGENT_ID)
    _add_plan(db, plan_id=1, contract_id=1)

    with pytest.raises(ValueError, match="开票抬头不属于该交易主体"):
        invoice_application_crud.create(
            db, InvoiceApplicationCreate(
                payment_plan_id=1, invoice_title_id=1, invoice_amount=Decimal("100"),
                invoice_type="VAT_NORMAL",
            ),
            "1", 1,
        )

    created = invoice_application_crud.create(
        db, InvoiceApplicationCreate(
            payment_plan_id=1, invoice_title_id=2, invoice_amount=Decimal("100"), invoice_type="VAT_NORMAL",
        ),
        "1", 1,
    )
    assert created.invoice_title_text == "云启信息技术有限公司"
    assert created.customer_id == CUSTOMER_ID  # 申请单仍挂在客户名下
    assert created.opportunity_id == 1


def test_legacy_contract_without_trade_party_keeps_customer_titles(db):
    _add_contract(db, contract_id=1, opportunity_id=1, trade_party_customer_id=None)
    _add_plan(db, plan_id=1, contract_id=1)

    created = invoice_application_crud.create(
        db, InvoiceApplicationCreate(
            payment_plan_id=1, invoice_title_id=1, invoice_amount=Decimal("100"), invoice_type="VAT_NORMAL",
        ),
        "1", 1,
    )
    assert created.invoice_title_text == "蓝湖科技有限公司"

    with pytest.raises(ValueError, match="开票抬头不属于该交易主体"):
        invoice_application_crud.create(
            db, InvoiceApplicationCreate(
                payment_plan_id=1, invoice_title_id=2, invoice_amount=Decimal("100"), invoice_type="VAT_NORMAL",
            ),
            "1", 1,
        )


def test_editing_an_application_rechecks_trade_party_ownership(db):
    _add_contract(db, contract_id=1, opportunity_id=1, trade_party_customer_id=AGENT_ID)
    _add_plan(db, plan_id=1, contract_id=1)
    application = invoice_application_crud.create(
        db, InvoiceApplicationCreate(
            payment_plan_id=1, invoice_title_id=2, invoice_amount=Decimal("100"), invoice_type="VAT_NORMAL",
        ),
        "1", 1,
    )

    with pytest.raises(ValueError, match="开票抬头不属于该交易主体"):
        invoice_application_crud.update(db, application, InvoiceApplicationUpdate(invoice_title_id=1))
    updated = invoice_application_crud.update(db, application, InvoiceApplicationUpdate(invoice_amount=Decimal("90")))
    assert updated.invoice_title_id == 2
    assert updated.invoice_title_text == "云启信息技术有限公司"


def test_contract_inherits_the_opportunity_trade_party_snapshot(db, monkeypatch):
    from app.services.deal_journey_service import deal_journey_service

    monkeypatch.setattr(deal_journey_service, "record_event", lambda *args, **kwargs: None)
    db.add_all([
        Opportunity(
            id=1, team_id=1, opportunity_number="OPP-1", opportunity_name="Explicit",
            customer_id=CUSTOMER_ID, trade_party_customer_id=AGENT_ID, total_amount=Decimal("1000"),
            user_count=10, unit_price=Decimal("100"), license_type="SUBSCRIPTION", subscription_years=1,
            purchase_type="NEW", status=1, actual_amount=Decimal("1000"),
            expected_closing_date=date(2026, 12, 31), owner_id="1", creator_id="1", created_time=business_now(),
        ),
        Opportunity(
            id=2, team_id=1, opportunity_number="OPP-2", opportunity_name="Default",
            customer_id=CUSTOMER_ID, total_amount=Decimal("1000"), user_count=10, unit_price=Decimal("100"),
            license_type="SUBSCRIPTION", subscription_years=1, purchase_type="NEW", status=1,
            actual_amount=Decimal("1000"),
            expected_closing_date=date(2026, 12, 31), owner_id="1", creator_id="1", created_time=business_now(),
        ),
    ])
    db.commit()

    explicit = contract_crud.create(
        db, ContractInternalCreate(
            contract_name="Explicit", customer_id=CUSTOMER_ID, opportunity_id=1, signing_contact_id=1,
            user_count=10, total_amount=Decimal("1000"), license_type=LicenseTypeEnum.SUBSCRIPTION,
            subscription_years=1,
        ),
        "1", 1,
    )
    assert explicit.trade_party_customer_id == AGENT_ID

    default = contract_crud.create_from_opportunity(
        db, opportunity_id=2, customer_id=CUSTOMER_ID, signing_contact_id=1,
        contract_name="Default", creator_id="1", team_id=1,
    )
    assert default.trade_party_customer_id is None
    assert effective_trade_party_id(explicit) == AGENT_ID
    assert effective_trade_party_id(default) == CUSTOMER_ID


@pytest.fixture
def opportunity_db(tmp_path: Path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'opportunity-trade-party.db'}")
    tables = [
        Customer.__table__, Team.__table__, Opportunity.__table__,
        OpportunityStageSnapshot.__table__, CustomerTradeParty.__table__,
    ]
    previous_indexes: dict[str, object] = {}
    for table in tables:
        with engine.begin() as connection:
            for index in table.indexes:
                previous = previous_indexes.get(index.name)
                if previous is not None:
                    connection.execute(DropIndex(previous))
            table.create(connection)
        previous_indexes.update((index.name, index) for index in table.indexes)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(Team(id=1, name="测试团队", code="TP1", owner_id=1))
    session.add_all([
        Customer(
            id=1, team_id=1, account_name="有默认主体", city="杭州", creator_id="u1", default_procurement_method_id=9
        ),
        Customer(id=3, team_id=1, account_name="默认主体", city="上海", creator_id="u1"),
        Customer(id=4, team_id=1, account_name="另一个主体", city="上海", creator_id="u1"),
    ])
    session.add(CustomerTradeParty(
        team_id=1, customer_id=1, trade_party_customer_id=3, is_default=True, created_by="u1",
        created_time=business_now(), updated_time=business_now(),
    ))
    session.commit()

    from app.crud.procurement import procurement_stage_template_crud
    from app.services.deal_journey_service import deal_journey_service

    monkeypatch.setattr(
        procurement_stage_template_crud, "get_default_stage",
        lambda db, procurement_method_id, team_id=None: SimpleNamespace(
            id=7, procurement_method_id=procurement_method_id, win_probability=20, stage_name="需求确认",
            sort_order=1, template_code="START", version=1,
        ),
    )
    monkeypatch.setattr(deal_journey_service, "record_opportunity_created", lambda *args, **kwargs: None)
    monkeypatch.setattr(deal_journey_service, "record_opportunity_stage_changed", lambda *args, **kwargs: None)
    monkeypatch.setattr(opportunity_crud, "assign_product", lambda db, opportunity, **kwargs: opportunity)
    try:
        yield session
    finally:
        session.close()


def _payload(**overrides) -> OpportunityCreate:
    data = {
        "customer_id": "1",
        "total_amount": 160000,
        "user_count": 100,
        "license_type": LicenseTypeEnum.PERPETUAL,
        "purchase_type": PurchaseTypeEnum.EXPANSION,
        "expected_closing_date": date(2027, 9, 30),
        "procurement_method_id": 3,
        "product_public_id": "prd",
        "product_module_public_ids": ["prm"],
    }
    data.update(overrides)
    return OpportunityCreate(**data)


def test_new_opportunity_snapshots_the_customer_default_trade_party(opportunity_db):
    inherited = opportunity_crud.create_without_commit(opportunity_db, _payload(), "u1", 1)
    assert inherited.trade_party_customer_id == 3

    explicit = opportunity_crud.create_without_commit(
        opportunity_db, _payload(trade_party_customer_id="4"), "u1", 1
    )
    assert explicit.trade_party_customer_id == 4


def test_opportunity_update_only_changes_trade_party_when_it_is_sent(opportunity_db):
    created = opportunity_crud.create_without_commit(opportunity_db, _payload(), "u1", 1)
    opportunity_db.commit()

    from app.schemas.opportunity import OpportunityUpdate

    opportunity_crud.update(opportunity_db, created, OpportunityUpdate(opportunity_name="改名"))
    assert created.trade_party_customer_id == 3  # 没传主体: 保持快照

    opportunity_crud.update(opportunity_db, created, OpportunityUpdate(trade_party_customer_id=None))
    assert created.trade_party_customer_id is None  # 传 null: 改回客户自己



@pytest.fixture
def visibility_db():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool)

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    from app.core.database import Base

    Base.metadata.create_all(engine, tables=[
        User.__table__, Role.__table__, Permission.__table__, RolePermission.__table__, UserRole.__table__,
        Customer.__table__, Contract.__table__, Opportunity.__table__, LicenseApplication.__table__,
        Product.__table__, CustomerProduct.__table__, CustomerMember.__table__,
    ])
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    now = business_now()
    session.add_all([
        Customer(
            id=CUSTOMER_ID, team_id=1, account_name="蓝湖科技", city="上海", owner_id="1", creator_id="1",
            created_time=now,
        ),
        Customer(
            id=AGENT_ID, team_id=1, account_name="云启信息", city="上海", owner_id="2", creator_id="2",
            created_time=now,
        ),
    ])
    session.add_all([
        User(id=1, name="销售一", email="u1@example.com", password_hash="x"),
        User(id=2, name="销售二", email="u2@example.com", password_hash="x"),
        User(id=3, name="管理员", email="u3@example.com", password_hash="x"),
        Role(team_id=1, name="own-role"),
        Role(team_id=1, name="all-role"),
    ])
    session.flush()
    own_role, all_role = session.query(Role).order_by(Role.id).all()
    own_perm = Permission(code="customer:view:own", name="customer:view:own", resource="customer", action="view")
    all_perm = Permission(code="customer:view:all", name="customer:view:all", resource="customer", action="view")
    session.add_all([own_perm, all_perm])
    session.flush()
    session.add_all([
        RolePermission(role_id=own_role.id, permission_id=own_perm.id),
        RolePermission(role_id=all_role.id, permission_id=all_perm.id),
        UserRole(user_id=1, role_id=own_role.id, team_id=1),
        UserRole(user_id=3, role_id=all_role.id, team_id=1),
    ])
    session.add(Contract(
        id=77, team_id=1, contract_number="CT-77", contract_name="合同", customer_id=CUSTOMER_ID,
        opportunity_id=1, trade_party_customer_id=AGENT_ID, user_count=1, total_amount=Decimal("10"),
        license_type="SUBSCRIPTION", standard_unit_price=Decimal("10"), owner_id="1", creator_id="1",
        created_time=now,
    ))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def test_contract_responses_hide_a_trade_party_the_viewer_cannot_see(visibility_db):
    """审查发现 #1 的回归: 只看自己客户的销售, 不能在合同列表里看到代理商名称."""
    from types import SimpleNamespace

    from app.api.contracts import _contract_list_response_dict, _trade_party_detail_fields

    db = visibility_db
    contract = db.get(Contract, 77)
    assert contract is not None

    # 销售一拥有合同客户, 但云启信息是销售二的客户
    own_sales = SimpleNamespace(id=1)
    payload = _contract_list_response_dict(db, contract, viewer_id=own_sales.id)
    assert payload["trade_party_customer_id"] is None
    assert payload["trade_party_name"] is None
    assert payload["trade_party_hidden"] is True
    detail = _trade_party_detail_fields(db, 1, contract, own_sales, {"customer:billing_edit:all"})
    assert detail["trade_party_info"] is None
    assert detail["trade_party_billing"] is None  # 看不到主体就不给开票信息

    # 能看全部客户的管理员照常看到主体名称
    admin = SimpleNamespace(id=3)
    visible = _contract_list_response_dict(db, contract, viewer_id=admin.id)
    assert visible["trade_party_customer_id"] is not None
    assert visible["trade_party_name"] == "云启信息"
    assert visible["trade_party_hidden"] is False
