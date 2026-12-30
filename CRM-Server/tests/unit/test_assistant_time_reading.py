"""The model reads the kind and the three times of a logged communication once; the server verifies and computes."""

# ruff: noqa: RUF001

from datetime import datetime

import pytest

from app.services.assistant import llm as llm_module
from app.services.assistant.action_evidence import SourceSegment
from app.services.assistant.contracts import TaskDraft
from app.services.assistant.llm import AssistantLLM
from app.services.assistant.llm_contracts import ActivityReading, KindDecision, TimeSlotReading
from app.services.assistant.temporal_evidence import (
    confirmation_time_labels,
    resolved_sales_follow_up,
    temporal_waiting,
)
from app.services.assistant.time_reading import attach_reading_evidence, is_bare_time_answer, read_time_answer
from app.utils import time as business_time

ANCHOR = datetime(2026, 12, 23, 10, 0, 0)  # a Wednesday


def _draft(*texts: str) -> TaskDraft:
    draft = TaskDraft()
    draft.source_segments = list(texts)
    draft.source_records = [
        SourceSegment(segment_id=f"seg_{index}", recorded_at=ANCHOR, text=text) for index, text in enumerate(texts, 1)
    ]
    return draft


def _mentions(draft: TaskDraft) -> list[dict]:
    return draft.content_json["temporal_evidence"]["mentions"]


def test_three_read_times_become_evidence_with_server_computed_dates() -> None:
    text = "昨天下午和青竹数据开了线上会，下周三再发报价，客户承诺 12月29号前给反馈"
    draft = _draft(text)
    reading = ActivityReading(
        kind="ONLINE_MEETING",
        communication_time=TimeSlotReading(raw_text="昨天下午", day_offset=-1),
        next_follow_time=TimeSlotReading(raw_text="下周三", week_offset=1, weekday=3, action_text="再发报价"),
        customer_commitment_time=[
            TimeSlotReading(raw_text="12月29号前", month=12, day=29, action_text="给反馈")
        ],
    )

    attach_reading_evidence(draft, reading, source_text=text)

    communication, follow_up, commitment = _mentions(draft)
    assert (communication["role"], follow_up["role"], commitment["role"]) == (
        "COMMUNICATION_TIME", "SALES_FOLLOW_UP", "CUSTOMER_COMMITMENT"
    )
    assert communication["resolved_at"] == "2026-12-22T00:00:00" and communication["communication_time"] is True
    assert text[communication["quote_start"] : communication["quote_end"]] == "昨天下午"
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 30), "DATE")
    assert text[follow_up["quote_start"] : follow_up["quote_end"]] == "下周三"
    assert [item["resolved_on"] for item in draft.content_json["customer_commitments"]] == ["2026-12-29"]
    actions = draft.content_json["temporal_evidence"]["actions"]
    assert sorted((item["owner_role"], item["action_text"]) for item in actions) == [
        ("CUSTOMER", "给反馈"),
        ("SALES", "再发报价"),
    ]
    assert temporal_waiting(draft) is None


def test_the_commitment_line_reads_as_one_sentence_however_wide_the_quote_is() -> None:
    text = "客户承诺 12 月 30 日前给出评审结论"
    draft = _draft(text)
    # The model quoted the whole clause as the time and named only the act: the card must not say it twice.
    reading = ActivityReading(
        kind="ONLINE_MEETING",
        customer_commitment_time=[
            TimeSlotReading(raw_text=text, month=12, day=30, action_text="给出评审结论", owner_text="客户")
        ],
    )
    attach_reading_evidence(draft, reading, source_text=text)
    wide = draft.content_json["customer_commitments"][0]["text"]

    narrow = _draft("客户承诺 12月29号前给反馈")
    attach_reading_evidence(
        narrow,
        ActivityReading(
            kind="ONLINE_MEETING",
            customer_commitment_time=[
                TimeSlotReading(raw_text="12月29号前", month=12, day=29, action_text="给反馈", owner_text="客户")
            ],
        ),
        source_text="客户承诺 12月29号前给反馈",
    )
    short = narrow.content_json["customer_commitments"][0]["text"]

    assert wide == "客户承诺 12 月 30 日前给出评审结论。"
    assert short == "客户预计12月29号前给反馈。"


