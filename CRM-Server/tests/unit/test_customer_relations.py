"""CRM-238 客户双向关联 API & 权限可见性单元测试。"""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api.customer_relations import router as customer_relations_router
from app.core.database import Base, get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_license import CustomerLicense
from app.models.customer_relation import (
    CustomerRelation,
    CustomerRelationDirection,
    CustomerRelationType,
)
from app.models.deal_journey import CustomerDealJourney
from app.models.deployment import DeploymentInfo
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
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        Product.__table__,
        CustomerProduct.__table__,
        DeploymentInfo.__table__,
        LicenseApplication.__table__,
        CustomerLicense.__table__,
        CustomerDealJourney.__table__,
        CustomerRelation.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db = session_local()
    try:
        yield db
    finally:
        db.close()
        engine.dispose()


def _seed_user_with_perms(
    db,
    *,
    user_id: int,
    team_id: int,
    role_code: str,
    perm_codes: list[str],
) -> User:
    user = User(
        id=user_id,
        name=f"User-{user_id}",
        email=f"user{user_id}@example.com",
        password_hash="hashed",
    )
    db.add(user)
    role = Role(team_id=team_id, name=role_code)
    db.add(role)
    db.flush()
    db.add(UserRole(user_id=user.id, role_id=role.id, team_id=team_id))

    for code in perm_codes:
        perm = db.query(Permission).filter(Permission.code == code).first()
        if perm is None:
            perm = Permission(code=code, name=code, resource="customer", action=code)
            db.add(perm)
            db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))

    db.commit()
    return user


