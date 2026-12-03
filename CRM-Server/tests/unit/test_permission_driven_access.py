"""CRM-231\uff1a线索/客户管理与负责人筛选只看权限码\uff0c不看角色名。"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.api import filter_options as filter_options_api
from app.api import leads as leads_api
from app.core import deps
from app.core.database import Base
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.lead import LeadAssignRequest

TEAM = 1
OTHER_TEAM = 2
CREATOR, REGIONAL, PLAIN, OUTSIDER, REP = 1, 2, 3, 4, 5


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db(tmp_path: Path):
    engine = create_engine(f"sqlite:///{tmp_path / 'permission-driven.db'}")

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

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
    session.add_all([
        User(id=CREATOR, email="creator@example.com", name="创建者"),
        User(id=REGIONAL, email="regional@example.com", name="区域经理张三"),
        User(id=PLAIN, email="plain@example.com", name="普通成员"),
        User(id=OUTSIDER, email="outsider@example.com", name="外队经理"),
        User(id=REP, email="rep@example.com", name="一线销售"),
    ])
    session.flush()
    session.add_all([
        Team(id=TEAM, name="One", code="TEAM_ONE", owner_id=CREATOR),
        Team(id=OTHER_TEAM, name="Two", code="TEAM_TWO", owner_id=CREATOR),
    ])
    session.flush()
    codes = ["lead:assign", "customer:assign", "lead:view:all", "opportunity:create", "sales_dashboard:view:team"]
    permissions = {
        code: Permission(id=i, name=code, code=code, resource=code.split(":")[0], action=code.split(":")[1])
        for i, code in enumerate(codes, start=1)
    }
    session.add_all(permissions.values())
    roles = {
        "区域经理": (TEAM, codes),
        "一线": (TEAM, ["opportunity:create"]),
        "只读": (TEAM, []),
        "外队销售": (OTHER_TEAM, codes),
    }
    role_ids = {}
    for role_id, (name, (team_id, role_codes)) in enumerate(roles.items(), start=1):
        session.add(Role(id=role_id, team_id=team_id, name=name))
        session.flush()
        session.add_all(RolePermission(role_id=role_id, permission_id=permissions[c].id) for c in role_codes)
        role_ids[name] = role_id
    # OUTSIDER 也在 TEAM 里\uff0c但权限只来自 OTHER_TEAM 的角色\uff0c不能渗到 TEAM。
    for user_id, team_id, role in [
        (REGIONAL, TEAM, "区域经理"),
        (PLAIN, TEAM, "只读"),
        (REP, TEAM, "一线"),
        (OUTSIDER, OTHER_TEAM, "外队销售"),
    ]:
        session.add(UserTeam(user_id=user_id, team_id=team_id))
        session.add(UserRole(user_id=user_id, team_id=team_id, role_id=role_ids[role]))
    session.add(UserTeam(user_id=OUTSIDER, team_id=TEAM))
    session.commit()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _user(db, user_id: int) -> User:
    user = db.get(User, user_id)
    assert user is not None
    return user


@pytest.mark.parametrize("code", ["lead:assign", "customer:assign"])
def test_custom_role_passes_assign_and_transfer_gates(db, code):
    regional = _user(db, REGIONAL)
    assert deps.require_permission(code)(team_id=TEAM, current_user=regional, db=db) is regional

    with pytest.raises(HTTPException) as denied:
        deps.require_permission(code)(team_id=TEAM, current_user=_user(db, PLAIN), db=db)
    assert denied.value.status_code == 403

    with pytest.raises(HTTPException):
        deps.require_permission(code)(team_id=TEAM, current_user=_user(db, OUTSIDER), db=db)


def test_lead_view_all_grants_access_to_others_leads(db, monkeypatch):
    lead = SimpleNamespace(owner_id=str(CREATOR), creator_id=str(CREATOR))
    monkeypatch.setattr(deps, "_get_lead_by_identifier", lambda db, lead_id, team_id: lead)

    assert deps.check_lead_access("lea_x", current_user=_user(db, REGIONAL), team_id=TEAM, db=db) is lead

    with pytest.raises(HTTPException) as denied:
        deps.check_lead_access("lea_x", current_user=_user(db, PLAIN), team_id=TEAM, db=db)
    assert denied.value.status_code == 403


@pytest.fixture
def assign_calls(monkeypatch):
    calls: list[str] = []
    lead = SimpleNamespace(id=7, public_id="lea_x", owner_id=None)
    monkeypatch.setattr(leads_api.lead_crud, "get_by_public_id", lambda db, lead_id, team_id: lead)
    monkeypatch.setattr(leads_api.lead_crud, "assign", lambda db, lead_id, owner_id: calls.append(owner_id) or lead)
    monkeypatch.setattr(leads_api, "queue_lead_assignment_notifications", lambda *args, **kwargs: None)
    monkeypatch.setattr(leads_api, "_build_lead_response", lambda db, assigned: assigned)
    return calls


@pytest.mark.asyncio
async def test_assign_lead_accepts_any_team_member_as_owner(db, assign_calls):
    await leads_api.assign_lead(
        "lea_x", LeadAssignRequest(owner_id=str(PLAIN)), team_id=TEAM, current_user=_user(db, REGIONAL), db=db
    )
    assert assign_calls == [str(PLAIN)]


@pytest.mark.asyncio
@pytest.mark.parametrize("target", [999, REP])
async def test_assign_lead_rejects_owner_outside_team(db, assign_calls, target):
    with pytest.raises(HTTPException) as rejected:
        await leads_api.assign_lead(
            "lea_x",
            LeadAssignRequest(owner_id=str(target)),
            team_id=OTHER_TEAM,
            current_user=_user(db, OUTSIDER),
            db=db,
        )
    assert rejected.value.status_code == 404
    assert assign_calls == []


def test_sales_dashboard_owner_filter_lists_opportunity_creators_of_this_team(db):
    response = filter_options_api.get_filter_owners(
        resource="sales_dashboard", team_id=TEAM, current_user=_user(db, REGIONAL), db=db
    )
    assert [(o.id, o.is_me) for o in response.data] == [(str(REGIONAL), True), (str(REP), False)]


def test_sales_dashboard_owner_filter_without_team_view_shows_only_self(db):
    response = filter_options_api.get_filter_owners(
        resource="sales_dashboard", team_id=TEAM, current_user=_user(db, REP), db=db
    )
    assert [o.id for o in response.data] == [str(REP)]
