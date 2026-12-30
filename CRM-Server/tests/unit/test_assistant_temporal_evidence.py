"""The stored time evidence: calendar arithmetic over typed fields, the bundle, the card lines and one time question.

The times themselves are read by the model (``test_assistant_time_reading``); these tests start from a reading.
"""
# ruff: noqa: RUF001

from datetime import date, datetime

import pytest

from app.services.assistant.action_evidence import SourceSegment
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ActivityReading, TimeSlotReading
from app.services.assistant.temporal_evidence import (
    TemporalContractError,
    TemporalFields,
    apply_temporal_choice,
    commitment_only,
    compute_temporal,
    confirmation_time_labels,
    locate_quote,
    match_temporal_choice_id,
    resolved_sales_follow_up,
    retire_sales_follow_up,
    temporal_waiting,
)
from app.services.assistant.time_reading import attach_reading_evidence

ANCHOR = datetime(2026, 11, 26, 10, 0, 0)  # a Thursday
TODAY = date(2026, 11, 26)


def _draft(*texts: str) -> TaskDraft:
    draft = TaskDraft()
    draft.source_segments = list(texts)
    draft.source_records = [
        SourceSegment(segment_id=f"seg_{index}", recorded_at=ANCHOR, text=text) for index, text in enumerate(texts, 1)
    ]
    return draft


# ---------------------------------------------------------------- calendar arithmetic


def test_compute_temporal_resolves_segments_and_clocks() -> None:
    early = compute_temporal(TemporalFields(month=3, segment="EARLY"), ANCHOR)
    assert early is not None and early.status == "RESOLVED" and early.granularity == "MONTH_SEGMENT"
    assert (early.year, early.month, early.segment) == (2027, 3, "EARLY")

    whole = compute_temporal(TemporalFields(month=12, segment="WHOLE_MONTH"), ANCHOR)
    assert whole is not None and whole.status == "RESOLVED" and whole.granularity == "FULL_MONTH"
    assert (whole.year, whole.month, whole.segment) == (2026, 12, None)

    with_clock = compute_temporal(TemporalFields(day_offset=3, clock="14:30"), ANCHOR)
    assert with_clock is not None and with_clock.status == "RESOLVED" and with_clock.granularity == "DATETIME"
    assert with_clock.resolved_date == date(2026, 11, 29) and with_clock.clock == (14, 30)

    seg_clock = compute_temporal(TemporalFields(month=12, segment="MID", clock="10:00"), ANCHOR)
    assert seg_clock is not None and seg_clock.status == "UNRESOLVED" and seg_clock.ambiguity_reason == "DATE"


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"year_offset": 1, "month": 2, "day": 26}, date(2027, 2, 26)),
        ({"week_offset": 2, "weekday": 3}, date(2026, 12, 9)),
        ({"day_offset": 3}, date(2026, 11, 29)),
        ({"month": 2, "day": 26}, date(2027, 2, 26)),  # February has passed this year: next year
        ({"month": 12, "day": 5}, date(2026, 12, 5)),
        ({"month_offset": 1, "day": 5}, date(2026, 12, 5)),
        ({"month": 11, "segment": "LATE"}, None),  # a month part resolves to a month, never to a day
        ({"week_offset": -1, "weekday": 1}, date(2026, 11, 16)),
    ],
)
def test_compute_temporal_resolves_each_way_of_naming_a_day(fields: dict[str, object], expected: date | None) -> None:
    computed = compute_temporal(TemporalFields(**fields), ANCHOR)  # type: ignore[arg-type]
    assert computed is not None and computed.status == "RESOLVED"
    if expected is None:
        # 「11月底」 with no day: the month part of the named month, to no single day.
        assert computed.granularity == "MONTH_SEGMENT" and computed.resolved_date is None
        assert (computed.year, computed.month, computed.segment) == (2026, 11, "LATE")
        return
    assert computed.granularity == "DATE"
    assert computed.resolved_date == expected


