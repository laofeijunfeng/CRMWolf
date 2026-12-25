"""API tests for /v1/automations and standalone /v1/automations/confirmations endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import automations as automations_api
from app.core import database, deps
from app.core.database import Base
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationEvent,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunStep,
    AutomationVersion,
)
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import FollowUpTask, FollowUpTaskEvent
from app.models.system_config import SystemConfig
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.services.automation.confirmations import create_confirmation_card
from app.services.automation.templates import get_template


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite_api(_type, _compiler, **_kw):
    return "INTEGER"



@pytest.fixture()
def api_env(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        Team.__table__,
        User.__table__,
        UserTeam.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        SystemConfig.__table__,
        Product.__table__,
        Customer.__table__,
        CustomerProduct.__table__,
        CustomerMember.__table__,
        FollowUpTask.__table__,
        FollowUpTaskEvent.__table__,
        Automation.__table__,
        AutomationVersion.__table__,
        AutomationEvent.__table__,
        AutomationRun.__table__,
        AutomationRunStep.__table__,
        AutomationConfirmation.__table__,
    ]
    renamed = []
    for tbl in tables:
        for idx in tbl.indexes:
            if idx.name and not idx.name.startswith(f"{tbl.name}__"):
                renamed.append((idx, idx.name))
                idx.name = f"{tbl.name}__{idx.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for idx, orig in renamed:
            idx.name = orig
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    db.add(Team(id=101, name="一队", code="t101", owner_id=1))
    db.add(Team(id=202, name="二队", code="t202", owner_id=9))
    u1 = User(id=1, name="管理员", email="a@test.local", password_hash="x", status=UserStatus.ACTIVE)
    u2 = User(id=2, name="销售主管", email="m@test.local", password_hash="x", status=UserStatus.ACTIVE)
    db.add_all([u1, u2])
    db.add_all([UserTeam(team_id=101, user_id=1), UserTeam(team_id=101, user_id=2)])
    role = Role(id=10, team_id=101, name="销售", template_key="sales_manager")
    perm = Permission(id=1, code="customer:follow_up:all", name="写跟进", resource="customer", action="follow_up")
    db.add_all([role, perm])
    db.flush()
    db.add_all([RolePermission(role_id=10, permission_id=1), UserRole(user_id=2, role_id=10, team_id=101)])
    db.add(
        Customer(
            id=501,
            public_id="cus_501",
            team_id=101,
            account_name="华东电力",
            city="上海",
            owner_id="2",
            creator_id="1",
            status=0,
        )
    )
    db.commit()

    app = FastAPI()
    app.include_router(automations_api.router)

    state = {
        "team_id": 101,
        "user": u1,
        "permissions": {"automation:read", "automation:create", "automation:edit", "automation:publish"},
    }

    def _get_db():
        yield db

    def _get_user():
        return state["user"]

    def _get_team():
        return state["team_id"]

    monkeypatch.setattr(
        deps.permission_crud,
        "get_user_permissions",
        lambda _db, _uid, _tid: [SimpleNamespace(code=c) for c in state["permissions"]],
    )
    app.dependency_overrides[database.get_db] = _get_db
    app.dependency_overrides[deps.get_db] = _get_db
    app.dependency_overrides[deps.get_current_active_user] = _get_user
    app.dependency_overrides[deps.get_current_user] = _get_user
    app.dependency_overrides[deps.get_current_user_team] = _get_team

    client = TestClient(app)
    yield SimpleNamespace(client=client, db=db, state=state, u1=u1, u2=u2)
    db.close()


def test_automation_crud_publish_and_team_isolation(api_env):
    tpl = get_template("contract_approval_notify")
    assert tpl is not None

    # Create requires automation:create
    api_env.state["permissions"].discard("automation:create")
    resp = api_env.client.post(
        "/v1/automations",
        json={"name": "合同通过通知", "template_key": "contract_approval_notify", "config": tpl["default_config"]},
    )
    assert resp.status_code == 403

    api_env.state["permissions"].add("automation:create")
    created = api_env.client.post(
        "/v1/automations",
        json={"name": "合同通过通知", "template_key": "contract_approval_notify", "config": tpl["default_config"]},
    )
    assert created.status_code == 201, created.text
    auto_id = created.json()["public_id"]
    assert created.json()["status"] == "draft"

    # Publish requires automation:publish
    api_env.state["permissions"].discard("automation:publish")
    assert api_env.client.post(f"/v1/automations/{auto_id}/publish").status_code == 403
    api_env.state["permissions"].add("automation:publish")
    pub = api_env.client.post(f"/v1/automations/{auto_id}/publish")
    assert pub.status_code == 200
    assert pub.json()["status"] == "published"
    assert pub.json()["current_version"] == 1

    # Team isolation: team 202 sees empty list and 404 on team 101 record
    api_env.state["team_id"] = 202
    assert api_env.client.get("/v1/automations").json() == []
    assert api_env.client.get(f"/v1/automations/{auto_id}").status_code == 404


def test_standalone_confirmation_works_without_automation_read(api_env):
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    created = api_env.client.post(
        "/v1/automations",
        json={"name": "商机停留", "template_key": "opportunity_stage_stagnant", "config": tpl["default_config"]},
    )
    auto_id = created.json()["id"]
    run = AutomationRun(
        team_id=101,
        automation_id=auto_id,
        version_number=1,
        event_key="manual:confirm_page_test",
        trigger_source="manual",
        status=AutomationRunStatus.WAITING_CONFIRMATION,
        pending_confirmations_count=1,
        created_time=datetime.utcnow(),
    )
    api_env.db.add(run)
    api_env.db.flush()
    card = create_confirmation_card(
        api_env.db,
        team_id=101,
        automation_id=auto_id,
        run_id=run.id,
        step_index=2,
        write_key="follow_up_task",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"title": "跟进客户", "due_at": (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%d")},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    api_env.db.commit()

    # Switch to user 2 with ZERO automation permissions (Q2=A).
    api_env.state["user"] = api_env.u2
    api_env.state["permissions"] = {"customer:follow_up:all"}

    # Cannot open automation list, but CAN view & confirm the standalone confirmation card.
    assert api_env.client.get("/v1/automations").status_code == 403
    view = api_env.client.get(f"/v1/automations/confirmations/{card.public_id}")
    assert view.status_code == 200, view.text
    assert view.json()["can_confirm"] is True

    confirmed = api_env.client.post(f"/v1/automations/confirmations/{card.public_id}/confirm")
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["status"] == "CONFIRMED"
    assert confirmed.json()["receipt"]["resource_type"] == "follow_up_task"


def test_runs_filter_include_dry_run_and_run_detail_can_confirm(api_env):
    tpl = get_template("opportunity_stage_stagnant")
    assert tpl is not None
    created = api_env.client.post(
        "/v1/automations",
        json={"name": "试运行筛选测试", "template_key": "opportunity_stage_stagnant", "config": tpl["default_config"]},
    )
    auto_id = created.json()["id"]
    auto_pub = created.json()["public_id"]

    formal_run = AutomationRun(
        team_id=101,
        automation_id=auto_id,
        version_number=1,
        event_key="manual:formal_1",
        trigger_source="manual",
        dry_run=False,
        status=AutomationRunStatus.WAITING_CONFIRMATION,
        pending_confirmations_count=1,
        created_time=datetime.utcnow(),
    )
    dry_run = AutomationRun(
        team_id=101,
        automation_id=auto_id,
        version_number=0,
        event_key="dry:dry_1",
        trigger_source="dry_run",
        dry_run=True,
        status=AutomationRunStatus.COMPLETED,
        created_time=datetime.utcnow(),
    )
    api_env.db.add_all([formal_run, dry_run])
    api_env.db.flush()
    create_confirmation_card(
        api_env.db,
        team_id=101,
        automation_id=auto_id,
        run_id=formal_run.id,
        step_index=2,
        write_key="follow_up_task",
        target_type="customer",
        target_id=501,
        target_public_id="cus_501",
        target_name="华东电力",
        payload={"title": "跟进任务"},
        evidence=[],
        confirmer_tokens=["owner"],
        confirmer_user_ids=[2],
    )
    api_env.db.commit()

    all_runs = api_env.client.get(f"/v1/automations/{auto_pub}/runs").json()
    assert len(all_runs["items"]) == 2
    assert all_runs["total_formal_runs"] == 1

    formal_only = api_env.client.get(f"/v1/automations/{auto_pub}/runs", params={"include_dry_run": "false"}).json()
    assert len(formal_only["items"]) == 1
    assert formal_only["items"][0]["dry_run"] is False

    # User 1 is not in confirmer_user_ids ([2]) -> run detail must expose can_confirm=False + reason
    detail = api_env.client.get(f"/v1/automations/runs/{formal_run.public_id}").json()
    assert detail["confirmations"][0]["can_confirm"] is False
    assert "确认人" in (detail["confirmations"][0]["denial_reason"] or "")

    # Manual run & transfer-owner require automation:publish
    api_env.state["permissions"].discard("automation:publish")
    assert api_env.client.post(f"/v1/automations/{auto_pub}/runs").status_code == 403
    assert api_env.client.post(f"/v1/automations/{auto_pub}/transfer-owner", json={"owner_id": 2}).status_code == 403


def test_legacy_reminder_rules_endpoint_removed():
    from app.main import app

    paths = {route.path for route in app.routes}
    assert not any("reminder-rules" in p for p in paths)
    assert any("/api/v1/automations" in p for p in paths)
