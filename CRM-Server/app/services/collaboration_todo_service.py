"""Domain service for manual cross-entity collaboration todos (CRM-319)."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING
from uuid import uuid4

from app.core.deps import has_customer_right
from app.crud.customer_member import customer_member_crud
from app.crud.internal_discussion import internal_discussion_crud
from app.crud.permission import permission_crud
from app.crud.sales_commitment import follow_up_task_crud, follow_up_task_event_crud
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTask,
    FollowUpTaskBusinessType,
    FollowUpTaskCompletionMode,
    FollowUpTaskEventType,
    FollowUpTaskKind,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
)
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.schemas.customer import CustomerMemberAccessLevel, CustomerMemberRole
from app.schemas.customer_activity import CustomerActivityAttachedTodoCreate, CustomerActivityCreate
from app.schemas.sales_commitment import (
    CollaborationTodoCreateRequest,
    CollaborationTodoUpdateRequest,
    FollowUpTaskInternalCreate,
    FollowUpTaskInternalUpdate,
    TodoCompleteRequest,
)
from app.services.customer_activity_access_policy import (
    CustomerActivityAccessDeniedError,
    CustomerActivityCustomerNotFoundError,
    customer_activity_access_policy,
)
from app.services.customer_activity_write_service import CustomerActivityWriteResult, customer_activity_write_service
from app.services.entity_access_service import entity_access_service
from app.services.outbound_notification_job_service import (
    OutboundNotificationJobRequest,
    outbound_notification_job_service,
)
from app.utils.time import business_now, normalize_due_at

if TYPE_CHECKING:
    from collections.abc import Collection

    from sqlalchemy.orm import Session

_BIZ_TO_MEMBER_ROLE: dict[str, CustomerMemberRole] = {
    FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP: CustomerMemberRole.SALES,
    FollowUpTaskBusinessType.PRESALES_SUPPORT: CustomerMemberRole.PRESALES,
    FollowUpTaskBusinessType.DELIVERY_AFTERSALES: CustomerMemberRole.DELIVERY,
    FollowUpTaskBusinessType.RENEWAL_CALLBACK: CustomerMemberRole.SUPPORT,
}


def _resolve_member_role(business_type: str | None, explicit_role: str | None = None) -> CustomerMemberRole:
    if explicit_role:
        try:
            return CustomerMemberRole(explicit_role)
        except ValueError:
            pass
    return _BIZ_TO_MEMBER_ROLE.get(str(business_type or ""), CustomerMemberRole.OTHER)


def _grant_customer_collaborator_in_tx(
    db: Session,
    *,
    team_id: int,
    customer_id: int | None,
    actor_user_id: int,
    assignee_user_id: int,
    business_type: str | None,
    explicit_role: str | None,
    remark: str,
) -> bool:
    if customer_id is None:
        return False
    customer = db.query(Customer).filter(Customer.team_id == team_id, Customer.id == customer_id).first()
    if customer is None:
        return False
    perms = frozenset(p.code for p in permission_crud.get_user_permissions(db, actor_user_id, team_id))
    if not has_customer_right(db, customer, team_id, actor_user_id, "member", perms):
        raise PermissionError("你没有管理该客户成员的权限")
    if customer.owner_id and str(customer.owner_id) == str(assignee_user_id):
        return False
    _, changed = customer_member_crud.ensure_at_least_access(
        db,
        team_id=team_id,
        customer_id=customer_id,
        user_id=str(assignee_user_id),
        member_role=_resolve_member_role(business_type, explicit_role),
        min_access_level=CustomerMemberAccessLevel.FOLLOW_UP,
        created_by=str(actor_user_id),
        remark=remark,
        commit=False,
    )
    return changed

def can_user_operate_task(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    task: FollowUpTask,
    permission_codes: Collection[str] | None = None,
) -> bool:
    """CRM-332 single-track: Any todo may be operated by assignee, creator, or follow_up_task:operate:all."""
    uid = str(user_id)
    if task.owner_id == uid or task.creator_id == uid:
        return True
    codes = (
        set(permission_codes)
        if permission_codes is not None
        else {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}
    )
    return "follow_up_task:operate:all" in codes


def _resolve_active_team_member(db: Session, *, team_id: int, user_id_raw: str) -> User:
    text = str(user_id_raw or "").strip()
    if not text.isdigit():
        raise ValueError("指派执行人必须是有效的团队成员")
    uid = int(text)
    member = (
        db.query(User)
        .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
        .filter(User.id == uid, User.status == UserStatus.ACTIVE)
        .first()
    )
    if member is None:
        raise ValueError("指派执行人必须是当前团队活跃成员")
    return member


def _enqueue_todo_assigned_notification(
    db: Session,
    *,
    task: FollowUpTask,
    team_id: int,
    actor_user_id: int,
    recipient_user_id: int,
    idempotency_suffix: str,
) -> OutboundNotificationJobRequest | None:
    actor = db.query(User).filter(User.id == actor_user_id).first()
    actor_name = str(actor.name) if actor and actor.name else "同事"
    return outbound_notification_job_service.enqueue_business_event(
        db,
        team_id=team_id,
        event_type=OutboundNotificationEventType.TODO_ASSIGNED,
        business_type="FOLLOW_UP_TASK",
        business_id=int(task.id),
        recipient_user_ids=[recipient_user_id],
        actor_id=str(actor_user_id),
        payload_json={
            "task_public_id": task.public_id,
            "actor_name": actor_name,
        },
        idempotency_key=f"{team_id}_todo_assigned_{task.id}_{recipient_user_id}_{idempotency_suffix}",
        commit=False,
    )


class CollaborationTodoService:
    """Create and edit cross-entity collaboration todos without touching business/approval state."""

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        creator_user_id: int,
        payload: CollaborationTodoCreateRequest,
    ) -> FollowUpTask:
        context = entity_access_service.resolve_entity(
            db,
            team_id=team_id,
            entity_type=payload.linked_entity_type,
            entity_identifier=payload.linked_entity_id,
        )
        if context is None:
            raise ValueError("关联单据不存在")

        if not entity_access_service.user_can_view_context(
            db,
            team_id=team_id,
            user_id=creator_user_id,
            context=context,
        ):
            raise PermissionError("无权查看该关联单据")

        assignee = _resolve_active_team_member(db, team_id=team_id, user_id_raw=payload.assignee_id)
        normalized_due = normalize_due_at(payload.due_at, granularity=DueAtGranularity.DATETIME)
        if normalized_due.due_at is None:
            raise ValueError("截止时间不能为空")

        now = business_now()
        assignee_int_id = int(assignee.id)
        is_assigned_to_other = assignee_int_id != creator_user_id

        source_discussion_id: int | None = None
        if payload.source_discussion_public_id:
            disc = internal_discussion_crud.get_by_public_id(db, team_id, payload.source_discussion_public_id)
            if disc is None:
                raise ValueError("来源内部讨论不存在")
            source_discussion_id = int(disc.id)

        if payload.grant_collaborator:
            _grant_customer_collaborator_in_tx(
                db,
                team_id=team_id,
                customer_id=context.customer_id,
                actor_user_id=creator_user_id,
                assignee_user_id=assignee_int_id,
                business_type=payload.business_type,
                explicit_role=payload.member_role,
                remark="派发待办一键授权协作成员",
            )

        source_key = f"manual_{uuid4().hex}"
        task_hash = hashlib.sha256(source_key.encode("utf-8")).hexdigest()

        task = follow_up_task_crud.create(
            db,
            FollowUpTaskInternalCreate(
                team_id=team_id,
                customer_id=context.customer_id,
                deal_journey_id=context.deal_journey_id,
                task_kind=FollowUpTaskKind.COLLABORATION,
                business_type=payload.business_type,
                linked_entity_type=context.entity_type,
                linked_entity_id=context.entity_id,
                linked_entity_public_id=context.public_id,
                linked_entity_number=context.number,
                linked_entity_title=context.title or None,
                owner_id=str(assignee_int_id),
                creator_id=str(creator_user_id),
                title=payload.title,
                description=(
                    payload.description.strip()
                    if payload.description and payload.description.strip()
                    else None
                ),
                status=FollowUpTaskStatus.OPEN,
                due_at=normalized_due.due_at,
                due_at_text=normalized_due.due_at.strftime("%Y-%m-%d %H:%M"),
                due_at_granularity=DueAtGranularity.DATETIME,
                due_at_timezone=normalized_due.due_at_timezone,
                source_type=FollowUpTaskSourceType.MANUAL,
                source_key=source_key,
                source_activity_id=payload.source_activity_id,
                source_discussion_id=source_discussion_id,
                confidence=1.0,
                task_hash=task_hash,
                assigned_notified_at=now if is_assigned_to_other else None,
            ),
            commit=False,
        )

        follow_up_task_event_crud.record_status_change(
            db,
            task=task,
            event_type=FollowUpTaskEventType.CREATED,
            actor_id=str(creator_user_id),
            previous_status=None,
            payload_json={
                "task_kind": FollowUpTaskKind.COLLABORATION,
                "business_type": payload.business_type,
                "linked_entity_type": context.entity_type,
                "linked_entity_id": context.entity_id,
                "source_activity_id": payload.source_activity_id,
                "source_discussion_id": source_discussion_id,
                "owner_id": task.owner_id,
                "due_at": task.due_at.isoformat() if task.due_at else None,
            },
            commit=False,
        )
        notification_request: OutboundNotificationJobRequest | None = None
        if is_assigned_to_other:
            notification_request = _enqueue_todo_assigned_notification(
                db,
                task=task,
                team_id=team_id,
                actor_user_id=creator_user_id,
                recipient_user_id=assignee_int_id,
                idempotency_suffix="create",
            )

        db.commit()
        db.refresh(task)
        if notification_request is not None:
            outbound_notification_job_service.kick(notification_request)
        return task

    def update(
        self,
        db: Session,
        *,
        team_id: int,
        actor_user_id: int,
        task_public_id: str,
        payload: CollaborationTodoUpdateRequest,
    ) -> FollowUpTask:
        task = follow_up_task_crud.get_by_public_id(db, task_public_id, team_id=team_id)
        if task is None:
            raise LookupError("任务不存在")
        if task.status != FollowUpTaskStatus.OPEN:
            raise ValueError("仅待处理状态的待办支持编辑")
        if not can_user_operate_task(db, team_id=team_id, user_id=actor_user_id, task=task):
            raise PermissionError("无权操作该待办")

        fields_set = payload.model_fields_set
        updates: dict[str, object] = {}
        event_changes: dict[str, object] = {}
        now = business_now()
        notification_request: OutboundNotificationJobRequest | None = None
        new_assignee_int_id: int | None = None

        if "title" in fields_set and payload.title is not None:
            updates["title"] = payload.title
            event_changes["title"] = payload.title

        if "description" in fields_set:
            cleaned_desc = payload.description.strip() if payload.description and payload.description.strip() else None
            updates["description"] = cleaned_desc
            event_changes["description"] = cleaned_desc
        if "business_type" in fields_set and payload.business_type is not None:
            updates["business_type"] = payload.business_type
            event_changes["business_type"] = payload.business_type

        due_changed = False
        if "due_at" in fields_set and payload.due_at is not None:
            normalized_due = normalize_due_at(payload.due_at, granularity=DueAtGranularity.DATETIME)
            if normalized_due.due_at is not None:
                updates["due_at"] = normalized_due.due_at
                updates["due_at_text"] = normalized_due.due_at.strftime("%Y-%m-%d %H:%M")
                updates["due_at_granularity"] = DueAtGranularity.DATETIME
                updates["due_at_timezone"] = normalized_due.due_at_timezone
                event_changes["due_at"] = normalized_due.due_at.isoformat()
                due_changed = True
                # Q3=A: pushing deadline into the future resets overdue reminder count
                if normalized_due.due_at > now:
                    updates["overdue_reminded_at"] = None

        reassigned_to_other = False
        if "assignee_id" in fields_set and payload.assignee_id is not None:
            assignee = _resolve_active_team_member(db, team_id=team_id, user_id_raw=payload.assignee_id)
            new_assignee_int_id = int(assignee.id)
            if str(new_assignee_int_id) != str(task.owner_id):
                updates["owner_id"] = str(new_assignee_int_id)
                event_changes["previous_owner_id"] = task.owner_id
                event_changes["owner_id"] = str(new_assignee_int_id)
                if new_assignee_int_id != actor_user_id:
                    reassigned_to_other = True
                    updates["assigned_notified_at"] = now

        granted_now = False
        if payload.grant_collaborator:
            target_uid = new_assignee_int_id or (int(task.owner_id) if str(task.owner_id).isdigit() else 0)
            if target_uid > 0:
                granted_now = _grant_customer_collaborator_in_tx(
                    db,
                    team_id=team_id,
                    customer_id=int(task.customer_id) if task.customer_id is not None else None,
                    actor_user_id=actor_user_id,
                    assignee_user_id=target_uid,
                    business_type=str(payload.business_type or task.business_type or ""),
                    explicit_role=payload.member_role,
                    remark="改派待办一键授权协作成员",
                )
        if not updates:
            if granted_now:
                db.commit()
                db.refresh(task)
            return task
        follow_up_task_crud.update(
            db,
            task,
            FollowUpTaskInternalUpdate(**updates),  # type: ignore[arg-type]
            commit=False,
        )

        event_type = (
            FollowUpTaskEventType.POSTPONED
            if due_changed and len(event_changes) == 1
            else FollowUpTaskEventType.UPDATED
        )
        follow_up_task_event_crud.record_status_change(
            db,
            task=task,
            event_type=event_type,
            actor_id=str(actor_user_id),
            previous_status=task.status,
            payload_json=event_changes,
            commit=False,
        )

        if reassigned_to_other and new_assignee_int_id is not None:
            notification_request = _enqueue_todo_assigned_notification(
                db,
                task=task,
                team_id=team_id,
                actor_user_id=actor_user_id,
                recipient_user_id=new_assignee_int_id,
                idempotency_suffix=f"reassign_{uuid4().hex[:12]}",
            )

        db.commit()
        db.refresh(task)
        if notification_request is not None:
            outbound_notification_job_service.kick(notification_request)
        return task

    def complete_dual_path(
        self,
        db: Session,
        *,
        team_id: int,
        actor_user: User,
        task_public_id: str,
        payload: TodoCompleteRequest,
    ) -> tuple[FollowUpTask, int | None, str | None, list[int]]:
        """Dual-path todo completion (CRM-332):

        - mode='activity': Atomically completes todo + creates formal CustomerActivity (zero double-write),
          refreshes last_touchpoint_at, supports optional chain-handoff next_todo & collaborator grant.
        - mode='internal_note': 1-second lightweight complete + optional remark, never creates activity
          or refreshes touchpoint; enqueues debounced CRM-329 AI long-term note refresh when note non-empty.
        """
        actor_uid = int(actor_user.id)
        task = follow_up_task_crud.get_by_public_id(db, task_public_id, team_id=team_id)
        if task is None:
            raise LookupError("待办不存在")
        if task.status != FollowUpTaskStatus.OPEN:
            raise ValueError("仅待处理状态的待办可标记完成")
        if not can_user_operate_task(db, team_id=team_id, user_id=actor_uid, task=task):
            raise PermissionError("无权操作该待办")

        now = business_now()
        if payload.mode == "internal_note":
            clean_note = (
                payload.completion_note.strip()
                if payload.completion_note and payload.completion_note.strip()
                else None
            )
            follow_up_task_crud.update(
                db,
                task,
                FollowUpTaskInternalUpdate(
                    status=FollowUpTaskStatus.COMPLETED,
                    completed_at=now,
                    completion_mode=FollowUpTaskCompletionMode.INTERNAL_NOTE,
                    completion_note=clean_note,
                    completed_by=str(actor_uid),
                ),
                commit=False,
            )
            follow_up_task_event_crud.record_status_change(
                db,
                task=task,
                event_type=FollowUpTaskEventType.COMPLETED,
                actor_id=str(actor_uid),
                previous_status=FollowUpTaskStatus.OPEN,
                payload_json={
                    "completion_mode": FollowUpTaskCompletionMode.INTERNAL_NOTE,
                    "has_note": bool(clean_note),
                },
                commit=False,
            )
            if task.customer_id is not None and clean_note:
                from app.services.collaboration_note_refine_job_service import (
                    collaboration_note_refine_job_service,
                )

                biz_label = FollowUpTaskBusinessType.LABELS.get(str(task.business_type or ""), "协作待办")
                collaboration_note_refine_job_service.enqueue_auto_in_savepoint(
                    db,
                    team_id=team_id,
                    customer_id=int(task.customer_id),
                    trigger_reason=f"完成{biz_label}待办({task.title[:30]})",
                )
            db.commit()
            db.refresh(task)
            return task, None, None, []

        # Path 1: mode == "activity" — atomic completion + formal CustomerActivity
        if task.customer_id is None:
            raise ValueError("该待办未关联客户，无法选择「完成并记跟进」")  # noqa: RUF001
        clean_content = (payload.source_content or "").strip()
        if not clean_content:
            raise ValueError("请填写对外跟进内容")
        permission_codes = {p.code for p in permission_crud.get_user_permissions(db, actor_uid, team_id)}
        try:
            customer = customer_activity_access_policy.resolve_customer(
                db,
                customer_identifier=int(task.customer_id),
                team_id=team_id,
                user_id=actor_uid,
                permission_codes=permission_codes,
            )
        except CustomerActivityCustomerNotFoundError as exc:
            raise LookupError("关联客户不存在") from exc
        except CustomerActivityAccessDeniedError as exc:
            raise PermissionError("无权对该客户写入跟进记录，请改用「仅标记完成」") from exc  # noqa: RUF001

        resolved_journey_public_id = payload.deal_journey_public_id
        resolved_binding_mode = payload.deal_journey_binding_mode
        if (
            resolved_binding_mode == "auto"
            and resolved_journey_public_id is None
            and task.deal_journey_id is not None
        ):
            linked_journey = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.id == task.deal_journey_id,
                    CustomerDealJourney.team_id == team_id,
                )
                .first()
            )
            if linked_journey is not None:
                resolved_journey_public_id = str(linked_journey.public_id)
                resolved_binding_mode = "explicit"

        attached_todo = None
        if payload.next_todo is not None:
            attached_todo = CustomerActivityAttachedTodoCreate(
                title=payload.next_todo.title,
                business_type=payload.next_todo.business_type,
                assignee_id=payload.next_todo.assignee_id,
                due_at=payload.next_todo.due_at,
                grant_collaborator=payload.next_todo.grant_collaborator,
                member_role=payload.next_todo.member_role,
            )

        activity_create = CustomerActivityCreate(
            activity_kind=payload.activity_kind,
            source_content=clean_content,
            occurred_at=payload.occurred_at,
            deal_journey_public_id=resolved_journey_public_id,
            deal_journey_binding_mode=resolved_binding_mode,
            mentioned_user_ids=payload.mentioned_user_ids,
            grant_collaborator_user_ids=payload.grant_collaborator_user_ids,
            attached_todo=attached_todo,
        )

        def _complete_task_before_commit(write_result: CustomerActivityWriteResult) -> None:
            follow_up_task_crud.update(
                db,
                task,
                FollowUpTaskInternalUpdate(
                    status=FollowUpTaskStatus.COMPLETED,
                    completed_at=now,
                    completion_mode=FollowUpTaskCompletionMode.ACTIVITY,
                    completed_by=str(actor_uid),
                    completed_activity_id=int(write_result.activity.id),
                ),
                commit=False,
            )
            follow_up_task_event_crud.record_status_change(
                db,
                task=task,
                event_type=FollowUpTaskEventType.COMPLETED,
                actor_id=str(actor_uid),
                previous_status=FollowUpTaskStatus.OPEN,
                payload_json={
                    "completion_mode": FollowUpTaskCompletionMode.ACTIVITY,
                    "completed_activity_id": int(write_result.activity.id),
                },
                commit=False,
            )

        write_result = customer_activity_write_service.create_pending_from_form(
            db,
            obj_in=activity_create,
            customer_id=int(customer.id),
            creator_id=str(actor_uid),
            owner_id=str(actor_uid),
            team_id=team_id,
            operator_name=actor_user.name,
            source_task_id=int(task.id),
            before_commit=_complete_task_before_commit,
        )
        customer_activity_write_service.kick(write_result)
        db.refresh(task)
        return (
            task,
            int(write_result.activity.id),
            write_result.created_todo_public_id,
            list(write_result.granted_collaborator_user_ids),
        )


collaboration_todo_service = CollaborationTodoService()