def test_a_time_that_cannot_pin_a_day_asks_for_it_instead_of_guessing() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft = _draft(text)
    reading = ActivityReading(
        kind="WECHAT_FOLLOW_UP",
        communication_time=TimeSlotReading(raw_text="刚", day_offset=0),
        next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True, action_text="再联系"),
    )

    attach_reading_evidence(draft, reading, source_text=text)

    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    question = temporal_waiting(draft)
    assert question is not None and question["reason"] == "DATE" and question["time_role"] == "SALES_FOLLOW_UP"
    assert "过阵子" in question["prompt"]


def test_a_time_quote_that_is_not_in_the_sentence_is_not_taken() -> None:
    text = "今天和云杉科技通了电话"
    draft = _draft(text)
    reading = ActivityReading(
        kind="PHONE_FOLLOW_UP",
        communication_time=TimeSlotReading(raw_text="今天", day_offset=0),
        # The model rewrote the sentence: nothing in it says 下周五.
        next_follow_time=TimeSlotReading(raw_text="下周五", week_offset=1, weekday=5, action_text="发方案"),
    )

    attach_reading_evidence(draft, reading, source_text=text)

    follow_up = _mentions(draft)[1]
    assert follow_up["raw_text"] == "下周五" and follow_up["resolution_status"] == "UNRESOLVED"
    assert follow_up["ambiguity_reason"] == "QUOTE" and follow_up["resolved_at"] is None
    assert temporal_waiting(draft)["reason"] == "DATE"



def test_a_time_quote_with_minor_punctuation_or_space_diff_aligns_verbatim_within_one_segment() -> None:
    text = "刚刚电话沟通，我方“下周三”发送正式报价单。"
    draft = _draft(text)
    reading = ActivityReading(
        kind="PHONE_FOLLOW_UP",
        next_follow_time=TimeSlotReading(
            raw_text='我方 "下周三" 发送正式报价单',
            week_offset=1,
            weekday=3,
            action_text="发送正式报价单",
        ),
    )

    attach_reading_evidence(draft, reading, source_text=text)

    follow_up = _mentions(draft)[0]
    assert follow_up["resolution_status"] == "RESOLVED"
    assert follow_up["raw_text"] == "我方“下周三”发送正式报价单"
    assert text[follow_up["quote_start"] : follow_up["quote_end"]] == "我方“下周三”发送正式报价单"
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 30), "DATE")
    assert temporal_waiting(draft) is None

def test_a_follow_up_date_far_in_the_past_is_a_misread_unless_the_phrase_states_its_year() -> None:
    text = "12月15日寄的样品他们已经收到，1月5号去厂里看测试结果"
    draft = _draft(text)
    # 「1月5号」 said in December: a follow-up eleven months in the past is a misread, so the owner is asked,
    # whether or not the model filled in a year of its own.
    reading = ActivityReading(
        kind="OTHER_FOLLOW_UP",
        next_follow_time=TimeSlotReading(raw_text="1月5号", year=2026, month=1, day=5, action_text="去厂里看测试结果"),
    )
    attach_reading_evidence(draft, reading, source_text=text)
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert temporal_waiting(draft)["reason"] == "DATE"

    stated = "去年 2025 年 12 月 20 日寄的样品他们已经收到，2026 年 1 月 5 号去厂里看测试结果"
    dated = _draft(stated)
    attach_reading_evidence(
        dated,
        ActivityReading(
            kind="OTHER_FOLLOW_UP",
            next_follow_time=TimeSlotReading(
                raw_text="2026 年 1 月 5 号", year=2026, month=1, day=5, action_text="去厂里看测试结果"
            ),
        ),
        source_text=stated,
    )
    # A phrase that states its year says what it says: the date is taken as read, not second-guessed.
    assert resolved_sales_follow_up(dated) == (datetime(2026, 1, 5), "DATE")
    assert temporal_waiting(dated) is None


