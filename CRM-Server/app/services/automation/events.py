"""Durable automation event inbox enqueue and low-latency background wake-up (O3)."""
# ruff: noqa: RUF001 -- Chinese log messages use native punctuation.

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy.exc import IntegrityError

from app.core.app_loop import run_on_app_loop
from app.models.automation import AutomationEvent, AutomationEventStatus
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def enqueue_in_transaction(
    db: Session,
    *,
    team_id: int,
    event_key: str,
    source_kind: str,
    event_type: str,
    automation_id: int | None = None,
    object_type: str | None = None,
    object_id: str | int | None = None,
    object_public_id: str | None = None,
    object_name: str | None = None,
    payload: dict[str, Any] | None = None,
    next_process_at: datetime | None = None,
) -> AutomationEvent | None:
    """Write one durable inbox event inside caller transaction using a SAVEPOINT.

    Idempotency conflicts or inbox-side errors are isolated via ``db.begin_nested()`` so
    they never roll back or break the enclosing CRM business transaction.
    """
    normalized_key = event_key[:200]
    try:
        with db.begin_nested():
            existing = (
                db.query(AutomationEvent)
                .filter(
                    AutomationEvent.team_id == team_id,
                    AutomationEvent.event_key == normalized_key,
                )
                .first()
            )
            if existing is not None:
                return existing
            row = AutomationEvent(
                team_id=team_id,
                event_key=normalized_key,
                source_kind=source_kind,
                event_type=event_type,
                automation_id=automation_id,
                object_type=object_type,
                object_id=str(object_id) if object_id is not None else None,
                object_public_id=object_public_id,
                object_name=object_name[:255] if isinstance(object_name, str) else None,
                payload_json=payload or {},
                status=AutomationEventStatus.PENDING,
                next_process_at=next_process_at or business_now(),
                created_time=business_now(),
            )
            db.add(row)
            db.flush()
            return row
    except IntegrityError:
        return (
            db.query(AutomationEvent)
            .filter(
                AutomationEvent.team_id == team_id,
                AutomationEvent.event_key == normalized_key,
            )
            .first()
        )
    except Exception:
        logger.exception("写入自动化事件收件箱失败，已隔离不影响主事务: team_id=%s key=%s", team_id, normalized_key)
        return None


def enqueue_deal_journey_event(
    db: Session,
    *,
    team_id: int,
    customer_id: int,
    deal_journey_id: int | None,
    event_type: str,
    source_type: str,
    source_id: int | None,
    event_time: datetime,
    actor_id: str | None = None,
    summary: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AutomationEvent | None:
    key = f"event:{source_type}:{source_id or 0}:{event_type}:{event_time.isoformat()}"
    return enqueue_in_transaction(
        db,
        team_id=team_id,
        event_key=key,
        source_kind="event",
        event_type=event_type,
        object_type=source_type,
        object_id=source_id,
        object_name=summary,
        payload={
            "customer_id": customer_id,
            "deal_journey_id": deal_journey_id,
            "source_type": source_type,
            "source_id": source_id,
            "actor_id": actor_id,
            "summary": summary,
            "metadata": metadata or {},
        },
    )


def enqueue_approval_event(
    db: Session,
    *,
    team_id: int,
    approval_id: int,
    business_type: str,
    business_id: int | None,
    status: str,
    actor_id: str | None = None,
    comment: str | None = None,
) -> AutomationEvent | None:
    normalized = status.lower()
    event_type = f"approval_{normalized}"
    key = f"approval:{approval_id}:{normalized}"
    return enqueue_in_transaction(
        db,
        team_id=team_id,
        event_key=key,
        source_kind="event",
        event_type=event_type,
        object_type="approval",
        object_id=approval_id,
        payload={
            "approval_id": approval_id,
            "business_type": business_type,
            "business_id": business_id,
            "status": status,
            "actor_id": actor_id,
            "comment": comment,
        },
    )


def kick_event_consumer() -> None:
    """Best-effort low-latency wake-up of the automation recovery consumer after commit."""
    try:
        from app.tasks.automation_recovery import automation_recovery_scheduler

        run_on_app_loop(automation_recovery_scheduler.kick_once, "automation_recovery_kick")
    except Exception:
        logger.debug("自动化后台唤醒跳过（可能未绑定应用事件循环）")
