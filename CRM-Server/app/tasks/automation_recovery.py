"""Recovery scheduler consuming automation inbox events, retrying runs, expiring cards and cleaning old runs."""

from __future__ import annotations

import asyncio
import logging

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.automation.runner import run_recovery_tick

logger = logging.getLogger(__name__)


class AutomationRecoveryScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._kick_tasks: set[asyncio.Task[dict[str, int]]] = set()

    async def recover_once(self, *, limit: int | None = None) -> dict[str, int]:
        settings = get_settings()
        db = SessionLocal()
        try:
            return await run_recovery_tick(db, limit=limit or max(1, settings.AUTOMATION_RECOVERY_BATCH_SIZE))
        finally:
            db.close()

    def kick_once(self) -> None:
        """Low-latency background wake-up scheduled on the app event loop after commit."""
        try:
            loop = asyncio.get_running_loop()
            task = loop.create_task(self.recover_once())
            self._kick_tasks.add(task)
            task.add_done_callback(self._kick_tasks.discard)
        except RuntimeError:
            pass

    async def _run(self) -> None:
        settings = get_settings()
        interval = max(10, settings.AUTOMATION_RECOVERY_INTERVAL_SECONDS)
        while self._running:
            try:
                summary = await self.recover_once()
                if any(summary.values()):
                    logger.info("自动化恢复扫描完成: %s", summary)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("自动化恢复扫描失败")
            await asyncio.sleep(interval)

    def start(self) -> None:
        settings = get_settings()
        if not settings.AUTOMATION_RECOVERY_ENABLED or self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info("自动化恢复与事件消费调度已启动")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("自动化恢复与事件消费调度已停止")


automation_recovery_scheduler = AutomationRecoveryScheduler()


def start_automation_recovery_scheduler() -> None:
    automation_recovery_scheduler.start()


def stop_automation_recovery_scheduler() -> None:
    automation_recovery_scheduler.stop()
