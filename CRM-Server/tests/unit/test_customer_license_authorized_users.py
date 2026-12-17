"""Customer License projection tests: the most urgent current License represents the customer (CRM-298)."""

from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.crud.crud_license_application import license_application_crud
from app.models.customer import Customer, CustomerProduct
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.customer_license import CustomerLicense
from app.models.deployment import DeploymentInfo
from app.models.license_application import LicenseApplication, LicenseApplicationStatus
from app.models.product import Product


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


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


def _customer(*, team_id=1, customer_id=None):
    kwargs = {
        "team_id": team_id,
        "account_name": "测试客户",
        "city": "上海",
        "creator_id": "tester",
        "owner_id": "tester",
    }
    if customer_id is not None:
        kwargs["id"] = customer_id
    return Customer(**kwargs)


def _application(
    application_number,
    *,
    customer_id=1,
    team_id=1,
    status=LicenseApplicationStatus.ISSUED,
    license_type="OFFICIAL",
    users=20,
    expiry=date(2028, 1, 1),
    permanent=False,
    product_id=None,
    approved=datetime(2026, 1, 1),
):
    return LicenseApplication(
        team_id=team_id,
        application_number=application_number,
        customer_id=customer_id,
        product_id=product_id,
        expiry_date=expiry,
        is_permanent=permanent,
        license_type=license_type,
        authorized_users=users,
        status=status,
        applicant_id="tester",
        created_time=approved,
        last_modified_time=approved,
        approved_time=approved,
    )


def _product(product_id, name, team_id=1):
    return Product(id=product_id, team_id=team_id, code=f"P{product_id}", name=name, created_by="tester")


@pytest.fixture
def customer(db):
    row = _customer()
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _summary(db, row):
    db.refresh(row)
    return (
        row.license_type,
        row.license_authorized_users,
        row.license_expiry_date,
        bool(row.license_is_permanent),
    )


def test_customer_model_exposes_nullable_license_authorized_users(db):
    customer = _customer()
    db.add(customer)
    db.commit()
    db.refresh(customer)
    assert customer.license_authorized_users is None


def test_snapshot_takes_all_values_from_the_issued_application(db, customer):
    application = _application("selected", license_type="TRIAL", users=5, expiry=date(2028, 1, 1))
    db.add(application)
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, application)

    assert _summary(db, customer) == ("TRIAL", 5, date(2028, 1, 1), False)
    row = db.query(CustomerLicense).one()
    assert (row.source, row.source_application_id, row.issued_on) == ("APPLICATION", application.id, date(2026, 1, 1))


def test_sooner_license_represents_customer_over_permanent_one(db, customer):
    """产品 A 永久、产品 B 试用剩 12 天: 客户显示的是 B."""
    db.add_all([_product(1, "数据平台"), _product(2, "协同办公")])
    permanent = _application("permanent", permanent=True, users=50, product_id=1, approved=datetime(2026, 3, 20))
    sooner = _application(
        "sooner",
        license_type="TRIAL",
        users=10,
        expiry=date(2026, 12, 28),
        product_id=2,
        approved=datetime(2026, 11, 28),
    )
    db.add_all([permanent, sooner])
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, permanent)
    license_application_crud.update_customer_license_info(db, 1, sooner)

    assert _summary(db, customer) == ("TRIAL", 10, date(2026, 12, 28), False)
    assert db.query(CustomerLicense).count() == 2


def test_summary_never_regresses_when_another_products_license_is_resynced(db, customer):
    db.add_all([_product(1, "数据平台"), _product(2, "协同办公")])
    later = _application(
        "later", license_type="OFFICIAL", users=20, expiry=date(2029, 1, 1), product_id=1, approved=datetime(2026, 2, 1)
    )
    sooner = _application(
        "sooner", license_type="TRIAL", users=5, expiry=date(2028, 1, 1), product_id=2, approved=datetime(2026, 3, 1)
    )
    db.add_all([later, sooner])
    db.commit()
    license_application_crud.update_customer_license_info(db, 1, later)

    license_application_crud.update_customer_license_info(db, 1, sooner)
    license_application_crud.update_customer_license_info(db, 1, later)

    assert _summary(db, customer) == ("TRIAL", 5, date(2028, 1, 1), False)


