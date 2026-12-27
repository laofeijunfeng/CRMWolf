"""Comprehensive backend unit & API tests for CRM-314 advanced dashboard analytics."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.api import dashboards as dashboards_api
from app.constants.approval_phase import ApprovalPhase
from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.crud.opportunity import opportunity_crud
from app.models import (
    DashboardDailySnapshot,
    DashboardSnapshotRun,
    DashboardStatusTransition,
)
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
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent, DealJourneyStatus
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus, InvoiceType
from app.models.lead import Lead, LeadProduct, LeadStatus
from app.models.operation_log import OperationLog
from app.models.opportunity import Opportunity, OpportunityStage, OpportunityStatus
from app.models.payment import (
    PaymentPlan,
    PaymentPlanStatus,
    PaymentRecord,
)
from app.models.permission import Permission
from app.models.procurement import (
    OpportunityStageSnapshot,
    ProcurementMethod,
    ProcurementStageTemplate,
)
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import CATALOG_CODES, SALES, TEAM_OWNER
from app.schemas.dashboard import DashboardWidgetConfig
from app.schemas.opportunity import OpportunityLose, OpportunityWin
from app.services.dashboard.query_engine import dashboard_query_engine
from app.services.dashboard.snapshot_service import (
    SNAPSHOT_SUPPORTED_OBJECTS,
    capture_team_object_snapshot,
    capture_team_snapshots,
    catch_up_missed_snapshots,
)
from app.services.dashboard.stage_analytics import stagnation_tone
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type: object, _compiler: object, **_kwargs: object) -> str:
    return "INTEGER"


class _AdvEnv:
    def __init__(self, db: Session, app: FastAPI) -> None:
        self.db = db
        self.app = app
        self.client = TestClient(app)
        self.user_id = 1
        self.team_id = 10

    def as_user(self, user_id: int, team_id: int = 10) -> _AdvEnv:
        self.user_id = user_id
        self.team_id = team_id
        return self


@pytest.fixture()
def adv_env() -> _AdvEnv:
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
        OpportunityStage.__table__,
        ProcurementMethod.__table__,
        ProcurementStageTemplate.__table__,
        Opportunity.__table__,
        OpportunityStageSnapshot.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        CustomerActivity.__table__,
        OperationLog.__table__,
        Dashboard.__table__,
        DashboardWidget.__table__,
        DashboardShare.__table__,
        DashboardUserPin.__table__,
        ChartTemplate.__table__,
        DashboardDailySnapshot.__table__,
        DashboardSnapshotRun.__table__,
        DashboardStatusTransition.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))

    session_cls = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_cls()

    # Users & 2 teams
    db.add_all(
        [
            User(id=1, email="owner@t1.test", name="林知微", status=UserStatus.ACTIVE),
            User(id=2, email="sales_a@t1.test", name="林晓峰", status=UserStatus.ACTIVE),
            User(id=3, email="sales_b@t1.test", name="周明轩", status=UserStatus.ACTIVE),
            User(id=4, email="other@t2.test", name="外团队负责人", status=UserStatus.ACTIVE),
        ]
    )
    db.flush()
    db.add_all(
        [
            Team(id=10, name="华东企业级销售部", code="EAST", owner_id=1),
            Team(id=20, name="华南销售部", code="SOUTH", owner_id=4),
        ]
    )
    db.flush()
    db.add_all(
        [
            UserTeam(user_id=1, team_id=10, current_team=True),
            UserTeam(user_id=2, team_id=10, current_team=True),
            UserTeam(user_id=3, team_id=10, current_team=True),
            UserTeam(user_id=4, team_id=20, current_team=True),
        ]
    )

    # Permissions & roles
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

    r_owner = Role(id=1, team_id=10, name="团队负责人", template_key=TEAM_OWNER)
    r_sales = Role(id=2, team_id=10, name="销售", template_key=SALES)
    r_other = Role(id=3, team_id=20, name="团队负责人", template_key=TEAM_OWNER)
    db.add_all([r_owner, r_sales, r_other])
    db.flush()

    for code, perm in perm_by_code.items():
        db.add(RolePermission(role_id=r_owner.id, permission_id=perm.id))
        db.add(RolePermission(role_id=r_other.id, permission_id=perm.id))
        if code.endswith(":own") or code in ("customer:view:own", "opportunity:view:own", "contract:view:own"):
            db.add(RolePermission(role_id=r_sales.id, permission_id=perm.id))
    db.add_all(
        [
            UserRole(user_id=1, role_id=r_owner.id, team_id=10),
            UserRole(user_id=2, role_id=r_sales.id, team_id=10),
            UserRole(user_id=3, role_id=r_sales.id, team_id=10),
            UserRole(user_id=4, role_id=r_other.id, team_id=20),
        ]
    )

    p_cloud = Product(
        id=101, public_id="prd_cloud", team_id=10, code="CLOUD", name="智算云", is_active=True, created_by="1"
    )
    p_ent = Product(
        id=102, public_id="prd_ent", team_id=10, code="ENT", name="企业版", is_active=True, created_by="1"
    )
    db.add_all([p_cloud, p_ent])
    c1 = Customer(
        id=201,
        public_id="cus_hy",
        team_id=10,
        account_name="华宇智算科技有限公司",
        industry="智算",
        city="上海",
        owner_id="2",
        creator_id="1",
        status=CustomerStatus.FOLLOWING.value,
    )
    c2 = Customer(
        id=202,
        public_id="cus_dc",
        team_id=10,
        account_name="鼎策精密制造有限公司",
        industry="制造",
        city="苏州",
        owner_id="3",
        creator_id="1",
        status=CustomerStatus.FOLLOWING.value,
    )
    c_other = Customer(
        id=299,
        public_id="cus_t2",
        team_id=20,
        account_name="外部客户",
        industry="制造",
        city="深圳",
        owner_id="4",
        creator_id="4",
        status=CustomerStatus.FOLLOWING.value,
    )
    db.add_all([c1, c2, c_other])

    m1 = ProcurementMethod(
        id=301, team_id=10, code="PUBLIC_BID", name="公开招标", is_active=1, sort_order=1, created_by="1"
    )
    m2 = ProcurementMethod(
        id=302, team_id=10, code="DIRECT", name="单一来源", is_active=1, sort_order=2, created_by="1"
    )
    db.add_all([m1, m2])
    db.flush()

    t1 = ProcurementStageTemplate(
        id=401,
        team_id=10,
        procurement_method_id=301,
        template_code="S1",
        stage_name="初期交流",
        win_probability=20,
        sort_order=1,
        is_default_start=1,
        created_by="1",
    )
    t2 = ProcurementStageTemplate(
        id=402,
        team_id=10,
        procurement_method_id=301,
        template_code="S2",
        stage_name="持续推进",
        win_probability=60,
        sort_order=2,
        created_by="1",
    )
    t3 = ProcurementStageTemplate(
        id=403,
        team_id=10,
        procurement_method_id=301,
        template_code="S3",
        stage_name="即将签约",
        win_probability=85,
        sort_order=3,
        created_by="1",
    )
    t_direct_1 = ProcurementStageTemplate(
        id=411,
        team_id=10,
        procurement_method_id=302,
        template_code="D1",
        stage_name="直采立项",
        win_probability=40,
        sort_order=1,
        is_default_start=1,
        created_by="1",
    )
    t_direct_2 = ProcurementStageTemplate(
        id=412,
        team_id=10,
        procurement_method_id=302,
        template_code="D2",
        stage_name="商务定稿",
        win_probability=85,
        sort_order=2,
        created_by="1",
    )
    db.add_all([t1, t2, t3, t_direct_1, t_direct_2])
    db.commit()

    app = FastAPI()
    app.include_router(dashboards_api.router, prefix="/api")
    wrapper = _AdvEnv(db, app)

    def _override_db():
        yield db

    def _override_user():
        return SimpleNamespace(id=wrapper.user_id, email="u@test", name="tester", is_active=True)

    def _override_team():
        return wrapper.team_id

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_active_user] = _override_user
    app.dependency_overrides[get_current_user_team] = _override_team

    yield wrapper
    db.close()


def _seed_stage_opp(
    db: Session,
    *,
    opp_id: int,
    team_id: int = 10,
    customer_id: int = 201,
    owner_id: str = "2",
    product_id: int = 101,
    procurement_method_id: int = 301,
    name: str = "商机",
    amount: Decimal = Decimal("1000000"),
    status: int = OpportunityStatus.FOLLOWING.value,
    win_prob: int = 20,
    created_at: datetime,
    closing_date: date | None = None,
    snaps: list[tuple[int, str, int, datetime, datetime | None]],
) -> Opportunity:
    opp = Opportunity(
        id=opp_id,
        public_id=f"opp_{opp_id}",
        team_id=team_id,
        customer_id=customer_id,
        opportunity_number=f"OPP-{opp_id}",
        opportunity_name=name,
        owner_id=owner_id,
        creator_id=owner_id,
        product_id=product_id,
        procurement_method_id=procurement_method_id,
        total_amount=amount,
        user_count=50,
        unit_price=Decimal("20000"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=(created_at + timedelta(days=45)).date(),
        actual_amount=amount if status == OpportunityStatus.WON.value else None,
        status=status,
        win_probability=win_prob,
        current_win_probability=win_prob,
        current_stage_name=snaps[-1][1] if snaps else "初期交流",
        current_stage_entered_at=snaps[-1][3] if snaps else created_at,
        actual_closing_date=closing_date,
        created_time=created_at,
        last_modified_time=snaps[-1][3] if snaps else created_at,
        approval_phase=ApprovalPhase.APPROVED.value,
    )
    db.add(opp)
    db.flush()
    last_snap_id = None
    for idx, (tpl_id, sname, wp, ent, ext) in enumerate(snaps, start=1):
        s = OpportunityStageSnapshot(
            team_id=team_id,
            opportunity_id=opp.id,
            procurement_stage_template_id=tpl_id,
            stage_name=sname,
            win_probability=wp,
            template_sort_order=idx,
            template_code=f"S{idx}",
            snapshot_version=1,
            entered_at=ent,
            exited_at=ext,
        )
        db.add(s)
        db.flush()
        last_snap_id = s.id
    if last_snap_id is not None:
        opp.current_stage_snapshot_id = last_snap_id
    db.flush()
    return opp


def test_conversion_funnel_skip_rollback_negative_terminal_and_morphology_identity(adv_env: _AdvEnv) -> None:
    now = business_now()
    t0 = now - timedelta(days=40)

    # Opp 1: Skips 持续推进 (初期交流 -> 即将签约 -> 已赢单)
    _seed_stage_opp(
        adv_env.db,
        opp_id=501,
        name="跳级赢单商机",
        status=OpportunityStatus.WON.value,
        win_prob=100,
        created_at=t0,
        closing_date=(t0 + timedelta(days=20)).date(),
        snaps=[
            (401, "初期交流", 20, t0, t0 + timedelta(days=5)),
            (403, "即将签约", 85, t0 + timedelta(days=5), t0 + timedelta(days=20)),
        ],
    )
    # Opp 2: Rollback (初期交流 -> 持续推进 -> 即将签约 -> 持续推进, still open)
    _seed_stage_opp(
        adv_env.db,
        opp_id=502,
        name="回退商机",
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=60,
        created_at=t0,
        snaps=[
            (401, "初期交流", 20, t0, t0 + timedelta(days=3)),
            (402, "持续推进", 60, t0 + timedelta(days=3), t0 + timedelta(days=10)),
            (403, "即将签约", 85, t0 + timedelta(days=10), t0 + timedelta(days=14)),
            (402, "持续推进", 60, t0 + timedelta(days=14), None),
        ],
    )
    # Opp 3: Lost directly at 初期交流
    _seed_stage_opp(
        adv_env.db,
        opp_id=503,
        name="初期输单商机",
        status=OpportunityStatus.LOST.value,
        win_prob=0,
        created_at=t0,
        snaps=[(401, "初期交流", 20, t0, t0 + timedelta(days=4))],
    )
    # Opp 4: Only 初期交流 (active)
    _seed_stage_opp(
        adv_env.db,
        opp_id=504,
        name="初期在跟商机",
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=20,
        created_at=t0,
        snaps=[(401, "初期交流", 20, t0, None)],
    )
    # Opp 5: Different procurement method (单一来源) to verify Q1=A track switch
    _seed_stage_opp(
        adv_env.db,
        opp_id=505,
        procurement_method_id=302,
        name="单一来源赢单",
        status=OpportunityStatus.WON.value,
        win_prob=100,
        created_at=t0,
        closing_date=(t0 + timedelta(days=10)).date(),
        snaps=[
            (411, "直采立项", 40, t0, t0 + timedelta(days=4)),
            (412, "商务定稿", 85, t0 + timedelta(days=4), t0 + timedelta(days=10)),
        ],
    )
    adv_env.db.commit()

    # Validate mutual-exclusion schema guard
    with pytest.raises(ValidationError):
        DashboardWidgetConfig(
            object_key="opportunity",
            analysis_mode="conversion_funnel",
            chart_type="funnel",
            stage_keys=["early_communication", "won", "lost"],
            funnel_terminal_stage="won",
        )

    # All 3 morphologies MUST return identical counts & rates on positive terminal "won"
    base_cfg = {
        "object_key": "opportunity",
        "analysis_mode": "conversion_funnel",
        "stage_field": "board_stage",
        "stage_keys": ["early_communication", "active_progress", "closing_soon"],
        "funnel_terminal_stage": "won",
    }
    res_funnel = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query", json={"config": {**base_cfg, "chart_type": "funnel"}}
    ).json()
    res_bar = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query", json={"config": {**base_cfg, "chart_type": "bar"}}
    ).json()
    res_kpi = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query", json={"config": {**base_cfg, "chart_type": "kpi", "kpi_viz": "ring"}}
    ).json()

    # Expected: all 5 in 初期交流; Opp1+Opp2+Opp5=3 in 持续推进 (skip-stage Opp1 & Opp5 counted!);
    # Opp1+Opp2+Opp5=3 in 即将签约 (rollback Opp2 counted!); Opp1+Opp5=2 in 已赢单 (40.0%)
    counts = [s["count"] for s in res_funnel["funnel_steps"]]
    assert counts == [5, 3, 3, 2]
    assert res_funnel["funnel_steps"] == res_bar["funnel_steps"] == res_kpi["funnel_steps"]
    assert res_kpi["kpi"]["display"] == "40.0%"
    assert res_kpi["kpi"]["secondary_right"] == "已赢单 2 / 5"

    # Negative terminal "lost": Opp3 lost at 初期交流 MUST NOT inflate 持续推进/即将签约!
    res_lost = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query",
        json={"config": {**base_cfg, "chart_type": "funnel", "funnel_terminal_stage": "lost"}},
    ).json()
    lost_counts = [s["count"] for s in res_lost["funnel_steps"]]
    # Opp1, Opp2, Opp5 reached 即将签约; Opp3 reached only 初期交流 + 已输单!
    assert lost_counts == [5, 3, 3, 1]

    # Q1=A procurement-specific stage track filters only method 302 (Opp 505)
    res_proc = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {
                "object_key": "opportunity",
                "analysis_mode": "conversion_funnel",
                "stage_field": "procurement_stage:302",
                "stage_keys": ["tpl:411", "tpl:412"],
                "funnel_terminal_stage": "won",
                "chart_type": "funnel",
            }
        },
    ).json()
    assert [s["count"] for s in res_proc["funnel_steps"]] == [1, 1, 1]

    # Drilldown on closing_soon returns exact 3 opportunities
    dd = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/drilldown",
        json={"config": {**base_cfg, "chart_type": "funnel"}, "bucket_key": "closing_soon", "bucket_label": "即将签约"},
    ).json()
    assert dd["total"] == 3
    assert {row["entity_id"] for row in dd["items"]} == {"opp_501", "opp_502", "opp_505"}


def test_stage_duration_stagnation_thresholds_active_toggle_snapshot_close_and_drilldown(adv_env: _AdvEnv) -> None:
    # Verify exact stagnation tone boundaries (P3 & AC #3)
    assert stagnation_tone(7.0) == "neutral"
    assert stagnation_tone(7.9) == "neutral"
    assert stagnation_tone(8.0) == "warning"
    assert stagnation_tone(15.9) == "warning"
    assert stagnation_tone(16.0) == "danger"
    assert stagnation_tone(31.0) == "danger"

    now = business_now()
    # Opp 601: 初期交流 4d (closed), 持续推进 10d (closed), 即将签约 20d (still open)
    _seed_stage_opp(
        adv_env.db,
        opp_id=601,
        name="华宇智算一期扩容项目",
        amount=Decimal("1200000"),
        win_prob=85,
        created_at=now - timedelta(days=34),
        snaps=[
            (401, "初期交流", 20, now - timedelta(days=34), now - timedelta(days=30)),
            (402, "持续推进", 60, now - timedelta(days=30), now - timedelta(days=20)),
            (403, "即将签约", 85, now - timedelta(days=20), None),
        ],
    )
    # Opp 602: 即将签约 12d (still open) + rollback earlier 4d = 16d cumulative!
    _seed_stage_opp(
        adv_env.db,
        opp_id=602,
        customer_id=202,
        owner_id="3",
        product_id=102,
        name="鼎策精密MES底座采购",
        amount=Decimal("860000"),
        win_prob=85,
        created_at=now - timedelta(days=22),
        snaps=[
            (403, "即将签约", 85, now - timedelta(days=22), now - timedelta(days=18)),
            (402, "持续推进", 60, now - timedelta(days=18), now - timedelta(days=12)),
            (403, "即将签约", 85, now - timedelta(days=12), None),
        ],
    )
    # Opp 603: Legacy WON opportunity with exited_at=None -> capped at actual_closing_date (5d, NOT 90d!)
    _seed_stage_opp(
        adv_env.db,
        opp_id=603,
        name="历史已赢单未关快照",
        status=OpportunityStatus.WON.value,
        win_prob=100,
        created_at=now - timedelta(days=90),
        closing_date=(now - timedelta(days=85)).date(),
        snaps=[(403, "即将签约", 85, now - timedelta(days=90), None)],
    )
    # Opp 604: Verify CRUD mark_as_won & mark_as_lost actually close open exited_at
    opp_to_win = _seed_stage_opp(
        adv_env.db,
        opp_id=604,
        name="新赢单关闭快照测试",
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=85,
        created_at=now - timedelta(days=5),
        snaps=[(403, "即将签约", 85, now - timedelta(days=5), None)],
    )
    opp_to_lose = _seed_stage_opp(
        adv_env.db,
        opp_id=605,
        name="新输单关闭快照测试",
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=20,
        created_at=now - timedelta(days=3),
        snaps=[(401, "初期交流", 20, now - timedelta(days=3), None)],
    )
    adv_env.db.commit()

    opportunity_crud.mark_as_won(
        adv_env.db,
        opp_to_win,
        OpportunityWin(actual_amount=500000, actual_closing_date=now.date()),
        operator_id="1",
    )
    opportunity_crud.mark_as_lost(
        adv_env.db,
        opp_to_lose,
        OpportunityLose(loss_reason="预算冻结"),
        operator_id="1",
    )
    open_after_close = (
        adv_env.db.query(OpportunityStageSnapshot)
        .filter(
            OpportunityStageSnapshot.opportunity_id.in_([604, 605]),
            OpportunityStageSnapshot.exited_at.is_(None),
        )
        .count()
    )
    assert open_after_close == 0

    # Query stage_duration with dwell_only_active=True (only currently open Opp 601 & 602 in 即将签约!)
    cfg_active = {
        "object_key": "opportunity",
        "analysis_mode": "stage_duration",
        "stage_field": "board_stage",
        "stage_keys": ["early_communication", "active_progress", "closing_soon"],
        "dwell_agg": "avg",
        "dwell_only_active": True,
        "chart_type": "horizontal_bar",
    }
    res = adv_env.as_user(1, 10).client.post("/api/v1/dashboards/query", json={"config": cfg_active}).json()
    assert res["status"] == "ok"
    # Active in closing_soon: Opp 601 (20d) and Opp 602 (12d open visit) -> avg 16.0d -> danger!
    pts = {p["bucket_key"]: p for p in res["series"][0]["points"]}
    assert pts["closing_soon"]["value"] == pytest.approx(16.0, abs=0.2)
    assert res["bucket_tones"][2] == "danger"
    assert res["header_badge"]["tone"] == "danger"
    assert "即将签约" in res["header_badge"]["label"]

    # Drilldown sorted descending with Figure 4 KPI cells and cell_tones
    dd = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/drilldown",
        json={"config": cfg_active, "bucket_key": "closing_soon", "bucket_label": "即将签约"},
    ).json()
    assert dd["title"] == "即将签约停留商机"
    assert dd["sort_label"] == "按停留天数降序"
    assert dd["header_badge"]["tone"] == "danger"
    assert [r["entity_id"] for r in dd["items"]] == ["opp_601", "opp_602"]
    assert dd["items"][0]["cell_tones"]["dwell_days"] == "danger"
    assert dd["items"][1]["cell_tones"]["dwell_days"] == "warning"
    kpi_labels = [c["label"] for c in dd["summary_cells"]]
    assert kpi_labels == ["命中商机", "预计总额", "平均停留", "≥16 天停滞"]


def test_stage_advancement_dedupes_same_month_reentry_and_compares_previous(adv_env: _AdvEnv) -> None:
    anchor = date(2026, 12, 20)
    # Opp created 6 months earlier (June), enters closing_soon TWICE in Dec (rollback & re-entry) -> MUST count once!
    _seed_stage_opp(
        adv_env.db,
        opp_id=701,
        name="老商机12月两次进即将签约",
        amount=Decimal("2000000"),
        created_at=datetime(2026, 6, 10, 10, 0, 0),
        snaps=[
            (401, "初期交流", 20, datetime(2026, 6, 10, 10, 0, 0), datetime(2026, 12, 2, 10, 0, 0)),
            (403, "即将签约", 85, datetime(2026, 12, 2, 10, 0, 0), datetime(2026, 12, 5, 10, 0, 0)),
            (402, "持续推进", 60, datetime(2026, 12, 5, 10, 0, 0), datetime(2026, 12, 12, 10, 0, 0)),
            (403, "即将签约", 85, datetime(2026, 12, 12, 10, 0, 0), None),
        ],
    )
    # Opp entering closing_soon in Nov (previous month)
    _seed_stage_opp(
        adv_env.db,
        opp_id=702,
        name="11月进即将签约",
        amount=Decimal("1000000"),
        created_at=datetime(2026, 5, 1, 9, 0, 0),
        snaps=[(403, "即将签约", 85, datetime(2026, 11, 15, 9, 0, 0), None)],
    )
    adv_env.db.commit()
    cfg = DashboardWidgetConfig(
        object_key="opportunity",
        analysis_mode="stage_advancement",
        stage_field="board_stage",
        stage_keys=["closing_soon"],
        metric_op="sum",
        metric_field="total_amount",
        time_grain="month",
        chart_type="bar",
        compare_previous=True,
        target_value=1_500_000,
    )
    from app.schemas.dashboard import DashboardGlobalFilters

    perms = frozenset(CATALOG_CODES)
    res = dashboard_query_engine.execute_query(
        adv_env.db,
        team_id=10,
        user_id=1,
        permission_codes=perms,
        config=cfg,
        global_filters=DashboardGlobalFilters(start_date=date(2026, 11, 1), end_date=date(2026, 12, 31)),
        today=anchor,
    )
    pts = {p.bucket_key: p for p in res.series[0].points}
    assert pts["2026-12"].value == 2_000_000.0  # deduplicated (NOT 4_000_000!)
    assert pts["2026-11"].value == 1_000_000.0
    assert res.target_value == 1_500_000.0


def test_historical_snapshot_immutability_no_backfill_rbac_and_split_modes(adv_env: _AdvEnv) -> None:
    anchor = date(2026, 12, 20)
    # Seed records across all 7 stateful objects + other team
    opp_a = _seed_stage_opp(
        adv_env.db,
        opp_id=801,
        owner_id="2",
        name="林晓峰商机",
        amount=Decimal("1000000"),
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=60,
        created_at=datetime(2026, 9, 1, 10, 0, 0),
        snaps=[(402, "持续推进", 60, datetime(2026, 9, 1, 10, 0, 0), None)],
    )
    _seed_stage_opp(
        adv_env.db,
        opp_id=802,
        customer_id=202,
        owner_id="3",
        name="周明轩商机",
        amount=Decimal("500000"),
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=20,
        created_at=datetime(2026, 9, 5, 10, 0, 0),
        snaps=[(401, "初期交流", 20, datetime(2026, 9, 5, 10, 0, 0), None)],
    )
    _seed_stage_opp(
        adv_env.db,
        opp_id=899,
        team_id=20,
        customer_id=299,
        owner_id="4",
        name="外团队商机",
        amount=Decimal("9000000"),
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=80,
        created_at=datetime(2026, 9, 1, 10, 0, 0),
        snaps=[(403, "即将签约", 85, datetime(2026, 9, 1, 10, 0, 0), None)],
    )
    adv_env.db.add(
        CustomerDealJourney(
            id=810,
            public_id="jr_810",
            team_id=10,
            customer_id=201,
            primary_opportunity_id=801,
            name="华宇成交旅程",
            status=DealJourneyStatus.ACTIVE,
        )
    )
    lead = Lead(
        id=820,
        public_id="ld_820",
        team_id=10,
        lead_name="新线索A",
        source="官网咨询",
        city="上海",
        contact_name="陈经理",
        contact_phone="13800001234",
        owner_id="2",
        creator_id="2",
        status=LeadStatus.NEW,
    )
    contract = Contract(
        id=830,
        team_id=10,
        customer_id=201,
        opportunity_id=801,
        contract_number="HT-830",
        contract_name="华宇一期合同",
        total_amount=Decimal("800000"),
        user_count=50,
        license_type="SUBSCRIPTION",
        standard_unit_price=Decimal("16000"),
        status=ContractStatus.DRAFT,
        owner_id="2",
        creator_id="2",
    )
    adv_env.db.add_all([lead, contract])
    adv_env.db.flush()
    plan = PaymentPlan(
        id=840,
        team_id=10,
        contract_id=830,
        plan_number="PP-840",
        stage_name="首付款",
        planned_amount=Decimal("400000"),
        due_date=date(2026, 12, 30),
        status=PaymentPlanStatus.PENDING,
    )
    inv = InvoiceApplication(
        id=850,
        team_id=10,
        customer_id=201,
        contract_id=830,
        opportunity_id=801,
        payment_plan_id=840,
        application_number="INV-850",
        invoice_amount=Decimal("400000"),
        invoice_type=InvoiceType.VAT_SPECIAL,
        status=InvoiceApplicationStatus.DRAFT,
        applicant_id="2",
        invoice_title_type="COMPANY",
        invoice_title_text="华宇智算科技有限公司",
        invoice_taxpayer_id="91310000123456789A",
    )
    adv_env.db.add(plan)
    adv_env.db.flush()
    adv_env.db.add(inv)
    adv_env.db.commit()

    # Verify status transition hooks recorded inserts & update automatically!
    lead.status = LeadStatus.FOLLOWING
    contract.status = ContractStatus.SIGNED
    adv_env.db.commit()
    lead_trans = (
        adv_env.db.query(DashboardStatusTransition)
        .filter(
            DashboardStatusTransition.team_id == 10,
            DashboardStatusTransition.object_key == "lead",
            DashboardStatusTransition.record_id == 820,
        )
        .all()
    )
    assert len(lead_trans) >= 2
    assert lead_trans[-1].from_value == str(LeadStatus.NEW.value)
    assert lead_trans[-1].to_value == str(LeadStatus.FOLLOWING.value)

    # Fresh launch: catch_up_missed_snapshots BEFORE 23:55 MUST NOT backfill yesterday!
    res_catch = catch_up_missed_snapshots(adv_env.db, now=datetime(2026, 10, 15, 10, 0, 0))
    assert res_catch["caught_up"] == 0
    assert adv_env.db.query(DashboardSnapshotRun).count() == 0

    # Capture all 7 objects on Oct 31 and Nov 30 (launch date = 2026-10-31)
    oct_summary = capture_team_snapshots(adv_env.db, team_id=10, snapshot_date=date(2026, 10, 31))
    assert set(oct_summary.keys()) == set(SNAPSHOT_SUPPORTED_OBJECTS)
    assert oct_summary["opportunity"] == 2  # only team 10, never team 20!

    # Re-capturing same date is idempotent
    oct_again = capture_team_object_snapshot(
        adv_env.db, team_id=10, object_key="opportunity", snapshot_date=date(2026, 10, 31)
    )
    assert oct_again == 2

    # Mutate live Opp A AFTER Oct 31 snapshot: increase amount to 3,000,000 and win it!
    opp_a.total_amount = Decimal("3000000")
    opp_a.status = OpportunityStatus.WON.value
    adv_env.db.commit()

    capture_team_object_snapshot(adv_env.db, team_id=10, object_key="opportunity", snapshot_date=date(2026, 11, 30))

    # Query historical snapshot from Aug..Dec (Aug & Sep are pre-launch -> MUST be null + pre_snapshot_count=2!)
    from app.schemas.dashboard import DashboardFilterCondition, DashboardFilterGroup, DashboardGlobalFilters

    cfg_snap = DashboardWidgetConfig(
        object_key="opportunity",
        analysis_mode="historical_snapshot",
        metric_op="sum",
        metric_field="total_amount",
        time_grain="month",
        chart_type="line",
        filters=DashboardFilterGroup(
            logic="and",
            conditions=[DashboardFilterCondition(field="status", operator="eq", value=0)],
        ),
    )
    all_perms = frozenset(CATALOG_CODES)
    res_all = dashboard_query_engine.execute_query(
        adv_env.db,
        team_id=10,
        user_id=1,
        permission_codes=all_perms,
        config=cfg_snap,
        global_filters=DashboardGlobalFilters(start_date=date(2026, 8, 1), end_date=anchor),
        today=anchor,
    )
    assert res_all.snapshot_start_date == "2026-10-31"
    assert res_all.pre_snapshot_count == 2  # Aug & Sep
    assert res_all.header_badge is not None
    assert res_all.header_badge.label == "10-31 起留底"
    pts = {p.bucket_key: p for p in res_all.series[0].points}
    assert pts["2026-08"].value is None and pts["2026-08"].is_pre_snapshot is True
    assert pts["2026-09"].value is None and pts["2026-09"].is_pre_snapshot is True
    # Oct locked at 1,500,000 even though Opp A was later mutated to 3,000,000 WON!
    assert pts["2026-10"].value == 1_500_000.0
    # Nov only has Opp B open (500,000) because Opp A became WON before Nov 30!
    assert pts["2026-11"].value == 500_000.0
    assert pts["2026-12"].bucket_label == "当前"
    assert pts["2026-12"].value == 500_000.0

    # RBAC `own` on historical snapshots: sales_a (user_id=2) ONLY sees Opp A (1,000,000 in Oct, 0 in Nov)!
    own_perms = frozenset({"opportunity:view:own"})
    res_own = dashboard_query_engine.execute_query(
        adv_env.db,
        team_id=10,
        user_id=2,
        permission_codes=own_perms,
        config=cfg_snap,
        global_filters=DashboardGlobalFilters(start_date=date(2026, 10, 1), end_date=anchor),
        today=anchor,
    )
    own_pts = {p.bucket_key: p for p in res_own.series[0].points}
    assert own_pts["2026-10"].value == 1_000_000.0
    assert own_pts["2026-11"].value == 0.0

    # Split mode `current_status`: Oct's 1,500,000 splits into `won` (1,000,000) + `early_communication` (500,000)
    cfg_split = cfg_snap.model_copy(update={"snapshot_split_mode": "current_status"})
    res_split = dashboard_query_engine.execute_query(
        adv_env.db,
        team_id=10,
        user_id=1,
        permission_codes=all_perms,
        config=cfg_split,
        global_filters=DashboardGlobalFilters(start_date=date(2026, 10, 1), end_date=anchor),
        today=anchor,
    )
    by_series = {s.key: {p.bucket_key: p.value for p in s.points} for s in res_split.series}
    assert by_series["won"]["2026-10"] == 1_000_000.0
    assert by_series["early_communication"]["2026-10"] == 500_000.0


def test_ever_entered_filter_and_preset_revision_sync_preserves_copied_boards(adv_env: _AdvEnv) -> None:
    now = business_now()
    # Opp 901 entered 即将签约 then became LOST
    _seed_stage_opp(
        adv_env.db,
        opp_id=901,
        name="曾即将签约但输单",
        status=OpportunityStatus.LOST.value,
        win_prob=0,
        created_at=now - timedelta(days=20),
        snaps=[
            (401, "初期交流", 20, now - timedelta(days=20), now - timedelta(days=15)),
            (403, "即将签约", 85, now - timedelta(days=15), now - timedelta(days=2)),
        ],
    )
    # Opp 902 never entered 即将签约 and became LOST
    _seed_stage_opp(
        adv_env.db,
        opp_id=902,
        name="初期即输单",
        status=OpportunityStatus.LOST.value,
        win_prob=0,
        created_at=now - timedelta(days=20),
        snaps=[(401, "初期交流", 20, now - timedelta(days=20), now - timedelta(days=10))],
    )
    adv_env.db.commit()

    res = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {
                "object_key": "opportunity",
                "analysis_mode": "current_distribution",
                "metric_op": "count",
                "chart_type": "kpi",
                "filters": {
                    "logic": "and",
                    "conditions": [
                        {"field": "status", "operator": "eq", "value": 2},
                        {"field": "board_stage", "operator": "ever_entered", "value": "closing_soon"},
                    ],
                },
            }
        },
    ).json()
    assert res["total_records"] == 1
    assert res["kpi"]["value"] == 1.0

    # Seed an old revision=1 system preset AND a user-copied custom board, then hit /dashboards
    old_exec = Dashboard(
        team_id=10,
        name="管理层总览",
        is_system_preset=True,
        preset_key="executive",
        preset_revision=1,
        team_access="view",
        owner_id=1,
    )
    user_copy = Dashboard(
        team_id=10,
        name="我的管理层副本",
        is_system_preset=False,
        preset_key=None,
        preset_revision=1,
        team_access="none",
        owner_id=1,
    )
    adv_env.db.add_all([old_exec, user_copy])
    adv_env.db.flush()
    adv_env.db.add_all(
        [
            DashboardWidget(
                team_id=10,
                dashboard_id=old_exec.id,
                title="旧版卡片",
                widget_kind="kpi",
                chart_type="kpi",
                config_json={"object_key": "opportunity", "metric_op": "count", "chart_type": "kpi"},
                created_by=1,
            ),
            DashboardWidget(
                team_id=10,
                dashboard_id=user_copy.id,
                title="用户自定义保留卡片",
                widget_kind="kpi",
                chart_type="kpi",
                config_json={"object_key": "opportunity", "metric_op": "count", "chart_type": "kpi"},
                created_by=1,
            ),
        ]
    )
    adv_env.db.commit()

    # Listing dashboards triggers ensure_team_presets -> upgrades executive to revision=2, keeps user_copy untouched!
    listing = adv_env.as_user(1, 10).client.get("/api/v1/dashboards").json()
    exec_item = next(d for d in listing["items"] if d["preset_key"] == "executive")
    exec_detail = adv_env.as_user(1, 10).client.get(f"/api/v1/dashboards/{exec_item['public_id']}").json()
    exec_titles = [w["title"] for w in exec_detail["widgets"]]
    assert "商机阶段转化漏斗" in exec_titles
    assert "各阶段平均停留天数" in exec_titles
    assert "在途商机历史存量" in exec_titles
    assert "旧版卡片" not in exec_titles

    copy_detail = adv_env.as_user(1, 10).client.get(f"/api/v1/dashboards/{user_copy.public_id}").json()
    assert [w["title"] for w in copy_detail["widgets"]] == ["用户自定义保留卡片"]


def test_review_regressions_funnel_no_terminal_malformed_snapshot_drilldown_and_prev_alignment(
    adv_env: _AdvEnv,
) -> None:
    # F2: Explicit stage_keys with funnel_terminal_stage=None must omit terminal (not silently add 已赢单)
    now = business_now()
    _seed_stage_opp(
        adv_env.db,
        opp_id=950,
        name="无终态漏斗验证商机",
        amount=Decimal("200000"),
        status=OpportunityStatus.FOLLOWING.value,
        win_prob=50,
        created_at=now - timedelta(days=5),
        snaps=[(402, "持续推进", 50, now - timedelta(days=3), None)],
    )
    adv_env.db.commit()

    res_no_term = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {
                "object_key": "opportunity",
                "analysis_mode": "conversion_funnel",
                "stage_field": "board_stage",
                "stage_keys": ["early_communication", "active_progress", "closing_soon"],
                "funnel_terminal_stage": None,
                "chart_type": "funnel",
            }
        },
    )
    assert res_no_term.status_code == 200
    steps = res_no_term.json()["funnel_steps"]
    assert [s["key"] for s in steps] == ["early_communication", "active_progress", "closing_soon"]

    # F1: Malformed bucket_key in historical_snapshot drilldown returns clean empty 200 (never 500 AssertionError)
    res_bad_drill = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/drilldown",
        json={
            "config": {
                "object_key": "opportunity",
                "analysis_mode": "historical_snapshot",
                "metric_op": "count",
                "time_grain": "month",
                "chart_type": "line",
            },
            "bucket_key": "not-a-valid-month",
            "bucket_label": "非法周期",
        },
    )
    assert res_bad_drill.status_code == 200
    bad_body = res_bad_drill.json()
    assert bad_body["total"] == 0
    assert bad_body["badge"] == "该周期无历史快照"

    # F3: compare_previous over uneven 6-month window (2026-07..2026-12) aligns 2026-01..2026-06 1-to-1
    _seed_stage_opp(
        adv_env.db,
        opp_id=951,
        name="一月推进商机",
        amount=Decimal("300000"),
        status=OpportunityStatus.WON.value,
        win_prob=100,
        created_at=datetime(2026, 1, 2, 10, 0, 0),
        closing_date=date(2026, 1, 15),
        snaps=[],
    )
    adv_env.db.commit()

    res_adv = adv_env.as_user(1, 10).client.post(
        "/api/v1/dashboards/query",
        json={
            "config": {
                "object_key": "opportunity",
                "analysis_mode": "stage_advancement",
                "stage_field": "board_stage",
                "stage_keys": ["won"],
                "metric_op": "count",
                "time_grain": "month",
                "chart_type": "bar",
                "compare_previous": True,
            },
            "global_filters": {
                "start_date": "2026-07-01",
                "end_date": "2026-12-31",
            },
        },
    )
    assert res_adv.status_code == 200
    adv_pts = res_adv.json()["series"][0]["points"]
    assert [p["bucket_key"] for p in adv_pts] == [
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
        "2026-12",
    ]
    # Index 0 (2026-07) must compare with 2026-01 (where adv_opp_jan won), NOT shifted to 2025-12!
    assert adv_pts[0]["previous_value"] == 1.0
