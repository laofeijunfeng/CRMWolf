"""Transactional application seam for customer-activity writes.

Every activity revision that can affect downstream semantics is committed with
its durable post-commit job and canonical customer-intelligence run. Immediate
execution is deliberately outside this module; recovery owns correctness while
callers may kick the returned requests after commit for low latency.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from app.crud.assistant_follow_up_projection_job import (
    AssistantFollowUpProjectionJobCRUD,
    assistant_follow_up_projection_job_crud,
)
from app.crud.customer_activity import CustomerActivityCRUD, customer_activity_crud
from app.crud.customer_activity_ai_job import CustomerActivityAIJobCRUD, customer_activity_ai_job_crud
from app.crud.customer_activity_post_commit_job import (
    CustomerActivityPostCommitJobCRUD,
    customer_activity_post_commit_job_crud,
)
from app.services.assistant_follow_up_projection_job_service import (
    AssistantFollowUpProjectionJobRequest,
    AssistantFollowUpProjectionJobService,
    assistant_follow_up_projection_job_service,
)
from app.services.customer_activity_ai_job_service import (
    CustomerActivityAIJobRequest,
    CustomerActivityAIJobService,
    customer_activity_ai_job_service,
)
from app.services.customer_activity_contracts import (
    CustomerActivityEffectivenessStatus,
    CustomerActivityProcessingStatus,
    CustomerActivitySubmissionSource,
)
from app.services.customer_activity_field_provenance import can_apply_ai_extracted_value
from app.services.customer_activity_post_commit_job_service import (
    CustomerActivityPostCommitJobRequest,
    CustomerActivityPostCommitJobService,
    customer_activity_post_commit_job_service,
)
from app.services.follow_up_task_confirmation_cleanup_service import (
    FollowUpTaskConfirmationCancelReason,
    FollowUpTaskConfirmationCleanupService,
    follow_up_task_confirmation_cleanup_service,
)
from app.services.outbound_notification_job_service import (
    OutboundNotificationJobRequest,
    outbound_notification_job_service,
)

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.models.customer_activity import CustomerActivity
    from app.schemas.customer import CustomerMemberRole
    from app.schemas.customer_activity import CustomerActivityCreate


@dataclass(frozen=True)
class CustomerActivityFinalization:
    """Canonical structured content (scoring retired in CRM-332; score fields nullable for legacy callers)."""

    title: str | None
    content_json: dict
    summary: str | None
    next_action: str | None
    next_action_source: str | None
    next_follow_time: datetime | None
    next_follow_time_source: str | None
    effectiveness_score: int | None = None
    effectiveness_is_valid: bool | None = None
    effectiveness_reason: str | None = None
    effectiveness_detail_json: str | None = None
    brief_summary: str | None = None


@dataclass(frozen=True)
class CustomerActivityWriteResult:
    activity: CustomerActivity
    activity_revision: int
    post_commit_job: CustomerActivityPostCommitJobRequest | None
    ai_job: CustomerActivityAIJobRequest | None = None
    follow_up_projection_job: AssistantFollowUpProjectionJobRequest | None = None
    created_todo_public_id: str | None = None
    granted_collaborator_user_ids: tuple[int, ...] = ()
    outbound_notification_jobs: tuple[OutboundNotificationJobRequest, ...] = ()

@dataclass(frozen=True)
class CustomerActivityDeleteResult:
    activity_id: int


class CustomerActivityDurableWorkPolicy(StrEnum):
    ALWAYS = "ALWAYS"
    ON_REVISION_CHANGE = "ON_REVISION_CHANGE"


CustomerActivityBeforeCommit = Callable[[CustomerActivityWriteResult], None]


class CustomerActivityFinalizationError(ValueError):
    """Base error for deterministic AI-job finalization races."""


class CustomerActivitySourceDeletedError(CustomerActivityFinalizationError):
    """The source activity no longer exists when finalization begins."""


class CustomerActivityRevisionSupersededError(CustomerActivityFinalizationError):
    """The queued activity revision is no longer current."""


class CustomerActivitySubmissionSourceError(CustomerActivityFinalizationError):
    """The source is not eligible for background AI finalization."""


class CustomerActivitySubmissionConflictError(CustomerActivityFinalizationError):
    """A submission id was reused with a different request or incomplete record."""


def _form_submission_fingerprint(*, obj_in: CustomerActivityCreate, customer_id: int, team_id: int) -> str:
    payload = obj_in.model_dump(mode="json")
    payload.pop("submission_id", None)
    payload.pop("submission_source", None)
    payload.pop("submission_fingerprint", None)
    payload["customer_id"] = customer_id
    payload["team_id"] = team_id
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CustomerActivityWriteService:
    """Own the atomic activity-write/outbox transaction behind one interface."""

    def __init__(
        self,
        *,
        activity_crud: CustomerActivityCRUD | None = None,
        ai_job_crud: CustomerActivityAIJobCRUD | None = None,
        post_commit_job_crud: CustomerActivityPostCommitJobCRUD | None = None,
        follow_up_projection_job_crud: AssistantFollowUpProjectionJobCRUD | None = None,
        ai_job_service: CustomerActivityAIJobService | None = None,
        post_commit_job_service: CustomerActivityPostCommitJobService | None = None,
        confirmation_cleanup_service: FollowUpTaskConfirmationCleanupService | None = None,
        follow_up_projection_job_service: AssistantFollowUpProjectionJobService | None = None,
    ) -> None:
        self.activity_crud = activity_crud or customer_activity_crud
        self.ai_job_crud = ai_job_crud or customer_activity_ai_job_crud
        self.post_commit_job_crud = post_commit_job_crud or customer_activity_post_commit_job_crud
        self.follow_up_projection_job_crud = (
            follow_up_projection_job_crud or assistant_follow_up_projection_job_crud
        )
        self.ai_job_service = ai_job_service or customer_activity_ai_job_service
        self.post_commit_job_service = post_commit_job_service or customer_activity_post_commit_job_service
        self.confirmation_cleanup_service = confirmation_cleanup_service or follow_up_task_confirmation_cleanup_service
        self.follow_up_projection_job_service = (
            follow_up_projection_job_service or assistant_follow_up_projection_job_service
        )

    def create_pending_from_form(
        self,
        db: Session,
        *,
        obj_in: CustomerActivityCreate,
        customer_id: int,
        creator_id: str,
        team_id: int,
        operator_name: str | None = None,
        original_lead_id: int | None = None,
        owner_id: str | None = None,
        source_task_id: int | None = None,
        before_commit: CustomerActivityBeforeCommit | None = None,
    ) -> CustomerActivityWriteResult:

        submission_id = getattr(obj_in, "submission_id", None)
        submission_fingerprint = (
            _form_submission_fingerprint(obj_in=obj_in, customer_id=customer_id, team_id=team_id)
            if submission_id
            else None
        )
        if submission_id:
            existing = self.activity_crud.get_by_submission_id(
                db, team_id=team_id, submission_id=submission_id
            )
            if existing is not None:
                if (
                    existing.submission_source != CustomerActivitySubmissionSource.FORM.value
                    or existing.submission_fingerprint != submission_fingerprint
                ):
                    raise CustomerActivitySubmissionConflictError(
                        "submission_id 已被其他请求使用\uff0c不能复用。"
                    )
                ai_job = self.ai_job_crud.get_by_identity(
                    db,
                    team_id=team_id,
                    activity_id=int(existing.id),
                    activity_revision=int(existing.activity_revision or 1),
                )
                if ai_job is None:
                    raise CustomerActivitySubmissionConflictError(
                        "submission_id 对应的客户活动缺少原始 AIJob\uff0c不能安全重放。"
                    )
                return CustomerActivityWriteResult(
                    activity=existing,
                    activity_revision=int(existing.activity_revision or 1),
                    post_commit_job=None,
                    ai_job=CustomerActivityAIJobRequest(
                        job_public_id=ai_job.public_id,
                        team_id=team_id,
                    ),
                )

        try:
            activity = self.activity_crud.create(
                db=db,
                obj_in=obj_in,
                customer_id=customer_id,
                creator_id=creator_id,
                team_id=team_id,
                operator_name=operator_name,
                original_lead_id=original_lead_id,
                owner_id=owner_id,
                submission_source=CustomerActivitySubmissionSource.FORM.value,
                submission_id=submission_id,
                submission_fingerprint=submission_fingerprint,
                source_task_id=source_task_id,
                commit=False,
            )
            activity.processing_status = CustomerActivityProcessingStatus.PENDING.value
            activity.processing_error = None
            activity.processed_at = None
            activity.effectiveness_status = None
            activity.effectiveness_score = None
            activity.effectiveness_is_valid = None
            activity.effectiveness_reason = None
            activity.effectiveness_detail_json = None
            activity.effectiveness_evaluated_time = None
            activity.effectiveness_error_message = None
            ai_job = self.ai_job_service.enqueue_in_transaction(db, activity=activity)
            granted_ids, created_todo_public_id, notif_jobs = self._apply_form_inline_side_effects(
                db,
                activity=activity,
                obj_in=obj_in,
                customer_id=customer_id,
                creator_id=creator_id,
                team_id=team_id,
            )
            result = CustomerActivityWriteResult(
                activity=activity,
                activity_revision=int(activity.activity_revision or 1),
                post_commit_job=None,
                ai_job=ai_job,
                created_todo_public_id=created_todo_public_id,
                granted_collaborator_user_ids=tuple(granted_ids),
                outbound_notification_jobs=tuple(notif_jobs),
            )
            if before_commit is not None:
                before_commit(result)
            db.commit()
            db.refresh(activity)
            return result
        except Exception:
            db.rollback()
            raise

    def create_pending_from_automation(
        self,
        db: Session,
        *,
        obj_in: CustomerActivityCreate,
        customer_id: int,
        creator_id: str,
        team_id: int,
        submission_id: str,
        operator_name: str | None = None,
        owner_id: str | None = None,
        before_commit: CustomerActivityBeforeCommit | None = None,
    ) -> CustomerActivityWriteResult:
        """Save an automation-confirmed activity and durable AIJob atomically with caller before_commit."""

        submission_fingerprint = _form_submission_fingerprint(
            obj_in=obj_in,
            customer_id=customer_id,
            team_id=team_id,
        )
        existing = self.activity_crud.get_by_submission_id(
            db, team_id=team_id, submission_id=submission_id
        )
        if existing is not None:
            if existing.submission_source != CustomerActivitySubmissionSource.AUTOMATION.value:
                raise CustomerActivitySubmissionConflictError(
                    "submission_id 已被其他来源请求使用\uff0c不能复用。"
                )
            ai_job = self.ai_job_crud.get_by_identity(
                db,
                team_id=team_id,
                activity_id=int(existing.id),
                activity_revision=int(existing.activity_revision or 1),
            )
            return CustomerActivityWriteResult(
                activity=existing,
                activity_revision=int(existing.activity_revision or 1),
                post_commit_job=None,
                ai_job=(
                    CustomerActivityAIJobRequest(job_public_id=ai_job.public_id, team_id=team_id)
                    if ai_job is not None
                    else None
                ),
            )

        try:
            activity = self.activity_crud.create(
                db=db,
                obj_in=obj_in,
                customer_id=customer_id,
                creator_id=creator_id,
                team_id=team_id,
                operator_name=operator_name,
                original_lead_id=None,
                owner_id=owner_id,
                submission_source=CustomerActivitySubmissionSource.AUTOMATION.value,
                submission_id=submission_id,
                submission_fingerprint=submission_fingerprint,
                commit=False,
            )
            activity.processing_status = CustomerActivityProcessingStatus.PENDING.value
            activity.processing_error = None
            activity.processed_at = None
            activity.effectiveness_status = None
            activity.effectiveness_score = None
            activity.effectiveness_is_valid = None
            activity.effectiveness_reason = None
            activity.effectiveness_detail_json = None
            activity.effectiveness_evaluated_time = None
            activity.effectiveness_error_message = None
            ai_job = self.ai_job_service.enqueue_in_transaction(db, activity=activity)
            result = CustomerActivityWriteResult(
                activity=activity,
                activity_revision=int(activity.activity_revision or 1),
                post_commit_job=None,
                ai_job=ai_job,
            )
            if before_commit is not None:
                before_commit(result)
            db.commit()
            db.refresh(activity)
            return result
        except Exception:
            db.rollback()
            raise

    def create_final_from_agent(
        self,
        db: Session,
        *,
        obj_in: CustomerActivityCreate,
        finalization: CustomerActivityFinalization,
        customer_id: int,
        creator_id: str,
        team_id: int,
        post_commit_trigger_type: str,
        actor_id: str | None,
        operator_name: str | None = None,
        original_lead_id: int | None = None,
        owner_id: str | None = None,
        before_commit: CustomerActivityBeforeCommit | None = None,
    ) -> CustomerActivityWriteResult:
        """Write an Agent-finalized activity once, without creating an AI job."""


        def mutate() -> CustomerActivity:
            activity = self.activity_crud.create(
                db=db,
                obj_in=obj_in,
                customer_id=customer_id,
                creator_id=creator_id,
                team_id=team_id,
                operator_name=operator_name,
                original_lead_id=original_lead_id,
                owner_id=owner_id,
                submission_source=CustomerActivitySubmissionSource.AGENT.value,
                submission_id=getattr(obj_in, "submission_id", None),
                commit=False,
            )
            return self._apply_finalization(
                db,
                activity=activity,
                finalization=finalization,
                increment_revision=False,
            )

        def _before_commit(write_result: CustomerActivityWriteResult) -> None:
            self._enqueue_collaboration_note_refine(db, activity=write_result.activity)
            if before_commit is not None:
                before_commit(write_result)

        return self._write(
            db,
            mutate=mutate,
            post_commit_trigger_type=post_commit_trigger_type,
            actor_id=actor_id,
            durable_work_policy=CustomerActivityDurableWorkPolicy.ALWAYS,
            before_commit=_before_commit,
        )

    def create_final_from_assistant2(
        self,
        db: Session,
        *,
        obj_in: CustomerActivityCreate,
        finalization: CustomerActivityFinalization,
        customer_id: int,
        creator_id: str,
        team_id: int,
        actor_id: str | None,
        before_commit: CustomerActivityBeforeCommit | None = None,
    ) -> CustomerActivityWriteResult:
        """Stage a canonical assistant activity in the caller's transaction.

        The caller commits the activity and its frozen-command receipt together.
        No legacy outbox, post-commit graph, or implicit rollback is permitted.
        """
        submission_id = getattr(obj_in, "submission_id", None)
        fingerprint = getattr(obj_in, "submission_fingerprint", None)
        if not isinstance(submission_id, str) or not submission_id.strip():
            raise CustomerActivitySubmissionConflictError("Assistant 2.0 提交缺少幂等ID")
        if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(
            character not in "0123456789abcdef" for character in fingerprint
        ):
            raise CustomerActivitySubmissionConflictError("Assistant 2.0 提交缺少有效请求指纹")
        existing = self.activity_crud.get_by_submission_id(
            db, team_id=team_id, submission_id=submission_id
        )
        if existing is not None:
            if (
                existing.submission_source != CustomerActivitySubmissionSource.ASSISTANT_2.value
                or existing.submission_fingerprint != fingerprint
                or int(existing.customer_id) != customer_id
            ):
                raise CustomerActivitySubmissionConflictError("submission_id 已由其他提交使用")
            request = self.follow_up_projection_job_service.enqueue_in_transaction(
                db, activity=existing, actor_id=actor_id
            )
            result = CustomerActivityWriteResult(
                activity=existing,
                activity_revision=int(existing.activity_revision or 1),
                post_commit_job=None,
                follow_up_projection_job=request,
            )
        else:
            activity = self.activity_crud.create(
                db=db,
                obj_in=obj_in,
                customer_id=customer_id,
                creator_id=creator_id,
                team_id=team_id,
                submission_source=CustomerActivitySubmissionSource.ASSISTANT_2.value,
                submission_id=submission_id,
                submission_fingerprint=fingerprint,
                commit=False,
            )
            activity = self._apply_finalization(
                db, activity=activity, finalization=finalization, increment_revision=False
            )
            request = self.follow_up_projection_job_service.enqueue_in_transaction(
                db, activity=activity, actor_id=actor_id
            )
            result = CustomerActivityWriteResult(
                activity=activity,
                activity_revision=int(activity.activity_revision or 1),
                post_commit_job=None,
                follow_up_projection_job=request,
            )
            self._enqueue_collaboration_note_refine(db, activity=activity)
        if before_commit is not None:
            before_commit(result)
        return result

    def finalize_pending_from_ai(
        self,
        db: Session,
        *,
        activity_id: int,
        team_id: int,
        expected_activity_revision: int,
        ai_job_public_id: str,
        lease_token: str,
        finalization: CustomerActivityFinalization,
        post_commit_trigger_type: str,
        actor_id: str | None,
    ) -> CustomerActivityWriteResult:
        """Atomically finalize one form activity and complete its leased AI job."""

        current = self.activity_crud.get_by_id(db, activity_id, team_id)
        if current is None:
            raise CustomerActivitySourceDeletedError("客户活动不存在")
        if current.submission_source not in {
            CustomerActivitySubmissionSource.FORM.value,
            CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value,
        }:
            raise CustomerActivitySubmissionSourceError(
                "仅页面表单活动或切换迁移活动允许由 AIJob 最终化"
            )
        if int(current.activity_revision or 1) != expected_activity_revision:
            raise CustomerActivityRevisionSupersededError("客户活动修订号已变化")

        request = CustomerActivityAIJobRequest(job_public_id=ai_job_public_id, team_id=team_id)

        def mutate() -> CustomerActivity:
            return self._apply_finalization(
                db,
                activity=current,
                finalization=finalization,
                increment_revision=True,
            )

        def complete_ai_job(result: CustomerActivityWriteResult) -> None:
            self.ai_job_service.mark_completed_in_transaction(
                db,
                request=request,
                lease_token=lease_token,
                result_json={
                    "job_public_id": ai_job_public_id,
                    "activity_id": int(result.activity.id),
                    "execution_status": "COMPLETED",
                    "success": True,
                    "retryable": False,
                    "skip_reason": None,
                    "error": None,
                    "activity_revision": result.activity_revision,
                    "effectiveness_score": finalization.effectiveness_score,
                },
            )
            if not is_cutover_migration:
                self._enqueue_collaboration_note_refine(db, activity=result.activity)

        is_cutover_migration = (
            current.submission_source == CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value
        )
        result = self._write(
            db,
            mutate=mutate,
            post_commit_trigger_type=post_commit_trigger_type,
            actor_id=actor_id,
            durable_work_policy=CustomerActivityDurableWorkPolicy.ALWAYS,
            previous_revision=expected_activity_revision,
            enqueue_post_commit=not is_cutover_migration,
            before_commit=complete_ai_job,
        )
        return replace(result, ai_job=request)

    def retry_ai_processing(
        self,
        db: Session,
        *,
        activity_id: int,
        team_id: int,
    ) -> CustomerActivityWriteResult:
        """Re-enqueue AI structuring and evaluation for one failed form or migrated activity."""

        try:
            current = self.activity_crud.get_by_id(db, activity_id, team_id)
            if current is None:
                raise CustomerActivitySourceDeletedError("客户活动不存在")
            current = self.activity_crud._lock_current_activity(db, current)
            if current.submission_source not in {
                CustomerActivitySubmissionSource.FORM.value,
                CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value,
            }:
                raise CustomerActivitySubmissionSourceError(
                    "仅手动录入或线索转化迁移的客户活动支持重新整理"
                )

            processing_status = str(current.processing_status or "")
            effectiveness_status = str(current.effectiveness_status or "")
            is_failed = (
                processing_status == CustomerActivityProcessingStatus.FAILED.value
                or effectiveness_status == CustomerActivityEffectivenessStatus.FAILED.value
            )
            if not is_failed:
                if processing_status in {
                    CustomerActivityProcessingStatus.PENDING.value,
                    CustomerActivityProcessingStatus.PROCESSING.value,
                } or effectiveness_status in {
                    CustomerActivityEffectivenessStatus.PENDING.value,
                    CustomerActivityEffectivenessStatus.GENERATING.value,
                }:
                    return CustomerActivityWriteResult(
                        activity=current,
                        activity_revision=int(current.activity_revision or 1),
                        post_commit_job=None,
                    )
                raise ValueError("当前客户活动已完成整理, 无需重新整理")

            self.ai_job_crud.mark_unfinished_skipped_for_activity(
                db,
                team_id=team_id,
                activity_id=int(current.id),
                reason="SUPERSEDED_BY_RETRY",
                commit=False,
            )
            current.activity_revision = int(current.activity_revision or 1) + 1
            current.processing_status = CustomerActivityProcessingStatus.PENDING.value
            current.processing_error = None
            current.effectiveness_status = None
            current.effectiveness_error_message = None
            db.flush()
            ai_job = self.ai_job_service.enqueue_in_transaction(db, activity=current)
            db.commit()
            db.refresh(current)
            return CustomerActivityWriteResult(
                activity=current,
                activity_revision=int(current.activity_revision or 1),
                post_commit_job=None,
                ai_job=ai_job,
            )
        except Exception:
            db.rollback()
            raise


    def _apply_finalization(
        self,
        db: Session,
        *,
        activity: CustomerActivity,
        finalization: CustomerActivityFinalization,
        increment_revision: bool,
    ) -> CustomerActivity:
        if activity.submission_source == CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value:
            next_action = None
            next_action_source = None
            next_follow_time = None
            next_follow_time_source = None
        else:
            next_action = finalization.next_action
            next_action_source = finalization.next_action_source
            if next_action is not None and not can_apply_ai_extracted_value(
                current_value=activity.next_action,
                current_source=getattr(activity, "next_action_source", None),
            ):
                next_action = None
                next_action_source = None

            next_follow_time = finalization.next_follow_time
            next_follow_time_source = finalization.next_follow_time_source
            if next_follow_time is not None and not can_apply_ai_extracted_value(
                current_value=activity.next_follow_time,
                current_source=getattr(activity, "next_follow_time_source", None),
            ):
                next_follow_time = None
                next_follow_time_source = None
        return self.activity_crud.apply_finalization(
            db,
            activity,
            title=finalization.title,
            content_json=finalization.content_json,
            summary=finalization.summary,
            brief_summary=finalization.brief_summary,
            next_action=next_action,
            next_action_source=next_action_source,
            next_follow_time=next_follow_time,
            next_follow_time_source=next_follow_time_source,
            effectiveness_score=finalization.effectiveness_score,
            effectiveness_is_valid=finalization.effectiveness_is_valid,
            effectiveness_reason=finalization.effectiveness_reason,
            effectiveness_detail_json=finalization.effectiveness_detail_json,
            increment_revision=increment_revision,
            commit=False,
        )

    def delete(
        self,
        db: Session,
        *,
        activity: CustomerActivity,
        actor_id: str | None,
    ) -> CustomerActivityDeleteResult:
        """Delete an activity and register its negative intelligence evidence.

        Deletion is a source mutation, not an API concern. The projection,
        tombstone, durable intelligence event, and commit therefore live
        behind the same application seam as create/update. The caller only
        needs to kick the returned request after this method succeeds.
        """

        from app.models.sales_commitment import FollowUpTaskProjectionTrigger
        from app.services.follow_up_task_projection_service import follow_up_task_projection_service

        try:
            # A loaded activity may come from an earlier RR snapshot. Resolve
            # its current source before deciding which downstream work to write.
            activity = self.activity_crud._lock_current_activity(db, activity)
            activity_id = int(activity.id)
            is_assistant2 = activity.submission_source == CustomerActivitySubmissionSource.ASSISTANT_2.value
            if not is_assistant2:
                follow_up_task_projection_service.run_activity_projection(
                    db,
                    activity_id=activity.id,
                    activity_snapshot=activity,
                    trigger_type=FollowUpTaskProjectionTrigger.ACTIVITY_DELETED,
                    actor_id=actor_id,
                    team_id=int(activity.team_id),
                    commit=False,
                )
            # Preserve durable task evidence and close every still-runnable
            # activity-owned job before hard-deleting the source row. This is
            # deliberately in the same transaction as the tombstone/delete.
            self.ai_job_crud.mark_unfinished_skipped_for_activity(
                db,
                team_id=int(activity.team_id),
                activity_id=activity_id,
                reason="SOURCE_ACTIVITY_DELETED",
                commit=False,
            )
            self.post_commit_job_crud.mark_unfinished_skipped_for_activity(
                db,
                team_id=int(activity.team_id),
                activity_id=activity_id,
                reason="SOURCE_ACTIVITY_DELETED",
                commit=False,
            )
            self.follow_up_projection_job_crud.mark_unfinished_skipped_for_activity(
                db,
                team_id=int(activity.team_id),
                activity_id=activity_id,
                reason="SOURCE_ACTIVITY_DELETED",
                commit=False,
            )
            self.activity_crud.delete(
                db,
                activity,
                commit=False,
                deleted_by=actor_id,
            )
            db.commit()
            return CustomerActivityDeleteResult(
                activity_id=activity_id,
            )
        except Exception:
            db.rollback()
            raise

    def kick_delete(self, result: CustomerActivityDeleteResult) -> None:
        """No-op hook retained for delete endpoint compatibility."""
        del result

    def kick(self, result: CustomerActivityWriteResult, *, include_post_commit: bool = True) -> None:
        """Kick already-committed work without making process liveness a correctness dependency."""

        if result.ai_job is not None:
            self.ai_job_service.kick(result.ai_job)
        if include_post_commit and result.post_commit_job is not None:
            self.post_commit_job_service.kick(result.post_commit_job)
        if result.follow_up_projection_job is not None:
            self.follow_up_projection_job_service.kick(result.follow_up_projection_job)
        for notif_job in result.outbound_notification_jobs:
            outbound_notification_job_service.kick(notif_job)

    @staticmethod
    def _map_business_type_to_member_role(
        business_type: str | None,
        explicit_role: str | None = None,
    ) -> CustomerMemberRole:
        from app.models.sales_commitment import FollowUpTaskBusinessType
        from app.schemas.customer import CustomerMemberRole

        if explicit_role:
            try:
                return CustomerMemberRole(explicit_role)
            except ValueError:
                pass
        mapping = {
            FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP: CustomerMemberRole.SALES,
            FollowUpTaskBusinessType.PRESALES_SUPPORT: CustomerMemberRole.PRESALES,
            FollowUpTaskBusinessType.DELIVERY_AFTERSALES: CustomerMemberRole.DELIVERY,
            FollowUpTaskBusinessType.RENEWAL_CALLBACK: CustomerMemberRole.SUPPORT,
        }
        return mapping.get(str(business_type or ""), CustomerMemberRole.OTHER)

    def _apply_form_inline_side_effects(
        self,
        db: Session,
        *,
        activity: CustomerActivity,
        obj_in: CustomerActivityCreate,
        customer_id: int,
        creator_id: str,
        team_id: int,
    ) -> tuple[list[int], str | None, list[OutboundNotificationJobRequest]]:
        """Atomically persist inline @ mentions, collaborator FOLLOW_UP grants, and attached derived todo."""
        from uuid import uuid4

        from app.core.deps import has_customer_right
        from app.crud.customer_member import customer_member_crud
        from app.crud.permission import permission_crud
        from app.crud.sales_commitment import follow_up_task_crud, follow_up_task_event_crud
        from app.models.customer import Customer
        from app.models.deal_journey import CustomerDealJourney
        from app.models.internal_discussion import (
            DiscussionNotification,
            DiscussionNotificationSourceKind,
            DiscussionNotificationType,
        )
        from app.models.outbound_notification_job import OutboundNotificationEventType
        from app.models.sales_commitment import (
            DueAtGranularity,
            FollowUpTaskBusinessType,
            FollowUpTaskEventType,
            FollowUpTaskKind,
            FollowUpTaskLinkedEntityType,
            FollowUpTaskSourceType,
            FollowUpTaskStatus,
        )
        from app.models.team import UserTeam
        from app.models.user import User, UserStatus
        from app.schemas.customer import CustomerMemberAccessLevel
        from app.schemas.sales_commitment import FollowUpTaskInternalCreate
        from app.utils.time import business_now, normalize_due_at

        mentioned_ids = list(getattr(activity, "mentioned_user_ids", None) or [])
        requested_grant_ids = [
            int(uid)
            for uid in (getattr(obj_in, "grant_collaborator_user_ids", None) or [])
            if int(uid) > 0
        ]
        attached_todo = getattr(obj_in, "attached_todo", None)
        if not mentioned_ids and not requested_grant_ids and attached_todo is None:
            return [], None, []

        actor_uid = int(creator_id) if str(creator_id).isdigit() else 0
        active_team_user_ids = {
            int(row[0])
            for row in db.query(User.id)
            .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
            .filter(User.status == UserStatus.ACTIVE)
            .all()
        }
        customer = db.query(Customer).filter(Customer.id == customer_id, Customer.team_id == team_id).first()
        notif_jobs: list[OutboundNotificationJobRequest] = []
        granted_ids: list[int] = []

        # 1. Validate & apply inline collaborator FOLLOW_UP grants
        grant_targets: list[tuple[int, str | None, str | None]] = []
        seen_grant_uids: set[int] = set()
        for uid in requested_grant_ids:
            if uid not in active_team_user_ids:
                raise ValueError("只能将同团队活跃成员加为客户协作成员")
            if uid not in seen_grant_uids:
                seen_grant_uids.add(uid)
                grant_targets.append((uid, None, None))
        if attached_todo is not None and attached_todo.grant_collaborator:
            raw_assignee = str(attached_todo.assignee_id or creator_id).strip()
            if not raw_assignee.isdigit() or int(raw_assignee) not in active_team_user_ids:
                raise ValueError("指派执行人必须是当前团队活跃成员")
            assignee_uid = int(raw_assignee)
            if assignee_uid not in seen_grant_uids:
                seen_grant_uids.add(assignee_uid)
                grant_targets.append((assignee_uid, attached_todo.business_type, attached_todo.member_role))

        if grant_targets and customer is not None and actor_uid > 0:
            perms = frozenset(p.code for p in permission_crud.get_user_permissions(db, actor_uid, team_id))
            if not has_customer_right(db, customer, team_id, actor_uid, "member", perms):
                raise PermissionError("你没有管理该客户成员的权限")
            for target_uid, biz_type, explicit_role in grant_targets:
                if customer.owner_id and str(customer.owner_id) == str(target_uid):
                    continue
                role = self._map_business_type_to_member_role(biz_type, explicit_role)
                _, changed = customer_member_crud.ensure_at_least_access(
                    db,
                    team_id=team_id,
                    customer_id=customer_id,
                    user_id=str(target_uid),
                    member_role=role,
                    min_access_level=CustomerMemberAccessLevel.FOLLOW_UP,
                    created_by=str(actor_uid),
                    remark="客户动态协作一键授权",
                    commit=False,
                )
                if changed:
                    granted_ids.append(target_uid)

        # 2. Create inline @ mention notifications on the formal activity
        valid_mention_recipients: list[int] = []
        for uid in mentioned_ids:
            if uid not in active_team_user_ids:
                raise ValueError("只能 @ 同团队活跃成员")
            if uid != actor_uid and uid not in valid_mention_recipients:
                valid_mention_recipients.append(uid)
        if valid_mention_recipients and actor_uid > 0:
            from app.services.collaboration_note_ai_context import redact_financial_amounts

            actor = db.query(User).filter(User.id == actor_uid).first()
            actor_name = str(actor.name) if actor and actor.name else "同事"
            raw_content = (activity.source_content or "").strip()
            snippet = raw_content[:120]
            redacted_snippet = redact_financial_amounts(raw_content)[0][:120]
            for recipient_uid in valid_mention_recipients:
                notif = DiscussionNotification(
                    team_id=team_id,
                    discussion_id=None,
                    root_discussion_id=None,
                    source_activity_id=int(activity.id),
                    source_kind=DiscussionNotificationSourceKind.ACTIVITY_MENTION,
                    recipient_user_id=recipient_uid,
                    actor_user_id=actor_uid,
                    notification_type=DiscussionNotificationType.MENTION,
                    is_read=False,
                )
                db.add(notif)
                db.flush()
                synth_disc_id = f"act_{int(activity.id)}"
                can_view_customer = False
                if customer is not None:
                    recip_perms = {p.code for p in permission_crud.get_user_permissions(db, recipient_uid, team_id)}
                    can_view_customer = (
                        "customer:view:all" in recip_perms
                        or ("customer:view:own" in recip_perms and customer.owner_id == str(recipient_uid))
                        or customer_member_crud.has_access(
                            db,
                            team_id=team_id,
                            customer_id=customer_id,
                            user_id=str(recipient_uid),
                            required_level="VIEW",
                        )
                    )
                cust_name = customer.account_name if customer is not None else ""
                if can_view_customer:
                    notif_payload: dict[str, object] = {
                        "mode": "authorized",
                        "notification_type": DiscussionNotificationType.MENTION,
                        "discussion_public_id": synth_disc_id,
                        "author_name": actor_name,
                        "author_role_label": "",
                        "entity_type": "CUSTOMER_ACTIVITY",
                        "entity_type_label": "客户跟进",
                        "entity_display": cust_name,
                        "customer_name": cust_name,
                        "destination_label": "客户动态",
                        "content_excerpt": snippet,
                        "deep_link_path": f"/discussions/open/{synth_disc_id}",
                    }
                else:
                    notif_payload = {
                        "mode": "redacted",
                        "notification_type": DiscussionNotificationType.MENTION,
                        "discussion_public_id": synth_disc_id,
                        "author_name": actor_name,
                        "author_role_label": "",
                        "entity_type": "CUSTOMER_ACTIVITY",
                        "entity_type_label": "客户跟进",
                        "customer_name": cust_name,
                        "scope_text": "仅展示客户名称与本次跟进摘录, 不泄露客户详情",
                        "content_excerpt": redacted_snippet,
                        "deep_link_path": f"/discussions/open/{synth_disc_id}",
                    }
                job = outbound_notification_job_service.enqueue_business_event(
                    db,
                    team_id=team_id,
                    event_type=OutboundNotificationEventType.DISCUSSION_NOTIFY,
                    business_type="CUSTOMER_ACTIVITY",
                    business_id=int(activity.id),
                    recipient_user_ids=[recipient_uid],
                    actor_id=str(actor_uid),
                    payload_json=notif_payload,
                    idempotency_key=f"{team_id}_activity_mention_{activity.id}_{recipient_uid}",
                    commit=False,
                )
                if job is not None:
                    notif_jobs.append(job)

        # 3. Create optional inline attached derived todo
        created_todo_public_id: str | None = None
        if attached_todo is not None:
            biz_type = str(attached_todo.business_type or FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP)
            if biz_type not in FollowUpTaskBusinessType.ALL:
                raise ValueError("未知待办业务类型")
            raw_assignee = str(attached_todo.assignee_id or creator_id).strip()
            if not raw_assignee.isdigit() or int(raw_assignee) not in active_team_user_ids:
                raise ValueError("指派执行人必须是当前团队活跃成员")
            assignee_uid = int(raw_assignee)
            normalized_due = normalize_due_at(attached_todo.due_at, granularity=DueAtGranularity.DATETIME)
            if normalized_due.due_at is None:
                raise ValueError("待办截止时间不能为空")
            linked_entity_type = FollowUpTaskLinkedEntityType.CUSTOMER
            linked_entity_id = customer_id
            linked_entity_public_id = customer.public_id if customer is not None else None
            linked_entity_title = customer.account_name if customer is not None else None
            if activity.deal_journey_id is not None:
                journey = (
                    db.query(CustomerDealJourney)
                    .filter(
                        CustomerDealJourney.id == activity.deal_journey_id,
                        CustomerDealJourney.team_id == team_id,
                    )
                    .first()
                )
                if journey is not None:
                    linked_entity_type = FollowUpTaskLinkedEntityType.DEAL_JOURNEY
                    linked_entity_id = int(journey.id)
                    linked_entity_public_id = journey.public_id
                    linked_entity_title = journey.name
            now = business_now()
            is_other = assignee_uid != actor_uid
            source_key = f"manual_{uuid4().hex}"
            task_hash = hashlib.sha256(source_key.encode("utf-8")).hexdigest()
            task = follow_up_task_crud.create(
                db,
                FollowUpTaskInternalCreate(
                    team_id=team_id,
                    customer_id=customer_id,
                    deal_journey_id=activity.deal_journey_id,
                    task_kind=FollowUpTaskKind.COLLABORATION,
                    business_type=biz_type,
                    linked_entity_type=linked_entity_type,
                    linked_entity_id=linked_entity_id,
                    linked_entity_public_id=linked_entity_public_id,
                    linked_entity_title=linked_entity_title,
                    owner_id=str(assignee_uid),
                    creator_id=str(creator_id),
                    title=attached_todo.title.strip(),
                    status=FollowUpTaskStatus.OPEN,
                    due_at=normalized_due.due_at,
                    due_at_text=normalized_due.due_at.strftime("%Y-%m-%d %H:%M"),
                    due_at_granularity=DueAtGranularity.DATETIME,
                    due_at_timezone=normalized_due.due_at_timezone,
                    source_type=FollowUpTaskSourceType.MANUAL,
                    source_key=source_key,
                    source_activity_id=int(activity.id),
                    confidence=1.0,
                    task_hash=task_hash,
                    assigned_notified_at=now if is_other else None,
                ),
                commit=False,
            )
            follow_up_task_event_crud.record_status_change(
                db,
                task=task,
                event_type=FollowUpTaskEventType.CREATED,
                actor_id=str(creator_id),
                previous_status=None,
                payload_json={
                    "business_type": biz_type,
                    "source_activity_id": int(activity.id),
                    "owner_id": task.owner_id,
                    "due_at": task.due_at.isoformat() if task.due_at else None,
                },
                commit=False,
            )
            created_todo_public_id = task.public_id
            if is_other and actor_uid > 0:
                actor = db.query(User).filter(User.id == actor_uid).first()
                actor_name = str(actor.name) if actor and actor.name else "同事"
                todo_job = outbound_notification_job_service.enqueue_business_event(
                    db,
                    team_id=team_id,
                    event_type=OutboundNotificationEventType.TODO_ASSIGNED,
                    business_type="FOLLOW_UP_TASK",
                    business_id=int(task.id),
                    recipient_user_ids=[assignee_uid],
                    actor_id=str(actor_uid),
                    payload_json={
                        "task_public_id": task.public_id,
                        "actor_name": actor_name,
                    },
                    idempotency_key=f"{team_id}_todo_assigned_{task.id}_{assignee_uid}_inline",
                    commit=False,
                )
                if todo_job is not None:
                    notif_jobs.append(todo_job)

        return granted_ids, created_todo_public_id, notif_jobs

    def _write(
        self,
        db: Session,
        *,
        mutate: Callable[[], CustomerActivity],
        post_commit_trigger_type: str,
        actor_id: str | None,
        durable_work_policy: CustomerActivityDurableWorkPolicy,
        previous_revision: int | None = None,
        enqueue_post_commit: bool = True,
        before_commit: CustomerActivityBeforeCommit | None = None,
    ) -> CustomerActivityWriteResult:
        try:
            activity = mutate()
            activity_revision = int(activity.activity_revision or 1)
            if previous_revision is not None and activity_revision != previous_revision:
                self.confirmation_cleanup_service.cancel_pending_cases_for_source_activity(
                    db,
                    team_id=int(activity.team_id),
                    source_activity_id=int(activity.id),
                    actor_id=actor_id,
                    reason=FollowUpTaskConfirmationCancelReason.SOURCE_ACTIVITY_REVISION_SUPERSEDED,
                    commit=False,
                )
            should_enqueue = (
                durable_work_policy == CustomerActivityDurableWorkPolicy.ALWAYS
                or previous_revision is None
                or activity_revision != previous_revision
            )
            post_commit_job = None
            if should_enqueue and enqueue_post_commit:
                post_commit_job = self.post_commit_job_service.enqueue_in_transaction(
                    db,
                    activity=activity,
                    trigger_type=post_commit_trigger_type,
                    actor_id=actor_id,
                )
            result = CustomerActivityWriteResult(
                activity=activity,
                activity_revision=activity_revision,
                post_commit_job=post_commit_job,
            )
            if before_commit is not None:
                before_commit(result)
            db.commit()
            db.refresh(activity)
            return result
        except Exception:
            db.rollback()
            raise

    @staticmethod
    def _enqueue_collaboration_note_refine(db: Session, *, activity: CustomerActivity) -> None:
        """Safely schedule debounced AI refinement for the customer's long-term note (CRM-329)."""
        if activity.customer_id is None:
            return
        from app.services.collaboration_note_refine_job_service import (
            collaboration_note_refine_job_service,
        )
        from app.services.customer_activity_kinds import get_activity_kind_meta

        kind_label = get_activity_kind_meta(str(activity.activity_kind)).get("label", "客户跟进")
        title_part = (str(activity.title or "")).strip()
        if title_part and title_part != kind_label:
            reason = f"新增{kind_label}\uff08{title_part[:40]}\uff09"
        else:
            reason = f"新增{kind_label}整理完成"
        collaboration_note_refine_job_service.enqueue_auto_in_savepoint(
            db,
            team_id=int(activity.team_id),
            customer_id=int(activity.customer_id),
            trigger_reason=reason,
        )



customer_activity_write_service = CustomerActivityWriteService()
