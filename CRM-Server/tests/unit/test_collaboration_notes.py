# ruff: noqa: RUF001 -- Chinese CRM fixtures and assertions use native punctuation.
"""Unit and API tests for CRM-329 converged single customer long-term note, Q1=1A permissions, and version history.

Covers:
1. Single-note convergence: CUSTOMER / DEAL_JOURNEY / OPPORTUNITY / CONTRACT all map to the customer's sole note;
   CONTRACT stays strictly read-only (403 on write/refine/restore).
2. Converged customer overview: deal_notes=[] and existing_note_count in {0, 1}.
3. Q1=1A permission matrix: journey-only / primary-opp-only owner can VIEW customer long-term note via
   DEAL_JOURNEY/OPPORTUNITY without 403, but stays READ-ONLY (can_edit/can_refine/can_restore=False; 403 on write).
4. Multi-tenant team_id isolation (404 across teams on note, versions, preview, restore, refine).
5. Optimistic locking: v0 concurrent first-save conflict and v6->v7 conflict returning complete latest_note,
   with rollback before re-querying for InnoDB REPEATABLE READ.
6. Orphan opportunity without deal_journey_id still resolves cleanly to owning customer's unique note.
7. Recent formal customer activities reference (journey-first up to 5 with customer fallback, no 403).
8. History snapshots created on every save/restore, read-only preview, and restore creating v{N+1} while
   preserving full history; zero side effects on customer activities, timestamps, contracts, or outbound jobs.
9. Alembic migrations 202 + 204 upgrade/backfill/downgrade round-trip.
"""

from __future__ import annotations

import importlib.util
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import pytest
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from fastapi import HTTPException
from sqlalchemy import BigInteger, Table, create_engine, inspect, text
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineJob,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
    CollaborationNoteVersion,
)
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.internal_discussion import InternalDiscussion
from app.models.invoice import InvoiceApplication
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.outbound_notification_job import OutboundNotificationJob
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import DELIVERY, FINANCE, PRESALES, SALES, SALES_DIRECTOR
from app.schemas.collaboration_note import (
    CollaborationNoteEntityType,
    CollaborationNoteRefineRequest,
    CollaborationNoteRestoreRequest,
    CollaborationNoteSaveRequest,
)
from app.services.collaboration_note_service import CollaborationNoteService

if TYPE_CHECKING:
    from collections.abc import Sequence


@compiles(BigInteger, "sqlite")  # type: ignore[no-untyped-call, untyped-decorator]
def _compile_bigint_sqlite(_type: object, _compiler: object, **_kwargs: object) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        Team.__table__,
        User.__table__,
        UserTeam.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        CustomerActivity.__table__,
        CustomerDealJourney.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        InternalDiscussion.__table__,
        OutboundNotificationJob.__table__,
        CollaborationNote.__table__,
        CollaborationNoteVersion.__table__,
        CollaborationNoteRefineJob.__table__,
    ]
    with engine.begin() as conn:
        for table in tables:
            conn.execute(CreateTable(cast("Table", table)))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _grant_role(
    db: Session,
    *,
    team_id: int,
    user: User,
    role_name: str,
    template_key: str | None,
    codes: Sequence[str],
) -> None:
    role = Role(team_id=team_id, name=f"{role_name}_{team_id}_{user.id}", template_key=template_key)
    db.add(role)
    db.flush()
    for code in codes:
        perm = db.query(Permission).filter(Permission.code == code).first()
        if perm is None:
            resource = code.split(":")[0]
            perm = Permission(code=code, name=code, resource=resource, action=code)
            db.add(perm)
            db.flush()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.add(UserRole(team_id=team_id, user_id=user.id, role_id=role.id))
    db.flush()