def _make_customer(
    db,
    *,
    team_id: int,
    public_id: str,
    name: str,
    owner_id: str,
    city: str = "上海",
    license_type: str | None = None,
    license_expiry_date: date | None = None,
    license_is_permanent: bool = False,
) -> Customer:
    now = business_now()
    customer = Customer(
        team_id=team_id,
        public_id=public_id,
        account_name=name,
        owner_id=owner_id,
        creator_id=owner_id,
        city=city,
        industry="互联网",
        source="线索转化",
        status="0",
        license_type=license_type,
        license_expiry_date=license_expiry_date,
        license_is_permanent=license_is_permanent,
        created_time=now,
        last_modified_time=now,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def _make_client(db, *, user: User, team_id: int) -> TestClient:
    app = FastAPI()
    app.include_router(customer_relations_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
        id=user.id, name=user.name, email=user.email
    )
    app.dependency_overrides[get_current_user_team] = lambda: team_id
    return TestClient(app)


@pytest.mark.parametrize(
    ("create_direction", "expected_type", "expected_from_a", "expected_from_b"),
    [
        (
            CustomerRelationDirection.PARENT_GROUP.value,
            CustomerRelationType.GROUP_SUBSIDIARY.value,
            CustomerRelationDirection.PARENT_GROUP.value,
            CustomerRelationDirection.SUBSIDIARY.value,
        ),
        (
            CustomerRelationDirection.SUBSIDIARY.value,
            CustomerRelationType.GROUP_SUBSIDIARY.value,
            CustomerRelationDirection.SUBSIDIARY.value,
            CustomerRelationDirection.PARENT_GROUP.value,
        ),
        (
            CustomerRelationDirection.SIBLING.value,
            CustomerRelationType.SIBLING.value,
            CustomerRelationDirection.SIBLING.value,
            CustomerRelationDirection.SIBLING.value,
        ),
        (
            CustomerRelationDirection.REFERRER.value,
            CustomerRelationType.REFERRAL.value,
            CustomerRelationDirection.REFERRER.value,
            CustomerRelationDirection.REFERRED.value,
        ),
        (
            CustomerRelationDirection.REFERRED.value,
            CustomerRelationType.REFERRAL.value,
            CustomerRelationDirection.REFERRED.value,
            CustomerRelationDirection.REFERRER.value,
        ),
        (
            CustomerRelationDirection.NEW_ENTITY.value,
            CustomerRelationType.ENTITY_CHANGE.value,
            CustomerRelationDirection.NEW_ENTITY.value,
            CustomerRelationDirection.OLD_ENTITY.value,
        ),
        (
            CustomerRelationDirection.OLD_ENTITY.value,
            CustomerRelationType.ENTITY_CHANGE.value,
            CustomerRelationDirection.OLD_ENTITY.value,
            CustomerRelationDirection.NEW_ENTITY.value,
        ),
        (
            CustomerRelationDirection.OTHER.value,
            CustomerRelationType.OTHER.value,
            CustomerRelationDirection.OTHER.value,
            CustomerRelationDirection.OTHER.value,
        ),
    ],
)
def test_all_relation_directions_sync_bidirectionally(
    db_session,
    create_direction: str,
    expected_type: str,
    expected_from_a: str,
    expected_from_b: str,
):
    team_id = 1
    admin = _seed_user_with_perms(
        db_session,
        user_id=1,
        team_id=team_id,
        role_code="ADMIN",
        perm_codes=["customer:view:all", "customer:profile_edit:all"],
    )
    today = business_now().date()
    cust_a = _make_customer(
        db_session,
        team_id=team_id,
        public_id="cust-a",
        name="星辰信息咨询有限公司",
        owner_id="1",
        city="上海",
        license_type="OFFICIAL",
        license_expiry_date=today - timedelta(days=10),
    )
    cust_b = _make_customer(
        db_session,
        team_id=team_id,
        public_id="cust-b",
        name="星辰科技（上海）有限公司",
        owner_id="1",
        city="北京",
        license_type="OFFICIAL",
        license_expiry_date=today + timedelta(days=180),
    )

    client = _make_client(db_session, user=admin, team_id=team_id)

    create_resp = client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={
            "related_customer_id": cust_b.public_id,
            "direction": create_direction,
            "remark": "  2026年续订换主体  ",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["relation_type"] == expected_type
    assert created["direction"] == expected_from_a
    assert created["remark"] == "2026年续订换主体"
    assert created["related_customer"]["id"] == cust_b.public_id
    assert created["related_customer"]["license_status"] == "official"
    assert "owner_id" not in created["related_customer"]
    assert "owner_name" not in created["related_customer"]

    # From B's perspective: automatically reversed (or symmetric)
    list_b = client.get(f"/v1/customers/{cust_b.public_id}/relations")
    assert list_b.status_code == 200
    rows_b = list_b.json()
    assert len(rows_b) == 1
    assert rows_b[0]["id"] == created["id"]
    assert rows_b[0]["relation_type"] == expected_type
    assert rows_b[0]["direction"] == expected_from_b
    assert rows_b[0]["remark"] == "2026年续订换主体"
    assert rows_b[0]["related_customer"]["id"] == cust_a.public_id
    assert rows_b[0]["related_customer"]["license_status"] == "expired"


def test_validation_self_link_duplicate_and_sync_edit_delete(db_session):
    team_id = 1
    admin = _seed_user_with_perms(
        db_session,
        user_id=1,
        team_id=team_id,
        role_code="ADMIN",
        perm_codes=["customer:view:all", "customer:profile_edit:all"],
    )
    cust_a = _make_customer(
        db_session, team_id=team_id, public_id="cust-a", name="客户A", owner_id="1"
    )
    cust_b = _make_customer(
        db_session,
        team_id=team_id,
        public_id="cust-b",
        name="客户B",
        owner_id="1",
        license_is_permanent=True,
    )
    client = _make_client(db_session, user=admin, team_id=team_id)

    # Self-link rejected
    self_resp = client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_a.public_id, "direction": "SIBLING"},
    )
    assert self_resp.status_code == 400

    # Create A -> B NEW_ENTITY
    r1 = client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_b.public_id, "direction": "NEW_ENTITY", "remark": "初始备注"},
    )
    assert r1.status_code == 201
    rel_id = r1.json()["id"]
    assert r1.json()["related_customer"]["license_is_permanent"] is True
    assert r1.json()["related_customer"]["license_status"] == "official"

    # Duplicate from reverse side rejected with 409
    dup_resp = client.post(
        f"/v1/customers/{cust_b.public_id}/relations",
        json={"related_customer_id": cust_a.public_id, "direction": "OLD_ENTITY"},
    )
    assert dup_resp.status_code == 409

    # Different relation type between same pair is allowed
    r2 = client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_b.public_id, "direction": "REFERRER"},
    )
    assert r2.status_code == 201

    # Edit remark on A -> synced to B
    upd = client.put(
        f"/v1/customers/{cust_a.public_id}/relations/{rel_id}",
        json={"remark": "更新后的备注"},
    )
    assert upd.status_code == 200
    assert upd.json()["remark"] == "更新后的备注"

    b_rows = client.get(f"/v1/customers/{cust_b.public_id}/relations").json()
    b_entity = next(row for row in b_rows if row["id"] == rel_id)
    assert b_entity["remark"] == "更新后的备注"

    # Delete from B -> removed from A too, customers remain intact
    del_resp = client.delete(f"/v1/customers/{cust_b.public_id}/relations/{rel_id}")
    assert del_resp.status_code == 200
    a_rows = client.get(f"/v1/customers/{cust_a.public_id}/relations").json()
    assert all(row["id"] != rel_id for row in a_rows)
    assert db_session.query(Customer).count() == 2


