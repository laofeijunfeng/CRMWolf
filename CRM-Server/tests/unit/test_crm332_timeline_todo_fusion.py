# ruff: noqa: RUF001 -- Chinese copy matches CRMWolf domain vocabulary.
"""CRM-332 contract & regression tests across all 7 backend pillars:
1. Smart DealJourney recommendation (operator priority, ARCHIVED exclusion, customer_only).
2. Score-free activity create + inline @mention + attached todo + collaborator grant without EDIT downgrade.
3. Activity-level single-level internal comments (no touchpoint bump) + Q2=A delete cascade/unlink.
4. Single-track todos (7 business types, FOLLOW_UP editable, role-top assignee candidates).
5. Dual-path completion (Path 1 formal activity + chain handoff + zero double-write; Path 2 internal note + redaction).
6. Merged urgent-summary red badge & @me non-clear-on-open / clear-on-reply-or-handle.
7. Dashboard Q4=A score deprecation notice & Assistant frozen deal-journey switcher.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.crud.customer_activity import customer_activity_crud
from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineJob,
)
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_ai_job import CustomerActivityAIJob
from app.models.customer_activity_deletion import CustomerActivityDeletionTombstone
from app.models.customer_activity_post_commit_job import CustomerActivityPostCommitJob
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent, DealJourneyStatus
from app.models.internal_discussion import (
    DiscussionNotification,
    DiscussionNotificationSourceKind,
    InternalDiscussion,
    InternalDiscussionEntityType,
)
from app.models.lead import Lead
from app.models.opportunity import Opportunity
from app.models.outbound_notification_job import OutboundNotificationJob
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskBusinessType,
    FollowUpTaskCompletionMode,
    FollowUpTaskConfirmationCase,
    FollowUpTaskEvent,
    FollowUpTaskKind,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskStatus,
    SalesCommitment,
)
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.schemas.customer_activity import CustomerActivityAttachedTodoCreate, CustomerActivityCreate
from app.schemas.dashboard import DashboardGlobalFilters, DashboardWidgetConfig
from app.schemas.internal_discussion import DiscussionCreateRequest
from app.schemas.sales_commitment import (
    CollaborationTodoUpdateRequest,
    TodoCompleteNextTodoRequest,
    TodoCompleteRequest,
)
from app.services.collaboration_todo_service import collaboration_todo_service
from app.services.customer_activity_write_service import customer_activity_write_service
from app.services.customer_timeline_service import build_customer_timeline
from app.services.dashboard.query_engine import DashboardQueryEngine
from app.services.deal_journey_service import deal_journey_service
from app.services.entity_access_service import entity_access_service
from app.services.follow_up_task_query_service import follow_up_task_query_service
from app.services.internal_discussion_service import internal_discussion_service
from app.utils.time import business_now


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


def _seed_db():
    engine = create_engine("sqlite:///:memory:")
    tables = [
        Team.__table__,
        User.__table__,
        UserTeam.__table__,
        Permission.__table__,
        Role.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        CustomerProduct.__table__,
        Opportunity.__table__,
        Contract.__table__,
        Lead.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        CustomerActivity.__table__,
        CustomerActivityDeletionTombstone.__table__,
        CustomerActivityAIJob.__table__,
        CustomerActivityPostCommitJob.__table__,
        SalesCommitment.__table__,
        FollowUpTask.__table__,
        FollowUpTaskEvent.__table__,
        FollowUpTaskConfirmationCase.__table__,
        InternalDiscussion.__table__,
        DiscussionNotification.__table__,
        OutboundNotificationJob.__table__,
        CollaborationNote.__table__,
        CollaborationNoteRefineJob.__table__,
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
    session = sessionmaker(bind=engine)()
    team = Team(id=1, name="测试团队", code="T1", owner_id=10)
    sales = User(id=10, email="sales@example.com", name="陈明", status=UserStatus.ACTIVE)
    presales = User(id=11, email="presales@example.com", name="陈思远", status=UserStatus.ACTIVE)
    delivery = User(id=12, email="delivery@example.com", name="王宁", status=UserStatus.ACTIVE)
    other_sales = User(id=13, email="other@example.com", name="李华", status=UserStatus.ACTIVE)
    session.add_all([team, sales, presales, delivery, other_sales])
    session.flush()
    for uid in (10, 11, 12, 13):
        session.add(UserTeam(user_id=uid, team_id=1))
    perms = [
        Permission(id=1, code="customer:view:all", name="查看全部客户", resource="customer", action="view"),
        Permission(id=2, code="customer:follow_up:all", name="全部跟进", resource="customer", action="follow_up"),
        Permission(id=3, code="customer:edit:all", name="编辑全部客户", resource="customer", action="edit"),
        Permission(id=4, code="customer:view:own", name="查看本人客户", resource="customer", action="view"),
        Permission(id=5, code="customer:follow_up:own", name="本人跟进", resource="customer", action="follow_up"),
        Permission(id=6, code="customer:member_manage:all", name="管理协作成员", resource="customer", action="edit"),
    ]
    session.add_all(perms)
    role_sales = Role(id=1, team_id=1, name="销售", template_key="SALES")
    role_presales = Role(id=2, team_id=1, name="售前", template_key="PRESALES")
    role_delivery = Role(id=3, team_id=1, name="交付", template_key="DELIVERY")
    session.add_all([role_sales, role_presales, role_delivery])
    session.flush()
    for pid in (1, 2, 3, 4, 5, 6):
        session.add(RolePermission(role_id=1, permission_id=pid))
    session.add(RolePermission(role_id=2, permission_id=4))
    session.add(RolePermission(role_id=3, permission_id=4))
    session.add(RolePermission(role_id=3, permission_id=5))
    session.add_all([
        UserRole(user_id=10, role_id=1, team_id=1),
        UserRole(user_id=11, role_id=2, team_id=1),
        UserRole(user_id=12, role_id=3, team_id=1),
        UserRole(user_id=13, role_id=1, team_id=1),
    ])
    customer = Customer(
        id=100,
        public_id="cus_crm332_0001",
        team_id=1,
        account_name="星云制造科技有限公司",
        city="上海",
        owner_id=10,
        creator_id=10,
        status=1,
    )
    session.add(customer)
    session.commit()
    return session, customer, sales, presales, delivery, other_sales


def test_smart_deal_journey_recommendation_priority_and_exclusions():
    db, customer, sales, _presales, _delivery, other_sales = _seed_db()
    now = business_now()
    opp_other = Opportunity(
        id=201,
        public_id="opp_other",
        opportunity_number="OPP-2026-001",
        team_id=1,
        customer_id=customer.id,
        opportunity_name="华南扩容",
        total_amount=100000,
        user_count=100,
        unit_price=1000,
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        owner_id=str(other_sales.id),
        creator_id=str(other_sales.id),
    )
    opp_mine = Opportunity(
        id=202,
        public_id="opp_mine",
        opportunity_number="OPP-2026-002",
        team_id=1,
        customer_id=customer.id,
        opportunity_name="华东国产化一期",
        total_amount=200000,
        user_count=200,
        unit_price=1000,
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        owner_id=str(sales.id),
        creator_id=str(sales.id),
    )
    db.add_all([opp_other, opp_mine])
    db.flush()

    j_archived = CustomerDealJourney(
        id=301,
        public_id="dj_archived",
        team_id=1,
        customer_id=customer.id,
        name="历史归档项目",
        status=DealJourneyStatus.ARCHIVED,
        last_event_at=now + timedelta(days=5),
    )
    j_other = CustomerDealJourney(
        id=302,
        public_id="dj_other",
        team_id=1,
        customer_id=customer.id,
        name="华南扩容",
        status=DealJourneyStatus.ACTIVE,
        primary_opportunity_id=opp_other.id,
        last_event_at=now + timedelta(hours=2),
    )
    j_mine = CustomerDealJourney(
        id=303,
        public_id="dj_mine",
        team_id=1,
        customer_id=customer.id,
        name="华东国产化一期",
        status=DealJourneyStatus.ACTIVE,
        primary_opportunity_id=opp_mine.id,
        last_event_at=now - timedelta(days=1),
    )
    db.add_all([j_archived, j_other, j_mine])
    db.commit()

    rec_for_sales = deal_journey_service.recommend_for_customer(
        db, customer.id, 1, operator_user_id=sales.id
    )
    assert rec_for_sales.journey is not None
    assert rec_for_sales.journey.public_id == "dj_mine"
    assert rec_for_sales.reason == "operator_owned"
    assert [j.public_id for j in rec_for_sales.active_journeys] == ["dj_mine", "dj_other"]

    # Non-owner picks most recent active journey, never ARCHIVED.
    rec_for_presales = deal_journey_service.recommend_for_customer(
        db, customer.id, 1, operator_user_id=11
    )
    assert rec_for_presales.journey is not None
    assert rec_for_presales.journey.public_id == "dj_other"


def test_combo_activity_write_mentions_attached_todo_collaborator_grant_and_q2a_delete(monkeypatch):
    db, customer, sales, presales, delivery, _other = _seed_db()
    monkeypatch.setattr(
        "app.crud.customer_activity._upsert_customer_activity_evidence",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.crud.customer_activity._mark_customer_activity_evidence_deleted",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.services.operation_log_service.operation_log_service.log_customer_activity",
        lambda *args, **kwargs: None,
    )
    # Pre-seed delivery with EDIT so we prove collaborator grant NEVER downgrades EDIT to FOLLOW_UP,
    # and presales with VIEW so we prove VIEW upgrades cleanly to FOLLOW_UP.
    db.add_all([
        CustomerMember(
            team_id=1, customer_id=customer.id, user_id=delivery.id,
            member_role="DELIVERY", access_level="EDIT", created_by=sales.id,
        ),
        CustomerMember(
            team_id=1, customer_id=customer.id, user_id=presales.id,
            member_role="PRESALES", access_level="VIEW", created_by=sales.id,
        ),
    ])
    db.commit()

    due = business_now() + timedelta(days=1)
    result = customer_activity_write_service.create_pending_from_form(
        db,
        obj_in=CustomerActivityCreate(
            activity_kind="PHONE_FOLLOW_UP",
            source_content="今天和客户确认了国产化部署排期，@陈思远 帮忙准备架构图",
            deal_journey_binding_mode="customer_only",
            mentioned_user_ids=[presales.id],
            grant_collaborator_user_ids=[presales.id],
            attached_todo=CustomerActivityAttachedTodoCreate(
                title="准备部署排期与环境清单",
                business_type=FollowUpTaskBusinessType.DELIVERY_AFTERSALES,
                assignee_id=str(delivery.id),
                due_at=due,
                grant_collaborator=True,
                member_role="DELIVERY",
            ),
        ),
        customer_id=customer.id,
        creator_id=str(sales.id),
        team_id=1,
        operator_name=sales.name,
    )
    act = result.activity
    assert act.deal_journey_id is None
    assert act.effectiveness_score is None
    assert act.effectiveness_status is None
    assert act.mentioned_user_ids == [presales.id]
    assert result.created_todo_public_id is not None

    # The derived todo on the activity card carries the same due granularity as the todo itself (CRM-338).
    created_todo = db.query(FollowUpTask).filter(FollowUpTask.public_id == result.created_todo_public_id).one()
    timeline = build_customer_timeline(
        db,
        team_id=1,
        customer=customer,
        current_user=sales,
        timeline_type="all",
        journey=None,
        keyword=None,
        skip=0,
        limit=20,
    )
    (derived_todo,) = next(item for item in timeline.items if item.kind == "activity").activity.derived_todos
    assert derived_todo.public_id == created_todo.public_id
    assert derived_todo.due_at_granularity == created_todo.due_at_granularity == "DATETIME"

    # Verify collaborator grant upgraded VIEW -> FOLLOW_UP and preserved EDIT without downgrade.
    presales_member = (
        db.query(CustomerMember).filter_by(team_id=1, customer_id=customer.id, user_id=str(presales.id)).one()
    )
    delivery_member = (
        db.query(CustomerMember).filter_by(team_id=1, customer_id=customer.id, user_id=str(delivery.id)).one()
    )
    assert presales_member is not None and presales_member.access_level == "FOLLOW_UP"
    assert delivery_member is not None and delivery_member.access_level == "EDIT"

    # Verify ACTIVITY_MENTION notification was created and counted in urgent-summary red badge.
    notif = db.query(DiscussionNotification).filter(
        DiscussionNotification.team_id == 1,
        DiscussionNotification.source_activity_id == act.id,
        DiscussionNotification.recipient_user_id == presales.id,
    ).one()
    assert notif.source_kind == DiscussionNotificationSourceKind.ACTIVITY_MENTION
    assert notif.is_read is False

    urgent = follow_up_task_query_service.get_urgent_summary(db, team_id=1, user_id=presales.id)
    assert urgent["unhandled_mention_count"] == 1
    assert urgent["urgent_count"] == 1

    # Add single-level internal comment under activity (never updates activity occurred_at/body).
    comment_res = internal_discussion_service.create_discussion(
        db,
        team_id=1,
        current_user=presales,
        payload=DiscussionCreateRequest(
            entity_type=InternalDiscussionEntityType.CUSTOMER_ACTIVITY,
            entity_id=str(act.id),
            content="收到，架构图明天中午前给到 @陈明",
            mentioned_user_ids=[sales.id],
        ),
    )
    assert comment_res.item.source_activity_id == act.id
    # Replying/commenting on activity auto-clears presales's unhandled ACTIVITY_MENTION notification!
    db.refresh(notif)
    assert notif.is_read is True

    # Q2=A delete impact summary & delete behavior: cascades comments/notifications, unlinks derived todo.
    comment_count, derived_todo_count = customer_activity_crud.get_delete_impact(
        db, activity_id=act.id, team_id=1
    )
    assert comment_count == 1
    assert derived_todo_count == 1
    customer_activity_crud.delete(db, act, deleted_by=str(sales.id))
    assert db.query(InternalDiscussion).filter(InternalDiscussion.source_activity_id == act.id).count() == 0
    assert db.query(DiscussionNotification).filter(DiscussionNotification.source_activity_id == act.id).count() == 0
    surviving_todo = db.query(FollowUpTask).filter(FollowUpTask.public_id == result.created_todo_public_id).one()
    assert surviving_todo.status == FollowUpTaskStatus.OPEN
    assert surviving_todo.source_activity_id is None


def test_single_track_todo_dual_path_completion_and_timeline_redaction(monkeypatch):
    db, customer, sales, _presales, delivery, _other = _seed_db()
    monkeypatch.setattr(
        "app.crud.customer_activity._upsert_customer_activity_evidence",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.services.operation_log_service.operation_log_service.log_customer_activity",
        lambda *args, **kwargs: None,
    )
    now = business_now()
    # Single-track FOLLOW_UP task must be editable/reassignable (CRM-332 removed COLLABORATION-only guard).
    ext_task = FollowUpTask(
        public_id="fut_ext_001",
        team_id=1,
        customer_id=customer.id,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        task_kind=FollowUpTaskKind.FOLLOW_UP,
        source_type="MANUAL",
        source_key="manual:ext_001",
        business_type=FollowUpTaskBusinessType.DELIVERY_AFTERSALES,
        linked_entity_type=FollowUpTaskLinkedEntityType.CUSTOMER,
        linked_entity_id=customer.id,
        title="回访客户确认交付验收标准",
        due_at=now + timedelta(hours=3),
        status=FollowUpTaskStatus.OPEN,
        task_hash="hash_ext_001",
    )
    int_task = FollowUpTask(
        public_id="fut_int_002",
        team_id=1,
        customer_id=customer.id,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        task_kind=FollowUpTaskKind.COLLABORATION,
        source_type="MANUAL",
        source_key="manual:int_002",
        business_type=FollowUpTaskBusinessType.FINANCE_PAYMENT,
        linked_entity_type=FollowUpTaskLinkedEntityType.CUSTOMER,
        linked_entity_id=customer.id,
        title="核对合同金额与发票开具节点",
        due_at=now + timedelta(hours=5),
        status=FollowUpTaskStatus.OPEN,
        task_hash="hash_int_002",
    )
    db.add_all([ext_task, int_task])
    db.commit()

    updated_ext = collaboration_todo_service.update(
        db,
        team_id=1,
        actor_user_id=sales.id,
        task_public_id=ext_task.public_id,
        payload=CollaborationTodoUpdateRequest(
            title="回访客户确认交付验收标准（已更新）",
            business_type=FollowUpTaskBusinessType.DELIVERY_AFTERSALES,
        ),
    )
    assert updated_ext.title == "回访客户确认交付验收标准（已更新）"

    # Smart role-top assignee candidates prioritize DELIVERY for DELIVERY_AFTERSALES.
    candidates = entity_access_service.list_assignee_candidates(
        db,
        team_id=1,
        entity_type="CUSTOMER",
        entity_identifier=customer.public_id,
        current_user_id=sales.id,
        business_type=FollowUpTaskBusinessType.DELIVERY_AFTERSALES,
    )
    assert any(str(c["id"]) == str(delivery.id) and c["is_recommended"] for c in candidates["recommended"])
    # Path 1: complete external todo WITH formal activity + chain handoff to delivery + collaborator grant.
    completed_ext, act_id, next_todo_id, granted_ids = collaboration_todo_service.complete_dual_path(
        db,
        team_id=1,
        actor_user=sales,
        task_public_id=ext_task.public_id,
        payload=TodoCompleteRequest(
            mode="activity",
            activity_kind="PHONE_FOLLOW_UP",
            source_content="电话沟通确认验收标准，客户要求周五前交付环境",
            next_todo=TodoCompleteNextTodoRequest(
                title="完成周五前测试环境交付",
                business_type=FollowUpTaskBusinessType.DELIVERY_AFTERSALES,
                assignee_id=str(delivery.id),
                due_at=now + timedelta(days=2),
                grant_collaborator=True,
                member_role="DELIVERY",
            ),
        ),
    )
    assert completed_ext.status == FollowUpTaskStatus.COMPLETED
    assert completed_ext.completion_mode == FollowUpTaskCompletionMode.ACTIVITY
    assert completed_ext.completed_activity_id == act_id
    assert act_id is not None
    assert next_todo_id is not None
    assert delivery.id in granted_ids

    # Path 2: complete internal todo with remark containing financial figure; NEVER creates CustomerActivity.
    before_act_count = db.query(CustomerActivity).filter(CustomerActivity.customer_id == customer.id).count()
    completed_int, int_act_id, _, _ = collaboration_todo_service.complete_dual_path(
        db,
        team_id=1,
        actor_user=sales,
        task_public_id=int_task.public_id,
        payload=TodoCompleteRequest(
            mode="internal_note",
            completion_note="已核对首笔合同回款 120万元，法务签字完成",
        ),
    )
    after_act_count = db.query(CustomerActivity).filter(CustomerActivity.customer_id == customer.id).count()
    assert int_act_id is None
    assert after_act_count == before_act_count
    assert completed_int.completion_mode == FollowUpTaskCompletionMode.INTERNAL_NOTE

    timeline = build_customer_timeline(
        db,
        team_id=1,
        customer=customer,
        current_user=sales,
        timeline_type="all",
        journey=None,
        keyword=None,
        skip=0,
        limit=20,
    )
    kinds = [item.kind for item in timeline.items]
    assert "activity" in kinds
    assert "todo_completion" in kinds
    todo_comp_items = [item for item in timeline.items if item.kind == "todo_completion"]
    assert len(todo_comp_items) == 1
    assert todo_comp_items[0].todo_completion.public_id == int_task.public_id
    act_items = [item for item in timeline.items if item.kind == "activity"]
    assert act_items[0].activity.source_task is not None
    assert act_items[0].activity.source_task.public_id == ext_task.public_id
    # Non-finance collaborator viewing timeline gets redacted financial figure in todo_completion note.
    delivery_timeline = build_customer_timeline(
        db,
        team_id=1,
        customer=customer,
        current_user=delivery,
        timeline_type="all",
        journey=None,
        keyword=None,
        skip=0,
        limit=20,
    )
    delivery_todo_comp = [item for item in delivery_timeline.items if item.kind == "todo_completion"]
    assert len(delivery_todo_comp) == 1
    assert "120万元" not in (delivery_todo_comp[0].todo_completion.completion_note or "")


def test_dashboard_q4a_retired_score_metric_returns_deprecation_notice():
    db, _customer, sales, _presales, _delivery, _other = _seed_db()
    engine = DashboardQueryEngine()
    res = engine.execute_query(
        db,
        team_id=1,
        user_id=sales.id,
        permission_codes={"customer:view:all"},
        config=DashboardWidgetConfig(
            object_key="customer_activity",
            chart_type="kpi",
            standard_metric="activity_valid_rate",
        ),
        global_filters=DashboardGlobalFilters(),
    )
    assert res.status == "empty"
    assert res.deprecated_notice == "跟进评分指标已下线，请编辑替换为跟进数"


def test_review_f1_f2_f3_contract_legal_redaction_feishu_redaction_and_activity_comment_redacted_reply(monkeypatch):
    """Regression for F1 (CONTRACT_LEGAL), F2 (Feishu mention redaction), F3 (redacted activity comment reply)."""
    from app.schemas.internal_discussion import RedactedReplyCreateRequest

    db, customer, sales, presales, delivery, _other = _seed_db()
    monkeypatch.setattr(
        "app.crud.customer_activity._upsert_customer_activity_evidence",
        lambda *args, **kwargs: None,
    )
    monkeypatch.setattr(
        "app.services.operation_log_service.operation_log_service.log_customer_activity",
        lambda *args, **kwargs: None,
    )
    now = business_now()
    # F1: CONTRACT_LEGAL and OTHER_COLLABORATION completion_note viewed by non-completer must not crash;
    # CONTRACT_LEGAL redacts amounts for non-contract viewer, OTHER_COLLABORATION keeps normal text.
    legal_task = FollowUpTask(
        public_id="fut_legal_f1",
        team_id=1,
        customer_id=customer.id,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        task_kind=FollowUpTaskKind.COLLABORATION,
        source_type="MANUAL",
        source_key="manual:legal_f1",
        business_type=FollowUpTaskBusinessType.CONTRACT_LEGAL,
        linked_entity_type=FollowUpTaskLinkedEntityType.CUSTOMER,
        linked_entity_id=customer.id,
        title="复核违约金上限",
        due_at=now + timedelta(hours=2),
        status=FollowUpTaskStatus.COMPLETED,
        completed_at=now,
        completion_mode=FollowUpTaskCompletionMode.INTERNAL_NOTE,
        completion_note="主合同总价 260万元 违约金已改回 10%",
        completed_by=str(sales.id),
        task_hash="hash_legal_f1",
    )
    other_task = FollowUpTask(
        public_id="fut_other_f1",
        team_id=1,
        customer_id=customer.id,
        owner_id=str(sales.id),
        creator_id=str(sales.id),
        task_kind=FollowUpTaskKind.COLLABORATION,
        source_type="MANUAL",
        source_key="manual:other_f1",
        business_type=FollowUpTaskBusinessType.OTHER_COLLABORATION,
        linked_entity_type=FollowUpTaskLinkedEntityType.CUSTOMER,
        linked_entity_id=customer.id,
        title="对齐客户参会人员名单",
        due_at=now + timedelta(hours=4),
        status=FollowUpTaskStatus.COMPLETED,
        completed_at=now - timedelta(minutes=5),
        completion_mode=FollowUpTaskCompletionMode.INTERNAL_NOTE,
        completion_note="已确认 5 位参会人名单",
        completed_by=str(sales.id),
        task_hash="hash_other_f1",
    )
    db.add_all([legal_task, other_task])
    db.commit()

    delivery_tl = build_customer_timeline(
        db,
        team_id=1,
        customer=customer,
        current_user=delivery,
        timeline_type="all",
        journey=None,
        keyword=None,
        skip=0,
        limit=20,
    )
    by_pid = {
        item.todo_completion.public_id: item.todo_completion
        for item in delivery_tl.items
        if item.kind == "todo_completion"
    }
    assert "260万元" not in (by_pid["fut_legal_f1"].completion_note or "")
    assert "5 位参会人名单" in (by_pid["fut_other_f1"].completion_note or "")

    # F2: Unauthorized user mentioned in formal activity gets financial-redacted Feishu notification excerpt.
    write_res = customer_activity_write_service.create_pending_from_form(
        db,
        obj_in=CustomerActivityCreate(
            activity_kind="PHONE_FOLLOW_UP",
            source_content="客户口头确认合同总额 350万元，请 @陈思远 复核技术验收附件",
            deal_journey_binding_mode="customer_only",
            mentioned_user_ids=[presales.id],
        ),
        customer_id=customer.id,
        creator_id=str(sales.id),
        team_id=1,
        operator_name=sales.name,
    )
    jobs = db.query(OutboundNotificationJob).filter(OutboundNotificationJob.business_id == write_res.activity.id).all()
    assert len(jobs) == 1
    assert "350万元" not in str(jobs[0].payload_json)

    # F3: Sales writes an activity comment @mentioning unauthorized presales; presales replies via redacted reply
    # -> lands as single-level comment with source_activity_id=act.id, visible on activity card, clears notification.
    comment_res = internal_discussion_service.create_discussion(
        db,
        team_id=1,
        current_user=sales,
        payload=DiscussionCreateRequest(
            entity_type=InternalDiscussionEntityType.CUSTOMER_ACTIVITY,
            entity_id=str(write_res.activity.id),
            content="请 @陈思远 确认技术验收页数",
            mentioned_user_ids=[presales.id],
        ),
    )
    resolved = internal_discussion_service.resolve_discussion(
        db,
        team_id=1,
        current_user=presales,
        public_id=comment_res.item.public_id,
        mark_read=False,
    )
    assert resolved.access_mode == "redacted"
    assert resolved.root_discussion_public_id == f"act_{write_res.activity.id}"

    reply_res = internal_discussion_service.create_redacted_reply(
        db,
        team_id=1,
        current_user=presales,
        public_id=comment_res.item.public_id,
        payload=RedactedReplyCreateRequest(content="已核对，技术验收附件共 6 页"),
    )
    assert reply_res.reply.content == "已核对，技术验收附件共 6 页"

    sales_tl = build_customer_timeline(
        db,
        team_id=1,
        customer=customer,
        current_user=sales,
        timeline_type="activity",
        journey=None,
        keyword=None,
        skip=0,
        limit=20,
    )
    act_item = next(
        item for item in sales_tl.items if item.kind == "activity" and item.activity.id == write_res.activity.id
    )
    comment_texts = [c.content for c in act_item.activity.comments]
    assert "已核对，技术验收附件共 6 页" in comment_texts
    unread_for_presales = (
        db.query(DiscussionNotification)
        .filter(
            DiscussionNotification.team_id == 1,
            DiscussionNotification.recipient_user_id == presales.id,
            DiscussionNotification.is_read.is_(False),
        )
        .count()
    )
    assert unread_for_presales == 0
