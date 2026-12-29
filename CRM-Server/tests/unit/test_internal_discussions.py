# ruff: noqa: RUF001 -- Chinese CRM copy and fixtures use native punctuation.
"""Unit and API tests for CRM-324 internal discussions, 3-tier @mentions,
one-click collaborator grants, redaction, Q2A-Q5A semantics, and Feishu dispatch.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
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

from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.internal_discussion import (
    DiscussionNotification,
    InternalDiscussion,
)
from app.models.oauth import OAuthProviderConfig, UserOAuthAccount
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.outbound_notification_job import (
    OutboundNotificationEventType,
    OutboundNotificationJob,
)
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import DELIVERY, FINANCE, PRESALES, SALES, SALES_DIRECTOR
from app.schemas.internal_discussion import (
    DiscussionCreateRequest,
    DiscussionUpdateRequest,
    RedactedReplyCreateRequest,
)
from app.services.feishu_notification import FeishuNotificationService
from app.services.internal_discussion_service import InternalDiscussionService
from app.services.outbound_notification_job_service import OutboundNotificationJobService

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
        InternalDiscussion.__table__,
        DiscussionNotification.__table__,
        OutboundNotificationJob.__table__,
        OAuthProviderConfig.__table__,
        UserOAuthAccount.__table__,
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
    team2 = Team(id=2, name="华南团队", code="T2", owner_id=8)
    db.add_all([team1, team2])

    sales = User(id=1, password_hash="x", name="陈思远", email="sales@example.com", status=UserStatus.ACTIVE)
    presales_collab = User(id=2, password_hash="x", name="周敏", email="pre1@example.com", status=UserStatus.ACTIVE)
    director = User(id=3, password_hash="x", name="林知微", email="dir@example.com", status=UserStatus.ACTIVE)
    legal = User(id=4, password_hash="x", name="赵凯", email="legal@example.com", status=UserStatus.ACTIVE)
    presales_non_collab = User(
        id=5, password_hash="x", name="王丽", email="pre2@example.com", status=UserStatus.ACTIVE
    )
    delivery = User(id=6, password_hash="x", name="李航", email="dlv@example.com", status=UserStatus.ACTIVE)
    finance = User(id=7, password_hash="x", name="许晴", email="fin@example.com", status=UserStatus.ACTIVE)
    other_team_user = User(id=8, password_hash="x", name="跨团队甲", email="t2@example.com", status=UserStatus.ACTIVE)
    outsider = User(id=9, password_hash="x", name="旁观者", email="out@example.com", status=UserStatus.ACTIVE)
    db.add_all(
        [sales, presales_collab, director, legal, presales_non_collab, delivery, finance, other_team_user, outsider]
    )
    db.flush()

    for u in [sales, presales_collab, director, legal, presales_non_collab, delivery, finance, outsider]:
        db.add(UserTeam(user_id=u.id, team_id=1))
    db.add(UserTeam(user_id=other_team_user.id, team_id=2))
    db.flush()

    _grant_role(
        db,
        team_id=1,
        user=sales,
        role_name="销售经理",
        template_key=SALES,
        codes=("customer:view:own", "customer:member_manage:own", "opportunity:view:own", "contract:view:own"),
    )
    _grant_role(
        db,
        team_id=1,
        user=presales_collab,
        role_name="售前",
        template_key=PRESALES,
        codes=("customer:view:all", "opportunity:view:all"),
    )
    _grant_role(
        db,
        team_id=1,
        user=director,
        role_name="销售总监",
        template_key=SALES_DIRECTOR,
        codes=(
            "customer:view:all",
            "customer:member_manage:all",
            "opportunity:view:all",
            "contract:view:all",
        ),
    )
    _grant_role(
        db,
        team_id=1,
        user=legal,
        role_name="法务",
        template_key=None,
        codes=("customer:view:own",),
    )
    _grant_role(
        db,
        team_id=1,
        user=presales_non_collab,
        role_name="售前专家",
        template_key=PRESALES,
        codes=("customer:view:all", "opportunity:view:all"),
    )
    _grant_role(
        db,
        team_id=1,
        user=delivery,
        role_name="交付经理",
        template_key=DELIVERY,
        codes=("customer:view:all",),
    )
    _grant_role(
        db,
        team_id=1,
        user=finance,
        role_name="财务",
        template_key=FINANCE,
        codes=("customer:view:all", "contract:view:all"),
    )
    _grant_role(
        db,
        team_id=1,
        user=outsider,
        role_name="法务助理",
        template_key=None,
        codes=(),
    )
    _grant_role(
        db,
        team_id=2,
        user=other_team_user,
        role_name="销售总监",
        template_key=SALES_DIRECTOR,
        codes=("customer:view:all", "opportunity:view:all", "contract:view:all"),
    )

    customer = Customer(
        id=101,
        public_id="cus_11111111111111111111111111111111",
        team_id=1,
        account_name="华宇智算科技有限公司",
        city="杭州",
        status=0,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    db.add(customer)
    db.flush()

    # 周敏 is existing FOLLOW_UP collaborator on 华宇智算
    member_zhou = CustomerMember(
        team_id=1,
        customer_id=customer.id,
        user_id=str(presales_collab.id),
        member_role="PRESALES",
        access_level="FOLLOW_UP",
        is_active=True,
        created_by=str(sales.id),
    )
    db.add(member_zhou)
    db.flush()

    journey = CustomerDealJourney(
        id=201,
        public_id="djy_22222222222222222222222222222222",
        team_id=1,
        customer_id=customer.id,
        name="华宇智算 · 私有化平台首购业务旅程",
        status=DealJourneyStatus.ACTIVE,
        created_time=now,
        updated_time=now,
    )
    db.add(journey)
    db.flush()

    opp = Opportunity(
        id=301,
        public_id="opp_33333333333333333333333333333333",
        team_id=1,
        opportunity_number="SJ-2026-108",
        opportunity_name="私有化平台首购（350 坐席）",
        customer_id=customer.id,
        deal_journey_id=journey.id,
        total_amount=Decimal("860000.00"),
        user_count=350,
        unit_price=Decimal("2457.14"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2027, 1, 15),
        status=OpportunityStatus.FOLLOWING.value,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    db.add(opp)
    db.flush()
    journey.primary_opportunity_id = opp.id

    contract = Contract(
        id=401,
        team_id=1,
        contract_number="HT-2026-114",
        contract_name="华宇智算年度采购合同",
        customer_id=customer.id,
        opportunity_id=opp.id,
        deal_journey_id=journey.id,
        user_count=350,
        total_amount=Decimal("860000.00"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        standard_unit_price=Decimal("2457.14"),
        status=ContractStatus.PENDING_REVIEW,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        created_time=now,
        last_modified_time=now,
    )
    db.add(contract)
    db.commit()

    return {
        "sales": sales,
        "presales_collab": presales_collab,
        "director": director,
        "legal": legal,
        "presales_non_collab": presales_non_collab,
        "delivery": delivery,
        "finance": finance,
        "other_team_user": other_team_user,
        "outsider": outsider,
        "customer": customer,
        "journey": journey,
        "opp": opp,
        "contract": contract,
    }


def _service() -> InternalDiscussionService:
    svc = InternalDiscussionService()
    svc._kick_jobs = lambda _reqs: None  # type: ignore[method-assign]
    return svc


def test_migration_201_upgrade_and_downgrade_sqlite() -> None:
    migration_path = (
        Path(__file__).resolve().parents[2] / "migrations" / "versions" / "201_internal_discussions.py"
    )
    spec = importlib.util.spec_from_file_location("m201", migration_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "201_internal_discussions"
    assert module.down_revision == "200_todo_hub_collaboration_and_reminders"
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for table in [
            User.__table__,
            Customer.__table__,
            CustomerDealJourney.__table__,
            OutboundNotificationJob.__table__,
        ]:
            conn.execute(CreateTable(cast("Table", table)))

        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()

        names = set(inspect(conn).get_table_names())
        assert "crm_internal_discussions" in names
        assert "crm_discussion_notifications" in names

        # Verify discussion_notify passes check constraint
        conn.exec_driver_sql(
            "INSERT INTO crm_outbound_notification_jobs "
            "(public_id, team_id, event_type, idempotency_key, business_type, business_id, "
            "recipient_user_ids, status, attempt_count, created_time, updated_time) "
            "VALUES ('onj_test1', 1, 'discussion_notify', 'k1', 'CONTRACT', 401, '[4]', 'QUEUED', 0, "
            "'2026-12-28 10:00:00', '2026-12-28 10:00:00')"
        )
        # Verify CRM-319 todo_assigned also remains valid after upgrade
        conn.exec_driver_sql(
            "INSERT INTO crm_outbound_notification_jobs "
            "(public_id, team_id, event_type, idempotency_key, business_type, business_id, "
            "recipient_user_ids, status, attempt_count, created_time, updated_time) "
            "VALUES ('onj_test2', 1, 'todo_assigned', 'k2', 'FOLLOW_UP_TASK', 901, '[4]', 'QUEUED', 0, "
            "'2026-12-28 10:00:00', '2026-12-28 10:00:00')"
        )

        with Operations.context(ctx):
            module.downgrade()

        names_after = set(inspect(conn).get_table_names())
        assert "crm_internal_discussions" not in names_after
        assert "crm_discussion_notifications" not in names_after


def test_three_tier_mention_candidates_for_contract() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    res = svc.list_mention_candidates(
        db,
        team_id=1,
        current_user=w["sales"],
        entity_type="CONTRACT",
        entity_id=str(w["contract"].id),
    )

    assert res.can_grant_collaborator is True
    assert res.customer_name == "华宇智算科技有限公司"

    tier1_ids = [c.user_id for c in res.customer_team]
    tier2_ids = [c.user_id for c in res.authorized_team]
    tier3_ids = [c.user_id for c in res.unauthorized_team]

    # 周敏 is active CustomerMember -> Group 1
    assert tier1_ids == [w["presales_collab"].id]
    assert res.customer_team[0].access_label == "有权看本单"

    # 林知微 (director) & 许晴 (finance) have contract:view:all -> Group 2
    assert set(tier2_ids) == {w["director"].id, w["finance"].id}
    assert all(c.access_label == "全团队可见" for c in res.authorized_team)

    # 赵凯 (legal), 王丽 (presales non-collab), 李航 (delivery), 旁观者 -> Group 3
    assert {w["legal"].id, w["presales_non_collab"].id, w["delivery"].id}.issubset(set(tier3_ids))
    assert all(c.access_label == "无单据查看权" and c.can_be_granted_collaborator for c in res.unauthorized_team)
    # Current user (sales) and other team user MUST NOT appear
    all_ids = set(tier1_ids) | set(tier2_ids) | set(tier3_ids)
    assert w["sales"].id not in all_ids
    assert w["other_team_user"].id not in all_ids

    # Keyword search works
    filtered = svc.list_mention_candidates(
        db,
        team_id=1,
        current_user=w["sales"],
        entity_type="CONTRACT",
        entity_id=str(w["contract"].id),
        query="法务",
    )
    assert {c.user_id for c in filtered.unauthorized_team} == {w["legal"].id, w["outsider"].id}


def test_journey_aggregate_q2a_filters_contract_discussions_strictly() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Create 1 journey discussion, 1 opp discussion, 1 contract discussion
    svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="DEAL_JOURNEY",
            entity_id=w["journey"].public_id,
            content="旅程总体推进节奏确认",
        ),
    )
    svc.create_discussion(
        db,
        team_id=1,
        current_user=w["presales_collab"],
        payload=DiscussionCreateRequest(
            entity_type="OPPORTUNITY",
            entity_id=w["opp"].public_id,
            content="@陈思远 首期验收把高可用切换压测写进附件",
            mentioned_user_ids=[w["sales"].id],
        ),
    )
    svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="合同金额 86 万，第 4 条违约金上限 15%",
        ),
    )

    # 王丽 (presales_non_collab) has customer:view:all + opportunity:view:all, NO contract:view:*
    pre_view = svc.list_discussions(
        db,
        team_id=1,
        current_user=w["presales_non_collab"],
        entity_type="DEAL_JOURNEY",
        entity_id=w["journey"].public_id,
    )
    assert "contract" not in pre_view.available_scopes
    assert pre_view.available_scopes == ["all", "journey", "opportunity"]
    assert pre_view.counts.all == 2
    assert pre_view.counts.contract == 0
    assert all(item.entity_type != "CONTRACT" for item in pre_view.items)
    assert all(t.entity_type != "CONTRACT" for t in pre_view.attachable_targets)

    # 许晴 (finance) has customer:view:all + contract:view:all, NO opportunity:view:*
    fin_view = svc.list_discussions(
        db,
        team_id=1,
        current_user=w["finance"],
        entity_type="DEAL_JOURNEY",
        entity_id=w["journey"].public_id,
    )
    assert "opportunity" not in fin_view.available_scopes
    assert "contract" in fin_view.available_scopes
    assert fin_view.counts.all == 2
    assert all(item.entity_type != "OPPORTUNITY" for item in fin_view.items)

    # 周敏 (presales_collab, active CustomerMember) sees ALL 3 scopes including contract
    collab_view = svc.list_discussions(
        db,
        team_id=1,
        current_user=w["presales_collab"],
        entity_type="DEAL_JOURNEY",
        entity_id=w["journey"].public_id,
    )
    assert collab_view.available_scopes == ["all", "journey", "opportunity", "contract"]
    assert collab_view.counts.all == 3
    assert collab_view.counts.journey == 1
    assert collab_view.counts.opportunity == 1
    assert collab_view.counts.contract == 1

    # Scope filter 'opportunity' returns only opp discussion with source badge
    opp_only = svc.list_discussions(
        db,
        team_id=1,
        current_user=w["sales"],
        entity_type="DEAL_JOURNEY",
        entity_id=w["journey"].public_id,
        scope="opportunity",
    )
    assert len(opp_only.items) == 1
    assert opp_only.items[0].source_badge is not None
    assert "SJ-2026-108" in opp_only.items[0].source_badge.short_label


def test_one_click_grant_collaborator_q5a_and_no_downgrade() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Unauthorized user (presales_collab) CANNOT grant collaborator
    with pytest.raises(HTTPException) as exc:
        svc.create_discussion(
            db,
            team_id=1,
            current_user=w["presales_collab"],
            payload=DiscussionCreateRequest(
                entity_type="CONTRACT",
                entity_id=str(w["contract"].id),
                content="@赵凯 看看合同",
                mentioned_user_ids=[w["legal"].id],
                grant_collaborator_user_ids=[w["legal"].id],
            ),
        )
    assert exc.value.status_code == 403

    # Sales owner grants 赵凯 (legal -> OTHER) + 李航 (delivery -> DELIVERY) + attempts existing 周敏 (FOLLOW_UP) & self
    res = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="@赵凯 @李航 @周敏 请核对交付与法务条款",
            mentioned_user_ids=[w["legal"].id, w["delivery"].id, w["presales_collab"].id],
            grant_collaborator_user_ids=[
                w["legal"].id,
                w["delivery"].id,
                w["presales_collab"].id,
                w["sales"].id,
            ],
        ),
    )

    assert set(res.granted_collaborator_user_ids) == {w["legal"].id, w["delivery"].id}

    legal_member = (
        db.query(CustomerMember)
        .filter(CustomerMember.customer_id == w["customer"].id, CustomerMember.user_id == str(w["legal"].id))
        .first()
    )
    assert legal_member is not None
    assert legal_member.access_level == "VIEW"
    assert legal_member.member_role == "OTHER"

    dlv_member = (
        db.query(CustomerMember)
        .filter(CustomerMember.customer_id == w["customer"].id, CustomerMember.user_id == str(w["delivery"].id))
        .first()
    )
    assert dlv_member is not None
    assert dlv_member.access_level == "VIEW"
    assert dlv_member.member_role == "DELIVERY"

    # Existing FOLLOW_UP member 周敏 was NOT downgraded to VIEW
    zhou_member = (
        db.query(CustomerMember)
        .filter(CustomerMember.customer_id == w["customer"].id, CustomerMember.user_id == str(w["presales_collab"].id))
        .first()
    )
    assert zhou_member is not None
    assert zhou_member.access_level == "FOLLOW_UP"

    # Customer owner never gets a duplicate CustomerMember row
    owner_member = (
        db.query(CustomerMember)
        .filter(CustomerMember.customer_id == w["customer"].id, CustomerMember.user_id == str(w["sales"].id))
        .first()
    )
    assert owner_member is None

    # 赵凯 now resolves to FULL contract access!
    resolved = svc.resolve_discussion(
        db, team_id=1, current_user=w["legal"], public_id=res.item.public_id
    )
    assert resolved.access_mode == "full"
    assert resolved.open_target is not None
    assert resolved.open_target.contract_id == w["contract"].id

    # Outbound job sent authorized mode for all 3 recipients
    jobs = db.query(OutboundNotificationJob).all()
    assert len(jobs) == 1
    assert jobs[0].event_type == OutboundNotificationEventType.DISCUSSION_NOTIFY
    assert jobs[0].payload_json["mode"] == "authorized"
    assert set(jobs[0].recipient_user_ids) == {w["legal"].id, w["delivery"].id, w["presales_collab"].id}


def test_redacted_flow_q3a_zero_leak_revocation_and_reply_sync() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Another unrelated discussion on the same contract (must NOT leak to legal in Q3=A!)
    other_disc = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="机密报价底线：折后价 78 万",
        ),
    )

    # Sales mentions 赵凯 WITHOUT granting collaborator
    created = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="@赵凯 客户要求第 4 条违约金上限 15%，能不能接？",
            mentioned_user_ids=[w["legal"].id],
            grant_collaborator_user_ids=[],
        ),
    )

    # 1. Check outbound job payload has ZERO contract number/name/amount
    jobs = db.query(OutboundNotificationJob).all()
    assert len(jobs) == 1
    job_payload_str = json.dumps(jobs[0].payload_json, ensure_ascii=False)
    assert jobs[0].payload_json["mode"] == "redacted"
    assert "HT-2026-114" not in job_payload_str
    assert "华宇智算年度采购合同" not in job_payload_str
    assert "860000" not in job_payload_str
    assert "华宇智算科技有限公司" in job_payload_str

    # 2. Check inbox for 赵凯 is redacted and leak-free
    inbox = svc.list_inbox(db, team_id=1, current_user=w["legal"], filter_mode="unread")
    assert inbox.unread_count == 1
    assert len(inbox.items) == 1
    entry = inbox.items[0]
    assert entry.access_mode == "redacted"
    assert entry.source_badge == "合同 · 脱敏摘要"
    assert entry.action_label == "脱敏回复"
    assert entry.open_target is None
    inbox_json = entry.model_dump_json()
    assert "HT-2026-114" not in inbox_json
    assert "华宇智算年度采购合同" not in inbox_json

    # 3. Outsider (not mentioned, no contract access) gets 403 on resolve & redacted-reply
    with pytest.raises(HTTPException) as exc1:
        svc.resolve_discussion(db, team_id=1, current_user=w["outsider"], public_id=created.item.public_id)
    assert exc1.value.status_code == 403

    with pytest.raises(HTTPException) as exc2:
        svc.create_redacted_reply(
            db,
            team_id=1,
            current_user=w["outsider"],
            public_id=created.item.public_id,
            payload=RedactedReplyCreateRequest(content="偷看测试"),
        )
    assert exc2.value.status_code == 403

    # Also legal CANNOT resolve the OTHER unrelated discussion on the same contract (Q3=A!)
    with pytest.raises(HTTPException) as exc3:
        svc.resolve_discussion(db, team_id=1, current_user=w["legal"], public_id=other_disc.item.public_id)
    assert exc3.value.status_code == 403

    # 4. Legal resolves the mentioned thread -> gets redacted_thread (marks notification read)
    resolved = svc.resolve_discussion(db, team_id=1, current_user=w["legal"], public_id=created.item.public_id)
    assert resolved.access_mode == "redacted"
    assert resolved.open_target is None
    assert resolved.redacted_thread is not None
    assert resolved.redacted_thread.customer_name == "华宇智算科技有限公司"
    assert "78 万" not in resolved.model_dump_json()
    assert "HT-2026-114" not in resolved.model_dump_json()
    # CRM-332: opening/resolving a thread NEVER clears @me badge; only replying or clicking 已处理 does
    assert svc.get_unread_count(db, team_id=1, current_user=w["legal"]).unread_count == 1

    # 5. Legal submits redacted reply -> syncs back into original contract discussion stream + notifies sales
    replied = svc.create_redacted_reply(
        db,
        team_id=1,
        current_user=w["legal"],
        public_id=created.item.public_id,
        payload=RedactedReplyCreateRequest(content="建议违约金上限压在 10%，且仅限年度服务费基数。"),
    )
    assert len(replied.thread.replies) == 1
    assert svc.get_unread_count(db, team_id=1, current_user=w["legal"]).unread_count == 0

    contract_list = svc.list_discussions(
        db,
        team_id=1,
        current_user=w["sales"],
        entity_type="CONTRACT",
        entity_id=str(w["contract"].id),
    )
    target_root = next(i for i in contract_list.items if i.public_id == created.item.public_id)
    assert len(target_root.replies) == 1
    assert "10%" in target_root.replies[0].content

    # Sales received 1 REPLY unread notification with FULL access
    sales_inbox = svc.list_inbox(db, team_id=1, current_user=w["sales"], filter_mode="unread")
    assert sales_inbox.unread_count == 1
    assert sales_inbox.items[0].notification_type == "REPLY"
    assert sales_inbox.items[0].access_mode == "full"
    assert sales_inbox.items[0].open_target is not None
    assert sales_inbox.items[0].open_target.contract_id == w["contract"].id

    # 6. Real-time downgrade on collaborator revocation (CRM-302):
    # Mention 周敏 (currently collaborator -> full inbox item), then deactivate 周敏 -> immediately redacted!
    for_zhou = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="@周敏 确认合同交付附件",
            mentioned_user_ids=[w["presales_collab"].id],
        ),
    )
    before_revoke = svc.list_inbox(db, team_id=1, current_user=w["presales_collab"], filter_mode="unread")
    assert before_revoke.items[0].access_mode == "full"

    member_row = (
        db.query(CustomerMember)
        .filter(
            CustomerMember.customer_id == w["customer"].id,
            CustomerMember.user_id == str(w["presales_collab"].id),
        )
        .one()
    )
    member_row.is_active = False
    db.commit()

    after_revoke = svc.list_inbox(db, team_id=1, current_user=w["presales_collab"], filter_mode="unread")
    assert after_revoke.items[0].access_mode == "redacted"
    assert after_revoke.items[0].open_target is None
    after_resolve = svc.resolve_discussion(
        db, team_id=1, current_user=w["presales_collab"], public_id=for_zhou.item.public_id
    )
    assert after_resolve.access_mode == "redacted"


def test_single_layer_reply_dedup_edit_delete_q4a_and_no_activity_contamination() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Customer discussion must NOT touch crm_customer_activities
    root_res = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CUSTOMER",
            entity_id=w["customer"].public_id,
            content="@周敏 客户希望下周一演示高可用方案",
            mentioned_user_ids=[w["presales_collab"].id, w["sales"].id],  # self mention must be ignored
        ),
    )
    assert db.query(CustomerActivity).count() == 0
    assert svc.get_unread_count(db, team_id=1, current_user=w["sales"]).unread_count == 0
    assert svc.get_unread_count(db, team_id=1, current_user=w["presales_collab"]).unread_count == 1

    # Reply that BOTH replies to sales AND mentions sales -> strictly 1 notification (MENTION), 1 outbound job!
    reply_res = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["presales_collab"],
        payload=DiscussionCreateRequest(
            entity_type="CUSTOMER",
            entity_id=w["customer"].public_id,
            parent_public_id=root_res.item.public_id,
            content="@陈思远 收到，我已准备好压测报告",
            mentioned_user_ids=[w["sales"].id],
        ),
    )
    sales_notifs = (
        db.query(DiscussionNotification)
        .filter(
            DiscussionNotification.discussion_id
            == db.query(InternalDiscussion.id)
            .filter(InternalDiscussion.public_id == reply_res.item.public_id)
            .scalar(),
            DiscussionNotification.recipient_user_id == w["sales"].id,
        )
        .all()
    )
    assert len(sales_notifs) == 1
    assert sales_notifs[0].notification_type == "MENTION"

    # Single-layer reply enforcement: replying to a reply -> 400
    with pytest.raises(HTTPException) as exc_nest:
        svc.create_discussion(
            db,
            team_id=1,
            current_user=w["sales"],
            payload=DiscussionCreateRequest(
                entity_type="CUSTOMER",
                entity_id=w["customer"].public_id,
                parent_public_id=reply_res.item.public_id,
                content="嵌套回复应该被拒绝",
            ),
        )
    assert exc_nest.value.status_code == 400

    jobs_before_edit = db.query(OutboundNotificationJob).count()

    # Non-author cannot edit or delete
    with pytest.raises(HTTPException) as exc_edit:
        svc.update_discussion(
            db,
            team_id=1,
            current_user=w["presales_collab"],
            public_id=root_res.item.public_id,
            payload=DiscussionUpdateRequest(content="越权修改"),
        )
    assert exc_edit.value.status_code == 403

    # Author edit updates content, marks is_edited, creates ZERO new outbound jobs
    edited = svc.update_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        public_id=root_res.item.public_id,
        payload=DiscussionUpdateRequest(content="@周敏 客户希望下周二演示高可用方案"),
    )
    assert edited.is_edited is True
    assert "下周二" in edited.content
    assert db.query(OutboundNotificationJob).count() == jobs_before_edit

    # Q4=A: Delete root with replies -> placeholder, reply preserved, ZERO new outbound jobs
    del_root = svc.delete_discussion(
        db, team_id=1, current_user=w["sales"], public_id=root_res.item.public_id
    )
    assert del_root.mode == "placeholder"
    assert db.query(OutboundNotificationJob).count() == jobs_before_edit

    after_del = svc.list_discussions(
        db, team_id=1, current_user=w["sales"], entity_type="CUSTOMER", entity_id=w["customer"].public_id
    )
    assert len(after_del.items) == 1
    assert after_del.items[0].is_deleted is True
    assert after_del.items[0].content == ""
    assert len(after_del.items[0].replies) == 1

    # Delete the last reply -> cleans up reply AND orphaned placeholder root
    del_reply = svc.delete_discussion(
        db, team_id=1, current_user=w["presales_collab"], public_id=reply_res.item.public_id
    )
    assert del_reply.mode == "removed"
    empty_list = svc.list_discussions(
        db, team_id=1, current_user=w["sales"], entity_type="CUSTOMER", entity_id=w["customer"].public_id
    )
    assert empty_list.items == []

    # Delete root without replies -> directly removed
    solo = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CUSTOMER",
            entity_id=w["customer"].public_id,
            content="仅自己可见的一条备忘",
        ),
    )
    del_solo = svc.delete_discussion(db, team_id=1, current_user=w["sales"], public_id=solo.item.public_id)
    assert del_solo.mode == "removed"
    assert db.query(CustomerActivity).count() == 0


def test_cross_team_isolation_and_feishu_cards_and_silent_degradation() -> None:
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Cross-team user cannot list or mention team 1 entities
    with pytest.raises(HTTPException) as exc_team:
        svc.list_discussions(
            db,
            team_id=2,
            current_user=w["other_team_user"],
            entity_type="CUSTOMER",
            entity_id=w["customer"].public_id,
        )
    assert exc_team.value.status_code == 404

    # Cannot mention cross-team user
    with pytest.raises(HTTPException) as exc_mention:
        svc.create_discussion(
            db,
            team_id=1,
            current_user=w["sales"],
            payload=DiscussionCreateRequest(
                entity_type="CUSTOMER",
                entity_id=w["customer"].public_id,
                content="@跨团队甲 测试",
                mentioned_user_ids=[w["other_team_user"].id],
            ),
        )
    assert exc_mention.value.status_code == 400

    # Feishu card structure check (Scenario A authorized vs Scenario B redacted) + silent skip when Feishu disabled
    captured: list[tuple[list[int], str, dict[str, Any]]] = []

    class _RecordingFeishu(FeishuNotificationService):
        async def send_to_users(
            self,
            db: Session,
            team_id: int,
            user_ids: Any,
            msg_type: str,
            content: dict[str, Any],
        ) -> dict[str, int]:
            captured.append((list(user_ids), msg_type, content))
            return {"success": len(list(user_ids)), "failed": 0, "skipped": 0}

    feishu = _RecordingFeishu()
    asyncio.run(
        feishu.notify_internal_discussion(
            db,
            1,
            [w["sales"].id],
            mode="authorized",
            notification_type="MENTION",
            author_name="周敏",
            author_role_label="售前",
            entity_type_label="商机",
            entity_display="私有化平台首购 (SJ-2026-108)",
            customer_name="华宇智算科技有限公司",
            content_excerpt="首期验收把高可用切换压测写进附件",
            deep_link_path="/discussions/open/dsc_123",
        )
    )
    asyncio.run(
        feishu.notify_internal_discussion(
            db,
            1,
            [w["legal"].id],
            mode="redacted",
            notification_type="MENTION",
            author_name="陈思远",
            author_role_label="销售",
            entity_type_label="合同",
            customer_name="华宇智算科技有限公司",
            scope_text="仅展示讨论正文，不显示合同金额与条款",
            content_excerpt="请核对违约金上限 15%",
            deep_link_path="/discussions/open/dsc_456",
        )
    )

    assert len(captured) == 2
    card_a = captured[0][2]
    card_b = captured[1][2]
    assert card_a["header"]["template"] == "blue"
    assert card_a["header"]["title"]["content"] == "CRMWolf · 单据讨论 @ 了你"
    assert "SJ-2026-108" in json.dumps(card_a, ensure_ascii=False)

    assert card_b["header"]["template"] == "orange"
    assert card_b["header"]["title"]["content"] == "CRMWolf · 协作讨论 @ 了你"
    assert "仅展示讨论正文，不显示合同金额与条款" in json.dumps(card_b, ensure_ascii=False)
    assert "HT-2026-114" not in json.dumps(card_b, ensure_ascii=False)

    # Real OutboundNotificationJobService dispatch with Feishu disabled -> silent skip, no exception!
    job_svc = OutboundNotificationJobService()
    result = asyncio.run(
        job_svc._deliver_business_event(
            db,
            {
                "public_id": "onj_silent",
                "team_id": 1,
                "event_type": OutboundNotificationEventType.DISCUSSION_NOTIFY,
                "business_type": "CONTRACT",
                "business_id": 401,
                "recipient_user_ids": [w["legal"].id],
                "payload_json": {
                    "mode": "redacted",
                    "notification_type": "MENTION",
                    "author_name": "陈思远",
                    "entity_type_label": "合同",
                    "customer_name": "华宇智算科技有限公司",
                    "content_excerpt": "请核对违约金上限",
                    "deep_link_path": "/discussions/open/dsc_456",
                },
            },
        )
    )
    assert result["success"] is True
    assert result["notification_result"] == {"success": 0, "failed": 0, "skipped": 1}


def test_redacted_reply_blocks_unauthorized_mention_escalation() -> None:
    """Regression for F-1: unauthorized participant cannot @ an uninvited teammate to leak thread access."""
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Sales mentions legal (unauthorized on contract) without granting collaborator access
    created = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="@赵凯 请确认第 4 条违约金条款",
            mentioned_user_ids=[w["legal"].id],
            grant_collaborator_user_ids=[],
        ),
    )

    # Legal attempts to @ outsider (neither entity viewer nor thread participant) -> MUST be rejected (400)
    with pytest.raises(HTTPException) as exc_escalate:
        svc.create_redacted_reply(
            db,
            team_id=1,
            current_user=w["legal"],
            public_id=created.item.public_id,
            payload=RedactedReplyCreateRequest(
                content="@旁观者 帮我看一下这份合同违约金",
                mentioned_user_ids=[w["outsider"].id],
            ),
        )
    assert exc_escalate.value.status_code == 400

    # Outsider must still have zero access to the thread
    with pytest.raises(HTTPException) as exc_outsider:
        svc.resolve_discussion(
            db,
            team_id=1,
            current_user=w["outsider"],
            public_id=created.item.public_id,
        )
    assert exc_outsider.value.status_code == 403

    # Mentioning existing thread author (sales) in redacted reply still succeeds
    ok_reply = svc.create_redacted_reply(
        db,
        team_id=1,
        current_user=w["legal"],
        public_id=created.item.public_id,
        payload=RedactedReplyCreateRequest(
            content="@陈思远 建议上限压到 10%",
            mentioned_user_ids=[w["sales"].id],
        ),
    )
    assert ok_reply.reply.content == "@陈思远 建议上限压到 10%"


def test_crm330_discussion_routing_to_journey_or_customer_and_contract_only_redacted_fallback() -> None:
    """CRM-330: contract/opp discussions route to DEAL_JOURNEY (or CUSTOMER fallback);
    custom contract-only role without customer/journey access degrades to redacted with zero 403.
    """
    db = _make_session()
    w = _seed_workspace(db)
    svc = _service()

    # Add custom contract-only role (contract:view:all ONLY, no customer:view:* or opportunity:view:*)
    contract_only_user = User(id=20, email="contract_only@test.com", name="法务专员", status=UserStatus.ACTIVE)
    db.add(contract_only_user)
    db.add(UserTeam(user_id=20, team_id=1))
    role_contract_only = Role(id=20, name="仅合同专员", team_id=1)
    db.add(role_contract_only)
    db.flush()
    perm_contract_all = db.query(Permission).filter(Permission.code == "contract:view:all").one()
    db.add(RolePermission(role_id=role_contract_only.id, permission_id=perm_contract_all.id))
    db.add(UserRole(user_id=contract_only_user.id, role_id=role_contract_only.id, team_id=1))
    db.commit()

    # 1. Discussion on contract linked to journey: mentions finance (has customer+contract) AND contract_only
    created = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="CONTRACT",
            entity_id=str(w["contract"].id),
            content="@许晴 @法务专员 复核第 4 条违约金",
            mentioned_user_ids=[w["finance"].id, contract_only_user.id],
        ),
    )

    # Finance (can view contract AND journey) -> routes straight to DEAL_JOURNEY timeline!
    fin_inbox = svc.list_inbox(db, team_id=1, current_user=w["finance"], filter_mode="unread")
    assert fin_inbox.items[0].access_mode == "full"
    assert fin_inbox.items[0].open_target is not None
    assert fin_inbox.items[0].open_target.entity_type == "CUSTOMER"
    assert fin_inbox.items[0].open_target.journey_public_id == w["journey"].public_id

    fin_resolved = svc.resolve_discussion(
        db, team_id=1, current_user=w["finance"], public_id=created.item.public_id
    )
    assert fin_resolved.access_mode == "full"
    assert fin_resolved.open_target is not None
    assert fin_resolved.open_target.entity_type == "CUSTOMER"
    assert fin_resolved.open_target.journey_public_id == w["journey"].public_id

    # Contract-only user (can view contract, CANNOT view journey or customer) -> degrades to redacted, ZERO 403!
    co_inbox = svc.list_inbox(db, team_id=1, current_user=contract_only_user, filter_mode="unread")
    assert co_inbox.items[0].access_mode == "redacted"
    assert co_inbox.items[0].open_target is None

    co_resolved = svc.resolve_discussion(
        db, team_id=1, current_user=contract_only_user, public_id=created.item.public_id
    )
    assert co_resolved.access_mode == "redacted"
    assert co_resolved.open_target is None
    assert co_resolved.redacted_thread is not None

    # Contract-only user replies in redacted modal -> syncs back to same thread
    co_reply = svc.create_redacted_reply(
        db,
        team_id=1,
        current_user=contract_only_user,
        public_id=created.item.public_id,
        payload=RedactedReplyCreateRequest(content="违约金 10% 合规通过", mentioned_user_ids=[w["sales"].id]),
    )
    assert co_reply.reply.content == "违约金 10% 合规通过"

    # Feishu jobs split cleanly: authorized (destination_label="所属旅程动态") for finance,
    # redacted for contract_only.
    jobs = (
        db.query(OutboundNotificationJob)
        .filter(OutboundNotificationJob.event_type == OutboundNotificationEventType.DISCUSSION_NOTIFY)
        .all()
    )
    auth_jobs = [
        j
        for j in jobs
        if j.payload_json.get("mode") == "authorized" and w["finance"].id in j.recipient_user_ids
    ]
    redacted_jobs = [
        j
        for j in jobs
        if j.payload_json.get("mode") == "redacted" and contract_only_user.id in j.recipient_user_ids
    ]
    assert len(auth_jobs) == 1
    assert auth_jobs[0].payload_json.get("destination_label") == "客户动态"
    assert len(redacted_jobs) == 1

    # 2. Orphan opportunity (no journey) routes to CUSTOMER timeline for authorized viewer
    orphan_opp = Opportunity(
        id=999,
        team_id=1,
        opportunity_number="SJ-2026-999",
        opportunity_name="无旅程商机",
        customer_id=w["customer"].id,
        deal_journey_id=None,
        total_amount=Decimal("100000"),
        user_count=5,
        unit_price=Decimal("20000"),
        license_type="SUBSCRIPTION",
        subscription_years=1,
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        owner_id=str(w["sales"].id),
        creator_id=str(w["sales"].id),
    )
    db.add(orphan_opp)
    db.commit()
    orphan_disc = svc.create_discussion(
        db,
        team_id=1,
        current_user=w["sales"],
        payload=DiscussionCreateRequest(
            entity_type="OPPORTUNITY",
            entity_id=orphan_opp.public_id,
            content="@周敏 确认下这个历史无旅程商机",
            mentioned_user_ids=[w["presales_collab"].id],
        ),
    )
    orphan_resolved = svc.resolve_discussion(
        db, team_id=1, current_user=w["presales_collab"], public_id=orphan_disc.item.public_id
    )
    assert orphan_resolved.access_mode == "full"
    assert orphan_resolved.open_target is not None
    assert orphan_resolved.open_target.entity_type == "CUSTOMER"
    assert orphan_resolved.open_target.customer_public_id == w["customer"].public_id
    assert orphan_resolved.open_target.journey_public_id is None
