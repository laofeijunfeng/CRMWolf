# ruff: noqa: RUF001 -- Chinese CRM fixtures and assertions use native punctuation.
"""Unit and API tests for CRM-325 two-layer collaboration notes.

Covers:
1. Journey <-> Primary Opportunity shared deal note; Contract read-only mirror + 403 write block
2. Customer long-term note vs customer deal notes overview (clear separation, no cross-overwrite)
3. Strict Q4=A edit matrix (owner, director, EDIT/FOLLOW_UP/VIEW collaborators, non-collab delivery, finance)
4. Multi-tenant team_id isolation (404 across teams)
5. Optimistic locking: v0 concurrent first-save conflict and v6->v7 conflict returning complete latest_note
6. Orphan opportunity without deal_journey_id (T3: explicit unavailable message, no silent journey creation)
7. Recent formal customer activities reference (Q5=A + T2: journey-first up to 5 with customer fallback)
8. Zero side effects on customer activities, customer timestamps, contracts, and outbound notification jobs
9. Alembic migration 202 upgrade + downgrade round-trip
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
from sqlalchemy import BigInteger, Table, create_engine, inspect
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.collaboration_note import CollaborationNote, CollaborationNoteScopeType
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.invoice import InvoiceApplication
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.outbound_notification_job import OutboundNotificationJob
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import DELIVERY, FINANCE, PRESALES, SALES, SALES_DIRECTOR
from app.schemas.collaboration_note import (
    CollaborationNoteEntityType,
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
        OutboundNotificationJob.__table__,
        CollaborationNote.__table__,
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
    db.add_all([customer, other_team_customer])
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

    # Seed formal customer activities (2 on journey1, 4 on customer without journey)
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


def test_deal_note_shared_between_opportunity_journey_and_readonly_contract() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # Presales (EDIT collaborator) creates deal note via Opportunity drawer
    created = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="OPPORTUNITY",
            entity_id=data["opp1"].public_id,
            title="竞争攻防与信创交付底线",
            content="## 一、买方决策链\n- **张明远（CTO）**：最在意麒麟 V10 + 达梦高可用切换耗时 ≤30s",
            expected_version=0,
        ),
    )
    assert created.exists is True
    assert created.version == 1
    assert created.scope_type == CollaborationNoteScopeType.DEAL_JOURNEY
    assert created.can_edit is True
    assert created.updated_by is not None and created.updated_by.name == "周敏"

    # Sales opens Deal Journey drawer -> sees the exact same note and appends content -> v2
    via_journey = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert via_journey.public_id == created.public_id
    assert via_journey.version == 1
    assert via_journey.shared_scope_label == "与主商机 SJ-2026-108 共用"
    assert via_journey.can_edit is True

    updated = svc.save_note(
        db,
        team_id=1,
        current_user=data["delivery_followup"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title=via_journey.title,
            content=f"{via_journey.content}\n\n## 二、签约交付交接清单\n- [x] 确认客户内网无公网出口",
            expected_version=1,
        ),
    )
    assert updated.public_id == created.public_id
    assert updated.version == 2
    assert updated.updated_by is not None and updated.updated_by.name == "李航"

    # Finance opens Contract drawer -> reads the exact same v2 note strictly read-only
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
    assert via_contract.scope_badge == "来自所属旅程 · 只读"
    assert "只读" in (via_contract.readonly_reason or "")

    # Even Director or Sales Owner CANNOT write via entity_type=CONTRACT (hard 403 guardrail)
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

    # Contract amount & status untouched; zero customer activities or Feishu outbound jobs created
    contract = db.query(Contract).filter(Contract.id == data["contract1"].id).one()
    assert contract.total_amount == Decimal("860000.00")
    assert contract.status == ContractStatus.PENDING_REVIEW
    assert db.query(CustomerActivity).count() == 6
    assert db.query(OutboundNotificationJob).count() == 0
    customer = db.query(Customer).filter(Customer.id == data["customer"].id).one()
    assert customer.last_modified_time == data["initial_customer_modified"]


def test_customer_long_term_note_and_deal_notes_overview_are_isolated() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # Create customer long-term note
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

    # Create two deal notes under the same customer
    deal1 = svc.save_note(
        db,
        team_id=1,
        current_user=data["sales"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="竞争攻防与信创交付底线",
            content="## 攻防要点\n- 守住 86 万年框",
            expected_version=0,
        ),
    )
    deal2 = svc.save_note(
        db,
        team_id=1,
        current_user=data["director"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey2"].public_id,
            title="2025 测试环境试点复盘",
            content="- 试点周期 3 周，交付验收顺利",
            expected_version=0,
        ),
    )

    overview = svc.get_customer_overview(
        db,
        team_id=1,
        current_user=data["sales"],
        customer_public_id=data["customer"].public_id,
    )
    assert overview.customer_note.exists is True
    assert overview.customer_note.public_id == cust_note.public_id
    assert overview.customer_note.title == "华宇智算采购偏好与合作注意事项"
    assert len(overview.deal_notes) == 2
    assert {item.public_id for item in overview.deal_notes} == {deal1.public_id, deal2.public_id}
    stage_by_journey = {item.deal_journey_public_id: item.journey_stage_label for item in overview.deal_notes}
    assert stage_by_journey[data["journey1"].public_id] == "签约中"
    assert stage_by_journey[data["journey2"].public_id] == "已完成"
    assert overview.existing_note_count == 3


def test_q4a_strict_edit_permissions_and_cross_team_isolation() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # 1. VIEW collaborator can read but cannot edit customer or deal note
    view_note = svc.get_note(
        db,
        team_id=1,
        current_user=data["viewer_collab"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert view_note.can_edit is False
    assert "仅查看" in (view_note.readonly_reason or "")
    with pytest.raises(HTTPException) as exc_view:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["viewer_collab"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="试图写入",
                content="无权限内容",
                expected_version=0,
            ),
        )
    assert exc_view.value.status_code == 403

    # 2. Q4=A: Delivery role with customer:follow_up:all but NOT added as collaborator is READ-ONLY
    dlv_non = svc.get_note(
        db,
        team_id=1,
        current_user=data["delivery_non_collab"],
        entity_type="DEAL_JOURNEY",
        entity_id=data["journey1"].public_id,
    )
    assert dlv_non.can_edit is False
    with pytest.raises(HTTPException) as exc_dlv:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["delivery_non_collab"],
            payload=CollaborationNoteSaveRequest(
                entity_type="CUSTOMER",
                entity_id=data["customer"].public_id,
                title="未加协作的交付",
                content="按 Q4=A 应拒绝",
                expected_version=0,
            ),
        )
    assert exc_dlv.value.status_code == 403

    # 3. FOLLOW_UP collaborator CAN edit both deal note and customer long-term note
    dlv_collab = svc.get_note(
        db,
        team_id=1,
        current_user=data["delivery_followup"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    assert dlv_collab.can_edit is True

    # 4. Finance without collaborator role is read-only
    fin_note = svc.get_note(
        db,
        team_id=1,
        current_user=data["finance"],
        entity_type="CUSTOMER",
        entity_id=data["customer"].public_id,
    )
    assert fin_note.can_edit is False

    # 5. Outsider without view permission gets 403
    with pytest.raises(HTTPException) as exc_out:
        svc.get_note(
            db,
            team_id=1,
            current_user=data["outsider"],
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
        )
    assert exc_out.value.status_code == 403

    # 6. Cross-team user gets 404 (never leaks existence)
    cross_team_targets: tuple[tuple[CollaborationNoteEntityType, str], ...] = (
        ("CUSTOMER", data["customer"].public_id),
        ("DEAL_JOURNEY", data["journey1"].public_id),
        ("OPPORTUNITY", data["opp1"].public_id),
        ("CONTRACT", str(data["contract1"].id)),
    )
    for entity_type, entity_id in cross_team_targets:
        with pytest.raises(HTTPException) as exc_team:
            svc.get_note(
                db,
                team_id=2,
                current_user=data["other_team_user"],
                entity_type=entity_type,
                entity_id=entity_id,
            )
        assert exc_team.value.status_code == 404


def test_optimistic_lock_conflict_for_first_create_and_concurrent_update() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # User A saves v0 -> v1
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

    # User B also opened at v0 and tries to save -> 409 NOTE_VERSION_CONFLICT with latest_note v1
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

    # Bump version to v6 to mirror acceptance scenario (v6 -> v7 -> conflict -> merge v8)
    note_row = db.query(CollaborationNote).filter(CollaborationNote.public_id == v1.public_id).one()
    note_row.version = 6
    db.commit()

    # Delivery (李航) saves v6 -> v7 first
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

    # Presales (周敏) still holds stale v6 -> blocked with 409 carrying full v7 snapshot
    with pytest.raises(HTTPException) as exc_v6:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["presales_edit"],
            payload=CollaborationNoteSaveRequest(
                entity_type="DEAL_JOURNEY",
                entity_id=data["journey1"].public_id,
                title="竞争攻防与信创交付底线",
                content="## 竞品攻防\n- 守住 86 万年框",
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

    # Presales merges and saves based on v7 -> succeeds as v8
    v8 = svc.save_note(
        db,
        team_id=1,
        current_user=data["presales_edit"],
        payload=CollaborationNoteSaveRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=data["journey1"].public_id,
            title="竞争攻防与信创交付底线",
            content="## 竞品攻防\n- 守住 86 万年框\n\n## 交付要求\n- 客户内网无公网出口，需离线镜像包（李航已确认）",
            expected_version=7,
        ),
    )
    assert v8.version == 8
    assert "守住 86 万年框" in v8.content
    assert "离线镜像包" in v8.content


def test_orphan_opportunity_returns_explicit_unavailable_and_blocks_write() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    resp = svc.get_note(
        db,
        team_id=1,
        current_user=data["sales"],
        entity_type="OPPORTUNITY",
        entity_id=data["opp_orphan"].public_id,
        include_recent_activities=True,
    )
    assert resp.available is False
    assert resp.can_edit is False
    assert resp.unavailable_reason == "该商机尚未关联业务旅程，关联后可使用大单协作笔记"
    assert len(resp.recent_activities) == 5

    with pytest.raises(HTTPException) as exc:
        svc.save_note(
            db,
            team_id=1,
            current_user=data["sales"],
            payload=CollaborationNoteSaveRequest(
                entity_type="OPPORTUNITY",
                entity_id=data["opp_orphan"].public_id,
                title="孤立商机笔记",
                content="不应自动创建旅程",
                expected_version=0,
            ),
        )
    assert exc.value.status_code == 400
    assert db.query(CustomerDealJourney).count() == 3


def test_recent_formal_activities_journey_first_and_opportunity_only_owner_no_403() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # Journey1 has 2 journey activities + 4 customer activities -> returns 5 total (2 journey first + 3 customer)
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

    # T2: User with ONLY opportunity:view:own / opportunity:edit:own still gets recent activities without 403
    opp_only_resp = svc.get_note(
        db,
        team_id=1,
        current_user=data["opp_only_owner"],
        entity_type="OPPORTUNITY",
        entity_id=data["opp_owned_by_8"].public_id,
        include_recent_activities=True,
    )
    assert opp_only_resp.can_edit is True
    assert len(opp_only_resp.recent_activities) == 5


def test_blank_note_rejected_and_empty_title_auto_derived() -> None:
    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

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


def test_migration_202_upgrade_and_downgrade_roundtrip() -> None:
    migration_path = (
        Path(__file__).resolve().parents[2] / "migrations" / "versions" / "202_collaboration_notes.py"
    )
    spec = importlib.util.spec_from_file_location("mig_202_collaboration_notes", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for table in [User.__table__, Customer.__table__, CustomerDealJourney.__table__]:
            conn.execute(CreateTable(cast("Table", table)))

        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()
            insp = inspect(conn)
            assert "crm_collaboration_notes" in insp.get_table_names()
            indexes = {idx["name"] for idx in insp.get_indexes("crm_collaboration_notes")}
            assert "ix_crm_collaboration_notes_public_id" in indexes
            assert "idx_collab_note_team_customer" in indexes
            assert "idx_collab_note_team_journey" in indexes
            # Idempotent re-run does not error
            module.upgrade()
            module.downgrade()
            assert "crm_collaboration_notes" not in inspect(conn).get_table_names()


def test_concurrent_v0_integrity_error_converts_to_409_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.crud.collaboration_note import collaboration_note_crud

    db = _make_session()
    data = _seed_workspace(db)
    svc = CollaborationNoteService()

    # Winner already created v1 in DB, but loser's initial get_by_scope returns None (TOCTOU race)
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
    assert IntegrityError is not None


def test_fastapi_routes_and_409_conflict_http_contract() -> None:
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

    # 1. Empty state GET with recent activities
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
    assert len(body_empty["recent_activities"]) == 5

    # 2. Save v0 -> v1
    r_save = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "OPPORTUNITY",
            "entity_id": data["opp1"].public_id,
            "title": "攻防底线",
            "content": "## 核心顾虑\n- 麒麟 V10 适配",
            "expected_version": 0,
        },
    )
    assert r_save.status_code == 200
    assert r_save.json()["version"] == 1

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

    # 4. Contract write rejected with 403
    r_contract_write = client.put(
        "/api/v1/collaboration-notes",
        json={
            "entity_type": "CONTRACT",
            "entity_id": str(data["contract1"].id),
            "title": "非法修改",
            "content": "禁止",
            "expected_version": 1,
        },
    )
    assert r_contract_write.status_code == 403

    # 5. Customer overview endpoint
    active_user["user"] = data["sales"]
    r_overview = client.get(f"/api/v1/collaboration-notes/customer/{data['customer'].public_id}/overview")
    assert r_overview.status_code == 200
    ov = r_overview.json()
    assert ov["customer_note"]["exists"] is False
    assert len(ov["deal_notes"]) == 1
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

    # Save with stale expected_version=99 -> conditional UPDATE returns False -> must rollback BEFORE re-querying!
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