def test_visibility_and_permission_boundaries(db_session):
    team_id = 1
    admin = _seed_user_with_perms(
        db_session,
        user_id=1,
        team_id=team_id,
        role_code="ADMIN",
        perm_codes=["customer:view:all", "customer:profile_edit:all"],
    )
    sales1 = _seed_user_with_perms(
        db_session,
        user_id=2,
        team_id=team_id,
        role_code="SALES1",
        perm_codes=["customer:view:own", "customer:profile_edit:own"],
    )
    readonly_user = _seed_user_with_perms(
        db_session,
        user_id=3,
        team_id=team_id,
        role_code="VIEWER",
        perm_codes=["customer:view:all"],
    )

    cust_a = _make_customer(
        db_session, team_id=team_id, public_id="cust-a", name="销售1的客户A", owner_id="2"
    )
    cust_a2 = _make_customer(
        db_session, team_id=team_id, public_id="cust-a2", name="销售1的客户A2", owner_id="2"
    )
    cust_b = _make_customer(
        db_session, team_id=team_id, public_id="cust-b", name="销售2的私密客户B", owner_id="99"
    )

    admin_client = _make_client(db_session, user=admin, team_id=team_id)
    sales1_client = _make_client(db_session, user=sales1, team_id=team_id)
    viewer_client = _make_client(db_session, user=readonly_user, team_id=team_id)

    # Admin links A -> B (NEW_ENTITY) and A -> A2 (SIBLING)
    rel_ab = admin_client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_b.public_id, "direction": "NEW_ENTITY"},
    )
    assert rel_ab.status_code == 201
    rel_ab_id = rel_ab.json()["id"]

    rel_aa2 = admin_client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_a2.public_id, "direction": "SIBLING"},
    )
    assert rel_aa2.status_code == 201

    # Sales1 viewing A's relations must NOT see B (only A2)
    s1_relations = sales1_client.get(f"/v1/customers/{cust_a.public_id}/relations")
    assert s1_relations.status_code == 200
    ids_visible = [r["related_customer"]["id"] for r in s1_relations.json()]
    assert ids_visible == [cust_a2.public_id]

    # Sales1 searching candidates for A only sees A2 (excludes self A and unviewable B)
    candidates = sales1_client.get(f"/v1/customers/{cust_a.public_id}/relation-candidates")
    assert candidates.status_code == 200
    assert [c["id"] for c in candidates.json()] == [cust_a2.public_id]

    # Sales1 cannot link A -> B (403)
    forbidden_link = sales1_client.post(
        f"/v1/customers/{cust_a.public_id}/relations",
        json={"related_customer_id": cust_b.public_id, "direction": "OTHER"},
    )
    assert forbidden_link.status_code == 403

    # Sales1 cannot edit or delete hidden relation rel_ab_id (404, no leak)
    assert (
        sales1_client.put(
            f"/v1/customers/{cust_a.public_id}/relations/{rel_ab_id}",
            json={"remark": "try"},
        ).status_code
        == 404
    )
    assert (
        sales1_client.delete(f"/v1/customers/{cust_a.public_id}/relations/{rel_ab_id}").status_code
        == 404
    )

    # Read-only viewer can list both relations on A, but cannot create/edit/delete
    viewer_list = viewer_client.get(f"/v1/customers/{cust_a.public_id}/relations")
    assert viewer_list.status_code == 200
    assert len(viewer_list.json()) == 2
    assert (
        viewer_client.post(
            f"/v1/customers/{cust_a.public_id}/relations",
            json={"related_customer_id": cust_b.public_id, "direction": "OTHER"},
        ).status_code
        == 403
    )
    assert (
        viewer_client.put(
            f"/v1/customers/{cust_a.public_id}/relations/{rel_ab_id}",
            json={"remark": "nope"},
        ).status_code
        == 403
    )
    assert (
        viewer_client.delete(f"/v1/customers/{cust_a.public_id}/relations/{rel_ab_id}").status_code
        == 403
    )


def test_search_relation_candidates_filters_by_name_and_city(db_session):
    team_id = 1
    admin = _seed_user_with_perms(
        db_session,
        user_id=1,
        team_id=team_id,
        role_code="ADMIN",
        perm_codes=["customer:view:all", "customer:profile_edit:all"],
    )
    cust_self = _make_customer(
        db_session, team_id=team_id, public_id="cust-self", name="当前客户", owner_id="1", city="杭州"
    )
    cust_huami = _make_customer(
        db_session, team_id=team_id, public_id="cust-huami", name="华米科技有限公司", owner_id="1", city="合肥"
    )
    cust_shanghai = _make_customer(
        db_session, team_id=team_id, public_id="cust-sh", name="云岚架构科技", owner_id="1", city="上海"
    )

    client = _make_client(db_session, user=admin, team_id=team_id)

    by_name = client.get(f"/v1/customers/{cust_self.public_id}/relation-candidates", params={"q": "华米"})
    assert by_name.status_code == 200
    assert [c["id"] for c in by_name.json()] == [cust_huami.public_id]

    by_city = client.get(f"/v1/customers/{cust_self.public_id}/relation-candidates", params={"q": "上海"})
    assert by_city.status_code == 200
    assert [c["id"] for c in by_city.json()] == [cust_shanghai.public_id]

    unmatched = client.get(f"/v1/customers/{cust_self.public_id}/relation-candidates", params={"q": "不存在的公司"})
    assert unmatched.status_code == 200
    assert unmatched.json() == []