def test_a_period_word_in_the_clock_slot_does_not_invalidate_the_date() -> None:
    text = "周四上午给河南双汇的吴师傅回个电话"
    draft = _draft(text)
    reading = ActivityReading(
        kind="PHONE_FOLLOW_UP",
        next_follow_time=TimeSlotReading(
            raw_text="周四上午", week_offset=0, weekday=4, clock="上午", action_text="回个电话"
        ),
    )

    attach_reading_evidence(draft, reading, source_text=text)

    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 24), "DATE")
    assert temporal_waiting(draft) is None


def test_one_phrase_in_two_slots_binds_both_mentions_without_quoting_wrongly() -> None:
    text = "上上周给河南双汇发的报价还没回复，今天再催一次。"
    draft = _draft(text)
    reading = ActivityReading(
        kind="OTHER_FOLLOW_UP",
        communication_time=TimeSlotReading(raw_text="今天", day_offset=0),
        next_follow_time=TimeSlotReading(raw_text="今天", action_text="再催一次", day_offset=0),
    )

    attach_reading_evidence(draft, reading, source_text=text)

    mentions = _mentions(draft)
    assert sorted(item["role"] for item in mentions) == ["COMMUNICATION_TIME", "SALES_FOLLOW_UP"]
    assert all(item["resolution_status"] == "RESOLVED" for item in mentions)
    assert len({item["mention_id"] for item in mentions}) == 2
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 23), "DATE")


def test_a_past_month_day_belongs_to_this_year() -> None:
    text = "12月20号和青竹数据的李总通过电话"
    draft = _draft(text)
    reading = ActivityReading(
        kind="PHONE_FOLLOW_UP", communication_time=TimeSlotReading(raw_text="12月20号", month=12, day=20)
    )

    attach_reading_evidence(draft, reading, source_text=text)

    assert _mentions(draft)[0]["resolved_at"] == "2026-12-20T00:00:00"


def test_an_empty_reading_leaves_no_time_evidence_and_asks_nothing() -> None:
    draft = _draft("云杉科技提了定制开发需求")
    attach_reading_evidence(draft, ActivityReading(kind="OTHER_FOLLOW_UP"), source_text="云杉科技提了定制开发需求")

    assert _mentions(draft) == [] and temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_each_quote_binds_to_the_source_record_that_contains_it() -> None:
    first, second = "今天上午和云杉科技开了线上会", "补充：客户承诺周五前给反馈"
    draft = _draft(first, second)
    reading = ActivityReading(
        kind="ONLINE_MEETING",
        communication_time=TimeSlotReading(raw_text="今天上午", day_offset=0),
        customer_commitment_time=[
            TimeSlotReading(raw_text="周五前", week_offset=0, weekday=5, action_text="给反馈")
        ],
    )

    attach_reading_evidence(draft, reading, source_text=f"{first}\n{second}")

    communication, commitment = _mentions(draft)
    assert communication["source_segment_id"] == "seg_1" and commitment["source_segment_id"] == "seg_2"
    assert second[commitment["quote_start"] : commitment["quote_end"]] == "周五前"


def test_the_reading_carries_the_kind_decision() -> None:
    reading = ActivityReading(
        kind="PHONE_FOLLOW_UP", confidence=0.9, evidence_quote="打了电话", channels=["PHONE_FOLLOW_UP"]
    )

    decision = reading.decision()

    assert isinstance(decision, KindDecision)
    assert (decision.kind, decision.confidence, decision.evidence_quote, decision.channels) == (
        "PHONE_FOLLOW_UP", 0.9, "打了电话", ["PHONE_FOLLOW_UP"]
    )


