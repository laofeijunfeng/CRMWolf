"""What a record still lacks before it can be confirmed: typed data only, in one default order."""

# ruff: noqa: RUF001

from datetime import datetime

from app.services.assistant.action_evidence import SourceSegment
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.quality_gate import QualityGateOutcome
from app.services.assistant.readiness import (
    TIME_GAP_MESSAGE,
    draft_gaps,
    next_action_gap,
    quality_gap,
    time_gap,
)
from app.services.assistant.time_reading import attach_reading_evidence
from tests.unit.assistant_fakes import reading, slot

ANCHOR = datetime(2026, 11, 26, 10, 0, 0)  # a Thursday
VAGUE = "过阵子再找尚老师"
VAGUE_QUESTION = "下次跟进时间“过阵子”无法确定为唯一日期，请补充具体日期。"


def _draft(text: str, *, next_action: str = "", status: str = "MISSING") -> TaskDraft:
    draft = TaskDraft()
    draft.source_segments = [text]
    draft.source_records = [SourceSegment(segment_id="seg_1", recorded_at=ANCHOR, text=text)]
    draft.next_action = DraftField(status=status, value=next_action)
    return draft


def _score(passed: bool, score: int = 82, question: str | None = None) -> QualityGateOutcome:
    return QualityGateOutcome(
        passed,
        score,
        "业务信息完整" if passed else "缺乏事实",
        None if passed else "content",
        question,
        {"score": score},
    )


def test_the_time_gap_comes_first_with_its_question_and_the_phrase_it_is_about() -> None:
    draft = _draft(VAGUE)
    attach_reading_evidence(draft, reading(next_follow_time=slot("过阵子", vague=True)), source_text=VAGUE)
    # The organizer found no next step; the time phrase on its own is not one.
    draft.next_action = DraftField(status="MISSING")

    gaps = draft_gaps(draft, _score(False, 45, "客户明确反馈了什么？"))

    assert [gap.field for gap in gaps] == ["next_follow_time", "content"]
    assert (gaps[0].kind, gaps[0].anchor, gaps[0].question) == ("FACT", "过阵子", VAGUE_QUESTION)
    assert (gaps[1].kind, gaps[1].question) == ("QUALITY", "客户明确反馈了什么？")
    assert TIME_GAP_MESSAGE == "仍需确认当前动作的时间信息。"


def test_a_failed_score_is_a_quality_gap_and_a_passed_score_is_no_gap() -> None:
    gap = quality_gap(_score(False, 52, "客户明确反馈了什么？"))
    assert gap is not None and (gap.field, gap.kind, gap.question) == ("content", "QUALITY", "客户明确反馈了什么？")
    assert quality_gap(_score(True)) is None


def test_next_action_is_optional_and_never_produces_a_gap() -> None:
    assert next_action_gap(_draft("聊了聊")) is None
    assert next_action_gap(_draft("聊了聊", next_action="发方案", status="ACCEPTED")) is None
    assert next_action_gap(_draft("聊了聊", status="EXPLICITLY_NONE")) is None
    assert draft_gaps(_draft("客户确认方案可行，预算已纳入Q4计划"), _score(True, 82)) == ()


def test_vague_time_still_produces_time_gap_even_without_next_action() -> None:
    text = "过阵子再联系"
    draft = _draft(text)
    attach_reading_evidence(draft, reading(next_follow_time=slot("过阵子", vague=True)), source_text=text)

    gaps = draft_gaps(draft, _score(True, 82))

    assert len(gaps) == 1
    assert (gaps[0].field, gaps[0].kind, gaps[0].anchor) == ("next_follow_time", "FACT", "过阵子")


def test_a_record_that_only_record_a_customer_promise_owes_no_next_step() -> None:
    text = "客户月底前给答复"
    draft = _draft(text)
    attach_reading_evidence(
        draft, reading(customer_commitment_time=[slot("月底前", "给答复", "客户", segment="LATE")]), source_text=text
    )

    assert next_action_gap(draft) is None


def test_a_complete_record_has_no_gap() -> None:
    text = "下周三找陈老师"
    draft = _draft(text, next_action="找陈老师", status="ACCEPTED")
    draft.next_follow_time = DraftField(status="ACCEPTED", value="2026-12-02")
    attach_reading_evidence(draft, reading(next_follow_time=slot("下周三", "找陈老师", day_offset=6)), source_text=text)

    assert time_gap(draft) is None
    assert draft_gaps(draft, _score(True)) == ()
