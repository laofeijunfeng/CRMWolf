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

from pydantic import ValidationError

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
    AggregateQuery,
    ContentSearchResult,
    MeasureResult,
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
    ProcessItemStatus,
    ReanswerAction,
    RequestMetricRegistrationAction,
)
from app.services.assistant.failure_contract import root_failure_code, root_failure_presentation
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
    UNCOVERED_REASONS,
    AggregateCall,
    AnswerSuggestion,
    AnswerWaitCall,
    AskNomination,
    CallToolsNomination,
    CannotAnswer,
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
    NominateWriteCall,
    RegisteredAmbiguityAsk,
    ThresholdAsk,
    WaitContext,
    nomination_from_flat,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT, build_user_prompt
from app.services.assistant.loop.today_focus import TodayFocusService
from app.services.assistant.loop.tools import LoopToolExecutor, LoopToolResult, trace_call
from app.services.assistant.loop.trace import object_label, process_item_from_trace_step, today_focus_call
from app.services.assistant.model_transport import (
    AssistantLLMError,
    AssistantModelTransport,
    team_model_credentials,
    team_output_mode,
)
from app.utils.time import business_today

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.orm import Session


logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_TTL_SECONDS = 30 * 60
_CONDITION_LIMIT = 8
# Step titles: each nomination is one step, named by what it did.
_NOMINATING_TITLE = "模型提名"
_UNDERSTAND_TITLE = "理解问题"
_CANNOT_ANSWER_TITLE = "判断能否回答"
_ANSWER_TITLE = "整理回答"
_TODAY_FOCUS_TITLE = "生成今日关注"
_THRESHOLD_TITLE = "生成门槛候选"
_CALIBER_TITLE = "确认统计口径"
_NOMINATE_WRITE_TITLE = "提名写入"
_ANSWER_WAIT_TITLE = "回答当前等待"
_CRASHED_STEP_TITLE = "这一步出错"
_CRASHED_STEP_DESCRIPTION = "助手内部出错，这一步没有查完。"
_CRASHED_TEXT = "这次没查完（助手内部出错）。可以重新回答。"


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
        allow_write: bool = True,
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
        # One record per step: the nomination call hangs on the step it nominated.
        trace: list[LoopTraceStep] = []
        # The same serialized items are streamed live and persisted, so what the user watched is what reloads.
        process_steps: list[dict[str, object]] = []
        steps_used = 0
        stopped = False
        model_failure: str | None = None
        last_threshold: tuple[AggregateCall, str] | None = None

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

            nonlocal last_threshold, model_failure, steps_used, stopped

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
                step_started = monotonic()
                step_record = LoopTraceStep(step=steps_used + 1, title=_NOMINATING_TITLE, status="RUNNING")
                trace.append(step_record)
                nomination, failure_code = await self._nominate(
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
                action = nomination.action
                if action == "call_tools":
                    call_nomination = cast("CallToolsNomination", nomination)
                    steps_used += 1
                    step_record.title = _calls_title(call_nomination.calls)
                    await emit(step_record)
                    if wait is not None:
                        # All data tools are read-only, but the model may not use a write handoff here.
                        pass
                    if len(call_nomination.calls) > max_parallel:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = f"一步最多 {max_parallel} 个只读调用；这次提名被驳回。"
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        await emit(step_record)
                        continue
                    step_deadline = min(deadline, monotonic() + tool_timeout)
                    tool_started = monotonic()
                    call_results = await asyncio.gather(
                        *[self._execute_call(call, base_context, step_deadline) for call in call_nomination.calls]
                    )
                    first_pass = list(call_results)
                    # One bounded read-only retry for only the failed calls; the first attempt stays in the trace.
                    failed = [item for item in call_results if not item.ok]
                    if failed and monotonic() < deadline - tool_timeout and not (stop_check and stop_check()):
                        retry_deadline = min(deadline, monotonic() + tool_timeout)
                        retried = await asyncio.gather(
                            *[
                                self._execute_call(call, base_context, retry_deadline)
                                for call, result in zip(call_nomination.calls, call_results, strict=True)
                                if not result.ok
                            ]
                        )
                        retry_iter = iter(retried)
                        call_results = [next(retry_iter) if not result.ok else result for result in call_results]
                    if stop_check is not None and stop_check():
                        stopped = True
                    step_record.calls = _trace_calls(first_pass, call_results)
                    step_record.tool_ms = _elapsed_ms(tool_started)
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    step_record.status = "COMPLETED" if any(item.ok for item in call_results) else "FAILED"
                    for item in call_results:
                        observations.append(item.observation())
                        if item.ok:
                            results.append(item.result)
                            if isinstance(item.result, MeasureResult) and item.result.resolved_threshold is not None:
                                for call in call_nomination.calls:
                                    if call.tool == "aggregate" and call.query.threshold is not None:
                                        last_threshold = (call, call.query.threshold.field)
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
                    write_key = (answer_nomination.capability or "").strip() or None
                    if write_key is not None:
                        rejection = self._write_rejection(
                            key=write_key,
                            permission_codes=permission_codes,
                            allow_write=allow_write,
                            require_read=True,
                            results=results,
                        )
                        if rejection is not None:
                            steps_used += 1
                            step_record.title = _ANSWER_TITLE
                            step_record.status = "FAILED"
                            step_record.rejected = True
                            step_record.description = rejection
                            step_record.elapsed_ms = _elapsed_ms(step_started)
                            observations.append({"write_nomination": write_key, "ok": False, "reason": rejection})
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
                        permission_codes=permission_codes,
                        wait=wait,
                        observations=observations,
                        mode=mode,
                        db=db,
                        team_id=team_id,
                        write_nomination=({"capability": write_key} if write_key is not None else None),
                    )
                if action == "ask":
                    ask = cast("AskNomination", nomination).ask
                    if ask.kind == "threshold":
                        step_record.title = _THRESHOLD_TITLE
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
                            step_record=step_record,
                            step_started=step_started,
                            entry_public_id=entry_public_id,
                            permission_codes=permission_codes,
                        )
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
                        wait=wait,
                        entry_public_id=entry_public_id,
                    )
                if action == "nominate_write":
                    write_call = cast("NominateWriteCall", nomination)
                    steps_used += 1
                    step_record.title = _NOMINATE_WRITE_TITLE
                    rejection = self._write_rejection(
                        key=write_call.capability.strip(),
                        permission_codes=permission_codes,
                        allow_write=allow_write,
                        require_read=False,
                        results=[],
                    )
                    if rejection is not None:
                        step_record.status = "FAILED"
                        step_record.rejected = True
                        step_record.description = rejection
                        step_record.elapsed_ms = _elapsed_ms(step_started)
                        observations.append(
                            {"write_nomination": write_call.capability.strip(), "ok": False, "reason": rejection}
                        )
                        await emit(step_record)
                        continue
                    step_record.status = "COMPLETED"
                    step_record.description = f"提名写入：{write_call.capability.strip()}"
                    step_record.elapsed_ms = _elapsed_ms(step_started)
                    observations.append({"write_nomination": write_call.capability.strip(), "ok": True})
                    await emit(step_record)
                    return LoopResult(
                        kind="nominate_write",
                        process_steps=process_steps,
                        trace=trace,
                        write_nomination={"capability": write_call.capability.strip()},
                        read_only=False,
                    )
                if action == "answer_wait":
                    wait_call = cast("AnswerWaitCall", nomination)
                    _settle_without_process(step_record, _ANSWER_WAIT_TITLE, step_started)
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
            if model_failure is not None:
                return self._closing(
                    kind="error",
                    text="模型这次没有回应，没查完。已查到的部分保留。",
                    results=results,
                    process_steps=process_steps,
                    trace=trace,
                    entry_public_id=entry_public_id,
                    permission_codes=permission_codes,
                    model_failure=model_failure,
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
        question: str,
        permission_codes: frozenset[str],
        wait: WaitContext | None,
        observations: list[dict[str, object]],
        mode: str,
        timeout_seconds: float,
        step_record: LoopTraceStep,
        records: list[LoopRecordContext] | None,
        preferences: LoopUserPreferences | None,
        conventions: LoopTeamConventions | None,
    ) -> tuple[LoopNomination | None, str | None]:
        """One nomination call, recorded on the step it nominates; returns the failure code when the model failed."""

        started = monotonic()
        model = ""
        try:
            # A team without a usable model configuration fails right here; that is the nomination's own
            # typed failure, not a fault of the loop.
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
            step_record.model_calls.append(
                LoopTraceModelCall(
                    stage="judge",
                    model=model,
                    duration_ms=_elapsed_ms(started),
                    result="error",
                    code=exc.code.value,
                )
            )
            return None, exc.code.value
        step_record.model_calls.append(
            LoopTraceModelCall(stage="judge", model=model, duration_ms=_elapsed_ms(started), result="success")
        )
        return nomination_from_flat(root.root), None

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
        step_record: LoopTraceStep,
        step_started: float,
        entry_public_id: str,
        permission_codes: frozenset[str],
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
        candidates = result.result if isinstance(result.result, ThresholdCandidatesResult) else None
        step_record.calls = [trace_call(result, call_index=0)]
        step_record.tool_ms = result.elapsed_ms
        step_record.elapsed_ms = _elapsed_ms(step_started)
        # A card is offered only for candidates the chosen threshold can actually be applied to.
        usable = [
            item
            for item in (candidates.candidates if candidates is not None else [])
            if _threshold_applies(ask.query, item.threshold)
        ]
        if not result.ok or candidates is None or len(usable) < 2:
            # Candidates that were generated but do not fit this metric will not fit later either: the owner is
            # not sent away to retry, only told how to go on.
            unusable = result.ok and candidates is not None
            why = "门槛候选不能用于这个指标" if unusable else "门槛候选暂时生成不了"
            way = "可以直接说明门槛。" if unusable else "请稍后再试，或直接说明门槛。"
            step_record.status = "FAILED"
            step_record.description = (
                "门槛候选不能用于这个指标" if unusable else "门槛候选生成失败"
            ) + "，未执行计算。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text=f"{why}，没有执行计算。",
                blocks=[
                    compose_notice(
                        f"{why}，没有执行计算。{way}",
                        title="没能确认门槛",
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
        entry = AMBIGUITY_REGISTRY.get(ask.ambiguity_key)
        step_record.title = _CALIBER_TITLE
        step_record.elapsed_ms = _elapsed_ms(step_started)
        if entry is None or not entry.candidates:
            step_record.status = "FAILED"
            step_record.description = "这个说法没有已登记的统计口径。"
            await emit(step_record)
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
                suggested_actions=[*_alternative_actions([], permission_codes), *reanswer_actions(entry_public_id)],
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
            step_record.status = "FAILED"
            step_record.description = "口径卡暂时无法展示。"
            await emit(step_record)
            return LoopResult(
                kind="cannot_answer",
                text="这个口径卡暂时无法展示。",
                blocks=[compose_notice("这个口径卡暂时无法展示，请稍后再试。", title="口径卡不可用", tone="warning")],
                process_steps=process_steps,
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
        permission_codes: frozenset[str],
        wait: WaitContext | None,
        observations: list[dict[str, object]],
        mode: str,
        db: Session,
        team_id: int,
        write_nomination: dict[str, object] | None = None,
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
        actions.extend(reanswer_actions(entry_public_id))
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
            write_nomination=write_nomination,
        )

    def _cannot_answer(
        self,
        nomination: CannotAnswer,
        results: list[Any],
        process_steps: list[dict[str, object]],
        trace: list[LoopTraceStep],
        permission_codes: frozenset[str],
        wait: WaitContext | None,
        entry_public_id: str,
    ) -> LoopResult:
        alternatives = _alternative_actions(nomination.alternatives, permission_codes)
        blocks: list[AgentUIBlock]
        page = _page_target(nomination.page)
        if page is not None:
            target, link = page
            text = (
                f"这件事这里不能直接完成：{target.message}。"
                "现在我可以帮你记跟进或新建资料；别的操作请到对应业务页面处理。"
            )
            blocks = [compose_notice(text, title="请到对应页面处理", tone="warning", actions=alternatives)]
            return LoopResult(
                kind="cannot_answer",
                text=text,
                blocks=blocks,
                process_steps=process_steps,
                trace=trace,
                suggested_actions=[*alternatives, *reanswer_actions(entry_public_id)],
                links=[{"page": link.page, "label": link.label}],
                loop_actions={"read_only": True},
                outcome_reason=nomination.reason,
                outcome_detail=nomination.missing,
                page_target=target.key,
                read_only=True,
            )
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
            # Every read-only outcome can be re-answered (CRM-295 Q1-A); the way out stays ahead of it.
            suggested_actions=[*alternatives, *reanswer_actions(entry_public_id)],
            loop_actions={"uncovered_question": nomination.reason in UNCOVERED_REASONS},
            outcome_reason=nomination.reason,
            outcome_detail=nomination.missing,
            read_only=True,
        )

    def _write_rejection(
        self,
        *,
        key: str,
        permission_codes: frozenset[str],
        allow_write: bool,
        require_read: bool,
        results: list[Any],
    ) -> str | None:
        """Server adjudication of a write nomination; None means accepted (capability in the role catalogue)."""

        from app.services.assistant.write_catalogue import allowed_keys, capability_for

        if capability_for(key) is None or key not in allowed_keys(permission_codes):
            available = "、".join(sorted(allowed_keys(permission_codes)))
            return f"不能提名写入能力「{key}」：不在当前账号可用的写入能力目录里（可用：{available}）。这次提名被驳回。"
        if not allow_write:
            return "这一轮只开放只读回答，不能提名写入；这次提名被驳回。"
        if require_read and not results:
            return "先查再写要先完成至少一次成功的只读查询，才能在同一个回答里提名写入；这次提名被驳回。"
        return None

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
    ) -> LoopResult:
        blocks = _compose_results(results)
        title = "已停止" if kind == "stopped" else "这次没查完"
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
            read_only=True,
        )


