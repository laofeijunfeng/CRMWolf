"""Confirmation card lifecycle: create, inspect (Q2=A), edit draft (Q6=A), confirm, cancel and expire."""
# ruff: noqa: RUF001 -- Chinese user-facing messages use native punctuation.

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from app.core.config import get_settings
from app.models.automation import (
    Automation,
    AutomationConfirmation,
    AutomationConfirmationStatus,
    AutomationRun,
)
from app.services.automation.actions import ACTION_BY_KEY, ALLOWED_CONFIRM_WRITE_KEYS
from app.services.automation.writes import (
    AutomationPermissionDeniedError,
    AutomationWriteConflictError,
    AutomationWriteFatalError,
    _update_run_after_confirmation_change,
    execute_confirmed_write,
    kick_activity_ai_job,
    verify_target_write_permission,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.models.user import User


class ConfirmationNotFoundError(LookupError):
    pass


class ConfirmationStateError(ValueError):
    def __init__(self, message: str, *, code: str = "INVALID_STATE") -> None:
        super().__init__(message)
        self.code = code


def create_confirmation_card(
    db: Session,
    *,
    team_id: int,
    automation_id: int,
    run_id: int,
    step_index: int,
    write_key: str,
    target_type: str,
    target_id: int,
    target_public_id: str | None,
    target_name: str,
    payload: dict[str, Any],
    evidence: list[dict[str, Any]],
    confirmer_tokens: list[str],
    confirmer_user_ids: list[int],
    ttl_days: int | None = None,
) -> AutomationConfirmation:
    if write_key not in ALLOWED_CONFIRM_WRITE_KEYS:
        raise ValueError(f"动作「{write_key}」不允许生成确认卡")
    existing = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.run_id == run_id,
            AutomationConfirmation.step_index == step_index,
            AutomationConfirmation.write_key == write_key,
        )
        .first()
    )
    if existing is not None:
        return existing

    settings = get_settings()
    days = ttl_days if ttl_days is not None else max(1, settings.AUTOMATION_CONFIRMATION_TTL_DAYS)
    now = business_now()
    row = AutomationConfirmation(
        team_id=team_id,
        automation_id=automation_id,
        run_id=run_id,
        step_index=step_index,
        write_key=write_key,
        action_label=ACTION_BY_KEY[write_key].label,
        target_type=target_type,
        target_id=target_id,
        target_public_id=target_public_id,
        target_name=target_name[:255],
        status=AutomationConfirmationStatus.PENDING,
        version=1,
        payload_json=payload,
        evidence_json=evidence,
        confirmer_tokens_json=confirmer_tokens,
        confirmer_user_ids_json=confirmer_user_ids,
        expires_at=now + timedelta(days=days),
        created_time=now,
        updated_time=now,
    )
    db.add(row)
    db.flush()
    return row


def get_confirmation_for_user(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    user: User,
) -> tuple[AutomationConfirmation, Automation, AutomationRun, bool, str | None]:
    """Load one confirmation card for the standalone confirm page (Q2=A).

    Returns (card, automation, run, can_confirm, denial_reason).
    """
    card = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.team_id == team_id,
            AutomationConfirmation.public_id == public_id,
        )
        .first()
    )
    if card is None:
        raise ConfirmationNotFoundError("确认卡不存在")
    automation = db.query(Automation).filter(Automation.id == card.automation_id, Automation.team_id == team_id).one()
    run = db.query(AutomationRun).filter(AutomationRun.id == card.run_id, AutomationRun.team_id == team_id).one()

    now = business_now()
    if card.status == AutomationConfirmationStatus.PENDING and card.expires_at <= now:
        card.status = AutomationConfirmationStatus.EXPIRED
        card.updated_time = now
        db.add(card)
        _update_run_after_confirmation_change(db, run)
        db.commit()

    can_confirm, denial_reason = evaluate_confirmation_access(db, team_id=team_id, card=card, user=user)
    return card, automation, run, can_confirm, denial_reason


def evaluate_confirmation_access(
    db: Session,
    *,
    team_id: int,
    card: AutomationConfirmation,
    user: User,
) -> tuple[bool, str | None]:
    """Evaluate whether user can currently confirm/edit this card without mutating state."""
    if card.status != AutomationConfirmationStatus.PENDING:
        return False, None
    if card.expires_at <= business_now():
        return False, "该确认卡已过期，无法再确认写入"

    confirmer_ids = list(card.confirmer_user_ids_json or [])
    if confirmer_ids and int(user.id) not in confirmer_ids:
        return False, "你不在该自动化的指定确认人名单中"

    try:
        verify_target_write_permission(db, team_id=team_id, user=user, confirmation=card)
    except (AutomationPermissionDeniedError, AutomationWriteFatalError) as exc:
        return False, str(exc)

    return True, None