def test_latest_issued_application_is_the_current_license_of_its_product(db, customer):
    db.add(_product(1, "协同办公"))
    first = _application(
        "first", license_type="TRIAL", users=5, expiry=date(2028, 1, 1), product_id=1, approved=datetime(2026, 1, 1)
    )
    second = _application(
        "second",
        license_type="OFFICIAL",
        users=20,
        expiry=date(2028, 1, 1),
        product_id=1,
        approved=datetime(2026, 2, 1),
    )
    db.add_all([first, second])
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, first)
    license_application_crud.update_customer_license_info(db, 1, second)

    assert _summary(db, customer) == ("OFFICIAL", 20, date(2028, 1, 1), False)
    assert db.query(CustomerLicense).one().source_application_id == second.id


def test_cross_team_issued_application_leaves_customer_unchanged(db, customer):
    other_team_application = _application(
        "other-team", team_id=2, license_type="TRIAL", users=10, expiry=date(2028, 1, 1)
    )
    license_application_crud.update_customer_license_info(db, 1, other_team_application)
    db.commit()

    assert _summary(db, customer) == (None, None, None, False)
    assert db.query(CustomerLicense).count() == 0


def test_missing_customer_is_a_noop(db):
    application = _application("missing", customer_id=999, license_type="TRIAL", users=7, expiry=date(2029, 1, 1))

    license_application_crud.update_customer_license_info(db, 1, application)
    db.commit()

    assert db.query(CustomerLicense).count() == 0
    assert db.query(Customer).count() == 0


def test_commit_true_does_not_commit_unrelated_pending_changes_when_summary_is_unchanged(db, customer):
    application = _application("unchanged", license_type="OFFICIAL", users=20, expiry=date(2028, 1, 1))
    db.add(application)
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, application)
    unrelated = _customer(customer_id=2)
    unrelated.account_name = "待提交客户"
    db.add(unrelated)
    db.commit()
    unrelated.account_name = "pending change"

    license_application_crud.update_customer_license_info(db, 1, application, commit=True)
    db.rollback()

    assert db.query(Customer).filter_by(id=unrelated.id).one().account_name == "待提交客户"


def test_commit_false_defers_persistence_until_commit(db, customer):
    application = _application("deferred", license_type="TRIAL", users=5, expiry=date(2028, 1, 1))
    db.add(application)
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, application, commit=False)
    db.rollback()
    db.refresh(customer)
    assert _summary(db, customer) == (None, None, None, False)
    assert db.query(CustomerLicense).count() == 0

    license_application_crud.update_customer_license_info(db, 1, application, commit=False)
    db.commit()
    assert _summary(db, customer) == ("TRIAL", 5, date(2028, 1, 1), False)


def test_snapshot_includes_in_memory_issued_application_before_outer_commit(db, customer):
    application = _application(
        "issued-in-memory",
        status=LicenseApplicationStatus.APPROVED,
        license_type="OFFICIAL",
        users=32,
        expiry=date(2029, 1, 1),
    )
    db.add(application)
    db.commit()

    application.status = LicenseApplicationStatus.ISSUED
    with db.no_autoflush:
        assert (
            db.query(LicenseApplication.status).filter_by(id=application.id).scalar()
            == LicenseApplicationStatus.APPROVED
        )

    license_application_crud.update_customer_license_info(db, 1, application, commit=False)

    # 尚未提交: 直接读对象, refresh 会丢掉未 flush 的汇总列。
    assert (customer.license_type, customer.license_authorized_users, customer.license_expiry_date) == (
        "OFFICIAL",
        32,
        date(2029, 1, 1),
    )


def test_commit_true_persists_snapshot(db, customer):
    application = _application("committed", license_type="OFFICIAL", users=20, expiry=date(2028, 1, 1))
    db.add(application)
    db.commit()

    license_application_crud.update_customer_license_info(db, 1, application, commit=True)
    db.expire_all()
    persisted = db.query(Customer).filter_by(id=customer.id).one()

    assert (
        persisted.license_type,
        persisted.license_authorized_users,
        persisted.license_expiry_date,
        bool(persisted.license_is_permanent),
    ) == ("OFFICIAL", 20, date(2028, 1, 1), False)
