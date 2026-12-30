# ruff: noqa: RUF001, ANN401, ARG002 -- Chinese copy; tool results and loop hooks are dynamic.
"""The CRM-293 query loop: bounded structured nominations, server-side execution and deterministic display."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal, cast, get_args
from uuid import uuid4

from pydantic import ValidationError

from app.core.config import get_settings
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY, AmbiguityEntry
from app.services.agent.bi.orchestrator import (
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    ProcessStepSnapshot,
)
from app.services.agent.bi.relative_period import describe_period
from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    AggregateQuery,
    ContentSearchResult,
    MeasureResult,
    ThresholdCandidate,
    ThresholdCandidatesResult,
    ThresholdSpec,
    TimelineResult,
)
from app.services.agent.data.tools import DataReadTools
from app.services.agent.query.schemas import CRMQueryResult, EntityRef
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.schemas import (
    AgentUIAction,
    AgentUIBlock,
    AskQuestionAction,
    OpenPageAction,
    ProcessItemStatus,
    ReanswerAction,
    RequestMetricRegistrationAction,
)
from app.services.assistant.failure_contract import (
    is_config_failure_code,
    loop_failure_presentation,
    root_failure_code,
    root_failure_presentation,
)
from app.services.assistant.loop.composer import (
    compose_chart_blocks,
    compose_content_blocks,
    compose_error,
    compose_measure_blocks,
    compose_notice,
    compose_records_blocks,
    compose_text_block,
    compose_threshold_clarification,
    compose_timeline_blocks,
)
from app.services.assistant.loop.contracts import (
    UNCOVERED_REASONS,
    AggregateCall,
    AnswerSuggestion,
    AskNomination,
    CallToolsNomination,
    CannotAnswer,
    DashboardChartToolResult,
    IssuedLoopClarification,
    LoopAnswer,
    LoopNomination,
    LoopNominationRoot,
    LoopRecordContext,
    LoopResult,
    LoopTeamConventions,
    LoopToolCall,
    LoopTraceModelCall,
    LoopTraceStep,
    LoopTraceToolCall,
    LoopUserPreferences,
    RegisteredAmbiguityAsk,
    ThresholdAsk,
    nomination_from_flat,
)
from app.services.assistant.loop.draft_tools import (
    DRAFT_MUTATION_TOOLS,
    DRAFT_TOOL_NAMES,
    MAX_DRAFT_MUTATIONS_PER_TURN,
    is_heavy_draft_call,
)
from app.services.assistant.loop.grounding import (
    EMPTY_RESULT_TITLE,
    NUMBER_FALLBACK_TEXT,
    NUMBER_WARNING_TITLE,
    ungrounded_sentences,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT, build_static_prompt, build_step_messages
from app.services.assistant.loop.today_focus import TodayFocusService
from app.services.assistant.loop.tools import LoopToolExecutor, LoopToolResult, trace_call
from app.services.assistant.loop.trace import object_label, process_item_from_trace_step, today_focus_call
from app.services.assistant.model_transport import (
    AssistantLLMError,
    AssistantModelTransport,
    OutputMode,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)
from app.services.write_policy import PAGE_BY_KEY, PageKey, PageTarget
from app.utils.time import business_today

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.orm import Session

    from app.schemas.assistant_conversation import ConversationLink


logger = logging.getLogger(__name__)

_TEXT_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(%|％|万|亿)?")
_LIST_MARKER_RE = re.compile(r"(?m)^\s*(?:\*{1,2})?\d+[.、)）](?:\*{1,2})?\s*")
_PHANTOM_DRAFT_CLAIM_RE = re.compile(
    r"(?:草稿已|已起草|已为你起草|已帮你起草|已生成草稿|已准备好草稿|已更新草稿|请在(?:下方)?卡片上?确认|在(?:下方)?卡片上?确认后再提交)"
)
_SKIP_ROW_ID_KEYS = frozenset({"id", "public_id", "fact_id"})
_INTERNAL_ID_RE = re.compile(r"\b(?:ast)_[0-9a-f]{8,}\b")
_TTL_SECONDS = 30 * 60
# Each threshold candidate is computed once before it is offered; a slow one must not hold the step.
_THRESHOLD_PROBE_SECONDS = 5
_CONDITION_LIMIT = 8
# Step titles: each nomination is one step, named by what it did.
_NOMINATING_TITLE = "分析问题"
_UNDERSTAND_TITLE = "理解问题"
_CANNOT_ANSWER_TITLE = "判断能否回答"
_ANSWER_TITLE = "整理回答"
_TODAY_FOCUS_TITLE = "生成今日关注"
THRESHOLD_TITLE = "确认金额门槛"  # public: the conversation layer marks this step skipped when a caliber answers it
_CALIBER_TITLE = "确认统计口径"
_CRASHED_STEP_TITLE = "这一步出错"
_CRASHED_STEP_DESCRIPTION = "处理时遇到异常，这一步未完成。"
_CRASHED_TEXT = "处理时遇到异常，可以重新试试。"


class QueryLoopRunner:
    def __init__(
        self,
        *,
        transport: AssistantModelTransport | None = None,
        data_tools: DataReadTools | None = None,
        today_focus: TodayFocusService | None = None,
    ) -> None:
        self.transport = transport or AssistantModelTransport()
        self.data_tools = data_tools or DataReadTools()
        self.today_focus = today_focus or TodayFocusService()
        self._settings = get_settings()

    async def run(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: int,
        question: str,
        permission_codes: frozenset[str],
        authorization: str | None,
        entry_public_id: str,
        mode: str = "answer",
        records: list[LoopRecordContext] | None = None,
        preferences: LoopUserPreferences | None = None,
        conventions: LoopTeamConventions | None = None,
        previous_query_frame: dict[str, Any] | None = None,
        active_drafts: list[dict[str, object]] | None = None,
        explicit_action: str | None = None,
        enable_draft_tools: bool = True,
        structurer: Any = None,
        quality_gate: Any = None,
        follow_up: Any = None,
        mentioned_customer_public_id: str | None = None,
        on_step: Callable[[list[ProcessStepSnapshot]], Awaitable[None]] | None = None,
        stop_check: Callable[[], bool] | None = None,
        allow_write: bool = True,
    ) -> LoopResult:
        started = monotonic()
        budget = float(self._settings.ASSISTANT_LOOP_BUDGET_SECONDS)
        heavy_budget = float(self._settings.ASSISTANT_LOOP_HEAVY_BUDGET_SECONDS)
        deadline = started + budget
        max_steps = int(self._settings.ASSISTANT_LOOP_MAX_STEPS)
        tool_timeout = float(self._settings.ASSISTANT_LOOP_TOOL_TIMEOUT_SECONDS)
        draft_timeout = float(self._settings.ASSISTANT_LOOP_DRAFT_TIMEOUT_SECONDS)
        intake_timeout = float(self._settings.ASSISTANT_LOOP_ACTIVITY_INTAKE_TIMEOUT_SECONDS)
        max_parallel = max(1, int(self._settings.ASSISTANT_LOOP_MAX_PARALLEL_READS))
        draft_tools_active = bool(enable_draft_tools and allow_write)
        base_context = AgentToolContext(
            db=db,
            team_id=team_id,
            user_id=user_id,
            session_id=conversation_id,
            authorization=authorization or "",
            permission_codes=permission_codes,
            deadline_at=deadline,
        )
        chart_catalog = _safe_dashboard_chart_catalog(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
        )
        static_prompt = build_static_prompt(
            question=question,
            permission_codes=permission_codes,
            mode=mode,
            records=records,
            preferences=preferences,
            conventions=conventions,
            previous_query_frame=previous_query_frame,
            active_drafts=active_drafts,
            include_draft_tools=draft_tools_active,
            explicit_action=explicit_action,
            dashboard_chart_catalog=chart_catalog,
        )
        observations: list[dict[str, object]] = []
        step_history: list[dict[str, object]] = []
        results: list[Any] = []
        # One record per step: the nomination call hangs on the step it nominated.
        trace: list[LoopTraceStep] = []
        # The same serialized items are streamed live and persisted, so what the user watched is what reloads.
        process_steps: list[dict[str, object]] = []
        steps_used = 0
        # One bounded rewrite per turn per check: ungrounded conclusions, ungrounded numbers, or phantom draft claims.
        answer_repairs = 0
        number_repairs = 0
        draft_claim_repairs = 0
        stopped = False
        model_failure: str | None = None
        last_threshold: tuple[AggregateCall, str] | None = None
        last_query_frame: dict[str, Any] | None = None
        cached_model_config: tuple[str, str, str, OutputMode, bool] | None = None
        draft_mutations_used = 0
        last_draft_task_public_id: str | None = None
        last_draft_discarded = False
        failed_draft_tools: set[str] = set()
        failed_activity_draft: LoopToolResult | None = None
        def add_process(step: LoopTraceStep) -> None:
            payload: dict[str, object] = process_item_from_trace_step(step).model_dump(mode="json")
            for index, existing in enumerate(process_steps):
                if existing.get("key") == payload["key"]:
                    process_steps[index] = payload
                    return
            process_steps.append(payload)

        async def emit(step: LoopTraceStep) -> None:
            add_process(step)
            if on_step is None:
                return
            with contextlib.suppress(Exception):
                await on_step(
                    [
                        ProcessStepSnapshot(
                            key=str(item["key"]),
                            title=str(item["title"]),
                            status=cast("ProcessItemStatus", item["status"]),
                            description=cast("str | None", item.get("description")),
                            item=item,
                        )
                        for item in process_steps
                    ]
                )

        async def turn() -> LoopResult:
            """The bounded loop and its closing; a fault inside it is caught by ``run`` and put on record."""
            nonlocal answer_repairs, cached_model_config, deadline, draft_claim_repairs
            nonlocal failed_activity_draft, last_query_frame, last_threshold, draft_mutations_used, last_draft_discarded
            nonlocal last_draft_task_public_id, model_failure, number_repairs, steps_used, stopped
            while steps_used < max_steps:
                if stop_check is not None and stop_check():
                    stopped = True
                    cancelled = LoopTraceStep(
                        step=steps_used + 1,
                        title="未完成的查询",
                        status="CANCELLED",
                        description="用户停止；未完成的部分不出结论。",
                    )
                    trace.append(cancelled)
                    await emit(cancelled)
                    break
                remaining = deadline - monotonic()
                # Only require 1s to allow a final answer synthesis; tool_timeout is enforced right before call_tools.
                if remaining <= 1.0:
                    break
                step_started = monotonic()
                step_record = LoopTraceStep(step=steps_used + 1, title=_NOMINATING_TITLE, status="RUNNING")
                trace.append(step_record)
                nomination, failure_code, cached_model_config = await self._nominate(
                    db,
                    team_id=team_id,
                    static_prompt=static_prompt,
                    step_history=step_history,
                    model_config=cached_model_config,
                    timeout_seconds=min(float(self._settings.ASSISTANT_LOOP_MODEL_TIMEOUT_SECONDS), remaining),
                    step_record=step_record,
                )
                step_record.model_ms = _elapsed_ms(step_started)
                if nomination is None:
                    # A model failure is its own outcome: the step failed, and the copy says so instead of
                    # blaming the step or time budget.
                    step_record.status = "FAILED"
                    step_record.elapsed_ms = step_record.model_ms
                    step_record.description = _model_failure_description(failure_code)
                    await emit(step_record)
                    model_failure = failure_code
                    if stop_check is not None and stop_check():
                        stopped = True
                    break
                if stop_check is not None and stop_check():
                    # The owner pressed 停止 while this nomination was in flight: the nomination is not
                    # acted on and no final answer built after the stop is delivered (ADR 0011 §2).
                    step_record.status = "CANCELLED"
                    step_record.description = "用户停止；这一步的提名不再执行，未完成的部分不出结论。"
                    await emit(step_record)
                    stopped = True
                    break
                action = nomination.action
                has_open_drafts = any(d.get("state") != "COMMITTED" for d in (active_drafts or []))
                if has_open_drafts and action in {"today_focus", "ask"}:
                    steps_used += 1
                    step_record.title = _TODAY_FOCUS_TITLE if action == "today_focus" else _CALIBER_TITLE
                    step_record.status = "FAILED"
                    step_record.rejected = True
                    rejection = (
                        "当前有进行中的草稿，此时不能发起 today_focus 或新的口径/门槛追问；"
                        "请使用草稿工具（upsert_activity_draft/upsert_entity_draft/discard_draft/inspect_draft）"
                        "、只读查询或直接 answer。"
                    )
                    step_record.description = rejection
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    feedback: dict[str, object] = {"action": action, "ok": False, "reason": rejection}
                    observations.append(feedback)
                    step_history.append({"nomination": _nomination_summary(nomination), "observations": [feedback]})
                    await emit(step_record)
                    continue
                if action == "call_tools":
                    call_nomination = cast("CallToolsNomination", nomination)
                    has_heavy_draft = any(is_heavy_draft_call(call) for call in call_nomination.calls)
                    if has_heavy_draft:
                        deadline = max(deadline, started + heavy_budget)
                    remaining_for_tools = deadline - monotonic()
                    if remaining_for_tools <= tool_timeout:
                        if results and remaining_for_tools > 1.0:
                            steps_used += 1
                            step_record.title = _calls_title(call_nomination.calls)
                            step_record.status = "FAILED"
                            step_record.rejected = True
                            step_record.description = "剩余时间不足以再发起新查询，请根据已查到的数据直接回答。"
                            step_record.elapsed_ms = _elapsed_ms(step_started)
                            low_budget: dict[str, object] = {
                                "tool": "call_tools",
                                "ok": False,
                                "error_code": "BUDGET_LOW",
                                "error_message": "剩余时间不足以再发起新查询；请基于已有结果直接输出 answer。",
                            }
                            observations.append(low_budget)
                            step_history.append(
                                {"nomination": _nomination_summary(nomination), "observations": [low_budget]}
                            )
                            await emit(step_record)
                            continue
                        step_record.title = _calls_title(call_nomination.calls)
                        step_record.status = "CANCELLED"
                        step_record.description = "剩余时长不足以执行这一步查询。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        await emit(step_record)
                        break
                    steps_used += 1
                    step_record.title = _calls_title(call_nomination.calls)
                    await emit(step_record)
                    if len(call_nomination.calls) > max_parallel:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = f"一步最多 {max_parallel} 个只读调用；这次提名被驳回。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        too_many: dict[str, object] = {
                            "tool": "call_tools",
                            "ok": False,
                            "reason": step_record.description,
                        }
                        observations.append(too_many)
                        step_history.append({"nomination": _nomination_summary(nomination), "observations": [too_many]})
                        await emit(step_record)
                        continue
                    step_draft_mutations = sum(
                        1 for call in call_nomination.calls if call.tool in DRAFT_MUTATION_TOOLS
                    )
                    if step_draft_mutations > 0 and not draft_tools_active:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = "当前只读轮次不能修改或创建草稿。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        denied_draft: dict[str, object] = {
                            "tool": "call_tools",
                            "ok": False,
                            "error_code": "WRITE_NOT_ALLOWED",
                            "error_message": step_record.description,
                        }
                        observations.append(denied_draft)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [denied_draft]}
                        )
                        await emit(step_record)
                        continue
                    if draft_mutations_used + step_draft_mutations > MAX_DRAFT_MUTATIONS_PER_TURN:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = "本轮草稿更新次数已达上限，请基于当前草稿状态直接答复用户。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        cap_hit: dict[str, object] = {
                            "tool": "call_tools",
                            "ok": False,
                            "error_code": "DRAFT_MUTATION_LIMIT",
                            "error_message": step_record.description,
                        }
                        observations.append(cap_hit)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [cap_hit]}
                        )
                        await emit(step_record)
                        continue
                    blocked_retries = [
                        call.tool for call in call_nomination.calls if call.tool in failed_draft_tools
                    ]
                    if blocked_retries:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = "本轮草稿处理已失败并停止，不再重复调用。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        retry_blocked: dict[str, object] = {
                            "tool": "call_tools",
                            "ok": False,
                            "error_code": "DRAFT_RETRY_BLOCKED",
                            "error_message": (
                                "上一步草稿整理已失败，本轮不再用相同工具重复尝试；请直接基于已有结果回复用户。"
                            ),
                        }
                        observations.append(retry_blocked)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [retry_blocked]}
                        )
                        await emit(step_record)
                        continue
                    has_draft_call = any(call.tool in DRAFT_TOOL_NAMES for call in call_nomination.calls)
                    tool_started = monotonic()
                    if has_draft_call:
                        call_results = []
                        for call in call_nomination.calls:
                            per_call_timeout = (
                                intake_timeout
                                if is_heavy_draft_call(call)
                                else draft_timeout
                                if call.tool in DRAFT_TOOL_NAMES
                                else tool_timeout
                            )
                            call_deadline = min(deadline, monotonic() + per_call_timeout)
                            call_results.append(
                                await self._execute_call(
                                    call,
                                    base_context,
                                    call_deadline,
                                    allow_write=draft_tools_active,
                                    conversation_id=conversation_id,
                                    structurer=structurer,
                                    quality_gate=quality_gate,
                                    follow_up=follow_up,
                                    mentioned_customer_public_id=mentioned_customer_public_id,
                                    raw_question=question,
                                )
                            )
                    else:
                        step_deadline = min(deadline, monotonic() + tool_timeout)
                        call_results = list(
                            await asyncio.gather(
                                *[
                                    self._execute_call(
                                        call,
                                        base_context,
                                        step_deadline,
                                        allow_write=draft_tools_active,
                                        conversation_id=conversation_id,
                                        structurer=structurer,
                                        quality_gate=quality_gate,
                                        follow_up=follow_up,
                                        mentioned_customer_public_id=mentioned_customer_public_id,
                                        raw_question=question,
                                    )
                                    for call in call_nomination.calls
                                ]
                            )
                        )
                    first_pass = list(call_results)
                    # One bounded read-only retry for failed read calls only; never auto-retry draft mutations.
                    failed_read_indices = [
                        idx
                        for idx, (call, result) in enumerate(zip(call_nomination.calls, call_results, strict=True))
                        if not result.ok and call.tool not in DRAFT_MUTATION_TOOLS
                    ]
                    if (
                        failed_read_indices
                        and monotonic() < deadline - tool_timeout
                        and not (stop_check and stop_check())
                    ):
                        retry_deadline = min(deadline, monotonic() + tool_timeout)
                        retried = await asyncio.gather(
                            *[
                                self._execute_call(
                                    call_nomination.calls[idx],
                                    base_context,
                                    retry_deadline,
                                    allow_write=draft_tools_active,
                                    conversation_id=conversation_id,
                                    structurer=structurer,
                                    quality_gate=quality_gate,
                                    follow_up=follow_up,
                                    mentioned_customer_public_id=mentioned_customer_public_id,
                                    raw_question=question,
                                )
                                for idx in failed_read_indices
                            ]
                        )
                        for idx, retried_item in zip(failed_read_indices, retried, strict=True):
                            call_results[idx] = retried_item
                    if stop_check is not None and stop_check():
                        stopped = True
                    step_record.calls = _trace_calls(first_pass, call_results)
                    step_record.tool_ms = _elapsed_ms(tool_started)
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    step_record.status = "COMPLETED" if any(item.ok for item in call_results) else "FAILED"
                    if step_record.status == "FAILED":
                        # A step whose every call failed says so itself; the calls below it keep their own codes.
                        step_record.description = _failed_step_description(call_nomination.calls, call_results)
                    step_obs: list[dict[str, object]] = []
                    for call, item in zip(call_nomination.calls, call_results, strict=True):
                        obs = item.observation()
                        observations.append(obs)
                        step_obs.append(obs)
                        if call.tool in DRAFT_MUTATION_TOOLS:
                            draft_mutations_used += 1
                        if item.ok:
                            if call.tool in DRAFT_TOOL_NAMES:
                                if call.tool in DRAFT_MUTATION_TOOLS and item.draft_task_public_id:
                                    last_draft_task_public_id = item.draft_task_public_id
                                    last_draft_discarded = item.draft_discarded
                            else:
                                results.append(item.result)
                            if (
                                call.tool == "aggregate"
                                and call.query.threshold is not None
                                and isinstance(item.result, MeasureResult)
                                and item.result.resolved_threshold is not None
                            ):
                                last_threshold = (call, call.query.threshold.field)
                            if call.tool in {"aggregate", "query_records"}:
                                last_query_frame = {
                                    "kind": call.tool,
                                    "resource": call.query.resource,
                                    "query": call.query.model_dump(mode="json", exclude_none=True),
                                    "question": question[:500],
                                }
                            if call.tool == "query_chart":
                                last_query_frame = {
                                    "kind": "query_chart",
                                    "resource": call.config.object_key,
                                    "title": call.title,
                                    "config": call.config.model_dump(mode="json", exclude_none=True),
                                    "question": question[:500],
                                }
                        elif call.tool in DRAFT_MUTATION_TOOLS:
                            failed_draft_tools.add(call.tool)
                            if call.tool == "upsert_activity_draft":
                                failed_activity_draft = item
                    step_history.append({"nomination": _nomination_summary(nomination), "observations": step_obs})
                    await emit(step_record)
                    if stopped:
                        cancelled = LoopTraceStep(
                            step=steps_used + 1,
                            title="未完成的查询",
                            status="CANCELLED",
                            description="用户停止；未完成的部分不出结论。",
                        )
                        trace.append(cancelled)
                        await emit(cancelled)
                        break
                    if (
                        step_record.status == "FAILED"
                        and failed_activity_draft is not None
                        and failed_activity_draft.error_code in _TERMINAL_ACTIVITY_DRAFT_FAILURE_CODES
                        and not results
                        and all(call.tool in DRAFT_TOOL_NAMES for call in call_nomination.calls)
                    ):
                        closing_step = LoopTraceStep(
                            step=steps_used + 1,
                            title=_ANSWER_TITLE,
                            status="COMPLETED",
                            elapsed_ms=0,
                            model_ms=0,
                            tool_ms=0,
                        )
                        trace.append(closing_step)
                        await emit(closing_step)
                        return self._activity_draft_failure_result(
                            failed_activity_draft,
                            results=results,
                            process_steps=process_steps,
                            trace=trace,
                            entry_public_id=entry_public_id,
                            query_frame=last_query_frame,
                        )
                    continue
                if action == "today_focus":
                    tool_started = monotonic()
                    focus = await self.today_focus.build(
                        db,
                        team_id=team_id,
                        user_id=user_id,
                        permission_codes=permission_codes,
                        authorization=authorization,
                    )
                    step_record.title = _TODAY_FOCUS_TITLE
                    step_record.status = "COMPLETED"
                    step_record.tool_ms = _elapsed_ms(tool_started)
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    step_record.calls = [today_focus_call(step_record.tool_ms, _today_focus_rows(focus.blocks))]
                    await emit(step_record)
                    return LoopResult(
                        kind="answer",
                        text=focus.text,
                        blocks=focus.blocks,
                        process_steps=process_steps,
                        trace=trace,
                        suggested_actions=[*reanswer_actions(entry_public_id), *focus.actions],
                        loop_actions={"read_only": True, "today_focus": True},
                        links=focus.links,
                        read_only=True,
                    )
                if action == "answer":
                    answer_nomination = cast("LoopAnswer", nomination)
                    if (
                        draft_tools_active
                        and last_draft_task_public_id is None
                        and not last_draft_discarded
                        and draft_claim_repairs == 0
                        and steps_used + 1 < max_steps
                        and _PHANTOM_DRAFT_CLAIM_RE.search(answer_nomination.text)
                    ):
                        draft_claim_repairs += 1
                        steps_used += 1
                        step_record.title = _ANSWER_TITLE
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = "回答声称已起草或让用户确认卡片，但尚未调用草稿工具，已打回补调。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        draft_feedback: dict[str, object] = {
                            "answer": "rejected",
                            "ok": False,
                            "reason": "unexecuted_draft_claim",
                            "instruction": (
                                "你声称已起草/准备好草稿或让用户在卡片上确认，但本轮尚未调用草稿工具"
                                "（upsert_activity_draft 或 upsert_entity_draft）。确认卡片只有在调用草稿工具后"
                                "才会出现；请立即通过 call_tools 调用对应草稿工具，待工具返回后再给出最终回答；"
                                "如果不需要创建草稿，请删除关于草稿和卡片确认的说法。"
                            ),
                        }
                        observations.append(draft_feedback)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [draft_feedback]}
                        )
                        await emit(step_record)
                        continue
                    ungrounded = _ungrounded_conclusions(answer_nomination.text, results)
                    if ungrounded and answer_repairs == 0:
                        # The same fact the release judge checks, caught while the turn is still open (ADR 0013 §7):
                        # the step is recorded as rejected and counted against step budget; the model rewrites once.
                        answer_repairs += 1
                        steps_used += 1
                        step_record.title = _ANSWER_TITLE
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = f"{len(ungrounded)} 句结论没有点名记录，这次回答已打回重写。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        repair_feedback: dict[str, object] = {
                            "answer": "rejected",
                            "ok": False,
                            "reason": "ungrounded_sentences",
                            "sentences": ungrounded[:5],
                            "record_names": _record_names(results, limit=50),
                            "instruction": (
                                "把上面列出的每一句都改成包含 record_names 里原话名称的句子"
                                "（不要用「纪要中」「该客户」「它」代替）；"
                                "只是说明、建议或没查到的句子，以「需要说明」开头或删掉。"
                            ),
                        }
                        observations.append(repair_feedback)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [repair_feedback]}
                        )
                        await emit(step_record)
                        continue
                    invalid_numbers = _find_ungrounded_numbers(answer_nomination.text, results, question=question)
                    if invalid_numbers and number_repairs == 0 and steps_used + 1 < max_steps:
                        number_repairs += 1
                        steps_used += 1
                        step_record.title = _ANSWER_TITLE
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = (
                            f"回答中有 {len(invalid_numbers)} 处数字无法与查询结果核对，已打回重写。"
                        )
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        number_feedback: dict[str, object] = {
                            "answer": "rejected",
                            "ok": False,
                            "reason": "ungrounded_numbers",
                            "invalid_numbers": invalid_numbers[:5],
                            "instruction": (
                                "回答正文只写定性结论或工具结果中已出现的精确数字；"
                                "请删去或修正 invalid_numbers 中无法在工具结果里核对的数字后再回答。"
                            ),
                        }
                        observations.append(number_feedback)
                        step_history.append(
                            {"nomination": _nomination_summary(nomination), "observations": [number_feedback]}
                        )
                        await emit(step_record)
                        continue
                    step_record.title = _ANSWER_TITLE
                    step_record.status = "COMPLETED"
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    await emit(step_record)
                    return self._answer(
                        answer_nomination,
                        results=results,
                        entry_public_id=entry_public_id,
                        last_threshold=last_threshold,
                        process_steps=process_steps,
                        trace=trace,
                        question=question,
                        query_frame=last_query_frame,
                        draft_task_public_id=last_draft_task_public_id,
                        draft_discarded=last_draft_discarded,
                        failed_activity_draft=failed_activity_draft,
                    )
                if action == "ask":
                    ask = cast("AskNomination", nomination).ask
                    if ask.kind == "threshold":
                        step_record.title = THRESHOLD_TITLE
                        result = await self._threshold_ask(
                            db,
                            team_id=team_id,
                            user_id=user_id,
                            conversation_id=conversation_id,
                            ask=ask,
                            base_context=base_context,
                            deadline=deadline,
                            max_parallel=max_parallel,
                            process_steps=process_steps,
                            trace=trace,
                            emit=emit,
                            step_record=step_record,
                            step_started=step_started,
                            entry_public_id=entry_public_id,
                            permission_codes=permission_codes,
                            observations=observations,
                            step_history=step_history,
                            nomination=nomination,
                        )
                        if result is None:
                            # Rejected like any other bad step (ADR 0011 §2): it counts, and the model gets
                            # another nomination to answer.
                            steps_used += 1
                            continue
                        return result
                    return await self._registered_ambiguity(
                        db,
                        team_id=team_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        ask=ask,
                        process_steps=process_steps,
                        trace=trace,
                        emit=emit,
                        step_record=step_record,
                        step_started=step_started,
                        entry_public_id=entry_public_id,
                        permission_codes=permission_codes,
                    )
                if action == "cannot_answer":
                    cannot = cast("CannotAnswer", nomination)
                    step_record.title = _CANNOT_ANSWER_TITLE if steps_used else _UNDERSTAND_TITLE
                    step_record.status = "COMPLETED"
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    await emit(step_record)
                    return self._cannot_answer(
                        cannot,
                        results=results,
                        process_steps=process_steps,
                        trace=trace,
                        permission_codes=permission_codes,
                        entry_public_id=entry_public_id,
                        observations=observations,
                        query_frame=last_query_frame,
                    )
                break

            if stopped:
                return self._closing(
                    kind="stopped",
                    text="已查到的结果保留，未完成部分未出结论。",
                    results=results,
                    process_steps=process_steps,
                    trace=trace,
                    entry_public_id=entry_public_id,
                    permission_codes=permission_codes,
                    query_frame=last_query_frame,
                )
            if model_failure is not None:
                presentation = loop_failure_presentation(root_failure_code(model_failure))
                return self._closing(
                    kind="error",
                    text=presentation.message,
                    results=results,
                    process_steps=process_steps,
                    trace=trace,
                    entry_public_id=entry_public_id,
                    permission_codes=permission_codes,
                    model_failure=model_failure,
                    query_frame=last_query_frame,
                )
            return self._closing(
                kind="budget_exhausted",
                    text="步骤较多已达到上限，已查到的结果保留，可以缩小范围再问。",
                results=results,
                process_steps=process_steps,
                trace=trace,
                entry_public_id=entry_public_id,
                permission_codes=permission_codes,
                query_frame=last_query_frame,
            )

        try:
            return await turn()
        except Exception:
            # An unexpected fault still ends the turn: the steps done so far stay on record and the owner is
            # told plainly, instead of getting the write flow's failure copy on a read-only question.
            logger.exception("query loop crashed: entry=%s step=%s", entry_public_id, steps_used + 1)
            # The fault belongs to the step that was in flight: still running, or a settled closing step that
            # does not count towards the budget. Either way that one record is settled as failed, so a turn
            # never holds two records for one step or a step left running.
            last = trace[-1] if trace else None
            if last is not None and (last.status == "RUNNING" or last.step == steps_used + 1):
                crashed, same_step = last, True
            else:
                crashed, same_step = LoopTraceStep(step=steps_used + 1, title=_CRASHED_STEP_TITLE), False
            if crashed.title == _NOMINATING_TITLE or not same_step:
                crashed.title = _CRASHED_STEP_TITLE
            crashed.status = "FAILED"
            crashed.description = _CRASHED_STEP_DESCRIPTION
            if not same_step:
                trace.append(crashed)
            with contextlib.suppress(Exception):
                await emit(crashed)
            return self._closing(
                kind="error",
                text=_CRASHED_TEXT,
                results=results,
                process_steps=process_steps,
                trace=trace,
                entry_public_id=entry_public_id,
                permission_codes=permission_codes,
                model_failure="INTERNAL_ERROR",
            )

    async def _nominate(
        self,
        db: Session,
        *,
        team_id: int,
        static_prompt: str,
        step_history: list[dict[str, object]],
        model_config: tuple[str, str, str, OutputMode, bool] | None,
        timeout_seconds: float,
        step_record: LoopTraceStep,
    ) -> tuple[LoopNomination | None, str | None, tuple[str, str, str, OutputMode, bool] | None]:
        """One nomination call, recorded on the step it nominates; caches credentials across steps in the turn."""

        started = monotonic()
        model = model_config[2] if model_config is not None else ""
        try:
            # A team without a usable model configuration fails right here; that is the nomination's own
            # typed failure, not a fault of the loop.
            if model_config is None:
                host, key, model = team_model_credentials(db, team_id)
                output_mode = team_output_mode(db, team_id)
                disable_thinking = team_disable_thinking(db, team_id)
                model_config = (host, key, model, output_mode, disable_thinking)
            else:
                host, key, model, output_mode, disable_thinking = model_config
            extra_messages = build_step_messages(step_history) or None
            root = await self.transport.ainvoke_structured(
                api_host=host,
                api_key=key,
                model=model,
                temperature=0.1,
                system_prompt=SYSTEM_PROMPT,
                user_prompt=static_prompt,
                extra_messages=extra_messages,
                response_model=LoopNominationRoot,
                error_prefix="问答循环提名",
                timeout_seconds=timeout_seconds,
                output_mode=output_mode,
                disable_thinking=disable_thinking,
                stage="judge",
            )
        except AssistantLLMError as exc:
            step_record.model_calls.append(
                LoopTraceModelCall(
                    stage="judge",
                    model=model,
                    duration_ms=_elapsed_ms(started),
                    result="error",
                    code=exc.code.value,
                )
            )
            return None, exc.code.value, model_config
        step_record.model_calls.append(
            LoopTraceModelCall(stage="judge", model=model, duration_ms=_elapsed_ms(started), result="success")
        )
        return nomination_from_flat(root.root), None, model_config

    async def _execute_call(
        self,
        call: LoopToolCall,
        context: AgentToolContext,
        deadline_at: float,
        *,
        allow_write: bool = False,
        conversation_id: int | None = None,
        structurer: Any = None,
        quality_gate: Any = None,
        follow_up: Any = None,
        mentioned_customer_public_id: str | None = None,
        raw_question: str | None = None,
    ) -> LoopToolResult:
        return await LoopToolExecutor(self.data_tools).execute(
            call,
            context,
            deadline_at=deadline_at,
            allow_write=allow_write,
            conversation_id=conversation_id,
            structurer=structurer,
            quality_gate=quality_gate,
            follow_up=follow_up,
            mentioned_customer_public_id=mentioned_customer_public_id,
            raw_question=raw_question,
        )
    async def _threshold_ask(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: int,
        ask: ThresholdAsk,
        base_context: AgentToolContext,
        deadline: float,
        max_parallel: int,
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        emit: Callable[[LoopTraceStep], Awaitable[None]],
        step_record: LoopTraceStep,
        step_started: float,
        entry_public_id: str,
        permission_codes: frozenset[str],
        observations: list[dict[str, object]],
        step_history: list[dict[str, object]],
        nomination: LoopNomination,
    ) -> LoopResult | None:
        from app.services.agent.data.contracts import ThresholdCandidatesQuery

        # Build the typed call through the discriminated union member.
        from app.services.assistant.loop.contracts import SuggestThresholdsCall

        candidates_call = SuggestThresholdsCall(
            tool="suggest_thresholds",
            query=ThresholdCandidatesQuery(resource=ask.query.resource, field=ask.threshold_field),
        )
        result = await LoopToolExecutor(self.data_tools).execute(
            candidates_call, base_context, deadline_at=min(deadline, monotonic() + 5)
        )
        candidates = result.result if isinstance(result.result, ThresholdCandidatesResult) else None
        step_record.calls = [trace_call(result, call_index=0)]
        step_record.tool_ms = result.elapsed_ms
        step_record.elapsed_ms = _elapsed_ms(step_started)
        # A card is offered only for candidates the chosen threshold can actually be applied to: the template
        # must pass the query contract and compute. Dry-run probes execute in parallel bounded by max_parallel.
        proposed = candidates.candidates if candidates is not None else []
        semaphore = asyncio.Semaphore(max(1, max_parallel))

        async def _probe(item: ThresholdCandidate) -> tuple[ThresholdCandidate, str | None]:
            why = _threshold_rejection(ask.query, item.threshold)
            if why is not None:
                return item, why
            async with semaphore:
                probe = await self._execute_call(
                    AggregateCall(tool="aggregate", query=ask.query.model_copy(update={"threshold": item.threshold})),
                    base_context,
                    deadline_at=min(deadline, monotonic() + _THRESHOLD_PROBE_SECONDS),
                )
            return item, (None if probe.ok else (probe.error_message or probe.error_code))

        probed = await asyncio.gather(*[_probe(item) for item in proposed])
        usable = [item for item, why in probed if why is None]
        rejections = [why for _, why in probed]
        if not result.ok or candidates is None or len(usable) < 2:
            unusable = result.ok and candidates is not None
            if unusable:
                # Candidates exist but none fits this template. That is a bad nomination, not a dead end for the
                # user: the step is rejected and counted, and the model gets another nomination (ADR 0011 §2).
                step_record.status = "FAILED"
                step_record.rejected = True
                step_record.description = "金额门槛不适用于当前统计，已重新整理回答。"
                await emit(step_record)
                feedback: dict[str, object] = {
                    "tool": "suggest_thresholds",
                    "ok": False,
                    "elapsed_ms": result.elapsed_ms,
                    "hits": 0,
                    "clipped": False,
                    "error_code": "THRESHOLD_NOT_APPLICABLE",
                    # The model gets the contract's own reason, so it can repair the template instead of guessing.
                    "error_message": (
                        f"这个门槛模板算不出来：{next((why for why in rejections if why), '未知原因')}。"
                        "按这个原因修正模板后可以重新提名一次 threshold；门槛本来就不适用时直接回答，"
                        "或用 cannot_answer 给出至少两个可执行的替代问法。"
                    ),
                }
                observations.append(feedback)
                step_history.append({"nomination": _nomination_summary(nomination), "observations": [feedback]})
                return None
            # Generation itself failed: the user is told how to go on and may re-answer.
            step_record.status = "FAILED"
            step_record.description = "无法生成金额门槛选项，未执行计算。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text="请直接告诉我具体金额门槛，比如「50 万以上」。",
                blocks=[
                    compose_notice(
                        "请直接告诉我具体金额门槛，比如「50 万以上」。",
                        title="未能确认门槛",
                        tone="warning",
                    )
                ],
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[*_alternative_actions([], permission_codes), *reanswer_actions(entry_public_id)],
                read_only=True,
            )
        record = IssuedLoopClarification(
            submit_action_id=f"loopclar_{uuid4().hex[:16]}",
            prompt=ask.prompt or "这个门槛是多少？",
            query_template=ask.query,
            threshold_field=ask.threshold_field,
            options=usable,
            expires_at=(datetime.now(UTC) + timedelta(seconds=_TTL_SECONDS)).isoformat(),
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
        )
        offered = "候选：" + "、".join(item.label for item in usable)
        step_record.description = offered
        if len(step_record.calls[0].conditions) < _CONDITION_LIMIT:
            step_record.calls[0].conditions.append(offered[:120])
        step_record.status = "COMPLETED"
        await emit(step_record)
        return LoopResult(
            kind="ask",
            text=record.prompt,
            blocks=[
                compose_threshold_clarification(
                    prompt=record.prompt,
                    candidates=record.options,
                    submit_action_id=record.submit_action_id,
                )
            ],
            process_steps=process_steps,
            trace=trace,
            clarification=record.model_dump(mode="json"),
            read_only=True,
        )

    async def _registered_ambiguity(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: int,
        ask: RegisteredAmbiguityAsk,
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        emit: Callable[[LoopTraceStep], Awaitable[None]],
        step_record: LoopTraceStep,
        step_started: float,
        entry_public_id: str,
        permission_codes: frozenset[str],
    ) -> LoopResult:
        entry = _resolve_registered_ambiguity(ask)
        step_record.title = _CALIBER_TITLE
        step_record.elapsed_ms = _elapsed_ms(step_started)
        if entry is None:
            step_record.status = "FAILED"
            step_record.description = "这个说法暂时无法统计。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text="可以换个常用指标或条件再查。",
                blocks=[
                    compose_notice(
                        "可以换个常用指标或条件再查。",
                        title="暂无该统计口径",
                        tone="info",
                    )
                ],
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[*_alternative_actions([], permission_codes), *reanswer_actions(entry_public_id)],
                read_only=True,
            )
        if not entry.candidates:
            # Registered concept without an executable metric (e.g., 「健康度」): surface follow_ups.
            period_prefix = describe_period(ask.period) if ask.period is not None else ""
            follow_up_labels = [
                f"看看{period_prefix if fu.time_field else ''}{fu.label}" for fu in entry.follow_ups[:3]
            ]
            follow_up_actions = _alternative_actions(follow_up_labels, permission_codes)
            detail = f"CRM 里暂无「{entry.term}」指标"
            text = "可以改查下面这些常用指标。"
            step_record.status = "COMPLETED"
            step_record.description = f"{detail}，已提供替代指标。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text=f"{detail}，{text}",
                blocks=[
                    compose_notice(
                        text,
                        title=f"暂无「{entry.term}」指标",
                        tone="warning",
                        actions=follow_up_actions,
                    )
                ],
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[*follow_up_actions, *reanswer_actions(entry_public_id)],
                loop_actions={"uncovered_question": True},
                outcome_reason="not_in_crm",
                outcome_detail=detail,
                read_only=True,
            )
        today = business_today()
        options = [
            BIClarificationOption(
                value=candidate.value,
                label=candidate.label,
                description=candidate.definition,
                locked_definition=candidate.locked_definition,
                query_spec=candidate.to_spec(
                    DATA_SEMANTIC_REGISTRY,
                    period=ask.period,
                    today=today,
                    scope="accessible",
                    group_by=tuple(ask.group_by),
                ),
            )
            for candidate in entry.candidates
        ]
        plan = BIClarificationPlan(
            ambiguity_key=entry.key,
            prompt=entry.prompt or f"「{entry.term}」有几种口径，请选择",
            options=options,
        )
        orchestration = BIAnalyticsOrchestrator()._build_clarification(
            plan,
            previous_context=None,
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
        )
        interaction = orchestration.interaction_block
        record = orchestration.issued_clarification
        if interaction is None or record is None:
            step_record.status = "FAILED"
            step_record.description = "口径选项暂时无法展示。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text="请稍后再试。",
                blocks=[compose_notice("请稍后再试。", title="暂时无法查询", tone="warning")],
                trace=trace,
                suggested_actions=[*_alternative_actions([], permission_codes), *reanswer_actions(entry_public_id)],
                read_only=True,
            )
        # The card is the wait itself: the step is recorded and shown as waiting, never as a completed lookup.
        step_record.status = "WAITING"
        await emit(step_record)
        return LoopResult(
            kind="ask",
            text=interaction.prompt,
            blocks=[interaction],
            process_steps=process_steps,
            trace=trace,
            loop_actions={"bi_clarification": record.model_dump(mode="json")},
            read_only=True,
        )

    def _answer(
        self,
        nomination: LoopAnswer,
        *,
        results: list[Any],
        entry_public_id: str,
        last_threshold: tuple[AggregateCall, str] | None,
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        question: str,
        query_frame: dict[str, Any] | None = None,
        draft_task_public_id: str | None = None,
        draft_discarded: bool = False,
        failed_activity_draft: LoopToolResult | None = None,
    ) -> LoopResult:
        text = re.sub(r"\s{2,}", " ", _INTERNAL_ID_RE.sub("", nomination.text.strip())).strip()
        blocks = _compose_results(results)
        invalid = _ungrounded_numbers(text, results, question=question)
        if invalid:
            text = NUMBER_FALLBACK_TEXT
            blocks.insert(
                0,
                compose_notice(
                    NUMBER_FALLBACK_TEXT,
                    title=NUMBER_WARNING_TITLE,
                    tone="warning",
                    block_id="b_number_warning",
                ),
            )
        else:
            mentions = _collect_mentions(text, results)
            blocks.insert(0, compose_text_block(text, mentions=mentions))
        failed_draft_loop_actions: dict[str, object] = {}
        if (
            failed_activity_draft is not None
            and draft_task_public_id is None
            and failed_activity_draft.error_code in _TERMINAL_ACTIVITY_DRAFT_FAILURE_CODES
        ):
            failure_block, _, _, failed_draft_loop_actions = _activity_draft_failure_spec(
                failed_activity_draft, block_id="b_draft_error_1"
            )
            blocks.insert(1, failure_block)
        is_read_only = draft_task_public_id is None
        loop_actions: dict[str, object] = {"read_only": is_read_only}
        if failed_draft_loop_actions.get("draft_failure_retryable") is True:
            loop_actions["draft_failure_retryable"] = True
        outcome_reason: str | None = None
        outcome_detail = ""
        uncovered = [item.strip() for item in nomination.uncovered_items if item.strip()]
        if uncovered:
            names = "、".join(f"「{item}」" for item in uncovered)
            blocks.insert(
                1,
                compose_notice(
                    f"CRM 里暂无 {names} 对应的数据。",
                    title=f"另有 {len(uncovered)} 项暂无法统计",
                    tone="warning",
                    block_id="b_partial_coverage",
                ),
            )
            loop_actions["uncovered_question"] = True
            loop_actions["uncovered_items"] = uncovered
            outcome_reason = "not_in_crm"
            outcome_detail = "、".join(uncovered)
        suggestions = _answer_suggestions(nomination.suggestions)
        actions: list[AgentUIAction] = [
            AskQuestionAction(
                type="ask_question", action_id=f"ask_{uuid4().hex[:12]}", label=item.label, write=item.write
            )
            for item in suggestions
        ]
        # The quick questions come first; the re-answer actions keep their place after them.
        actions.extend(reanswer_actions(entry_public_id))
        if last_threshold is not None:
            call, field = last_threshold
            action_id = f"metric_req_{uuid4().hex[:16]}"
            actions.append(
                RequestMetricRegistrationAction(
                    type="request_metric_registration",
                    action_id=action_id,
                    label="把这个口径登记成常用指标",
                )
            )
            loop_actions["metric_request"] = {
                "action_id": action_id,
                "query": call.query.model_dump(mode="json"),
                "threshold_field": field,
            }
        return LoopResult(
            kind="answer",
            text=text,
            blocks=blocks[:28],
            process_steps=process_steps,
            trace=trace,
            suggested_actions=actions,
            suggestions=suggestions,
            loop_actions=loop_actions,
            links=_links_from_results(results),
            read_only=is_read_only,
            outcome_reason=outcome_reason,
            outcome_detail=outcome_detail,
            query_frame=query_frame,
            draft_task_public_id=draft_task_public_id,
            draft_discarded=draft_discarded,
        )
    def _cannot_answer(
        self,
        nomination: CannotAnswer,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        permission_codes: frozenset[str],
        entry_public_id: str,
        observations: list[dict[str, object]] | None = None,
        query_frame: dict[str, Any] | None = None,
    ) -> LoopResult:
        alternatives = _alternative_actions(nomination.alternatives, permission_codes)
        # A permission refusal the server itself gave this turn is the authority; a paraphrase only fills in.
        detail = nomination.missing
        if nomination.reason == "permission_denied":
            detail = _last_refusal(observations or [], "PERMISSION_DENIED") or nomination.missing
        blocks: list[AgentUIBlock]
        page = _page_target(nomination.page)
        if page is not None:
            # Only the page and what cannot be done here (ADR 0011 §1): never a list of what else the assistant can do.
            target, link = page
            body = _clean_detail(target.message) or "请前往对应页面操作。"
            blocks = [compose_notice(body, title="请到对应页面操作", tone="warning", actions=alternatives)]
            return LoopResult(
                kind="cannot_answer",
                text=body,
                blocks=blocks,
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[*alternatives, *reanswer_actions(entry_public_id)],
                links=[{"page": link.page, "label": link.label}],
                loop_actions={"read_only": True},
                outcome_reason=nomination.reason,
                outcome_detail=nomination.missing,
                page_target=target.key,
                query_frame=query_frame,
                read_only=True,
            )
        clean_detail = _clean_detail(detail)
        if nomination.reason == "out_of_scope":
            body = "我可以帮你查客户、商机、合同、回款，或记录跟进。"
            text = f"这个问题不在 CRM 范围内。{body}"
            blocks = [compose_notice(body, title="不在 CRM 范围", tone="info")]
        elif nomination.reason == "not_in_crm":
            body = clean_detail or "系统里没有对应的字段或记录。"
            text = f"CRM 里没有这项数据：{body}"
            blocks = [compose_notice(body, title="CRM 里没有这项数据", tone="warning", actions=alternatives)]
        elif nomination.reason == "unsupported_combination":
            body = clean_detail or "当前条件无法合并统计，可以拆开分别查询。"
            text = f"无法合并统计：{body}"
            blocks = [compose_notice(body, title="无法合并统计", tone="warning", actions=alternatives)]
        elif nomination.reason == "permission_denied":
            from app.services.assistant.write_catalogue import denied_write_capabilities

            denied_reasons = {item["reason"] for item in denied_write_capabilities(permission_codes)}
            is_write_denial = detail in denied_reasons or any(
                word in detail for word in ("新建", "创建", "写入", "操作权限")
            )
            if is_write_denial and clean_detail:
                title = "没有操作权限"
                body = clean_detail
            else:
                title = "没有查看权限"
                body = clean_detail or "当前账号没有这项数据的查看权限。"
            text = body
            blocks = [
                compose_error(
                    code="PERMISSION_DENIED", title=title, message=body, retryable=False, actions=alternatives
                )
            ]
        else:
            body = "当前筛选和时间范围内没有匹配的记录。"
            text = f"没查到数据。{body}"
            blocks = [compose_notice(body, title=EMPTY_RESULT_TITLE, tone="info")]
        return LoopResult(
            kind="cannot_answer",
            text=text,
            blocks=blocks,
            process_steps=process_steps,
            trace=trace,
            # Every read-only outcome can be re-answered (CRM-295 Q1-A); the way out stays ahead of it.
            suggested_actions=[*alternatives, *reanswer_actions(entry_public_id)],
            loop_actions={"uncovered_question": nomination.reason in UNCOVERED_REASONS},
            outcome_reason=nomination.reason,
            outcome_detail=detail,
            query_frame=query_frame,
            read_only=True,
        )

    def _closing(
        self,
        *,
        kind: Literal["stopped", "budget_exhausted", "error"],
        text: str,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        entry_public_id: str,
        permission_codes: frozenset[str],
        model_failure: str | None = None,
        query_frame: dict[str, Any] | None = None,
    ) -> LoopResult:
        blocks = _compose_results(results)
        if kind == "error" and is_config_failure_code(model_failure):
            failure = root_failure_code(model_failure)
            presentation = root_failure_presentation(failure)
            blocks.insert(
                0,
                compose_error(
                    code=failure.value,
                    title=presentation.title,
                    message=presentation.message,
                    retryable=False,
                ),
            )
            return LoopResult(
                kind=kind,
                text=presentation.message,
                blocks=blocks[:28],
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[],
                loop_actions={"read_only": True, "model_failure": failure.value, "retryable": False},
                query_frame=query_frame,
                read_only=True,
            )
        if kind == "error" and model_failure is not None:
            title = loop_failure_presentation(root_failure_code(model_failure)).title
        else:
            title = {
                "stopped": "已停止",
                "budget_exhausted": "查询未完成",
                "error": "未能完成查询",
            }[kind]
        if blocks:
            blocks.insert(0, compose_notice(text, title=title, tone="warning"))
        else:
            blocks = [compose_notice(text, title=title, tone="warning")]
        loop_actions: dict[str, object] = {"read_only": True}
        if model_failure is not None:
            loop_actions["model_failure"] = model_failure
        return LoopResult(
            kind=kind,
            text=text,
            blocks=blocks[:28],
            process_steps=process_steps,
            trace=trace,
            suggested_actions=reanswer_actions(entry_public_id),
            loop_actions=loop_actions,
            query_frame=query_frame,
            read_only=True,
        )
    def _activity_draft_failure_result(
        self,
        failure_item: LoopToolResult,
        *,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        entry_public_id: str,
        query_frame: dict[str, Any] | None = None,
    ) -> LoopResult:
        blocks = _compose_results(results)
        block, plain_text, allow_reanswer, loop_actions = _activity_draft_failure_spec(failure_item)
        blocks.insert(0, block)
        return LoopResult(
            kind="error",
            text=plain_text,
            blocks=blocks[:28],
            process_steps=process_steps,
            trace=trace,
            suggested_actions=reanswer_actions(entry_public_id) if allow_reanswer else [],
            loop_actions=loop_actions,
            query_frame=query_frame,
            read_only=True,
        )


_TERMINAL_ACTIVITY_DRAFT_FAILURE_CODES: frozenset[str] = frozenset(
    {
        "MODEL_OUTPUT_INVALID",
        "UPSTREAM_TIMEOUT",
        "UPSTREAM_UNAVAILABLE",
        "STRUCTURING_UNAVAILABLE",
        "QUALITY_GATE_UNAVAILABLE",
        "CUSTOMER_LOCATOR_UNAVAILABLE",
        "CONFIGURATION_ERROR",
        "AUTHENTICATION_ERROR",
        "REQUEST_PROTOCOL_ERROR",
        "PERMISSION_DENIED",
        "INTERNAL_ERROR",
    }
)


def _customer_activities_open_page_action(customer_public_id: str | None) -> OpenPageAction:
    action_id = (
        f"open_page:customer_activities:{customer_public_id}"
        if customer_public_id
        else "open_page:customer_activities"
    )
    return OpenPageAction(
        type="open_page",
        action_id=action_id,
        label="前往客户动态",
        page="customer_activities",
        customer_public_id=customer_public_id,
    )


def _failed_step_description(calls: list[LoopToolCall], results: list[LoopToolResult]) -> str:
    activity_failure = next(
        (
            item
            for call, item in zip(calls, results, strict=True)
            if call.tool == "upsert_activity_draft" and not item.ok
        ),
        None,
    )
    if activity_failure is not None:
        code = activity_failure.error_code or ""
        if code == "MODEL_OUTPUT_INVALID":
            return "草稿整理未通过校验，已停止本次整理，未写入系统。"
        if code == "UPSTREAM_TIMEOUT":
            return "跟进整理超时，已停止本次整理，未写入系统。"
        if code in {
            "UPSTREAM_UNAVAILABLE",
            "STRUCTURING_UNAVAILABLE",
            "QUALITY_GATE_UNAVAILABLE",
            "CUSTOMER_LOCATOR_UNAVAILABLE",
        }:
            return "模型服务暂不可达，已停止本次整理，未写入系统。"
        if is_config_failure_code(code):
            return "模型配置或鉴权异常，已停止本次整理，未写入系统。"
        if code == "PERMISSION_DENIED":
            return "缺少客户活动记录权限，已停止本次整理，未写入系统。"
        if activity_failure.error_message:
            return activity_failure.error_message
        return "草稿整理失败，已停止本次整理，未写入系统。"
    draft_failure = next(
        (item for call, item in zip(calls, results, strict=True) if call.tool in DRAFT_TOOL_NAMES and not item.ok),
        None,
    )
    if draft_failure is not None:
        return draft_failure.error_message or "草稿操作未完成，未写入系统。"
    return "这一步查询失败，请稍后重试。"


def _activity_draft_failure_spec(
    item: LoopToolResult,
    *,
    block_id: str | None = None,
) -> tuple[AgentUIBlock, str, bool, dict[str, object]]:
    code = item.error_code or "INTERNAL_ERROR"
    customer_pid = item.draft_customer_public_id
    target_phrase = "该客户的「客户动态」" if customer_pid else "「客户动态」"
    open_activities: list[AgentUIAction] = [_customer_activities_open_page_action(customer_pid)]

    if is_config_failure_code(code):
        failure = root_failure_code(code)
        presentation = root_failure_presentation(failure)
        return (
            compose_error(
                code=failure.value,
                title=presentation.title,
                message=presentation.message,
                block_id=block_id or "b_error_1",
                retryable=False,
            ),
            presentation.message,
            False,
            {"read_only": True, "model_failure": failure.value, "retryable": False},
        )
    if code == "PERMISSION_DENIED":
        detail = (item.error_message or "你没有记录客户活动的权限；本次未写入系统。").strip()
        if "管理员" not in detail:
            detail = f"{detail.rstrip('。')}，请联系团队管理员开通对应权限。"
        return (
            compose_error(
                code="PERMISSION_DENIED",
                title="缺少客户活动记录权限（未写入系统）",
                message=detail,
                block_id=block_id or "b_error_1",
                retryable=False,
            ),
            detail,
            False,
            {"read_only": True, "retryable": False},
        )
    if code == "MODEL_OUTPUT_INVALID":
        message = (
            f"整理这次沟通内容时，模型返回的内容未通过格式校验，本次没有写入系统。"
            f"原始沟通内容已保留，你可以重新发送一次，或直接前往{target_phrase}手动记录。"
        )
        return (
            compose_error(
                code="MODEL_OUTPUT_INVALID",
                title="跟进草稿未生成成功（未写入系统）",
                message=message,
                block_id=block_id or "b_error_1",
                retryable=True,
                actions=open_activities,
            ),
            message,
            True,
            {"read_only": True, "model_failure": "MODEL_OUTPUT_INVALID", "draft_failure_retryable": True},
        )
    if code == "UPSTREAM_TIMEOUT":
        text = (
            f"整理跟进耗时过长已中止，本次没有写入系统，原始内容已保留。"
            f"你可以稍后点「重新回答」再试一次，或前往{target_phrase}手动记录。"
        )
        return (
            compose_notice(
                text,
                title="跟进整理超时（未写入系统）",
                tone="warning",
                block_id=block_id or "b_notice_1",
                actions=open_activities,
            ),
            text,
            True,
            {"read_only": True, "model_failure": "UPSTREAM_TIMEOUT", "draft_failure_retryable": True},
        )
    if code in {
        "UPSTREAM_UNAVAILABLE",
        "STRUCTURING_UNAVAILABLE",
        "QUALITY_GATE_UNAVAILABLE",
        "CUSTOMER_LOCATOR_UNAVAILABLE",
    }:
        text = (
            f"模型服务暂时不可达，本次没有写入系统，原始内容已保留。"
            f"你可以稍后点「重新回答」再试一次，或前往{target_phrase}手动记录。"
        )
        return (
            compose_notice(
                text,
                title="模型服务暂不可达（未写入系统）",
                tone="warning",
                block_id=block_id or "b_notice_1",
                actions=open_activities,
            ),
            text,
            True,
            {"read_only": True, "model_failure": code, "draft_failure_retryable": True},
        )
    message = (
        f"整理跟进时遇到异常，本次没有写入系统，原始内容已保留。"
        f"你可以稍后点「重新回答」再试一次，或前往{target_phrase}手动记录。"
    )
    return (
        compose_error(
            code="INTERNAL_ERROR",
            title="跟进草稿未生成成功（未写入系统）",
            message=message,
            block_id=block_id or "b_error_1",
            retryable=True,
            actions=open_activities,
        ),
        message,
        True,
        {"read_only": True, "model_failure": "INTERNAL_ERROR", "draft_failure_retryable": True},
    )


def _calls_title(calls: list[LoopToolCall]) -> str:
    if len(calls) == 1:
        call = calls[0]
        if call.tool == "query_records":
            return f"查询{object_label(call.query.resource)}明细"
        if call.tool == "aggregate":
            return f"聚合{object_label(call.query.resource)}"
        if call.tool == "query_chart":
            return f"生成{object_label(call.config.object_key)}图表"
        if call.tool == "get_timeline":
            return "查看时间线"
        if call.tool == "search_content":
            return "搜索跟进内容"
        if call.tool == "get_rules":
            return "查看口径规则"
        if call.tool == "suggest_thresholds":
            return "生成门槛候选"
        if call.tool == "lookup_knowledge":
            return "查团队知识"
        if call.tool == "upsert_entity_draft":
            return "准备资料草稿"
        if call.tool == "upsert_activity_draft":
            return "更新活动草稿"
        if call.tool == "discard_draft":
            return "取消草稿"
        if call.tool == "inspect_draft":
            return "查看草稿"
    return f"并行查询 {len(calls)} 项数据"

def _answer_suggestions(nominated: list[AnswerSuggestion]) -> list[AnswerSuggestion]:
    """The model's follow-up questions after the server's cleanup: blank and repeated labels never reach the UI."""
    kept: list[AnswerSuggestion] = []
    seen: set[str] = set()
    for item in nominated:
        label = item.label.strip()
        if not label or label in seen:
            continue
        seen.add(label)
        kept.append(AnswerSuggestion(label=label, write=item.write))
    return kept


def _trace_calls(first_pass: list[LoopToolResult], final: list[LoopToolResult]) -> list[LoopTraceToolCall]:
    """Every attempt in nomination order: a retried call keeps its first failure ahead of its last attempt."""

    records: list[LoopTraceToolCall] = []
    for index, (first, last) in enumerate(zip(first_pass, final, strict=True)):
        records.append(trace_call(first, call_index=index, attempt=1))
        if last is not first:
            records.append(trace_call(last, call_index=index, attempt=2))
    return records


def _threshold_rejection(template: AggregateQuery, threshold: ThresholdSpec) -> str | None:
    """Why the registered query contract refuses this threshold on this template; ``None`` when it accepts."""

    try:
        AggregateCall(tool="aggregate", query=template.model_copy(update={"threshold": threshold}))
    except ValidationError as exc:
        return "; ".join(f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}" for item in exc.errors())[:300]
    return None


def _resolve_registered_ambiguity(ask: RegisteredAmbiguityAsk) -> AmbiguityEntry | None:
    """Find the registry entry the nomination meant: by key, else by the registered term the model echoed."""

    entry = AMBIGUITY_REGISTRY.get(ask.ambiguity_key)
    if entry is not None:
        return entry
    for candidate in AMBIGUITY_REGISTRY.values():
        if ask.ambiguity_key.strip() == candidate.term or (ask.phrase or "").strip() == candidate.term:
            return candidate
    return None



def _today_focus_rows(blocks: list[AgentUIBlock]) -> int:
    return sum(len(rows) for rows in (getattr(block, "rows", None) for block in blocks) if isinstance(rows, list))


def _clean_detail(raw: str | None) -> str:
    """Strip leaked internal IDs and normalize trailing punctuation for user-facing notices."""
    text = _INTERNAL_ID_RE.sub("", (raw or "").strip())
    text = re.sub(r"\s{2,}", " ", text).strip(" ：:")
    if not text:
        return ""
    return text.rstrip("。.") + "。"


def _model_failure_description(code: str | None) -> str:
    failure = root_failure_code(code)
    return f"分析失败：{root_failure_presentation(failure).title}"


def _elapsed_ms(started: float) -> int:
    return max(0, round((monotonic() - started) * 1000))


def _compose_results(results: list[Any]) -> list[AgentUIBlock]:
    blocks: list[AgentUIBlock] = []
    for result in results:
        if isinstance(result, MeasureResult):
            blocks.extend(compose_measure_blocks(result, block_id=f"b_measure_{len(blocks) + 1}"))
        elif isinstance(result, DashboardChartToolResult):
            blocks.extend(compose_chart_blocks(result, block_id=f"b_chart_{len(blocks) + 1}"))
        elif isinstance(result, CRMQueryResult):
            blocks.extend(compose_records_blocks(result, block_id=f"b_records_{len(blocks) + 1}"))
        elif isinstance(result, TimelineResult):
            blocks.extend(compose_timeline_blocks(result, block_id=f"b_timeline_{len(blocks) + 1}"))
        elif isinstance(result, ContentSearchResult):
            blocks.extend(compose_content_blocks(result, block_id=f"b_content_{len(blocks) + 1}"))
        elif isinstance(result, ThresholdCandidatesResult):
            text = "；".join(f"{item.label}：{item.description}" for item in result.candidates)
            blocks.append(compose_notice(text, title="门槛候选", tone="info"))
        elif isinstance(result, list) and result and hasattr(result[0], "key"):
            text = "；".join(f"{getattr(item, 'label', '')}：{getattr(item, 'definition', '')}" for item in result)
            blocks.append(compose_notice(text, title="已登记口径", tone="info"))
    return blocks


def _record_refs(results: list[Any]) -> list[EntityRef]:
    refs: list[EntityRef] = []

    def walk(value: Any) -> None:
        if isinstance(value, EntityRef):
            refs.append(value)
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif hasattr(value, "__dict__") and not isinstance(value, (str, bytes, dict)):
            for item in vars(value).values():
                walk(item)

    for result in results:
        walk(result)
    return refs


def _record_names(results: list[Any], *, limit: int | None = None) -> list[str]:
    """All unique record names issued this turn; pass ``limit`` when bounding prompt/UI payloads."""

    names: list[str] = []
    seen: set[str] = set()
    for ref in _record_refs(results):
        name = ref.display_name.strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
            if limit is not None and len(names) >= limit:
                break
    return names


def _ungrounded_conclusions(text: str, results: list[Any]) -> list[str]:
    """Conclusion sentences naming no record from this turn's results; nothing to check against means none."""

    names = _record_names(results)
    if not names:
        return []
    return ungrounded_sentences(text, names)


