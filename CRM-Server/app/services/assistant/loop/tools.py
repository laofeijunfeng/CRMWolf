# ruff: noqa: RUF001, ANN401 -- Chinese copy; tool results are dynamically typed by design.
"""Server-side execution of loop tool nominations.

Each call gets its own DB session (parallel reads never share the request session), its own audit, and a
wall-clock deadline. A failure is a typed failure; it is never turned into an empty result.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal, Protocol, cast

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.services.agent.data.tools import DataReadTools
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.tools.base import AgentToolContext
from app.services.assistant.loop.contracts import LookupKnowledgeCall, LoopToolCall, LoopTraceToolCall
from app.services.assistant.loop.trace import describe_call, is_empty_result, scope_of
from app.services.assistant.loop_context import published_knowledge_body
from app.services.assistant.tagging import TagSet, tags_for_call

logger = logging.getLogger(__name__)

_INTERNAL_ERROR_MESSAGE = "查询执行出错，请稍后重试"
_MESSAGE_LIMIT = 300
_CONDITION_LIMIT = 8
_CONDITION_LENGTH = 120


@dataclass(frozen=True)
class LoopToolResult:
    tool: str
    ok: bool
    result: Any = None
    elapsed_ms: int = 0
    hits: int | None = None
    clipped: bool = False
    error_code: str | None = None
    error_message: str | None = None
    arguments_summary: str = ""
    # Server-authored description of the call; see loop.trace.describe_call.
    source: str = ""
    conditions: tuple[str, ...] = ()
    verify_route: str | None = None
    empty: bool = False
    scope_clipped: bool = False
    scope_clip_reason: str | None = None
    tags: TagSet | None = None

    def observation(self) -> dict[str, object]:
        payload: dict[str, object] = {
            "tool": self.tool,
            "ok": self.ok,
            "elapsed_ms": self.elapsed_ms,
            "hits": self.hits,
            "clipped": self.clipped,
        }
        if self.error_code is not None:
            payload["error_code"] = self.error_code
            payload["error_message"] = self.error_message
        if self.result is not None:
            raw = _dump(self.result)
            payload["result"] = raw
        return payload


@dataclass(frozen=True)
class LoopToolError(RuntimeError):
    code: str
    message: str


class KnowledgeLoader(Protocol):
    """Body of one published team knowledge doc by exact title; None when the team has none with that title."""

    def __call__(self, db: Session, *, team_id: int, title: str) -> str | None: ...


@dataclass
class LoopToolExecutor:
    data_tools: DataReadTools = field(default_factory=DataReadTools)
    # Injectable so a host can supply knowledge without the assistant tables; the default reads the team's
    # published, enabled conventions through the executor's own session.
    knowledge_loader: KnowledgeLoader | None = None

    async def execute(
        self,
        call: LoopToolCall,
        context: AgentToolContext,
        *,
        deadline_at: float,
    ) -> LoopToolResult:
        tool = call.tool
        arguments_summary = _summary(call)
        session = _session(context.db)
        call_context = _context_for(context, session, deadline_at)
        started = monotonic()
        try:
            remaining = max(0.05, deadline_at - monotonic())
            if tool in {"query_records", "search_content"}:
                coro = self._async_call(tool, call, call_context)
                result = await asyncio.wait_for(coro, timeout=remaining)
            else:
                result = await asyncio.wait_for(
                    asyncio.to_thread(self._sync_call, tool, call, call_context),
                    timeout=remaining,
                )
            # The record's name comes from the server's own resolver, never from the nomination's text. The
            # lookup is decoration: it shares what is left of the call's deadline and cannot fail the call.
            try:
                subject_name = await asyncio.wait_for(
                    asyncio.to_thread(_subject_name, call, call_context),
                    timeout=max(0.05, deadline_at - monotonic()),
                )
            except Exception:
                subject_name = None
            described = describe_call(call, result, subject_name=subject_name)
            scope_clipped, scope_clip_reason = scope_of(result)
            tags = tags_for_call(call, result, permission_codes=context.permission_codes)
            return LoopToolResult(
                tool=tool,
                ok=True,
                result=result,
                elapsed_ms=_elapsed_ms(started),
                hits=_hits(result),
                clipped=_clipped(result),
                arguments_summary=arguments_summary,
                source=described.source,
                conditions=described.conditions,
                verify_route=described.verify_route,
                empty=is_empty_result(result),
                scope_clipped=scope_clipped,
                scope_clip_reason=scope_clip_reason,
                tags=tags,
            )
        except TimeoutError:
            return _failure(
                call, "UPSTREAM_TIMEOUT", "这一步查询超时", started, arguments_summary, context.permission_codes
            )
        except CRMQueryExecutionError as exc:
            code = getattr(exc.error, "code", "QUERY_EXECUTION_FAILED")
            message = getattr(exc.error, "message", str(exc))
            return _failure(call, str(code), str(message), started, arguments_summary, context.permission_codes)
        except LoopToolError as exc:
            return _failure(call, exc.code, exc.message, started, arguments_summary, context.permission_codes)
        except Exception:  # pragma: no cover - defensive boundary
            # The raw exception (it can carry SQL and bound parameters) stays in the server log only.
            logger.exception("loop tool failed: tool=%s", tool)
            return _failure(
                call, "INTERNAL_ERROR", _INTERNAL_ERROR_MESSAGE, started, arguments_summary, context.permission_codes
            )
        finally:
            session.close()

    async def _async_call(self, tool: str, call: LoopToolCall, context: AgentToolContext) -> Any:
        if tool == "query_records" and call.tool == "query_records":
            return await self.data_tools.query_records(call.query, context)
        if tool == "search_content" and call.tool == "search_content":
            return await self.data_tools.search_content(call.query, context)
        raise LoopToolError("QUERY_INVALID", f"未登记的只读工具：{tool}")

    def _sync_call(self, tool: str, call: LoopToolCall, context: AgentToolContext) -> Any:
        if call.tool == "aggregate":
            return self.data_tools.execute_sync("aggregate", call.query, context)
        if call.tool == "get_timeline":
            return self.data_tools.execute_sync("get_timeline", call.query, context)
        if call.tool == "get_rules":
            return self.data_tools.execute_sync("get_rules", call.query, context)
        if call.tool == "suggest_thresholds":
            return self.data_tools.execute_sync("suggest_thresholds", call.query, context)
        if call.tool == "lookup_knowledge":
            return self._lookup_knowledge(call, context)
        raise LoopToolError("QUERY_INVALID", f"未登记的同步工具：{tool}")

    def _lookup_knowledge(self, call: LookupKnowledgeCall, context: AgentToolContext) -> dict[str, str]:
        # Team scope comes from the server's execution context, never from the model's arguments.
        loader = self.knowledge_loader or published_knowledge_body
        body = loader(context.db, team_id=context.team_id, title=call.title)
        if body is None:
            raise LoopToolError("NOT_FOUND", "没有这份团队知识")
        return {"title": call.title, "text": body[: int(get_settings().ASSISTANT_KNOWLEDGE_MAX_CHARS)]}


def _subject_name(call: LoopToolCall, context: AgentToolContext) -> str | None:
    """The record's own name as the server resolves it for this caller; None when it cannot be confirmed."""

    from app.schemas.assistant_conversation import ConversationRecordRef
    from app.services.assistant.context_records import resolve_records

    query = getattr(call, "query", None)
    ref = getattr(query, "subject", None) or getattr(query, "related_to", None)
    if ref is None or ref.resource not in {"customer", "opportunity", "contract"}:
        return None
    try:
        resolved = resolve_records(
            context.db,
            team_id=context.team_id,
            user_id=int(context.user_id),
            records=[
                ConversationRecordRef(
                    kind=cast("Literal['customer', 'opportunity', 'contract']", ref.resource),
                    id=ref.public_id,
                    source="mention",
                )
            ],
            permission_codes=context.permission_codes,
        )
    except Exception:
        return None
    return resolved[0].name if resolved else None


