"""CRM-283 客户交易主体接口: 可见性过滤、候选排序、默认切换与移除。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api.customer_trade_parties import router as customer_trade_parties_router
from app.core.database import Base, get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_license import CustomerLicense
from app.models.customer_relation import CustomerRelation
from app.models.customer_trade_party import CustomerTradeParty
from app.models.deal_journey import CustomerDealJourney
from app.models.invoice import InvoiceTitle
from app.models.license_application import LicenseApplication
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User
from app.models.user_role import UserRole
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=[
        User.__table__, Role.__table__, Permission.__table__, RolePermission.__table__, UserRole.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        Product.__table__,
        CustomerProduct.__table__,
        CustomerLicense.__table__,
        LicenseApplication.__table__,
        CustomerDealJourney.__table__, CustomerRelation.__table__,
        CustomerTradeParty.__table__, InvoiceTitle.__table__,
    ])
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _seed_user_with_perms(db, *, user_id: int, team_id: int, perm_codes: list[str]) -> User:
    user = User(id=user_id, name=f"User-{user_id}", email=f"user{user_id}@example.com", password_hash="hashed")
    db.add(user)
    role = Role(team_id=team_id, name=f"role-{user_id}")
    db.add(role)
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id, team_id=team_id))
    for code in perm_codes:
        perm = Permission(code=code, name=code, resource="customer", action=code)
        db.add(perm)
        db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.commit()
    return user


def _make_customer(db, *, team_id: int, public_id: str, name: str, owner_id: str, city: str = "上海") -> Customer:
    now = business_now()
    customer = Customer(
        team_id=team_id, public_id=public_id, account_name=name, owner_id=owner_id, creator_id=owner_id,
        city=city, industry="互联网", source="线索转化", status="0", created_time=now, last_modified_time=now,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def _make_client(db, *, user: User, team_id: int) -> TestClient:
    app = FastAPI()
    app.include_router(customer_trade_parties_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
        id=user.id, name=user.name, email=user.email
    )
    app.dependency_overrides[get_current_user_team] = lambda: team_id
    return TestClient(app)


def _add_trade_party(db, *, team_id: int, customer_id: int, trade_party_customer_id: int, is_default: bool) -> None:
    db.add(CustomerTradeParty(
        team_id=team_id, customer_id=customer_id, trade_party_customer_id=trade_party_customer_id,
        is_default=is_default, created_by="1", created_time=business_now(), updated_time=business_now(),
    ))
    db.commit()


def test_list_hides_trade_party_the_viewer_cannot_see(db_session):
    db = db_session
    owner = _seed_user_with_perms(
        db, user_id=1, team_id=1, perm_codes=["customer:view:own", "customer:profile_edit:own"]
    )
    _seed_user_with_perms(db, user_id=2, team_id=1, perm_codes=[])
    customer = _make_customer(db, team_id=1, public_id="cus_a", name="蓝湖科技", owner_id="1")
    agent = _make_customer(db, team_id=1, public_id="cus_b", name="云启信息", owner_id="2", city="上海市浦东新区")
    db.add(InvoiceTitle(
        team_id=1, customer_id=agent.id, title_type="COMPANY", title="云启信息技术有限公司", taxpayer_id="9131",
        created_time=business_now(), last_modified_time=business_now(),
    ))
    _add_trade_party(db, team_id=1, customer_id=customer.id, trade_party_customer_id=agent.id, is_default=True)

    own_view = _make_client(db, user=owner, team_id=1).get("/v1/customers/cus_a/trade-parties")
    assert own_view.status_code == 200
    assert own_view.json() == []  # 交易主体是别人的客户, 整行不返回

    admin = _seed_user_with_perms(db, user_id=3, team_id=1, perm_codes=["customer:view:all"])
    all_view = _make_client(db, user=admin, team_id=1).get("/v1/customers/cus_a/trade-parties")
    assert all_view.status_code == 200
    body = all_view.json()
    assert len(body) == 1
    assert body[0]["is_default"] is True
    assert body[0]["invoice_title_count"] == 1
    assert body[0]["trade_party"]["account_name"] == "云启信息"
    assert body[0]["trade_party"]["city"] == "上海市浦东新区"
    assert set(body[0]["trade_party"]) >= {"id", "public_id", "account_name", "city"}


def test_candidates_put_related_customers_first_and_skip_configured(db_session):
    db = db_session
    user = _seed_user_with_perms(
        db, user_id=1, team_id=1, perm_codes=["customer:view:all", "customer:profile_edit:all"]
    )
    customer = _make_customer(db, team_id=1, public_id="cus_a", name="蓝湖科技", owner_id="1")
    related = _make_customer(db, team_id=1, public_id="cus_b", name="云启信息", owner_id="2")
    _make_customer(db, team_id=1, public_id="cus_c", name="上海云启数码", owner_id="2", city="上海市徐汇区")
    configured = _make_customer(db, team_id=1, public_id="cus_d", name="已在列表", owner_id="2")
    db.add(CustomerRelation(
        team_id=1, source_customer_id=min(customer.id, related.id), target_customer_id=max(customer.id, related.id),
        pair_low_id=min(customer.id, related.id), pair_high_id=max(customer.id, related.id),
        relation_type="SIBLING", created_by="1", created_time=business_now(), updated_time=business_now(),
    ))
    _add_trade_party(db, team_id=1, customer_id=customer.id, trade_party_customer_id=configured.id, is_default=False)

    response = _make_client(db, user=user, team_id=1).get("/v1/customers/cus_a/trade-party-candidates")
    assert response.status_code == 200
    body = response.json()
    assert [item["customer"]["public_id"] for item in body] == ["cus_b", "cus_c"]
    assert body[0]["relation_direction"] == "SIBLING"
    assert body[1]["relation_direction"] is None
    assert body[0]["invoice_title_count"] == 0

    searched = _make_client(db, user=user, team_id=1).get(
        "/v1/customers/cus_a/trade-party-candidates", params={"q": "徐汇"}
    )
    assert [item["customer"]["public_id"] for item in searched.json()] == ["cus_c"]


def test_create_rejects_self_duplicate_and_invisible_customer(db_session):
    db = db_session
    user = _seed_user_with_perms(
        db, user_id=1, team_id=1, perm_codes=["customer:view:own", "customer:profile_edit:own"]
    )
    _seed_user_with_perms(db, user_id=2, team_id=1, perm_codes=[])
    _make_customer(db, team_id=1, public_id="cus_a", name="蓝湖科技", owner_id="1")
    _make_customer(db, team_id=1, public_id="cus_b", name="云启信息", owner_id="2")
    client = _make_client(db, user=user, team_id=1)

    self_add = client.post("/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_a"})
    assert self_add.status_code == 400
    invisible_add = client.post("/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_b"})
    assert invisible_add.status_code == 403

    admin = _seed_user_with_perms(
        db, user_id=3, team_id=1, perm_codes=["customer:view:all", "customer:profile_edit:all"]
    )
    admin_client = _make_client(db, user=admin, team_id=1)
    created = admin_client.post(
        "/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_b", "is_default": True}
    )
    assert created.status_code == 201
    assert created.json()["is_default"] is True
    duplicate = admin_client.post("/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_b"})
    assert duplicate.status_code == 409


def test_set_default_moves_the_star_and_removing_the_default_leaves_none(db_session):
    db = db_session
    user = _seed_user_with_perms(
        db, user_id=1, team_id=1, perm_codes=["customer:view:all", "customer:profile_edit:all"]
    )
    _make_customer(db, team_id=1, public_id="cus_a", name="蓝湖科技", owner_id="1")
    first = _make_customer(db, team_id=1, public_id="cus_b", name="云启信息", owner_id="1")
    second = _make_customer(db, team_id=1, public_id="cus_c", name="上海云启数码", owner_id="1")
    client = _make_client(db, user=user, team_id=1)

    first_row = client.post(
        "/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_b", "is_default": True}
    ).json()
    second_row = client.post("/v1/customers/cus_a/trade-parties", json={"trade_party_customer_id": "cus_c"}).json()
    assert [row["is_default"] for row in (first_row, second_row)] == [True, False]

    moved = client.patch(f"/v1/customers/cus_a/trade-parties/{second_row['id']}/set-default")
    assert moved.status_code == 200
    assert moved.json()["is_default"] is True
    flags = {
        row["trade_party"]["public_id"]: row["is_default"]
        for row in client.get("/v1/customers/cus_a/trade-parties").json()
    }
    assert flags == {"cus_c": True, "cus_b": False}

    removed = client.delete(f"/v1/customers/cus_a/trade-parties/{second_row['id']}")
    assert removed.status_code == 200
    remaining = client.get("/v1/customers/cus_a/trade-parties").json()
    assert [row["trade_party"]["public_id"] for row in remaining] == ["cus_b"]
    assert remaining[0]["is_default"] is False  # 移除默认项后不自动补位
    assert first.id != second.id
