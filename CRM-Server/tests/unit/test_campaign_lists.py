"""Unit & API tests for CRM-320 Campaign Lists ("专题作战清单") and LEAD collaboration todos."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import campaign_lists, follow_up_tasks
from app.core.database import Base, get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.campaign_list import (
    CampaignList,
    CampaignListItem,
)
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.lead import Lead, LeadStatus
from app.models.opportunity import Opportunity
from app.models.payment import PaymentPlan, PaymentPlanStatus
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import (
    FollowUpTaskLinkedEntityType,
)
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


def _create_db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("CREATE INDEX", "CREATE UNIQUE INDEX")):
            return "SELECT 1", ()
        return statement, parameters


    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return SessionLocal()


def _seed_env(db):
    manager = User(id=101, email="mgr@example.com", password_hash="x", name="林知微", status=UserStatus.ACTIVE)
    sales_a = User(id=102, email="salesa@example.com", password_hash="x", name="陈思远", status=UserStatus.ACTIVE)
    sales_b = User(id=103, email="salesb@example.com", password_hash="x", name="周航", status=UserStatus.ACTIVE)
    no_opp_user = User(id=104, email="noopp@example.com", password_hash="x", name="沈静", status=UserStatus.ACTIVE)
    inactive_user = User(
        id=105, email="old@example.com", password_hash="x", name="离职同事", status=UserStatus.INACTIVE
    )
    outsider = User(id=201, email="out@example.com", password_hash="x", name="外团队", status=UserStatus.ACTIVE)
    db.add_all([manager, sales_a, sales_b, no_opp_user, inactive_user, outsider])
    db.flush()

    team1 = Team(id=1, name="华东团队", code="EAST", owner_id=manager.id)
    team2 = Team(id=2, name="华南团队", code="SOUTH", owner_id=outsider.id)
    db.add_all([team1, team2])
    db.flush()

    db.add_all(
        [
            UserTeam(team_id=1, user_id=101),
            UserTeam(team_id=1, user_id=102),
            UserTeam(team_id=1, user_id=103),
            UserTeam(team_id=1, user_id=104),
            UserTeam(team_id=1, user_id=105),
            UserTeam(team_id=2, user_id=201),
        ]
    )

    perm_defs = [
        ("lead:view:own", "lead", "view", "own"),
        ("lead:view:all", "lead", "view", "all"),
        ("lead:export", "lead", "export", None),
        ("customer:view:own", "customer", "view", "own"),
        ("customer:view:all", "customer", "view", "all"),
        ("customer:export", "customer", "export", None),
        ("opportunity:view:own", "opportunity", "view", "own"),
        ("opportunity:view:all", "opportunity", "view", "all"),
        ("opportunity:export", "opportunity", "export", None),
        ("contract:view:own", "contract", "view", "own"),
        ("contract:view:all", "contract", "view", "all"),
        ("payment:view:own", "payment", "view", "own"),
        ("payment:view:all", "payment", "view", "all"),
        ("view:team:manage", "view", "manage", "team"),
    ]
    perms = {}
    for idx, (code, resource, action, scope) in enumerate(perm_defs, start=1):
        p = Permission(id=idx, name=code, code=code, resource=resource, action=action, scope=scope, is_active=True)
        db.add(p)
        perms[code] = p
    db.flush()

    def _grant(role_id: int, team_id: int, user_id: int, codes: list[str]):
        role = Role(id=role_id, team_id=team_id, name=f"role_{role_id}")
        db.add(role)
        db.flush()
        db.add(UserRole(team_id=team_id, user_id=user_id, role_id=role.id))
        for c in codes:
            db.add(RolePermission(role_id=role.id, permission_id=perms[c].id))

    _grant(
        1,
        1,
        101,
        [
            "lead:view:all",
            "lead:export",
            "customer:view:all",
            "customer:export",
            "opportunity:view:all",
            "opportunity:export",
            "contract:view:all",
            "payment:view:all",
            "view:team:manage",
        ],
    )
    _grant(2, 1, 102, ["lead:view:own", "customer:view:own", "opportunity:view:own"])
    _grant(3, 1, 103, ["lead:view:own", "customer:view:own", "opportunity:view:own"])
    _grant(4, 1, 104, ["customer:view:all", "customer:export"])  # No opportunity:view:* and no lead:view:*
    _grant(5, 2, 201, ["lead:view:all", "customer:view:all", "opportunity:view:all", "view:team:manage"])

    today = business_now().date()
    c1 = Customer(
        team_id=1,
        account_name="瀚海新材料股份有限公司",
        city="苏州",
        industry="化工新材料",
        owner_id="102",
        creator_id="101",
        status=1,
        license_expiry_date=today + timedelta(days=18),
        license_is_permanent=False,
    )
    c2 = Customer(
        team_id=1,
        account_name="云杉智造科技有限公司",
        city="上海",
        industry="智能制造",
        owner_id="102",
        creator_id="101",
        status=1,
        license_expiry_date=today + timedelta(days=6),
        license_is_permanent=False,
    )
    c3 = Customer(
        team_id=1,
        account_name="鼎策精密制造有限公司",
        city="宁波",
        industry="装备制造",
        owner_id="103",
        creator_id="101",
        status=1,
        license_expiry_date=today + timedelta(days=24),
        license_is_permanent=False,
    )
    c4 = Customer(
        team_id=1,
        account_name="星辰工业自动化集团",
        city="南京",
        industry="工业软件",
        owner_id="103",
        creator_id="101",
        status=1,
        license_expiry_date=today + timedelta(days=53),
        license_is_permanent=False,
    )
    db.add_all([c1, c2, c3, c4])
    db.flush()

    # Sales A is active VIEW collaborator on c3 (owned by Sales B), NOT on c4
    db.add(
        CustomerMember(
            team_id=1,
            customer_id=c3.id,
            user_id="102",
            member_role="PRESALES",
            access_level="VIEW",
            is_active=True,
            created_by="101",
        )
    )

    o1 = Opportunity(
        team_id=1,
        opportunity_number="OPP-001",
        opportunity_name="瀚海200坐席续费",
        customer_id=c1.id,
        total_amount=Decimal("520000.00"),
        user_count=200,
        unit_price=Decimal("2600.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="RENEWAL",
        expected_closing_date=today + timedelta(days=20),
        win_probability=60,
        current_stage_name="方案报价",
        current_win_probability=60,
        owner_id="102",
        status=0,
        creator_id="101",
    )
    o2 = Opportunity(
        team_id=1,
        opportunity_number="OPP-002",
        opportunity_name="云杉续费增购",
        customer_id=c2.id,
        total_amount=Decimal("680000.00"),
        user_count=260,
        unit_price=Decimal("2600.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="RENEWAL",
        expected_closing_date=today + timedelta(days=10),
        win_probability=80,
        current_stage_name="商务谈判",
        current_win_probability=80,
        owner_id="102",
        status=0,
        creator_id="101",
    )
    o3 = Opportunity(
        team_id=1,
        opportunity_number="OPP-003",
        opportunity_name="鼎策续费",
        customer_id=c3.id,
        total_amount=Decimal("410000.00"),
        user_count=150,
        unit_price=Decimal("2733.33"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="RENEWAL",
        expected_closing_date=today + timedelta(days=25),
        win_probability=50,
        current_stage_name="需求确认",
        current_win_probability=50,
        owner_id="103",
        status=0,
        creator_id="101",
    )
    o4 = Opportunity(
        team_id=1,
        opportunity_number="OPP-004",
        opportunity_name="星辰私密大单",
        customer_id=c4.id,
        total_amount=Decimal("900000.00"),
        user_count=300,
        unit_price=Decimal("3000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=today + timedelta(days=40),
        win_probability=70,
        current_stage_name="合同审核",
        current_win_probability=70,
        owner_id="103",
        status=0,
        creator_id="101",
    )
    db.add_all([o1, o2, o3, o4])
    db.flush()

    now = business_now()
    j1 = CustomerDealJourney(
        team_id=1,
        customer_id=c1.id,
        primary_opportunity_id=o1.id,
        name="瀚海200坐席续费",
        status=DealJourneyStatus.ACTIVE,
        started_at=now - timedelta(days=20),
        last_event_at=now - timedelta(days=1),
    )
    j2 = CustomerDealJourney(
        team_id=1,
        customer_id=c2.id,
        primary_opportunity_id=o2.id,
        name="云杉续费增购",
        status=DealJourneyStatus.WON,
        started_at=now - timedelta(days=30),
        last_event_at=now - timedelta(hours=6),
    )
    j3 = CustomerDealJourney(
        team_id=1,
        customer_id=c3.id,
        primary_opportunity_id=o3.id,
        name="鼎策续费",
        status=DealJourneyStatus.ACTIVE,
        started_at=now - timedelta(days=15),
        last_event_at=now - timedelta(days=2),
    )
    j4 = CustomerDealJourney(
        team_id=1,
        customer_id=c4.id,
        primary_opportunity_id=o4.id,
        name="星辰私密大单",
        status=DealJourneyStatus.COMPLETED,
        started_at=now - timedelta(days=45),
        closed_at=now - timedelta(days=3),
        last_event_at=now - timedelta(days=3),
    )
    db.add_all([j1, j2, j3, j4])
    db.flush()
    for opp, jrn in ((o1, j1), (o2, j2), (o3, j3), (o4, j4)):
        opp.deal_journey_id = jrn.id

    ct2 = Contract(
        team_id=1,
        contract_number="CT-002",
        contract_name="云杉年度续费合同",
        customer_id=c2.id,
        opportunity_id=o2.id,
        deal_journey_id=j2.id,
        user_count=260,
        total_amount=Decimal("650000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("2500.00"),
        status=ContractStatus.SIGNED,
        signing_date=today - timedelta(days=2),
        owner_id="102",
        creator_id="101",
    )
    ct3 = Contract(
        team_id=1,
        contract_number="CT-003",
        contract_name="鼎策续费合同",
        customer_id=c3.id,
        opportunity_id=o3.id,
        deal_journey_id=j3.id,
        user_count=150,
        total_amount=Decimal("400000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("2666.67"),
        status=ContractStatus.SIGNED,
        signing_date=today - timedelta(days=5),
        owner_id="103",
        creator_id="101",
    )
    db.add_all([ct2, ct3])
    db.flush()

    pp2 = PaymentPlan(
        team_id=1,
        contract_id=ct2.id,
        deal_journey_id=j2.id,
        plan_number="PP-002-1",
        stage_name="首付款",
        planned_amount=Decimal("420000.00"),
        due_date=today + timedelta(days=15),
        status=PaymentPlanStatus.PENDING,
    )
    db.add(pp2)
    l1 = Lead(
        team_id=1,
        lead_name="峰会线索-极光算力",
        source="展会",
        city="上海",
        contact_name="李明",
        contact_phone="13800001111",
        owner_id="102",
        status=LeadStatus.NEW,
        creator_id="101",
    )
    l2 = Lead(
        team_id=1,
        lead_name="峰会线索-零点智云",
        source="展会",
        city="杭州",
        contact_name="王芳",
        contact_phone="13800002222",
        owner_id="102",
        status=LeadStatus.CONVERTED,
        creator_id="101",
    )
    l3 = Lead(
        team_id=1,
        lead_name="峰会线索-私密潜客",
        source="展会",
        city="北京",
        contact_name="赵强",
        contact_phone="13800003333",
        owner_id="103",
        status=LeadStatus.FOLLOWING,
        creator_id="101",
    )
    db.add_all([l1, l2, l3])
    db.commit()
    return SimpleNamespace(
        manager=manager,
        sales_a=sales_a,
        sales_b=sales_b,
        no_opp_user=no_opp_user,
        inactive_user=inactive_user,
        outsider=outsider,
        customers=[c1, c2, c3, c4],
        opportunities=[o1, o2, o3, o4],
        journeys=[j1, j2, j3, j4],
        leads=[l1, l2, l3],
    )


def _make_client(db, *, user_id: int, team_id: int) -> TestClient:
    app = FastAPI()
    app.include_router(campaign_lists.router, prefix="/api")
    app.include_router(follow_up_tasks.router, prefix="/api")

    user = db.query(User).filter(User.id == user_id).first()

    def _override_db():
        yield db

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_active_user] = lambda: user
    app.dependency_overrides[get_current_user_team] = lambda: team_id
    return TestClient(app)


def test_campaign_list_permission_pruning_summary_and_masking():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)
    sales_a_client = _make_client(db, user_id=env.sales_a.id, team_id=1)
    no_opp_client = _make_client(db, user_id=env.no_opp_user.id, team_id=1)
    outsider_client = _make_client(db, user_id=env.outsider.id, team_id=2)

    # Sales without view:team:manage cannot create TEAM list
    resp = sales_a_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "非法团队清单",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "template_key": "RENEWAL_BLITZ",
        },
    )
    assert resp.status_code == 403

    # Manager creates TEAM customer list with template + initial 4 customers
    create_resp = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "Q2 老客户续费攻坚",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "template_key": "RENEWAL_BLITZ",
            "initial_entity_ids": [c.public_id for c in env.customers],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    list_id = created["public_id"]
    assert created["visible_item_count"] == 4
    assert created["initial_add_result"]["added_count"] == 4
    assert len(created["columns"]) == 3

    # Batch add deduplication + mismatched type rejection
    dup_resp = mgr_client.post(
        f"/api/v1/campaign-lists/{list_id}/items/batch",
        json={"entity_ids": [env.customers[0].public_id, env.leads[0].public_id]},
    )
    assert dup_resp.status_code == 200
    dup_data = dup_resp.json()
    assert dup_data["added_count"] == 0
    assert dup_data["skipped_count"] == 1
    assert dup_data["rejected_count"] == 1

    # Manager pagination: page 1 and page 2 keep identical full-dataset summary
    p1 = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items?page=1&page_size=2").json()
    p2 = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items?page=2&page_size=2").json()
    assert len(p1["items"]) == 2
    assert len(p2["items"]) == 2
    assert p1["summary"]["total_visible_count"] == 4
    assert p1["summary"]["expiring_30d_count"] == 3  # 18d, 6d, 24d (53d excluded)
    assert p1["summary"]["open_opportunity_amount_total"] == pytest.approx(2510000.0)
    assert p2["summary"]["open_opportunity_amount_total"] == pytest.approx(2510000.0)
    assert p2["summary"]["expiring_30d_count"] == 3

    # Focus locate jumps directly to page 2 for customer 4
    focus_resp = mgr_client.get(
        f"/api/v1/campaign-lists/{list_id}/items",
        params={"page": 1, "page_size": 2, "focus_entity_id": env.customers[3].public_id},
    ).json()
    assert focus_resp["focus_found"] is True
    assert focus_resp["focus_page"] == 2
    assert focus_resp["page"] == 2
    assert any(it["entity_public_id"] == env.customers[3].public_id for it in focus_resp["items"])

    # Sales A sees ONLY 3 customers (2 owned + 1 collaborator c3), NOT c4 or its 900k amount
    sales_items = sales_a_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    sales_cust_ids = {it["entity_public_id"] for it in sales_items["items"]}
    assert sales_cust_ids == {env.customers[0].public_id, env.customers[1].public_id, env.customers[2].public_id}
    assert env.customers[3].public_id not in sales_cust_ids
    assert sales_items["summary"]["total_visible_count"] == 3
    assert sales_items["summary"]["open_opportunity_amount_total"] == pytest.approx(1610000.0)

    # User without opportunity:view:* sees all 4 customers, but open_opportunity_amount is masked
    no_opp_items = no_opp_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    assert no_opp_items["summary"]["total_visible_count"] == 4
    assert no_opp_items["summary"]["open_opportunity_amount_masked"] is True
    assert no_opp_items["summary"]["open_opportunity_amount_total"] is None
    assert all(it["entity"]["open_opportunity_amount"] is None for it in no_opp_items["items"])

    # Cross-team outsider gets 404
    assert outsider_client.get(f"/api/v1/campaign-lists/{list_id}/items").status_code == 404


def test_inline_cell_edit_backlinks_archive_restore_and_export():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)
    sales_a_client = _make_client(db, user_id=env.sales_a.id, team_id=1)
    no_opp_client = _make_client(db, user_id=env.no_opp_user.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "Q2 老客户续费攻坚",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "template_key": "RENEWAL_BLITZ",
            "initial_entity_ids": [env.customers[0].public_id, env.customers[3].public_id],
        },
    ).json()
    list_id = created["public_id"]

    mgr_items = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()["items"]
    c1_item_id = next(it["public_id"] for it in mgr_items if it["entity_public_id"] == env.customers[0].public_id)
    c4_item_id = next(it["public_id"] for it in mgr_items if it["entity_public_id"] == env.customers[3].public_id)

    # Q1=A: Sales A CAN inline-edit visible row c1, CANNOT edit invisible row c4
    r1 = sales_a_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{c1_item_id}/cells",
        json={"column_key": "progress", "value": "报价中"},
    )
    assert r1.status_code == 200
    assert r1.json()["item"]["custom_values"]["progress"] == "报价中"

    # Partial merge preserves progress while updating weekly_blocker & exec_support
    r2 = sales_a_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{c1_item_id}/cells",
        json={"column_key": "weekly_blocker", "value": "=客户要求按 200 坐席保底价再降 8%"},
    )
    assert r2.status_code == 200
    assert r2.json()["item"]["custom_values"]["progress"] == "报价中"
    assert r2.json()["item"]["custom_values"]["weekly_blocker"] == "=客户要求按 200 坐席保底价再降 8%"

    r3 = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{c1_item_id}/cells",
        json={"column_key": "exec_support", "value": "需总监介入"},
    )
    assert r3.status_code == 200

    # Sales A cannot edit c4 (hidden) and cannot archive team list
    assert (
        sales_a_client.patch(
            f"/api/v1/campaign-lists/{list_id}/items/{c4_item_id}/cells",
            json={"column_key": "progress", "value": "已锁单"},
        ).status_code
        == 403
    )
    assert sales_a_client.post(f"/api/v1/campaign-lists/{list_id}/archive").status_code == 403

    # Invalid option rejected
    assert (
        mgr_client.patch(
            f"/api/v1/campaign-lists/{list_id}/items/{c1_item_id}/cells",
            json={"column_key": "progress", "value": "不存在状态"},
        ).status_code
        == 400
    )

    # Backlinks on c1 show ACTIVE list, primary status, secondary tag, and blocker text
    bl = sales_a_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "CUSTOMER", "entity_id": env.customers[0].public_id},
    ).json()
    assert len(bl["active_lists"]) == 1
    assert bl["archived_count"] == 0
    assert bl["active_lists"][0]["primary_status_label"] == "报价中"
    assert bl["active_lists"][0]["secondary_tag_label"] == "需总监介入"
    assert "200 坐席" in bl["active_lists"][0]["blocker_text"]

    # Export permission enforced (Q5=A) and formula injection neutralized + masked opp amount omitted
    assert sales_a_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={}).status_code == 403

    no_opp_export = no_opp_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={})
    assert no_opp_export.status_code == 200
    wb_no_opp = load_workbook(BytesIO(no_opp_export.content))
    ws_no_opp = wb_no_opp.active
    headers_no_opp = [cell.value for cell in ws_no_opp[1]]
    assert "在跟商机额" not in headers_no_opp
    blocker_col_idx = headers_no_opp.index("本周卡点") + 1
    assert str(ws_no_opp.cell(row=2, column=blocker_col_idx).value).startswith("'=")

    # Archive turns list read-only and removes it from detail backlinks, while export still works
    arch = mgr_client.post(f"/api/v1/campaign-lists/{list_id}/archive")
    assert arch.status_code == 200
    assert arch.json()["status"] == "ARCHIVED"

    assert (
        mgr_client.patch(
            f"/api/v1/campaign-lists/{list_id}/items/{c1_item_id}/cells",
            json={"column_key": "progress", "value": "已锁单"},
        ).status_code
        == 409
    )
    assert (
        mgr_client.post(
            f"/api/v1/campaign-lists/{list_id}/items/batch",
            json={"entity_ids": [env.customers[1].public_id]},
        ).status_code
        == 409
    )

    bl_after_archive = sales_a_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "CUSTOMER", "entity_id": env.customers[0].public_id},
    ).json()
    assert bl_after_archive["active_lists"] == []
    assert bl_after_archive["archived_count"] == 1

    # Archived list remains exportable
    arch_export = mgr_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={})
    assert arch_export.status_code == 200

    # Restore brings list back to ACTIVE and restores backlinks
    restored = mgr_client.post(f"/api/v1/campaign-lists/{list_id}/restore")
    assert restored.status_code == 200
    assert restored.json()["status"] == "ACTIVE"
    bl_restored = sales_a_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "CUSTOMER", "entity_id": env.customers[0].public_id},
    ).json()
    assert len(bl_restored["active_lists"]) == 1


def test_lead_campaign_converted_retention_orphan_cleanup_and_lead_collaboration_todo():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)
    no_lead_client = _make_client(db, user_id=env.no_opp_user.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "上海峰会回访",
            "entity_type": "LEAD",
            "scope": "TEAM",
            "template_key": "EXHIBITION_FOLLOWUP",
            "initial_entity_ids": [lead.public_id for lead in env.leads],
        },
    ).json()
    list_id = created["public_id"]

    # Converted lead l2 stays in list with is_converted=True and is counted in summary
    data = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    assert data["summary"]["total_visible_count"] == 3
    assert data["summary"]["converted_count"] == 1
    l1_item = next(it for it in data["items"] if it["entity_public_id"] == env.leads[0].public_id)

    # TEAM_MEMBER column accepts active member and rejects inactive member
    ok_member = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{l1_item['public_id']}/cells",
        json={"column_key": "assistant_member", "value": str(env.sales_a.id)},
    )
    assert ok_member.status_code == 200
    assert ok_member.json()["item"]["custom_displays"]["assistant_member"]["label"] == "陈思远"

    bad_member = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{l1_item['public_id']}/cells",
        json={"column_key": "assistant_member", "value": str(env.inactive_user.id)},
    )
    assert bad_member.status_code == 400

    # Q2=A: Create a collaboration todo linked directly to unconverted LEAD (customer_id=None)
    due_iso = (business_now() + timedelta(days=1)).replace(microsecond=0).isoformat()
    todo_resp = mgr_client.post(
        "/api/v1/follow-up-tasks",
        json={
            "title": "确认峰会线索试用账号开通",
            "due_at": due_iso,
            "assignee_id": str(env.no_opp_user.id),
            "linked_entity_type": FollowUpTaskLinkedEntityType.LEAD,
            "linked_entity_id": env.leads[0].public_id,
        },
    )
    assert todo_resp.status_code == 201
    todo_data = todo_resp.json()
    assert todo_data["customer"] is None
    assert todo_data["linked_entity"]["entity_type"] == "LEAD"
    assert todo_data["linked_entity"]["can_view"] is True
    assert todo_data["linked_entity"]["display_label"] == "峰会线索-极光算力"

    # Assignee without lead:view:* sees the task in Todo Hub with strict anti-dead-link masking
    assignee_list = no_lead_client.get("/api/v1/follow-up-tasks", params={"status": "open"}).json()
    assert assignee_list["total"] == 1
    masked_entity = assignee_list["items"][0]["linked_entity"]
    assert masked_entity["entity_type"] == "LEAD"
    assert masked_entity["can_view"] is False
    assert masked_entity["link_mode"] == "masked_todo"
    assert masked_entity["display_label"] == "线索"
    assert masked_entity["entity_id"] is None

    # Orphan cleanup (Q3=A): deleting source Lead cleans CampaignListItem automatically without error
    db.delete(env.leads[2])
    db.commit()
    after_delete = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    assert after_delete["summary"]["total_visible_count"] == 2
    list_pk = db.query(CampaignList.id).filter_by(public_id=list_id).scalar()
    assert db.query(CampaignListItem).filter(CampaignListItem.campaign_list_id == list_pk).count() == 2

    # Removing item from list does NOT delete the lead itself
    rem = mgr_client.delete(f"/api/v1/campaign-lists/{list_id}/items/{l1_item['public_id']}")
    assert rem.status_code == 204
    assert db.query(Lead).filter(Lead.public_id == env.leads[0].public_id).first() is not None


def test_personal_list_isolation_and_legacy_option_retention():
    db = _create_db_session()
    env = _seed_env(db)
    sales_a_client = _make_client(db, user_id=env.sales_a.id, team_id=1)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)

    created = sales_a_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "我的大单冲刺表",
            "entity_type": "DEAL_JOURNEY",
            "scope": "PERSONAL",
            "template_key": "BIG_DEAL_SPRINT",
            "initial_entity_ids": [env.journeys[0].public_id],
        },
    ).json()
    list_id = created["public_id"]

    # Manager cannot see Sales A's PERSONAL list
    mgr_lists = mgr_client.get("/api/v1/campaign-lists").json()["items"]
    assert all(it["public_id"] != list_id for it in mgr_lists)
    assert mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").status_code == 403

    # Set sprint_status to 商务谈判中, then remove that option in column config -> historical value retained!
    items_resp = sales_a_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    item_id = items_resp["items"][0]["public_id"]
    sales_a_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item_id}/cells",
        json={"column_key": "sprint_status", "value": "商务谈判中"},
    )
    upd = sales_a_client.patch(
        f"/api/v1/campaign-lists/{list_id}",
        json={
            "columns": [
                {
                    "column_key": "sprint_status",
                    "name": "冲刺进度",
                    "field_type": "SINGLE_SELECT",
                    "options": [
                        {"value": "已锁单", "label": "已锁单", "tone": "success"},
                    ],
                }
            ]
        },
    )
    assert upd.status_code == 200
    reloaded = sales_a_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    disp = reloaded["items"][0]["custom_displays"]["sprint_status"]
    assert disp["label"] == "商务谈判中"
    assert disp["is_legacy_option"] is True


def test_column_key_no_reuse_after_delete_and_type_change_allocates_fresh_key():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "中文专属列测试",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "columns": [{"name": "旧卡点", "field_type": "SHORT_TEXT"}],
            "initial_entity_ids": [env.customers[0].public_id],
        },
    ).json()
    list_id = created["public_id"]
    old_key = created["columns"][0]["column_key"]
    item_id = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()["items"][0]["public_id"]

    # Populate value in old column
    r_set = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item_id}/cells",
        json={"column_key": old_key, "value": "历史文本值"},
    )
    assert r_set.status_code == 200

    # Replace column with a brand-new Chinese column -> must NOT reuse old_key or inherit stale value
    r_replace = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}",
        json={"columns": [{"name": "新备注列", "field_type": "SHORT_TEXT"}]},
    )
    assert r_replace.status_code == 200
    new_key = r_replace.json()["columns"][0]["column_key"]
    assert new_key != old_key
    items_after_replace = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()["items"]
    assert items_after_replace[0]["custom_values"].get(new_key) is None

    # Changing field_type on an existing key must allocate a fresh key
    r_retype = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}",
        json={"columns": [{"column_key": new_key, "name": "协作成员", "field_type": "TEAM_MEMBER"}]},
    )
    assert r_retype.status_code == 200
    assert r_retype.json()["columns"][0]["column_key"] != new_key


def test_pagination_clamping_filtered_cell_patch_and_scope_downgrade_ownership():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)
    # Grant a second manager who is NOT owner_user_id of the TEAM list
    mgr2 = User(id=106, email="mgr2@example.com", password_hash="x", name="王副总", status=UserStatus.ACTIVE)
    db.add(mgr2)
    db.flush()
    db.add(UserTeam(team_id=1, user_id=106))
    role_m2 = Role(id=99, team_id=1, name="role_mgr2")
    db.add(role_m2)
    db.flush()
    db.add(UserRole(team_id=1, user_id=106, role_id=role_m2.id))
    for code in ("customer:view:all", "view:team:manage"):
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role_m2.id, permission_id=perm.id))
    db.commit()
    mgr2_client = _make_client(db, user_id=mgr2.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "分页与筛选汇总测试",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "template_key": "RENEWAL_BLITZ",
            "initial_entity_ids": [c.public_id for c in env.customers[:3]],
        },
    ).json()
    list_id = created["public_id"]

    # Out-of-range page=9 clamps back to last valid page (page=2 for 3 items @ page_size=2)
    clamped = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items", params={"page": 9, "page_size": 2})
    assert clamped.status_code == 200
    assert clamped.json()["page"] == 2
    assert len(clamped.json()["items"]) == 1

    # Filtered cell patch computes summary matching active filter and still returns row even if it leaves filter
    all_items = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()["items"]
    item0 = all_items[0]["public_id"]
    mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item0}/cells",
        json={"column_key": "progress", "value": "报价中"},
    )
    patched = mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item0}/cells",
        json={
            "column_key": "progress",
            "value": "已锁单",
            "column_filters": {"progress": "报价中"},
        },
    )
    assert patched.status_code == 200
    assert patched.json()["item"]["custom_values"]["progress"] == "已锁单"
    assert patched.json()["summary"]["total_visible_count"] == 0

    # Non-owner manager switching TEAM -> PERSONAL takes ownership so list is not stranded
    downgrade = mgr2_client.patch(f"/api/v1/campaign-lists/{list_id}", json={"scope": "PERSONAL"})
    assert downgrade.status_code == 200
    assert downgrade.json()["scope"] == "PERSONAL"
    assert downgrade.json()["can_manage"] is True
    assert mgr2_client.get(f"/api/v1/campaign-lists/{list_id}/items").status_code == 200


def test_customer_member_only_collaborator_gets_no_dead_403_backlink_and_lead_todo_vector_guard():
    from app.models.sales_commitment import FollowUpTask
    from app.services.customer_evidence_builder import customer_evidence_builder
    from app.services.customer_vector_document_service import customer_vector_document_service

    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)

    # Create a collaborator who is CustomerMember on c0 but has NO customer:view:* permission
    collab = User(id=107, email="collab@example.com", password_hash="x", name="售前成员", status=UserStatus.ACTIVE)
    db.add(collab)
    db.flush()
    db.add(UserTeam(team_id=1, user_id=107))
    db.add(
        CustomerMember(
            team_id=1,
            customer_id=env.customers[0].id,
            user_id=str(collab.id),
            access_level="VIEW",
            is_active=True,
            created_by=str(env.manager.id),
        )
    )
    db.commit()
    collab_client = _make_client(db, user_id=collab.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "客户团队专题",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "template_key": "RENEWAL_BLITZ",
            "initial_entity_ids": [env.customers[0].public_id],
        },
    ).json()
    list_id = created["public_id"]

    # Collaborator without customer:view:* cannot view the campaign list, so backlinks must NOT emit a dead 403 pill
    assert collab_client.get(f"/api/v1/campaign-lists/{list_id}/items").status_code == 403
    backlinks = collab_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "CUSTOMER", "entity_id": env.customers[0].public_id},
    )
    assert backlinks.status_code == 200
    assert backlinks.json()["active_lists"] == []

    # LEAD collaboration todo with customer_id=None safely returns None from vector document builders
    due_iso = (business_now() + timedelta(days=1)).replace(microsecond=0).isoformat()
    todo_resp = mgr_client.post(
        "/api/v1/follow-up-tasks",
        json={
            "title": "验证无客户线索待办向量守卫",
            "due_at": due_iso,
            "assignee_id": str(env.manager.id),
            "linked_entity_type": FollowUpTaskLinkedEntityType.LEAD,
            "linked_entity_id": env.leads[0].public_id,
        },
    )
    assert todo_resp.status_code == 201
    task = db.query(FollowUpTask).filter_by(public_id=todo_resp.json()["id"]).one()
    assert task.customer_id is None
    assert customer_evidence_builder.from_follow_up_task(task) is None
    assert customer_vector_document_service.upsert_follow_up_task(db, task, commit=False) is None


def test_deal_journey_campaign_list_snapshots_summary_strict_masking_and_cross_module_export():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)
    sales_a_client = _make_client(db, user_id=env.sales_a.id, team_id=1)
    # User with customer:view:all + customer:export ONLY (no opportunity:view:*, no contract/payment view)
    no_opp_client = _make_client(db, user_id=env.no_opp_user.id, team_id=1)

    # Grant a user with opportunity:view:all + opportunity:export ONLY (no customer:export)
    opp_only_exporter = User(
        id=108, email="oppexp@example.com", password_hash="x", name="商机导出员", status=UserStatus.ACTIVE
    )
    db.add(opp_only_exporter)
    db.flush()
    db.add(UserTeam(team_id=1, user_id=108))
    role_oe = Role(id=108, team_id=1, name="role_opp_exp")
    db.add(role_oe)
    db.flush()
    db.add(UserRole(team_id=1, user_id=108, role_id=role_oe.id))
    for code in ("opportunity:view:all", "opportunity:export"):
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role_oe.id, permission_id=perm.id))
    db.commit()
    opp_only_client = _make_client(db, user_id=opp_only_exporter.id, team_id=1)

    # Legacy OPPORTUNITY entity_type is cleanly rejected
    bad_create = mgr_client.post(
        "/api/v1/campaign-lists",
        json={"name": "旧商机清单", "entity_type": "OPPORTUNITY", "scope": "TEAM"},
    )
    assert bad_create.status_code == 422

    # BIG_DEAL_SPRINT template is bound to DEAL_JOURNEY
    templates = mgr_client.get("/api/v1/campaign-lists/templates").json()
    sprint_tpl = next(t for t in templates if t["template_key"] == "BIG_DEAL_SPRINT")
    assert sprint_tpl["entity_type"] == "DEAL_JOURNEY"
    assert sprint_tpl["entity_type_label"] == "业务旅程"

    # Manager creates TEAM DEAL_JOURNEY list with all 4 journeys
    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "Q2 华东大单冲刺",
            "entity_type": "DEAL_JOURNEY",
            "scope": "TEAM",
            "template_key": "BIG_DEAL_SPRINT",
            "initial_entity_ids": [j.public_id for j in env.journeys],
        },
    )
    assert created.status_code == 201
    list_id = created.json()["public_id"]
    assert created.json()["entity_type"] == "DEAL_JOURNEY"
    assert created.json()["entity_type_label"] == "业务旅程"

    # Manager sees full financial metrics + Q3=A summary (active_journey_count, owner_count, average_progress_percent)
    p1 = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items", params={"page": 1, "page_size": 2}).json()
    p2 = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items", params={"page": 2, "page_size": 2}).json()
    assert len(p1["items"]) == 2
    assert len(p2["items"]) == 2
    assert p1["summary"] == p2["summary"]  # Full dataset summary stays invariant across pages
    summary = p1["summary"]
    assert summary["total_visible_count"] == 4
    assert summary["active_journey_count"] == 3  # j1, j2, j3 active; j4 completed
    assert summary["owner_count"] == 2  # sales_a (102) & sales_b (103)
    assert isinstance(summary["average_progress_percent"], int)
    assert summary["total_opportunity_amount"] == 520000.0 + 680000.0 + 410000.0 + 900000.0
    assert summary["contract_amount_masked"] is False
    assert summary["total_contract_amount"] == 650000.0 + 400000.0
    assert summary["payment_remaining_masked"] is False
    assert summary["total_payment_remaining_amount"] == 420000.0

    all_mgr_items = {it["entity_public_id"]: it for it in (p1["items"] + p2["items"])}
    j2_snap = all_mgr_items[env.journeys[1].public_id]["entity"]
    assert j2_snap["board_stage"] == "payment_processing"
    assert j2_snap["board_stage_label"] == "回款中"
    assert j2_snap["contract_count"] == 1
    assert j2_snap["contract_amount"] == 650000.0
    assert j2_snap["payment_plan_count"] == 1
    assert j2_snap["payment_remaining_amount"] == 420000.0
    assert j2_snap["customer_public_id"] == env.customers[1].public_id
    j1_snap = all_mgr_items[env.journeys[0].public_id]["entity"]
    assert j1_snap["contract_count"] == 0
    assert j1_snap["contract_amount"] is None
    assert j1_snap["payment_remaining_amount"] is None

    # Q2=A: Sales A is active CustomerMember on c3 (j3) and owns c1/c2 (j1/j2),
    # has NO contract:view:* and NO payment:view:* -> strict masking on rows + summary!
    sa_resp = sales_a_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    assert {it["entity_public_id"] for it in sa_resp["items"]} == {
        env.journeys[0].public_id,
        env.journeys[1].public_id,
        env.journeys[2].public_id,
    }
    assert sa_resp["campaign_list"]["can_export"] is False
    assert sa_resp["summary"]["contract_amount_masked"] is True
    assert sa_resp["summary"]["total_contract_amount"] is None
    assert sa_resp["summary"]["payment_remaining_masked"] is True
    assert sa_resp["summary"]["total_payment_remaining_amount"] is None
    for it in sa_resp["items"]:
        assert it["entity"]["contract_amount"] is None
        assert it["entity"]["contract_amount_masked"] is True
        assert it["entity"]["payment_remaining_amount"] is None
        assert it["entity"]["payment_remaining_masked"] is True

    # Export: sales_a (no export perms) -> 403
    assert sales_a_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={}).status_code == 403

    # Export: customer:export only (no contract/payment perms) -> 200, financial cols omitted, forged field rejected
    cust_exp = no_opp_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={})
    assert cust_exp.status_code == 200
    wb_cust = load_workbook(BytesIO(cust_exp.content))
    ws_cust = wb_cust.active
    assert ws_cust is not None
    headers_cust = [ws_cust.cell(row=1, column=c).value for c in range(1, ws_cust.max_column + 1)]
    assert "旅程名称" in headers_cust
    assert "当前阶段" in headers_cust
    assert "累计进度(%)" in headers_cust
    assert "商机金额" in headers_cust
    assert "合同金额" not in headers_cust
    assert "待回款金额" not in headers_cust
    assert all("id" not in str(h).lower() for h in headers_cust)
    # Forging restricted contract_amount field must be rejected (400)
    forged_exp = no_opp_client.post(
        f"/api/v1/campaign-lists/{list_id}/export",
        json={"fields": ["entity_name", "contract_amount"]},
    )
    assert forged_exp.status_code == 400

    # Export: opportunity:export only -> 200
    opp_exp = opp_only_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={})
    assert opp_exp.status_code == 200

    # Export: manager (has contract:view:all + payment:view:all) -> includes 合同金额 & 待回款金额, no public_id
    mgr_exp = mgr_client.post(f"/api/v1/campaign-lists/{list_id}/export", json={})
    assert mgr_exp.status_code == 200
    wb_mgr = load_workbook(BytesIO(mgr_exp.content))
    ws_mgr = wb_mgr.active
    assert ws_mgr is not None
    headers_mgr = [ws_mgr.cell(row=1, column=c).value for c in range(1, ws_mgr.max_column + 1)]
    assert "合同金额" in headers_mgr
    assert "待回款金额" in headers_mgr
    # Ensure no public_id appears anywhere in exported cells
    for row_idx in range(1, ws_mgr.max_row + 1):
        for col_idx in range(1, ws_mgr.max_column + 1):
            val = str(ws_mgr.cell(row=row_idx, column=col_idx).value or "")
            assert not val.startswith("djy_")
            assert not val.startswith("cml_")

    # Collaboration todo linked to DEAL_JOURNEY
    due_iso = (business_now() + timedelta(days=1)).replace(microsecond=0).isoformat()
    todo_resp = mgr_client.post(
        "/api/v1/follow-up-tasks",
        json={
            "title": "跟进云杉首付款回款确认",
            "due_at": due_iso,
            "assignee_id": str(env.sales_a.id),
            "linked_entity_type": FollowUpTaskLinkedEntityType.DEAL_JOURNEY,
            "linked_entity_id": env.journeys[1].public_id,
        },
    )
    assert todo_resp.status_code == 201
    assert todo_resp.json()["linked_entity"]["entity_type"] == "DEAL_JOURNEY"
    assert todo_resp.json()["linked_entity"]["entity_id"] == env.journeys[1].public_id


def test_pure_customer_collaborator_deal_journey_campaign_access_and_backlinks():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)

    # Pure collaborator: NO customer/opportunity/contract/payment view perms, ONLY active CustomerMember on c1
    pure_collab = User(
        id=109, email="purecollab@example.com", password_hash="x", name="交付顾问", status=UserStatus.ACTIVE
    )
    db.add(pure_collab)
    db.flush()
    db.add(UserTeam(team_id=1, user_id=109))
    db.add(
        CustomerMember(
            team_id=1,
            customer_id=env.customers[0].id,
            user_id=str(pure_collab.id),
            member_role="DELIVERY",
            access_level="VIEW",
            is_active=True,
            created_by=str(env.manager.id),
        )
    )
    db.commit()
    collab_client = _make_client(db, user_id=pure_collab.id, team_id=1)

    # Team DEAL_JOURNEY list with j1 (c1) and j2 (c2)
    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "重点大单交付盯盘",
            "entity_type": "DEAL_JOURNEY",
            "scope": "TEAM",
            "template_key": "BIG_DEAL_SPRINT",
            "initial_entity_ids": [env.journeys[0].public_id, env.journeys[1].public_id],
        },
    ).json()
    list_id = created["public_id"]

    # Collaborator sees DEAL_JOURNEY in allowed_entity_types (NOT CUSTOMER!) and sees the shared list with count=1
    col_lists = collab_client.get("/api/v1/campaign-lists").json()
    assert col_lists["allowed_entity_types"] == ["DEAL_JOURNEY"]
    assert col_lists["can_manage_team_lists"] is False
    assert len(col_lists["items"]) == 1
    assert col_lists["items"][0]["visible_item_count"] == 1

    # Collaborator can open the list, sees ONLY j1, and financial amounts are strictly masked (Q2=A)
    col_items = collab_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    assert [it["entity_public_id"] for it in col_items["items"]] == [env.journeys[0].public_id]
    assert col_items["summary"]["contract_amount_masked"] is True
    assert col_items["summary"]["payment_remaining_masked"] is True

    # Collaborator sees backlink on j1 (and 403 on non-collaborated j2)
    bl_j1 = collab_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "DEAL_JOURNEY", "entity_id": env.journeys[0].public_id},
    )
    assert bl_j1.status_code == 200
    assert len(bl_j1.json()["active_lists"]) == 1
    assert bl_j1.json()["active_lists"][0]["campaign_list_id"] == list_id

    bl_j2 = collab_client.get(
        "/api/v1/campaign-lists/entity-backlinks",
        params={"entity_type": "DEAL_JOURNEY", "entity_id": env.journeys[1].public_id},
    )
    assert bl_j2.status_code == 403

    # Collaborator can create a PERSONAL DEAL_JOURNEY list and search ONLY collaborated candidate journeys
    personal = collab_client.post(
        "/api/v1/campaign-lists",
        json={"name": "我的交付盯盘", "entity_type": "DEAL_JOURNEY", "scope": "PERSONAL"},
    )
    assert personal.status_code == 201
    personal_id = personal.json()["public_id"]
    cands = collab_client.get(f"/api/v1/campaign-lists/{personal_id}/candidate-entities").json()
    assert [it["public_id"] for it in cands["items"]] == [env.journeys[0].public_id]

    # Collaborator still cannot create TEAM list or CUSTOMER list
    assert (
        collab_client.post(
            "/api/v1/campaign-lists",
            json={"name": "越权团队", "entity_type": "DEAL_JOURNEY", "scope": "TEAM"},
        ).status_code
        == 403
    )
    assert (
        collab_client.post(
            "/api/v1/campaign-lists",
            json={"name": "越权客户", "entity_type": "CUSTOMER", "scope": "PERSONAL"},
        ).status_code
        == 403
    )


def test_migration_206_opportunity_campaign_lists_to_deal_journey_q1a_merge_and_idempotency():
    import importlib.util
    from pathlib import Path

    mig_path = (
        Path(__file__).resolve().parents[2]
        / "migrations"
        / "versions"
        / "206_campaign_list_deal_journey.py"
    )
    spec = importlib.util.spec_from_file_location("mig_206", mig_path)
    assert spec is not None and spec.loader is not None
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)

    db = _create_db_session()
    env = _seed_env(db)
    now = business_now()

    # Create extra opportunity o_dup sharing j1 with o1, plus orphan o_orphan with NO journey,
    # plus o_archived pointing to an ARCHIVED journey
    o_dup = Opportunity(
        team_id=1,
        opportunity_number="OPP-DUP",
        opportunity_name="瀚海增购子商机",
        customer_id=env.customers[0].id,
        deal_journey_id=env.journeys[0].id,
        total_amount=Decimal("100000.00"),
        user_count=50,
        unit_price=Decimal("2000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="EXPANSION",
        expected_closing_date=now.date() + timedelta(days=30),
        win_probability=50,
        owner_id="102",
        status=0,
        creator_id="101",
    )
    o_orphan = Opportunity(
        team_id=1,
        opportunity_number="OPP-ORPHAN",
        opportunity_name="无旅程历史商机",
        customer_id=env.customers[0].id,
        deal_journey_id=None,
        total_amount=Decimal("50000.00"),
        user_count=10,
        unit_price=Decimal("5000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=now.date() + timedelta(days=30),
        win_probability=20,
        owner_id="102",
        status=0,
        creator_id="101",
    )
    db.add_all([o_dup, o_orphan])
    db.flush()

    j_archived = CustomerDealJourney(
        team_id=1,
        customer_id=env.customers[0].id,
        primary_opportunity_id=None,
        name="已归档旅程",
        status=DealJourneyStatus.ARCHIVED,
    )
    db.add(j_archived)
    db.flush()
    o_arch = Opportunity(
        team_id=1,
        opportunity_number="OPP-ARCH",
        opportunity_name="归档旅程商机",
        customer_id=env.customers[0].id,
        deal_journey_id=j_archived.id,
        total_amount=Decimal("80000.00"),
        user_count=20,
        unit_price=Decimal("4000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=now.date() + timedelta(days=30),
        win_probability=20,
        owner_id="102",
        status=0,
        creator_id="101",
    )
    db.add(o_arch)
    db.flush()

    # Seed ACTIVE and ARCHIVED legacy OPPORTUNITY campaign lists
    active_list = CampaignList(
        team_id=1,
        name="老商机大单冲刺",
        entity_type="OPPORTUNITY",
        scope="TEAM",
        owner_user_id=env.manager.id,
        status="ACTIVE",
        template_key="BIG_DEAL_SPRINT",
        created_by=env.manager.id,
        updated_by=env.manager.id,
        created_time=now - timedelta(days=10),
        updated_time=now - timedelta(days=1),
    )
    archived_list = CampaignList(
        team_id=1,
        name="Q1 已归档商机清单",
        entity_type="OPPORTUNITY",
        scope="TEAM",
        owner_user_id=env.manager.id,
        status="ARCHIVED",
        archived_at=now - timedelta(days=5),
        archived_by=env.manager.id,
        created_by=env.manager.id,
        updated_by=env.manager.id,
        created_time=now - timedelta(days=30),
        updated_time=now - timedelta(days=5),
    )
    db.add_all([active_list, archived_list])
    db.flush()

    # Older item (o1) has sprint_status, weekly_blocker, exec_sponsor;
    # Newer item (o_dup, same journey j1!) updates sprint_status and leaves weekly_blocker empty
    db.add_all(
        [
            CampaignListItem(
                team_id=1,
                campaign_list_id=active_list.id,
                entity_type="OPPORTUNITY",
                entity_id=env.opportunities[0].id,
                custom_values_json={
                    "sprint_status": "商务谈判中",
                    "weekly_blocker": "法务审核补充协议",
                    "exec_sponsor": "101",
                },
                added_by=env.manager.id,
                updated_by=env.sales_a.id,
                created_time=now - timedelta(days=5),
                updated_time=now - timedelta(days=2),
            ),
            CampaignListItem(
                team_id=1,
                campaign_list_id=active_list.id,
                entity_type="OPPORTUNITY",
                entity_id=o_dup.id,
                custom_values_json={
                    "sprint_status": "已锁单",
                    "weekly_blocker": "",
                },
                added_by=env.manager.id,
                updated_by=env.manager.id,
                created_time=now - timedelta(days=3),
                updated_time=now - timedelta(hours=2),
            ),
            CampaignListItem(
                team_id=1,
                campaign_list_id=active_list.id,
                entity_type="OPPORTUNITY",
                entity_id=env.opportunities[1].id,
                custom_values_json={"sprint_status": "方案确认中"},
                added_by=env.manager.id,
                updated_by=env.manager.id,
                created_time=now - timedelta(days=4),
                updated_time=now - timedelta(days=1),
            ),
            CampaignListItem(
                team_id=1,
                campaign_list_id=active_list.id,
                entity_type="OPPORTUNITY",
                entity_id=o_orphan.id,
                custom_values_json={"sprint_status": "方案确认中"},
                added_by=env.manager.id,
                updated_by=env.manager.id,
                created_time=now - timedelta(days=4),
                updated_time=now - timedelta(days=1),
            ),
            CampaignListItem(
                team_id=1,
                campaign_list_id=active_list.id,
                entity_type="OPPORTUNITY",
                entity_id=o_arch.id,
                custom_values_json={"sprint_status": "方案确认中"},
                added_by=env.manager.id,
                updated_by=env.manager.id,
                created_time=now - timedelta(days=4),
                updated_time=now - timedelta(days=1),
            ),
            CampaignListItem(
                team_id=1,
                campaign_list_id=archived_list.id,
                entity_type="OPPORTUNITY",
                entity_id=env.opportunities[2].id,
                custom_values_json={"weekly_blocker": "历史归档卡点"},
                added_by=env.manager.id,
                updated_by=env.manager.id,
                created_time=now - timedelta(days=20),
                updated_time=now - timedelta(days=5),
            ),
        ]
    )
    db.commit()

    stats = mig.migrate_opportunity_campaign_lists_to_deal_journey(db.connection())
    db.commit()
    db.expire_all()

    assert stats["lists_updated"] == 2
    assert stats["items_migrated"] == 3  # j1 (merged), j2, j3 (archived list)
    assert stats["items_merged"] == 1
    assert stats["items_skipped"] == 2  # o_orphan + o_arch

    # Lists converted cleanly, preserving archived status
    db.refresh(active_list)
    db.refresh(archived_list)
    assert active_list.entity_type == "DEAL_JOURNEY"
    assert active_list.status == "ACTIVE"
    assert archived_list.entity_type == "DEAL_JOURNEY"
    assert archived_list.status == "ARCHIVED"
    assert archived_list.archived_at is not None

    # Q1=A merged custom values for j1: newest sprint_status wins, empty weekly_blocker & exec_sponsor backfilled
    active_items = (
        db.query(CampaignListItem)
        .filter(CampaignListItem.campaign_list_id == active_list.id)
        .all()
    )
    assert {it.entity_id for it in active_items} == {env.journeys[0].id, env.journeys[1].id}
    assert all(it.entity_type == "DEAL_JOURNEY" for it in active_items)
    j1_item = next(it for it in active_items if it.entity_id == env.journeys[0].id)
    assert j1_item.custom_values_json == {
        "sprint_status": "已锁单",
        "weekly_blocker": "法务审核补充协议",
        "exec_sponsor": "101",
    }

    # Orphan & archived-journey source opportunities were NEVER deleted
    assert db.query(Opportunity).filter(Opportunity.id == o_orphan.id).first() is not None
    assert db.query(Opportunity).filter(Opportunity.id == o_arch.id).first() is not None

    # Re-running migration is a strict no-op (idempotent)
    stats_again = mig.migrate_opportunity_campaign_lists_to_deal_journey(db.connection())
    assert stats_again == {"lists_updated": 0, "items_migrated": 0, "items_merged": 0, "items_skipped": 0}

    # Downgrade converts back cleanly via primary_opportunity_id
    down_stats = mig.downgrade_deal_journey_campaign_lists_to_opportunity(db.connection())
    db.commit()
    db.expire_all()
    assert down_stats["lists_reverted"] == 2
    assert down_stats["items_reverted"] == 3
    db.refresh(active_list)
    assert active_list.entity_type == "OPPORTUNITY"


def test_campaign_status_chips_preserve_all_options_filter_stability_and_zero_highlight_tone():
    db = _create_db_session()
    env = _seed_env(db)
    mgr_client = _make_client(db, user_id=env.manager.id, team_id=1)

    created = mgr_client.post(
        "/api/v1/campaign-lists",
        json={
            "name": "全选项状态芯片测试",
            "entity_type": "CUSTOMER",
            "scope": "TEAM",
            "columns": [
                {
                    "name": "续费状态",
                    "field_type": "SINGLE_SELECT",
                    "options": [
                        {"value": "opt1", "label": "待联系", "tone": "neutral"},
                        {"value": "opt2", "label": "已触达", "tone": "info"},
                        {"value": "opt3", "label": "有风险", "tone": "danger"},
                        {"value": "opt4", "label": "谈判中", "tone": "warning"},
                        {"value": "opt5", "label": "已锁定", "tone": "success"},
                        {"value": "opt6", "label": "暂缓", "tone": "neutral"},
                    ],
                },
                {
                    "name": "区域分层",
                    "field_type": "SINGLE_SELECT",
                    "options": [
                        {"value": "north", "label": "北区", "tone": "info"},
                        {"value": "south", "label": "南区", "tone": "success"},
                    ],
                },
            ],
            "initial_entity_ids": [c.public_id for c in env.customers],
        },
    ).json()
    list_id = created["public_id"]
    primary_key = created["columns"][0]["column_key"]
    secondary_key = created["columns"][1]["column_key"]

    initial = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    # Zero values in SINGLE_SELECT column must use neutral highlight_tone (not success/info/danger)
    col_summary = next(
        s for s in initial["summary"]["columns"] if s["column_key"] == primary_key
    )
    assert col_summary["highlight_tone"] == "neutral"

    # Populate 2 items with primary + secondary values
    item0 = initial["items"][0]["public_id"]
    item1 = initial["items"][1]["public_id"]
    mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item0}/cells",
        json={"column_key": primary_key, "value": "opt3"},
    )
    mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item0}/cells",
        json={"column_key": secondary_key, "value": "north"},
    )
    mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item1}/cells",
        json={"column_key": primary_key, "value": "opt6"},
    )
    mgr_client.patch(
        f"/api/v1/campaign-lists/{list_id}/items/{item1}/cells",
        json={"column_key": secondary_key, "value": "south"},
    )

    # All 6 configured options returned in configured order (no [:5] cutoff, 0-count preserved);
    # rows without a status are offered as a trailing "未填写" chip
    unfiltered = mgr_client.get(f"/api/v1/campaign-lists/{list_id}/items").json()
    unfilled_count = unfiltered["total"] - 2
    assert unfilled_count > 0
    chips = unfiltered["summary"]["status_chips"]
    assert [c["value"] for c in chips] == ["opt1", "opt2", "opt3", "opt4", "opt5", "opt6", "__EMPTY__"]
    assert {c["value"]: c["count"] for c in chips} == {
        "opt1": 0,
        "opt2": 0,
        "opt3": 1,
        "opt4": 0,
        "opt5": 0,
        "opt6": 1,
        "__EMPTY__": unfilled_count,
    }
    assert chips[-1]["label"] == "未填写"
    assert chips[-1]["tone"] == "neutral"

    # Clicking the "未填写" chip filters exactly the rows it counted
    by_empty = mgr_client.get(
        f"/api/v1/campaign-lists/{list_id}/items",
        params={"column_filters": json.dumps({primary_key: "__EMPTY__"})},
    ).json()
    assert by_empty["total"] == unfilled_count

    # Filtering by primary SINGLE_SELECT keeps status_chips counts stable for 1-click switching
    by_primary = mgr_client.get(
        f"/api/v1/campaign-lists/{list_id}/items",
        params={"column_filters": json.dumps({primary_key: "opt3"})},
    ).json()
    assert by_primary["total"] == 1
    assert {c["value"]: c["count"] for c in by_primary["summary"]["status_chips"]} == {
        "opt1": 0,
        "opt2": 0,
        "opt3": 1,
        "opt4": 0,
        "opt5": 0,
        "opt6": 1,
        "__EMPTY__": unfilled_count,
    }

    # Filtering by secondary column narrows status_chips to that secondary scope,
    # where every row has a status, so no "未填写" chip is offered
    by_secondary = mgr_client.get(
        f"/api/v1/campaign-lists/{list_id}/items",
        params={"column_filters": json.dumps({secondary_key: "north"})},
    ).json()
    assert by_secondary["total"] == 1
    assert {c["value"]: c["count"] for c in by_secondary["summary"]["status_chips"]} == {
        "opt1": 0,
        "opt2": 0,
        "opt3": 1,
        "opt4": 0,
        "opt5": 0,
        "opt6": 0,
    }
