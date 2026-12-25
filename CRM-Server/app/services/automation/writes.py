"""Controlled CRM write adapters executed strictly after human confirmation (O4 / Q3=A)."""
# ruff: noqa: RUF001 -- Chinese user-facing errors and summaries use native punctuation.

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from app.core.deps import has_customer_right
from app.crud.customer import contact_crud, customer_crud
from app.crud.permission import permission_crud
from app.crud.sales_commitment import follow_up_task_crud, follow_up_task_event_crud
from app.models.automation import (
    AutomationConfirmation,
    AutomationConfirmationStatus,
    AutomationRun,
    AutomationRunStatus,
)
from app.models.sales_commitment import (
    DueAtGranularity,
    FollowUpTaskEventType,
    FollowUpTaskSourceType,
)
from app.schemas.customer_activity import CustomerActivityCreate
from app.schemas.sales_commitment import FollowUpTaskInternalCreate
from app.services.assistant.entity_forms import EntityFormError
from app.services.assistant.entity_forms.contact_supplement import apply_contact_supplement
from app.services.automation.actions import ALLOWED_CONFIRM_WRITE_KEYS
from app.services.customer_activity_access_policy import (
    CustomerActivityAccessDeniedError,
    CustomerActivityCustomerNotFoundError,
    customer_activity_access_policy,
)
from app.services.customer_activity_ai_job_service import CustomerActivityAIJobRequest, customer_activity_ai_job_service
from app.services.customer_activity_contracts import CustomerActivitySubmissionSource
from app.services.customer_activity_write_service import customer_activity_write_service
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.user import User


class AutomationPermissionDeniedError(PermissionError):
    """Raised when the confirmer lacks target write permission (card stays PENDING per invariant 12)."""


class AutomationWriteConflictError(ValueError):
    """Raised on optimistic-lock conflict (card stays PENDING for user review)."""


class AutomationWriteFatalError(RuntimeError):
    """Raised when a confirmed write fails non-retryably (e.g., deleted target or forbidden key)."""


def _user_permission_codes(db: Session, team_id: int, user: User) -> set[str]:
    return {perm.code for perm in permission_crud.get_user_permissions(db, int(user.id), team_id)}


def verify_target_write_permission(
    db: Session,
    *,
    team_id: int,
    user: User,
    confirmation: AutomationConfirmation,
) -> None:
    """Re-verify operator's live CRM write permission on the target record (Q2=A, Q3=A)."""
    write_key = str(confirmation.write_key)
    if write_key not in ALLOWED_CONFIRM_WRITE_KEYS:
        raise AutomationWriteFatalError(f"动作「{write_key}」不允许通过自动化写入 CRM")

    codes = _user_permission_codes(db, team_id, user)
    if write_key in {"customer_activity", "follow_up_task"}:
        try:
            customer_activity_access_policy.resolve_customer(
                db,
                customer_identifier=int(confirmation.target_id),
                team_id=team_id,
                user_id=int(user.id),
                permission_codes=codes,
            )
        except CustomerActivityCustomerNotFoundError as exc:
            raise AutomationWriteFatalError("目标客户已不存在，无法写入") from exc
        except CustomerActivityAccessDeniedError as exc:
            raise AutomationPermissionDeniedError("你没有该客户的写跟进权限，未写入 CRM") from exc
        return

    if write_key == "contact_supplement":
        contact = contact_crud.get_by_id(db, int(confirmation.target_id), team_id)
        if contact is None:
            raise AutomationWriteFatalError("目标联系人已不存在，无法写入")
        customer = customer_crud.get_by_id(db, int(contact.customer_id), team_id)
        if customer is None:
            raise AutomationWriteFatalError("目标联系人所属客户已不存在，无法写入")
        if not has_customer_right(db, customer, team_id, user.id, "contact", codes):
            raise AutomationPermissionDeniedError("你没有该客户联系人的编辑权限，未写入 CRM")
        return

    raise AutomationWriteFatalError(f"不支持的写入类型：{write_key}")


def _parse_due_at(raw_due: object) -> datetime:
    if isinstance(raw_due, datetime):
        return raw_due
    if isinstance(raw_due, str) and raw_due.strip():
        text = raw_due.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
            return parsed.replace(tzinfo=None)
        except ValueError:
            pass
        try:
            day = datetime.strptime(text[:10], "%Y-%m-%d").date()
            return datetime.combine(day, time(18, 0, 0))
        except ValueError:
            pass
    default_day = (business_now() + timedelta(days=2)).date()
    return datetime.combine(default_day, time(18, 0, 0))