class _Runtime:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls: list[dict] = []

    async def ainvoke_structured(self, **kwargs):
        self.calls.append(kwargs)
        return self.payload


@pytest.mark.asyncio
async def test_the_model_is_asked_for_the_kind_and_the_three_times_in_one_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_module, "team_model_credentials", lambda db, team_id: ("host", "key", "model"))
    monkeypatch.setattr(llm_module, "team_output_mode", lambda db, team_id: "json_object")
    monkeypatch.setattr(llm_module, "team_disable_thinking", lambda db, team_id: False)
    runtime = _Runtime(
        {"kind": "PHONE_FOLLOW_UP", "confidence": 0.9, "communication_time": {"raw_text": "今天上午", "day_offset": 0}}
    )

    reading = await AssistantLLM(runtime=runtime).read_activity(  # type: ignore[arg-type]
        None, team_id=1, user_text="今天上午和云杉科技打了电话"
    )

    assert len(runtime.calls) == 1
    system_prompt, user_prompt = runtime.calls[0]["system_prompt"], runtime.calls[0]["user_prompt"]
    assert "三类时间" in system_prompt and "temporal_mentions" not in system_prompt
    assert business_time.business_today().strftime("%Y年%m月%d日") in user_prompt
    assert "今天上午和云杉科技打了电话" in user_prompt
    assert reading.kind == "PHONE_FOLLOW_UP"
    assert reading.communication_time == TimeSlotReading(raw_text="今天上午", day_offset=0)
    assert reading.next_follow_time == TimeSlotReading() and reading.customer_commitment_time == []


class _Answerer:
    """A structurer that answers any read with one reading and records what it was asked."""

    def __init__(self, reading: ActivityReading) -> None:
        self.reading = reading
        self.calls: list[tuple[str, str | None]] = []

    async def read(self, db, *, team_id, user_text, question=None):
        self.calls.append((user_text, question))
        return self.reading


def _asked(text: str, reading: ActivityReading) -> tuple[TaskDraft, str]:
    """A record whose vague follow-up time made the server ask; returns (draft, the asked mention id)."""

    draft = _draft(text)
    attach_reading_evidence(draft, reading, source_text=text)
    question = temporal_waiting(draft)
    assert question is not None and question["reason"] == "DATE"
    return draft, str(question["mention_id"])


def _answered(draft: TaskDraft, answer: str) -> None:
    draft.source_segments.append(answer)
    draft.source_records.append(
        SourceSegment(segment_id=f"seg_{len(draft.source_records) + 1}", recorded_at=ANCHOR, text=answer)
    )


@pytest.mark.asyncio
async def test_an_answer_is_read_as_the_answer_to_the_question_and_fills_the_asked_time() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text,
        ActivityReading(
            kind="WECHAT_FOLLOW_UP",
            # No act was named, so the next step is the vague phrase itself.
            next_follow_time=TimeSlotReading(raw_text="过阵子再联系", vague=True),
        ),
    )
    _answered(draft, "那就12月26日")
    model = _Answerer(
        ActivityReading(kind="UNCLEAR", next_follow_time=TimeSlotReading(raw_text="12月26日", month=12, day=26))
    )

    gap, slot = await read_time_answer(
        None, model, draft, team_id=1, target_id=target, question="下次跟进时间无法确定", text="那就12月26日"
    )

    assert gap is None and slot is not None and slot.raw_text == "12月26日"
    assert model.calls == [("那就12月26日", "下次跟进时间无法确定")]
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 26), "DATE")
    # The owner's answer is accepted as said, and the next step now says the answered date instead of the vague phrase.
    assert draft.next_follow_time.status == "ACCEPTED" and draft.next_follow_time.value == "12月26日"
    assert "过阵子" not in (draft.next_action.value or "") and "12月26日" in (draft.next_action.value or "")
    answered = next(
        item for item in _mentions(draft) if item["state"] == "ACTIVE" and item["role"] == "SALES_FOLLOW_UP"
    )
    assert answered["correction_of"] == target and answered["source_segment_id"] == "seg_2"