def test_a_month_day_of_an_event_that_already_happened_is_this_year() -> None:
    # Said on December 24th: 「12月5号」 is six days ago, not a date next year.
    december = datetime(2026, 12, 24, 10)
    ahead = compute_temporal(TemporalFields(month=12, day=5), december)
    past = compute_temporal(TemporalFields(month=12, day=5), december, already_happened=True)
    assert ahead is not None and ahead.resolved_date == date(2027, 12, 5)
    assert past is not None and past.resolved_date == date(2026, 12, 5)
    # With a year stated, the event time makes no difference.
    dated = compute_temporal(TemporalFields(year=2026, month=12, day=5), december, already_happened=True)
    assert dated is not None and dated.resolved_date == date(2026, 12, 5)


def test_a_day_period_in_the_clock_slot_is_not_a_clock_and_digits_must_be_a_valid_clock() -> None:
    morning = compute_temporal(TemporalFields(week_offset=0, weekday=4, clock="上午"), ANCHOR)
    assert morning is not None and morning.status == "RESOLVED" and morning.granularity == "DATE"
    afternoon = compute_temporal(TemporalFields(day_offset=1, clock="下午三点半"), ANCHOR)
    assert afternoon is not None and afternoon.status == "RESOLVED" and afternoon.granularity == "DATE"
    broken = compute_temporal(TemporalFields(day_offset=1, clock="25:00"), ANCHOR)
    assert broken is not None and broken.status == "INVALID_DATE"


def test_an_impossible_day_is_an_invalid_date_and_a_vague_time_resolves_nothing() -> None:
    impossible = compute_temporal(TemporalFields(month=2, day=30), ANCHOR)
    assert impossible is not None and impossible.status == "INVALID_DATE"
    assert compute_temporal(TemporalFields(month=13, day=1), ANCHOR) is not None  # UNRESOLVED month, never a date
    vague = compute_temporal(TemporalFields(vague=True, week_offset=1), ANCHOR)
    assert vague is not None and vague.status == "UNRESOLVED"
    assert compute_temporal(TemporalFields(), ANCHOR) is None


# ---------------------------------------------------------------- quote binding


def test_locate_quote_binds_the_nearest_unused_occurrence_inside_the_text() -> None:
    text = "周五联系张总，周五再联系李总"
    used: set[int] = set()
    assert locate_quote(text, None, None, "周五", None, TemporalContractError, "missing", used=used) == (0, 2)
    assert locate_quote(text, None, None, "周五", None, TemporalContractError, "missing", used=used) == (7, 9)
    assert locate_quote(text, 8, 9, "周五", None, TemporalContractError, "missing") == (7, 9)
    with pytest.raises(TemporalContractError):
        locate_quote(text, None, None, "周六", None, TemporalContractError, "missing")


# ---------------------------------------------------------------- the one time question


