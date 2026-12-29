# ruff: noqa: RUF001 -- Chinese status messages and error copy.
"""Durable debounced AI refinement queue & executor for customer long-term notes (CRM-329).

Locked product invariants:
- Q2=2A: Auto triggers coalesce in a 15s debounce window (45s max coalesce); new events while RUNNING set
  `needs_rerun=True` so one follow-up pass runs right after completion; manual "重新提炼/重试" runs with 0s delay.
- Q3=3A: Optimistic lock rejects stale AI results if a colleague manually saved a newer version mid-run, and
  automatically reschedules AI refinement on top of the manual version (up to 2 conflict retries).
- Activity & journey isolation: auto enqueue always executes inside a DB savepoint (`begin_nested()`), catching
  and logging any error without ever aborting or rolling back the business transaction.
- Failure safety: AI timeouts/errors mark job FAILED with a clear message while leaving existing notes & history
  100% intact.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from typing import TYPE_CHECKING, Protocol
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.app_loop import run_on_app_loop
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.crud.collaboration_note import (
    CollaborationNoteCRUD,
    CollaborationNoteRefineJobCRUD,
    collaboration_note_crud,
    collaboration_note_refine_job_crud,
)
from app.models.collaboration_note import (
    CollaborationNoteRefineStatus,
    CollaborationNoteRefineTriggerMode,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
)
from app.services.ai_task_limiter import ai_generation_semaphore
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.model_transport import AssistantLLMError
from app.services.collaboration_note_ai_context import (
    CollaborationNoteAIContextService,
    CustomerLongTermNoteContext,
    collaboration_note_ai_context_service,
)
from app.services.collaboration_note_ai_refiner import (
    RefinedCustomerNoteResult,
    TeamAIRuntimeConfig,
    collaboration_note_ai_refiner,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger(__name__)

_PENDING_KICKS_KEY = "_pending_collab_note_refine_kicks"


@dataclass(frozen=True)
class CollaborationNoteRefineJobRequest:
    team_id: int
    customer_id: int
    job_public_id: str
    delay_seconds: float = 0.0


@dataclass(frozen=True)
class CollaborationNoteRefineRunResult:
    job_public_id: str
    customer_id: int
    execution_status: str  # COMPLETED / SKIPPED / BUSY / DEFERRED / RESCHEDULED / FAILED
    note_version: int | None = None
    error: str | None = None


class NoteRefinerProtocol(Protocol):
    @staticmethod
    def load_team_runtime(db: Session, team_id: int) -> TeamAIRuntimeConfig: ...

    async def refine(
        self,
        *,
        context: CustomerLongTermNoteContext,
        runtime: TeamAIRuntimeConfig,
        trigger_reason: str | None = None,
    ) -> RefinedCustomerNoteResult: ...


class CollaborationNoteRefineJobService:
    """Manages debounced enqueuing, leased execution, conflict rescheduling, and post-commit kicks."""

    def __init__(
        self,
        *,
        note_crud: CollaborationNoteCRUD | None = None,
        job_crud: CollaborationNoteRefineJobCRUD | None = None,
        context_service: CollaborationNoteAIContextService | None = None,
        refiner: NoteRefinerProtocol | None = None,
        session_factory: Callable[[], Session] = SessionLocal,
    ) -> None:
        self.note_crud = note_crud or collaboration_note_crud
        self.job_crud = job_crud or collaboration_note_refine_job_crud
        self.context_service = context_service or collaboration_note_ai_context_service
        self.refiner: NoteRefinerProtocol = refiner or collaboration_note_ai_refiner
        self._session_factory = session_factory

    def enqueue_auto_in_savepoint(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        trigger_reason: str,
    ) -> CollaborationNoteRefineJobRequest | None:
        """Safely enqueue/coalesce an AUTO refine job inside a savepoint.

        NEVER raises — main activity/journey transactions must never be blocked or rolled back.
        """
        try:
            settings = get_settings()
            now = business_now()
            with db.begin_nested():
                job = self.job_crud.upsert_enqueue(
                    db,
                    team_id=team_id,
                    customer_id=customer_id,
                    trigger_mode=CollaborationNoteRefineTriggerMode.AUTO,
                    trigger_reason=trigger_reason,
                    trigger_actor_id=None,
                    debounce_seconds=int(settings.COLLABORATION_NOTE_REFINE_DEBOUNCE_SECONDS),
                    max_coalesce_seconds=int(settings.COLLABORATION_NOTE_REFINE_MAX_COALESCE_SECONDS),
                    max_attempts=int(settings.COLLABORATION_NOTE_REFINE_MAX_ATTEMPTS),
                    now=now,
                )
                delay = max(0.0, (job.run_after - now).total_seconds())
                request = CollaborationNoteRefineJobRequest(
                    team_id=team_id,
                    customer_id=customer_id,
                    job_public_id=str(job.public_id),
                    delay_seconds=delay,
                )
            self._register_post_commit_kick(db, request)
            return request
        except Exception:
            logger.exception(
                "客户长期笔记自动提炼入队失败（已隔离不影响主业务）: team_id=%s customer_id=%s",
                team_id,
                customer_id,
            )
            return None

    def enqueue_manual_in_transaction(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        actor_user_id: int,
        trigger_reason: str,
    ) -> CollaborationNoteRefineJobRequest:
        """Enqueue a MANUAL refine/retry job with zero debounce (Q2=2A)."""
        settings = get_settings()
        now = business_now()
        job = self.job_crud.upsert_enqueue(
            db,
            team_id=team_id,
            customer_id=customer_id,
            trigger_mode=CollaborationNoteRefineTriggerMode.MANUAL,
            trigger_reason=trigger_reason,
            trigger_actor_id=actor_user_id,
            debounce_seconds=0,
            max_coalesce_seconds=0,
            max_attempts=int(settings.COLLABORATION_NOTE_REFINE_MAX_ATTEMPTS),
            now=now,
        )
        request = CollaborationNoteRefineJobRequest(
            team_id=team_id,
            customer_id=customer_id,
            job_public_id=str(job.public_id),
            delay_seconds=0.0,
        )
        self._register_post_commit_kick(db, request)
        return request

    def _register_post_commit_kick(
        self,
        db: Session,
        request: CollaborationNoteRefineJobRequest,
    ) -> None:
        pending = db.info.setdefault(_PENDING_KICKS_KEY, {})
        if isinstance(pending, dict):
            key = (request.team_id, request.customer_id)
            prev = pending.get(key)
            if prev is None or request.delay_seconds <= prev.delay_seconds:
                pending[key] = request

    def kick(self, request: CollaborationNoteRefineJobRequest) -> None:
        """Best-effort low-latency kick onto app_loop; recovery scheduler remains authoritative."""
        try:
            asyncio.get_running_loop()
            has_loop = True
        except RuntimeError:
            has_loop = False
        from app.core import app_loop as app_loop_mod

        if not has_loop and app_loop_mod._app_loop is None:
            logger.debug("当前无运行中事件循环，客户长期笔记提炼任务交由恢复调度执行: %s", request.job_public_id)
            return
        run_on_app_loop(
            partial(self._start, request),
            f"CollaborationNoteRefineJob job={request.job_public_id}",
        )

    def _start(self, request: CollaborationNoteRefineJobRequest) -> None:
        task = asyncio.create_task(self._run_guarded(request))
        task.add_done_callback(self._consume_task_exception)

    async def _run_guarded(self, request: CollaborationNoteRefineJobRequest) -> None:
        try:
            if request.delay_seconds > 0:
                await asyncio.sleep(request.delay_seconds)
            await self.run(request)
        except Exception:
            logger.exception("客户长期笔记提炼任务即时执行失败: job=%s", request.job_public_id)

    @staticmethod
    def _consume_task_exception(task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        try:
            task.exception()
        except Exception:
            logger.exception("客户长期笔记提炼任务回调异常")

    async def run(self, request: CollaborationNoteRefineJobRequest) -> CollaborationNoteRefineRunResult:
        """Claim lease, build amount-free context, call AI refiner, and commit with optimistic lock."""
        settings = get_settings()
        claimed_at = business_now()
        lease_token = uuid4().hex
        lease_expires_at = claimed_at + timedelta(
            seconds=max(30, int(settings.COLLABORATION_NOTE_REFINE_LEASE_SECONDS))
        )

        # ---- Phase 1: Claim lease & load context + AI runtime (close DB before network I/O) ----
        db = self._session_factory()
        try:
            job = self.job_crud.get_by_public_id(
                db,
                team_id=request.team_id,
                public_id=request.job_public_id,
                for_update=True,
            )
            if job is None:
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=request.customer_id,
                    execution_status="SKIPPED",
                )
            if job.status in {
                CollaborationNoteRefineStatus.COMPLETED,
                CollaborationNoteRefineStatus.FAILED,
            }:
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=int(job.customer_id),
                    execution_status=str(job.status),
                    error=job.last_error,
                )
            if (
                job.status == CollaborationNoteRefineStatus.RUNNING
                and job.lease_expires_at is not None
                and job.lease_expires_at > claimed_at
            ):
                db.rollback()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=int(job.customer_id),
                    execution_status="BUSY",
                )
            if (
                job.status == CollaborationNoteRefineStatus.PENDING
                and job.run_after is not None
                and job.run_after > claimed_at
            ):
                remaining = max(0.5, (job.run_after - claimed_at).total_seconds())
                customer_id = int(job.customer_id)
                db.rollback()
                self.kick(
                    CollaborationNoteRefineJobRequest(
                        team_id=request.team_id,
                        customer_id=customer_id,
                        job_public_id=request.job_public_id,
                        delay_seconds=remaining,
                    )
                )
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="DEFERRED",
                )

            customer_id = int(job.customer_id)
            trigger_mode = str(job.trigger_mode)
            trigger_reason = str(job.trigger_reason or "客户业务上下文更新")
            trigger_actor_id = int(job.trigger_actor_id) if job.trigger_actor_id is not None else None
            attempt_count = int(job.attempt_count or 0) + 1
            max_attempts = max(1, int(job.max_attempts or settings.COLLABORATION_NOTE_REFINE_MAX_ATTEMPTS))

            job.status = CollaborationNoteRefineStatus.RUNNING
            job.lease_token = lease_token
            job.lease_expires_at = lease_expires_at
            job.attempt_count = attempt_count
            job.started_at = claimed_at
            job.last_error = None
            job.updated_time = claimed_at

            try:
                context = self.context_service.build_context(
                    db,
                    team_id=request.team_id,
                    customer_id=customer_id,
                )
            except ValueError as exc:
                job.status = CollaborationNoteRefineStatus.FAILED
                job.lease_token = None
                job.lease_expires_at = None
                job.finished_at = business_now()
                job.last_error = str(exc)[:500]
                db.commit()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="FAILED",
                    error=job.last_error,
                )

            if not context.has_substantive_context:
                # Never fabricate a note for a brand-new customer with zero context.
                job.status = CollaborationNoteRefineStatus.COMPLETED
                job.lease_token = None
                job.lease_expires_at = None
                job.finished_at = business_now()
                job.last_error = None
                job.needs_rerun = False
                db.commit()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="SKIPPED",
                )

            job.base_note_version = context.current_note_version

            try:
                runtime = self.refiner.load_team_runtime(db, request.team_id)
            except Exception as exc:
                err_msg = self._human_error_message(exc)
                job.status = CollaborationNoteRefineStatus.FAILED
                job.lease_token = None
                job.lease_expires_at = None
                job.finished_at = business_now()
                job.last_error = err_msg
                db.commit()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="FAILED",
                    error=err_msg,
                )

            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        # ---- Phase 2: Call LLM outside DB transaction under global concurrency limiter ----
        try:
            async with ai_generation_semaphore:
                refined = await self.refiner.refine(
                    context=context,
                    runtime=runtime,
                    trigger_reason=trigger_reason,
                )
        except Exception as exc:
            logger.exception("客户长期笔记 AI 提炼失败: job=%s customer_id=%s", request.job_public_id, customer_id)
            return self._record_failure(
                request=request,
                customer_id=customer_id,
                lease_token=lease_token,
                attempt_count=attempt_count,
                max_attempts=max_attempts,
                exc=exc,
            )

        # ---- Phase 3: Atomic optimistic-lock write + snapshot + Q3=3A conflict & needs_rerun handling ----
        return self._apply_refined_result(
            request=request,
            customer_id=customer_id,
            lease_token=lease_token,
            trigger_mode=trigger_mode,
            trigger_reason=trigger_reason,
            trigger_actor_id=trigger_actor_id,
            context=context,
            refined=refined,
        )

    def _apply_refined_result(
        self,
        *,
        request: CollaborationNoteRefineJobRequest,
        customer_id: int,
        lease_token: str,
        trigger_mode: str,
        trigger_reason: str,
        trigger_actor_id: int | None,
        context: CustomerLongTermNoteContext,
        refined: RefinedCustomerNoteResult,
    ) -> CollaborationNoteRefineRunResult:
        settings = get_settings()
        max_conflict_retries = max(0, int(settings.COLLABORATION_NOTE_REFINE_MAX_CONFLICT_RETRIES))
        source_type = (
            CollaborationNoteSourceType.AI_MANUAL
            if trigger_mode == CollaborationNoteRefineTriggerMode.MANUAL
            else CollaborationNoteSourceType.AI_AUTO
        )
        actor_id_for_note = trigger_actor_id if trigger_mode == CollaborationNoteRefineTriggerMode.MANUAL else None

        reschedule_kick: CollaborationNoteRefineJobRequest | None = None
        db = self._session_factory()
        try:
            job = self.job_crud.get_by_public_id(
                db,
                team_id=request.team_id,
                public_id=request.job_public_id,
                for_update=True,
            )
            if job is None or job.lease_token != lease_token:
                db.rollback()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="BUSY",
                )

            now = business_now()
            stats_json = context.stats.to_json()
            absorbed_at = now if context.legacy_deal_note_ids else None
            base_version = context.current_note_version
            new_version: int | None = None
            conflict_detected = False

            try:
                with db.begin_nested():
                    existing = self.note_crud.get_customer_note(
                        db,
                        team_id=request.team_id,
                        customer_id=customer_id,
                    )
                    if base_version == 0:
                        if existing is not None:
                            conflict_detected = True
                        else:
                            created = self.note_crud.create(
                                db,
                                team_id=request.team_id,
                                scope_type=CollaborationNoteScopeType.CUSTOMER,
                                scope_id=customer_id,
                                customer_id=customer_id,
                                deal_journey_id=None,
                                title=refined.title,
                                content=refined.content,
                                user_id=actor_id_for_note,
                                source_type=source_type,
                                trigger_summary=trigger_reason[:255],
                                context_stats_json=stats_json,
                                legacy_deal_notes_absorbed_at=absorbed_at,
                                now=now,
                            )
                            new_version = 1
                            self.note_crud.create_version_snapshot(
                                db,
                                team_id=request.team_id,
                                note_id=int(created.id),
                                customer_id=customer_id,
                                version=1,
                                title=refined.title,
                                content=refined.content,
                                source_type=source_type,
                                trigger_summary=trigger_reason[:255],
                                change_summary=refined.change_summary,
                                actor_user_id=actor_id_for_note,
                                context_stats_json=stats_json,
                                now=now,
                            )
                    else:
                        if existing is None or int(existing.version) != base_version:
                            conflict_detected = True
                        else:
                            updated = self.note_crud.update_if_version_matches(
                                db,
                                note_id=int(existing.id),
                                team_id=request.team_id,
                                expected_version=base_version,
                                title=refined.title,
                                content=refined.content,
                                user_id=actor_id_for_note,
                                source_type=source_type,
                                trigger_summary=trigger_reason[:255],
                                context_stats_json=stats_json,
                                legacy_deal_notes_absorbed_at=(
                                    absorbed_at
                                    if existing.legacy_deal_notes_absorbed_at is None and absorbed_at is not None
                                    else None
                                ),
                                now=now,
                            )
                            if not updated:
                                conflict_detected = True
                            else:
                                new_version = base_version + 1
                                self.note_crud.create_version_snapshot(
                                    db,
                                    team_id=request.team_id,
                                    note_id=int(existing.id),
                                    customer_id=customer_id,
                                    version=new_version,
                                    title=refined.title,
                                    content=refined.content,
                                    source_type=source_type,
                                    trigger_summary=trigger_reason[:255],
                                    change_summary=refined.change_summary,
                                    actor_user_id=actor_id_for_note,
                                    context_stats_json=stats_json,
                                    now=now,
                                )
            except IntegrityError:
                conflict_detected = True

            if conflict_detected:
                # Q3=3A: reject stale AI write and automatically reschedule on top of manual version (max 2 retries).
                fresh_note = self.note_crud.get_customer_note(
                    db, team_id=request.team_id, customer_id=customer_id
                )
                fresh_ver = int(fresh_note.version) if fresh_note is not None else 0
                current_retries = int(job.conflict_retry_count or 0)
                if current_retries < max_conflict_retries:
                    job.conflict_retry_count = current_retries + 1
                    job.status = CollaborationNoteRefineStatus.PENDING
                    job.run_after = now
                    job.first_queued_at = now
                    job.attempt_count = 0
                    job.lease_token = None
                    job.lease_expires_at = None
                    job.last_error = None
                    job.trigger_reason = f"检测到人工新版 v{fresh_ver}，自动基于新版重新提炼"[:255]
                    job.updated_time = now
                    db.commit()
                    reschedule_kick = CollaborationNoteRefineJobRequest(
                        team_id=request.team_id,
                        customer_id=customer_id,
                        job_public_id=request.job_public_id,
                        delay_seconds=0.0,
                    )
                    outcome = CollaborationNoteRefineRunResult(
                        job_public_id=request.job_public_id,
                        customer_id=customer_id,
                        execution_status="RESCHEDULED",
                        note_version=fresh_ver,
                    )
                else:
                    err_msg = (
                        f"提炼期间笔记被多次手动修改，已完整保留人工新版 v{fresh_ver}，可稍后点「重试」重新提炼"
                    )
                    job.status = CollaborationNoteRefineStatus.FAILED
                    job.lease_token = None
                    job.lease_expires_at = None
                    job.finished_at = now
                    job.last_error = err_msg
                    job.updated_time = now
                    db.commit()
                    outcome = CollaborationNoteRefineRunResult(
                        job_public_id=request.job_public_id,
                        customer_id=customer_id,
                        execution_status="FAILED",
                        note_version=fresh_ver,
                        error=err_msg,
                    )
            else:
                if job.needs_rerun:
                    next_mode = job.pending_trigger_mode or CollaborationNoteRefineTriggerMode.AUTO
                    next_reason = job.pending_trigger_reason or "新业务动态合并补跑"
                    next_actor = job.pending_trigger_actor_id
                    next_run_after = job.run_after or now
                    delay = max(0.0, (next_run_after - now).total_seconds())
                    job.status = CollaborationNoteRefineStatus.PENDING
                    job.trigger_mode = next_mode
                    job.trigger_reason = next_reason[:255]
                    job.trigger_actor_id = next_actor
                    job.needs_rerun = False
                    job.pending_trigger_mode = None
                    job.pending_trigger_reason = None
                    job.pending_trigger_actor_id = None
                    job.attempt_count = 0
                    job.conflict_retry_count = 0
                    job.lease_token = None
                    job.lease_expires_at = None
                    job.last_error = None
                    job.finished_at = now
                    job.updated_time = now
                    db.commit()
                    reschedule_kick = CollaborationNoteRefineJobRequest(
                        team_id=request.team_id,
                        customer_id=customer_id,
                        job_public_id=request.job_public_id,
                        delay_seconds=delay,
                    )
                    outcome = CollaborationNoteRefineRunResult(
                        job_public_id=request.job_public_id,
                        customer_id=customer_id,
                        execution_status="RESCHEDULED",
                        note_version=new_version,
                    )
                else:
                    job.status = CollaborationNoteRefineStatus.COMPLETED
                    job.lease_token = None
                    job.lease_expires_at = None
                    job.last_error = None
                    job.conflict_retry_count = 0
                    job.finished_at = now
                    job.updated_time = now
                    db.commit()
                    outcome = CollaborationNoteRefineRunResult(
                        job_public_id=request.job_public_id,
                        customer_id=customer_id,
                        execution_status="COMPLETED",
                        note_version=new_version,
                    )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        if reschedule_kick is not None:
            self.kick(reschedule_kick)
        return outcome

    def _record_failure(
        self,
        *,
        request: CollaborationNoteRefineJobRequest,
        customer_id: int,
        lease_token: str,
        attempt_count: int,
        max_attempts: int,
        exc: Exception,
    ) -> CollaborationNoteRefineRunResult:
        err_msg = self._human_error_message(exc)
        retryable = self._is_retryable(exc) and attempt_count < max_attempts
        reschedule_kick: CollaborationNoteRefineJobRequest | None = None

        db = self._session_factory()
        try:
            job = self.job_crud.get_by_public_id(
                db,
                team_id=request.team_id,
                public_id=request.job_public_id,
                for_update=True,
            )
            if job is None or job.lease_token != lease_token:
                db.rollback()
                return CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="BUSY",
                )
            now = business_now()
            job.lease_token = None
            job.lease_expires_at = None
            job.last_error = err_msg
            job.updated_time = now
            if retryable:
                backoff_seconds = 5 * attempt_count
                job.status = CollaborationNoteRefineStatus.PENDING
                job.run_after = now + timedelta(seconds=backoff_seconds)
                db.commit()
                reschedule_kick = CollaborationNoteRefineJobRequest(
                    team_id=request.team_id,
                    customer_id=customer_id,
                    job_public_id=request.job_public_id,
                    delay_seconds=float(backoff_seconds),
                )
                outcome = CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="RESCHEDULED",
                    error=err_msg,
                )
            else:
                job.status = CollaborationNoteRefineStatus.FAILED
                job.finished_at = now
                db.commit()
                outcome = CollaborationNoteRefineRunResult(
                    job_public_id=request.job_public_id,
                    customer_id=customer_id,
                    execution_status="FAILED",
                    error=err_msg,
                )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

        if reschedule_kick is not None:
            self.kick(reschedule_kick)
        return outcome

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        if isinstance(exc, AssistantLLMError):
            return bool(exc.retryable) and exc.code not in {
                AssistantFailureCode.CONFIGURATION_ERROR,
                AssistantFailureCode.AUTHENTICATION_ERROR,
            }
        return isinstance(exc, (TimeoutError, ConnectionError))

    @staticmethod
    def _human_error_message(exc: Exception) -> str:
        if isinstance(exc, AssistantLLMError):
            if exc.code in {
                AssistantFailureCode.CONFIGURATION_ERROR,
                AssistantFailureCode.AUTHENTICATION_ERROR,
            }:
                return "AI 模型尚未配置或鉴权失败，原笔记已完整保留，请检查团队 AI 配置后重试。"
            if exc.code == AssistantFailureCode.UPSTREAM_TIMEOUT:
                return "AI 模型响应超时，原笔记已完整保留，不影响已保存的跟进。"
            return str(exc)[:480]
        if isinstance(exc, TimeoutError):
            return "AI 提炼超时，原笔记已完整保留，不影响已保存的跟进。"
        return f"上次自动提炼未完成（{str(exc)[:180] or '模型服务暂不可用'}），原笔记已完整保留。"[:480]


collaboration_note_refine_job_service = CollaborationNoteRefineJobService()


@event.listens_for(Session, "after_commit")
def _kick_pending_note_refine_jobs_after_commit(session: Session) -> None:
    pending = session.info.pop(_PENDING_KICKS_KEY, None)
    if not isinstance(pending, dict) or not pending:
        return
    for req in pending.values():
        if isinstance(req, CollaborationNoteRefineJobRequest):
            try:
                collaboration_note_refine_job_service.kick(req)
            except Exception:
                logger.exception("提交后触发客户长期笔记提炼失败: job=%s", req.job_public_id)


@event.listens_for(Session, "after_rollback")
def _discard_pending_note_refine_jobs_after_rollback(session: Session) -> None:
    session.info.pop(_PENDING_KICKS_KEY, None)
