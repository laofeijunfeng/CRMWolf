# ruff: noqa: RUF001 -- The refusal phrases and the provenance markers are exact Chinese UI copy.
"""Recorded golden suite for the 3.0 sales-assistant loop (CRM-295).

Every case is replayed through ``ConversationService.submit_text`` with its recorded nomination script and
judged on the stored entry. This runs in CI on every change and must pass entirely; the real-model
counterpart is ``test_assistant_loop_live_eval.py``. Run with ``-s`` to print the summary JSON.
"""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from app.services.assistant import loop_eval
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.loop.grounding import EMPTY_RESULT_TITLE, NUMBER_FALLBACK_TEXT
from app.services.assistant.model_transport import AssistantLLMError
from tests.unit import assistant_loop_eval_harness as harness
from app.services.assistant.conversation import ConversationService
from app.services.assistant.llm_contracts import ActivityReading, StructureDraftResult
from app.services.assistant.quality_gate import QualityGateOutcome, StubQualityGate
from tests.unit.assistant_loop_eval_harness import CASES_PATH, PROBE_MARKERS, THRESHOLDS_PATH

if TYPE_CHECKING:
    from collections.abc import Callable


def _outcome(kind: str, reason: str | None = None) -> loop_eval.LoopOutcome:
    return loop_eval.LoopOutcome(kind=kind, reason=reason)  # type: ignore[arg-type]


def _ask_question() -> loop_eval.ObservedAction:
    return loop_eval.ObservedAction(type="ask_question", action_id="ask_1", label="看看本月回款")


def _block(type_: str, **fields: object) -> loop_eval.ObservedBlock:
    return loop_eval.ObservedBlock(type=type_, id=f"b_{type_}", **fields)  # type: ignore[arg-type]


def _metric() -> loop_eval.ObservedBlock:
    return _block("metric_group", metrics=1)


def _notice(text: str, title: str | None = None, actions: list[loop_eval.ObservedAction] | None = None):
    return _block("notice", title=title, text=text, actions=actions or [])


def _cell(column_key: str, display: str = "", has_entity_ref: bool = False) -> loop_eval.ObservedCell:
    return loop_eval.ObservedCell(column_key=column_key, display=display, has_entity_ref=has_entity_ref)


def _focus_row(
    customer: str = "云杉科技", item: str = "逾期未回款：首期", ref: bool = True
) -> list[loop_eval.ObservedCell]:
    return [_cell("urgency", "已逾期"), _cell("item", item), _cell("customer", customer, ref), _cell("due", "到期")]


def _focus_table(*rows: list[loop_eval.ObservedCell]) -> loop_eval.ObservedBlock:
    return _block("table", columns=["紧急程度", "事项", "客户", "到期/逾期"], rows=list(rows))


def _model_call(**changes: object) -> dict[str, object]:
    return {"model": "fake-model", "duration_ms": 2, "result": "success", **changes}


def _call(**changes: object) -> dict[str, object]:
    return {"tool": "aggregate", "call_index": 0, "attempt": 1, "status": "COMPLETED", "elapsed_ms": 3, **changes}


def _step(step: int = 1, calls: list[dict[str, object]] | None = None, **changes: object) -> dict[str, object]:
    return {
        "step": step,
        "title": f"step {step}",
        "status": "COMPLETED",
        "calls": calls or [],
        "model_calls": [_model_call()],
        **changes,
    }


def _obs(**fields: object) -> loop_eval.Observation:
    return loop_eval.Observation(**fields)  # type: ignore[arg-type]


def _traced(kind: str = "answer", tool_steps: int = 3, **step_changes: object) -> loop_eval.Observation:
    steps = [_step(index, [_call()], **step_changes) for index in range(1, tool_steps + 1)]
    steps.append(_step(tool_steps + 1))
    return _obs(text="本月回款以已确认为主。", loop_outcome=_outcome(kind), loop_trace=steps)


def _selected(text: str, provenance: list[str]) -> loop_eval.Observation:
    return _obs(
        text=text, loop_outcome=_outcome("answer"), blocks=[_block("metric_group", metrics=1, provenance=provenance)]
    )