def test_a_vague_follow_up_asks_about_it_and_an_impossible_date_asks_for_a_valid_one() -> None:
    vague = _draft("过阵子再找尚老师")
    attach_reading_evidence(
        vague,
        ActivityReading(kind="OTHER_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True)),
        source_text="过阵子再找尚老师",
    )
    question = temporal_waiting(vague)
    assert question is not None and question["reason"] == "DATE" and question["time_role"] == "SALES_FOLLOW_UP"
    assert question["prompt"] == "下次跟进时间“过阵子”无法确定为唯一日期，请补充具体日期。"
    assert resolved_sales_follow_up(vague) == (None, "UNKNOWN")

    impossible = _draft("2月30号再找尚老师")
    attach_reading_evidence(
        impossible,
        ActivityReading(kind="OTHER_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="2月30号", month=2, day=30)),
        source_text="2月30号再找尚老师",
    )
    question = temporal_waiting(impossible)
    assert question is not None and question["gap"] == "INVALID_DATE"
    assert question["prompt"] == "下次跟进时间“2月30号”不是有效日期，请补充具体日期。"


def test_the_sales_question_comes_first_and_a_promise_is_asked_about_by_its_role() -> None:
    text = "客户月底前给答复，我们过阵子再联系"
    draft = _draft(text)
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="OTHER_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True, action_text="再联系"),
            customer_commitment_time=[
                TimeSlotReading(raw_text="月底前", vague=True, action_text="给答复", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    first = temporal_waiting(draft)
    assert first is not None and first["time_role"] == "SALES_FOLLOW_UP" and "过阵子" in first["prompt"]

    resolved = _draft(text)
    attach_reading_evidence(
        resolved,
        ActivityReading(
            kind="OTHER_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="月底前", segment="LATE", action_text="再联系"),
            customer_commitment_time=[
                TimeSlotReading(raw_text="月底前", vague=True, action_text="给答复", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    second = temporal_waiting(resolved)
    assert second is not None and second["time_role"] == "CUSTOMER_COMMITMENT"
    assert second["prompt"].startswith("客户承诺的“月底前”")


def test_with_two_next_steps_the_owner_chooses_one_and_the_other_stays() -> None:
    draft = _draft("下周三找陈老师，下个月 5 号给客户发报价")
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="OTHER_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="下周三", week_offset=1, weekday=3, action_text="找陈老师"),
        ),
        source_text="下周三找陈老师，下个月 5 号给客户发报价",
    )
    bundle = draft.content_json["temporal_evidence"]
    bundle["actions"].append(
        {
            **bundle["actions"][0],
            "action_id": "act_quote",
            "action_text": "给客户发报价",
            "evidence_quote": "下个月 5 号",
            "quote_start": 7,
            "quote_end": 14,
        }
    )
    bundle["mentions"].append(
        {
            **bundle["mentions"][0],
            "mention_id": "tm_quote",
            "raw_text": "下个月 5 号",
            "action_id": "act_quote",
            "quote_start": 7,
            "quote_end": 14,
            "resolved_at": "2026-12-05T00:00:00",
        }
    )
    for item in bundle["actions"]:
        item["temporal_mention_id"] = "tm_quote" if item["action_id"] == "act_quote" else item["temporal_mention_id"]

    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "PRIMARY"
    labels = [item["label"] for item in waiting["candidates"]]
    assert labels == ["找陈老师（2026-12-02）", "给客户发报价（2026-12-05）"]
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert match_temporal_choice_id(waiting["candidates"], "给 客户发报价（2026-12-05）") == "primary:act_quote"

    apply_temporal_choice(draft, "primary:act_quote")
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")
    assert [item["state"] for item in draft.content_json["temporal_evidence"]["actions"]] == ["ACTIVE", "ACTIVE"]

    with pytest.raises(TemporalContractError):
        apply_temporal_choice(draft, "primary:act_unknown")


def test_a_next_step_time_that_was_answered_is_not_superseded_by_a_vague_reread() -> None:
    # Kept here for the bundle contract: a retired evidence is never evidence again.
    draft = _draft("我们下周三再找尚老师")
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="OTHER_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="下周三", week_offset=1, weekday=3),
        ),
        source_text="我们下周三再找尚老师",
    )
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 2), "DATE")

    retire_sales_follow_up(draft)

    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert not commitment_only(draft)


# ---------------------------------------------------------------- card lines


def test_card_lines_name_a_whole_month_a_fuzzy_time_a_day_or_a_moment() -> None:
    def labels(reading: ActivityReading, text: str) -> tuple[str | None, str | None]:
        draft = _draft(text)
        attach_reading_evidence(draft, reading, source_text=text)
        return confirmation_time_labels(draft.content_json)

    whole = labels(
        ActivityReading(
            kind="ONLINE_MEETING",
            next_follow_time=TimeSlotReading(raw_text="11月15号", month=11, day=15, action_text="发报价"),
            customer_commitment_time=[TimeSlotReading(raw_text="11月份", month=11, action_text="完成评估")],
        ),
        "客户11月份完成评估，我们11月15号发报价",
    )
    assert whole == ("11月份完成评估（整月，未确定具体日期）", "11月15号")

    fuzzy = labels(
        ActivityReading(
            kind="ONLINE_MEETING",
            next_follow_time=TimeSlotReading(raw_text="11月底", month=11, segment="LATE", action_text="发报价"),
        ),
        "我们11月底发报价",
    )
    assert fuzzy == (None, "11月底（模糊时间，未确定具体日期）")

    moment = labels(
        ActivityReading(
            kind="ONLINE_MEETING",
            next_follow_time=TimeSlotReading(
                raw_text="周五下午三点", week_offset=0, weekday=5, clock="15:00", action_text="开会"
            ),
        ),
        "周五下午三点开会",
    )
    assert moment == (None, "周五下午三点")


def test_the_next_step_on_the_draft_is_the_read_act_and_its_time() -> None:
    text = "今天给河南双汇的张工打了电话，我们 12 月 29 日前把方案发过去。"
    draft = _draft(text)
    draft.next_action = DraftField(status="CANDIDATE", value="模型写的下一步")
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="PHONE_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=29, action_text="把方案发过去"),
        ),
        source_text=text,
    )
    assert draft.next_action.value == "把方案发过去"
    assert draft.next_follow_time.value == "12 月 29 日前"
    assert draft.content_json["next_follow_time_text"] == "12 月 29 日前"
    assert draft.content_json["sales_follow_up_text"] == "下一步：把方案发过去（12月29号）。"