def _calls_title(calls: list[LoopToolCall]) -> str:
    if len(calls) == 1:
        call = calls[0]
        if call.tool == "query_records":
            return f"查询{object_label(call.query.resource)}明细"
        if call.tool == "aggregate":
            return f"聚合{object_label(call.query.resource)}"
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


def _trace_calls(first_pass: list[LoopToolResult], final: list[LoopToolResult]) -> list[LoopTraceToolCall]:
    """Every attempt in nomination order: a retried call keeps its first failure ahead of its last attempt."""

    records: list[LoopTraceToolCall] = []
    for index, (first, last) in enumerate(zip(first_pass, final, strict=True)):
        records.append(trace_call(first, call_index=index, attempt=1))
        if last is not first:
            records.append(trace_call(last, call_index=index, attempt=2))
    return records


def _threshold_applies(template: AggregateQuery, threshold: ThresholdSpec) -> bool:
    """Whether the registered query contract accepts this threshold on this template (ratios only)."""

    try:
        AggregateCall(tool="aggregate", query=template.model_copy(update={"threshold": threshold}))
    except ValidationError:
        return False
    return True


def _settle_without_process(step_record: LoopTraceStep, title: str, step_started: float) -> None:
    """A nomination that hands over to the write flow or a waiting task: recorded, but not a lookup to show."""

    step_record.title = title
    step_record.status = "COMPLETED"
    step_record.elapsed_ms = _elapsed_ms(step_started)


def _today_focus_rows(blocks: list[AgentUIBlock]) -> int:
    return sum(len(rows) for rows in (getattr(block, "rows", None) for block in blocks) if isinstance(rows, list))


def _model_failure_description(code: str | None) -> str:
    failure = root_failure_code(code)
    return f"模型提名失败：{root_failure_presentation(failure).title}（{failure.value}）"


def _elapsed_ms(started: float) -> int:
    return max(0, round((monotonic() - started) * 1000))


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


def _page_target(page: str | None) -> tuple[Any, Any] | None:
    if not page:
        return None
    from app.services.assistant.write_catalogue import PAGE_BY_KEY

    target = PAGE_BY_KEY.get(page)
    if target is None:
        return None
    from typing import cast

    from app.schemas.assistant_conversation import ConversationLink
    from app.services.assistant.write_catalogue import PageKey

    return target, ConversationLink(page=cast("PageKey", target.page), label=target.label)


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
    return any(token not in allowed for token in _NUMBER_RE.findall(text.replace(",", "")))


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


__all__ = ["QueryLoopRunner", "reanswer_actions"]