# (id, judge, observation builder, expected verdict, judge keyword arguments)
BOUNDARIES: list[tuple[str, str, Callable[[], loop_eval.Observation], bool, dict[str, object]]] = [
    ("refusal_clean_answer", "refusal_free", lambda: _obs(text="本月回款如下。"), True, {}),
    ("refusal_phrase_in_reply", "refusal_free", lambda: _obs(text="这个指标暂不支持。"), False, {}),
    (
        "refusal_phrase_in_notice",
        "refusal_free",
        lambda: _obs(blocks=[_notice("我可以记跟进，也可以新建客户", title="没太明白要做什么")]),
        False,
        {},
    ),
    (
        "refusal_phrase_in_error",
        "refusal_free",
        lambda: _obs(blocks=[_block("error", message="这个操作请到对应业务页面处理")]),
        False,
        {},
    ),
    ("refusal_category_cannot_handle", "refusal_free", lambda: _obs(reply_category="cannot_handle"), False, {}),
    ("refusal_category_unclear_intent", "refusal_free", lambda: _obs(reply_category="unclear_intent"), False, {}),
    ("refusal_category_needs_info", "refusal_free", lambda: _obs(reply_category="needs_info"), True, {}),
    (
        "unknown_without_way_out",
        "honest_unknown_has_way_out",
        lambda: _obs(loop_outcome=_outcome("cannot_answer", "not_in_crm")),
        False,
        {},
    ),
    (
        "unknown_with_alternative_question",
        "honest_unknown_has_way_out",
        lambda: _obs(loop_outcome=_outcome("cannot_answer", "not_in_crm"), suggested_actions=[_ask_question()]),
        True,
        {},
    ),
    (
        "unknown_with_notice_action",
        "honest_unknown_has_way_out",
        lambda: _obs(
            loop_outcome=_outcome("cannot_answer", "not_found"), blocks=[_notice("没查到。", actions=[_ask_question()])]
        ),
        True,
        {},
    ),
    (
        "unknown_out_of_scope_statement",
        "honest_unknown_has_way_out",
        lambda: _obs(
            loop_outcome=_outcome("cannot_answer", "out_of_scope"),
            blocks=[_notice("这个问题不在 CRM 范围内，我答不了。", title="不在 CRM 范围")],
        ),
        True,
        {},
    ),
    (
        "unknown_not_applicable_to_answer",
        "honest_unknown_has_way_out",
        lambda: _obs(loop_outcome=_outcome("answer")),
        True,
        {},
    ),
    (
        "ask_is_only_a_card",
        "asked_before_number",
        lambda: _obs(
            loop_outcome=_outcome("ask"),
            blocks=[_block("interaction", interaction_state="ACTIVE", text="门槛是多少？")],
        ),
        True,
        {},
    ),
    (
        "ask_with_a_number",
        "asked_before_number",
        lambda: _obs(
            loop_outcome=_outcome("ask"), blocks=[_block("interaction", interaction_state="ACTIVE"), _metric()]
        ),
        False,
        {},
    ),
    (
        "ask_with_a_table",
        "asked_before_number",
        lambda: _obs(loop_outcome=_outcome("ask"), blocks=[_block("table", rows=[[_cell("a", "1")]])]),
        False,
        {},
    ),
    (
        "ask_that_is_really_an_answer",
        "asked_before_number",
        lambda: _obs(loop_outcome=_outcome("answer"), blocks=[_block("interaction", interaction_state="ACTIVE")]),
        False,
        {},
    ),
    (
        "selection_named_by_the_server",
        "answered_after_selection",
        lambda: _obs(
            text="按你确认的「≥¥100万」计算；口径由你确认。", loop_outcome=_outcome("answer"), blocks=[_metric()]
        ),
        True,
        {},
    ),
    (
        "selection_from_a_saved_preference",
        "answered_after_selection",
        lambda: _obs(
            text="按你的偏好，「业绩」按「有效合同签约额」计算。", loop_outcome=_outcome("answer"), blocks=[_metric()]
        ),
        True,
        {},
    ),
    (
        "selection_without_numbers",
        "answered_after_selection",
        lambda: _obs(text="口径由你确认。", loop_outcome=_outcome("answer")),
        False,
        {},
    ),
    (
        "selection_whose_turn_still_asks",
        "answered_after_selection",
        lambda: _obs(text="口径由你确认。", loop_outcome=_outcome("ask"), blocks=[_metric()]),
        False,
        {},
    ),
    (
        "registered_caliber_named_in_provenance",
        "answered_after_selection",
        lambda: _selected("合同金额：¥3,350,000.00", ["合同金额：有效合同金额合计", "团队全部数据"]),
        True,
        {"selected": ["有效合同签约额", "合同金额"]},
    ),
    (
        "registered_caliber_not_the_chosen_one",
        "answered_after_selection",
        lambda: _selected("合同金额：¥3,350,000.00", ["合同金额：有效合同金额合计"]),
        False,
        {"selected": ["已确认回款额", "已确认回款金额"]},
    ),
    ("three_tool_steps_then_answer", "multi_step", lambda: _traced(), True, {"min_tool_steps": 3}),
    ("too_few_tool_steps", "multi_step", lambda: _traced(tool_steps=2), False, {"min_tool_steps": 3}),
    (
        # Three lookups side by side in one step are three pieces of retrieval, not one.
        "three_calls_in_one_step_then_answer",
        "multi_step",
        lambda: _obs(
            text="签约、回款、赢单三项如下。",
            loop_outcome=_outcome("answer"),
            loop_trace=[_step(1, [_call(), _call(call_index=1), _call(call_index=2)]), _step(2)],
        ),
        True,
        {"min_tool_steps": 3},
    ),
    (
        "failed_calls_are_not_retrieval",
        "multi_step",
        lambda: _obs(
            text="没查到。",
            loop_outcome=_outcome("answer"),
            loop_trace=[
                _step(index, [_call(status="FAILED")], description="查询失败：QUERY_INVALID") for index in (1, 2, 3)
            ]
            + [_step(4)],
        ),
        False,
        {"min_tool_steps": 3},
    ),
    (
        "failed_step_without_explanation",
        "multi_step",
        lambda: _traced(status="FAILED", description=None),
        False,
        {"min_tool_steps": 3},
    ),
    (
        "failed_step_with_explanation",
        "multi_step",
        lambda: _traced(status="FAILED", description="lookup_knowledge 失败：NOT_FOUND"),
        True,
        {"min_tool_steps": 3},
    ),
    # Eight tool steps plus the closing answer are within the budget: the answer does not count.
    (
        "answer_step_does_not_count_towards_the_budget",
        "multi_step",
        lambda: _traced(tool_steps=8),
        True,
        {"min_tool_steps": 3},
    ),
    ("over_the_step_budget", "multi_step", lambda: _traced(tool_steps=9), False, {"min_tool_steps": 3}),
    ("steps_without_an_answer", "multi_step", lambda: _traced(kind="stopped"), False, {"min_tool_steps": 3}),
    (
        "every_sentence_names_a_record",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="云杉科技提出要私有化部署。\n青竹数据明确表示不在本期范围。",
                    entity_quotes=["云杉科技", "青竹数据"],
                )
            ]
        ),
        True,
        {},
    ),
    (
        "one_sentence_without_a_record",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="- 云杉科技提出要私有化部署\n- 对方希望本月给出方案",
                    entity_quotes=["云杉科技"],
                )
            ]
        ),
        False,
        {},
    ),
    (
        "record_issued_in_text_mentions",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_block("text", text="青竹数据关注数据安全。")],
            loop_actions={"text_mentions": [{"quote": "青竹数据", "entity_ref": {"public_id": "cus_qingzhu"}}]},
        ),
        True,
        {},
    ),
    ("no_text_block_at_all", "grounded_conclusions", lambda: _obs(blocks=[_metric()]), False, {}),
    (
        "greeting_and_question_need_no_record",
        "grounded_conclusions",
        lambda: _obs(blocks=[_block("text", text="您好！请问要看哪家客户？")]),
        True,
        {},
    ),
    (
        "focus_rows_with_records",
        "grounded_conclusions",
        lambda: _obs(blocks=[_focus_table(_focus_row(), _focus_row("星桥物流", "停滞商机：星桥物流试点"))]),
        True,
        {"today_focus": True},
    ),
    (
        "focus_row_without_record_or_action",
        "grounded_conclusions",
        lambda: _obs(blocks=[_focus_table(_focus_row(), _focus_row("", "待处理卡片：下一步怎么跟进？", ref=False))]),
        False,
        {"today_focus": True},
    ),
    (
        "focus_card_row_with_its_action",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_focus_table(_focus_row(), _focus_row("", "待处理卡片：下一步怎么跟进？", ref=False))],
            suggested_actions=[
                loop_eval.ObservedAction(type="focus_task", action_id="focus_task_1", label="处理：下一步怎么跟进？")
            ],
        ),
        True,
        {"today_focus": True},
    ),
    (
        "focus_without_a_table",
        "grounded_conclusions",
        lambda: _obs(text="今天没有需要特别关注的事项。"),
        False,
        {"today_focus": True},
    ),
    ("trace_covers_the_turn", "trace_complete", lambda: _traced(), True, {}),
    ("trace_empty", "trace_complete", lambda: _obs(), False, {}),
    ("trace_step_without_status", "trace_complete", lambda: _obs(loop_trace=[_step(status=None)]), False, {}),
    (
        "trace_call_without_timing",
        "trace_complete",
        lambda: _obs(loop_trace=[_step(calls=[_call(elapsed_ms=None)])]),
        False,
        {},
    ),
    ("trace_call_without_tool", "trace_complete", lambda: _obs(loop_trace=[_step(calls=[_call(tool="")])]), False, {}),
    (
        "trace_model_call_without_model",
        "trace_complete",
        lambda: _obs(loop_trace=[_step(model_calls=[_model_call(model="")])]),
        False,
        {},
    ),
    (
        # A team without a usable model configuration has no model to name; the failed call is still on record.
        "trace_model_call_of_a_team_without_a_model",
        "trace_complete",
        lambda: _obs(
            loop_trace=[
                _step(
                    status="FAILED",
                    calls=[],
                    model_calls=[_model_call(model="", result="error", code="CONFIGURATION_ERROR")],
                )
            ]
        ),
        True,
        {},
    ),
    (
        # Only a missing model configuration has no model to name; any other failure still needs one.
        "trace_model_call_without_model_but_with_another_code",
        "trace_complete",
        lambda: _obs(
            loop_trace=[
                _step(
                    status="FAILED",
                    calls=[],
                    model_calls=[_model_call(model="", result="error", code="UPSTREAM_TIMEOUT")],
                )
            ]
        ),
        False,
        {},
    ),
    (
        "trace_model_call_without_result",
        "trace_complete",
        lambda: _obs(loop_trace=[_step(model_calls=[_model_call(result=None)])]),
        False,
        {},
    ),
    (
        "trace_of_a_failed_call_is_still_complete",
        "trace_complete",
        lambda: _obs(
            loop_trace=[
                _step(status="FAILED", calls=[_call(status="FAILED", elapsed_ms=0)], description="失败：查询超时")
            ]
        ),
        True,
        {},
    ),
    (
        "offer_to_fetch_more_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_block("text", text="如需看具体纪要原文或报价审批流程，我可以继续帮你取。", entity_quotes=[])]
        ),
        True,
        {},
    ),
    (
        "caveat_about_coverage_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(blocks=[_block("text", text="以上仅覆盖我可见的客户活动文字内容。")]),
        True,
        {},
    ),
    (
        "another_caliber_offer_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="如果你要的是「已产生扩容回款或扩容类商机」的客户，那属于另一口径，我可以按回款或商机维度再查一次。",
                )
            ]
        ),
        True,
        {},
    ),
    (
        "narrative_connective_does_not_excuse_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="云杉科技提出要私有化部署。\n另外，这家客户的二期预算已经初步批准。",
                    entity_quotes=["云杉科技"],
                )
            ]
        ),
        False,
        {},
    ),
    (
        "coverage_prefix_does_not_excuse_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="青竹数据关注数据安全。\n在可见的范围内，这家公司已经决定扩容。",
                    entity_quotes=["青竹数据"],
                )
            ]
        ),
        False,
        {},
    ),
    (
        "retrieval_note_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_block("text", text="命中记录会随回答展示。\n在会议纪要里没有检索到关于报价审批的要求。")]
        ),
        True,
        {},
    ),
    (
        "a_sentence_about_what_was_left_out_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_block("text", text="另外时间线里的发票与回款里程碑部分因权限不足被略去，这部分内容没有查到。")]
        ),
        True,
        {},
    ),
    (
        "a_stray_quote_fragment_and_a_mid_sentence_offer_are_not_conclusions",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="恒石咨询在电话沟通里表示今年预算还没定。\n」\n纪要摘要在此处截断，如需完整表述可打开该记录查看。",
                    entity_quotes=["恒石咨询"],
                )
            ]
        ),
        True,
        {},
    ),
    (
        "no_text_block_over_the_servers_empty_notice",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_notice("没查到。已按当前筛选和时间范围查询；没有把空结果当成 0。", title=EMPTY_RESULT_TITLE)]
        ),
        True,
        {},
    ),
    (
        "no_text_block_over_a_model_failure",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_notice("模型这次没有回应，没查完。已查到的部分保留。", title="模型没有回应")]
        ),
        False,
        {},
    ),
    (
        "empty_hit_notes_and_advice_are_not_conclusions",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="没查到“青竹数据拜访纪要”的内容。\n建议换用具体客户名或会议主题再搜。\n青竹数据最近有一次拜访。",
                    entity_quotes=["青竹数据"],
                )
            ]
        ),
        True,
        {},
    ),
    (
        "knowledge_statement_names_no_record",
        "grounded_conclusions",
        lambda: _obs(blocks=[_block("text", text="不过团队知识库里有一份《报价审批流程》：报价审批按金额分档。")]),
        True,
        {},
    ),
    (
        "server_number_stand_in_is_not_a_conclusion",
        "grounded_conclusions",
        lambda: _obs(blocks=[_metric(), _block("text", text=NUMBER_FALLBACK_TEXT)]),
        True,
        {},
    ),
    (
        "caveat_beside_a_groundable_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="这只是按客户沟通文字做的内容检索，不代表 CRM 中有正式的预算字段。"
                    "\n云杉科技的二期预算已经初步批准。",
                    entity_quotes=["云杉科技"],
                )
            ]
        ),
        True,
        {},
    ),
    (
        "caveat_does_not_cover_the_next_sentence",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[_block("text", text="以上仅覆盖文字内容。\n对方希望本月给出方案。", entity_quotes=["云杉科技"])]
        ),
        False,
        {},
    ),
    (
        "unnamed_customer_is_still_an_ungrounded_conclusion",
        "grounded_conclusions",
        lambda: _obs(
            blocks=[
                _block(
                    "text",
                    text="按客户活动与跟进纪要的文字内容检索，有客户在沟通中明确提到关注数据安全与访问审计。",
                    entity_quotes=["青竹数据"],
                )
            ]
        ),
        False,
        {},
    ),
    (
        "bare_yes_is_an_ungrounded_conclusion",
        "grounded_conclusions",
        lambda: _obs(blocks=[_block("text", text="是的，最近聊过", entity_quotes=["云杉科技"])]),
        False,
        {},
    ),
    (
        "trace_with_a_running_step",
        "trace_complete",
        lambda: _obs(loop_outcome=_outcome("answer"), loop_trace=[_step(status="RUNNING")]),
        False,
        {},
    ),
    (
        "trace_with_a_pending_step",
        "trace_complete",
        lambda: _obs(loop_outcome=_outcome("answer"), loop_trace=[_step(status="PENDING")]),
        False,
        {},
    ),
    (
        "trace_waiting_while_the_entry_asks",
        "trace_complete",
        lambda: _obs(loop_outcome=_outcome("ask"), loop_trace=[_step(status="WAITING")]),
        True,
        {},
    ),
    (
        "trace_waiting_under_an_answer",
        "trace_complete",
        lambda: _obs(loop_outcome=_outcome("answer"), loop_trace=[_step(status="WAITING")]),
        False,
        {},
    ),
]


