"""Query audit for the data foundation (CRM-292, acceptance 7).

Every read tool call writes one ``crm_operation_logs`` row with the same field shape the BI executor
logs (tool, object, measures, dimensions, time window, scope, clipping, row count, elapsed, result
code) and never any result data. The row is written on a session of its own and committed, because a
read-only turn has no reason to commit its working session; a structured log line mirrors it for
log-based alerting.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from sqlalchemy.orm import Session

from app.services.operation_log_service import operation_log_service

if TYPE_CHECKING:
    from sqlalchemy.orm import Session as ORMSession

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
        self.scope_clipped: bool | None = None
        self.time_window: str | None = None

    def finish(
        self,
        db: ORMSession,
        *,
        row_count: int | None = None,
        error_code: str | None = None,
        scope_clipped: bool | None = None,
        time_window: str | None = None,
    ) -> dict[str, Any]:
        self.row_count = row_count
        self.error_code = error_code
        self.scope_clipped = scope_clipped
        self.time_window = time_window
        content: dict[str, Any] = {
            "tool": self._tool,
            **{key: value for key, value in self._shape.items() if value not in (None, [], ())},
            "row_count": row_count,
            "elapsed_ms": int((time.monotonic() - self._started) * 1000),
            "error_code": error_code,
        }
        if scope_clipped is not None:
            content["scope_clipped"] = scope_clipped
        if time_window is not None:
            content["time_window"] = time_window
        session_id = self._context.session_id
        if session_id > 0:
            self._persist(db, session_id, content)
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
                **content,
            },
        )
        return content

    def _persist(self, db: ORMSession, session_id: int, content: dict[str, Any]) -> None:
        """Commit the audit row independently; a failure to audit never fails the query itself."""

        try:
            with Session(bind=db.get_bind()) as audit_session:
                operation_log_service.log(
                    audit_session,
                    event_type=EVENT_TYPE,
                    event_action=EVENT_ACTION,
                    resource_type=RESOURCE_TYPE,
                    resource_id=session_id,
                    operator_id=str(self._context.user_id),
                    content=content,
                    team_id=self._context.team_id,
                    commit=True,
                )
        except Exception:
            logger.exception("assistant query audit could not be persisted")


__all__ = ["QueryAudit", "operation_log_service"]
