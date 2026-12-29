"""Recovery scheduler for durable customer long-term note AI refine jobs (CRM-329)."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.crud.collaboration_note import (
    CollaborationNoteRefineJobCRUD,
    collaboration_note_refine_job_crud,
)
from app.services.collaboration_note_refine_job_service import (
    CollaborationNoteRefineJobRequest,
    CollaborationNoteRefineJobService,
    collaboration_note_refine_job_service,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


class CollaborationNoteRefineRecoveryScheduler:
    def __init__(
        self,
        *,
        job_crud: CollaborationNoteRefineJobCRUD | None = None,
        job_service: CollaborationNoteRefineJobService | None = None,
        session_factory: Callable[[], Session] = SessionLocal,
    ) -> None:
        self.job_crud = job_crud or collaboration_note_refine_job_crud
        self.job_service = job_service or collaboration_note_refine_job_service
        self.session_factory = session_factory
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def recover_once(self) -> dict[str, int]:
        settings = get_settings()
        db = self.session_factory()
        try:
            candidates = self.job_crud.list_recovery_candidates(
                db,
                limit=max(1, int(settings.COLLABORATION_NOTE_REFINE_RECOVERY_BATCH_SIZE)),
            )
            requests = [
                CollaborationNoteRefineJobRequest(
                    team_id=int(candidate.team_id),
                    customer_id=int(candidate.customer_id),
                    job_public_id=str(candidate.public_id),
                    delay_seconds=0.0,
                )
                for candidate in candidates
            ]
        finally:
            db.close()

        counts = {
            "scanned": len(requests),
            "completed": 0,
            "rescheduled": 0,
            "skipped": 0,
            "busy": 0,
            "failed": 0,
        }
        for req in requests:
            try:
                result = await self.job_service.run(req)
            except Exception:
                counts["failed"] += 1
                logger.exception("客户长期笔记提炼任务恢复失败: %s", req.job_public_id)
                continue
            key = {
                "COMPLETED": "completed",
                "RESCHEDULED": "rescheduled",
                "SKIPPED": "skipped",
                "BUSY": "busy",
                "DEFERRED": "rescheduled",
            }.get(result.execution_status, "failed")
            counts[key] += 1
        return counts

    async def _run_scheduler(self) -> None:
        settings = get_settings()
        interval = max(5, int(settings.COLLABORATION_NOTE_REFINE_RECOVERY_INTERVAL_SECONDS))
        while self._running:
            try:
                result = await self.recover_once()
                if result["scanned"]:
                    logger.info("客户长期笔记提炼任务恢复扫描完成: %s", result)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("客户长期笔记提炼任务恢复扫描失败")
            await asyncio.sleep(interval)

    def start(self) -> None:
        settings = get_settings()
        if not settings.COLLABORATION_NOTE_REFINE_RECOVERY_ENABLED or self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_scheduler())
        logger.info("客户长期笔记提炼任务恢复调度已启动")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("客户长期笔记提炼任务恢复调度已停止")


collaboration_note_refine_recovery_scheduler = CollaborationNoteRefineRecoveryScheduler()


def start_collaboration_note_refine_recovery_scheduler() -> None:
    collaboration_note_refine_recovery_scheduler.start()


def stop_collaboration_note_refine_recovery_scheduler() -> None:
    collaboration_note_refine_recovery_scheduler.stop()