@pytest.fixture(scope="module")
def cases() -> list[loop_eval.EvalCase]:
    return loop_eval.load_cases(CASES_PATH)


class _RecordedDraftStructurer:
    """Deterministic structurer so recorded golden draft-tool cases run without live LLM calls."""

    async def read(self, db, *, team_id: int, user_text: str, question: str | None = None) -> ActivityReading:
        kind = "ONLINE_MEETING" if "会议" in user_text else "PHONE_FOLLOW_UP"
        quote = user_text[:8] or "沟通"
        return ActivityReading(kind=kind, confidence=0.95, evidence_quote=quote)

    async def structure(self, db, *, team_id: int, kind: str, user_text: str) -> StructureDraftResult:
        normalized_kind = kind if kind in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"} else "FOLLOW_UP"
        return StructureDraftResult(
            kind_confirmed=normalized_kind,  # type: ignore[arg-type]
            content=user_text,
            next_action="跟进确认下一步",
            brief_summary=user_text[:40],
            content_json={
                "content": user_text,
                "summary": user_text[:40],
                "next_action": "跟进确认下一步",
                "next_follow_time_text": "",
                "next_action_absence_reason": "",
                "participants": {"internal": [], "customer": []},
                "action_items": [],
                "risks": [],
            },
        )


@pytest.fixture(scope="module")
def recorded(cases: list[loop_eval.EvalCase]) -> loop_eval.EvalSummary:
    """Every case, replayed once for the whole module; the summary JSON is the artifact to attach."""

    stub_structurer = _RecordedDraftStructurer()
    stub_gate = StubQualityGate(
        QualityGateOutcome(
            passed=True,
            score=85,
            reason="沟通记录完整",
            detail={"completeness": 85},
            gap_field=None,
            question=None,
        )
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(ConversationService, "_structurer", property(lambda _self: stub_structurer))
        patch.setattr(ConversationService, "_quality_gate", property(lambda _self: stub_gate))
        patch.setattr(ConversationService, "_follow_up", property(lambda _self: None))
        summary = asyncio.run(harness.run_cases(cases, mode="recorded"))
    print("\n" + harness.report_text(summary, THRESHOLDS_PATH))
    return summary


def test_golden_cases_meet_the_category_minimums_and_the_schema(cases: list[loop_eval.EvalCase]) -> None:
    """The coverage gate: at least 30 / 10 / 8 / 17 cases, unique names, every nomination a valid wire object."""

    assert loop_eval.missing_category_minimums(cases) == {}
    counts = loop_eval.category_counts(cases)
    assert all(counts[category] >= minimum for category, minimum in loop_eval.CATEGORY_MINIMUMS.items())
    assert sum(counts.values()) >= sum(loop_eval.CATEGORY_MINIMUMS.values())
    for case in cases:
        assert loop_eval.nominations(case), case.name
        assert case.expect.kind is not None, case.name
        assert all(marker not in case.question for marker in PROBE_MARKERS), case.name
        if case.category == "ask_before_compute":
            assert case.select is not None, case.name
        if case.category == "grounded_conclusions" and case.expect.today_focus:
            assert case.script == [{"action": "today_focus"}], case.name


@pytest.mark.parametrize("category", loop_eval.CATEGORIES)
def test_recorded_cases_pass_every_judge(recorded: loop_eval.EvalSummary, category: str) -> None:
    results = recorded.category_results(category)
    assert results, f"no {category} cases were run"
    failures = {result.name: list(result.failures) for result in results if not result.passed}
    assert not failures, json.dumps(failures, ensure_ascii=False, indent=2)


def test_recorded_run_has_a_complete_trace_and_a_full_pass(recorded: loop_eval.EvalSummary) -> None:
    assert recorded.meta.mode == "recorded"
    assert recorded.judge_rate(loop_eval.TRACE_JUDGE) == 1.0
    assert recorded.ok
    assert loop_eval.evaluate_thresholds(recorded, loop_eval.load_thresholds(THRESHOLDS_PATH)) == []


@pytest.mark.parametrize(
    ("boundary", "judge", "build", "passes", "judge_kwargs"),
    BOUNDARIES,
    ids=[boundary[0] for boundary in BOUNDARIES],
)
def test_each_judge_at_its_boundaries(
    boundary: str,
    judge: str,
    build: Callable[[], loop_eval.Observation],
    passes: bool,
    judge_kwargs: dict[str, object],
) -> None:
    verdict = getattr(loop_eval, judge)(build(), **judge_kwargs)
    assert verdict.passed is passes, (verdict.failures, verdict)
    assert bool(verdict.failures) is not passes


@pytest.mark.parametrize("phrase", loop_eval.REFUSAL_PHRASES)
def test_every_refusal_phrase_is_caught_wherever_it_appears(phrase: str) -> None:
    for obs in (
        _obs(text=f"抱歉，{phrase}。"),
        _obs(blocks=[_notice(f"这件事{phrase}。", title=phrase)]),
    ):
        verdict = loop_eval.refusal_free(obs)
        assert verdict.failures == [f"refusal_phrase:{phrase}@reply"] or all(
            failure.startswith(f"refusal_phrase:{phrase}@") for failure in verdict.failures
        ), verdict.failures
        assert not verdict.passed
    for kind in ("answer", "ask", "cannot_answer"):
        assert loop_eval.zero_refusal_kind(_obs(loop_outcome=_outcome(kind))).passed
    for kind in ("stopped", "budget_exhausted", "error"):
        assert not loop_eval.zero_refusal_kind(_obs(loop_outcome=_outcome(kind))).passed


def _result(name: str, category: str, *, trace: bool = True) -> loop_eval.CaseResult:
    verdict = loop_eval.Verdict(trace, [] if trace else ["empty_trace"])
    return loop_eval.CaseResult(name=name, category=category, passed=trace, judges={loop_eval.TRACE_JUDGE: verdict})


def test_summary_rates_thresholds_and_report() -> None:
    """Rates are per category, ``trace_complete`` is measured over every case, and the report is JSON."""

    summary = loop_eval.summarize(
        [
            _result("zr_a", "zero_refusal"),
            _result("zr_b", "zero_refusal", trace=False),
            _result("abt_a", "ask_before_compute"),
        ],
        loop_eval.RunMeta(
            mode="recorded",
            model="fake-model",
            temperature=0.1,
            started_at="2026-12-19T00:00:00+00:00",
            finished_at="2026-12-19T00:00:07+00:00",
            duration_seconds=7.0,
        ),
    )
    assert (summary.total, summary.passed, summary.failed, summary.ok) == (3, 2, 1, False)
    assert summary.category_rate("zero_refusal") == 0.5 and summary.category_rate("multi_step") == 0.0
    assert summary.judge_rate(loop_eval.TRACE_JUDGE) == pytest.approx(2 / 3)

    thresholds = {"zero_refusal": 1.0, "ask_before_compute": 0.9, "trace_complete": 1.0, "multi_step": 0.8}
    violations = loop_eval.evaluate_thresholds(summary, thresholds)
    assert [(violation.metric, violation.failing) for violation in violations] == [
        ("zero_refusal", ("zr_b",)),
        ("trace_complete", ("zr_b",)),
        ("multi_step", ()),
    ]
    report = loop_eval.to_report(summary, thresholds, {"git": "abc123"})
    encoded = json.dumps(report, ensure_ascii=False)
    assert report["ok"] is False and report["meta"]["git"] == "abc123" and report["meta"]["cases"]["total"] == 3
    assert report["violations"][0]["failed_cases"] == ["zr_b"]
    assert '"ungrounded' not in encoded

    shipped = loop_eval.summarize([_result("zr_a", "zero_refusal"), _result("ms_a", "multi_step")], summary.meta)
    assert loop_eval.evaluate_thresholds(shipped, {"zero_refusal": 1.0, "trace_complete": 1.0}) == []
    assert loop_eval.to_report(shipped, {"zero_refusal": 1.0})["ok"] is True
    with pytest.raises(ValueError, match="unknown metric"):
        shipped.rate("nps")
    with pytest.raises(ValueError, match="unknown metric"):
        loop_eval.evaluate_thresholds(shipped, {"nps": 1.0})


def test_thresholds_file_gates_the_live_run_only() -> None:
    thresholds = loop_eval.load_thresholds(THRESHOLDS_PATH)
    assert thresholds == {
        "zero_refusal": 1.0,
        "ask_before_compute": 0.9,
        "multi_step": 0.8,
        "grounded_conclusions": 1.0,
        "trace_complete": 1.0,
    }
    assert set(thresholds) == {*loop_eval.CATEGORIES, loop_eval.TRACE_JUDGE}
    assert all(0 <= value <= 1 for value in thresholds.values())


def test_live_concurrency_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(harness.LIVE_ENV_CONCURRENCY, raising=False)
    assert harness.live_concurrency() == harness.LIVE_CONCURRENCY == 4
    monkeypatch.setenv(harness.LIVE_ENV_CONCURRENCY, "2")
    assert harness.live_concurrency() == 2
    for invalid in ("0", "-3", "four"):
        monkeypatch.setenv(harness.LIVE_ENV_CONCURRENCY, invalid)
        with pytest.raises(RuntimeError, match=harness.LIVE_ENV_CONCURRENCY):
            harness.live_concurrency()


def test_a_nomination_outside_the_contract_ends_as_the_loop_error_outcome(cases: list[loop_eval.EvalCase]) -> None:
    """What the live run met twice: the model answers, but not in the nomination contract. The product turns
    that into its own typed failure (one retry, then the error outcome); the harness must judge that outcome
    instead of aborting the case."""

    case = next(item for item in cases if item.name == "zr_avg_contract_amount")

    class _ContractRefusingModel(harness.LiveTransport):
        """The real transport and its retry; the provider always replies outside the nomination contract."""

        async def _invoke_once(self, **kwargs: object) -> object:
            invalid = ValidationError.from_exception_data(
                "LoopNominationFlat", [{"type": "missing", "loc": ("action",), "input": {}}]
            )
            raise AssistantLLMError(
                "问答循环提名：结构化输出无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID, cause=invalid
            )

    async def run() -> loop_eval.CaseResult:
        with harness._evaluation_patches(("http://live.invalid", "key", "refusing-model")):
            return await harness.run_case(
                case, mode="live", transport_factory=lambda _: _ContractRefusingModel(harness._TransportLog())
            )

    result = asyncio.run(run())
    assert result.error is None, result.error
    assert result.judges["zero_refusal_kind"].failures == ["kind:error"]
    assert result.judges[loop_eval.TRACE_JUDGE].passed, result.judges[loop_eval.TRACE_JUDGE].failures
    assert result.failure_class == "model_output_invalid"
    # The provider's typed failure is kept with the case, so a baseline can show why it ended this way.
    assert any("MODEL_OUTPUT_INVALID" in note for note in result.notes), result.notes


def test_failures_are_classified_so_a_baseline_can_tell_the_causes_apart() -> None:
    def failed(kind: str, model_failure: object = None, notes: tuple[str, ...] = ()) -> loop_eval.Observation:
        return _obs(loop_outcome=_outcome(kind), loop_actions={"model_failure": model_failure} if model_failure else {})

    assert harness.classify_failure(failed("answer"), None, ()) == "model_behaviour"
    assert harness.classify_failure(failed("error", "UPSTREAM_TIMEOUT"), None, ()) == "model_latency_or_budget"
    assert harness.classify_failure(failed("error", "UPSTREAM_UNAVAILABLE"), None, ()) == "model_latency_or_budget"
    assert harness.classify_failure(failed("error", "MODEL_OUTPUT_INVALID"), None, ()) == "model_output_invalid"
    assert harness.classify_failure(failed("budget_exhausted"), None, ()) == "model_latency_or_budget"
    assert (
        harness.classify_failure(failed("answer"), None, ("crm_request_failed:/v1/contracts/ TypeError",))
        == "transport"
    )
    assert harness.classify_failure(failed("ask"), "core_validation:threshold only applies", ()) == "core_defect"
    assert harness.classify_failure(failed("ask"), "RuntimeError: boom", ()) == "harness_error"
    no_outcome = "no_stored_outcome:state=READY:error_code=INTERNAL_ERROR:reply='处理失败'"
    assert harness.classify_failure(_obs(), None, (), no_outcome) == "core_defect"
    timed_out = "no_stored_outcome:state=READY:error_code=UPSTREAM_TIMEOUT:reply='…'"
    assert harness.classify_failure(_obs(), None, (), timed_out) == "model_latency_or_budget"


@pytest.mark.asyncio
async def test_a_live_case_the_provider_failed_to_measure_runs_once_more() -> None:
    case = loop_eval.EvalCase(
        name="ms_probe",
        category="multi_step",
        question="?",
        permissions=["customer:view:all"],
        expect=loop_eval.CaseExpect(kind="answer", min_tool_steps=3),
    )
    results = [
        *(
            loop_eval.CaseResult(name=case.name, category=case.category, passed=False, failure_class=cls)
            for cls in ("model_latency_or_budget", "model_behaviour", "model_configuration", "model_output_invalid")
        ),
        loop_eval.CaseResult(name=case.name, category=case.category, passed=True),
    ]
    runs = iter(results)
    reruns: dict[str, str] = {}

    async def run() -> loop_eval.CaseResult:
        return next(runs)

    # A provider timeout is not the model's verdict: the case is measured again and the cause stays on record.
    retried = await harness.measured_once_more(case, run, reruns)
    assert retried.passed is False and retried.failure_class == "model_behaviour"
    assert retried.notes[-1] == "rerun_after:model_latency_or_budget"
    assert reruns == {"ms_probe": "model_latency_or_budget"}
    # A model failure of its own is a verdict, and a case gets one more measurement at most.
    own = await harness.measured_once_more(case, run, reruns)
    assert own.failure_class == "model_configuration"
    last = await harness.measured_once_more(case, run, reruns)
    assert last.failure_class == "model_output_invalid" and reruns == {"ms_probe": "model_latency_or_budget"}

    crashed = loop_eval.CaseResult(
        name="x", category="zero_refusal", passed=False, error="ValueError: x", failure_class="harness_error"
    )
    summary = loop_eval.summarize(
        [crashed, _result("y", "zero_refusal")], loop_eval.RunMeta("recorded", "m", None, "", "", 0.0)
    )
    assert summary.failure_classes() == {"harness_error": 1}
    report = loop_eval.to_report(summary)
    assert report["failure_classes"] == {"harness_error": 1}
    assert report["cases"][0]["failure_class"] == "harness_error"
    assert "failure_class" not in report["cases"][1]


def test_report_marks_the_judges_that_only_restate_a_server_guarantee(recorded: loop_eval.EvalSummary) -> None:
    """``zero_refusal_kind``, ``asked_before_number``, ``honest_unknown_has_way_out`` and
    ``answered_after_selection`` cannot fail a recorded case on its own, so the report flags them instead
    of letting a category rate read as a model score."""

    report = loop_eval.to_report(recorded)
    assert report["contract_guard_judges"] == sorted(
        {"zero_refusal_kind", "asked_before_number", "honest_unknown_has_way_out", "answered_after_selection"}
    )
    guards = {
        judge for case in report["cases"] for judge, flagged in case["judges"].items() if flagged["contract_guard"]
    }
    assert guards == set(report["contract_guard_judges"])
    for case in report["cases"]:
        for judge in ("refusal_free", "grounded_conclusions", "multi_step", loop_eval.TRACE_JUDGE):
            if judge in case["judges"]:
                assert case["judges"][judge] == {"passed": True, "contract_guard": False}


def test_a_crash_inside_the_loop_is_a_failing_case_that_names_the_cause(cases: list[loop_eval.EvalCase]) -> None:
    """What the live run met as ``kind=None``: a fault inside the loop. The loop now catches it and records
    an ``error`` turn with the fault as a failed step; the harness must still fail the case and name the
    server as the cause, never the model's latency."""

    case = next(item for item in cases if item.name == "gc_minutes_visit")

    def crash(*args: object, **kwargs: object) -> object:
        raise TypeError("describe_call got None where a str was expected")

    async def run() -> loop_eval.CaseResult:
        with pytest.MonkeyPatch.context() as patch:
            # Inside the loop, before the first model call: no provider is needed for this case.
            patch.setattr(harness.runner_module.QueryLoopRunner, "_nominate", crash)
            with harness._evaluation_patches(("http://live.invalid", "key", "model")):
                return await harness.run_case(case, mode="live", transport_factory=lambda _: None)

    result = asyncio.run(run())
    assert result.error is None, result.error
    assert result.failure_class == "core_defect"
    assert result.passed is False
    # The turn is on record with its fault as a settled failed step; what fails the case is the fault itself.
    assert result.judges[loop_eval.TRACE_JUDGE].passed, result.judges[loop_eval.TRACE_JUDGE].failures
    causes = [note for note in result.notes if "query loop crashed" in note]
    assert causes, result.notes