def _update_run_after_confirmation_change(db: Session, run: AutomationRun) -> None:
    pending_count = (
        db.query(AutomationConfirmation)
        .filter(
            AutomationConfirmation.run_id == run.id,
            AutomationConfirmation.status == AutomationConfirmationStatus.PENDING,
        )
        .count()
    )
    run.pending_confirmations_count = pending_count
    if run.status == AutomationRunStatus.WAITING_CONFIRMATION and pending_count == 0:
        has_failed = (
            db.query(AutomationConfirmation)
            .filter(
                AutomationConfirmation.run_id == run.id,
                AutomationConfirmation.status == AutomationConfirmationStatus.FAILED,
            )
            .count()
            > 0
        )
        run.status = AutomationRunStatus.FAILED if has_failed else AutomationRunStatus.COMPLETED
        run.finished_at = business_now()
    db.add(run)


def execute_confirmed_write(
    db: Session,
    *,
    team_id: int,
    user: User,
    confirmation: AutomationConfirmation,
    run: AutomationRun,
) -> tuple[dict[str, Any], CustomerActivityAIJobRequest | None]:
    """Execute one confirmed write atomically with confirmation status transition."""
    verify_target_write_permission(db, team_id=team_id, user=user, confirmation=confirmation)

    write_key = str(confirmation.write_key)
    payload = dict(confirmation.payload_json or {})
    now = business_now()

    if write_key == "customer_activity":
        content = str(payload.get("content") or payload.get("source_content") or "").strip()
        if not content:
            raise AutomationWriteFatalError("动态正文不能为空")
        title = str(payload.get("title") or "").strip() or None
        activity_kind = str(payload.get("activity_kind") or "FOLLOW_UP_RECORD")
        next_action = str(payload.get("next_action") or "").strip() or None
        next_follow_time = _parse_due_at(payload["next_follow_time"]) if payload.get("next_follow_time") else None
        obj_in = CustomerActivityCreate(
            activity_kind=activity_kind,
            title=title,
            source_content=content,
            submission_source=CustomerActivitySubmissionSource.AUTOMATION.value,
            submission_id=None,
            submission_fingerprint=None,
            content_json=None,
            summary=None,
            deal_journey_public_id=None,
            next_action=next_action,
            next_action_source="USER" if next_action else None,
            next_follow_time=next_follow_time,
            next_follow_time_source="USER" if next_follow_time else None,
            occurred_at=now,
        )
        submission_id = f"automation_confirm:{confirmation.public_id}"
        receipt_box: dict[str, Any] = {}

        def _mark_confirmed(write_result: Any) -> None:  # noqa: ANN401
            receipt = {
                "write_key": write_key,
                "resource_type": "customer_activity",
                "resource_id": int(write_result.activity.id),
                "target_public_id": confirmation.target_public_id,
                "summary": f"已新增客户动态「{write_result.activity.title or '跟进记录'}」并入队整理评分",
            }
            receipt_box.update(receipt)
            confirmation.status = AutomationConfirmationStatus.CONFIRMED
            confirmation.confirmed_by = int(user.id)
            confirmation.confirmed_at = now
            confirmation.receipt_json = receipt
            confirmation.error_message = None
            db.add(confirmation)
            _update_run_after_confirmation_change(db, run)

        result = customer_activity_write_service.create_pending_from_automation(
            db,
            obj_in=obj_in,
            customer_id=int(confirmation.target_id),
            creator_id=str(user.id),
            owner_id=str(user.id),
            team_id=team_id,
            operator_name=str(user.name or ""),
            submission_id=submission_id,
            before_commit=_mark_confirmed,
        )
        if not receipt_box:
            # Replayed existing submission_id; ensure confirmation reflects it atomically.
            receipt_box = {
                "write_key": write_key,
                "resource_type": "customer_activity",
                "resource_id": int(result.activity.id),
                "target_public_id": confirmation.target_public_id,
                "summary": "已新增客户动态（幂等复用）",
            }
            confirmation.status = AutomationConfirmationStatus.CONFIRMED
            confirmation.confirmed_by = int(user.id)
            confirmation.confirmed_at = now
            confirmation.receipt_json = receipt_box
            db.add(confirmation)
            _update_run_after_confirmation_change(db, run)
            db.commit()
        return receipt_box, result.ai_job

    if write_key == "follow_up_task":
        title = str(payload.get("title") or "").strip()
        if not title:
            raise AutomationWriteFatalError("跟进任务标题不能为空")
        description = str(payload.get("description") or "").strip() or None
        due_at = _parse_due_at(payload.get("due_at"))
        owner_id = str(payload.get("owner_id") or user.id)
        source_key = f"automation_confirm:{confirmation.public_id}"
        hash_raw = json.dumps(
            {"title": title, "due_at": due_at.isoformat(), "customer_id": int(confirmation.target_id)},
            ensure_ascii=False,
            sort_keys=True,
        )
        task_hash = hashlib.sha256(hash_raw.encode("utf-8")).hexdigest()
        existing = follow_up_task_crud.get_by_source_hash(
            db,
            team_id=team_id,
            source_type=FollowUpTaskSourceType.AUTOMATION,
            source_key=source_key,
            task_hash=task_hash,
        )
        if existing is None:
            row = follow_up_task_crud.create(
                db,
                FollowUpTaskInternalCreate(
                    team_id=team_id,
                    customer_id=int(confirmation.target_id),
                    commitment_id=None,
                    deal_journey_id=None,
                    owner_id=owner_id,
                    creator_id=str(user.id),
                    title=title[:255],
                    description=description,
                    due_at=due_at,
                    due_at_text=due_at.strftime("%Y-%m-%d"),
                    due_at_granularity=DueAtGranularity.DATE,
                    due_at_timezone="Asia/Shanghai",
                    status="OPEN",
                    source_type=FollowUpTaskSourceType.AUTOMATION,
                    source_activity_id=None,
                    source_key=source_key,
                    source_public_id=confirmation.public_id,
                    confidence=1.0,
                    task_hash=task_hash,
                    evidence_json={
                        "automation_run_public_id": run.public_id,
                        "confirmation_public_id": confirmation.public_id,
                        "evidence": confirmation.evidence_json or [],
                    },
                ),
                commit=False,
            )
            follow_up_task_event_crud.record_status_change(
                db,
                task=row,
                event_type=FollowUpTaskEventType.CREATED,
                actor_id=str(user.id),
                previous_status=None,
                commit=False,
            )
        else:
            row = existing

        receipt = {
            "write_key": write_key,
            "resource_type": "follow_up_task",
            "resource_id": int(row.id),
            "resource_public_id": str(row.public_id),
            "summary": f"已新建跟进任务「{row.title}」",
        }
        confirmation.status = AutomationConfirmationStatus.CONFIRMED
        confirmation.confirmed_by = int(user.id)
        confirmation.confirmed_at = now
        confirmation.receipt_json = receipt
        confirmation.error_message = None
        db.add(confirmation)
        _update_run_after_confirmation_change(db, run)
        db.commit()
        return receipt, None

    if write_key == "contact_supplement":
        contact = contact_crud.get_by_id(db, int(confirmation.target_id), team_id)
        if contact is None:
            raise AutomationWriteFatalError("目标联系人已不存在，无法写入")
        expected_rev = payload.get("expected_revision")
        try:
            updated, outcome, summary, new_rev = apply_contact_supplement(
                db,
                team_id=team_id,
                customer_id=int(contact.customer_id),
                contact_id=int(contact.id),
                expected_revision=int(expected_rev) if isinstance(expected_rev, int) else None,
                remark_append=payload.get("remark_append") or payload.get("remark"),
                wechat_id=payload.get("wechat_id"),
                email=payload.get("email"),
                reports_to=int(payload["reports_to"]) if str(payload.get("reports_to") or "").isdigit() else None,
                commit=False,
            )
        except EntityFormError as exc:
            detail = "；".join(exc.errors.values())
            raise AutomationWriteConflictError(detail or "联系人资料已变化，请核对后重试") from exc

        receipt = {
            "write_key": write_key,
            "resource_type": "contact",
            "resource_id": int(updated.id),
            "outcome": outcome,
            "new_revision": new_rev,
            "summary": summary,
        }
        confirmation.status = AutomationConfirmationStatus.CONFIRMED
        confirmation.confirmed_by = int(user.id)
        confirmation.confirmed_at = now
        confirmation.receipt_json = receipt
        confirmation.error_message = None
        db.add(confirmation)
        _update_run_after_confirmation_change(db, run)
        db.commit()
        return receipt, None

    raise AutomationWriteFatalError(f"不支持的写入类型：{write_key}")


def kick_activity_ai_job(job: CustomerActivityAIJobRequest | None) -> None:
    if job is not None:
        customer_activity_ai_job_service.kick(job)
