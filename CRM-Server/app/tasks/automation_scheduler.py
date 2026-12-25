"""Periodic 15-minute scheduler for published schedule-triggered automations."""
# ruff: noqa: RUF001 -- Chinese log messages use native punctuation.

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.automation.runner import scan_due_scheduled_automations

if TYPE_CHECKING:
    from datetime import datetime

logger = logging.getLogger(__name__)


class AutomationScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def scan_once(self, *, now: datetime | None = None) -> int:
        db = SessionLocal()
        try:
            return await scan_due_scheduled_automations(db, now=now)
        finally:
            db.close()

    async def _run(self) -> None:
        settings = get_settings()
        interval = max(60, settings.AUTOMATION_SCHEDULER_INTERVAL_SECONDS)
        while self._running:
            try:
                count = await self.scan_once()
                if count:
                    logger.info("自动化定时扫描完成，新触发 %s 条", count)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("自动化定时扫描失败")
            await asyncio.sleep(interval)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info("自动化定时扫描调度已启动")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("自动化定时扫描调度已停止")


automation_scheduler = AutomationScheduler()


def start_automation_scheduler() -> None:
    automation_scheduler.start()


def stop_automation_scheduler() -> None:
    automation_scheduler.stop()
