"""Per-product License cards, manual License writes and export text (CRM-298)."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.crud.product_intent import PRODUCT_IN_USE_MESSAGE, assert_product_deletable
from app.models.customer import Customer, CustomerProduct
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.customer_license import LICENSE_SOURCE_MANUAL, CustomerLicense
from app.models.deployment import DeploymentInfo
from app.models.lead import LeadProduct
from app.models.license_application import LicenseApplication
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.services.customer_license import (
    LICENSE_PRODUCT_REQUIRED_MESSAGE,
    format_license_details,
    load_customer_license_cards,
    project_customer_license,
    write_manual_license,
)


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


TODAY = date(2026, 12, 16)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    tables = [
        Customer.__table__,
        CustomerLegacySourceProgress.__table__,
        Product.__table__,
        CustomerProduct.__table__,
        DeploymentInfo.__table__,
        LicenseApplication.__table__,
        CustomerLicense.__table__,
        Opportunity.__table__,
        LeadProduct.__table__,
    ]
    renamed_indexes = []
    for table in tables:
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def _product(db, product_id, name):
    db.add(Product(id=product_id, team_id=1, code=f"P{product_id}", name=name, created_by="tester"))


def _customer(db, customer_id=1, team_id=1):
    customer = Customer(
        id=customer_id,
        team_id=team_id,
        public_id=f"cus_{customer_id}",
        account_name=f"客户{customer_id}",
        city="上海",
        creator_id="tester",
        owner_id="tester",
    )
    db.add(customer)
    db.flush()
    return customer


def _license(
    db,
    customer_id,
    product_id,
    *,
    license_type,
    expiry=None,
    permanent=False,
    users=10,
    source="APPLICATION",
    modified=None,
    team_id=1,
):
    db.add(
        CustomerLicense(
            team_id=team_id,
            customer_id=customer_id,
            product_id=product_id,
            license_type=license_type,
            is_permanent=permanent,
            expiry_date=expiry,
            authorized_users=users,
            issued_on=date(2026, 11, 28) if source == "APPLICATION" else None,
            source=source,
            created_time=modified or datetime(2026, 12, 1),
            last_modified_time=modified or datetime(2026, 12, 1),
        )
    )


def _names(items):
    return [(item["product_name"], item["license_type"], item["application_count"]) for item in items]


def test_cards_follow_urgency_and_cover_linked_products_without_a_license(db):
    _product(db, 1, "报表分析")
    _product(db, 2, "协同办公")
    _product(db, 3, "数据平台")
    _product(db, 4, "云盘")
    customer = _customer(db)
    for product_id in (1, 2, 3):
        db.add(CustomerProduct(customer_id=customer.id, product_id=product_id, team_id=1))
    _license(db, customer.id, 3, license_type="OFFICIAL", permanent=True, users=50)
    _license(db, customer.id, 2, license_type="TRIAL", expiry=date(2026, 12, 28), users=10)
    db.add(
        LicenseApplication(
            team_id=1,
            application_number="LIC-DRAFT",
            customer_id=customer.id,
            product_id=4,
            license_type="TRIAL",
            authorized_users=1,
            status="DRAFT",
            applicant_id="tester",
        )
    )
    db.commit()

    cards = load_customer_license_cards(db, 1, [customer.id], today=TODAY)[customer.id]

    assert _names(cards.items) == [
        ("协同办公", "TRIAL", 0),
        ("数据平台", "OFFICIAL", 0),
        ("云盘", None, 1),
        ("报表分析", None, 0),  # 还没有授权的按产品名排序 (码点序)
    ]
    assert cards.product_names == ["报表分析", "协同办公", "数据平台", "云盘"]
    assert format_license_details(cards.items) == (
        "协同办公 试用 2026-12-28 到期 10 人\uff1b数据平台 正式 永久 50 人\uff1b云盘 未授权\uff1b报表分析 未授权"
    )


def test_expired_license_sorts_first_and_represents_customer(db):
    _product(db, 1, "数据平台")
    _product(db, 2, "云盘")
    customer = _customer(db)
    _license(
        db,
        customer.id,
        1,
        license_type="OFFICIAL",
        expiry=date(2026, 12, 11),
        users=120,
        modified=datetime(2025, 12, 11),
    )
    _license(
        db, customer.id, 2, license_type="OFFICIAL", expiry=date(2027, 1, 5), users=60, modified=datetime(2026, 1, 5)
    )
    db.commit()

    cards = load_customer_license_cards(db, 1, [customer.id], today=TODAY)[customer.id]
    rows = db.query(CustomerLicense).filter(CustomerLicense.customer_id == customer.id).all()

    assert _names(cards.items)[:2] == [("数据平台", "OFFICIAL", 0), ("云盘", "OFFICIAL", 0)]
    winner = project_customer_license(customer, rows, TODAY)
    assert winner is not None and winner.product_id == 1
    assert (customer.license_type, customer.license_expiry_date, customer.license_authorized_users) == (
        "OFFICIAL",
        date(2026, 12, 11),
        120,
    )


def test_last_write_wins_between_manual_and_issued_license_of_the_product(db):
    _product(db, 1, "协同办公")
    customer = _customer(db)
    _license(
        db, customer.id, 1, license_type="TRIAL", expiry=date(2026, 12, 28), users=10, modified=datetime(2026, 12, 10)
    )
    _license(
        db,
        customer.id,
        1,
        license_type="OFFICIAL",
        expiry=date(2027, 12, 28),
        users=30,
        source="MANUAL",
        modified=datetime(2026, 12, 12),
    )
    db.commit()

    cards = load_customer_license_cards(db, 1, [customer.id], today=TODAY)[customer.id]

    assert _names(cards.items) == [("协同办公", "OFFICIAL", 0)]
    assert cards.items[0]["source"] == "MANUAL"


def test_detail_cards_carry_renewal_opportunity_and_deployment(db):
    _product(db, 1, "协同办公")
    _product(db, 2, "数据平台")
    customer = _customer(db)
    db.add(
        DeploymentInfo(
            id=5,
            team_id=1,
            customer_id=customer.id,
            deployment_name="生产环境",
            server_address="10.0.0.1",
            is_default=1,
        )
    )
    _license(db, customer.id, 1, license_type="OFFICIAL", expiry=date(2027, 6, 30), users=80)
    db.query(CustomerLicense).filter_by(customer_id=customer.id).one().deployment_info_id = 5
    _license(db, customer.id, 2, license_type="OFFICIAL", expiry=date(2027, 6, 30), users=80)
    db.add(
        Opportunity(
            team_id=1,
            opportunity_number="OPP-RENEW-1",
            opportunity_name="续费",
            customer_id=customer.id,
            product_id=1,
            total_amount=1,
            user_count=1,
            unit_price=1,
            license_type="SUBSCRIPTION",
            purchase_type="RENEWAL",
            expected_closing_date=date(2026, 12, 1),
            owner_id="tester",
            creator_id="tester",
            current_stage_name="签约中",
        )
    )
    db.add(
        Opportunity(
            team_id=1,
            opportunity_number="OPP-NEW-1",
            opportunity_name="新购",
            customer_id=customer.id,
            product_id=2,
            total_amount=1,
            user_count=1,
            unit_price=1,
            license_type="SUBSCRIPTION",
            purchase_type="NEW",
            expected_closing_date=date(2026, 12, 1),
            owner_id="tester",
            creator_id="tester",
        )
    )
    db.commit()

    cards = load_customer_license_cards(db, 1, [customer.id], today=TODAY, include_detail=True)[customer.id]
    by_name = {item["product_name"]: item for item in cards.items}

    assert by_name["协同办公"]["renewal_opportunity"] == {
        "id": by_name["协同办公"]["renewal_opportunity"]["id"],
        "name": "续费",
        "stage_name": "签约中",
    }
    assert by_name["协同办公"]["deployment_name"] == "生产环境"
    assert by_name["协同办公"]["product_is_active"] is True
    assert by_name["数据平台"]["renewal_opportunity"] is None


def test_manual_license_requires_a_product_when_created_or_changed(db):
    customer = _customer(db)
    db.commit()
    trial = {"license_type": "TRIAL", "is_permanent": False, "expiry_date": date(2026, 12, 28)}

    with pytest.raises(ValueError, match=LICENSE_PRODUCT_REQUIRED_MESSAGE):
        write_manual_license(
            db, 1, customer, authorized_users=10, users_provided=True, product_id=None, today=TODAY, **trial
        )
    assert db.query(CustomerLicense).count() == 0

    # 历史上没选产品的手填授权: 原样保留, 不要求补选
    row = CustomerLicense(
        team_id=1, customer_id=customer.id, source=LICENSE_SOURCE_MANUAL, authorized_users=10, **trial
    )
    db.add(row)
    db.commit()
    unchanged = write_manual_license(
        db, 1, customer, authorized_users=10, users_provided=False, product_id=None, today=TODAY, **trial
    )
    assert unchanged is not None
    with pytest.raises(ValueError, match=LICENSE_PRODUCT_REQUIRED_MESSAGE):
        write_manual_license(
            db, 1, customer, authorized_users=12, users_provided=True, product_id=None, today=TODAY, **trial
        )


def test_manual_license_assigns_product_clears_and_projects(db):
    _product(db, 1, "协同办公")
    _product(db, 2, "数据平台")
    customer = _customer(db)
    db.commit()
    base = {"is_permanent": False, "expiry_date": date(2026, 12, 28)}

    written = write_manual_license(
        db,
        1,
        customer,
        license_type="TRIAL",
        authorized_users=10,
        users_provided=True,
        product_id=1,
        today=TODAY,
        **base,
    )
    assert written is not None and written.source == LICENSE_SOURCE_MANUAL and written.issued_on is None
    db.commit()
    assert (customer.license_type, customer.license_expiry_date, customer.license_authorized_users) == (
        "TRIAL",
        date(2026, 12, 28),
        10,
    )

    # 换到另一个产品: 同一条手填行改产品, 不会留下两张卡
    write_manual_license(
        db,
        1,
        customer,
        license_type="TRIAL",
        authorized_users=10,
        users_provided=False,
        product_id=2,
        today=TODAY,
        **base,
    )
    db.commit()
    assert db.query(CustomerLicense).filter_by(customer_id=customer.id).count() == 1

    # 清空手填授权: 行删除, 汇总清空
    write_manual_license(
        db,
        1,
        customer,
        license_type=None,
        is_permanent=False,
        expiry_date=None,
        authorized_users=None,
        users_provided=False,
        product_id=None,
        today=TODAY,
    )
    db.commit()
    db.refresh(customer)
    assert db.query(CustomerLicense).filter_by(customer_id=customer.id).count() == 0
    assert (customer.license_type, customer.license_expiry_date, customer.license_is_permanent) == (None, None, False)


def test_cards_only_read_the_team_of_the_request(db):
    _product(db, 1, "协同办公")
    mine = _customer(db, customer_id=1, team_id=1)
    theirs = _customer(db, customer_id=2, team_id=2)
    _license(db, mine.id, 1, license_type="TRIAL", expiry=date(2026, 12, 28))
    _license(db, theirs.id, 1, license_type="TRIAL", expiry=date(2026, 12, 28), team_id=2)
    db.commit()

    cards = load_customer_license_cards(db, 1, [mine.id, theirs.id], today=TODAY)

    assert _names(cards[mine.id].items) == [("协同办公", "TRIAL", 0)]
    assert cards[theirs.id].items == []


def test_product_in_use_by_a_license_cannot_be_deleted(db):
    _product(db, 1, "协同办公")
    customer = _customer(db)
    _license(db, customer.id, 1, license_type="TRIAL", expiry=date(2026, 12, 28))
    db.commit()
    product = db.query(Product).one()

    with pytest.raises(ValueError, match=PRODUCT_IN_USE_MESSAGE):
        assert_product_deletable(db, product)
