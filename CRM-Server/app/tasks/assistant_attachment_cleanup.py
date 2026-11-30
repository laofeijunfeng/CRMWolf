"""Daily retention purge for assistant image attachments (runs once at startup, then every 24h)."""

import asyncio
import logging
import time

from app.services import file_storage as file_storage_module

logger = logging.getLogger(__name__)
PURGE_INTERVAL_SECONDS = 24 * 60 * 60


class AssistantAttachmentCleanupScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task[None] | None = None

    async def _run(self) -> None:
        while self._running:
            try:
                stats = await asyncio.to_thread(
                    file_storage_module.file_storage_service.purge_expired_assistant_attachments,
                    now=time.time(),
                )
                if stats.deleted or stats.failed:
                    logger.info(
                        "销售助手附件清理完成：扫描 %s，删除 %s，失败 %s",  # noqa: RUF001
                        stats.scanned, stats.deleted, stats.failed,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("销售助手附件清理失败")
            await asyncio.sleep(PURGE_INTERVAL_SECONDS)

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())
        logger.info("销售助手附件清理已启动")

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
        logger.info("销售助手附件清理已停止")


assistant_attachment_cleanup_scheduler = AssistantAttachmentCleanupScheduler()


def start_assistant_attachment_cleanup_scheduler() -> None:
    assistant_attachment_cleanup_scheduler.start()


def stop_assistant_attachment_cleanup_scheduler() -> None:
    assistant_attachment_cleanup_scheduler.stop()