def _collect_mentions(text: str, results: list[Any]) -> list[tuple[str, EntityRef]]:
    refs = _record_refs(results)
    mentions: list[tuple[str, EntityRef]] = []
    seen: set[tuple[str, str]] = set()
    for ref in refs:
        name = ref.display_name.strip()
        key = (name, ref.public_id)
        if name and key not in seen and name in text:
            seen.add(key)
            mentions.append((name, ref))
        if len(mentions) >= 20:
            break
    return mentions


def _last_refusal(observations: list[dict[str, object]], code: str) -> str | None:
    """The server's own message of the last failed call with this code; the model is told to relay it verbatim."""

    for observation in reversed(observations):
        if observation.get("ok") is False and observation.get("error_code") == code:
            message = observation.get("error_message")
            return str(message) if message else None
    return None


def _page_target(page: str | None) -> tuple[PageTarget, ConversationLink] | None:
    if not page:
        return None
    from app.schemas.assistant_conversation import ConversationLink

    target = PAGE_BY_KEY.get(page)
    if target is None:
        return None
    return target, ConversationLink(page=cast("PageKey", target.page), label=target.label)


def _nomination_summary(nomination: LoopNomination) -> dict[str, object]:
    return cast("dict[str, object]", nomination.model_dump(mode="json", exclude_none=True))