def _seed_workspace(db: Session) -> dict[str, Any]:
    now = datetime(2026, 12, 28, 10, 0, 0)
    team1 = Team(id=1, name="华东大客户团队", code="T1", owner_id=3)
    team2 = Team(id=2, name="华南团队", code="T2", owner_id=9)
    db.add_all([team1, team2])

    sales = User(id=1, password_hash="x", name="陈思远", email="sales@example.com", status=UserStatus.ACTIVE)
    presales_edit = User(id=2, password_hash="x", name="周敏", email="pre_edit@example.com", status=UserStatus.ACTIVE)
    director = User(id=3, password_hash="x", name="林知微", email="dir@example.com", status=UserStatus.ACTIVE)
    delivery_followup = User(
        id=4, password_hash="x", name="李航", email="dlv_collab@example.com", status=UserStatus.ACTIVE
    )
    delivery_non_collab = User(
        id=5, password_hash="x", name="孙涛", email="dlv_non@example.com", status=UserStatus.ACTIVE
    )
    viewer_collab = User(id=6, password_hash="x", name="王丽", email="viewer@example.com", status=UserStatus.ACTIVE)
    finance = User(id=7, password_hash="x", name="许晴", email="fin@example.com", status=UserStatus.ACTIVE)
    opp_only_owner = User(
        id=8, password_hash="x", name="赵强", email="opp_owner@example.com", status=UserStatus.ACTIVE
    )
    other_team_user = User(id=9, password_hash="x", name="跨团队甲", email="t2@example.com", status=UserStatus.ACTIVE)
    outsider = User(id=10, password_hash="x", name="旁观者", email="out@example.com", status=UserStatus.ACTIVE)

    db.add_all(
        [
            sales,
            presales_edit,
            director,
            delivery_followup,
            delivery_non_collab,
            viewer_collab,
            finance,
            opp_only_owner,
            other_team_user,
            outsider,
        ]
    )
    db.flush()

    for user in [
        sales,
        presales_edit,
        director,
        delivery_followup,
        delivery_non_collab,
        viewer_collab,
        finance,
        opp_only_owner,
        outsider,
    ]:
        db.add(UserTeam(user_id=user.id, team_id=1))
    db.add(UserTeam(user_id=other_team_user.id, team_id=2))

    _grant_role(
        db,
        team_id=1,
        user=sales,
        role_name="销售",
        template_key=SALES,
        codes=[
            "customer:view:own",
            "customer:profile_edit:own",
            "opportunity:view:own",
            "opportunity:edit:own",
            "contract:view:own",
        ],
    )
    _grant_role(
        db,
        team_id=1,
        user=presales_edit,
        role_name="售前",
        template_key=PRESALES,
        codes=["customer:view:all", "opportunity:view:all", "opportunity:edit:own"],
    )
    _grant_role(
        db,
        team_id=1,
        user=director,
        role_name="销售总监",
        template_key=SALES_DIRECTOR,
        codes=[
            "customer:view:all",
            "customer:profile_edit:all",
            "opportunity:view:all",
            "opportunity:edit:all",
            "contract:view:all",
        ],
    )
    _grant_role(
        db,
        team_id=1,
        user=delivery_followup,
        role_name="交付",
        template_key=DELIVERY,
        codes=["customer:view:all", "customer:follow_up:all", "contract:view:all"],
    )
    _grant_role(
        db,
        team_id=1,
        user=delivery_non_collab,
        role_name="交付",
        template_key=DELIVERY,
        codes=["customer:view:all", "customer:follow_up:all", "contract:view:all"],
    )
    _grant_role(
        db,
        team_id=1,
        user=viewer_collab,
        role_name="售前",
        template_key=PRESALES,
        codes=["customer:view:own", "opportunity:view:own"],
    )
    _grant_role(
        db,
        team_id=1,
        user=finance,
        role_name="财务",
        template_key=FINANCE,
        codes=["customer:view:all", "contract:view:all"],
    )
    _grant_role(
        db,
        team_id=1,
        user=opp_only_owner,
        role_name="专项销售",
        template_key=SALES,
        codes=["opportunity:view:own", "opportunity:edit:own"],
    )
    _grant_role(
        db,
        team_id=1,
        user=outsider,
        role_name="销售",
        template_key=SALES,
        codes=["customer:view:own", "opportunity:view:own", "contract:view:own"],
    )
    _grant_role(
        db,
        team_id=2,
        user=other_team_user,
        role_name="总监",
        template_key=SALES_DIRECTOR,
        codes=[
            "customer:view:all",
            "customer:profile_edit:all",
            "opportunity:view:all",
            "opportunity:edit:all",
            "contract:view:all",
        ],
    )

    customer = Customer(
        id=100,
        public_id="cus_huayu_001",
        team_id=1,
        account_name="华宇智算科技有限公司",
        city="杭州",
        status=0,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        last_modified_time=now,
        created_time=now,
    )
    brand_new_customer = Customer(
        id=101,
        public_id="cus_empty_new",
        team_id=1,
        account_name="新客空态有限公司",
        city="上海",
        status=0,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        last_modified_time=now,
        created_time=now,
    )
    other_team_customer = Customer(
        id=200,
        public_id="cus_other_team",
        team_id=2,
        account_name="华南云科",
        city="深圳",
        status=0,
        owner_id=str(other_team_user.id),
        creator_id=str(other_team_user.id),
        last_modified_time=now,
        created_time=now,
    )
    db.add_all([customer, brand_new_customer, other_team_customer])
    db.flush()

    # Collaborators: presales=EDIT, delivery_followup=FOLLOW_UP, viewer_collab=VIEW
    db.add_all(
        [
            CustomerMember(
                team_id=1,
                customer_id=customer.id,
                user_id=str(presales_edit.id),
                member_role="PRESALES",
                access_level="EDIT",
                is_active=True,
                created_by=str(sales.id),
                created_time=now,
                updated_time=now,
            ),
            CustomerMember(
                team_id=1,
                customer_id=customer.id,
                user_id=str(delivery_followup.id),
                member_role="DELIVERY",
                access_level="FOLLOW_UP",
                is_active=True,
                created_by=str(sales.id),
                created_time=now,
                updated_time=now,
            ),
            CustomerMember(
                team_id=1,
                customer_id=customer.id,
                user_id=str(viewer_collab.id),
                member_role="PRESALES",
                access_level="VIEW",
                is_active=True,
                created_by=str(sales.id),
                created_time=now,
                updated_time=now,
            ),
        ]
    )

    journey1 = CustomerDealJourney(
        id=300,
        public_id="djy_11111111111111111111111111111111",
        team_id=1,
        customer_id=customer.id,
        name="私有化平台首购业务旅程",
        status=DealJourneyStatus.ACTIVE,
        created_time=now,
        updated_time=now,
    )
    journey2 = CustomerDealJourney(
        id=301,
        public_id="djy_22222222222222222222222222222222",
        team_id=1,
        customer_id=customer.id,
        name="试点合作旅程",
        status=DealJourneyStatus.COMPLETED,
        created_time=now,
        updated_time=now,
    )
    journey_opp_only = CustomerDealJourney(
        id=302,
        public_id="djy_33333333333333333333333333333333",
        team_id=1,
        customer_id=customer.id,
        name="专项扩容旅程",
        status=DealJourneyStatus.ACTIVE,
        created_time=now,
        updated_time=now,
    )
    db.add_all([journey1, journey2, journey_opp_only])
    db.flush()

    opp1 = Opportunity(
        id=400,
        public_id="opp_11111111111111111111111111111111",
        team_id=1,
        opportunity_number="SJ-2026-108",
        customer_id=customer.id,
        deal_journey_id=journey1.id,
        opportunity_name="私有化平台首购（350 坐席）",
        total_amount=Decimal("860000.00"),
        user_count=350,
        unit_price=Decimal("2457.14"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2027, 1, 15),
        win_probability=80,
        current_win_probability=80,
        status=OpportunityStatus.FOLLOWING.value,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    opp_orphan = Opportunity(
        id=401,
        public_id="opp_orphan11111111111111111111111111",
        team_id=1,
        opportunity_number="SJ-2026-999",
        customer_id=customer.id,
        deal_journey_id=None,
        opportunity_name="已解绑旅程的孤立商机",
        total_amount=Decimal("120000.00"),
        user_count=50,
        unit_price=Decimal("2400.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2027, 2, 15),
        status=OpportunityStatus.FOLLOWING.value,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    opp_owned_by_8 = Opportunity(
        id=402,
        public_id="opp_22222222222222222222222222222222",
        team_id=1,
        opportunity_number="SJ-2026-205",
        customer_id=customer.id,
        deal_journey_id=journey_opp_only.id,
        opportunity_name="专项扩容商机",
        total_amount=Decimal("300000.00"),
        user_count=100,
        unit_price=Decimal("3000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="EXPANSION",
        expected_closing_date=date(2027, 3, 15),
        status=OpportunityStatus.FOLLOWING.value,
        owner_id=str(opp_only_owner.id),
        creator_id=str(opp_only_owner.id),
        created_time=now,
        last_modified_time=now,
    )
    db.add_all([opp1, opp_orphan, opp_owned_by_8])
    db.flush()

    journey1.primary_opportunity_id = opp1.id  # type: ignore[assignment]
    journey_opp_only.primary_opportunity_id = opp_owned_by_8.id  # type: ignore[assignment]

    contract1 = Contract(
        id=500,
        team_id=1,
        contract_number="HT-2026-114",
        contract_name="华宇智算年度采购合同",
        customer_id=customer.id,
        opportunity_id=opp1.id,
        deal_journey_id=journey1.id,
        user_count=350,
        total_amount=Decimal("860000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("2457.14"),
        status=ContractStatus.PENDING_REVIEW,
        signing_date=date(2026, 12, 28),
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    db.add(contract1)

    activities = [
        CustomerActivity(
            id=601,
            team_id=1,
            customer_id=customer.id,
            deal_journey_id=journey1.id,
            activity_kind="ONLINE_MEETING",
            title="架构方案二次评审",
            source_content="确认首期 350 坐席，聚焦信创与 SLA 条款，客户 CTO 要求压测报告。",
            brief_summary="确认首期 350 坐席，聚焦信创与 SLA 条款",
            effectiveness_score=86,
            occurred_at=datetime(2026, 12, 26, 15, 0, 0),
            creator_id=str(sales.id),
            owner_id=str(sales.id),
        ),
        CustomerActivity(
            id=602,
            team_id=1,
            customer_id=customer.id,
            deal_journey_id=journey1.id,
            activity_kind="VISIT_FOLLOW_UP",
            title="采购与信息部联合沟通",
            source_content="明确 1 月中旬走完用印流程，法务希望违约金封顶 10%。",
            brief_summary="明确 1 月中旬走完用印流程",
            effectiveness_score=91,
            occurred_at=datetime(2026, 12, 20, 11, 0, 0),
            creator_id=str(sales.id),
            owner_id=str(sales.id),
        ),
    ]
    for idx in range(4):
        activities.append(
            CustomerActivity(
                id=610 + idx,
                team_id=1,
                customer_id=customer.id,
                deal_journey_id=None,
                activity_kind="PHONE_FOLLOW_UP",
                title=f"客户常规触达 #{idx + 1}",
                source_content=f"了解客户年度预算与等保三级要求（第 {idx + 1} 次沟通）。",
                brief_summary=f"客户常规触达摘要 #{idx + 1}",
                effectiveness_score=78 + idx,
                occurred_at=datetime(2026, 12, 10 + idx, 9, 0, 0),
                creator_id=str(sales.id),
                owner_id=str(sales.id),
            )
        )
    db.add_all(activities)
    db.commit()

    return {
        "sales": sales,
        "presales_edit": presales_edit,
        "director": director,
        "delivery_followup": delivery_followup,
        "delivery_non_collab": delivery_non_collab,
        "viewer_collab": viewer_collab,
        "finance": finance,
        "opp_only_owner": opp_only_owner,
        "other_team_user": other_team_user,
        "outsider": outsider,
        "customer": customer,
        "brand_new_customer": brand_new_customer,
        "other_team_customer": other_team_customer,
        "journey1": journey1,
        "journey2": journey2,
        "journey_opp_only": journey_opp_only,
        "opp1": opp1,
        "opp_orphan": opp_orphan,
        "opp_owned_by_8": opp_owned_by_8,
        "contract1": contract1,
        "initial_customer_modified": now,
    }


def test_single_customer_note_converged_across_customer_journey_opp_and_readonly_contract() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # Presales (EDIT collaborator) creates the customer's sole note via Opportunity entry -> scope_type=CUSTOMER
    created = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="OPPORTUNITY",
            entity_id=data["opp1"].public_id,
            title="华宇智算 · 客户全貌与协作纪要",
            content="### 一、客户核心判断与业务诉求\n- 麒麟 V10 + 达梦高可用切换耗时 ≤30s",
            expected_version=0,
        ),
    )
    assert created.exists is True
    assert created.version == 1
    assert created.version_count == 1
    assert created.scope_type == CollaborationNoteScopeType.CUSTOMER
    assert created.scope_label == "客户长期笔记"
    assert created.last_source_type == CollaborationNoteSourceType.MANUAL
    assert created.can_edit is True
    assert created.can_refine is True
    assert created.can_restore is True
    assert created.updated_by is not None and created.updated_by.name == "周敏"

    # Customer entry AND Deal Journey entry see the EXACT SAME note public_id & version
    via_customer = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    via_journey = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert via_customer.public_id == created.public_id
    assert via_journey.public_id == created.public_id
    assert via_journey.scope_label == "客户长期笔记"
    assert via_journey.scope_badge == "全客户共用 · AI 提炼"
    assert via_journey.can_edit is True

    # Delivery (FOLLOW_UP collaborator) updates via Deal Journey -> v2, snapshot count becomes 2
    updated = svc.save_note(
        db,
        team_id=1,
        current_user=data["delivery_followup"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title=via_journey.title,
            content=f"{via_journey.content}\n\n### 四、跨交易采购习惯与合作雷区\n- 客户内网无公网出口，需离线镜像包",
            expected_version=1,
        ),
    )
    assert updated.public_id == created.public_id
    assert updated.version == 2
    assert updated.version_count == 2
    assert updated.updated_by is not None and updated.updated_by.name == "李航"

    # Finance opens Contract entry -> reads exact same v2 note strictly read-only
    via_contract = svc.get_note(
        db,
        team_id=1,
        current_user=data["finance"],
        entity_type="CONTRACT",
        entity_id=str(data["contract1"].id),
    )
    assert via_contract.public_id == created.public_id
    assert via_contract.version == 2
    assert via_contract.can_edit is False
    assert via_contract.can_refine is False
    assert via_contract.can_restore is False
    assert via_contract.scope_badge == "来自所属客户 · 只读"
    assert "只读" in (via_contract.readonly_reason or "")

    # Even Director or Sales Owner CANNOT write/refine/restore via entity_type=CONTRACT (hard 403 guardrail)
    for user in (data["director"], data["sales"], data["finance"]):
        with pytest.raises(HTTPException) as exc_info:
            svc.save_note(
                db,
                team_id=1,
                current_user=user,
                payload=CollaborationNoteSaveRequest(
                    entity_type="CONTRACT",
                    entity_id=str(data["contract1"].id),
                    title="试图改合同笔记",
                    content="不允许通过合同入口写入",
                    expected_version=2,
                ),
            )
        assert exc_info.value.status_code == 403
        with pytest.raises(HTTPException) as exc_refine:
            svc.trigger_refine(
                db,
                team_id=1,
                current_user=user,
                payload=CollaborationNoteRefineRequest(
                    entity_type="CONTRACT",
                    entity_id=str(data["contract1"].id),
                ),
            )
        assert exc_refine.value.status_code == 403

    # Contract amount & status untouched; zero customer activities or Feishu outbound jobs created
    contract = db.query(Contract).filter(Contract.id == data["contract1"].id).one()
    assert contract.total_amount == Decimal("860000.00")
    assert contract.status == ContractStatus.PENDING_REVIEW
    assert db.query(CustomerActivity).count() == 6
    assert db.query(OutboundNotificationJob).count() == 0
    customer = db.query(Customer).filter(Customer.id == data["customer"].id).one()
    assert customer.last_modified_time == data["initial_customer_modified"]


def test_converged_customer_overview_and_orphan_opportunity_resolve_single_note() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    cust_note = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
            title="华宇智算采购偏好与合作注意事项",
            content="- 每年 11 月冻结次年 IT 预算\n- 财务固定每月 25 日批次付款",
            expected_version=0,
        ),
    )
    assert cust_note.scope_type == CollaborationNoteScopeType.CUSTOMER
    assert cust_note.version == 1

    # Overview converges: deal_notes is always empty, existing_note_count is 1
    overview = svc.get_customer_overview(
        db,
        team_id=1,
        current_user=data["sales"],
        customer_public_id=data["customer"].public_id,
    )
    assert overview.customer_note.exists is True
    assert overview.customer_note.public_id == cust_note.public_id
    assert overview.deal_notes == []
    assert overview.existing_note_count == 1

    # Even orphan opportunity without deal_journey_id resolves cleanly to customer's sole note
    orphan_resp = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="OPPORTUNITY",
        entity_id=data["opp_orphan"].public_id,
        include_recent_activities=True,
    )
    assert orphan_resp.available is True
    assert orphan_resp.public_id == cust_note.public_id
    assert orphan_resp.can_edit is True
    assert len(orphan_resp.recent_activities) == 5
    assert db.query(CustomerDealJourney).count() == 3


def test_q1a_permissions_pure_opportunity_owner_readonly_and_cross_team_isolation() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    v1 = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
            title="客户长期笔记 v1",
            content="初始内容",
            expected_version=0,
        ),
    )
    versions = svc.list_versions(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    v1_public_id = versions.items[0].public_id

    # Q1=1A: Pure primary-opportunity owner CAN view via DEAL_JOURNEY & OPPORTUNITY,
    # but CANNOT edit, refine, or restore (keeps customer write boundary strict).
    for etype, eid in (
        ("DEAL_JOURNEY", data["journey_opp_only"].public_id),
        ("OPPORTUNITY", data["opp_owned_by_8"].public_id),
    ):
        resp = svc.get_note(
            db,
            team_id=1,
            current_user=data["opp_only_owner"],
            entity_type=cast("CollaborationNoteEntityType", etype),
            entity_id=eid,
            include_recent_activities=True,
        )
        assert resp.public_id == v1.public_id
        assert resp.can_edit is False
        assert resp.can_refine is False
        assert resp.can_restore is False
        assert len(resp.recent_activities) == 5

        with pytest.raises(HTTPException) as exc_save:
            svc.save_note(
                db,
                team_id=1,
                current_user=data["opp_only_owner"],
                payload=CollaborationNoteSaveRequest(
                    entity_type=cast("CollaborationNoteEntityType", etype),
                    entity_id=eid,
                    title="纯商机负责人试图修改",
                    content="按 1A 应拒绝",
                    expected_version=1,
                ),
            )
        assert exc_save.value.status_code == 403

        with pytest.raises(HTTPException) as exc_ref:
            svc.trigger_refine(
                db,
                team_id=1,
                current_user=data["opp_only_owner"],
                payload=CollaborationNoteRefineRequest(
                    entity_type=cast("CollaborationNoteEntityType", etype),
                    entity_id=eid,
                ),
            )
        assert exc_ref.value.status_code == 403

        with pytest.raises(HTTPException) as exc_res:
            svc.restore_version(
                db,
                team_id=1,
                current_user=data["opp_only_owner"],
                version_public_id=v1_public_id,
                payload=CollaborationNoteRestoreRequest(
                    entity_type=cast("CollaborationNoteEntityType", etype),
                    entity_id=eid,
                ),
            )
        assert exc_res.value.status_code == 403

    # VIEW collaborator can browse versions & preview snapshot, but cannot save/refine/restore
    view_versions = svc.list_versions(
        db,
        team_id=1,
        current_user=data["viewer_collab"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert view_versions.total == 1
    assert view_versions.can_restore is False
    preview = svc.get_version_detail(
        db,
        team_id=1,
        current_user=data["viewer_collab"],
        version_public_id=v1_public_id,
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert preview.content == "初始内容"
    assert preview.can_restore is False

    # Delivery non-collaborator & Finance are read-only
    for readonly_user in (data["delivery_non_collab"], data["finance"], data["viewer_collab"]):
        note_r = svc.get_note(
            db,
            team_id=1,
            current_user=readonly_user,
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
        )
        assert note_r.can_edit is False
        assert note_r.can_refine is False
        assert note_r.can_restore is False

    # Outsider gets 403
    with pytest.raises(HTTPException) as exc_out:
        svc.get_note(
            db,
            team_id=1,
            current_user=data["outsider"],
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
        )
    assert exc_out.value.status_code == 403

    # Cross-team user gets 404 on note & version endpoints
    for entity_type, entity_id in (
        ("CUSTOMER", data["customer"].public_id),
        ("DEAL_JOURNEY", data["journey1"].public_id),
        ("OPPORTUNITY", data["opp1"].public_id),
        ("CONTRACT", str(data["contract1"].id)),
    ):
        with pytest.raises(HTTPException) as exc_team:
            svc.get_note(
                db,
                team_id=2,
                current_user=data["other_team_user"],
                entity_type=cast("CollaborationNoteEntityType", entity_type),
                entity_id=entity_id,
            )
        assert exc_team.value.status_code == 404

    # Cross-customer / cross-team version snapshot ID returns 404
    with pytest.raises(HTTPException) as exc_ver_team:
        svc.get_version_detail(
            db,
            team_id=2,
            current_user=data["other_team_user"],
            version_public_id=v1_public_id,
            entity_type="CUSTOMER",
            entity_id=data["other_team_customer"].public_id,
        )
    assert exc_ver_team.value.status_code == 404

    with pytest.raises(HTTPException) as exc_ver_cust:
        svc.get_version_detail(
            db,
            team_id=1,
            current_user=data["sales"],
            version_public_id=v1_public_id,
            entity_type="CUSTOMER",
            entity_id=data["brand_new_customer"].public_id,
        )
    assert exc_ver_cust.value.status_code == 404


def test_version_history_list_preview_and_restore_increments_version() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    v1 = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
            title="华宇智算 v1",
            content="### 一、客户核心判断\n- 首期目标：信创私有化替代",
            expected_version=0,
        ),
    )
    v2 = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="华宇智算 v2",
            content="### 一、客户核心判断\n- 误删后重写内容",
            expected_version=1,
        ),
    )
    assert v1.version == 1 and v2.version == 2

    hist = svc.list_versions(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    assert hist.total == 2
    assert hist.current_version == 2
    assert hist.can_restore is True
    assert [item.version for item in hist.items] == [2, 1]
    assert hist.items[0].is_current is True
    assert hist.items[1].is_current is False
    v1_snap_id = hist.items[1].public_id

    detail = svc.get_version_detail(
        db,
        team_id=1,
        current_user=data["sales"],
        version_public_id=v1_snap_id,
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    assert detail.version == 1
    assert "信创私有化替代" in detail.content
    assert detail.can_restore is True

    restored = svc.restore_version(
        db,
        team_id=1,
        current_user=data["sales"],
        version_public_id=v1_snap_id,
        payload=CollaborationNoteRestoreRequest(
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
            expected_version=2,
        ),
    )
    assert restored.version == 3
    assert restored.version_count == 3
    assert restored.last_source_type == CollaborationNoteSourceType.RESTORE
    assert "恢复自 v1" in (restored.last_trigger_summary or "")
    assert "信创私有化替代" in restored.content

    hist_after = svc.list_versions(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    assert [item.version for item in hist_after.items] == [3, 2, 1]
    assert hist_after.items[0].source_type == CollaborationNoteSourceType.RESTORE
    assert hist_after.items[0].restored_from_version == 1


def test_empty_new_customer_cannot_trigger_refine_without_context() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    empty_resp = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="CUSTOMER",
        entity_id=data["brand_new_customer"].public_id,
    )
    assert empty_resp.exists is False
    assert empty_resp.has_refine_context is False
    assert empty_resp.refine_status == "IDLE"

    with pytest.raises(HTTPException) as exc:
        svc.trigger_refine(
            db,
            team_id=1,
            current_user=data["sales"],
            payload=CollaborationNoteRefineRequest(
                entity_type="CUSTOMER",
                entity_id=data["brand_new_customer"].public_id,
            ),
        )
    assert exc.value.status_code == 400
    assert "暂无" in str(exc.value.detail)


def test_optimistic_lock_conflict_for_first_create_and_concurrent_update() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    v1 = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="攻防底线 v1",
            content="初版内容",
            expected_version=0,
        ),
    )
    assert v1.version == 1

    with pytest.raises(HTTPException) as exc_v0:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["delivery_followup"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="并发初版",
                content="并发提交不应覆盖",
                expected_version=0,
            ),
        )
    assert exc_v0.value.status_code == 409
    detail_v0 = cast("dict[str, Any]", exc_v0.value.detail)
    assert detail_v0["code"] == "NOTE_VERSION_CONFLICT"
    assert detail_v0["latest_note"]["version"] == 1
    assert detail_v0["latest_note"]["content"] == "初版内容"

    note_row = db.query(CollaborationNote).filter(CollaborationNote.public_id == v1.public_id).one()
    note_row.version = 6
    db.commit()

    v7 = svc.save_note(
        db,
        team_id=1,
        current_user=data["delivery_followup"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="竞争攻防与信创交付底线",
            content="## 交付要求\n- 客户内网无公网出口，需离线镜像包（李航已确认）",
            expected_version=6,
        ),
    )
    assert v7.version == 7

    with pytest.raises(HTTPException) as exc_v6:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["presales_edit"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="竞争攻防与信创交付底线",
                content="## 竞品攻防\n- 重点盯防技术选型",
                expected_version=6,
            ),
        )
    assert exc_v6.value.status_code == 409
    detail_v6 = cast("dict[str, Any]", exc_v6.value.detail)
    assert detail_v6["code"] == "NOTE_VERSION_CONFLICT"
    assert "李航" in detail_v6["message"]
    assert "v7" in detail_v6["message"]
    assert detail_v6["latest_note"]["version"] == 7
    assert "离线镜像包" in detail_v6["latest_note"]["content"]

    v8 = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="竞争攻防与信创交付底线",
            content="## 竞品攻防\n- 重点盯防技术选型\n\n## 交付要求\n- 客户内网无公网出口，需离线镜像包（李航已确认）",
            expected_version=7,
        ),
    )
    assert v8.version == 8
    assert "重点盯防技术选型" in v8.content
    assert "离线镜像包" in v8.content


