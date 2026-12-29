"""Team-scoped CRUD for customer long-term collaboration notes, version snapshots, and refine jobs."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import and_, or_, update

from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineJob,
    CollaborationNoteRefineStatus,
    CollaborationNoteRefineTriggerMode,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
    CollaborationNoteVersion,
)
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class CollaborationNoteCRUD:
    """Data access layer for collaboration notes & snapshots; every query enforces `team_id`."""

    def get_by_scope(
        self,
        db: Session,
        *,
        team_id: int,
        scope_type: str,
        scope_id: int,
    ) -> CollaborationNote | None:
        return (
            db.query(CollaborationNote)
            .filter(
                CollaborationNote.team_id == team_id,
                CollaborationNote.scope_type == scope_type,
                CollaborationNote.scope_id == scope_id,
            )
            .first()
        )

    def get_customer_note(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
    ) -> CollaborationNote | None:
        return self.get_by_scope(
            db,
            team_id=team_id,
            scope_type=CollaborationNoteScopeType.CUSTOMER,
            scope_id=customer_id,
        )

    def list_deal_notes_by_customer(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
    ) -> list[CollaborationNote]:
        """Legacy read-only archive query used solely for first-time AI absorption."""
        return (
            db.query(CollaborationNote)
            .filter(
                CollaborationNote.team_id == team_id,
                CollaborationNote.customer_id == customer_id,
                CollaborationNote.scope_type == CollaborationNoteScopeType.DEAL_JOURNEY,
            )
            .order_by(CollaborationNote.updated_time.desc(), CollaborationNote.id.desc())
            .all()
        )

    def create(
        self,
        db: Session,
        *,
        team_id: int,
        scope_type: str,
        scope_id: int,
        customer_id: int,
        deal_journey_id: int | None,
        title: str,
        content: str,
        user_id: int | None,
        source_type: str = CollaborationNoteSourceType.MANUAL,
        trigger_summary: str | None = None,
        context_stats_json: str | None = None,
        legacy_deal_notes_absorbed_at: datetime | None = None,
        now: datetime | None = None,
    ) -> CollaborationNote:
        timestamp = now or business_now()
        note = CollaborationNote(
            public_id=generate_public_id("cnt"),
            team_id=team_id,
            scope_type=scope_type,
            scope_id=scope_id,
            customer_id=customer_id,
            deal_journey_id=deal_journey_id,
            title=title,
            content=content,
            version=1,
            last_source_type=source_type,
            last_trigger_summary=trigger_summary,
            context_stats_json=context_stats_json,
            legacy_deal_notes_absorbed_at=legacy_deal_notes_absorbed_at,
            created_by_id=user_id,
            updated_by_id=user_id,
            created_time=timestamp,
            updated_time=timestamp,
        )
        db.add(note)
        db.flush()
        return note

    def update_if_version_matches(
        self,
        db: Session,
        *,
        note_id: int,
        team_id: int,
        expected_version: int,
        title: str,
        content: str,
        user_id: int | None,
        source_type: str = CollaborationNoteSourceType.MANUAL,
        trigger_summary: str | None = None,
        context_stats_json: str | None = None,
        preserve_context_stats: bool = False,
        legacy_deal_notes_absorbed_at: datetime | None = None,
        now: datetime | None = None,
    ) -> bool:
        """Atomically update note only when `version == expected_version`; returns True if updated."""
        timestamp = now or business_now()
        values: dict[str, object] = {
            "title": title,
            "content": content,
            "version": CollaborationNote.version + 1,
            "last_source_type": source_type,
            "last_trigger_summary": trigger_summary,
            "updated_by_id": user_id,
            "updated_time": timestamp,
        }
        if not preserve_context_stats:
            values["context_stats_json"] = context_stats_json
        if legacy_deal_notes_absorbed_at is not None:
            values["legacy_deal_notes_absorbed_at"] = legacy_deal_notes_absorbed_at
        stmt = (
            update(CollaborationNote)
            .where(
                CollaborationNote.id == note_id,
                CollaborationNote.team_id == team_id,
                CollaborationNote.version == expected_version,
            )
            .values(**values)
        )
        result = db.execute(stmt)
        db.flush()
        return int(getattr(result, "rowcount", 0) or 0) == 1

    # ------------------------------------------------------------------
    # Version snapshots
    # ------------------------------------------------------------------

    def create_version_snapshot(
        self,
        db: Session,
        *,
        team_id: int,
        note_id: int,
        customer_id: int,
        version: int,
        title: str,
        content: str,
        source_type: str,
        trigger_summary: str | None = None,
        change_summary: str | None = None,
        restored_from_version: int | None = None,
        actor_user_id: int | None = None,
        context_stats_json: str | None = None,
        now: datetime | None = None,
    ) -> CollaborationNoteVersion:
        timestamp = now or business_now()
        snapshot = CollaborationNoteVersion(
            public_id=generate_public_id("cnv"),
            team_id=team_id,
            note_id=note_id,
            customer_id=customer_id,
            version=version,
            title=title,
            content=content,
            source_type=source_type,
            trigger_summary=trigger_summary,
            change_summary=change_summary,
            restored_from_version=restored_from_version,
            actor_user_id=actor_user_id,
            context_stats_json=context_stats_json,
            created_time=timestamp,
        )
        db.add(snapshot)
        db.flush()
        return snapshot

    def count_versions(self, db: Session, *, team_id: int, note_id: int) -> int:
        return (
            db.query(CollaborationNoteVersion)
            .filter(
                CollaborationNoteVersion.team_id == team_id,
                CollaborationNoteVersion.note_id == note_id,
            )
            .count()
        )

    def list_versions(
        self,
        db: Session,
        *,
        team_id: int,
        note_id: int,
        limit: int = 20,
        offset: int = 0,
    ) -> list[CollaborationNoteVersion]:
        return (
            db.query(CollaborationNoteVersion)
            .filter(
                CollaborationNoteVersion.team_id == team_id,
                CollaborationNoteVersion.note_id == note_id,
            )
            .order_by(CollaborationNoteVersion.version.desc(), CollaborationNoteVersion.id.desc())
            .offset(max(0, offset))
            .limit(max(1, min(limit, 50)))
            .all()
        )

    def get_version_by_public_id(
        self,
        db: Session,
        *,
        team_id: int,
        public_id: str,
    ) -> CollaborationNoteVersion | None:
        return (
            db.query(CollaborationNoteVersion)
            .filter(
                CollaborationNoteVersion.team_id == team_id,
                CollaborationNoteVersion.public_id == public_id,
            )
            .first()
        )

    def get_latest_manual_version(
        self,
        db: Session,
        *,
        team_id: int,
        note_id: int,
    ) -> CollaborationNoteVersion | None:
        return (
            db.query(CollaborationNoteVersion)
            .filter(
                CollaborationNoteVersion.team_id == team_id,
                CollaborationNoteVersion.note_id == note_id,
                CollaborationNoteVersion.source_type == CollaborationNoteSourceType.MANUAL,
            )
            .order_by(CollaborationNoteVersion.version.desc(), CollaborationNoteVersion.id.desc())
            .first()
        )


class CollaborationNoteRefineJobCRUD:
    """Data access layer for `crm_collaboration_note_refine_jobs` (one coalesced row per customer)."""

    def get_by_customer(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        for_update: bool = False,
    ) -> CollaborationNoteRefineJob | None:
        query = db.query(CollaborationNoteRefineJob).filter(
            CollaborationNoteRefineJob.team_id == team_id,
            CollaborationNoteRefineJob.customer_id == customer_id,
        )
        if for_update:
            query = query.populate_existing().with_for_update()
        return query.first()

    def get_by_public_id(
        self,
        db: Session,
        *,
        team_id: int,
        public_id: str,
        for_update: bool = False,
    ) -> CollaborationNoteRefineJob | None:
        query = db.query(CollaborationNoteRefineJob).filter(
            CollaborationNoteRefineJob.team_id == team_id,
            CollaborationNoteRefineJob.public_id == public_id,
        )
        if for_update:
            query = query.populate_existing().with_for_update()
        return query.first()

    def upsert_enqueue(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        trigger_mode: str,
        trigger_reason: str,
        trigger_actor_id: int | None,
        debounce_seconds: int,
        max_coalesce_seconds: int,
        max_attempts: int,
        now: datetime | None = None,
    ) -> CollaborationNoteRefineJob:
        """Create or coalesce one per-customer refine job (Q2=2A).

        - MANUAL mode: zero debounce (`run_after = now`), overrides any pending auto delay.
        - AUTO mode: `run_after = min(now + debounce, first_queued_at + max_coalesce)`.
        - If currently RUNNING (live): sets `needs_rerun = True` and saves pending trigger info.
        """
        ts = now or business_now()
        is_manual = trigger_mode == CollaborationNoteRefineTriggerMode.MANUAL
        target_run_after = ts if is_manual else ts + timedelta(seconds=max(0, debounce_seconds))

        job = self.get_by_customer(db, team_id=team_id, customer_id=customer_id, for_update=True)
        if job is None:
            job = CollaborationNoteRefineJob(
                public_id=generate_public_id("cnj"),
                team_id=team_id,
                customer_id=customer_id,
                status=CollaborationNoteRefineStatus.PENDING,
                trigger_mode=trigger_mode,
                trigger_reason=trigger_reason[:255],
                trigger_actor_id=trigger_actor_id,
                run_after=target_run_after,
                first_queued_at=ts,
                needs_rerun=False,
                pending_trigger_mode=None,
                pending_trigger_reason=None,
                pending_trigger_actor_id=None,
                attempt_count=0,
                max_attempts=max(1, max_attempts),
                conflict_retry_count=0,
                lease_token=None,
                lease_expires_at=None,
                base_note_version=0,
                last_error=None,
                started_at=None,
                finished_at=None,
                created_time=ts,
                updated_time=ts,
            )
            db.add(job)
            db.flush()
            return job

        if job.status == CollaborationNoteRefineStatus.RUNNING:
            # Keep active run untouched; schedule coalesced rerun immediately after it finishes.
            job.needs_rerun = True
            if is_manual or job.pending_trigger_mode != CollaborationNoteRefineTriggerMode.MANUAL:
                job.pending_trigger_mode = trigger_mode
                job.pending_trigger_actor_id = trigger_actor_id
            job.pending_trigger_reason = trigger_reason[:255]
            if is_manual:
                job.run_after = ts
                job.first_queued_at = ts
            else:
                if job.first_queued_at is None or job.first_queued_at < (job.started_at or ts):
                    job.first_queued_at = ts
                cap = job.first_queued_at + timedelta(seconds=max(debounce_seconds, max_coalesce_seconds))
                job.run_after = min(target_run_after, cap)
            job.updated_time = ts
            db.flush()
            return job

        if job.status == CollaborationNoteRefineStatus.PENDING:
            if is_manual:
                job.trigger_mode = CollaborationNoteRefineTriggerMode.MANUAL
                job.trigger_actor_id = trigger_actor_id
                job.trigger_reason = trigger_reason[:255]
                job.run_after = ts
                job.first_queued_at = ts
            else:
                # Preserve existing MANUAL urgency if already queued as manual.
                if job.trigger_mode != CollaborationNoteRefineTriggerMode.MANUAL:
                    first_q = job.first_queued_at or ts
                    cap = first_q + timedelta(seconds=max(debounce_seconds, max_coalesce_seconds))
                    job.run_after = min(target_run_after, cap)
                    job.trigger_reason = trigger_reason[:255]
                else:
                    # Keep manual immediate run_after, update summary context.
                    job.trigger_reason = trigger_reason[:255]
            job.last_error = None
            job.max_attempts = max(1, max_attempts)
            job.updated_time = ts
            db.flush()
            return job

        # COMPLETED or FAILED -> reset into fresh PENDING cycle.
        job.status = CollaborationNoteRefineStatus.PENDING
        job.trigger_mode = trigger_mode
        job.trigger_reason = trigger_reason[:255]
        job.trigger_actor_id = trigger_actor_id
        job.run_after = target_run_after
        job.first_queued_at = ts
        job.needs_rerun = False
        job.pending_trigger_mode = None
        job.pending_trigger_reason = None
        job.pending_trigger_actor_id = None
        job.attempt_count = 0
        job.max_attempts = max(1, max_attempts)
        job.conflict_retry_count = 0
        job.lease_token = None
        job.lease_expires_at = None
        job.last_error = None
        job.started_at = None
        job.finished_at = None
        job.updated_time = ts
        db.flush()
        return job

    def list_recovery_candidates(
        self,
        db: Session,
        *,
        limit: int = 20,
        now: datetime | None = None,
    ) -> list[CollaborationNoteRefineJob]:
        ts = now or business_now()
        due_pending = and_(
            CollaborationNoteRefineJob.status == CollaborationNoteRefineStatus.PENDING,
            CollaborationNoteRefineJob.run_after <= ts,
        )
        expired_running = and_(
            CollaborationNoteRefineJob.status == CollaborationNoteRefineStatus.RUNNING,
            or_(
                CollaborationNoteRefineJob.lease_expires_at.is_(None),
                CollaborationNoteRefineJob.lease_expires_at <= ts,
            ),
        )
        return (
            db.query(CollaborationNoteRefineJob)
            .filter(or_(due_pending, expired_running))
            .order_by(CollaborationNoteRefineJob.run_after.asc(), CollaborationNoteRefineJob.id.asc())
            .limit(max(1, limit))
            .all()
        )


collaboration_note_crud = CollaborationNoteCRUD()
collaboration_note_refine_job_crud = CollaborationNoteRefineJobCRUD()
