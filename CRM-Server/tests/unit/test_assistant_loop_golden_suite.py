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

from app.services.assistant import loop_eval
from tests.unit import assistant_loop_eval_harness as harness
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
    ("over_the_step_budget", "multi_step", lambda: _traced(tool_steps=8), False, {"min_tool_steps": 3}),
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
]


@pytest.fixture(scope="module")
def cases() -> list[loop_eval.EvalCase]:
    return loop_eval.load_cases(CASES_PATH)


@pytest.fixture(scope="module")
def recorded(cases: list[loop_eval.EvalCase]) -> loop_eval.EvalSummary:
    """Every case, replayed once for the whole module; the summary JSON is the artifact to attach."""

    summary = asyncio.run(harness.run_cases(cases, mode="recorded"))
    print("\n" + harness.report_text(summary, THRESHOLDS_PATH))
    return summary


def test_golden_cases_meet_the_category_minimums_and_the_schema(cases: list[loop_eval.EvalCase]) -> None:
    """The coverage gate: at least 30 / 10 / 8 / 17 cases, unique names, every nomination a valid wire object."""

    assert loop_eval.missing_category_minimums(cases) == {}
    assert sum(loop_eval.category_counts(cases).values()) == sum(loop_eval.CATEGORY_MINIMUMS.values())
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
    for kind in ("answer", "ask", "cannot_answer", "handoff_write", "answer_wait"):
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
