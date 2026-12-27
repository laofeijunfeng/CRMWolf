# ruff: noqa: RUF001 -- Chinese log strings use native punctuation.
"""Daily Asia/Shanghai 23:55 scheduler for Data Dashboard historical snapshots (CRM-314)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.dashboard.snapshot_service import (
    capture_all_teams_for_date,
    catch_up_missed_snapshots,
)
from app.utils.time import business_now

logger = logging.getLogger(__name__)


def _seconds_until_next_run(now: datetime, hour: int, minute: int) -> float:
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target = target + timedelta(days=1)
    return max(5.0, (target - now).total_seconds())


class DashboardSnapshotScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task[None] | None = None

    def _run_startup_catch_up(self) -> None:
        cfg = get_settings()
        db = SessionLocal()
        try:
            stats = catch_up_missed_snapshots(
                db,
                capture_hour=cfg.DASHBOARD_SNAPSHOT_HOUR,
                capture_minute=cfg.DASHBOARD_SNAPSHOT_MINUTE,
            )
            if stats["caught_up"] > 0:
                logger.info(
                    "数据看板每日快照启动补采完成：团队 %s，补采批次 %s",
                    stats["teams"],
                    stats["caught_up"],
                )
        finally:
            db.close()

    def _run_daily_capture(self) -> None:
        db = SessionLocal()
        try:
            snap_date = business_now().date()
            stats = capture_all_teams_for_date(db, snapshot_date=snap_date)
            logger.info(
                "数据看板每日历史快照留底完成：日期 %s，团队 %s，留底记录 %s",
                snap_date.isoformat(),
                stats["teams"],
                stats["records"],
            )
        finally:
            db.close()

    async def _run(self) -> None:
        try:
            await asyncio.to_thread(self._run_startup_catch_up)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("数据看板每日快照启动检查失败")

        while self._running:
            cfg = get_settings()
            wait_sec = _seconds_until_next_run(
                business_now(),
                cfg.DASHBOARD_SNAPSHOT_HOUR,
                cfg.DASHBOARD_SNAPSHOT_MINUTE,
            )
            await asyncio.sleep(wait_sec)
            if not self._running:
                break
            try:
                await asyncio.to_thread(self._run_daily_capture)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("数据看板每日快照定时留底失败")

    def start(self) -> None:
        cfg = get_settings()
        if self._running or not cfg.DASHBOARD_SNAPSHOT_SCHEDULER_ENABLED:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info(
            "数据看板每日历史快照调度已启动（每日 %02d:%02d Asia/Shanghai）",
            cfg.DASHBOARD_SNAPSHOT_HOUR,
            cfg.DASHBOARD_SNAPSHOT_MINUTE,
        )

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("数据看板每日历史快照调度已停止")


dashboard_snapshot_scheduler = DashboardSnapshotScheduler()


def start_dashboard_snapshot_scheduler() -> None:
    dashboard_snapshot_scheduler.start()


def stop_dashboard_snapshot_scheduler() -> None:
    dashboard_snapshot_scheduler.stop()
