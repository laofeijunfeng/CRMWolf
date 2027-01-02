"""Unit tests for CRM-319 unified Todo Hub: collaboration todos, anti-dead-link masking,
deal journey chain aggregation, urgent badge deduplication, dual-track isolation, and Feishu reminders.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import follow_up_tasks
from app.constants.approval_phase import ApprovalPhase
from app.core.database import Base
from app.core.list_query.catalogs.customers import _has_overdue_followup_expression
from app.core.list_query.types import ListQueryContext
from app.crud.sales_commitment import follow_up_task_confirmation_case_crud, follow_up_task_crud
from app.models.command_execution import CommandExecution
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_vector_document import CustomerVectorDocument
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus, InvoiceType, TitleTypeEnum
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.outbound_notification_job import OutboundNotificationEventType, OutboundNotificationJob
from app.models.payment import PaymentPlan, PaymentPlanStatus
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTask,
    FollowUpTaskConfirmationCase,
    FollowUpTaskConfirmationStatus,
    FollowUpTaskEvent,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskReminderSuppressedReason,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
    SalesCommitment,
)
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.schemas.sales_commitment import (
    FollowUpTaskConfirmationCaseInternalCreate,
    FollowUpTaskInternalCreate,
)
from app.services.collaboration_todo_service import collaboration_todo_service
from app.services.feishu_notification import feishu_notification_service
from app.services.follow_up_task_query_service import follow_up_task_query_service
from app.services.outbound_notification_job_service import outbound_notification_job_service
from app.tasks.todo_overdue_reminder import todo_overdue_reminder_scheduler
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


def _seed_rbac_and_entities(db):
    sales = User(id=101, email="sales@example.com", password_hash="x", name="陈思远", status=UserStatus.ACTIVE)
    legal = User(id=102, email="legal@example.com", password_hash="x", name="沈静", status=UserStatus.ACTIVE)
    presales = User(id=103, email="presales@example.com", password_hash="x", name="周航", status=UserStatus.ACTIVE)
    director = User(id=104, email="director@example.com", password_hash="x", name="林知微", status=UserStatus.ACTIVE)
    outsider = User(id=201, email="other@example.com", password_hash="x", name="外团队同事", status=UserStatus.ACTIVE)
    db.add_all([sales, legal, presales, director, outsider])
    db.flush()

    team = Team(id=1, name="华东大客户团队", code="TEAM_EAST", owner_id=director.id)
    other_team = Team(id=2, name="华南团队", code="TEAM_SOUTH", owner_id=outsider.id)
    db.add_all([team, other_team])
    db.flush()

    db.add_all(
        [
            UserTeam(team_id=1, user_id=101),
            UserTeam(team_id=1, user_id=102),
            UserTeam(team_id=1, user_id=103),
            UserTeam(team_id=1, user_id=104),
            UserTeam(team_id=2, user_id=201),
        ]
    )

    perm_defs = [
        ("customer:view:own", "customer", "view", "own"),
        ("customer:view:all", "customer", "view", "all"),
        ("opportunity:view:own", "opportunity", "view", "own"),
        ("opportunity:view:all", "opportunity", "view", "all"),
        ("contract:view:own", "contract", "view", "own"),
        ("contract:view:all", "contract", "view", "all"),
        ("payment:view:own", "payment", "view", "own"),
        ("payment:view:all", "payment", "view", "all"),
        ("invoice:view:own", "invoice", "view", "own"),
        ("invoice:view:all", "invoice", "view", "all"),
        ("follow_up_task:view:all", "follow_up_task", "view", "all"),
        ("follow_up_task:operate:all", "follow_up_task", "operate", "all"),
        ("follow_up_task:export", "follow_up_task", "export", None),
    ]
    perms = {}
    for idx, (code, resource, action, scope) in enumerate(perm_defs, start=1):
        p = Permission(id=idx, name=code, code=code, resource=resource, action=action, scope=scope, is_active=True)
        db.add(p)
        perms[code] = p
    db.flush()

    role_sales = Role(id=1, team_id=1, name="销售")
    role_legal = Role(id=2, team_id=1, name="法务")
    role_presales = Role(id=3, team_id=1, name="售前")
    role_director = Role(id=4, team_id=1, name="销售总监")
    db.add_all([role_sales, role_legal, role_presales, role_director])
    db.flush()

    role_perm_map = {
        role_sales.id: [
            "customer:view:own",
            "opportunity:view:own",
            "contract:view:own",
            "payment:view:own",
            "invoice:view:own",
            "follow_up_task:export",
        ],
        role_legal.id: ["customer:view:all", "contract:view:all"],
        role_presales.id: ["customer:view:own", "opportunity:view:own"],  # no contract/payment/invoice view
        role_director.id: [
            "customer:view:all",
            "opportunity:view:all",
            "contract:view:all",
            "payment:view:all",
            "invoice:view:all",
            "follow_up_task:view:all",
            "follow_up_task:operate:all",
            "follow_up_task:export",
        ],
    }
    for rid, codes in role_perm_map.items():
        for code in codes:
            db.add(RolePermission(role_id=rid, permission_id=perms[code].id))

    db.add_all(
        [
            UserRole(team_id=1, user_id=101, role_id=role_sales.id),
            UserRole(team_id=1, user_id=102, role_id=role_legal.id),
            UserRole(team_id=1, user_id=103, role_id=role_presales.id),
            UserRole(team_id=1, user_id=104, role_id=role_director.id),
        ]
    )

    customer = Customer(
        id=10,
        public_id="cus_cloud_cedar",
        team_id=1,
        account_name="云杉智造科技",
        city="上海",
        status=1,
        owner_id="101",
        creator_id="101",
    )
    db.add(customer)
    db.flush()

    journey = CustomerDealJourney(
        id=20,
        public_id="djy_2026_041",
        team_id=1,
        customer_id=customer.id,
        name="云杉智造年度平台增购",
        status=DealJourneyStatus.ACTIVE,
    )
    journey_b = CustomerDealJourney(
        id=21,
        public_id="djy_2026_042",
        team_id=1,
        customer_id=customer.id,
        name="云杉智造二期扩容",
        status=DealJourneyStatus.ACTIVE,
    )
    db.add_all([journey, journey_b])
    db.flush()

    opp = Opportunity(
        id=30,
        public_id="opp_2026_001",
        team_id=1,
        opportunity_number="OPP-2026-001",
        opportunity_name="年度平台增购(300坐席)",
        customer_id=customer.id,
        deal_journey_id=journey.id,
        total_amount=Decimal("680000.00"),
        user_count=300,
        unit_price=Decimal("2266.67"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="EXPANSION",
        expected_closing_date=date(2026, 12, 31),
        owner_id="101",
        creator_id="101",
        status=OpportunityStatus.FOLLOWING.value,
    )
    db.add(opp)
    db.flush()
    journey.primary_opportunity_id = opp.id

    contract = Contract(
        id=40,
        team_id=1,
        contract_number="HT-2026-089",
        contract_name="年度采购合同",
        customer_id=customer.id,
        opportunity_id=opp.id,
        deal_journey_id=journey.id,
        user_count=300,
        total_amount=Decimal("680000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("2266.67"),
        status=ContractStatus.PENDING_REVIEW,
        approval_phase=ApprovalPhase.PENDING_REVIEW.value,
        owner_id="101",
        creator_id="101",
    )
    db.add(contract)
    db.flush()

    plan = PaymentPlan(
        id=50,
        team_id=1,
        contract_id=contract.id,
        deal_journey_id=journey.id,
        plan_number="HK-2026-118",
        stage_name="首期 40% 回款",
        planned_amount=Decimal("272000.00"),
        due_date=date(2027, 1, 10),
        status=PaymentPlanStatus.PENDING,
    )
    db.add(plan)
    db.flush()

    invoice = InvoiceApplication(
        id=60,
        team_id=1,
        application_number="FP-2026-412",
        customer_id=customer.id,
        contract_id=contract.id,
        opportunity_id=opp.id,
        payment_plan_id=plan.id,
        deal_journey_id=journey.id,
        invoice_amount=Decimal("272000.00"),
        invoice_type=InvoiceType.VAT_SPECIAL,
        status=InvoiceApplicationStatus.PENDING_REVIEW,
        approval_phase=ApprovalPhase.PENDING_REVIEW.value,
        applicant_id="101",
        invoice_title_type=TitleTypeEnum.COMPANY,
        invoice_title_text="云杉智造科技有限公司",
        invoice_taxpayer_id="91310000MA1FL0001X",
    )
    db.add(invoice)
    db.commit()

    return SimpleNamespace(
        team=team,
        sales=sales,
        legal=legal,
        presales=presales,
        director=director,
        outsider=outsider,
        customer=customer,
        journey=journey,
        journey_b=journey_b,
        opp=opp,
        contract=contract,
        plan=plan,
        invoice=invoice,
        role_legal=role_legal,
        perms=perms,
    )


@pytest.fixture
def env(monkeypatch):
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def _skip_sqlite_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    Base.metadata.create_all(
        engine,
        tables=[
            Team.__table__,
            User.__table__,
            UserTeam.__table__,
            Permission.__table__,
            Role.__table__,
            RolePermission.__table__,
            UserRole.__table__,
            CommandExecution.__table__,
            Product.__table__,
            Customer.__table__,
            CustomerMember.__table__,
            CustomerProduct.__table__,
            CustomerActivity.__table__,
            CustomerVectorDocument.__table__,
            CustomerDealJourney.__table__,
            Opportunity.__table__,
            Contract.__table__,
            PaymentPlan.__table__,
            InvoiceApplication.__table__,
            SalesCommitment.__table__,
            FollowUpTask.__table__,
            FollowUpTaskEvent.__table__,
            FollowUpTaskConfirmationCase.__table__,
            OutboundNotificationJob.__table__,
        ],
    )
    Session = sessionmaker(bind=engine)
    db = Session()
    seeded = _seed_rbac_and_entities(db)

    # Prevent background thread kicking against real DB in unit tests
    kicked = []
    monkeypatch.setattr(outbound_notification_job_service, "kick", lambda req: kicked.append(req))

    current_user_box = {"user": seeded.sales}
    app = FastAPI()
    app.include_router(follow_up_tasks.router)
    app.dependency_overrides[follow_up_tasks.get_db] = lambda: db
    app.dependency_overrides[follow_up_tasks.get_current_user_team] = lambda: 1
    app.dependency_overrides[follow_up_tasks.get_current_active_user] = lambda: current_user_box["user"]

    client = TestClient(app)

    def as_user(user):
        current_user_box["user"] = user
        return client

    try:
        yield SimpleNamespace(db=db, seeded=seeded, client=client, as_user=as_user, kicked=kicked)
    finally:
        db.close()
        engine.dispose()


def test_assignee_candidates_group_authorized_vs_masked_for_contract(env):
    resp = env.as_user(env.seeded.sales).get(
        "/v1/follow-up-tasks/assignee-candidates",
        params={"entity_type": "CONTRACT", "entity_id": str(env.seeded.contract.id)},
    )
    assert resp.status_code == 200
    data = resp.json()
    auth_ids = {item["id"] for item in data["authorized"]}
    masked_ids = {item["id"] for item in data["masked"]}

    # Sales (owner), Legal (contract:view:all), Director (contract:view:all) can view
    assert auth_ids == {"101", "102", "104"}
    # Presales has no contract:view:* -> masked; outsider from team 2 excluded completely
    assert masked_ids == {"103"}
    assert data["masked"][0]["access_tag"] == "脱敏摘要 · 不露金额"
    assert "201" not in auth_ids and "201" not in masked_ids


def test_cross_role_masking_zero_leak_and_revocation_safety(env):
    due = (business_now() + timedelta(hours=3)).isoformat()
    create_resp = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "输出私有化部署架构说明",
            "description": "周五前同步法务与采购",
            "due_at": due,
            "assignee_id": str(env.seeded.presales.id),
            "linked_entity_type": "CONTRACT",
            "linked_entity_id": env.seeded.contract.id,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    task_pub_id = created["public_id"]

    # Creator (sales) sees full contract link
    assert created["linked_entity"]["can_view"] is True
    assert created["linked_entity"]["number"] == "HT-2026-089"
    assert created["linked_entity"]["link_mode"] == "entity_drawer"

    # Enqueued 1 TODO_ASSIGNED notification for presales
    jobs = env.db.query(OutboundNotificationJob).all()
    assert len(jobs) == 1
    assert jobs[0].event_type == OutboundNotificationEventType.TODO_ASSIGNED
    assert jobs[0].recipient_user_ids == [env.seeded.presales.id]

    # Presales (no contract permission) views Todo Hub list + detail: STRICT Q1=A masking, zero 403
    list_resp = env.as_user(env.seeded.presales).get(
        "/v1/follow-up-tasks",
        params={"tab": "open", "task_kind": "collaboration"},
    )
    assert list_resp.status_code == 200
    items = list_resp.json()["items"]
    assert len(items) == 1
    linked = items[0]["linked_entity"]
    assert linked["can_view"] is False
    assert linked["link_mode"] == "masked_todo"
    assert linked["entity_type"] == "CONTRACT"
    assert linked["entity_type_label"] == "合同"
    assert linked["customer_name"] == "云杉智造科技"
    assert linked["number"] is None
    assert linked["title"] is None
    assert linked["entity_id"] is None
    assert "HT-2026-089" not in str(items[0])
    assert "680000" not in str(items[0])

    # Export row formatting also masks contract number
    export_row = follow_up_tasks._follow_up_export_row(items[0])
    assert export_row["linked_entity_label"] == "合同 · 云杉智造科技"
    assert "HT-2026-089" not in str(export_row)

    # Presales views detail directly without 403 and can complete
    detail_resp = env.as_user(env.seeded.presales).get(f"/v1/follow-up-tasks/{task_pub_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["can_operate"] is True
    assert detail_resp.json()["linked_entity"]["can_view"] is False

    # Now assign another contract todo to Legal (currently authorized), then revoke Legal's contract:view:all
    create_legal = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "核对违约金条款",
            "due_at": due,
            "assignee_id": str(env.seeded.legal.id),
            "linked_entity_type": "CONTRACT",
            "linked_entity_id": env.seeded.contract.id,
        },
    )
    assert create_legal.status_code == 201
    legal_task_id = create_legal.json()["public_id"]

    # Initially Legal can view contract
    before_revoke = env.as_user(env.seeded.legal).get(f"/v1/follow-up-tasks/{legal_task_id}").json()
    assert before_revoke["linked_entity"]["can_view"] is True
    assert before_revoke["linked_entity"]["number"] == "HT-2026-089"

    # Revoke Legal's contract:view:all permission dynamically
    env.db.query(RolePermission).filter(
        RolePermission.role_id == env.seeded.role_legal.id,
        RolePermission.permission_id == env.seeded.perms["contract:view:all"].id,
    ).delete()
    env.db.commit()

    after_revoke = env.as_user(env.seeded.legal).get(f"/v1/follow-up-tasks/{legal_task_id}").json()
    assert after_revoke["linked_entity"]["can_view"] is False
    assert after_revoke["linked_entity"]["link_mode"] == "masked_todo"
    assert after_revoke["linked_entity"]["number"] is None


def test_operation_permissions_q2a_and_no_side_effects_on_complete(env):
    due = (business_now() + timedelta(hours=5)).isoformat()
    resp = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "确认合同用印时间",
            "due_at": due,
            "assignee_id": str(env.seeded.legal.id),
            "linked_entity_type": "CONTRACT",
            "linked_entity_id": env.seeded.contract.id,
        },
    )
    assert resp.status_code == 201
    task_id = resp.json()["public_id"]

    # Assigned-by-me tab for creator (sales) includes it
    assigned_resp = env.as_user(env.seeded.sales).get("/v1/follow-up-tasks", params={"tab": "assigned_by_me"})
    assert assigned_resp.status_code == 200
    assert [i["public_id"] for i in assigned_resp.json()["items"]] == [task_id]

    # Unrelated member (presales) cannot edit or transition (403)
    patch_denied = env.as_user(env.seeded.presales).patch(
        f"/v1/follow-up-tasks/{task_id}",
        json={"title": "越权修改"},
    )
    assert patch_denied.status_code == 403

    trans_denied = env.as_user(env.seeded.presales).post(
        f"/v1/follow-up-tasks/{task_id}/transition",
        json={"action": "complete"},
    )
    assert trans_denied.status_code == 403

    # Creator (sales) can reassign to presales (Q2=A), enqueuing new TODO_ASSIGNED
    patch_ok = env.as_user(env.seeded.sales).patch(
        f"/v1/follow-up-tasks/{task_id}",
        json={"assignee_id": str(env.seeded.presales.id)},
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["owner_id"] == str(env.seeded.presales.id)
    assigned_jobs = (
        env.db.query(OutboundNotificationJob)
        .filter(OutboundNotificationJob.event_type == OutboundNotificationEventType.TODO_ASSIGNED)
        .all()
    )
    assert [j.recipient_user_ids for j in assigned_jobs] == [[env.seeded.legal.id], [env.seeded.presales.id]]

    # Director (follow_up_task:operate:all) can complete it (Q2=A)
    complete_resp = env.as_user(env.seeded.director).post(
        f"/v1/follow-up-tasks/{task_id}/transition",
        json={"action": "complete"},
    )
    assert complete_resp.status_code == 200
    assert complete_resp.json()["task"]["status"] == FollowUpTaskStatus.COMPLETED

    # Hard red-lines: completing collaboration todo MUST NOT create CustomerActivity or change Contract status
    assert env.db.query(CustomerActivity).count() == 0
    env.db.refresh(env.seeded.contract)
    assert env.seeded.contract.status == ContractStatus.PENDING_REVIEW
    assert env.seeded.contract.approval_phase == ApprovalPhase.PENDING_REVIEW.value
    # Also must NOT index collaboration todo into customer vector documents
    assert env.db.query(CustomerVectorDocument).count() == 0


def test_six_entity_bindings_and_dynamic_journey_chain_aggregation(env):
    due = (business_now() + timedelta(days=1)).isoformat()
    bindings = [
        ("CUSTOMER", env.seeded.customer.public_id, "客户待办"),
        ("OPPORTUNITY", env.seeded.opp.public_id, "商机待办"),
        ("CONTRACT", env.seeded.contract.id, "合同待办"),
        ("PAYMENT_PLAN", env.seeded.plan.id, "回款待办"),
        ("INVOICE", env.seeded.invoice.id, "发票待办"),
        ("DEAL_JOURNEY", env.seeded.journey.public_id, "旅程待办"),
    ]
    for et, eid, title in bindings:
        r = env.as_user(env.seeded.sales).post(
            "/v1/follow-up-tasks",
            json={
                "title": title,
                "due_at": due,
                "assignee_id": str(env.seeded.sales.id),
                "linked_entity_type": et,
                "linked_entity_id": eid,
            },
        )
        assert r.status_code == 201, f"Failed binding {et}: {r.text}"

    # Self-created todos do NOT enqueue TODO_ASSIGNED Feishu notifications
    assert env.db.query(OutboundNotificationJob).count() == 0

    # Journey chain returns 5 chain entities (journey + opp + contract + plan + invoice), not bare customer todo
    chain_resp = env.as_user(env.seeded.sales).get(
        "/v1/follow-up-tasks",
        params={"journey_chain_id": env.seeded.journey.public_id, "status": "open"},
    )
    assert chain_resp.status_code == 200
    titles = {item["title"] for item in chain_resp.json()["items"]}
    assert titles == {"商机待办", "合同待办", "回款待办", "发票待办", "旅程待办"}

    # Edge case 1: re-associate opportunity to journey_b -> opportunity todo moves dynamically!
    env.seeded.opp.deal_journey_id = env.seeded.journey_b.id
    env.seeded.journey.primary_opportunity_id = None
    env.seeded.journey_b.primary_opportunity_id = env.seeded.opp.id
    env.db.commit()

    chain_a_after = env.as_user(env.seeded.sales).get(
        "/v1/follow-up-tasks",
        params={"journey_chain_id": env.seeded.journey.public_id, "status": "open"},
    )
    chain_b_after = env.as_user(env.seeded.sales).get(
        "/v1/follow-up-tasks",
        params={"journey_chain_id": env.seeded.journey_b.public_id, "status": "open"},
    )
    assert "商机待办" not in {i["title"] for i in chain_a_after.json()["items"]}
    assert "商机待办" in {i["title"] for i in chain_b_after.json()["items"]}


def test_open_list_reports_full_due_buckets_for_customer_and_journey_timelines(env):
    today = business_now().replace(hour=0, minute=0, second=0, microsecond=0)
    for key, due_at, granularity in (
        ("overdue", today - timedelta(days=2), DueAtGranularity.DATETIME),
        ("today", today, DueAtGranularity.DATE),
        ("later", today + timedelta(days=5), DueAtGranularity.DATETIME),
    ):
        follow_up_task_crud.create(
            env.db,
            FollowUpTaskInternalCreate(
                team_id=1,
                customer_id=env.seeded.customer.id,
                task_kind=FollowUpTaskKind.COLLABORATION,
                linked_entity_type=FollowUpTaskLinkedEntityType.DEAL_JOURNEY,
                linked_entity_id=env.seeded.journey.id,
                owner_id="101",
                creator_id="101",
                title=f"CRM-338 {key}",
                status=FollowUpTaskStatus.OPEN,
                due_at=due_at,
                due_at_granularity=granularity,
                source_type=FollowUpTaskSourceType.MANUAL,
                source_key=f"crm338-{key}",
                task_hash=f"crm338-{key}",
            ),
        )

    def list_open(**params):
        response = env.as_user(env.seeded.sales).get(
            "/v1/follow-up-tasks", params={"status": "open", "limit": 1, **params}
        )
        assert response.status_code == 200
        return response.json()

    customer_scope = {"owner_scope": "customer", "customer_id": env.seeded.customer.public_id}
    for scope in (customer_scope, {"journey_chain_id": env.seeded.journey.public_id}):
        payload = list_open(**scope)
        assert len(payload["items"]) == 1
        assert (payload["total"], payload["overdue_count"], payload["due_today_count"]) == (3, 1, 1)

    # Lists without a pinned-todo header do not pay for the extra aggregate
    for scope in (
        {},
        {"linked_entity_type": "DEAL_JOURNEY", "linked_entity_id": env.seeded.journey.public_id},
        {**customer_scope, "status": "all"},
    ):
        payload = list_open(**scope)
        assert payload["total"] == 3
        assert (payload["overdue_count"], payload["due_today_count"]) == (None, None)


def test_urgent_summary_deduplication_and_dual_track_isolation(env):
    now = business_now()
    # 1. Follow-up task that is BOTH overdue AND has a PENDING confirmation case -> urgent_count MUST count ONCE
    t_overlap = follow_up_task_crud.create(
        env.db,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=env.seeded.customer.id,
            task_kind=FollowUpTaskKind.FOLLOW_UP,
            owner_id="101",
            creator_id="101",
            title="逾期且需确认跟进",
            status=FollowUpTaskStatus.OPEN,
            due_at=now - timedelta(hours=4),
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.CUSTOMER_ACTIVITY,
            source_key="overlap_fu",
            task_hash="hash_overlap",
        ),
    )
    follow_up_task_confirmation_case_crud.create(
        env.db,
        FollowUpTaskConfirmationCaseInternalCreate(
            team_id=1,
            task_id=t_overlap.id,
            customer_id=env.seeded.customer.id,
            owner_id="101",
            creator_id="101",
            status=FollowUpTaskConfirmationStatus.PENDING,
            suggested_action="COMPLETE",
            confirmation_hash="confirm_hash_overlap",
            question_text="系统检测到可能已完成, 是否确认?",
        ),
    )

    # 2. Collaboration todo due today (future within today) -> urgent
    today_future = now.replace(hour=23, minute=50, second=0, microsecond=0)
    if today_future <= now:
        today_future = now + timedelta(minutes=1)
    follow_up_task_crud.create(
        env.db,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=env.seeded.customer.id,
            task_kind=FollowUpTaskKind.COLLABORATION,
            linked_entity_type=FollowUpTaskLinkedEntityType.CONTRACT,
            linked_entity_id=env.seeded.contract.id,
            owner_id="101",
            creator_id="104",
            title="今日到期协作待办",
            status=FollowUpTaskStatus.OPEN,
            due_at=today_future,
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.MANUAL,
            source_key="today_collab",
            task_hash="hash_today",
        ),
    )

    # 3. Far-future collaboration todo (5 days away) -> NOT urgent!
    follow_up_task_crud.create(
        env.db,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=env.seeded.customer.id,
            task_kind=FollowUpTaskKind.COLLABORATION,
            linked_entity_type=FollowUpTaskLinkedEntityType.CONTRACT,
            linked_entity_id=env.seeded.contract.id,
            owner_id="101",
            creator_id="101",
            title="远期协作待办",
            status=FollowUpTaskStatus.OPEN,
            due_at=now + timedelta(days=5),
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.MANUAL,
            source_key="future_collab",
            task_hash="hash_future",
        ),
    )

    summary = env.as_user(env.seeded.sales).get("/v1/follow-up-tasks/urgent-summary").json()
    assert summary["open_total"] == 3
    assert summary["open_follow_up_count"] == 1
    assert summary["open_collaboration_count"] == 2
    assert summary["pending_confirmation_count"] == 1
    assert summary["overdue_count"] == 1
    assert summary["due_today_count"] == 1
    # Deduplicated: t_overlap counts ONCE + today_future counts ONCE = 2 (NOT 3!)
    assert summary["urgent_count"] == 2

    # Dual-track isolation (Q4=A): if only collaboration todo is overdue, customer's has_overdue_followup stays "否"
    t_overlap.status = FollowUpTaskStatus.COMPLETED
    follow_up_task_crud.create(
        env.db,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=env.seeded.customer.id,
            task_kind=FollowUpTaskKind.COLLABORATION,
            linked_entity_type=FollowUpTaskLinkedEntityType.CONTRACT,
            linked_entity_id=env.seeded.contract.id,
            owner_id="101",
            creator_id="101",
            title="已逾期协作待办不污染客户跟进指标",
            status=FollowUpTaskStatus.OPEN,
            due_at=now - timedelta(days=2),
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.MANUAL,
            source_key="overdue_collab_only",
            task_hash="hash_overdue_collab",
        ),
    )
    env.db.commit()

    ctx = ListQueryContext(db=env.db, team_id=1, current_user_id="101")
    flag = env.db.query(_has_overdue_followup_expression(ctx)).filter(Customer.id == env.seeded.customer.id).scalar()
    assert flag == "NO"

    # Customer arrangement endpoint also excludes collaboration todos
    arr_resp = env.as_user(env.seeded.sales).get(
        f"/v1/follow-up-tasks/customer-arrangements/{env.seeded.customer.public_id}",
    )
    assert arr_resp.status_code == 200
    # CRM-332: Customer Detail merges all open todos across single-track Todo Hub
    assert len(arr_resp.json()["items"]) == 3


@pytest.mark.asyncio
async def test_feishu_delivery_masking_and_overdue_work_hours_and_suppression(env, monkeypatch):
    # Create overdue collaboration todo on Contract assigned to presales (no contract permission)
    now_work = datetime(2026, 12, 28, 10, 30, 0)
    now_night = datetime(2026, 12, 28, 22, 15, 0)
    overdue_time = datetime(2026, 12, 28, 9, 0, 0)

    task = follow_up_task_crud.create(
        env.db,
        FollowUpTaskInternalCreate(
            team_id=1,
            customer_id=env.seeded.customer.id,
            task_kind=FollowUpTaskKind.COLLABORATION,
            linked_entity_type=FollowUpTaskLinkedEntityType.CONTRACT,
            linked_entity_id=env.seeded.contract.id,
            owner_id=str(env.seeded.presales.id),  # presales has NO contract view perm
            creator_id=str(env.seeded.sales.id),
            title="补充技术指标附件",
            status=FollowUpTaskStatus.OPEN,
            due_at=overdue_time,
            due_at_granularity=DueAtGranularity.DATETIME,
            source_type=FollowUpTaskSourceType.MANUAL,
            source_key="overdue_feishu_test",
            task_hash="hash_feishu_overdue",
        ),
    )

    # 1. Night time scan (22:15) -> skipped outside work hours (Q3=A)
    res_night = todo_overdue_reminder_scheduler.scan_once(env.db, now=now_night)
    assert res_night["skipped_outside_hours"] == 1
    assert res_night["enqueued"] == 0

    # 2. Work hour scan (10:30) -> enqueues 1 TODO_OVERDUE, sets overdue_reminded_at
    res_day = todo_overdue_reminder_scheduler.scan_once(env.db, now=now_work)
    assert res_day["enqueued"] == 1
    env.db.refresh(task)
    assert task.overdue_reminded_at == now_work

    # 3. Second scan -> idempotent, 0 enqueued
    res_day2 = todo_overdue_reminder_scheduler.scan_once(env.db, now=now_work + timedelta(minutes=10))
    assert res_day2["enqueued"] == 0

    # 4. Deliver overdue job -> captures card sent to presales, verifies masked label + deep link!
    sent_cards = []

    async def _fake_send_to_users(db, team_id, user_ids, msg_type, content):
        sent_cards.append({"user_ids": list(user_ids), "msg_type": msg_type, "content": content})
        return {"success": 1, "failed": 0, "skipped": 0}

    monkeypatch.setattr(feishu_notification_service, "send_to_users", _fake_send_to_users)
    monkeypatch.setattr(
        feishu_notification_service,
        "_absolute_frontend_url",
        lambda db, team_id, path: f"https://crm.example.com{path}",
    )

    job = (
        env.db.query(OutboundNotificationJob)
        .filter(OutboundNotificationJob.event_type == OutboundNotificationEventType.TODO_OVERDUE)
        .one()
    )
    delivery = await outbound_notification_job_service._deliver_business_event(
        env.db,
        {
            "job_public_id": job.public_id,
            "team_id": job.team_id,
            "event_type": job.event_type,
            "business_id": job.business_id,
            "recipient_user_ids": job.recipient_user_ids,
            "payload_json": job.payload_json,
        },
    )
    assert delivery["execution_status"] == "COMPLETED"
    assert len(sent_cards) == 1
    card_text = str(sent_cards[0]["content"])
    assert "合同 · 云杉智造科技" in card_text
    assert "HT-2026-089" not in card_text
    assert f"/customer-tracking?taskId={task.public_id}&openTarget=1" in card_text
    assert "点开直达该条待办详情完成勾选" in card_text

    # 5. Postponing due_at into future resets overdue_reminded_at (Q3=A)
    future_due = business_now() + timedelta(days=2)
    collaboration_todo_service.update(
        env.db,
        team_id=1,
        actor_user_id=env.seeded.sales.id,
        task_public_id=task.public_id,
        payload=follow_up_tasks.CollaborationTodoUpdateRequest(due_at=future_due),
    )
    env.db.refresh(task)
    assert task.overdue_reminded_at is None

    # 6. Soft-deleted / revoked contract suppresses overdue reminder and surfaces warning (Q4=A)
    task.due_at = overdue_time
    env.seeded.contract.status = ContractStatus.REVOKED
    env.db.commit()

    res_suppressed = todo_overdue_reminder_scheduler.scan_once(env.db, now=now_work)
    assert res_suppressed["suppressed"] == 1
    assert res_suppressed["enqueued"] == 0
    env.db.refresh(task)
    assert task.reminder_suppressed_reason == FollowUpTaskReminderSuppressedReason.ENTITY_REVOKED

    # And task detail warns about revoked contract while staying OPEN for manual closure (Q4=A)
    detail = follow_up_task_query_service.get_task_detail(
        env.db, team_id=1, user_id=env.seeded.sales.id, task_public_id=task.public_id
    )
    assert detail["status"] == FollowUpTaskStatus.OPEN
    assert detail["linked_entity"]["entity_status_warning"] == "原合同已撤销"

    # 7. Soft-deleted contract gracefully degrades to masked + entity_deleted without crashing
    env.seeded.contract.deleted_at = business_now()
    env.db.commit()
    deleted_detail = follow_up_task_query_service.get_task_detail(
        env.db, team_id=1, user_id=env.seeded.sales.id, task_public_id=task.public_id
    )
    assert deleted_detail["linked_entity"]["entity_deleted"] is True
    assert deleted_detail["linked_entity"]["can_view"] is False
    assert deleted_detail["linked_entity"]["entity_status_warning"] == "原单据已删除"


def test_customer_collaboration_todos_pin_open_above_completed_and_mask_contract(env):
    """CRM-330: customer-scoped collaboration todos pin OPEN before COMPLETED ordered by due_at ASC."""
    # Mirror production PRESALES template: can view all customers, still has NO contract permission.
    presales_role_id = (
        env.db.query(UserRole.role_id).filter(UserRole.user_id == env.seeded.presales.id).scalar()
    )
    env.db.add(
        RolePermission(
            role_id=presales_role_id,
            permission_id=env.seeded.perms["customer:view:all"].id,
        )
    )
    env.db.commit()
    now = business_now()
    early_completed = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "已完成早期任务",
            "due_at": (now - timedelta(days=5)).isoformat(),
            "assignee_id": str(env.seeded.sales.id),
            "linked_entity_type": "CUSTOMER",
            "linked_entity_id": env.seeded.customer.public_id,
        },
    ).json()
    env.as_user(env.seeded.sales).post(
        f"/v1/follow-up-tasks/{early_completed['public_id']}/transition",
        json={"action": "complete"},
    )

    later_open = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "后到期未完成任务",
            "due_at": (now + timedelta(days=3)).isoformat(),
            "assignee_id": str(env.seeded.sales.id),
            "linked_entity_type": "CUSTOMER",
            "linked_entity_id": env.seeded.customer.public_id,
        },
    ).json()
    sooner_open = env.as_user(env.seeded.sales).post(
        "/v1/follow-up-tasks",
        json={
            "title": "先到期合同审核任务",
            "due_at": (now + timedelta(hours=6)).isoformat(),
            "assignee_id": str(env.seeded.presales.id),
            "linked_entity_type": "CONTRACT",
            "linked_entity_id": env.seeded.contract.id,
        },
    ).json()

    resp = env.as_user(env.seeded.presales).get(
        "/v1/follow-up-tasks",
        params={
            "owner_scope": "customer",
            "customer_id": env.seeded.customer.public_id,
            "status": "all",
            "task_kind": "collaboration",
            "limit": 100,
        },
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert [i["public_id"] for i in items] == [
        sooner_open["public_id"],
        later_open["public_id"],
        early_completed["public_id"],
    ]
    # Presales has no contract permission -> contract todo in customer list is strictly masked
    assert items[0]["linked_entity"]["can_view"] is False
    assert items[0]["linked_entity"]["number"] is None
    assert "HT-2026-089" not in str(items[0])
