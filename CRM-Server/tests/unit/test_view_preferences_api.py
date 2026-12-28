from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import deps
from app.core.database import Base
from app.main import app
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User
from app.models.user_role import UserRole
from app.models.view_preference import ViewPreference

TEST_TABLES = [
    User.__table__,
    Team.__table__,
    UserTeam.__table__,
    Role.__table__,
    Permission.__table__,
    RolePermission.__table__,
    UserRole.__table__,
    ViewPreference.__table__,
]


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine, tables=TEST_TABLES)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(User(id=1, email="user@example.com", name="普通成员", status="active"))
    db.add(User(id=2, email="admin@example.com", name="管理员", status="active"))
    db.add(Team(id=1, name="销售团队", code="TEAM001", owner_id=2))
    db.add(UserTeam(user_id=1, team_id=1, current_team=True))
    db.add(UserTeam(user_id=2, team_id=1, current_team=True))
    db.add(Role(id=1, team_id=1, name="团队负责人", template_key="team_owner"))
    db.add(UserRole(user_id=2, role_id=1, team_id=1))
    db.add(Permission(id=1, name="系统配置", code="system:config", resource="system", action="config"))
    db.add(RolePermission(role_id=1, permission_id=1))
    db.commit()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine, tables=TEST_TABLES)


@pytest.fixture
def client(db_session):
    app.dependency_overrides[deps.get_db] = lambda: db_session
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=1, status="active")
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        test_client.close()
    app.dependency_overrides.clear()


def test_saves_personal_preference_and_returns_it_as_effective(client):
    response = client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "personal",
            "config": {
                "version": 1,
                "columns": [
                    {"key": "owner", "order": 0, "visible": True},
                    {"key": "city", "order": 10, "visible": False},
                ],
            },
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["personal"]["user_id"] == 1
    assert body["effective_scope"] == "personal"
    assert [column["key"] for column in body["effective_config"]["columns"]] == ["owner", "city"]


def test_personal_preference_overrides_team_preference(client, db_session):
    db_session.add(ViewPreference(
        team_id=1,
        user_id=0,
        view_key="customers.list",
        scope="team",
        config_json='{"version":1,"columns":[{"key":"team_only","order":0,"visible":true}],"sorts":[],"filters":[]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.commit()

    client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "personal",
            "config": {"version": 1, "columns": [{"key": "personal_only", "order": 0, "visible": True}]},
        },
    )

    response = client.get("/api/v1/view-preferences/customers.list")

    assert response.status_code == 200
    assert response.json()["effective_scope"] == "personal"
    assert response.json()["effective_config"]["columns"][0]["key"] == "personal_only"


def test_rejects_team_preference_for_non_admin(client):
    response = client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "team",
            "config": {"version": 1, "columns": [{"key": "owner", "order": 0, "visible": True}]},
        },
    )

    assert response.status_code == 403


def test_system_config_holder_can_save_team_preference(client):
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=2, status="active")

    response = client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "team",
            "config": {"version": 1, "columns": [{"key": "owner", "order": 0, "visible": True}]},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["team"]["user_id"] == 0
    assert body["effective_scope"] == "team"
    assert body["effective_config"]["columns"][0]["key"] == "owner"


def test_team_owner_without_system_config_cannot_save_team_preference(client, db_session):
    db_session.query(RolePermission).delete()
    db_session.commit()
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=2, status="active")

    response = client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "team",
            "config": {"version": 1, "columns": [{"key": "owner", "order": 0, "visible": True}]},
        },
    )

    assert response.status_code == 403


def test_deleting_personal_preference_falls_back_to_team(client, db_session):
    db_session.add(ViewPreference(
        team_id=1,
        user_id=0,
        view_key="customers.list",
        scope="team",
        config_json='{"version":1,"columns":[{"key":"team_owner","order":0,"visible":true}],"sorts":[],"filters":[]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.add(ViewPreference(
        team_id=1,
        user_id=1,
        view_key="customers.list",
        scope="personal",
        config_json='{"version":1,"columns":[{"key":"personal_owner","order":0,"visible":true}],"sorts":[],"filters":[]}',
        created_by=1,
        updated_by=1,
    ))
    db_session.commit()

    response = client.delete("/api/v1/view-preferences/customers.list?scope=personal")

    assert response.status_code == 200
    body = response.json()
    assert body["personal"] is None
    assert body["team"] is not None
    assert body["effective_scope"] == "team"
    assert body["effective_config"]["columns"][0]["key"] == "team_owner"