def test_recent_formal_activities_journey_first_and_blank_note_validation() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    resp = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
        include_recent_activities=True,
    )
    assert len(resp.recent_activities) == 5
    assert [a.scope for a in resp.recent_activities[:2]] == ["journey", "journey"]
    assert [a.scope for a in resp.recent_activities[2:]] == ["customer", "customer", "customer"]
    assert resp.recent_activities[0].title == "架构方案二次评审"
    assert resp.recent_activities[0].effectiveness_score == 86
    assert "CTO" in resp.recent_activities[0].full_content

    with pytest.raises(HTTPException) as exc_blank:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["sales"],
            payload=CollaborationNoteSaveRequest(
                entity_type="CUSTOMER",
                entity_id=data["customer"].public_id,
                title="   ",
                content="   \n  ",
                expected_version=0,
            ),
        )
    assert exc_blank.value.status_code == 422

    saved = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="CUSTOMER",
            entity_id=data["customer"].public_id,
            title="",
            content="## 华宇智算采购节奏\n- 每年 11 月冻结预算",
            expected_version=0,
        ),
    )
    assert saved.title == "华宇智算采购节奏"


def test_migration_202_and_204_upgrade_backfill_and_downgrade_roundtrip() -> None:
    versions_dir = Path(__file__).resolve().parents[2] / "migrations" / "versions"

    def _load_mig(name: str, filename: str) -> Any:
        spec = importlib.util.spec_from_file_location(name, versions_dir / filename)
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    mig_202 = _load_mig("mig_202_collaboration_notes", "202_collaboration_notes.py")
    mig_204 = _load_mig("mig_204_ai_customer_long_term_note", "204_ai_customer_long_term_note.py")

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for table in [
            User.__table__,
            Product.__table__,
            Customer.__table__,
            Opportunity.__table__,
            CustomerDealJourney.__table__,
        ]:
            conn.execute(CreateTable(cast("Table", table)))
        conn.execute(
            text(
                "INSERT INTO users (id, password_hash, name, email, status) "
                "VALUES (1, 'x', '测试人', 'u@example.com', 'ACTIVE')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO crm_customers (id, public_id, team_id, account_name, city, status, creator_id, "
                "created_time, last_modified_time, version, license_is_permanent) "
                "VALUES (100, 'cus_mig_001', 1, '迁移客户', '杭州', 0, '1', "
                "'2026-12-28 10:00:00', '2026-12-28 10:00:00', 1, 0)"
            )
        )

        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            mig_202.upgrade()
            # Seed a pre-existing CUSTOMER collaboration note before running 204
            conn.execute(
                text(
                    "INSERT INTO crm_collaboration_notes "
                    "(public_id, team_id, scope_type, scope_id, customer_id, title, content, version, "
                    "created_by_id, updated_by_id, created_time, updated_time) "
                    "VALUES ('cnt_pre204', 1, 'CUSTOMER', 100, 100, '迁移前笔记', '旧手工正文', 2, "
                    "1, 1, '2026-12-28 10:00:00', '2026-12-28 10:00:00')"
                )
            )
            mig_204.upgrade()
            insp = inspect(conn)
            table_names = set(insp.get_table_names())
            assert "crm_collaboration_notes" in table_names
            assert "crm_collaboration_note_versions" in table_names
            assert "crm_collaboration_note_refine_jobs" in table_names
            cols = {c["name"]: c for c in insp.get_columns("crm_collaboration_notes")}
            assert "last_source_type" in cols
            assert "last_trigger_summary" in cols
            assert "context_stats_json" in cols
            assert "legacy_deal_notes_absorbed_at" in cols
            assert cols["created_by_id"]["nullable"] is True
            assert cols["updated_by_id"]["nullable"] is True

            # Verify pre-existing CUSTOMER note got a baseline snapshot row backfilled
            ver_count = conn.execute(
                text("SELECT COUNT(*) FROM crm_collaboration_note_versions WHERE customer_id = 100 AND version = 2")
            ).scalar()
            assert ver_count == 1

            # Idempotent re-run does not error or duplicate snapshot
            mig_204.upgrade()
            ver_count_2 = conn.execute(
                text("SELECT COUNT(*) FROM crm_collaboration_note_versions WHERE customer_id = 100 AND version = 2")
            ).scalar()
            assert ver_count_2 == 1

            # Downgrade 204 cleanly restores schema
            mig_204.downgrade()
            insp_after = inspect(conn)
            assert "crm_collaboration_note_versions" not in insp_after.get_table_names()
            assert "crm_collaboration_note_refine_jobs" not in insp_after.get_table_names()
            cols_after = {c["name"]: c for c in insp_after.get_columns("crm_collaboration_notes")}
            assert "last_source_type" not in cols_after
            assert cols_after["created_by_id"]["nullable"] is False

            # Re-upgrade 204 succeeds cleanly
            mig_204.upgrade()
            assert "crm_collaboration_note_versions" in inspect(conn).get_table_names()

            mig_204.downgrade()
            mig_202.downgrade()
            assert "crm_collaboration_notes" not in inspect(conn).get_table_names()


