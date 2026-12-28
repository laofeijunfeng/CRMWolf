"""Domain service for manual cross-entity collaboration todos (CRM-319)."""

from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING
from uuid import uuid4

from app.crud.permission import permission_crud
from app.crud.sales_commitment import follow_up_task_crud, follow_up_task_event_crud
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTask,
    FollowUpTaskEventType,
    FollowUpTaskKind,
    FollowUpTaskSourceType,
    FollowUpTaskStatus,
)
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.schemas.sales_commitment import (
    CollaborationTodoCreateRequest,
    CollaborationTodoUpdateRequest,
    FollowUpTaskInternalCreate,
    FollowUpTaskInternalUpdate,
)
from app.services.entity_access_service import entity_access_service
from app.services.outbound_notification_job_service import (
    OutboundNotificationJobRequest,
    outbound_notification_job_service,
)
from app.utils.time import business_now, normalize_due_at

if TYPE_CHECKING:
    from collections.abc import Collection

    from sqlalchemy.orm import Session


def can_user_operate_task(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    task: FollowUpTask,
    permission_codes: Collection[str] | None = None,
) -> bool:
    """Q2=A: Collaboration todos may be operated by assignee, creator, or follow_up_task:operate:all."""
    uid = str(user_id)
    if task.owner_id == uid:
        return True
    if task.task_kind == FollowUpTaskKind.COLLABORATION and task.creator_id == uid:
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

        source_key = f"manual_{uuid4().hex}"
        task_hash = hashlib.sha256(source_key.encode("utf-8")).hexdigest()

        task = follow_up_task_crud.create(
            db,
            FollowUpTaskInternalCreate(
                team_id=team_id,
                customer_id=context.customer_id,
                deal_journey_id=context.deal_journey_id,
                task_kind=FollowUpTaskKind.COLLABORATION,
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
                "linked_entity_type": context.entity_type,
                "linked_entity_id": context.entity_id,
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
        if task.task_kind != FollowUpTaskKind.COLLABORATION:
            raise ValueError("仅协作待办支持编辑与改派")
        if task.status != FollowUpTaskStatus.OPEN:
            raise ValueError("仅待处理状态的协作待办支持编辑")
        if not can_user_operate_task(db, team_id=team_id, user_id=actor_user_id, task=task):
            raise PermissionError("无权操作该协作待办")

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

        if not updates:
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


collaboration_todo_service = CollaborationTodoService()
