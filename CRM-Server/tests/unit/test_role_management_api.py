"""CRM-234: 角色页只读权限 (role:view)、按基础模板新建与复制为新角色。"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker

from app.api import permissions as permissions_api
from app.api import roles as roles_api
from app.core import deps
from app.core.database import Base, get_db
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User
from app.models.user_role import UserRole
from app.permissions.catalog import PERMISSIONS, SALES, template_codes

TEAM, OTHER_TEAM = 1, 2
MEMBER = 1
SALES_ROLE, OTHER_TEAM_ROLE = 1, 2


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'roles.db'}", connect_args={"check_same_thread": False})
    tables = [
        User.__table__, Team.__table__, UserTeam.__table__, Role.__table__,
        Permission.__table__, RolePermission.__table__, UserRole.__table__,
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

    session = sessionmaker(bind=engine, expire_on_commit=False)()
    session.add(User(id=MEMBER, email="rep@example.com", name="一线销售"))
    session.flush()
    session.add_all([
        Team(id=TEAM, name="One", code="TEAM_ONE", owner_id=MEMBER),
        Team(id=OTHER_TEAM, name="Two", code="TEAM_TWO", owner_id=MEMBER),
    ])
    session.flush()
    session.add_all(
        Permission(id=i, name=entry.name, code=entry.code, resource=entry.resource, action=entry.action)
        for i, entry in enumerate(PERMISSIONS, start=1)
    )
    session.add_all([
        Role(id=SALES_ROLE, team_id=TEAM, name="销售", template_key=SALES, template_synced_codes=[]),
        Role(id=OTHER_TEAM_ROLE, team_id=OTHER_TEAM, name="外队销售"),
    ])
    session.flush()
    ids = {entry.code: i for i, entry in enumerate(PERMISSIONS, start=1)}
    session.add_all(RolePermission(role_id=SALES_ROLE, permission_id=ids[code]) for code in template_codes(SALES))
    session.add(UserTeam(user_id=MEMBER, team_id=TEAM))
    session.add(UserRole(user_id=MEMBER, team_id=TEAM, role_id=SALES_ROLE))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture
def client_with(db: Session, monkeypatch):
    app = FastAPI()
    app.include_router(roles_api.router)
    app.include_router(permissions_api.router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[deps.get_current_user_team] = lambda: TEAM
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=MEMBER, name="管理员")
    monkeypatch.setattr(roles_api.permission_service, "invalidate_cache_on_role_permission_change", lambda *_: None)

    def build(granted: set[str]) -> TestClient:
        monkeypatch.setattr(
            deps.permission_crud,
            "get_user_permissions",
            lambda *_args, **_kwargs: [SimpleNamespace(code=code) for code in granted],
        )
        return TestClient(app, raise_server_exceptions=False)

    return build


def _codes(db: Session, role_id: int) -> set[str]:
    rows = (
        db.query(Permission.code)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .filter(RolePermission.role_id == role_id)
    )
    return {row.code for row in rows}


READS = [
    ("get", "/roles"),
    ("get", f"/roles/{SALES_ROLE}"),
    ("get", f"/roles/{SALES_ROLE}/users"),
    ("get", f"/roles/{SALES_ROLE}/template-sync"),
    ("get", "/permissions/catalog"),
]
WRITES = [
    ("post", "/roles", {"name": "新角色", "base_template": "blank"}),
    ("put", f"/roles/{SALES_ROLE}", {"name": "改名"}),
    ("delete", f"/roles/{SALES_ROLE}", None),
    ("post", f"/roles/{SALES_ROLE}/copy", {"name": "副本"}),
    ("put", f"/roles/{SALES_ROLE}/permissions", {"permission_ids": []}),
    ("post", f"/roles/{SALES_ROLE}/template-sync", None),
]


@pytest.mark.parametrize(("method", "path"), READS)
def test_view_only_user_can_read_roles_and_catalog(client_with, method, path):
    assert client_with({"role:view"}).request(method, path).status_code == 200


@pytest.mark.parametrize(("method", "path", "body"), WRITES)
def test_view_only_user_cannot_change_roles(client_with, db, method, path, body):
    response = client_with({"role:view"}).request(method, path, json=body)

    assert response.status_code == 403
    assert db.get(Role, SALES_ROLE).name == "销售"
    assert _codes(db, SALES_ROLE) == template_codes(SALES)


def test_catalog_lists_dependencies(client_with):
    groups = client_with({"role:view"}).get("/permissions/catalog").json()["groups"]
    items = {item["code"]: item for group in groups for item in group["permissions"]}

    assert items["customer:follow_up:all"]["requires"] == ["customer:follow_up:own"]
    assert items["customer:follow_up:own"]["requires"] == []


def test_create_from_sales_template_copies_exactly_the_sales_template(client_with, db):
    response = client_with({"role:manage"}).post("/roles", json={"name": "华南销售", "base_template": "sales"})

    assert response.status_code == 201
    body = response.json()
    assert body["template_key"] is None
    assert body["template_pending_count"] == 0
    assert _codes(db, body["id"]) == template_codes(SALES)


def test_create_blank_role_has_no_permissions(client_with, db):
    response = client_with({"role:manage"}).post("/roles", json={"name": "实习生", "base_template": "blank"})

    assert response.status_code == 201
    assert _codes(db, response.json()["id"]) == set()


@pytest.mark.parametrize("body", [{"name": "副所有者", "base_template": "team_owner"}, {"name": "无模板"}])
def test_create_requires_a_selectable_base_template(client_with, db, body):
    response = client_with({"role:manage"}).post("/roles", json=body)

    assert response.status_code == 422
    assert db.query(Role).filter(Role.name == body["name"]).first() is None


def test_copy_role_duplicates_saved_permissions_as_custom_role(client_with, db):
    response = client_with({"role:manage"}).post(
        f"/roles/{SALES_ROLE}/copy", json={"name": "销售副本", "description": "华东"}
    )

    assert response.status_code == 201
    body = response.json()
    assert (body["name"], body["description"], body["template_key"], body["member_count"]) == (
        "销售副本", "华东", None, 0,
    )
    assert _codes(db, body["id"]) == template_codes(SALES)


def test_copy_rejects_duplicate_names_and_other_team_roles(client_with):
    client = client_with({"role:manage"})

    assert client.post(f"/roles/{SALES_ROLE}/copy", json={"name": "销售"}).status_code == 400
    assert client.post(f"/roles/{OTHER_TEAM_ROLE}/copy", json={"name": "偷来的"}).status_code == 404


def test_permission_assign_and_remove_reject_other_team_role(client_with, db):
    client = client_with({"permission:manage"})
    perm = db.query(Permission).first()
    assert perm is not None

    assign_resp = client.post(
        f"/permissions/roles/{OTHER_TEAM_ROLE}/permissions",
        json={"permission_id": perm.id},
    )
    remove_resp = client.delete(
        f"/permissions/roles/{OTHER_TEAM_ROLE}/permissions/{perm.id}",
    )
    assert assign_resp.status_code == 404
    assert remove_resp.status_code == 404