def test_concurrent_v0_integrity_error_converts_to_409_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.crud.collaboration_note import collaboration_note_crud

    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    winner = svc.save_note(
        db,
        team_id=1,
        current_user=data["delivery_followup"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="交付首建版本",
            content="交付先提交的内网约束",
            expected_version=0,
        ),
    )
    real_get = collaboration_note_crud.get_by_scope
    calls = {"count": 0}

    def _racy_get(*args: Any, **kwargs: Any) -> CollaborationNote | None:
        calls["count"] += 1
        if calls["count"] == 1:
            return None
        return real_get(*args, **kwargs)

    monkeypatch.setattr(collaboration_note_crud, "get_by_scope", _racy_get)

    with pytest.raises(HTTPException) as exc_info:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["presales_edit"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="售前并发首建",
                content="售前同时提交",
                expected_version=0,
            ),
        )
    assert exc_info.value.status_code == 409
    detail = cast("dict[str, Any]", exc_info.value.detail)
    assert detail["code"] == "NOTE_VERSION_CONFLICT"
    assert detail["latest_note"]["public_id"] == winner.public_id
    assert detail["latest_note"]["version"] == 1
    assert "内网约束" in detail["latest_note"]["content"]


def test_fastapi_routes_history_restore_refine_and_409_conflict_contract() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import collaboration_notes as api_mod
    from app.core.database import get_db
    from app.core.deps import get_current_active_user, get_current_user_team
    from app.core.exceptions import http_exception_handler

    db = _make_session()
    data = _seed_workspace(db)
    active_user: dict[str, Any] = {"user": data["presales_edit"], "team_id": 1}

    test_app = FastAPI()
    test_app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore[arg-type]
    test_app.include_router(api_mod.router, prefix="/api")
    test_app.dependency_overrides[get_db] = lambda: db
    test_app.dependency_overrides[get_current_active_user] = lambda: active_user["user"]
    test_app.dependency_overrides[get_current_user_team] = lambda: active_user["team_id"]

    client = TestClient(test_app)

    # 1. Empty state GET with recent activities + has_refine_context=True (has activities/journeys)
    r_empty = client.get(
        "/api/v1/collaboration-notes",
        params={
            "entity_type": "DEAL_JOURNEY",
            "entity_id": data["journey1"].public_id,
            "include_recent_activities": "true",
        },
    )
    assert r_empty.status_code == 200
    body_empty = r_empty.json()
    assert body_empty["exists"] is False
    assert body_empty["version"] == 0
    assert body_empty["can_edit"] is True
    assert body_empty["can_refine"] is True
    assert body_empty["has_refine_context"] is True
    assert body_empty["refine_status"] == "IDLE"
    assert len(body_empty["recent_activities"]) == 5

    # 2. Save v0 -> v1 via OPPORTUNITY (converged to CUSTOMER note)
    r_save = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "OPPORTUNITY",
            "entity_id": data["opp1"].public_id,
            "title": "客户全貌 v1",
            "content": "### 一、客户核心判断\n- 麒麟 V10 适配",
            "expected_version": 0,
        },
    )
    assert r_save.status_code == 200
    assert r_save.json()["version"] == 1
    assert r_save.json()["version_count"] == 1

    # 3. Stale save at expected_version=0 -> HTTP 409 JSON contract
    active_user["user"] = data["delivery_followup"]
    r_conflict = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "DEAL_JOURNEY",
            "entity_id": data["journey1"].public_id,
            "title": "旧版提交",
            "content": "旧版草稿",
            "expected_version": 0,
        },
    )
    assert r_conflict.status_code == 409
    conflict_detail = r_conflict.json()["detail"]
    assert conflict_detail["code"] == "NOTE_VERSION_CONFLICT"
    assert conflict_detail["latest_note"]["version"] == 1
    assert "周敏" in conflict_detail["message"]

    # 4. Save v1 -> v2, then list/preview/restore v1 -> v3
    r_save2 = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "DEAL_JOURNEY",
            "entity_id": data["journey1"].public_id,
            "title": "客户全貌 v2",
            "content": "### 一、客户核心判断\n- 覆盖正文",
            "expected_version": 1,
        },
    )
    assert r_save2.status_code == 200
    assert r_save2.json()["version"] == 2

    r_vers = client.get(
        "/api/v1/collaboration-notes/versions",
        params={"entity_type": "CUSTOMER", "entity_id": data["customer"].public_id},
    )
    assert r_vers.status_code == 200
    vers_body = r_vers.json()
    assert vers_body["total"] == 2
    v1_id = vers_body["items"][1]["public_id"]

    r_preview = client.get(
        f"/api/v1/collaboration-notes/versions/{v1_id}",
        params={"entity_type": "CUSTOMER", "entity_id": data["customer"].public_id},
    )
    assert r_preview.status_code == 200
    assert "麒麟 V10 适配" in r_preview.json()["content"]

    r_restore = client.post(
        f"/api/v1/collaboration-notes/versions/{v1_id}/restore",
        json={"entity_type": "CUSTOMER", "entity_id": data["customer"].public_id, "expected_version": 2},
    )
    assert r_restore.status_code == 200
    assert r_restore.json()["version"] == 3
    assert r_restore.json()["last_source_type"] == "RESTORE"

    # 5. Manual refine endpoint enqueues immediate PENDING job
    r_refine = client.post(
        "/api/v1/collaboration-notes/refine",
        json={"entity_type": "CUSTOMER", "entity_id": data["customer"].public_id},
    )
    assert r_refine.status_code == 200
    assert r_refine.json()["refine_status"] in {"PENDING", "RUNNING"}

    # 6. Contract write rejected with 403
    r_contract_write = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "CONTRACT",
            "entity_id": str(data["contract1"].id),
            "title": "非法修改",
            "content": "禁止",
            "expected_version": 3,
        },
    )
    assert r_contract_write.status_code == 403

    # 7. Customer overview endpoint converges to single note with deal_notes=[]
    active_user["user"] = data["sales"]
    r_overview = client.get(f"/api/v1/collaboration-notes/customer/{data['customer'].public_id}/overview")
    assert r_overview.status_code == 200
    ov = r_overview.json()
    assert ov["customer_note"]["exists"] is True
    assert ov["customer_note"]["version"] == 3
    assert ov["deal_notes"] == []
    assert ov["existing_note_count"] == 1


def test_conflict_reloads_after_rollback_for_innodb_repeatable_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """F-1 regression: save_note() must call db.rollback() before re-querying latest_note on conflict."""
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    v1 = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="初始版本",
            content="v1 正文",
            expected_version=0,
        ),
    )
    assert v1.version == 1

    events: list[str] = []
    orig_rollback = db.rollback

    def tracked_rollback() -> None:
        events.append("rollback")
        orig_rollback()

    monkeypatch.setattr(db, "rollback", tracked_rollback)

    from app.crud.collaboration_note import collaboration_note_crud

    orig_get = collaboration_note_crud.get_by_scope

    def tracked_get(*args: Any, **kwargs: Any) -> Any:
        events.append("get_by_scope")
        return orig_get(*args, **kwargs)

    monkeypatch.setattr(collaboration_note_crud, "get_by_scope", tracked_get)

    with pytest.raises(HTTPException) as exc:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["presales_edit"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="过期提交",
                content="冲突内容",
                expected_version=99,
            ),
        )
    assert exc.value.status_code == 409
    assert "rollback" in events
    assert events.index("rollback") < len(events) - 1
    assert events[-1] == "get_by_scope"