# ---------------------------------------------------------------- acts the model read


def test_action_quotes_are_bound_with_normalization_and_drop_unmatched_under_scheme_a() -> None:
    from app.services.assistant.llm_contracts import ModelDraftAction
    from app.services.assistant.temporal_evidence import bind_action_quotes

    text = "小李准备报价；李四准备报价；后续版本更新按“我方发新镜像+更新工具更新”执行"
    first = ModelDraftAction(
        action_ref="a",
        owner_role="SALES",
        action_text="准备报价",
        action_status="PLANNED",
        evidence_quote="小李准备报价",
    )
    second = ModelDraftAction(
        action_ref="b",
        owner_role="SALES",
        owner_text="李四",
        action_text="准备报价",
        action_status="PLANNED",
        evidence_quote="准备报价",
    )
    punct_drift = ModelDraftAction(
        action_ref="p",
        owner_role="SALES",
        action_text="更新版本",
        action_status="PLANNED",
        evidence_quote='后续版本更新按"我方发新镜像 + 更新工具更新"执行',
    )
    invented = ModelDraftAction(
        action_ref="c", owner_role="SALES", action_text="演示", action_status="PLANNED", evidence_quote="安排演示"
    )
    punct_only = ModelDraftAction(
        action_ref="d", owner_role="SALES", action_text="空", action_status="PLANNED", evidence_quote="；“”"
    )

    bound = bind_action_quotes(text, [first, second, punct_drift, invented, punct_only])

    assert [(item.action_ref, item.quote_start, item.quote_end) for item in bound] == [
        ("a", 0, 6),
        ("b", 9, 13),
        ("p", 14, len(text)),
    ]
    # Normalized match rewrites evidence_quote to exact verbatim source slice.
    assert bound[2].evidence_quote == "后续版本更新按“我方发新镜像+更新工具更新”执行"
    assert text[bound[2].quote_start : bound[2].quote_end] == bound[2].evidence_quote
    # Paraphrased / punctuation-only quotes drop individually instead of failing the draft.
    assert bind_action_quotes(text, [invented, punct_only]) == []


def test_tolerant_quote_match_preserves_index_mapping_when_unicode_lower_expands() -> None:
    from app.services.assistant.temporal_evidence import locate_quote_tolerant

    # U+0130 ('İ') expands to two code points ('i\u0307') under str.lower().
    text = "\u0130stanbul 项目同步：后续按“我方发新镜像+更新工具更新”执行。"
    matched = locate_quote_tolerant(text, '后续按"我方发新镜像 + 更新工具更新"执行')
    assert matched is not None
    seg_idx, start, end, normalized = matched
    assert seg_idx == 0 and normalized is True
    assert text[start:end] == "后续按“我方发新镜像+更新工具更新”执行"
