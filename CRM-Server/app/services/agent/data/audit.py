"""Query audit for the data foundation (CRM-292, acceptance 7).

Every read tool call writes one ``crm_operation_logs`` row with the same field shape the BI executor
logs (tool, object, measures, dimensions, time window, scope, clipping, row count, elapsed, result
code) and never any result data. The row is flushed on the caller's session so the caller's
transaction decides; a structured log line mirrors it for tests and log-based alerting.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from app.services.operation_log_service import operation_log_service

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.agent.tools.base import AgentToolContext

logger = logging.getLogger(__name__)

EVENT_TYPE = "assistant_query"
EVENT_ACTION = "execute"
RESOURCE_TYPE = "assistant_data"


class QueryAudit:
    """Times one tool call and records its shape, including on failure."""

    def __init__(self, context: AgentToolContext, tool: str, **shape: object) -> None:
        self._context = context
        self._tool = tool
        self._shape = shape
        self._started = time.monotonic()
        self.row_count: int | None = None
        self.error_code: str | None = None

    def finish(self, db: Session, *, row_count: int | None = None, error_code: str | None = None) -> dict[str, Any]:
        self.row_count = row_count
        self.error_code = error_code
        content = {
            "tool": self._tool,
            **{key: value for key, value in self._shape.items() if value not in (None, [], ())},
            "row_count": row_count,
            "elapsed_ms": int((time.monotonic() - self._started) * 1000),
            "error_code": error_code,
        }
        session_id = self._context.session_id
        if session_id > 0:
            operation_log_service.log(
                db,
                event_type=EVENT_TYPE,
                event_action=EVENT_ACTION,
                resource_type=RESOURCE_TYPE,
                resource_id=session_id,
                operator_id=str(self._context.user_id),
                content=content,
                team_id=self._context.team_id,
                commit=False,
            )
        logger.info(
            "agent_data_query",
            extra={
                "event_type": EVENT_TYPE,
                "event_action": EVENT_ACTION,
                "resource_type": RESOURCE_TYPE,
                "operator_id": self._context.user_id,
                "user_id": self._context.user_id,
                "team_id": self._context.team_id,
                "request_id": self._context.action_id or self._context.workflow_id or str(session_id),
                "tool": self._tool,
                **content,
                "elapsed_ms": content["elapsed_ms"],
            },
        )
        return content


__all__ = ["QueryAudit", "operation_log_service"]
