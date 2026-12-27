
"""Comprehensive unit & API tests for the unified Data Dashboards center (CRM-313)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.api import dashboards as dashboards_api
from app.constants.approval_phase import ApprovalPhase
from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct, CustomerStatus
from app.models.customer_activity import CustomerActivity
from app.models.dashboard import (
    ChartTemplate,
    Dashboard,
    DashboardShare,
    DashboardUserPin,
    DashboardWidget,
)
from app.models.deal_journey import CustomerDealJourney
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead, LeadProduct, LeadStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import (
    PaymentConfirmationStatus,
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import CATALOG_CODES, SALES, SALES_DIRECTOR, TEAM_OWNER
from app.schemas.dashboard import CURRENT_USER_SENTINEL
from app.schemas.view_preference import ViewPreferenceConfig


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:
    return "INTEGER"


class _TestEnv:
    def __init__(self, db: Session, app: FastAPI) -> None:
        self.db = db
        self.app = app
        self.client = TestClient(app)
        self.user_id = 1
        self.team_id = 10

    def as_user(self, user_id: int, team_id: int = 10) -> _TestEnv:
        self.user_id = user_id
        self.team_id = team_id
        return self


@pytest.fixture()
def env() -> _TestEnv:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    for table in (
        User.__table__,
        Team.__table__,
        UserTeam.__table__,
        Permission.__table__,
        Role.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Product.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        CustomerProduct.__table__,
        Contact.__table__,
        Lead.__table__,
        LeadProduct.__table__,
        Opportunity.__table__,
        CustomerDealJourney.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        CustomerActivity.__table__,
        Dashboard.__table__,
        DashboardWidget.__table__,
        DashboardShare.__table__,
        DashboardUserPin.__table__,
        ChartTemplate.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    session_cls = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_cls()

    # Seed users & 2 teams
    users = [
        User(id=1, email="owner@t1.test", name="张总监", status=UserStatus.ACTIVE),
        User(id=2, email="director@t1.test", name="李销售总监", status=UserStatus.ACTIVE),
        User(id=3, email="sales_a@t1.test", name="王销售A", status=UserStatus.ACTIVE),
        User(id=4, email="sales_b@t1.test", name="赵销售B", status=UserStatus.ACTIVE),
        User(id=5, email="other@t2.test", name="外团队老板", status=UserStatus.ACTIVE),
    ]
    db.add_all(users)
    db.flush()

    db.add_all(
        [
            Team(id=10, name="华东大区", code="EAST10", owner_id=1),
            Team(id=20, name="华南大区", code="SOUTH20", owner_id=5),
        ]
    )
    db.flush()

    db.add_all(
        [
            UserTeam(user_id=1, team_id=10, current_team=True),
            UserTeam(user_id=2, team_id=10, current_team=True),
            UserTeam(user_id=3, team_id=10, current_team=True),
            UserTeam(user_id=4, team_id=10, current_team=True),
            UserTeam(user_id=5, team_id=20, current_team=True),
        ]
    )

    # Permissions
    perm_by_code: dict[str, Permission] = {}
    for idx, code in enumerate(sorted(CATALOG_CODES), start=1):
        parts = code.split(":")
        p = Permission(
            id=idx,
            name=code,
            code=code,
            resource=parts[0],
            action=parts[1] if len(parts) > 1 else "view",
            scope=parts[2] if len(parts) > 2 else None,
        )
        perm_by_code[code] = p
        db.add(p)
    db.flush()

    # Roles
    r_owner = Role(id=1, team_id=10, name="团队所有者", template_key=TEAM_OWNER)
    r_director = Role(id=2, team_id=10, name="销售总监", template_key=SALES_DIRECTOR)
    r_sales = Role(id=3, team_id=10, name="一线销售", template_key=SALES)
    r_t2_owner = Role(id=4, team_id=20, name="团队所有者", template_key=TEAM_OWNER)
    db.add_all([r_owner, r_director, r_sales, r_t2_owner])
    db.flush()

    # Role permissions: owner & director get all; sales gets own for lead/customer/opp/contract/activity
    sales_codes = {
        "lead:view:own",
        "customer:view:own",
        "opportunity:view:own",
        "contract:view:own",
        "customer:follow_up:own",
    }
    for code, perm in perm_by_code.items():
        db.add(RolePermission(role_id=r_owner.id, permission_id=perm.id))
        db.add(RolePermission(role_id=r_director.id, permission_id=perm.id))
        db.add(RolePermission(role_id=r_t2_owner.id, permission_id=perm.id))
        if code in sales_codes:
            db.add(RolePermission(role_id=r_sales.id, permission_id=perm.id))

    db.add_all(
        [
            UserRole(user_id=1, role_id=r_owner.id, team_id=10),
            UserRole(user_id=2, role_id=r_director.id, team_id=10),
            UserRole(user_id=3, role_id=r_sales.id, team_id=10),
            UserRole(user_id=4, role_id=r_sales.id, team_id=10),
            UserRole(user_id=5, role_id=r_t2_owner.id, team_id=20),
        ]
    )
    p1 = Product(id=1, public_id="prd_ent", team_id=10, code="ENT", name="企业版", is_active=True, created_by="1")
    p2 = Product(id=2, public_id="prd_pro", team_id=10, code="PRO", name="专业版", is_active=True, created_by="1")
    db.add_all([p1, p2])
    db.flush()
    db.flush()

    # Seed all 9 CRM objects in team 10 (+ 1 isolated customer/opp in team 20)
    c1 = Customer(
        id=1,
        public_id="cus_001",
        team_id=10,
        account_name="=SUM(A1)科技",
        industry="软件",
        city="上海",
        status=CustomerStatus.WON.value,
        owner_id="3",
        creator_id="3",
        created_time=datetime(2026, 3, 5, 10, 0, 0),
    )
    c2 = Customer(
        id=2,
        public_id="cus_002",
        team_id=10,
        account_name="远航制造",
        industry="制造",
        city="苏州",
        status=CustomerStatus.FOLLOWING.value,
        owner_id="4",
        creator_id="4",
        created_time=datetime(2026, 3, 12, 10, 0, 0),
    )
    c_t2 = Customer(
        id=3,
        public_id="cus_t2",
        team_id=20,
        account_name="外队客户",
        industry="金融",
        city="广州",
        status=CustomerStatus.WON.value,
        owner_id="5",
        creator_id="5",
        created_time=datetime(2026, 3, 10, 10, 0, 0),
    )
    db.add_all([c1, c2, c_t2])
    db.flush()

    db.add_all(
        [
            CustomerMember(team_id=10, customer_id=1, user_id=3, access_level="MANAGE", is_active=True, created_by="1"),
            CustomerMember(team_id=10, customer_id=2, user_id=4, access_level="MANAGE", is_active=True, created_by="1"),
            CustomerProduct(team_id=10, customer_id=1, product_id=1),
            CustomerProduct(team_id=10, customer_id=1, product_id=2),
            Contact(id=1, team_id=10, customer_id=1, name="林总"),
            Contact(id=2, team_id=10, customer_id=2, name="陈总"),
        ]
    )

    l1 = Lead(
        id=1,
        public_id="led_001",
        team_id=10,
        lead_name="星河智能",
        source="官网咨询",
        city="上海",
        contact_name="周经理",
        contact_phone="13800000001",
        status=LeadStatus.FOLLOWING,
        owner_id="3",
        creator_id="3",
        created_time=datetime(2026, 3, 6, 9, 0, 0),
    )
    l2 = Lead(
        id=2,
        public_id="led_002",
        team_id=10,
        lead_name="极光数据",
        source="展会",
        city="北京",
        contact_name="吴总",
        contact_phone="13800000002",
        status=LeadStatus.NEW,
        owner_id="4",
        creator_id="4",
        created_time=datetime(2026, 3, 8, 9, 0, 0),
    )
    db.add_all([l1, l2])
    db.flush()
    db.add(LeadProduct(team_id=10, lead_id=1, product_id=1))

    o1 = Opportunity(
        id=1,
        public_id="opp_001",
        team_id=10,
        opportunity_number="OPP-2026-001",
        customer_id=1,
        opportunity_name="企业版年度采购",
        product_id=1,
        current_stage_name="方案报价",
        status=OpportunityStatus.FOLLOWING.value,
        total_amount=Decimal("200000.00"),
        user_count=50,
        unit_price=Decimal("4000.00"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 4, 30),
        owner_id="3",
        creator_id="3",
        created_time=datetime(2026, 3, 10, 10, 0, 0),
    )
    o2 = Opportunity(
        id=2,
        public_id="opp_002",
        team_id=10,
        opportunity_number="OPP-2026-002",
        customer_id=2,
        opportunity_name="专业版试点项目",
        product_id=2,
        current_stage_name="商务谈判",
        status=OpportunityStatus.WON.value,
        total_amount=Decimal("500000.00"),
        user_count=100,
        unit_price=Decimal("5000.00"),
        license_type="PERPETUAL",
        purchase_type="NEW",
        expected_closing_date=date(2026, 4, 20),
        actual_amount=Decimal("480000.00"),
        owner_id="4",
        creator_id="4",
        created_time=datetime(2026, 3, 15, 10, 0, 0),
    )
    o_t2 = Opportunity(
        id=3,
        public_id="opp_t2",
        opportunity_number="OPP-2026-T2",
        team_id=20,
        customer_id=3,
        opportunity_name="外队百万大单",
        current_stage_name="方案报价",
        status=OpportunityStatus.FOLLOWING.value,
        total_amount=Decimal("9990000.00"),
        user_count=200,
        unit_price=Decimal("49950.00"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 5, 10),
        owner_id="5",
        creator_id="5",
        created_time=datetime(2026, 3, 15, 10, 0, 0),
    )
    db.add_all([o1, o2, o_t2])
    db.flush()

    j1 = CustomerDealJourney(
        id=1,
        public_id="bdj_001",
        team_id=10,
        customer_id=1,
        primary_opportunity_id=1,
        name="企业版采购旅程",
        status="ACTIVE",
        created_time=datetime(2026, 3, 10, 10, 0, 0),
    )
    db.add(j1)
    db.flush()

    con1 = Contract(
        id=1,
        team_id=10,
        customer_id=1,
        opportunity_id=1,
        deal_journey_id=1,
        owner_id="3",
        creator_id="3",
        signing_contact_id=1,
        approval_phase=ApprovalPhase.APPROVED.value,
        contract_number="CON-2026-001",
        contract_name="企业版订阅合同",
        total_amount=Decimal("300000.00"),
        total_paid_amount=Decimal("100000.00"),
        user_count=50,
        license_type="SUBSCRIPTION",
        standard_unit_price=Decimal("6000"),
        status=ContractStatus.EFFECTIVE,
        signing_date=date(2026, 3, 18),
        created_time=datetime(2026, 3, 18, 10, 0, 0),
    )
    con2 = Contract(
        id=2,
        team_id=10,
        customer_id=2,
        opportunity_id=2,
        owner_id="4",
        creator_id="4",
        signing_contact_id=2,
        approval_phase=ApprovalPhase.APPROVED.value,
        contract_number="CON-2026-002",
        contract_name="专业版买断合同",
        total_amount=Decimal("480000.00"),
        total_paid_amount=Decimal("480000.00"),
        user_count=100,
        license_type="PERPETUAL",
        standard_unit_price=Decimal("4800"),
        status=ContractStatus.SIGNED,
        signing_date=date(2026, 3, 20),
        created_time=datetime(2026, 3, 20, 10, 0, 0),
    )
    db.add_all([con1, con2])
    db.flush()

    pp1 = PaymentPlan(
        id=1,
        team_id=10,
        contract_id=1,
        plan_number="PP-001",
        stage_name="首付款",
        planned_amount=Decimal("100000.00"),
        due_date=date(2026, 3, 25),
        status=PaymentPlanStatus.COMPLETED,
    )
    pp2 = PaymentPlan(
        id=2,
        team_id=10,
        contract_id=1,
        plan_number="PP-002",
        stage_name="尾款",
        planned_amount=Decimal("200000.00"),
        due_date=date(2026, 2, 10),
        status=PaymentPlanStatus.OVERDUE,
    )
    db.add_all([pp1, pp2])
    db.flush()

    pr1 = PaymentRecord(
        id=1,
        team_id=10,
        payment_plan_id=1,
        record_number="PR-001",
        actual_amount=Decimal("100000.00"),
        payment_date=date(2026, 3, 22),
        approval_phase=ApprovalPhase.APPROVED.value,
        confirmation_status=PaymentConfirmationStatus.CONFIRMED,
        creator_id="3",
        created_time=datetime(2026, 3, 22, 10, 0, 0),
    )
    db.add(pr1)

    inv1 = InvoiceApplication(
        id=1,
        team_id=10,
        customer_id=1,
        contract_id=1,
        opportunity_id=1,
        payment_plan_id=1,
        application_number="INV-001",
        applicant_id="3",
        invoice_amount=Decimal("100000.00"),
        invoice_type="VAT_SPECIAL",
        invoice_title_type="COMPANY",
        invoice_title_text="示例科技",
        invoice_taxpayer_id="91310000000000001X",
        status="ISSUED",
        approval_phase=ApprovalPhase.APPROVED.value,
        created_time=datetime(2026, 3, 23, 10, 0, 0),
    )
    db.add(inv1)

    act1 = CustomerActivity(
        id=1,
        team_id=10,
        customer_id=1,
        activity_kind="customer_follow_up",
        title="季度拜访复盘",
        source_content="确认续约方案",
        summary="确认续约方案",
        owner_id="3",
        creator_id="3",
        occurred_at=datetime(2026, 3, 24, 15, 0, 0),
        created_time=datetime(2026, 3, 24, 15, 0, 0),
    )
    db.add(act1)
    db.commit()

    app = FastAPI()
    app.include_router(dashboards_api.router, prefix="/api")
    test_env = _TestEnv(db, app)

    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user_team] = lambda: test_env.team_id
    app.dependency_overrides[get_current_active_user] = lambda: SimpleNamespace(
        id=test_env.user_id,
        name=f"User{test_env.user_id}",
        status=UserStatus.ACTIVE,
    )
    yield test_env
    app.dependency_overrides.clear()
    db.close()


def test_presets_seeded_readonly_protected_and_copyable(env: _TestEnv) -> None:
    res = env.as_user(1, 10).client.get("/api/v1/dashboards")
    assert res.status_code == 200
    body = res.json()
    assert body["can_manage_team_dashboards"] is True
    assert len(body["items"]) == 4
    assert [b["preset_key"] for b in body["pinned"]] == ["executive", "sales_process", "my_workspace", "finance"]

    exec_board = body["pinned"][0]
    assert exec_board["is_system_preset"] is True
    assert exec_board["effective_access"] == "view"

    # System preset is read-only protected (Q4=A)
    assert env.client.patch(f"/api/v1/dashboards/{exec_board['public_id']}", json={"name": "改名"}).status_code == 403
    assert env.client.delete(f"/api/v1/dashboards/{exec_board['public_id']}").status_code == 403
    assert (
        env.client.put(
            f"/api/v1/dashboards/{exec_board['public_id']}/shares",
            json={"team_access": "edit"},
        ).status_code
        == 403
    )

    # Copy system preset into editable board
    copied = env.client.post(
        "/api/v1/dashboards",
        json={"name": "我的管理层副本", "source_dashboard_id": exec_board["public_id"]},
    )
    assert copied.status_code == 201
    copied_body = copied.json()
    assert copied_body["is_system_preset"] is False
    assert copied_body["effective_access"] == "manage"
    assert len(copied_body["widgets"]) == exec_board["widget_count"]

    # Editable board can be renamed
    renamed = env.client.patch(f"/api/v1/dashboards/{copied_body['public_id']}", json={"name": "Q1复盘看板"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Q1复盘看板"


def test_per_user_pins_and_unpin_all_persist(env: _TestEnv) -> None:
    # User 3 visits -> gets 3 default pins
    u3_list = env.as_user(3, 10).client.get("/api/v1/dashboards").json()
    assert len(u3_list["pinned"]) == 4
    pin_ids = [b["public_id"] for b in u3_list["pinned"]]

    # Reorder pins
    reorder = env.client.put("/api/v1/dashboards/pins/order", json={"dashboard_ids": list(reversed(pin_ids))})
    assert reorder.status_code == 200
    u3_reordered = env.client.get("/api/v1/dashboards").json()
    assert [b["public_id"] for b in u3_reordered["pinned"]] == list(reversed(pin_ids))

    # Unpin ALL boards for user 3
    for pid in pin_ids:
        assert env.client.delete(f"/api/v1/dashboards/{pid}/pin").status_code == 204
    u3_empty = env.client.get("/api/v1/dashboards").json()
    assert u3_empty["pinned"] == []

    # User 4 is completely unaffected and still gets default 3 pins
    u4_list = env.as_user(4, 10).client.get("/api/v1/dashboards").json()
    assert len(u4_list["pinned"]) == 4

def test_sharing_rbac_manager_only_team_access_and_templates(env: _TestEnv) -> None:
    # Regular sales user (3) creates personal board
    board = (
        env.as_user(3, 10)
        .client.post("/api/v1/dashboards", json={"name": "销售个人板"})
        .json()
    )
    bid = board["public_id"]

    # Regular sales CANNOT set team_access (Q1=A -> 403)
    denied_team = env.client.put(f"/api/v1/dashboards/{bid}/shares", json={"team_access": "view"})
    assert denied_team.status_code == 403

    # Regular sales CANNOT share chart template to team (Q1=A -> 403)
    denied_tpl = env.client.post(
        "/api/v1/dashboards/templates",
        json={
            "name": "非法团队模板",
            "share_to_team": True,
            "config": {"object_key": "opportunity", "metric_op": "count", "chart_type": "kpi"},
        },
    )
    assert denied_tpl.status_code == 403

    # Regular sales CAN save personal template & share board point-to-point with user 4 (view)
    ok_tpl = env.client.post(
        "/api/v1/dashboards/templates",
        json={
            "name": "我的个人模板",
            "share_to_team": False,
            "config": {"object_key": "opportunity", "metric_op": "count", "chart_type": "kpi"},
        },
    )
    assert ok_tpl.status_code == 201
    assert ok_tpl.json()["scope"] == "personal"

    share_ok = env.client.put(
        f"/api/v1/dashboards/{bid}/shares",
        json={"members": [{"user_id": 4, "access_level": "view"}]},
    )
    assert share_ok.status_code == 200

    # User 4 sees the board as view-only and cannot edit
    u4_board = env.as_user(4, 10).client.get(f"/api/v1/dashboards/{bid}")
    assert u4_board.status_code == 200
    assert u4_board.json()["effective_access"] == "view"
    assert env.client.patch(f"/api/v1/dashboards/{bid}", json={"name": "越权改名"}).status_code == 403

    # Revoking user 4 by omitting them from PUT /shares removes their access (PUT replace semantics)
    revoke_ok = env.as_user(3, 10).client.put(
        f"/api/v1/dashboards/{bid}/shares",
        json={"members": []},
    )
    assert revoke_ok.status_code == 200
    assert env.as_user(4, 10).client.get(f"/api/v1/dashboards/{bid}").status_code == 404
    # Re-grant view access for subsequent checks
    assert (
        env.as_user(3, 10)
        .client.put(
            f"/api/v1/dashboards/{bid}/shares",
            json={"members": [{"user_id": 4, "access_level": "view"}]},
        )
        .status_code
        == 200
    )
    # Cross-team user (5 in team 20) cannot access team 10 board (404)
    assert env.as_user(5, 20).client.get(f"/api/v1/dashboards/{bid}").status_code == 404
    # Cannot share team 10 board to user 5 from team 20 (400)
    cross_share = env.as_user(3, 10).client.put(
        f"/api/v1/dashboards/{bid}/shares",
        json={"members": [{"user_id": 5, "access_level": "view"}]},
    )
    assert cross_share.status_code == 400

    # Sales director (2) CAN set team_access and create team templates
    dir_board = env.as_user(2, 10).client.post("/api/v1/dashboards", json={"name": "总监团队板"}).json()
    assert (
        env.client.put(
            f"/api/v1/dashboards/{dir_board['public_id']}/shares",
            json={"team_access": "view"},
        ).status_code
        == 200
    )
    dir_tpl = env.client.post(
        "/api/v1/dashboards/templates",
        json={
            "name": "团队统一签约模版",
            "share_to_team": True,
            "config": {"object_key": "contract", "metric_op": "count", "chart_type": "bar"},
        },
    )
    assert dir_tpl.status_code == 201
    assert dir_tpl.json()["scope"] == "team"


def test_shared_board_enforces_widget_rbac_and_zero_leak(env: _TestEnv) -> None:
    # Director creates a board containing 1 opportunity widget + 1 payment widget and shares to team
    board = env.as_user(2, 10).client.post("/api/v1/dashboards", json={"name": "经营混合板"}).json()
    bid = board["public_id"]
    env.client.put(f"/api/v1/dashboards/{bid}/shares", json={"team_access": "view"})

    w_opp = env.client.post(
        f"/api/v1/dashboards/{bid}/widgets",
        json={
            "title": "商机金额",
            "config": {
                "object_key": "opportunity",
                "metric_op": "sum",
                "metric_field": "total_amount",
                "chart_type": "kpi",
            },
        },
    ).json()
    w_pay = env.client.post(
        f"/api/v1/dashboards/{bid}/widgets",
        json={
            "title": "已确认回款",
            "config": {
                "object_key": "payment",
                "metric_op": "sum",
                "metric_field": "actual_amount",
                "base_rule": "confirmed_payment",
                "chart_type": "kpi",
            },
        },
    ).json()

    # Director sees team total (200k + 500k = 700k, payment = 100k; never team 20's 9.99M)
    dir_opp_q = env.client.post(
        "/api/v1/dashboards/query", json={"config": w_opp["config"], "dashboard_id": bid}
    ).json()
    assert dir_opp_q["status"] == "ok"
    assert dir_opp_q["kpi"]["value"] == 700000.0
    dir_pay_q = env.client.post(
        "/api/v1/dashboards/query", json={"config": w_pay["config"], "dashboard_id": bid}
    ).json()
    assert dir_pay_q["status"] == "ok"
    assert dir_pay_q["kpi"]["value"] == 100000.0

    # Sales A (user 3: opportunity:view:own, NO payment permission)
    sales_opp_q = (
        env.as_user(3, 10)
        .client.post("/api/v1/dashboards/query", json={"config": w_opp["config"], "dashboard_id": bid})
        .json()
    )
    assert sales_opp_q["status"] == "ok"
    assert sales_opp_q["kpi"]["value"] == 200000.0
    assert sales_opp_q["scope_clipped"] is True

    sales_pay_q = env.client.post(
        "/api/v1/dashboards/query", json={"config": w_pay["config"], "dashboard_id": bid}
    )
    assert sales_pay_q.status_code == 200
    pay_body = sales_pay_q.json()
    assert pay_body["status"] == "permission_denied"
    assert pay_body["kpi"] is None
    assert pay_body["series"] == []
    assert pay_body["total_records"] == 0

    # Drilldown & export on unauthorized payment widget MUST return 403
    assert env.client.post("/api/v1/dashboards/drilldown", json={"config": w_pay["config"]}).status_code == 403
    assert env.client.post("/api/v1/dashboards/drilldown/export", json={"config": w_pay["config"]}).status_code == 403


def test_all_nine_objects_current_user_and_or_product_filter_and_csv_escape(env: _TestEnv) -> None:
    meta = env.as_user(1, 10).client.get("/api/v1/dashboards/metadata").json()
    objs = {o["key"]: o for o in meta["objects"]}
    assert set(objs) == {
        "lead",
        "customer",
        "business_journey",
        "opportunity",
        "contract",
        "payment_plan",
        "payment",
        "invoice",
        "customer_activity",
    }
    # Q3=A product split vs filter matrix
    for tx_key in ("opportunity", "contract", "payment_plan", "payment", "invoice", "business_journey"):
        assert objs[tx_key]["supports_product_split"] is True
        assert objs[tx_key]["supports_product_filter"] is True
    for mn_key in ("customer", "lead", "customer_activity"):
        assert objs[mn_key]["supports_product_split"] is False
        assert objs[mn_key]["supports_product_filter"] is True

    # Every one of the 9 objects queries cleanly
    for obj_key in objs:
        q = env.client.post(
            "/api/v1/dashboards/query",
            json={"config": {"object_key": obj_key, "metric_op": "count", "chart_type": "kpi"}},
        )
        assert q.status_code == 200
        assert q.json()["status"] == "ok"
        assert q.json()["kpi"]["value"] >= 1

    # CURRENT_USER resolves dynamically for user 3 vs user 4
    my_opp_cfg = {
        "object_key": "opportunity",
        "metric_op": "sum",
        "metric_field": "total_amount",
        "chart_type": "kpi",
        "filters": {
            "logic": "and",
            "conditions": [{"field": "owner_id", "operator": "eq", "value": CURRENT_USER_SENTINEL}],
        },
    }
    u3_val = env.as_user(3, 10).client.post(
        "/api/v1/dashboards/query", json={"config": my_opp_cfg}
    ).json()["kpi"]["value"]
    u4_val = env.as_user(4, 10).client.post(
        "/api/v1/dashboards/query", json={"config": my_opp_cfg}
    ).json()["kpi"]["value"]
    assert u3_val == 200000.0
    assert u4_val == 500000.0

    # OR filter combines distinct owners cleanly for director
    or_cfg = {
        "object_key": "opportunity",
        "metric_op": "count",
        "chart_type": "kpi",
        "filters": {
            "logic": "or",
            "conditions": [
                {"field": "owner_id", "operator": "eq", "value": "3"},
                {"field": "owner_id", "operator": "eq", "value": "4"},
            ],
        },
    }
    or_res = env.as_user(1, 10).client.post("/api/v1/dashboards/query", json={"config": or_cfg}).json()
    assert or_res["kpi"]["value"] == 2.0

    # Product filter on M:N customer does NOT double count customer 1 even though customer 1 has 2 products
    cust_prod_q = env.client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {"object_key": "customer", "metric_op": "count", "chart_type": "kpi"},
            "global_filters": {"product_ids": ["prd_ent", "prd_pro"]},
        },
    ).json()
    assert cust_prod_q["kpi"]["value"] == 1.0

    # Product breakdown on opportunity (Q3=A)
    opp_prod_q = env.client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {
                "object_key": "opportunity",
                "metric_op": "sum",
                "metric_field": "total_amount",
                "primary_dimension": "product_id",
                "chart_type": "bar",
            }
        },
    ).json()
    pts = {p["bucket_label"]: p["value"] for p in opp_prod_q["series"][0]["points"]}
    assert pts == {"专业版": 500000.0, "企业版": 200000.0}

    # Drilldown + CSV export formula injection sanitization (=SUM(A1)科技 -> '=SUM(A1)科技)
    dd = env.client.post(
        "/api/v1/dashboards/drilldown",
        json={"config": {"object_key": "customer", "metric_op": "count", "chart_type": "kpi"}},
    )
    assert dd.status_code == 200
    assert dd.json()["total"] == 2

    csv_resp = env.client.post(
        "/api/v1/dashboards/drilldown/export",
        json={"config": {"object_key": "customer", "metric_op": "count", "chart_type": "kpi"}},
    )
    assert csv_resp.status_code == 200
    raw_bytes = csv_resp.content
    assert raw_bytes.startswith(b"\xef\xbb\xbf")
    text = raw_bytes.decode("utf-8-sig")
    assert "'=SUM(A1)科技" in text


def test_top8_other_empty_drilldown_layout_version_and_refresh_check(env: _TestEnv) -> None:
    # Seed 10 extra customers across 10 distinct industries + 1 with NULL industry
    for idx in range(10):
        env.db.add(
            Customer(
                id=100 + idx,
                public_id=f"cus_ind_{idx}",
                team_id=10,
                account_name=f"行业客户{idx}",
                industry=f"行业{idx:02d}",
                city="上海",
                status=CustomerStatus.FOLLOWING.value,
                owner_id="1",
                creator_id="1",
            )
        )
    env.db.add(
        Customer(
            id=199,
            public_id="cus_ind_null",
            team_id=10,
            account_name="未填行业客户",
            industry=None,
            city="北京",
            status=CustomerStatus.FOLLOWING.value,
            owner_id="1",
            creator_id="1",
        )
    )
    env.db.commit()

    cfg = {
        "object_key": "customer",
        "metric_op": "count",
        "primary_dimension": "industry",
        "chart_type": "horizontal_bar",
    }
    q = env.as_user(1, 10).client.post("/api/v1/dashboards/query", json={"config": cfg}).json()
    bkeys = q["bucket_keys"]
    assert "__other__" in bkeys
    assert "__empty__" in bkeys
    # Top 8 + 其他 + 未填写 = 10 buckets
    assert len(bkeys) == 10

    # Drilldown into __empty__ matches exact count 1
    dd_empty = env.client.post(
        "/api/v1/dashboards/drilldown",
        json={"config": cfg, "bucket_key": "__empty__", "bucket_label": "未填写"},
    ).json()
    assert dd_empty["total"] == 1
    assert dd_empty["items"][0]["entity_id"] == "cus_ind_null"

    # Drilldown into __other__ matches exact count of collapsed bucket
    other_pt = next(p for p in q["series"][0]["points"] if p["bucket_key"] == "__other__")
    dd_other = env.client.post(
        "/api/v1/dashboards/drilldown",
        json={"config": cfg, "bucket_key": "__other__", "bucket_label": "其他"},
    ).json()
    assert dd_other["total"] == int(other_pt["value"])

    # Layout optimistic lock & refresh-check fingerprint detection
    board = env.client.post("/api/v1/dashboards", json={"name": "布局测试板"}).json()
    bid = board["public_id"]
    w1 = env.client.post(f"/api/v1/dashboards/{bid}/widgets", json={"title": "W1", "config": cfg}).json()
    w2 = env.client.post(f"/api/v1/dashboards/{bid}/widgets", json={"title": "W2", "config": cfg}).json()
    detail = env.client.get(f"/api/v1/dashboards/{bid}").json()
    ver = detail["version"]

    # Stale version rejected with 409
    stale = env.client.put(
        f"/api/v1/dashboards/{bid}/layout",
        json={
            "version": ver - 1,
            "items": [
                {"public_id": w1["public_id"], "row_index": 0, "col_order": 0, "col_span": 6},
                {"public_id": w2["public_id"], "row_index": 0, "col_order": 1, "col_span": 6},
            ],
        },
    )
    assert stale.status_code == 409

    ok_layout = env.client.put(
        f"/api/v1/dashboards/{bid}/layout",
        json={
            "version": ver,
            "items": [
                {"public_id": w1["public_id"], "row_index": 0, "col_order": 0, "col_span": 8},
                {"public_id": w2["public_id"], "row_index": 0, "col_order": 1, "col_span": 4},
            ],
        },
    )
    assert ok_layout.status_code == 200
    assert [(w["public_id"], w["col_span"]) for w in ok_layout.json()["widgets"]] == [
        (w1["public_id"], 8),
        (w2["public_id"], 4),
    ]

    # Refresh-check detects new customer insert
    fp1 = env.client.post("/api/v1/dashboards/query", json={"config": cfg}).json()["fingerprint"]
    rc_before = env.client.post(
        f"/api/v1/dashboards/{bid}/refresh-check",
        json={"known_fingerprints": {w1["public_id"]: fp1}},
    ).json()
    assert rc_before["has_updates"] is False

    env.db.add(
        Customer(
            id=250,
            public_id="cus_refresh_new",
            team_id=10,
            account_name="新入库客户",
            industry="软件",
            city="杭州",
            status=CustomerStatus.FOLLOWING.value,
            owner_id="1",
            creator_id="1",
        )
    )
    env.db.commit()
    rc_after = env.client.post(
        f"/api/v1/dashboards/{bid}/refresh-check",
        json={"known_fingerprints": {w1["public_id"]: fp1}},
    ).json()
    assert rc_after["has_updates"] is True
    assert w1["public_id"] in rc_after["changed_widget_ids"]


def test_legacy_view_preference_chart_display_mode_normalizes_to_table() -> None:
    cfg = ViewPreferenceConfig.model_validate({"version": 1, "display_mode": "chart"})
    assert cfg.display_mode == "table"