def _summary(call: LoopToolCall) -> str:
    try:
        raw = call.model_dump(mode="json")
        return json.dumps(raw, ensure_ascii=False, separators=(",", ":"))[:500]
    except Exception:
        return call.tool


def _dump(value: Any) -> object:
    """JSON-safe view of a result for the next nomination's prompt: models, lists of models, nested dicts."""

    if hasattr(value, "model_dump"):
        try:
            return value.model_dump(mode="json")
        except Exception:
            return str(value)
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if isinstance(value, dict):
        return {key: _dump(item) for key, item in value.items()}
    return value


def _hits(value: Any) -> int | None:
    for name in ("rows", "entries", "hits", "candidates", "series"):
        item = getattr(value, name, None)
        if isinstance(item, list):
            return len(item)
    return None


def _clipped(value: Any) -> bool:
    warnings = getattr(value, "warnings", None)
    if isinstance(warnings, list):
        return any(getattr(item, "code", None) == "RESULT_TRUNCATED" for item in warnings)
    return bool(getattr(value, "truncated", False))


def trace_call(result: LoopToolResult, *, call_index: int, attempt: int = 1) -> LoopTraceToolCall:
    """The trace record of one attempt: what was called, what came back in counts, and why it failed if it did."""

    return LoopTraceToolCall(
        tool=result.tool,
        call_index=call_index,
        attempt=attempt,
        arguments_summary=result.arguments_summary,
        source=result.source,
        conditions=[item[:_CONDITION_LENGTH] for item in result.conditions[:_CONDITION_LIMIT]],
        verify_route=result.verify_route,
        status="COMPLETED" if result.ok else "FAILED",
        elapsed_ms=result.elapsed_ms,
        hits=result.hits,
        empty=result.empty,
        clipped=result.clipped,
        scope_clipped=result.scope_clipped,
        scope_clip_reason=result.scope_clip_reason,
        error_code=result.error_code,
        error_message=result.error_message,
        tags=result.tags.model_dump(mode="json") if result.tags is not None else None,
    )