def test_rejects_team_preference_reset_for_non_admin(client, db_session):
    db_session.add(ViewPreference(
        team_id=1,
        user_id=0,
        view_key="customers.list",
        scope="team",
        config_json='{"version":1,"columns":[{"key":"owner","order":0,"visible":true}],"sorts":[],"filters":[]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.commit()

    response = client.delete("/api/v1/view-preferences/customers.list?scope=team")

    assert response.status_code == 403


def test_rejects_oversized_column_preference_payload(client):
    response = client.put(
        "/api/v1/view-preferences/customers.list",
        json={
            "scope": "personal",
            "config": {
                "version": 1,
                "columns": [
                    {"key": f"field_{index}", "order": index, "visible": True}
                    for index in range(101)
                ],
            },
        },
    )

    assert response.status_code == 422


def test_creates_personal_custom_filter_view_with_provided_name(client):
    response = client.post(
        "/api/v1/view-preferences/customers.list/custom-views",
        json={
            "name": "  跟进中的我的客户  ",
            "config": {
                "version": 1,
                "columns": [],
                "filters": [{"field": "status", "op": "contains", "value": ["won"]}],
                "sorts": [],
            },
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "跟进中的我的客户"
    assert body["scope"] == "personal"
    assert body["user_id"] == 1
    assert body["is_default"] is False
    assert body["sort_order"] is None
    assert body["config"]["filters"][0]["field"] == "status"


def test_rejects_blank_custom_view_name(client):
    response = client.post(
        "/api/v1/view-preferences/customers.list/custom-views",
        json={"name": "   ", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
    )

    assert response.status_code == 422


def test_custom_view_round_trips_business_journey_display_mode(client):
    response = client.post(
        "/api/v1/view-preferences/business-journeys.list/custom-views",
        json={
            "name": "看板视图",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": [], "display_mode": "board"},
        },
    )

    assert response.status_code == 201
    assert response.json()["config"]["display_mode"] == "board"


def test_custom_view_list_skips_a_stored_display_mode_this_contract_cannot_read(client, db_session):
    db_session.add(ViewPreference(
        team_id=1,
        user_id=1,
        view_key="business-journeys.list",
        scope="personal",
        preference_key="custom:unsupported",
        name="无效展示模式",
        is_default=0,
        config_json='{"version": 1, "columns": [], "filters": [], "sorts": [], "display_mode": "cards"}',
        created_by=1,
        updated_by=1,
    ))
    db_session.add(ViewPreference(
        team_id=1,
        user_id=1,
        view_key="business-journeys.list",
        scope="personal",
        preference_key="custom:chart",
        name="旧图表视图",
        is_default=0,
        config_json='{"version": 1, "columns": [], "filters": [], "sorts": [], "display_mode": "chart"}',
        created_by=1,
        updated_by=1,
    ))
    db_session.commit()
    created = client.post(
        "/api/v1/view-preferences/business-journeys.list/custom-views",
        json={
            "name": "表格视图",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": [], "display_mode": "table"},
        },
    )
    assert created.status_code == 201

    response = client.get("/api/v1/view-preferences/business-journeys.list/custom-views")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [(item["name"], item["config"]["display_mode"]) for item in items] == [
        ("旧图表视图", "table"),
        ("表格视图", "table"),
    ]


def test_view_preference_rejects_unknown_display_mode(client):
    response = client.post(
        "/api/v1/view-preferences/business-journeys.list/custom-views",
        json={"name": "错误展示", "config": {"version": 1, "columns": [], "display_mode": "cards"}},
    )

    assert response.status_code == 422


def test_old_view_config_without_display_mode_still_parses(client):
    response = client.post(
        "/api/v1/view-preferences/customers.list/custom-views",
        json={"name": "旧配置", "config": {"version": 1, "columns": []}},
    )

    assert response.status_code == 201
    assert response.json()["config"]["display_mode"] is None


def test_custom_filter_views_keep_the_names_supplied_at_creation(client):
    for _ in range(2):
        response = client.post(
            "/api/v1/view-preferences/leads.list/custom-views",
            json={"name": "跟进中的我的线索", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
        )
        assert response.status_code == 201

    response = client.get("/api/v1/view-preferences/leads.list/custom-views")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["跟进中的我的线索", "跟进中的我的线索"]


def test_custom_filter_views_are_only_visible_to_creator(client, db_session):
    db_session.add(ViewPreference(
        team_id=1,
        user_id=2,
        view_key="leads.list",
        scope="personal",
        preference_key="custom:99",
        name="视图 1",
        is_default=0,
        config_json='{"version":1,"columns":[],"sorts":[],"filters":[{"field":"owner_id","op":"contains","value":["2"]}]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.commit()

    response = client.get("/api/v1/view-preferences/leads.list/custom-views")

    assert response.status_code == 200
    assert response.json()["items"] == []


def test_renames_and_deletes_owned_custom_filter_view(client):
    created = client.post(
        "/api/v1/view-preferences/leads.list/custom-views",
        json={"name": "跟进中的我的线索", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
    ).json()

    rename_response = client.patch(
        f"/api/v1/view-preferences/leads.list/custom-views/{created['id']}",
        json={"name": "本周重点"},
    )

    assert rename_response.status_code == 200
    assert rename_response.json()["name"] == "本周重点"

    delete_response = client.delete(f"/api/v1/view-preferences/leads.list/custom-views/{created['id']}")
    assert delete_response.status_code == 204

    list_response = client.get("/api/v1/view-preferences/leads.list/custom-views")
    assert list_response.json()["items"] == []

def test_rejects_blank_custom_filter_view_name(client):
    created = client.post(
        "/api/v1/view-preferences/customers.list/custom-views",
        json={"name": "跟进中的我的客户", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
    ).json()

    response = client.patch(
        f"/api/v1/view-preferences/customers.list/custom-views/{created['id']}",
        json={"name": "   "},
    )

    assert response.status_code == 422


def test_rejects_updating_other_users_custom_filter_view(client, db_session):
    db_session.add(ViewPreference(
        id=100,
        team_id=1,
        user_id=2,
        view_key="customers.list",
        scope="personal",
        preference_key="custom:100",
        name="别人的视图",
        is_default=0,
        config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.commit()

    response = client.patch(
        "/api/v1/view-preferences/customers.list/custom-views/100",
        json={"name": "不能改"},
    )

    assert response.status_code == 404


def test_custom_filter_view_can_move_to_front(client):
    first = client.post(
        "/api/v1/view-preferences/leads.list/custom-views",
        json={"name": "跟进中的我的线索", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
    ).json()
    second = client.post(
        "/api/v1/view-preferences/leads.list/custom-views",
        json={"name": "跟进中的我的线索", "config": {"version": 1, "columns": [], "filters": [], "sorts": []}},
    ).json()

    response = client.patch(
        f"/api/v1/view-preferences/leads.list/custom-views/{second['id']}",
        json={"sort_order": -1},
    )

    assert response.status_code == 200
    assert response.json()["sort_order"] == -1

    list_response = client.get("/api/v1/view-preferences/leads.list/custom-views")

    assert list_response.status_code == 200
    assert [item["id"] for item in list_response.json()["items"]] == [second["id"], first["id"]]


def test_customers_list_auto_seeds_warning_views_once_for_new_and_existing_users(client, db_session):
    # Existing user already has a custom view before upgrade
    db_session.add(ViewPreference(
        team_id=1,
        user_id=1,
        view_key="customers.list",
        scope="personal",
        preference_key="custom:500",
        name="我的客户",
        is_default=0,
        sort_order=None,
        config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
        created_by=1,
        updated_by=1,
    ))
    db_session.commit()

    first_resp = client.get("/api/v1/view-preferences/customers.list/custom-views")
    assert first_resp.status_code == 200
    items = first_resp.json()["items"]
    assert [item["name"] for item in items] == [
        "我的客户",
        "大客户沉睡预警",
        "在途商机停滞",
        "有逾期回款",
    ]
    seeded_by_name = {item["name"]: item for item in items[1:]}
    assert seeded_by_name["大客户沉睡预警"]["sort_order"] is None
    assert seeded_by_name["大客户沉睡预警"]["config"]["filters"] == [
        {"field": "total_contract_amount", "op": "gte", "value": 500000},
        {"field": "days_since_last_touchpoint", "op": "gte", "value": 30},
    ]
    assert seeded_by_name["大客户沉睡预警"]["config"]["sorts"] == [
        {"field": "days_since_last_touchpoint", "direction": "desc"},
    ]
    assert [c["key"] for c in seeded_by_name["大客户沉睡预警"]["config"]["columns"]] == [
        "total_contract_amount",
        "days_since_last_touchpoint",
        "last_touchpoint_at",
    ]
    assert seeded_by_name["在途商机停滞"]["config"]["filters"] == [
        {"field": "open_opportunity_count", "op": "gte", "value": 1},
        {"field": "days_since_last_touchpoint", "op": "gte", "value": 14},
    ]
    assert seeded_by_name["有逾期回款"]["config"]["filters"] == [
        {"field": "payment_health_status", "op": "in", "value": ["OVERDUE"]},
    ]

    # Deleting all 3 seeded views and resetting personal column preference never re-seeds
    for item in items[1:]:
        del_resp = client.delete(f"/api/v1/view-preferences/customers.list/custom-views/{item['id']}")
        assert del_resp.status_code == 204

    client.delete("/api/v1/view-preferences/customers.list?scope=personal")

    second_resp = client.get("/api/v1/view-preferences/customers.list/custom-views")
    assert second_resp.status_code == 200
    assert [item["name"] for item in second_resp.json()["items"]] == ["我的客户"]

    # Default preference endpoint does not leak the seed sentinel
    pref_resp = client.get("/api/v1/view-preferences/customers.list")
    assert pref_resp.status_code == 200
    assert pref_resp.json()["personal"] is None


def _grant_permission(
    db_session,
    *,
    user_id: int,
    role_id: int,
    permission_id: int,
    code: str,
    team_id: int = 1,
) -> None:
    if db_session.get(User, user_id) is None:
        db_session.add(User(id=user_id, email=f"user{user_id}@example.com", name=f"成员{user_id}", status="active"))
    if db_session.get(Team, team_id) is None:
        db_session.add(Team(id=team_id, name=f"团队{team_id}", code=f"TEAM{team_id:03d}", owner_id=user_id))
    db_session.add(UserTeam(user_id=user_id, team_id=team_id, current_team=True))
    db_session.add(Role(id=role_id, team_id=team_id, name=f"角色{role_id}", template_key=f"tpl_{role_id}"))
    db_session.add(UserRole(user_id=user_id, role_id=role_id, team_id=team_id))
    if db_session.get(Permission, permission_id) is None:
        parts = code.split(":")
        db_session.add(Permission(
            id=permission_id,
            name=code,
            code=code,
            resource=parts[0],
            action=parts[1] if len(parts) > 1 else "manage",
        ))
    db_session.add(RolePermission(role_id=role_id, permission_id=permission_id))
    db_session.commit()


def test_team_shared_custom_view_crud_allowed_for_view_team_manage_and_system_config(client, db_session):
    _grant_permission(
        db_session,
        user_id=3,
        role_id=3,
        permission_id=2,
        code="view:team:manage",
    )

    # User 3 with view:team:manage creates, updates, and deletes a team shared custom view
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=3, status="active")
    create_resp = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "  团队高优商机  ",
            "scope": "team",
            "config": {
                "version": 1,
                "columns": [{"key": "total_amount", "order": 0, "visible": True}],
                "filters": [{"field": "status", "op": "in", "value": ["0"]}],
                "sorts": [{"field": "total_amount", "direction": "desc"}],
                "summaries": {"total_amount": "sum"},
            },
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    team_view = create_resp.json()
    assert team_view["name"] == "团队高优商机"
    assert team_view["scope"] == "team"
    assert team_view["user_id"] == 0
    assert team_view["is_default"] is False
    assert team_view["preference_key"] == f"custom:{team_view['id']}"
    assert team_view["created_by"] == 3
    assert team_view["config"]["summaries"] == {"total_amount": "sum"}

    stored = db_session.get(ViewPreference, team_view["id"])
    assert stored is not None
    assert stored.scope == "team"
    assert stored.user_id == 0
    assert stored.is_default == 0
    assert stored.preference_key == f"custom:{team_view['id']}"

    # User 2 with system:config (Q2=A) can also create, update, and delete team shared custom views
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=2, status="active")
    create_by_admin = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "管理员共享视图",
            "scope": "team",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": []},
        },
    )
    assert create_by_admin.status_code == 201, create_by_admin.text
    admin_view = create_by_admin.json()
    assert admin_view["scope"] == "team"
    assert admin_view["user_id"] == 0
    assert admin_view["is_default"] is False
    assert admin_view["preference_key"] == f"custom:{admin_view['id']}"

    patch_resp = client.patch(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{team_view['id']}",
        json={"name": "团队核心商机", "sort_order": 1},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["name"] == "团队核心商机"
    assert patch_resp.json()["sort_order"] == 1
    assert patch_resp.json()["updated_by"] == 2

    delete_resp = client.delete(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{admin_view['id']}"
    )
    assert delete_resp.status_code == 204


def test_regular_sales_user_blocked_from_team_views_but_can_manage_personal_views(client, db_session):
    # Create a team view as admin (user 2) first
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=2, status="active")
    team_view = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "团队标准视图",
            "scope": "team",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": []},
        },
    ).json()

    # Switch to regular sales user (user 1, without view:team:manage or system:config)
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(id=1, status="active")

    post_team = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "试图建团队视图",
            "scope": "team",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": []},
        },
    )
    assert post_team.status_code == 403

    patch_team = client.patch(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{team_view['id']}",
        json={"name": "试图改团队视图"},
    )
    assert patch_team.status_code == 403

    delete_team = client.delete(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{team_view['id']}"
    )
    assert delete_team.status_code == 403

    # Regular sales user can still create, update, and delete their own personal custom views
    personal_create = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "我的个人视图",
            "scope": "personal",
            "config": {"version": 1, "columns": [], "filters": [], "sorts": []},
        },
    )
    assert personal_create.status_code == 201
    personal_id = personal_create.json()["id"]

    personal_patch = client.patch(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{personal_id}",
        json={"name": "我的个人视图-已改"},
    )
    assert personal_patch.status_code == 200
    assert personal_patch.json()["name"] == "我的个人视图-已改"

    personal_delete = client.delete(
        f"/api/v1/view-preferences/opportunities.list/custom-views/{personal_id}"
    )
    assert personal_delete.status_code == 204


def test_list_custom_views_orders_team_and_personal_separately_and_isolates_teams_and_users(
    client, db_session
):
    db_session.add(Team(id=2, name="其他团队", code="TEAM002", owner_id=2))
    db_session.add_all([
        # Current team (team 1) shared views with mixed sort_order (NULLs last, then ASC, then id ASC)
        ViewPreference(
            id=10, team_id=1, user_id=0, view_key="contracts.list", scope="team",
            preference_key="custom:10", name="团队无序A", is_default=0, sort_order=None,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        ViewPreference(
            id=11, team_id=1, user_id=0, view_key="contracts.list", scope="team",
            preference_key="custom:11", name="团队序2", is_default=0, sort_order=2,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        ViewPreference(
            id=12, team_id=1, user_id=0, view_key="contracts.list", scope="team",
            preference_key="custom:12", name="团队序1", is_default=0, sort_order=1,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        ViewPreference(
            id=13, team_id=1, user_id=0, view_key="contracts.list", scope="team",
            preference_key="custom:13", name="团队无序B", is_default=0, sort_order=None,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        # Current user (user 1) personal views with negative/positive/NULL sort_order
        ViewPreference(
            id=20, team_id=1, user_id=1, view_key="contracts.list", scope="personal",
            preference_key="custom:20", name="个人无序A", is_default=0, sort_order=None,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=1, updated_by=1,
        ),
        ViewPreference(
            id=21, team_id=1, user_id=1, view_key="contracts.list", scope="personal",
            preference_key="custom:21", name="个人置顶", is_default=0, sort_order=-10,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=1, updated_by=1,
        ),
        ViewPreference(
            id=22, team_id=1, user_id=1, view_key="contracts.list", scope="personal",
            preference_key="custom:22", name="个人序0", is_default=0, sort_order=0,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=1, updated_by=1,
        ),
        # Another user's personal view in team 1 -> MUST NOT leak
        ViewPreference(
            id=30, team_id=1, user_id=2, view_key="contracts.list", scope="personal",
            preference_key="custom:30", name="他人个人视图", is_default=0, sort_order=0,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        # Another team's shared view -> MUST NOT leak
        ViewPreference(
            id=40, team_id=2, user_id=0, view_key="contracts.list", scope="team",
            preference_key="custom:40", name="外团队共享视图", is_default=0, sort_order=0,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=2, updated_by=2,
        ),
        # Another team's personal view for user 1 -> MUST NOT leak
        ViewPreference(
            id=41, team_id=2, user_id=1, view_key="contracts.list", scope="personal",
            preference_key="custom:41", name="外团队个人视图", is_default=0, sort_order=0,
            config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
            created_by=1, updated_by=1,
        ),
    ])
    db_session.commit()

    response = client.get("/api/v1/view-preferences/contracts.list/custom-views")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [(item["scope"], item["name"]) for item in items] == [
        ("team", "团队序1"),
        ("team", "团队序2"),
        ("team", "团队无序A"),
        ("team", "团队无序B"),
        ("personal", "个人置顶"),
        ("personal", "个人序0"),
        ("personal", "个人无序A"),
    ]


def test_rejects_patching_and_deleting_other_users_personal_custom_view_with_404(client, db_session):
    db_session.add(ViewPreference(
        id=101,
        team_id=1,
        user_id=2,
        view_key="contracts.list",
        scope="personal",
        preference_key="custom:101",
        name="用户2的个人视图",
        is_default=0,
        config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
        created_by=2,
        updated_by=2,
    ))
    db_session.commit()

    patch_resp = client.patch(
        "/api/v1/view-preferences/contracts.list/custom-views/101",
        json={"name": "越权修改"},
    )
    assert patch_resp.status_code == 404

    delete_resp = client.delete(
        "/api/v1/view-preferences/contracts.list/custom-views/101"
    )
    assert delete_resp.status_code == 404
    assert db_session.get(ViewPreference, 101) is not None


def test_config_summaries_round_trip_defaults_and_64_entry_limit(client, db_session):
    all_metrics = {
        "total_amount": "sum",
        "unit_price": "avg",
        "user_count": "max",
        "win_probability": "min",
        "expected_closing_date": "empty_count",
        "customer_name": "filled_count",
        "stage_name": "none",
    }

    # Round-trip all valid SummaryMetric values on PUT default preference
    put_resp = client.put(
        "/api/v1/view-preferences/opportunities.list",
        json={
            "scope": "personal",
            "config": {"version": 1, "columns": [], "summaries": all_metrics},
        },
    )
    assert put_resp.status_code == 200, put_resp.text
    assert put_resp.json()["effective_config"]["summaries"] == all_metrics

    # Round-trip on custom view create + list
    create_resp = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "含汇总配置的视图",
            "config": {"version": 1, "columns": [], "summaries": all_metrics},
        },
    )
    assert create_resp.status_code == 201
    assert create_resp.json()["config"]["summaries"] == all_metrics

    # Backward-compatible default {} when omitted in payload and in legacy DB JSON
    omitted_resp = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "省略summaries视图",
            "config": {"version": 1, "columns": []},
        },
    )
    assert omitted_resp.status_code == 201
    assert omitted_resp.json()["config"]["summaries"] == {}

    db_session.add(ViewPreference(
        team_id=1,
        user_id=1,
        view_key="leads.list",
        scope="personal",
        preference_key="custom:legacy",
        name="旧版JSON视图",
        is_default=0,
        config_json='{"version":1,"columns":[],"sorts":[],"filters":[]}',
        created_by=1,
        updated_by=1,
    ))
    db_session.commit()
    legacy_list = client.get("/api/v1/view-preferences/leads.list/custom-views")
    assert legacy_list.status_code == 200
    assert legacy_list.json()["items"][0]["config"]["summaries"] == {}

    # Exactly 64 entries accepted
    resp_64 = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "64列上限",
            "config": {
                "version": 1,
                "columns": [],
                "summaries": {f"col_{i}": "sum" for i in range(64)},
            },
        },
    )
    assert resp_64.status_code == 201
    assert len(resp_64.json()["config"]["summaries"]) == 64

    # 65 entries rejected with 422
    resp_65 = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "超64列上限",
            "config": {
                "version": 1,
                "columns": [],
                "summaries": {f"col_{i}": "sum" for i in range(65)},
            },
        },
    )
    assert resp_65.status_code == 422

    # Invalid SummaryMetric rejected with 422
    resp_invalid = client.post(
        "/api/v1/view-preferences/opportunities.list/custom-views",
        json={
            "name": "非法汇总指标",
            "config": {
                "version": 1,
                "columns": [],
                "summaries": {"total_amount": "median"},
            },
        },
    )
    assert resp_invalid.status_code == 422