@pytest.mark.asyncio
async def test_a_typed_date_needs_no_model_call() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text,
        ActivityReading(kind="WECHAT_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True)),
    )
    _answered(draft, "2026-12-26 15:00")

    gap, slot = await read_time_answer(
        None, None, draft, team_id=1, target_id=target, question="哪天？", text="2026-12-26 15:00"
    )

    assert gap is None and slot is not None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 26, 15, 0), "DATETIME")


@pytest.mark.asyncio
async def test_an_answer_without_a_time_keeps_the_question() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text,
        ActivityReading(kind="WECHAT_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True)),
    )
    _answered(draft, "我还没想好")
    model = _Answerer(ActivityReading(kind="UNCLEAR"))

    gap, slot = await read_time_answer(
        None, model, draft, team_id=1, target_id=target, question="哪天？", text="我还没想好"
    )

    assert gap == "UNRECOGNIZED" and slot is None
    question = temporal_waiting(draft)
    assert question is not None and "未识别到具体日期" in question["prompt"]


@pytest.mark.asyncio
async def test_an_answer_that_is_still_vague_asks_again_about_the_new_phrase() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text,
        ActivityReading(kind="WECHAT_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True)),
    )
    _answered(draft, "月底吧")
    model = _Answerer(ActivityReading(kind="UNCLEAR", next_follow_time=TimeSlotReading(raw_text="月底", vague=True)))

    gap, slot = await read_time_answer(
        None, model, draft, team_id=1, target_id=target, question="哪天？", text="月底吧"
    )

    assert gap == "DATE" and slot is not None
    question = temporal_waiting(draft)
    assert question is not None and "月底" in question["prompt"] and question["reason"] == "DATE"
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


@pytest.mark.asyncio
async def test_an_answer_for_a_customer_promise_dates_that_promise_only() -> None:
    text = "今天在微信上和星桥物流的张工聊了，客户下周内部评审，我们 12 月 29 日前发方案"
    draft = _draft(text)
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="WECHAT_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=29, action_text="发方案"),
            customer_commitment_time=[
                TimeSlotReading(raw_text="下周", week_offset=1, vague=True, action_text="内部评审", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    question = temporal_waiting(draft)
    assert question is not None and question["time_role"] == "CUSTOMER_COMMITMENT"
    _answered(draft, "12月26日评审")
    model = _Answerer(
        ActivityReading(
            kind="UNCLEAR",
            customer_commitment_time=[
                TimeSlotReading(raw_text="12月26日", month=12, day=26, action_text="评审", owner_text="客户")
            ],
        )
    )

    gap, _ = await read_time_answer(
        None,
        model,
        draft,
        team_id=1,
        target_id=str(question["mention_id"]),
        question=question["prompt"],
        text="12月26日评审",
    )

    assert gap is None and temporal_waiting(draft) is None
    assert draft.content_json["customer_commitments"][0]["resolved_on"] == "2026-12-26"
    # The sales follow-up keeps its own date: an answer about the promise is not a change of the next step.
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 29), "DATE")


def test_a_reply_is_bare_when_it_says_nothing_but_the_time() -> None:
    assert is_bare_time_answer("12月26日。", TimeSlotReading(raw_text="12月26日"))
    assert is_bare_time_answer(" 2026-12-26 ", TimeSlotReading(raw_text="2026-12-26"))
    assert not is_bare_time_answer("12月26日，客户法务一起参加", TimeSlotReading(raw_text="12月26日"))