def _answered_item_count(results: list[Any]) -> int:
    if not results:
        return 1
    total = 0
    for result in results:
        if isinstance(result, MeasureResult):
            primary = sum(1 for series in result.series if series.role == "primary")
            total += max(1, primary)
        else:
            total += 1
    return max(1, total)


def _has_quantitative_results(results: list[Any]) -> bool:
    return any(
        isinstance(
            result,
            (
                MeasureResult,
                DashboardChartToolResult,
                CRMQueryResult,
                TimelineResult,
                ContentSearchResult,
                ThresholdCandidatesResult,
            ),
        )
        for result in results
    )


def _add_decimal(pool: set[Decimal], raw: Decimal) -> None:
    if not raw.is_finite():
        return
    val = raw.normalize()
    abs_val = abs(val)
    pool.add(val)
    pool.add(abs_val)
    # Support 万 / 亿 / % scaling in user-facing summaries without false positives.
    pool.add((abs_val / Decimal("10000")).normalize())
    pool.add((abs_val / Decimal("100000000")).normalize())
    pool.add((abs_val * Decimal("100")).normalize())
    pool.add((abs_val / Decimal("100")).normalize())


def _add_number_value(pool: set[Decimal], value: Any) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, Decimal):
        _add_decimal(pool, value)
    elif isinstance(value, int):
        _add_decimal(pool, Decimal(value))
    elif isinstance(value, float):
        try:
            _add_decimal(pool, Decimal(str(value)))
        except InvalidOperation:
            return