def edit_confirmation_draft(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    user: User,
    expected_version: int,
    updates: dict[str, Any],
) -> AutomationConfirmation:
    """Update draft payload fields in-place without re-invoking the LLM (Q6=A)."""
    card = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.team_id == team_id,
            AutomationConfirmation.public_id == public_id,
        )
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )
    if card is None:
        raise ConfirmationNotFoundError("确认卡不存在")
    if card.status != AutomationConfirmationStatus.PENDING:
        raise ConfirmationStateError("该确认卡已处理，无法修改", code="ALREADY_RESOLVED")
    if card.expires_at <= business_now():
        raise ConfirmationStateError("该确认卡已过期，无法修改", code="EXPIRED")
    if int(card.version) != expected_version:
        raise ConfirmationStateError("确认卡已被他人更新，请刷新后重试", code="VERSION_CONFLICT")

    confirmer_ids = list(card.confirmer_user_ids_json or [])
    if confirmer_ids and int(user.id) not in confirmer_ids:
        raise AutomationPermissionDeniedError("你不在该确认卡的指定确认人名单中")
    verify_target_write_permission(db, team_id=team_id, user=user, confirmation=card)

    allowed_fields = {
        "customer_activity": {"title", "content", "source_content", "activity_kind", "next_action", "next_follow_time"},
        "follow_up_task": {"title", "description", "due_at", "owner_id"},
        "contact_supplement": {"remark_append", "wechat_id", "email", "reports_to"},
    }.get(str(card.write_key), set())

    merged = dict(card.payload_json or {})
    for key, val in updates.items():
        if key in allowed_fields:
            merged[key] = val
    card.payload_json = merged
    card.version = int(card.version) + 1
    card.updated_time = business_now()
    db.add(card)
    db.commit()
    db.refresh(card)
    return card


def confirm_card(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    user: User,
) -> AutomationConfirmation:
    """Confirm and execute the CRM write atomically, idempotently returning receipt on duplicate confirm."""
    card = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.team_id == team_id,
            AutomationConfirmation.public_id == public_id,
        )
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )
    if card is None:
        raise ConfirmationNotFoundError("确认卡不存在")

    # Idempotent replay: already confirmed returns the original receipt without duplicating CRM writes.
    if card.status == AutomationConfirmationStatus.CONFIRMED:
        return card
    if card.status == AutomationConfirmationStatus.CANCELLED:
        raise ConfirmationStateError("该确认卡已取消，未写入 CRM", code="CANCELLED")
    if card.status == AutomationConfirmationStatus.FAILED:
        raise ConfirmationStateError(card.error_message or "该确认卡写入失败且不可重试", code="FAILED")

    run = (
        db.query(AutomationRun)
        .filter(AutomationRun.id == card.run_id, AutomationRun.team_id == team_id)
        .populate_existing()
        .with_for_update()
        .one()
    )
    now = business_now()
    if card.status == AutomationConfirmationStatus.EXPIRED or card.expires_at <= now:
        card.status = AutomationConfirmationStatus.EXPIRED
        card.updated_time = now
        db.add(card)
        _update_run_after_confirmation_change(db, run)
        db.commit()
        raise ConfirmationStateError("该确认卡已过期，未写入 CRM", code="EXPIRED")

    confirmer_ids = list(card.confirmer_user_ids_json or [])
    if confirmer_ids and int(user.id) not in confirmer_ids:
        raise AutomationPermissionDeniedError("你不在该确认卡的指定确认人名单中，未写入 CRM")

    try:
        _, ai_job = execute_confirmed_write(db, team_id=team_id, user=user, confirmation=card, run=run)
    except AutomationPermissionDeniedError:
        # Invariant 12 (CRM-296): pre-write permission denial leaves card PENDING so authorized confirmer can act.
        raise
    except AutomationWriteConflictError:
        # Optimistic lock conflict on target contact keeps card PENDING for review.
        raise
    except AutomationWriteFatalError as exc:
        card.status = AutomationConfirmationStatus.FAILED
        card.confirmed_by = int(user.id)
        card.confirmed_at = now
        card.error_message = str(exc)
        db.add(card)
        _update_run_after_confirmation_change(db, run)
        db.commit()
        raise ConfirmationStateError(str(exc), code="WRITE_FAILED") from exc

    kick_activity_ai_job(ai_job)
    db.refresh(card)
    return card


def cancel_card(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    user: User,
) -> AutomationConfirmation:
    card = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.team_id == team_id,
            AutomationConfirmation.public_id == public_id,
        )
        .populate_existing()
        .with_for_update()
        .one_or_none()
    )
    if card is None:
        raise ConfirmationNotFoundError("确认卡不存在")
    if card.status == AutomationConfirmationStatus.CANCELLED:
        return card
    if card.status != AutomationConfirmationStatus.PENDING:
        raise ConfirmationStateError("该确认卡已处理，无法取消", code="ALREADY_RESOLVED")

    confirmer_ids = list(card.confirmer_user_ids_json or [])
    if confirmer_ids and int(user.id) not in confirmer_ids:
        raise AutomationPermissionDeniedError("你不在该确认卡的指定确认人名单中")

    run = (
        db.query(AutomationRun)
        .filter(AutomationRun.id == card.run_id, AutomationRun.team_id == team_id)
        .populate_existing()
        .with_for_update()
        .one()
    )
    now = business_now()
    card.status = AutomationConfirmationStatus.CANCELLED
    card.confirmed_by = int(user.id)
    card.confirmed_at = now
    card.updated_time = now
    db.add(card)
    _update_run_after_confirmation_change(db, run)
    db.commit()
    db.refresh(card)
    return card


def expire_overdue_confirmations(db: Session, *, now: datetime | None = None) -> int:
    current = now or business_now()
    rows = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.status == AutomationConfirmationStatus.PENDING,
            AutomationConfirmation.expires_at <= current,
        )
        .all()
    )
    if not rows:
        return 0
    affected_run_ids: set[int] = set()
    for card in rows:
        card.status = AutomationConfirmationStatus.EXPIRED
        card.updated_time = current
        db.add(card)
        affected_run_ids.add(int(card.run_id))
    for run_id in affected_run_ids:
        run = db.query(AutomationRun).filter(AutomationRun.id == run_id).first()
        if run is not None:
            _update_run_after_confirmation_change(db, run)
    db.commit()
    return len(rows)