@pytest.mark.asyncio
async def test_a_typed_answer_is_said_on_the_card_the_way_dates_are_said() -> None:
    text = "今天在微信上和星桥物流的张工聊了，客户下周内部评审"
    draft = _draft(text)
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="WECHAT_FOLLOW_UP",
            customer_commitment_time=[
                TimeSlotReading(raw_text="下周", vague=True, action_text="内部评审", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    question = temporal_waiting(draft)
    assert question is not None
    _answered(draft, "2026-12-26 14:30")

    gap, _ = await read_time_answer(
        None,
        None,
        draft,
        team_id=1,
        target_id=str(question["mention_id"]),
        question=question["prompt"],
        text="2026-12-26 14:30",
    )

    assert gap is None
    assert draft.content_json["customer_commitments"][0]["text"] == "客户预计12月26日 14:30内部评审。"


@pytest.mark.asyncio
async def test_an_answer_that_the_date_is_not_fixed_keeps_the_time_and_stops_asking() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text, ActivityReading(kind="WECHAT_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True))
    )
    _answered(draft, "还没定")
    model = _Answerer(ActivityReading(kind="UNCLEAR", undated=True))

    gap, slot = await read_time_answer(
        None, model, draft, team_id=1, target_id=target, question="哪天？", text="还没定"
    )

    assert (gap, slot) == (None, None)
    assert temporal_waiting(draft) is None
    assert draft.next_follow_time.status == "EXPLICITLY_NONE"
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    settled = next(item for item in _mentions(draft) if item["state"] == "ACTIVE" and item["role"] == "SALES_FOLLOW_UP")
    assert settled["resolution_status"] == "EXPLICITLY_NONE" and settled["correction_of"] == target


@pytest.mark.asyncio
async def test_a_promise_whose_date_is_not_fixed_is_said_so_on_the_card_and_a_reread_does_not_ask_again() -> None:
    text = "今天在微信上和星桥物流的张工聊了，客户下周内部评审，我们 12 月 29 日前发方案"
    draft = _draft(text)
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="WECHAT_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=29, action_text="发方案"),
            customer_commitment_time=[
                TimeSlotReading(raw_text="下周", week_offset=1, vague=True, action_text="内部评审", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    question = temporal_waiting(draft)
    assert question is not None and question["time_role"] == "CUSTOMER_COMMITMENT"
    _answered(draft, "具体哪天还没定")
    model = _Answerer(ActivityReading(kind="UNCLEAR", undated=True))

    gap, slot = await read_time_answer(
        None,
        model,
        draft,
        team_id=1,
        target_id=str(question["mention_id"]),
        question=question["prompt"],
        text="具体哪天还没定",
    )

    assert (gap, slot) == (None, None) and temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 29), "DATE")
    assert confirmation_time_labels(draft.content_json)[0] == "客户预计下周内部评审（具体日期待定）"
    # A later supplement reads the whole source again: the promise the owner ruled out is not asked about again.
    _answered(draft, "方案里会附上报价")
    attach_reading_evidence(
        draft,
        ActivityReading(
            kind="WECHAT_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=29, action_text="发方案"),
            customer_commitment_time=[
                TimeSlotReading(raw_text="下周", week_offset=1, vague=True, action_text="内部评审", owner_text="客户")
            ],
        ),
        source_text=text,
    )
    assert temporal_waiting(draft) is None


@pytest.mark.asyncio
async def test_a_question_asked_again_says_the_date_may_be_unfixed() -> None:
    text = "刚和星桥物流的王经理微信沟通，过阵子再联系"
    draft, target = _asked(
        text, ActivityReading(kind="WECHAT_FOLLOW_UP", next_follow_time=TimeSlotReading(raw_text="过阵子", vague=True))
    )
    _answered(draft, "聊得还行")
    model = _Answerer(ActivityReading(kind="UNCLEAR"))

    gap, slot = await read_time_answer(
        None, model, draft, team_id=1, target_id=target, question="哪天？", text="聊得还行"
    )

    again = temporal_waiting(draft)
    assert (gap, slot) == ("UNRECOGNIZED", None)
    assert again is not None and "还没定的话" in again["prompt"]