def _elapsed_ms(started: float) -> int:
    return max(0, round((monotonic() - started) * 1000))


def _session(db: Session) -> Session:
    bind = db.get_bind()
    engine = bind.engine if hasattr(bind, "engine") else bind
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    return factory()


def _context_for(context: AgentToolContext, session: Session, deadline_at: float) -> AgentToolContext:
    return AgentToolContext(
        db=session,
        team_id=context.team_id,
        user_id=context.user_id,
        session_id=context.session_id,
        authorization=context.authorization,
        permission_codes=context.permission_codes,
        workflow_id=context.workflow_id,
        action_id=context.action_id,
        execution_policy=context.execution_policy,
        authorization_source=context.authorization_source,
        hitl_decision=context.hitl_decision,
        confirmed_by_user=context.confirmed_by_user,
        auto_execute_authorized=context.auto_execute_authorized,
        allowed_tool_names=context.allowed_tool_names,
        allowed_customer_ids=context.allowed_customer_ids,
        source_user_message_id=context.source_user_message_id,
        deadline_at=deadline_at,
        query_retrieval_mode=context.query_retrieval_mode,
    )


def _failure(
    call: LoopToolCall,
    code: str,
    message: str,
    started: float,
    arguments_summary: str,
    permission_codes: frozenset[str] = frozenset(),
) -> LoopToolResult:
    described = describe_call(call)
    tags = tags_for_call(call, None, permission_codes=permission_codes)
    return LoopToolResult(
        tool=call.tool,
        ok=False,
        elapsed_ms=_elapsed_ms(started),
        error_code=code,
        error_message=message[:_MESSAGE_LIMIT],
        arguments_summary=arguments_summary,
        source=described.source,
        conditions=described.conditions,
        verify_route=described.verify_route,
        tags=tags,
    )


__all__ = ["KnowledgeLoader", "LoopToolError", "LoopToolExecutor", "LoopToolResult", "trace_call"]