def _add_text_numbers(pool: set[Decimal], text: str | None) -> None:
    if not text:
        return
    for raw_num, unit in _TEXT_NUMBER_RE.findall(text):
        try:
            val = Decimal(raw_num.replace(",", ""))
        except InvalidOperation:
            continue
        _add_decimal(pool, val)
        if unit == "万":
            _add_decimal(pool, val * Decimal("10000"))
        elif unit == "亿":
            _add_decimal(pool, val * Decimal("100000000"))
        elif unit in {"%", "％"}:
            _add_decimal(pool, val / Decimal("100"))


def _add_nested_value_numbers(pool: set[Decimal], value: Any) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float, Decimal)):
        _add_number_value(pool, value)
    elif isinstance(value, (date, datetime)):
        for part in (value.year, value.month, value.day):
            _add_number_value(pool, part)
    elif isinstance(value, str):
        _add_text_numbers(pool, value)
    elif isinstance(value, list):
        for item in value:
            _add_nested_value_numbers(pool, item)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in _SKIP_ROW_ID_KEYS or (isinstance(key, str) and key.endswith("_id")):
                continue
            _add_nested_value_numbers(pool, item)


def _collect_allowed_numbers(results: list[Any], *, question: str) -> set[Decimal]:
    pool: set[Decimal] = set()
    today = business_today()
    for offset in (-1, 0, 1):
        day = today + timedelta(days=offset)
        for part in (day.year, day.month, day.day):
            _add_number_value(pool, part)
    _add_number_value(pool, (today.month - 1) // 3 + 1)
    _add_text_numbers(pool, question)

    for ref in _record_refs(results):
        _add_text_numbers(pool, ref.display_name)

    for result in results:
        if isinstance(result, MeasureResult):
            for series in result.series:
                _add_number_value(pool, len(series.buckets))
                numeric_values: list[Decimal] = []
                for bucket in series.buckets:
                    if bucket.value is not None:
                        _add_decimal(pool, bucket.value)
                        numeric_values.append(bucket.value)
                    _add_text_numbers(pool, bucket.display)
                    _add_text_numbers(pool, bucket.label)
                if len(numeric_values) > 1:
                    _add_decimal(pool, sum(numeric_values, Decimal("0")))
            for delta in result.comparisons:
                _add_decimal(pool, delta.absolute)
                _add_text_numbers(pool, delta.absolute_display)
                if delta.ratio is not None:
                    _add_decimal(pool, delta.ratio)
                _add_text_numbers(pool, delta.ratio_display)
            if result.resolved_threshold is not None:
                _add_decimal(pool, result.resolved_threshold.gte)
                if result.resolved_threshold.from_top_fraction is not None:
                    _add_decimal(pool, result.resolved_threshold.from_top_fraction)
                _add_text_numbers(pool, result.resolved_threshold.label)
            window = result.provenance.time_window
            if window is not None:
                for d in (window.start, window.end):
                    for part in (d.year, d.month, d.day):
                        _add_number_value(pool, part)
                _add_text_numbers(pool, window.label)
            for warning in result.warnings:
                _add_text_numbers(pool, warning.message)
        elif isinstance(result, DashboardChartToolResult):
            resp = result.response
            _add_number_value(pool, resp.total_records)
            _add_number_value(pool, len(resp.bucket_keys))
            _add_number_value(pool, len(resp.series))
            bucket_totals: list[Decimal] = [Decimal("0") for _ in resp.bucket_keys]
            bucket_has_val: list[bool] = [False for _ in resp.bucket_keys]
            grand_total = Decimal("0")
            has_grand = False
            for dash_series in resp.series:
                series_vals: list[Decimal] = []
                for idx, pt in enumerate(dash_series.points):
                    if pt.value is not None:
                        dec_v = Decimal(str(pt.value))
                        _add_decimal(pool, dec_v)
                        series_vals.append(dec_v)
                        if idx < len(bucket_totals):
                            bucket_totals[idx] += dec_v
                            bucket_has_val[idx] = True
                        grand_total += dec_v
                        has_grand = True
                    _add_text_numbers(pool, pt.display)
                    _add_text_numbers(pool, pt.bucket_label)
                    if pt.previous_value is not None:
                        _add_number_value(pool, pt.previous_value)
                    _add_text_numbers(pool, pt.previous_display)
                    if pt.target_rate is not None:
                        _add_number_value(pool, pt.target_rate)
                if len(series_vals) > 1:
                    _add_decimal(pool, sum(series_vals, Decimal("0")))
            for idx, b_total in enumerate(bucket_totals):
                if bucket_has_val[idx]:
                    _add_decimal(pool, b_total)
            if has_grand:
                _add_decimal(pool, grand_total)
            if resp.target_value is not None:
                _add_number_value(pool, resp.target_value)
            _add_text_numbers(pool, resp.target_display)
            _add_text_numbers(pool, result.config.target_label)
            if resp.header_badge is not None:
                _add_text_numbers(pool, resp.header_badge.label)
            for step in resp.funnel_steps:
                _add_number_value(pool, step.count)
                _add_number_value(pool, step.step_rate)
                _add_number_value(pool, step.overall_rate)
                _add_number_value(pool, step.dropoff_count)
                _add_text_numbers(pool, step.display)
            if resp.kpi is not None:
                for kpi_num in (
                    resp.kpi.value,
                    resp.kpi.previous_value,
                    resp.kpi.delta_rate,
                    resp.kpi.target_value,
                    resp.kpi.target_rate,
                ):
                    _add_number_value(pool, kpi_num)
                for kpi_txt in (
                    resp.kpi.display,
                    resp.kpi.previous_display,
                    resp.kpi.delta_display,
                    resp.kpi.target_display,
                    resp.kpi.secondary_left,
                    resp.kpi.secondary_right,
                ):
                    _add_text_numbers(pool, kpi_txt)
            for srow in resp.summary_rows:
                _add_text_numbers(pool, srow.bucket_label)
                for cell_text in srow.cells.values():
                    _add_text_numbers(pool, cell_text)
                for num_val in srow.numeric_cells.values():
                    _add_number_value(pool, num_val)
                if srow.target_rate is not None:
                    _add_number_value(pool, srow.target_rate)
            _add_text_numbers(pool, resp.snapshot_start_date)
            _add_number_value(pool, resp.pre_snapshot_count)
            _add_text_numbers(pool, resp.scope_clip_reason)
            _add_text_numbers(pool, resp.product_filter_note)
        elif isinstance(result, CRMQueryResult):
            _add_number_value(pool, len(result.rows))
            if result.total is not None:
                _add_number_value(pool, result.total)
            for row in result.rows:
                _add_nested_value_numbers(pool, row)
            for fact in result.facts:
                _add_text_numbers(pool, fact.label)
                _add_nested_value_numbers(pool, fact.value)
            for warning in result.warnings:
                _add_text_numbers(pool, warning.message)
        elif isinstance(result, TimelineResult):
            _add_number_value(pool, len(result.entries))
            _add_text_numbers(pool, result.scope_label)
            _add_text_numbers(pool, result.scope_clip_reason)
            for entry in result.entries:
                _add_text_numbers(pool, entry.occurred_at)
                _add_text_numbers(pool, entry.title)
                _add_text_numbers(pool, entry.description)
        elif isinstance(result, ContentSearchResult):
            _add_number_value(pool, len(result.hits))
            _add_number_value(pool, len(result.by_customer))
            _add_text_numbers(pool, result.source_statement)
            _add_text_numbers(pool, result.degraded_reason)
            _add_text_numbers(pool, result.scope_label)
            for hit in result.hits:
                _add_text_numbers(pool, hit.occurred_at)
                _add_text_numbers(pool, hit.snippet)
            for summary in result.by_customer:
                _add_number_value(pool, summary.hits)
                _add_text_numbers(pool, summary.latest_at)
                for snippet in summary.snippets:
                    _add_text_numbers(pool, snippet)
        elif isinstance(result, ThresholdCandidatesResult):
            for cand in result.candidates:
                _add_text_numbers(pool, cand.label)
                _add_text_numbers(pool, cand.description)
                if cand.threshold.gte is not None:
                    _add_decimal(pool, cand.threshold.gte)
                if cand.threshold.top_fraction is not None:
                    _add_decimal(pool, cand.threshold.top_fraction)
        elif isinstance(result, dict):
            _add_text_numbers(pool, str(result.get("title") or ""))
            _add_text_numbers(pool, str(result.get("text") or ""))
        elif isinstance(result, list):
            for item in result:
                _add_text_numbers(pool, getattr(item, "label", None))
                _add_text_numbers(pool, getattr(item, "definition", None))
    return pool


def _token_grounded(raw_num: str, unit: str | None, pool: set[Decimal]) -> bool:
    cleaned = raw_num.replace(",", "")
    try:
        val = Decimal(cleaned).normalize()
    except InvalidOperation:
        return True
    candidates = [val]
    if unit == "万":
        candidates.append((val * Decimal("10000")).normalize())
    elif unit == "亿":
        candidates.append((val * Decimal("100000000")).normalize())
    elif unit in {"%", "％"}:
        candidates.append((val / Decimal("100")).normalize())
    if any(cand in pool for cand in candidates):
        return True
    # Allow half-ULP rounding tolerance for decimal / scaled display figures (e.g. 1234567 -> 123.5万, 0.3333 -> 33.3%).
    if unit in {"万", "亿", "%", "％"} or "." in cleaned:
        places = len(cleaned.split(".")[1]) if "." in cleaned else 0
        tolerance = Decimal("0.5") * (Decimal("10") ** (-places)) + Decimal("1e-9")
        for allowed in pool:
            if abs(val - allowed) <= tolerance:
                return True
    return False


def _find_ungrounded_numbers(text: str, results: list[Any], *, question: str = "") -> list[str]:
    """Return number tokens in answer prose that cannot be reconciled against quantitative tool result values."""

    if not _has_quantitative_results(results):
        return []
    pool = _collect_allowed_numbers(results, question=question)
    cleaned_text = _LIST_MARKER_RE.sub("", text)
    invalid: list[str] = []
    for raw_num, unit in _TEXT_NUMBER_RE.findall(cleaned_text):
        if not _token_grounded(raw_num, unit or None, pool):
            token = f"{raw_num}{unit}" if unit else raw_num
            if token not in invalid:
                invalid.append(token)
    return invalid


def _ungrounded_numbers(text: str, results: list[Any], *, question: str = "") -> bool:
    """Detect numbers in answer prose that cannot be reconciled against quantitative tool result values."""

    return bool(_find_ungrounded_numbers(text, results, question=question))


def _alternative_actions(alternatives: list[Any], permission_codes: frozenset[str]) -> list[AgentUIAction]:
    actions: list[AgentUIAction] = []
    for alternative in alternatives[:3]:
        label = alternative if isinstance(alternative, str) else getattr(alternative, "label", "")
        if label.strip():
            actions.append(
                AskQuestionAction(
                    type="ask_question",
                    action_id=f"ask_{uuid4().hex[:12]}",
                    label=label.strip(),
                )
            )
    if len(actions) < 2:
        for label in _default_alternative_labels(permission_codes, 2 - len(actions)):
            actions.append(
                AskQuestionAction(
                    type="ask_question",
                    action_id=f"ask_{uuid4().hex[:12]}",
                    label=label,
                )
            )
    return actions[:3]

def _default_alternative_labels(permission_codes: frozenset[str], count: int) -> list[str]:
    labels: list[str] = []
    try:
        catalog = DataReadTools.catalog(permission_codes)
        for obj in catalog.objects:
            if not obj.record_query:
                continue
            labels.append(f"看看{obj.label}最近有哪些记录")
            if len(labels) >= count:
                break
    except Exception:
        pass
    while len(labels) < count:
        labels.append("看看本月客户跟进情况")
    return labels[:count]


def _safe_dashboard_chart_catalog(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
) -> dict[str, object] | None:
    """Build the compact dashboard chart catalog for ``query_chart``; fail soft on mock DBs."""
    try:
        from app.services.dashboard.ai_generator import build_compact_dashboard_chart_catalog

        catalog = build_compact_dashboard_chart_catalog(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
        )
        return catalog if catalog.get("objects") else None
    except Exception:
        logger.debug("dashboard chart catalog unavailable for loop prompt", exc_info=True)
        return None


def reanswer_actions(entry_public_id: str) -> list[AgentUIAction]:
    return [
        ReanswerAction(
            type="reanswer",
            action_id=f"reanswer_again_{entry_public_id}",
            label="再答一次",
            mode="again",
        ),
        ReanswerAction(
            type="reanswer",
            action_id=f"reanswer_detailed_{entry_public_id}",
            label="更详细",
            mode="detailed",
        ),
        ReanswerAction(
            type="reanswer",
            action_id=f"reanswer_brief_{entry_public_id}",
            label="更简短",
            mode="brief",
        ),
    ]


@lru_cache(maxsize=1)
def _verify_route_pages() -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Derive verify_route -> (page, label) and resource -> verify_route from registered metadata."""

    from app.schemas.assistant_conversation import ConversationLink
    from app.services.agent.data.objects import RECORD_OBJECTS

    valid_pages = set(get_args(ConversationLink.model_fields["page"].annotation))
    route_to_page_key: dict[str, str] = {
        "Customers": "customers",
        "Opportunities": "opportunities",
        "Contracts": "contracts",
        "PaymentPlans": "payments",
        "PaymentRecords": "payments",
        "Leads": "leads",
        "Invoices": "invoices",
        "FollowUpTasks": "follow_up_tasks",
    }
    known_routes: dict[str, str] = {}
    resource_routes: dict[str, str] = {"follow_up_task": "FollowUpTasks"}
    for theme in DATA_SEMANTIC_REGISTRY.themes():
        if theme.verify_route_name:
            known_routes[theme.verify_route_name] = theme.label
            resource_routes[theme.key] = theme.verify_route_name
    for obj in RECORD_OBJECTS.values():
        if obj.verify_route:
            known_routes.setdefault(obj.verify_route, obj.label)
            resource_routes.setdefault(obj.resource, obj.verify_route)
    known_routes.setdefault("FollowUpTasks", "跟进任务")

    routes: dict[str, tuple[str, str]] = {}
    for route_name, obj_label in known_routes.items():
        page_key = route_to_page_key.get(route_name)
        if page_key is None or page_key not in valid_pages:
            # ConversationLink.page is a closed enum; fall back safely if a route page is not yet exposed.
            if route_name == "Opportunities" and "customers" in valid_pages:
                routes[route_name] = ("customers", "去客户管理核对")
            continue
        target = PAGE_BY_KEY.get(page_key)
        label = f"去{target.label}核对" if target is not None else f"去{obj_label}核对"
        routes[route_name] = (page_key, label)
    return routes, resource_routes


def _links_from_results(results: list[Any]) -> list[dict[str, object]]:
    route_pages, resource_routes = _verify_route_pages()
    links: list[dict[str, object]] = []
    seen: set[str] = set()
    for result in results:
        prov = getattr(result, "provenance", None)
        route = getattr(prov, "verify_route", None) if prov is not None else None
        route_name = getattr(route, "name", None) if route is not None else None
        if not route_name:
            resource = getattr(result, "resource", None)
            if isinstance(resource, str):
                route_name = resource_routes.get(resource)
        mapped = route_pages.get(str(route_name)) if route_name else None
        if mapped is not None and mapped[0] not in seen:
            seen.add(mapped[0])
            links.append({"page": mapped[0], "label": mapped[1]})
    return links[:4]


__all__ = ["THRESHOLD_TITLE", "QueryLoopRunner", "reanswer_actions"]
