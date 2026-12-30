# ruff: noqa: RUF001, ANN401 -- Chinese copy; tool results are dynamically typed by design.
"""Server-side execution of loop tool nominations.

Each call gets its own DB session (parallel reads never share the request session), its own audit, and a
wall-clock deadline. A failure is a typed failure; it is never turned into an empty result.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal, Protocol, cast
from weakref import WeakKeyDictionary

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.schemas.dashboard import DashboardGlobalFilters
from app.services.agent.data.tools import DataReadTools
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.tools.base import AgentToolContext
from app.services.assistant.failure_contract import ORGANIZE_FAILURE_MESSAGE
from app.services.assistant.loop.contracts import (
    DashboardChartToolResult,
    LookupKnowledgeCall,
    LoopToolCall,
    LoopTraceToolCall,
    QueryChartCall,
)
from app.services.assistant.loop.draft_tools import (
    DRAFT_TOOL_NAMES,
    DraftToolError,
    execute_draft_tool,
    resolve_activity_draft_customer_public_id,
)
from app.services.assistant.loop.trace import describe_call, is_empty_result, scope_of
from app.services.assistant.loop_context import published_knowledge_body
from app.services.assistant.tagging import TagSet, tags_for_call

logger = logging.getLogger(__name__)
_INTERNAL_ERROR_MESSAGE = "查询执行出错，请稍后重试"
_MESSAGE_LIMIT = 300
_CONDITION_LIMIT = 8
_CONDITION_LENGTH = 120
_OBSERVATION_MAX_CHARS = 12_000
_KNOWLEDGE_OBSERVATION_MAX_CHARS = 16_000
_STRIP_RESULT_KEYS = frozenset(
    {"executed_queries", "executed_query", "result_set_id", "applied_filters", "applied_sorts"}
)
_SESSION_FACTORIES: WeakKeyDictionary[Any, sessionmaker[Session]] = WeakKeyDictionary()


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
    draft_task_public_id: str | None = None
    draft_card_issued: bool = False
    draft_discarded: bool = False
    draft_retryable: bool | None = None
    draft_customer_public_id: str | None = None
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
            projected, truncated = _project_observation(self.tool, self.result)
            payload["result"] = projected
            if truncated:
                payload["_truncated"] = True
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
        allow_write: bool = False,
        conversation_id: int | None = None,
        structurer: Any = None,
        quality_gate: Any = None,
        follow_up: Any = None,
        mentioned_customer_public_id: str | None = None,
        raw_question: str | None = None,
    ) -> LoopToolResult:
        tool = call.tool
        arguments_summary = _summary(call)
        started = monotonic()
        if tool in DRAFT_TOOL_NAMES:
            try:
                remaining = max(0.05, deadline_at - monotonic())
                draft_exec = await asyncio.wait_for(
                    execute_draft_tool(
                        cast("Any", call),
                        db=context.db,
                        team_id=context.team_id,
                        user_id=int(context.user_id),
                        permission_codes=context.permission_codes,
                        conversation_id=conversation_id,
                        allow_write=allow_write,
                        structurer=structurer,
                        quality_gate=quality_gate,
                        follow_up=follow_up,
                        mentioned_customer_public_id=mentioned_customer_public_id,
                        raw_question=raw_question,
                    ),
                    timeout=remaining,
                )
                return LoopToolResult(
                    tool=tool,
                    ok=True,
                    result=draft_exec.payload,
                    elapsed_ms=_elapsed_ms(started),
                    hits=1,
                    arguments_summary=arguments_summary,
                    source=draft_exec.source,
                    conditions=draft_exec.conditions,
                    draft_task_public_id=draft_exec.task_public_id,
                    draft_card_issued=draft_exec.card_issued,
                    draft_discarded=draft_exec.discarded,
                )
            except TimeoutError:
                with contextlib.suppress(Exception):
                    context.db.rollback()
                if tool == "upsert_activity_draft":
                    candidate_pid = getattr(call, "customer_public_id", None) or mentioned_customer_public_id
                    cust_pid = resolve_activity_draft_customer_public_id(
                        context.db,
                        team_id=context.team_id,
                        user_id=int(context.user_id),
                        permission_codes=context.permission_codes,
                        conversation_id=conversation_id,
                        customer_public_id=candidate_pid if isinstance(candidate_pid, str) else None,
                        draft_id=getattr(call, "draft_id", None),
                    )
                    return _failure(
                        call,
                        "UPSTREAM_TIMEOUT",
                        ORGANIZE_FAILURE_MESSAGE,
                        started,
                        arguments_summary,
                        draft_retryable=True,
                        draft_customer_public_id=cust_pid,
                    )
                return _failure(call, "UPSTREAM_TIMEOUT", "草稿处理超时", started, arguments_summary)
            except DraftToolError as exc:
                return _failure(
                    call,
                    exc.code,
                    exc.message,
                    started,
                    arguments_summary,
                    draft_retryable=exc.retryable,
                    draft_customer_public_id=exc.customer_public_id,
                )
            except Exception:  # pragma: no cover - defensive boundary
                logger.exception("draft loop tool failed: tool=%s", tool)
                with contextlib.suppress(Exception):
                    context.db.rollback()
                if tool == "upsert_activity_draft":
                    candidate_pid = getattr(call, "customer_public_id", None) or mentioned_customer_public_id
                    cust_pid = resolve_activity_draft_customer_public_id(
                        context.db,
                        team_id=context.team_id,
                        user_id=int(context.user_id),
                        permission_codes=context.permission_codes,
                        conversation_id=conversation_id,
                        customer_public_id=candidate_pid if isinstance(candidate_pid, str) else None,
                        draft_id=getattr(call, "draft_id", None),
                    )
                    return _failure(
                        call,
                        "INTERNAL_ERROR",
                        "跟进整理遇到异常，未写入 CRM，请稍后重试。",
                        started,
                        arguments_summary,
                        draft_retryable=True,
                        draft_customer_public_id=cust_pid,
                    )
                return _failure(call, "INTERNAL_ERROR", _INTERNAL_ERROR_MESSAGE, started, arguments_summary)
        session = _session(context.db)
        call_context = _context_for(context, session, deadline_at)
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
        if call.tool == "query_chart":
            return self._query_chart(call, context)
        raise LoopToolError("QUERY_INVALID", f"未登记的同步工具：{tool}")

    def _lookup_knowledge(self, call: LookupKnowledgeCall, context: AgentToolContext) -> dict[str, str]:
        # Team scope comes from the server's execution context, never from the model's arguments.
        loader = self.knowledge_loader or published_knowledge_body
        body = loader(context.db, team_id=context.team_id, title=call.title)
        if body is None:
            raise LoopToolError("NOT_FOUND", "没有这份团队知识")
        return {"title": call.title, "text": body[: int(get_settings().ASSISTANT_KNOWLEDGE_MAX_CHARS)]}

    def _query_chart(self, call: QueryChartCall, context: AgentToolContext) -> DashboardChartToolResult:
        from app.services.dashboard.ai_generator import normalize_and_validate_widget_config
        from app.services.dashboard.query_engine import dashboard_query_engine

        user_id = int(context.user_id)
        norm = normalize_and_validate_widget_config(
            context.db,
            team_id=context.team_id,
            user_id=user_id,
            permission_codes=context.permission_codes,
            config=call.config,
        )
        if not norm.ok or norm.config is None:
            if norm.status == "permission_denied":
                raise LoopToolError("PERMISSION_DENIED", norm.reason or "当前账号没有该数据的查看权限")
            raise LoopToolError("QUERY_INVALID", norm.reason or "图表配置校验未通过")
        normalized = norm.config

        response = dashboard_query_engine.execute_query(
            context.db,
            team_id=context.team_id,
            user_id=user_id,
            permission_codes=context.permission_codes,
            config=normalized,
            global_filters=DashboardGlobalFilters(),
        )
        if response.status == "permission_denied":
            raise LoopToolError("PERMISSION_DENIED", response.permission_message or "当前账号没有该数据的查看权限")
        if response.status == "error":
            raise LoopToolError("QUERY_INVALID", response.permission_message or "图表查询执行失败")
        return DashboardChartToolResult(title=call.title, config=normalized, response=response)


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


def _compact_json_len(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _shrink_strings(value: object, max_len: int) -> tuple[object, bool]:
    if isinstance(value, str):
        if len(value) > max_len:
            return f"{value[:max_len]}…", True
        return value, False
    if isinstance(value, list):
        changed = False
        out: list[object] = []
        for item in value:
            shrunk, did = _shrink_strings(item, max_len)
            out.append(shrunk)
            changed = changed or did
        return out, changed
    if isinstance(value, dict):
        changed = False
        out_dict: dict[str, object] = {}
        for key, item in value.items():
            shrunk, did = _shrink_strings(item, max_len)
            out_dict[key] = shrunk
            changed = changed or did
        return out_dict, changed
    return value, False


def _project_observation(tool: str, value: Any) -> tuple[object, bool]:
    """Strip heavy internal fields and cap serialized observation size so multi-step prompts stay compact."""

    if tool == "query_chart" and isinstance(value, DashboardChartToolResult):
        resp = value.response
        compact: dict[str, object] = {
            "title": value.title,
            "status": resp.status,
            "object_key": resp.object_key,
            "object_label": resp.object_label,
            "chart_type": resp.chart_type,
            "analysis_mode": resp.analysis_mode,
            "metric_label": resp.metric_label,
            "scope_label": resp.scope_label,
            "scope_clipped": resp.scope_clipped,
            "scope_clip_reason": resp.scope_clip_reason,
            "total_records": resp.total_records,
            "target_display": resp.target_display,
            "header_badge": resp.header_badge.label if resp.header_badge else None,
            "series": [
                {
                    "label": s.label,
                    "points": [
                        {
                            "label": pt.bucket_label,
                            "display": pt.display,
                            **(
                                {"previous_display": pt.previous_display}
                                if pt.previous_display is not None
                                else {}
                            ),
                        }
                        for pt in s.points[:24]
                    ],
                }
                for s in resp.series[:8]
            ],
        }
        if resp.funnel_steps:
            compact["funnel_steps"] = [
                {
                    "label": st.label,
                    "display": st.display,
                    "step_rate": f"{st.step_rate:.1f}%",
                    "overall_rate": f"{st.overall_rate:.1f}%",
                }
                for st in resp.funnel_steps[:8]
            ]
        if resp.kpi is not None:
            compact["kpi"] = {
                "display": resp.kpi.display,
                "previous_display": resp.kpi.previous_display,
                "delta_display": resp.kpi.delta_display,
                "target_display": resp.kpi.target_display,
            }
        if resp.snapshot_start_date:
            compact["snapshot_start_date"] = resp.snapshot_start_date
            compact["pre_snapshot_count"] = resp.pre_snapshot_count
        if _compact_json_len(compact) <= _OBSERVATION_MAX_CHARS:
            return compact, False
        return _shrink_strings(compact, 200)[0], True

    raw = _dump(value)
    truncated = False
    if isinstance(raw, dict):
        cleaned: dict[str, object] = {
            key: item for key, item in raw.items() if key not in _STRIP_RESULT_KEYS
        }
        # Grounded facts duplicate detail rows; drop them when rows are present.
        if cleaned.get("rows") and "facts" in cleaned:
            cleaned.pop("facts", None)
        prov = cleaned.get("provenance")
        if isinstance(prov, dict) and "verify_route" in prov:
            cleaned["provenance"] = {k: v for k, v in prov.items() if k != "verify_route"}
        if tool == "lookup_knowledge" and isinstance(cleaned.get("text"), str):
            text = cast("str", cleaned["text"])
            if len(text) > _KNOWLEDGE_OBSERVATION_MAX_CHARS:
                cleaned["text"] = f"{text[:_KNOWLEDGE_OBSERVATION_MAX_CHARS]}\n...[正文已截断]"
                truncated = True
        projected: object = cleaned
    else:
        projected = raw

    max_chars = (
        _KNOWLEDGE_OBSERVATION_MAX_CHARS + 512
        if tool == "lookup_knowledge"
        else _OBSERVATION_MAX_CHARS
    )
    if _compact_json_len(projected) <= max_chars:
        return projected, truncated

    # Trim list payloads gracefully while preserving valid JSON structure.
    truncated = True
    if isinstance(projected, dict):
        projected = dict(projected)
        list_keys = ("rows", "entity_refs", "entries", "hits", "by_customer", "facts")
        for _ in range(6):
            if _compact_json_len(projected) <= max_chars:
                break
            shrank_any = False
            for key in list_keys:
                items = projected.get(key)
                if isinstance(items, list) and len(items) > 1:
                    projected[key] = items[: max(1, len(items) // 2)]
                    shrank_any = True
            series = projected.get("series")
            if isinstance(series, list):
                new_series = []
                for s in series:
                    if isinstance(s, dict) and isinstance(s.get("buckets"), list) and len(s["buckets"]) > 5:
                        new_s = dict(s)
                        new_s["buckets"] = s["buckets"][: max(5, len(s["buckets"]) // 2)]
                        new_series.append(new_s)
                        shrank_any = True
                    else:
                        new_series.append(s)
                projected["series"] = new_series
            if not shrank_any:
                break
    elif isinstance(projected, list):
        while len(projected) > 1 and _compact_json_len(projected) > max_chars:
            projected = projected[: max(1, len(projected) // 2)]

    if _compact_json_len(projected) > max_chars:
        projected, _ = _shrink_strings(projected, 400)

    if _compact_json_len(projected) > max_chars:
        serialized = json.dumps(projected, ensure_ascii=False, separators=(",", ":"))
        return {"_truncated": True, "preview": serialized[: max(256, max_chars - 64)]}, True

    return projected, truncated


def _hits(value: Any) -> int | None:
    if isinstance(value, DashboardChartToolResult):
        return value.response.total_records if value.response.total_records > 0 else len(value.response.bucket_keys)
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
    try:
        factory = _SESSION_FACTORIES.get(engine)
        if factory is None:
            factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
            _SESSION_FACTORIES[engine] = factory
        return factory()
    except TypeError:
        return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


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
    *,
    draft_retryable: bool | None = None,
    draft_customer_public_id: str | None = None,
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
        draft_retryable=draft_retryable,
        draft_customer_public_id=draft_customer_public_id,
        tags=tags,
    )


__all__ = ["KnowledgeLoader", "LoopToolError", "LoopToolExecutor", "LoopToolResult", "trace_call"]
