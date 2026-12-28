"""Periodic overdue reminder scanner for collaboration todos (CRM-319)."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from app.core.database import SessionLocal
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskKind,
    FollowUpTaskStatus,
)
from app.services.entity_access_service import entity_access_service
from app.services.outbound_notification_job_service import (
    OutboundNotificationJobRequest,
    outbound_notification_job_service,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

TODO_OVERDUE_SCAN_INTERVAL_SECONDS = 300
TODO_OVERDUE_WORK_HOUR_START = 9
TODO_OVERDUE_WORK_HOUR_END = 21


def is_reminder_work_hours(now: datetime) -> bool:
    """Q3=A: Overdue reminders trigger only between 09:00 and 21:00 business time."""
    return TODO_OVERDUE_WORK_HOUR_START <= now.hour < TODO_OVERDUE_WORK_HOUR_END


class TodoOverdueReminderScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def scan_once(
        self,
        db: Session | None = None,
        *,
        now: datetime | None = None,
        limit: int = 200,
    ) -> dict[str, int]:
        anchor_now = now or business_now()
        if not is_reminder_work_hours(anchor_now):
            return {
                "scanned": 0,
                "enqueued": 0,
                "suppressed": 0,
                "skipped_outside_hours": 1,
            }

        owns_session = db is None
        session = db if db is not None else SessionLocal()
        requests_to_kick: list[OutboundNotificationJobRequest] = []
        scanned = 0
        enqueued = 0
        suppressed = 0
        try:
            candidates = (
                session.query(FollowUpTask)
                .filter(
                    FollowUpTask.task_kind == FollowUpTaskKind.COLLABORATION,
                    FollowUpTask.status == FollowUpTaskStatus.OPEN,
                    FollowUpTask.due_at.isnot(None),
                    FollowUpTask.due_at < anchor_now,
                    FollowUpTask.overdue_reminded_at.is_(None),
                    FollowUpTask.reminder_suppressed_reason.is_(None),
                )
                .order_by(FollowUpTask.due_at.asc(), FollowUpTask.id.asc())
                .limit(limit)
                .all()
            )
            scanned = len(candidates)
            for task in candidates:
                invalidation_reason = entity_access_service.detect_entity_invalidation_reason(
                    session,
                    team_id=int(task.team_id),
                    entity_type=task.linked_entity_type,
                    entity_id=int(task.linked_entity_id) if task.linked_entity_id is not None else None,
                )
                if invalidation_reason is not None:
                    task.reminder_suppressed_reason = invalidation_reason
                    session.commit()
                    suppressed += 1
                    continue

                owner_text = str(task.owner_id or "").strip()
                if not owner_text.isdigit():
                    continue
                recipient_id = int(owner_text)

                updated = (
                    session.query(FollowUpTask)
                    .filter(
                        FollowUpTask.id == task.id,
                        FollowUpTask.team_id == task.team_id,
                        FollowUpTask.status == FollowUpTaskStatus.OPEN,
                        FollowUpTask.overdue_reminded_at.is_(None),
                        FollowUpTask.reminder_suppressed_reason.is_(None),
                    )
                    .update({"overdue_reminded_at": anchor_now}, synchronize_session=False)
                )
                if updated != 1:
                    session.rollback()
                    continue

                due_tag = task.due_at.strftime("%Y%m%d%H%M") if task.due_at else "nodue"
                request = outbound_notification_job_service.enqueue_business_event(
                    session,
                    team_id=int(task.team_id),
                    event_type=OutboundNotificationEventType.TODO_OVERDUE,
                    business_type="FOLLOW_UP_TASK",
                    business_id=int(task.id),
                    recipient_user_ids=[recipient_id],
                    actor_id=None,
                    payload_json={"task_public_id": task.public_id},
                    idempotency_key=f"{task.team_id}_todo_overdue_{task.id}_{due_tag}",
                    commit=False,
                )
                session.commit()
                if request is not None:
                    requests_to_kick.append(request)
                enqueued += 1
        finally:
            if owns_session:
                session.close()

        for request in requests_to_kick:
            outbound_notification_job_service.kick(request)

        return {
            "scanned": scanned,
            "enqueued": enqueued,
            "suppressed": suppressed,
            "skipped_outside_hours": 0,
        }

    async def _run_scheduler(self) -> None:
        while self._running:
            try:
                result = self.scan_once()
                if result["enqueued"] or result["suppressed"]:
                    logger.info("协作待办逾期扫描完成: %s", result)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("协作待办逾期扫描失败")
            await asyncio.sleep(TODO_OVERDUE_SCAN_INTERVAL_SECONDS)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_scheduler())
        logger.info("协作待办逾期提醒调度已启动")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("协作待办逾期提醒调度已停止")


todo_overdue_reminder_scheduler = TodoOverdueReminderScheduler()


def start_todo_overdue_reminder_scheduler() -> None:
    todo_overdue_reminder_scheduler.start()


def stop_todo_overdue_reminder_scheduler() -> None:
    todo_overdue_reminder_scheduler.stop()
