# ruff: noqa: RUF001, ANN401, ARG002 -- Chinese copy; tool results and loop hooks are dynamic.
"""The CRM-293 query loop: bounded structured nominations, server-side execution and deterministic display."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal, cast
from uuid import uuid4

from app.core.config import get_settings
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY
from app.services.agent.bi.orchestrator import (
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    ProcessStepSnapshot,
)
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    ContentSearchResult,
    MeasureResult,
    ThresholdCandidatesResult,
    TimelineResult,
)
from app.services.agent.data.tools import DataReadTools
from app.services.agent.query.schemas import CRMQueryResult, EntityRef
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.schemas import (
    AgentUIAction,
    AgentUIBlock,
    AskQuestionAction,
    ReanswerAction,
    RequestMetricRegistrationAction,
)
from app.services.assistant.loop.composer import (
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
    AggregateCall,
    AnswerSuggestion,
    AnswerWaitCall,
    AskNomination,
    CallToolsNomination,
    CannotAnswer,
    HandoffWriteCall,
    IssuedLoopClarification,
    LoopAnswer,
    LoopNomination,
    LoopNominationRoot,
    LoopRecordContext,
    LoopResult,
    LoopTeamConventions,
    LoopToolCall,
    LoopTraceStep,
    LoopTraceToolCall,
    LoopUserPreferences,
    RegisteredAmbiguityAsk,
    ThresholdAsk,
    WaitContext,
    nomination_from_flat,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT, build_user_prompt
from app.services.assistant.loop.today_focus import TodayFocusService
from app.services.assistant.loop.tools import LoopToolExecutor, LoopToolResult
from app.services.assistant.model_transport import (
    AssistantLLMError,
    AssistantModelTransport,
    team_model_credentials,
    team_output_mode,
)
from app.utils.time import business_today

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.orm import Session


_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_TTL_SECONDS = 30 * 60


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
        wait: WaitContext | None,
        entry_public_id: str,
        mode: str = "answer",
        records: list[LoopRecordContext] | None = None,
        preferences: LoopUserPreferences | None = None,
        conventions: LoopTeamConventions | None = None,
        on_step: Callable[[list[ProcessStepSnapshot]], Awaitable[None]] | None = None,
        stop_check: Callable[[], bool] | None = None,
    ) -> LoopResult:
        started = monotonic()
        budget = float(self._settings.ASSISTANT_LOOP_BUDGET_SECONDS)
        deadline = started + budget
        max_steps = int(self._settings.ASSISTANT_LOOP_MAX_STEPS)
        tool_timeout = float(self._settings.ASSISTANT_LOOP_TOOL_TIMEOUT_SECONDS)
        max_parallel = max(1, int(self._settings.ASSISTANT_LOOP_MAX_PARALLEL_READS))
        base_context = AgentToolContext(
            db=db,
            team_id=team_id,
            user_id=user_id,
            session_id=conversation_id,
            authorization=authorization or "",
            permission_codes=permission_codes,
            deadline_at=deadline,
        )
        observations: list[dict[str, object]] = []
        results: list[Any] = []
        trace: list[LoopTraceStep] = []
        process_steps: list[dict[str, object]] = []
        steps_used = 0
        stopped = False
        last_threshold: tuple[AggregateCall, str] | None = None
        def add_process(step: LoopTraceStep) -> None:
            payload: dict[str, object] = {
                "key": f"loop_{step.step}",
                "title": step.title,
                "status": step.status,
                "description": step.description,
                "elapsed_ms": step.tool_ms,
                "clipped": any(call.clipped for call in step.calls),
            }
            for index, existing in enumerate(process_steps):
                if existing.get("key") == payload["key"]:
                    process_steps[index] = payload
                    return
            process_steps.append(payload)

        async def emit(step: LoopTraceStep) -> None:
            add_process(step)
            if on_step is not None:
                with contextlib.suppress(Exception):
                    await on_step(
                        [
                            ProcessStepSnapshot(
                                key=f"loop_{item.step}",
                                title=item.title,
                                status=item.status,
                                description=item.description,
                            )
                            for item in trace
                        ]
                    )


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
            if remaining <= tool_timeout:
                break
            nomination = await self._nominate(
                db,
                team_id=team_id,
                question=question,
                permission_codes=permission_codes,
                wait=wait,
                observations=observations,
                mode=mode,
                records=records,
                preferences=preferences,
                conventions=conventions,
                timeout_seconds=min(float(self._settings.ASSISTANT_LOOP_MODEL_TIMEOUT_SECONDS), remaining),
                trace=trace,
                step=steps_used + 1,
            )
            if nomination is None:
                if stop_check is not None and stop_check():
                    stopped = True
                break
            action = nomination.action
            if action == "call_tools":
                call_nomination = cast("CallToolsNomination", nomination)
                steps_used += 1
                step = LoopTraceStep(
                    step=steps_used,
                    title=_calls_title(call_nomination.calls),
                    status="RUNNING",
                )
                trace.append(step)
                await emit(step)
                if wait is not None:
                    # All data tools are read-only, but the model may not use a write handoff here.
                    pass
                if len(call_nomination.calls) > max_parallel:
                    step.status = "FAILED"
                    step.rejected = True
                    step.description = f"一步最多 {max_parallel} 个只读调用；这次提名被驳回。"
                    await emit(step)
                    continue
                step_deadline = min(deadline, monotonic() + tool_timeout)
                call_results = await asyncio.gather(
                    *[self._execute_call(call, base_context, step_deadline) for call in call_nomination.calls]
                )
                # One bounded read-only retry for only the failed calls.
                failed = [item for item in call_results if not item.ok]
                if failed and monotonic() < deadline - tool_timeout and not (stop_check and stop_check()):
                    retry_deadline = min(deadline, monotonic() + tool_timeout)
                    retry_map = {
                        id(call): result
                        for call, result in zip(call_nomination.calls, call_results, strict=True)
                        if not result.ok
                    }
                    retried = await asyncio.gather(
                        *[
                            self._execute_call(call, base_context, retry_deadline)
                            for call in call_nomination.calls
                            if id(call) in retry_map
                        ]
                    )
                    retry_iter = iter(retried)
                    call_results = [next(retry_iter) if not result.ok else result for result in call_results]
                if stop_check is not None and stop_check():
                    stopped = True
                step.calls = [_trace_call(item) for item in call_results]
                step.tool_ms = sum(item.elapsed_ms for item in call_results)
                step.status = "COMPLETED" if any(item.ok for item in call_results) else "FAILED"
                step.description = _calls_description(call_results)
                for item in call_results:
                    observations.append(item.observation())
                    if item.ok:
                        results.append(item.result)
                        if isinstance(item.result, MeasureResult) and item.result.resolved_threshold is not None:
                            for call in call_nomination.calls:
                                if call.tool == "aggregate" and call.query.threshold is not None:
                                    last_threshold = (call, call.query.threshold.field)
                await emit(step)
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
                continue
            if action == "today_focus":
                focus = await self.today_focus.build(
                    db,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                    authorization=authorization,
                )
                step = LoopTraceStep(
                    step=steps_used + 1, title="生成今日关注", status="COMPLETED", description=focus.text[:500]
                )
                trace.append(step)
                await emit(step)
                return LoopResult(
                    kind="answer",
                    text=focus.text,
                    blocks=focus.blocks,
                    process_steps=process_steps,
                    trace=trace,
                    suggested_actions=[*_reanswer_actions(entry_public_id), *focus.actions],
                    loop_actions={"read_only": True, "today_focus": True},
                    links=focus.links,
                    read_only=True,
                )
            if action == "answer":
                answer_nomination = cast("LoopAnswer", nomination)
                step = LoopTraceStep(step=steps_used + 1, title="整理回答", status="COMPLETED")
                trace.append(step)
                await emit(step)
                return self._answer(
                    answer_nomination,
                    results=results,
                    entry_public_id=entry_public_id,
                    last_threshold=last_threshold,
                    process_steps=process_steps,
                    trace=trace,
                    question=question,
                    permission_codes=permission_codes,
                    wait=wait,
                    observations=observations,
                    mode=mode,
                    db=db,
                    team_id=team_id,
                )
            if action == "ask":
                ask = cast("AskNomination", nomination).ask
                if ask.kind == "threshold":
                    result = await self._threshold_ask(
                        db,
                        team_id=team_id,
                        user_id=user_id,
                        conversation_id=conversation_id,
                        ask=ask,
                        base_context=base_context,
                        deadline=deadline,
                        process_steps=process_steps,
                        trace=trace,
                        emit=emit,
                        step=steps_used + 1,
                    )
                    return result
                result = self._registered_ambiguity(
                    db,
                    team_id=team_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    ask=ask,
                    process_steps=process_steps,
                    trace=trace,
                )
                return result
            if action == "cannot_answer":
                cannot = cast("CannotAnswer", nomination)
                return self._cannot_answer(
                    cannot,
                    results=results,
                    process_steps=process_steps,
                    trace=trace,
                    permission_codes=permission_codes,
                    wait=wait,
                )
            if action == "handoff_write":
                handoff = cast("HandoffWriteCall", nomination)
                return LoopResult(
                    kind="handoff_write",
                    process_steps=process_steps,
                    trace=trace,
                    handoff={"capability": handoff.capability},
                    read_only=False,
                )
            if action == "answer_wait":
                wait_call = cast("AnswerWaitCall", nomination)
                return LoopResult(
                    kind="answer_wait",
                    process_steps=process_steps,
                    trace=trace,
                    wait_answer=wait_call.model_dump(mode="json"),
                    read_only=False,
                )
            break

        if stopped:
            return self._closing(
                kind="stopped",
                text="已停止。已查到的步骤保留，未完成的部分不出结论。",
                results=results,
                process_steps=process_steps,
                trace=trace,
                entry_public_id=entry_public_id,
                permission_codes=permission_codes,
            )
        return self._closing(
            kind="budget_exhausted",
            text="这次没查完（已到步数或时长上限）。已查到的部分保留，缺口是：还有步骤没执行完。",
            results=results,
            process_steps=process_steps,
            trace=trace,
            entry_public_id=entry_public_id,
            permission_codes=permission_codes,
        )

    async def _nominate(
        self,
        db: Session,
        *,
        team_id: int,
        question: str,
        permission_codes: frozenset[str],
        wait: WaitContext | None,
        observations: list[dict[str, object]],
        mode: str,
        timeout_seconds: float,
        trace: list[LoopTraceStep],
        step: int,
        records: list[LoopRecordContext] | None,
        preferences: LoopUserPreferences | None,
        conventions: LoopTeamConventions | None,
    ) -> LoopNomination | None:
        host, key, model = team_model_credentials(db, team_id)
        output_mode = team_output_mode(db, team_id)
        prompt = build_user_prompt(
            question=question,
            permission_codes=permission_codes,
            wait=wait,
            observations=observations,
            mode=mode,
            records=records,
            preferences=preferences,
            conventions=conventions,
        )
        started = monotonic()
        try:
            root = await self.transport.ainvoke_structured(
                api_host=host,
                api_key=key,
                model=model,
                temperature=0.1,
                system_prompt=SYSTEM_PROMPT,
                user_prompt=prompt,
                response_model=LoopNominationRoot,
                error_prefix="问答循环提名",
                timeout_seconds=timeout_seconds,
                output_mode=output_mode,
                stage="judge",
            )
        except AssistantLLMError as exc:
            _append_model_call(trace, step, started, "error", exc.code.value)
            return None
        _append_model_call(trace, step, started, "success", None)
        return nomination_from_flat(root.root)

    async def _execute_call(
        self,
        call: LoopToolCall,
        context: AgentToolContext,
        deadline_at: float,
    ) -> LoopToolResult:
        return await LoopToolExecutor(self.data_tools).execute(call, context, deadline_at=deadline_at)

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
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        emit: Callable[[LoopTraceStep], Awaitable[None]],
        step: int,
    ) -> LoopResult:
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
        trace_step = LoopTraceStep(step=step, title="生成门槛候选", status="COMPLETED" if result.ok else "FAILED")
        trace.append(trace_step)
        if (
            not result.ok
            or not isinstance(result.result, ThresholdCandidatesResult)
            or len(result.result.candidates) < 2
        ):
            trace_step.status = "FAILED"
            trace_step.description = "门槛候选生成失败，未执行计算。"
            await emit(trace_step)
            return LoopResult(
                kind="cannot_answer",
                text="门槛候选暂时生成不了，没有执行计算。",
                blocks=[
                    compose_notice(
                        "门槛候选暂时生成不了，没有执行计算。请稍后再试，或直接说明门槛。",
                        title="没能确认门槛",
                        tone="warning",
                    )
                ],
                process_steps=process_steps,
                trace=trace,
                read_only=True,
            )
        record = IssuedLoopClarification(
            submit_action_id=f"loopclar_{uuid4().hex[:16]}",
            prompt=ask.prompt or "这个门槛是多少？",
            query_template=ask.query,
            threshold_field=ask.threshold_field,
            options=result.result.candidates,
            expires_at=(datetime.now(UTC) + timedelta(seconds=_TTL_SECONDS)).isoformat(),
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
        )
        trace_step.description = "候选：" + "、".join(item.label for item in result.result.candidates)
        await emit(trace_step)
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

    def _registered_ambiguity(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: int,
        ask: RegisteredAmbiguityAsk,
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
    ) -> LoopResult:
        entry = AMBIGUITY_REGISTRY.get(ask.ambiguity_key)
        if entry is None or not entry.candidates:
            return LoopResult(
                kind="cannot_answer",
                text="这个说法暂时没有可执行的统计口径。",
                blocks=[
                    compose_notice(
                        "这个说法暂时没有可执行的统计口径；可以换成已登记的对象或指标来问。",
                        title="暂时没有这个口径",
                        tone="info",
                    )
                ],
                process_steps=process_steps,
                trace=trace,
                read_only=True,
            )
        options = [
            BIClarificationOption(
                value=candidate.value,
                label=candidate.label,
                description=candidate.definition,
                locked_definition=candidate.locked_definition,
                query_spec=candidate.to_spec(DEFAULT_SEMANTIC_REGISTRY, scope="accessible"),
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
            return LoopResult(
                kind="cannot_answer",
                text="这个口径卡暂时无法展示。",
                blocks=[compose_notice("这个口径卡暂时无法展示，请稍后再试。", title="口径卡不可用", tone="warning")],
                process_steps=process_steps,
                trace=trace,
                read_only=True,
            )
        trace.append(LoopTraceStep(step=len(trace) + 1, title="确认统计口径", status="WAITING"))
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
        permission_codes: frozenset[str],
        wait: WaitContext | None,
        observations: list[dict[str, object]],
        mode: str,
        db: Session,
        team_id: int,
    ) -> LoopResult:
        text = nomination.text.strip()
        invalid = _ungrounded_numbers(text, results)
        if invalid:
            text = "已查到以下结果；回答中的数字无法与查询结果核对，请以结果卡为准。"
        blocks = _compose_results(results)
        mentions = _collect_mentions(text, results)
        blocks.insert(0, compose_text_block(text, mentions=mentions))
        suggestions = _answer_suggestions(nomination.suggestions)
        actions: list[AgentUIAction] = [
            AskQuestionAction(
                type="ask_question", action_id=f"ask_{uuid4().hex[:12]}", label=item.label, write=item.write
            )
            for item in suggestions
        ]
        # The quick questions come first; the re-answer actions keep their place after them.
        actions.extend(_reanswer_actions(entry_public_id))
        loop_actions: dict[str, object] = {"read_only": True}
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
            read_only=True,
        )

    def _cannot_answer(
        self,
        nomination: CannotAnswer,
        *,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        permission_codes: frozenset[str],
        wait: WaitContext | None,
    ) -> LoopResult:
        alternatives = _alternative_actions(nomination.alternatives, permission_codes)
        blocks: list[AgentUIBlock]
        if nomination.reason == "out_of_scope":
            text = (
                "这个问题不在 CRM 范围内，我答不了。我能回答客户、商机、合同、回款、跟进这些 CRM 里的事，"
                "也可以帮你记一次沟通。"
            )
            blocks = [compose_notice(text, title="不在 CRM 范围", tone="info")]
        elif nomination.reason == "not_in_crm":
            text = f"CRM 里没有这项数据：{nomination.missing or '没有对应的字段或记录'}"
            blocks = [compose_notice(text, title="CRM 里没有这项数据", tone="warning", actions=alternatives)]
        elif nomination.reason == "unsupported_combination":
            text = f"这个组合我暂时算不了：{nomination.missing or '现有查询表达不了这个组合'}。已记下来用于补能力。"
            blocks = [compose_notice(text, title="这个组合暂时算不了", tone="warning", actions=alternatives)]
        elif nomination.reason == "permission_denied":
            text = f"没有查看这部分数据的权限：{nomination.missing or '当前账号没有对应读权限'}"
            blocks = [
                compose_error(
                    code="PERMISSION_DENIED", title="没有查看权限", message=text, retryable=False, actions=alternatives
                )
            ]
        else:
            text = "没查到。已按当前筛选和时间范围查询；没有把空结果当成 0。"
            blocks = [compose_notice(text, title="没查到", tone="info")]
        return LoopResult(
            kind="cannot_answer",
            text=text,
            blocks=blocks,
            process_steps=process_steps,
            trace=trace,
            suggested_actions=alternatives,
            loop_actions={"uncovered_question": nomination.reason in {"not_in_crm", "unsupported_combination"}},
            read_only=True,
        )

    def _closing(
        self,
        *,
        kind: Literal["stopped", "budget_exhausted"],
        text: str,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        entry_public_id: str,
        permission_codes: frozenset[str],
    ) -> LoopResult:
        blocks = _compose_results(results)
        if blocks:
            blocks.insert(
                0, compose_notice(text, title="已停止" if kind == "stopped" else "这次没查完", tone="warning")
            )
        else:
            blocks = [compose_notice(text, title="已停止" if kind == "stopped" else "这次没查完", tone="warning")]
        return LoopResult(
            kind=kind,
            text=text,
            blocks=blocks[:28],
            process_steps=process_steps,
            trace=trace,
            loop_actions={"read_only": True},
            read_only=True,
        )


def _calls_title(calls: list[LoopToolCall]) -> str:
    if len(calls) == 1:
        call = calls[0]
        if call.tool == "query_records":
            return f"查询{call.query.resource}明细"
        if call.tool == "aggregate":
            return f"聚合{call.query.resource}"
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

def _calls_description(results: list[LoopToolResult]) -> str:
    parts: list[str] = []
    for result in results:
        if result.ok:
            bits = [f"来源：{result.tool}", f"耗时：{result.elapsed_ms}ms"]
            if result.hits is not None:
                bits.append(f"命中：{result.hits}")
            if result.clipped:
                bits.append("已裁剪")
            parts.append(" · ".join(bits))
        else:
            parts.append(f"{result.tool} 失败：{result.error_code or 'UNKNOWN'} {result.error_message or ''}".strip())
    return "\n".join(parts)[:2000]


def _trace_call(result: LoopToolResult) -> LoopTraceToolCall:
    return LoopTraceToolCall(
        tool=result.tool,
        arguments_summary=result.arguments_summary,
        status="COMPLETED" if result.ok else "FAILED",
        elapsed_ms=result.elapsed_ms,
        hits=result.hits,
        clipped=result.clipped,
        error_code=result.error_code,
        error_message=result.error_message,
    )


def _append_model_call(trace: list[LoopTraceStep], step: int, started: float, result: str, code: str | None) -> None:
    # Model calls are recorded against the step they nominate; no user text or result detail.
    target = next((item for item in reversed(trace) if item.step == step), None)
    if target is None:
        target = LoopTraceStep(step=step, title="模型提名", status="COMPLETED")
        trace.append(target)
    target.model_calls.append(
        {
            "stage": "judge",
            "duration_ms": max(0, round((monotonic() - started) * 1000)),
            "result": result,
            "code": code,
        }
    )


def _compose_results(results: list[Any]) -> list[AgentUIBlock]:
    blocks: list[AgentUIBlock] = []
    for result in results:
        if isinstance(result, MeasureResult):
            blocks.extend(compose_measure_blocks(result, block_id=f"b_measure_{len(blocks) + 1}"))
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


def _collect_mentions(text: str, results: list[Any]) -> list[tuple[str, EntityRef]]:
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


def _ungrounded_numbers(text: str, results: list[Any]) -> bool:
    allowed: set[str] = set()
    today = business_today()
    allowed.update(str(part) for part in (today.year, today.month, today.day))

    def walk(value: Any) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            allowed.add(str(value))
        elif isinstance(value, str):
            allowed.update(_NUMBER_RE.findall(value.replace(",", "")))
        elif isinstance(value, list):
            for item in value:
                walk(item)
        elif hasattr(value, "__dict__") and not isinstance(value, (str, bytes, dict)):
            for item in vars(value).values():
                walk(item)

    for result in results:
        walk(result)
    return any(
        token not in allowed
        for token in _NUMBER_RE.findall(text.replace(",", ""))
    )


def _alternative_actions(alternatives: list[Any], permission_codes: frozenset[str]) -> list[AgentUIAction]:
    actions: list[AgentUIAction] = []
    for alternative in alternatives[:3]:
        label = getattr(alternative, "label", "")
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


def _reanswer_actions(entry_public_id: str) -> list[AgentUIAction]:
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


def _links_from_results(results: list[Any]) -> list[dict[str, object]]:
    links: list[dict[str, object]] = []
    seen: set[str] = set()
    for result in results:
        prov = getattr(result, "provenance", None)
        route = getattr(prov, "verify_route", None) if prov is not None else None
        name = getattr(route, "name", None) if route is not None else None
        page = {"Customers": "customers", "Contracts": "contracts", "FollowUpTasks": "follow_up_tasks"}.get(
            str(name) if name else ""
        )
        if page and page not in seen:
            seen.add(page)
            links.append({"page": page, "label": "去列表核对"})
    return links[:4]


__all__ = ["QueryLoopRunner"]
