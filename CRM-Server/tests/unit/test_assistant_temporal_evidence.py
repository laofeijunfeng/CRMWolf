"""Temporal evidence separates customer commitments from sales follow-up dates."""

# ruff: noqa: RUF001

from __future__ import annotations

from datetime import datetime

import pytest

from app.services.assistant.action_evidence import SourceSegment
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ModelDraftAction, ModelTemporalMention
from app.services.assistant.temporal_evidence import (
    ActionContractError,
    TemporalContractError,
    apply_temporal_answer,
    apply_temporal_choice,
    attach_model_evidence,
    attach_source_evidence,
    find_time_spans,
    project_draft,
    resolved_sales_follow_up,
    temporal_answer_target,
    temporal_waiting,
    validate_temporal_quotes,
)

ANCHOR = datetime(2026, 10, 27, 15, 0)
EXAMPLE = (
    "今天找通力电梯的研发经理叶老师确认部署服务器的准备情况，"
    "叶老师反馈本月底会完成；等 30 号再找叶老师确认下服务器的准备情况"
)


def _draft(text: str) -> TaskDraft:
    return TaskDraft(
        content=DraftField(status="CANDIDATE", value=text),
        content_json={"content": text},
        source_segments=[text],
    )


def _attach(text: str, anchor: datetime = ANCHOR, *, action_text: str = "联系叶老师") -> TaskDraft:
    spans = find_time_spans(text)
    mentions = []
    actions = []
    for index, span in enumerate(spans):
        mentions.append(
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": span.kind,
                "role": "OTHER",
                "owner": "",
                "action_ref": f"a{index}",
                "confidence": 0.9,
            }
        )
        actions.append(
            {
                "action_ref": f"a{index}",
                "owner_role": "SALES",
                "owner_text": "我",
                "action_text": action_text if span.kind != "MONTH_SEGMENT" else "完成部署服务器准备",
                "action_status": "PLANNED",
                "evidence_quote": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
            }
        )
    draft = _draft(text)
    attach_model_evidence(
        draft, segment_id="seg_test", segment_text=text, anchor=anchor, mentions=mentions, actions=actions
    )
    return draft


def test_example_keeps_month_end_out_of_sales_follow_up_and_asks_which_month() -> None:
    draft = _attach(EXAMPLE, action_text="联系叶老师，确认部署服务器的准备情况")
    mentions = {item["raw_text"]: item for item in draft.content_json["temporal_evidence"]["mentions"]}
    assert mentions["本月底"]["role"] == "CUSTOMER_COMMITMENT"
    assert mentions["本月底"]["kind"] == "MONTH_SEGMENT"
    assert mentions["本月底"]["resolved_at"] is None
    assert mentions["本月底"]["granularity"] == "MONTH_SEGMENT"
    assert mentions["本月底"]["segment"] == "LATE"
    assert (mentions["本月底"]["year"], mentions["本月底"]["month"], mentions["本月底"]["day"]) == (2026, 10, None)
    assert mentions["30 号"]["role"] == "SALES_FOLLOW_UP"
    assert mentions["30 号"]["resolution_status"] == "AMBIGUOUS"
    assert draft.content_json["customer_commitments"][0]["text"] == "叶老师预计本月底完成部署服务器准备。"
    assert "2026-10-31" not in (draft.next_follow_time.value or "")
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["reason"] == "STATUS"
    apply_temporal_choice(
        draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(":completed"))
    )
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "MONTH"
    apply_temporal_choice(draft, waiting["candidates"][0]["id"])
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 10, 30), "DATE")
    assert resolved.hour == 0


def test_month_end_alone_keeps_an_empty_sales_time() -> None:
    draft = _attach("叶老师反馈本月底会完成")
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert draft.next_follow_time.status == "MISSING"
    assert draft.content_json["customer_commitments"][0]["resolved_on"] is None
    assert draft.content_json["customer_commitments"][0]["granularity"] == "MONTH_SEGMENT"


def test_bare_day_with_one_future_month_confirms_as_date() -> None:
    draft = _attach("30号联系叶老师", datetime(2026, 10, 31, 9))
    assert temporal_waiting(draft) is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 30), "DATE")
    assert "未指定具体时刻" in draft.content_json["temporal_notices"][0]


def test_explicit_month_and_relative_month_do_not_ask_again() -> None:
    next_month = _attach("下个月30号联系叶老师")
    named = _attach("10月30号联系叶老师")
    assert temporal_waiting(next_month) is None
    assert temporal_waiting(named) is None
    assert resolved_sales_follow_up(next_month)[0] == datetime(2026, 11, 30)
    assert resolved_sales_follow_up(named)[0] == datetime(2026, 10, 30)


def test_vague_month_end_stays_ambiguous() -> None:
    draft = _attach("月底左右联系叶老师")
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    apply_temporal_choice(draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(":sales")))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE" and waiting["candidates"] == []
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_correction_keeps_only_the_replacement_active() -> None:
    draft = _attach("我下周三联系，改为下周五", datetime(2026, 10, 8, 23, 59))
    mentions = draft.content_json["temporal_evidence"]["mentions"]
    assert [(item["raw_text"], item["state"]) for item in mentions] == [("下周三", "SUPERSEDED"), ("下周五", "ACTIVE")]
    assert resolved_sales_follow_up(draft)[0] == datetime(2026, 10, 16)


def test_two_actions_keep_two_spans() -> None:
    text = "我下周三发方案，李工下周五给报价"
    draft = _attach(text, datetime(2026, 10, 8, 23, 59))
    mentions = draft.content_json["temporal_evidence"]["mentions"]
    assert len(mentions) == 2
    assert {item["raw_text"] for item in mentions} == {"下周三", "下周五"}
    assert all(item["state"] == "ACTIVE" for item in mentions)


def test_customer_date_does_not_authorize_an_undated_sales_action() -> None:
    text = "叶老师本月底会完成准备，我再联系叶老师"
    draft = _attach(text)
    sales = resolved_sales_follow_up(draft)
    assert sales == (None, "UNKNOWN")
    assert draft.content_json["customer_commitments"][0]["resolved_on"] is None
    assert draft.content_json["customer_commitments"][0]["granularity"] == "MONTH_SEGMENT"


def test_illegal_span_is_a_contract_failure() -> None:
    draft = _draft("本月底完成")
    with pytest.raises(TemporalContractError):
        attach_model_evidence(
            draft,
            segment_id="seg_test",
            segment_text="本月底完成",
            anchor=ANCHOR,
            mentions=[
                {
                    "raw_text": "下周五",
                    "quote_start": 0,
                    "quote_end": 3,
                    "kind": "RELATIVE_WEEKDAY",
                    "role": "SALES_FOLLOW_UP",
                    "action_ref": "",
                    "confidence": 1,
                }
            ],
            actions=[],
        )


def test_server_still_builds_time_evidence_when_model_omits_quotes() -> None:
    validate_temporal_quotes(EXAMPLE, [])
    draft = _draft(EXAMPLE)
    attach_model_evidence(draft, segment_id="seg_omitted", segment_text=EXAMPLE, anchor=ANCHOR, mentions=[], actions=[])
    stored = draft.content_json["temporal_evidence"]["mentions"]
    assert [item["raw_text"] for item in stored] == ["今天", "本月底", "30 号"]
    assert temporal_waiting(draft) is not None


def test_choice_id_from_outside_the_waiting_set_is_rejected() -> None:
    draft = _attach(EXAMPLE)
    with pytest.raises(TemporalContractError):
        apply_temporal_choice(draft, "tm_missing:0")


def test_public_model_instances_are_accepted() -> None:
    text = "叶老师反馈本月底会完成"
    span = find_time_spans(text)[0]
    mention = ModelTemporalMention(
        raw_text=span.raw_text,
        quote_start=span.start,
        quote_end=span.end,
        kind=span.kind,
        role="CUSTOMER_COMMITMENT",
        owner="叶老师",
        action_ref="c1",
        confidence=0.9,
    )
    action = ModelDraftAction(
        action_ref="c1",
        owner_role="CUSTOMER",
        owner_text="叶老师",
        action_text="完成",
        action_status="COMMITTED",
        evidence_quote="会完成",
        quote_start=text.find("会完成"),
        quote_end=text.find("会完成") + len("会完成"),
    )
    validate_temporal_quotes(text, [mention])
    draft = _draft(text)
    attach_model_evidence(
        draft,
        segment_id="seg_test",
        segment_text=text,
        anchor=ANCHOR,
        mentions=[mention],
        actions=[action],
    )
    stored = draft.content_json["temporal_evidence"]["mentions"]
    assert stored[0]["raw_text"] == "本月底"
    assert stored[0]["role"] == "CUSTOMER_COMMITMENT"


def test_extra_mention_field_is_rejected() -> None:
    text = "叶老师反馈本月底会完成"
    span = find_time_spans(text)[0]
    mention = {
        "raw_text": span.raw_text,
        "quote_start": span.start,
        "quote_end": span.end,
        "kind": span.kind,
        "role": "CUSTOMER_COMMITMENT",
        "iso_date": "2026-10-31",
    }
    with pytest.raises(TemporalContractError, match="illegal temporal mention"):
        validate_temporal_quotes(text, [mention])


def test_action_quote_miss_is_an_action_contract_error() -> None:
    text = "叶老师会完成准备"
    draft = _draft(text)
    with pytest.raises(ActionContractError, match="action quote is not in the source"):
        attach_model_evidence(
            draft,
            segment_id="seg_test",
            segment_text=text,
            anchor=ANCHOR,
            mentions=[],
            actions=[
                ModelDraftAction(
                    action_ref="a1",
                    owner_role="CUSTOMER",
                    owner_text="叶老师",
                    action_text="完成准备",
                    action_status="COMMITTED",
                    evidence_quote="不在原文",
                    quote_start=0,
                    quote_end=4,
                )
            ],
        )


FUTURES = (
    "今天微信联系了上海期货信息技术有限公司的代理商商务左总对齐合同和发票方面的情况，"
    "目前合同已经走完盖章流程，左总反馈发票今天可以开具，预计11月份可以完成付款；"
    "11月15号跟进付款方面的情况"
)


def _span(raw, start, end, kind, role, ref, owner=""):
    return {
        "raw_text": raw,
        "quote_start": start,
        "quote_end": end,
        "kind": kind,
        "role": role,
        "owner": owner,
        "action_ref": ref,
        "confidence": 0.9,
    }


def _futures_mentions(*, month_kind: str = "UNKNOWN") -> list[dict[str, object]]:
    return [
        _span("今天", 0, 2, "RELATIVE_DAY", "SALES_FOLLOW_UP", "a1"),
        _span("今天", 59, 61, "RELATIVE_DAY", "CUSTOMER_COMMITMENT", "a3", "左总"),
        _span("11月份", 68, 72, month_kind, "CUSTOMER_COMMITMENT", "a4", "左总"),
        _span("11月15号", 79, 85, "MONTH_DAY", "SALES_FOLLOW_UP", "a5"),
    ]


def _act(ref, role, text, status, start, end, owner=""):
    return {
        "action_ref": ref,
        "owner_role": role,
        "owner_text": owner,
        "action_text": text,
        "action_status": status,
        "evidence_quote": FUTURES[start:end],
        "quote_start": start,
        "quote_end": end,
    }


def _futures_actions() -> list[dict[str, object]]:
    return [
        _act("a1", "SALES", "微信联系对齐合同和发票", "COMPLETED", 0, 39),
        _act("a3", "CUSTOMER", "发票今天可以开具", "COMMITTED", 53, 65, "左总"),
        _act("a4", "CUSTOMER", "预计11月份可以完成付款", "PLANNED", 66, 78, "左总"),
        _act("a5", "SALES", "11月15号跟进付款方面的情况", "PLANNED", 79, 94),
    ]


def test_digit_month_is_a_span_and_does_not_swallow_the_follow_up_day() -> None:
    spans = [(item.kind, item.raw_text) for item in find_time_spans(FUTURES)]
    assert spans == [
        ("RELATIVE_DAY", "今天"),
        ("RELATIVE_DAY", "今天"),
        ("FULL_MONTH", "11月份"),
        ("MONTH_DAY", "11月15号"),
    ]
    validate_temporal_quotes(FUTURES, _futures_mentions())


def test_digit_month_commitment_stays_month_level_and_sales_keeps_november_15() -> None:
    draft = _draft(FUTURES)
    attach_model_evidence(
        draft,
        segment_id="seg_futures",
        segment_text=FUTURES,
        anchor=datetime(2026, 10, 29, 19, 0),
        mentions=_futures_mentions(),
        actions=_futures_actions(),
    )
    listed = draft.content_json["temporal_evidence"]["mentions"]
    mentions = {item["raw_text"]: item for item in listed}
    todays = [item for item in listed if item["raw_text"] == "今天"]
    assert [item["role"] for item in todays] == ["OTHER", "CUSTOMER_COMMITMENT"]
    assert mentions["11月份"]["kind"] == "FULL_MONTH"
    assert mentions["11月份"]["granularity"] == "FULL_MONTH"
    assert mentions["11月份"]["year"] == 2026
    assert mentions["11月份"]["month"] == 11
    assert mentions["11月份"]["day"] is None
    assert mentions["11月份"]["resolved_at"] is None
    assert mentions["11月份"]["resolution_status"] == "RESOLVED"
    assert mentions["11月份"]["role"] == "CUSTOMER_COMMITMENT"
    assert mentions["11月15号"]["role"] == "SALES_FOLLOW_UP"
    assert mentions["11月15号"]["resolved_at"] == "2026-11-15T00:00:00"
    texts = [item["text"] for item in draft.content_json["customer_commitments"]]
    assert "左总发票今天可以开具。" in texts
    assert "左总预计11月份可以完成付款。" in texts
    assert temporal_waiting(draft) is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 15), "DATE")


def test_past_digit_month_uses_next_year() -> None:
    text = "预计11月份可以完成付款"
    draft = _draft(text)
    attach_model_evidence(
        draft,
        segment_id="seg_past",
        segment_text=text,
        anchor=datetime(2026, 12, 2, 9, 0),
        mentions=[
            {
                "raw_text": "11月份",
                "quote_start": 2,
                "quote_end": 6,
                "kind": "UNKNOWN",
                "role": "CUSTOMER_COMMITMENT",
                "owner": "左总",
                "action_ref": "a1",
                "confidence": 0.9,
            }
        ],
        actions=[
            {
                "action_ref": "a1",
                "owner_role": "CUSTOMER",
                "owner_text": "左总",
                "action_text": "预计11月份可以完成付款",
                "action_status": "COMMITTED",
                "evidence_quote": text,
                "quote_start": 0,
                "quote_end": len(text),
            }
        ],
    )
    mention = draft.content_json["temporal_evidence"]["mentions"][0]
    assert mention["kind"] == "FULL_MONTH"
    assert mention["granularity"] == "FULL_MONTH"
    assert (mention["year"], mention["month"], mention["day"]) == (2027, 11, None)
    assert temporal_waiting(draft) is None


def test_legacy_unknown_month_kind_normalizes_to_full_month() -> None:
    draft = _draft(FUTURES)
    attach_model_evidence(
        draft,
        segment_id="seg_futures",
        segment_text=FUTURES,
        anchor=datetime(2026, 10, 29, 19, 0),
        mentions=_futures_mentions(month_kind="FULL_MONTH"),
        actions=_futures_actions(),
    )
    mention = next(item for item in draft.content_json["temporal_evidence"]["mentions"] if item["raw_text"] == "11月份")
    assert mention["kind"] == "FULL_MONTH"
    assert mention["granularity"] == "FULL_MONTH"
    from app.services.assistant.temporal_evidence import confirmation_time_labels

    customer, follow = confirmation_time_labels(draft.content_json)
    assert customer is not None and "预计11月份可以完成付款（整月，未确定具体日期）" in customer
    assert follow == "11月15号"
    assert "11月1号" not in (customer or "")
    assert "11月30" not in (customer or "")
    assert "00:00" not in (follow or "")


def test_explicit_year_and_bare_month_stay_month_level() -> None:
    anchor = datetime(2026, 12, 2, 9, 0)
    cases = {
        "预计11月可以完成付款": ("11月", 2027, 11),
        "2026年11月份可以完成付款": ("11月份", 2026, 11),
        "2026年11月初付款": ("11月初", 2026, 11),
        "11月初付款": ("11月初", 2027, 11),
    }
    for text, (raw, year, month) in cases.items():
        spans = find_time_spans(text)
        assert [(span.kind, span.raw_text) for span in spans] == [
            ("FULL_MONTH" if "初" not in raw else "MONTH_SEGMENT", raw)
        ]
        draft = _draft(text)
        span = spans[0]
        attach_model_evidence(
            draft,
            segment_id="seg_month_case",
            segment_text=text,
            anchor=anchor,
            mentions=[
                {
                    "raw_text": span.raw_text,
                    "quote_start": span.start,
                    "quote_end": span.end,
                    "kind": "UNKNOWN" if span.kind == "FULL_MONTH" else span.kind,
                    "role": "CUSTOMER_COMMITMENT",
                    "owner": "左总",
                    "action_ref": "a1",
                    "confidence": 0.9,
                }
            ],
            actions=[
                {
                    "action_ref": "a1",
                    "owner_role": "CUSTOMER",
                    "owner_text": "左总",
                    "action_text": text,
                    "action_status": "COMMITTED",
                    "evidence_quote": text,
                    "quote_start": 0,
                    "quote_end": len(text),
                }
            ],
        )
        mention = draft.content_json["temporal_evidence"]["mentions"][0]
        assert mention["raw_text"] == raw
        assert (mention["year"], mention["month"], mention["day"], mention["resolved_at"]) == (year, month, None, None)
        if span.kind == "FULL_MONTH":
            assert mention["granularity"] == "FULL_MONTH"
        else:
            assert mention["granularity"] == "MONTH_SEGMENT"
            assert mention["segment"] == "EARLY"
        assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_server_resolves_date_even_when_model_labels_it_full_month() -> None:
    text = "11月15号跟进付款"
    draft = _draft(text)
    span = find_time_spans(text)[0]
    assert span.kind == "MONTH_DAY"
    attach_model_evidence(
        draft,
        segment_id="seg_conflict",
        segment_text=text,
        anchor=datetime(2026, 10, 29, 19, 0),
        mentions=[
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": "FULL_MONTH",
                "role": "SALES_FOLLOW_UP",
                "action_ref": "a1",
                "confidence": 1,
            }
        ],
        actions=[
            {
                "action_ref": "a1",
                "owner_role": "SALES",
                "action_text": "跟进付款",
                "action_status": "PLANNED",
                "evidence_quote": text,
                "quote_start": 0,
                "quote_end": len(text),
            }
        ],
    )
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 15), "DATE")


def test_sales_full_month_does_not_become_a_dated_follow_up() -> None:
    text = "我11月份再联系"
    draft = _draft(text)
    span = find_time_spans(text)[0]
    attach_model_evidence(
        draft,
        segment_id="seg_sales_month",
        segment_text=text,
        anchor=datetime(2026, 10, 29, 19, 0),
        mentions=[
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": "FULL_MONTH",
                "role": "SALES_FOLLOW_UP",
                "action_ref": "a1",
                "confidence": 1,
            }
        ],
        actions=[
            {
                "action_ref": "a1",
                "owner_role": "SALES",
                "action_text": "再联系",
                "action_status": "PLANNED",
                "evidence_quote": text,
                "quote_start": 0,
                "quote_end": len(text),
            }
        ],
    )
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    from app.services.assistant.temporal_evidence import confirmation_time_labels, sales_evidence_overlay

    assert sales_evidence_overlay(draft) is None
    assert confirmation_time_labels(draft.content_json)[1] == "11月份（整月，未确定具体日期）"


def test_month_segment_with_clock_still_asks_for_a_date() -> None:
    draft = _attach("下个月初下午三点跟进", datetime(2026, 10, 29, 19, 0))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    apply_temporal_choice(draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(":sales")))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE" and waiting["candidates"] == []
    mention = draft.content_json["temporal_evidence"]["mentions"][0]
    assert mention["resolved_at"] is None
    assert mention["day"] is None


def test_stored_unknown_month_still_displays_as_full_month() -> None:
    from app.services.assistant.temporal_evidence import confirmation_time_labels

    content = {
        "customer_commitments": [{"mention_id": "tm_old", "text": "左总预计11月份可以完成付款。"}],
        "temporal_evidence": {
            "version": "temporal-evidence-v1",
            "mentions": [
                {
                    "mention_id": "tm_old",
                    "raw_text": "11月份",
                    "source_segment_id": "seg",
                    "quote_start": 2,
                    "quote_end": 6,
                    "kind": "UNKNOWN",
                    "role": "CUSTOMER_COMMITMENT",
                    "action_id": "act_old",
                    "year": 2026,
                    "month": 11,
                    "day": None,
                    "granularity": "UNKNOWN",
                    "anchor_at": "2026-10-29T19:00:00",
                    "resolution_status": "RESOLVED",
                    "resolved_at": None,
                }
            ],
            "actions": [
                {
                    "action_id": "act_old",
                    "owner_role": "CUSTOMER",
                    "action_text": "预计11月份可以完成付款",
                    "action_status": "COMMITTED",
                    "source_segment_id": "seg",
                    "evidence_quote": "预计11月份可以完成付款",
                    "quote_start": 0,
                    "quote_end": 12,
                    "temporal_mention_id": "tm_old",
                }
            ],
        },
    }
    assert confirmation_time_labels(content)[0] == "预计11月份可以完成付款（整月，未确定具体日期）"


def test_server_month_kind_does_not_depend_on_model_classification() -> None:
    draft = _draft(FUTURES)
    attach_model_evidence(
        draft,
        segment_id="seg_futures",
        segment_text=FUTURES,
        anchor=datetime(2026, 10, 29, 19, 0),
        mentions=_futures_mentions(month_kind="MONTH_DAY"),
        actions=_futures_actions(),
    )
    month = next(item for item in draft.content_json["temporal_evidence"]["mentions"] if item["raw_text"] == "11月份")
    assert month["kind"] == "FULL_MONTH" and month["day"] is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 15), "DATE")


FOLLOW_UP_WITH_AFTERNOON_AND_WEEK = (
    "今天下午电话跟进广东智通人才连锁股份有限公司，已和下周三确认预算并发送正式报价，客户预计下周反馈。"
)


def test_afternoon_without_clock_and_bare_week_are_source_spans() -> None:
    spans = [(item.kind, item.raw_text) for item in find_time_spans(FOLLOW_UP_WITH_AFTERNOON_AND_WEEK)]
    assert spans == [
        ("RELATIVE_DAY", "今天下午"),
        ("RELATIVE_WEEKDAY", "下周三"),
        ("RELATIVE_WEEK", "下周"),
    ]
    assert [(item.kind, item.raw_text) for item in find_time_spans("下周三")] == [("RELATIVE_WEEKDAY", "下周三")]
    assert find_time_spans("我下周三下午三点发方案")[0].raw_text == "下周三下午三点"


def test_model_quotes_of_afternoon_and_bare_week_cover_the_source() -> None:
    text = FOLLOW_UP_WITH_AFTERNOON_AND_WEEK
    mentions = [
        ModelTemporalMention(
            raw_text="今天下午",
            quote_start=0,
            quote_end=4,
            kind="RELATIVE_DAY",
            role="SALES_FOLLOW_UP",
            confidence=1,
        ),
        ModelTemporalMention(
            raw_text="下周三",
            quote_start=text.find("下周三"),
            quote_end=text.find("下周三") + 3,
            kind="RELATIVE_WEEKDAY",
            role="SALES_FOLLOW_UP",
            action_ref="a1",
            confidence=1,
        ),
        ModelTemporalMention(
            raw_text="下周",
            quote_start=text.rfind("下周"),
            quote_end=text.rfind("下周") + 2,
            kind="RELATIVE_WEEK",
            role="CUSTOMER_COMMITMENT",
            confidence=1,
        ),
    ]
    validate_temporal_quotes(text, mentions)
    draft = _draft(text)
    attach_model_evidence(
        draft,
        segment_id="seg_follow_up",
        segment_text=text,
        anchor=datetime(2026, 10, 29, 21, 36),
        mentions=mentions,
        actions=[
            {
                "action_ref": "a1",
                "owner_role": "SALES",
                "owner_text": "我",
                "action_text": "确认预算并发送正式报价",
                "action_status": "PLANNED",
                "evidence_quote": "下周三确认预算并发送正式报价",
                "quote_start": text.find("下周三确认预算并发送正式报价"),
                "quote_end": text.find("下周三确认预算并发送正式报价") + len("下周三确认预算并发送正式报价"),
            }
        ],
    )
    stored = {item["raw_text"]: item for item in draft.content_json["temporal_evidence"]["mentions"]}
    assert stored["今天下午"]["resolved_at"] == "2026-10-29T00:00:00"
    assert stored["下周三"]["resolved_at"] == "2026-11-04T00:00:00"
    assert stored["下周"]["resolution_status"] == "RESOLVED"
    assert stored["下周"]["granularity"] == "UNKNOWN"
    assert stored["下周"]["resolved_at"] is None
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "STATUS"
    apply_temporal_choice(
        draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(":completed"))
    )
    assert temporal_waiting(draft) is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 4), "DATE")


def test_quote_truth_is_independent_of_shorter_or_longer_scanner_span() -> None:
    text = "今天再联系"
    fake = ModelTemporalMention(
        raw_text="今天下午", quote_start=0, quote_end=4, kind="RELATIVE_DAY", role="SALES_FOLLOW_UP", confidence=1
    )
    with pytest.raises(TemporalContractError, match="temporal span is not in the source"):
        validate_temporal_quotes(text, [fake])
    longer = "今天下午再联系"
    short = ModelTemporalMention(
        raw_text="今天", quote_start=0, quote_end=2, kind="RELATIVE_DAY", role="SALES_FOLLOW_UP", confidence=1
    )
    validate_temporal_quotes(longer, [short])
    draft = _draft(longer)
    attach_model_evidence(
        draft, segment_id="seg_short", segment_text=longer, anchor=ANCHOR, mentions=[short], actions=[]
    )
    assert draft.content_json["temporal_evidence"]["mentions"][0]["raw_text"] == "今天下午"
    assert resolved_sales_follow_up(draft) == (datetime(2026, 10, 27), "DATE")


TARGET = "客户说下个月初付款，11 月 5 号跟进下付款进展"
TARGET_ANCHOR = datetime(2026, 10, 30, 9, 0)


def _attach_roles(
    text: str,
    roles: list[tuple[str, str, str, str, str]],
    anchor: datetime = TARGET_ANCHOR,
) -> TaskDraft:
    spans = find_time_spans(text)
    assert len(spans) == len(roles)
    mentions = []
    actions = []
    for index, span in enumerate(spans):
        role, owner_role, owner, action_text, status = roles[index]
        mentions.append(
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": span.kind,
                "role": role,
                "owner": owner,
                "action_ref": f"a{index}",
                "confidence": 0.9,
            }
        )
        actions.append(
            {
                "action_ref": f"a{index}",
                "owner_role": owner_role,
                "owner_text": owner,
                "action_text": action_text,
                "action_status": status,
                "evidence_quote": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
            }
        )
    draft = _draft(text)
    attach_model_evidence(
        draft, segment_id="seg_target", segment_text=text, anchor=anchor, mentions=mentions, actions=actions
    )
    return draft


def test_month_segments_keep_month_and_part_without_a_day() -> None:
    anchor = datetime(2026, 10, 30, 9, 0)
    cases = {
        "下个月初": (2026, 11, "EARLY"),
        "下月初": (2026, 11, "EARLY"),
        "这个月中": (2026, 10, "MIDDLE"),
        "本月末": (2026, 10, "LATE"),
        "月底": (2026, 10, "LATE"),
        "月初": (2026, 10, "EARLY"),
        "下个月末": (2026, 11, "LATE"),
        "本月底": (2026, 10, "LATE"),
    }
    for text, expected in cases.items():
        span = find_time_spans(text)[0]
        assert span.kind == "MONTH_SEGMENT"
        assert span.raw_text == text
        draft = _attach_roles(text, [("SALES_FOLLOW_UP", "SALES", "我", "联系", "PLANNED")], anchor)
        mention = draft.content_json["temporal_evidence"]["mentions"][0]
        assert (mention["year"], mention["month"], mention["segment"]) == expected
        assert mention["resolved_at"] is None
        assert mention["day"] is None
        assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_xun_and_digit_dates_are_not_month_segments() -> None:
    assert find_time_spans("上旬、中旬、下旬再看") == []
    assert find_time_spans("本月中旬再看") == []
    spans = find_time_spans("下个月30号和11月5号联系")
    assert [(item.kind, item.raw_text) for item in spans] == [
        ("RELATIVE_MONTH", "下个月30号"),
        ("MONTH_DAY", "11月5号"),
    ]


def test_target_sentence_splits_customer_segment_and_sales_date() -> None:
    from app.services.assistant.temporal_evidence import confirmation_time_labels

    draft = _attach_roles(
        TARGET,
        [
            ("CUSTOMER_COMMITMENT", "CUSTOMER", "客户", "付款", "COMMITTED"),
            ("SALES_FOLLOW_UP", "SALES", "我", "跟进付款进展", "PLANNED"),
        ],
    )
    assert temporal_waiting(draft) is None
    mentions = {item["raw_text"]: item for item in draft.content_json["temporal_evidence"]["mentions"]}
    assert mentions["下个月初"]["role"] == "CUSTOMER_COMMITMENT"
    assert mentions["下个月初"]["resolved_at"] is None
    assert (mentions["下个月初"]["year"], mentions["下个月初"]["month"], mentions["下个月初"]["segment"]) == (
        2026,
        11,
        "EARLY",
    )
    assert mentions["11 月 5 号"]["resolved_at"] == "2026-11-05T00:00:00"
    assert mentions["11 月 5 号"]["granularity"] == "DATE"
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 5), "DATE")
    assert draft.next_follow_time.value == "11 月 5 号"
    dumped = str(draft.content_json)
    assert "2026-11-01" not in dumped
    assert confirmation_time_labels(draft.content_json) == (
        "下个月初付款（模糊时间，未确定具体日期）",
        "11 月 5 号",
    )


def test_sales_month_segment_does_not_become_a_datetime() -> None:
    from app.services.assistant.temporal_evidence import confirmation_time_labels

    draft = _attach_roles("我下个月初再联系", [("OTHER", "SALES", "我", "再联系", "PLANNED")])
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert confirmation_time_labels(draft.content_json)[1] == "下个月初（模糊时间，未确定具体日期）"


def test_month_segment_with_clock_asks_for_a_date() -> None:
    text = "下个月初下午三点跟进"
    span = find_time_spans(text)[0]
    assert "三点" in span.raw_text
    draft = _attach_roles(text, [("SALES_FOLLOW_UP", "SALES", "我", "跟进", "PLANNED")])
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["candidates"] == []
    assert waiting["prompt"] == f"下次跟进时间“{span.raw_text}”无法确定为唯一日期，请补充具体日期。"
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_uncertain_month_segment_asks_for_a_date() -> None:
    draft = _attach("下个月初左右联系")
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    apply_temporal_choice(draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(":sales")))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE" and waiting["candidates"] == []


def test_kind_difference_normalizes_but_fabricated_extra_time_is_rejected() -> None:
    text = "客户说下个月初付款"
    span = find_time_spans(text)[0]
    draft = _draft(text)
    attach_model_evidence(
        draft,
        segment_id="seg_bad",
        segment_text=text,
        anchor=TARGET_ANCHOR,
        mentions=[
            {
                "raw_text": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
                "kind": "MONTH_DAY",
                "role": "CUSTOMER_COMMITMENT",
                "action_ref": "a0",
                "confidence": 1,
            }
        ],
        actions=[
            {
                "action_ref": "a0",
                "owner_role": "CUSTOMER",
                "action_text": "付款",
                "action_status": "COMMITTED",
                "evidence_quote": span.raw_text,
                "quote_start": span.start,
                "quote_end": span.end,
            }
        ],
    )
    mention = draft.content_json["temporal_evidence"]["mentions"][0]
    assert mention["kind"] == "MONTH_SEGMENT" and mention["day"] is None
    with pytest.raises(TemporalContractError, match="temporal span is not in the source"):
        attach_model_evidence(
            _draft(text),
            segment_id="seg_extra",
            segment_text=text,
            anchor=TARGET_ANCHOR,
            mentions=[
                {
                    "raw_text": span.raw_text,
                    "quote_start": span.start,
                    "quote_end": span.end,
                    "kind": span.kind,
                    "role": "CUSTOMER_COMMITMENT",
                    "action_ref": "",
                    "confidence": 1,
                },
                {
                    "raw_text": "明天",
                    "quote_start": 0,
                    "quote_end": 2,
                    "kind": "RELATIVE_DAY",
                    "role": "SALES_FOLLOW_UP",
                    "action_ref": "",
                    "confidence": 1,
                },
            ],
            actions=[],
        )


def test_model_month_end_kind_is_rejected() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ModelTemporalMention(
            raw_text="本月底",
            quote_start=0,
            quote_end=3,
            kind="MONTH_END",
            role="CUSTOMER_COMMITMENT",
            confidence=1,
        )


def test_legacy_month_end_evidence_is_not_rescanned() -> None:
    from app.services.assistant.temporal_evidence import StoredAction, StoredMention, project_draft

    draft = _draft("叶老师反馈本月底会完成")
    mention = StoredMention(
        mention_id="tm_old",
        raw_text="本月底",
        source_segment_id="seg_old",
        quote_start=5,
        quote_end=8,
        kind="MONTH_END",
        role="CUSTOMER_COMMITMENT",
        action_id="act_old",
        year=2026,
        month=10,
        day=31,
        granularity="DATE",
        anchor_at=ANCHOR,
        resolution_status="RESOLVED",
        resolved_at=datetime(2026, 10, 31),
    )
    action = StoredAction(
        action_id="act_old",
        owner_role="CUSTOMER",
        action_text="完成",
        source_segment_id="seg_old",
        evidence_quote="本月底",
        quote_start=5,
        quote_end=8,
        action_status="COMMITTED",
        temporal_mention_id="tm_old",
    )
    draft.content_json["temporal_evidence"] = {
        "version": "temporal-evidence-v1",
        "mentions": [mention.model_dump(mode="json")],
        "actions": [action.model_dump(mode="json")],
    }
    project_draft(draft)
    stored = draft.content_json["temporal_evidence"]["mentions"][0]
    assert stored["kind"] == "MONTH_END"
    assert stored["resolved_at"] == "2026-10-31T00:00:00"
    assert draft.content_json["customer_commitments"][0]["resolved_on"] == "2026-10-31"


def test_role_choice_restores_a_full_month_without_asking_for_a_day() -> None:
    text = "11月份付款，11月15号跟进"
    draft = _attach(text, datetime(2026, 10, 29, 19, 0))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    choice = next(item["id"] for item in waiting["candidates"] if str(item["id"]).endswith(":customer"))
    apply_temporal_choice(draft, choice)
    assert temporal_waiting(draft) is None
    mentions = {item["raw_text"]: item for item in draft.content_json["temporal_evidence"]["mentions"]}
    assert mentions["11月份"]["role"] == "CUSTOMER_COMMITMENT"
    assert mentions["11月份"]["granularity"] == "FULL_MONTH"
    assert mentions["11月份"]["resolution_status"] == "RESOLVED"
    assert mentions["11月份"]["resolved_at"] is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 15), "DATE")


def test_role_choice_restores_a_month_segment_without_asking_for_a_day() -> None:
    text = "下个月初付款，11月5号跟进"
    draft = _attach(text, TARGET_ANCHOR)
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    choice = next(item["id"] for item in waiting["candidates"] if str(item["id"]).endswith(":customer"))
    apply_temporal_choice(draft, choice)
    assert temporal_waiting(draft) is None
    mentions = {item["raw_text"]: item for item in draft.content_json["temporal_evidence"]["mentions"]}
    assert mentions["下个月初"]["role"] == "CUSTOMER_COMMITMENT"
    assert mentions["下个月初"]["resolution_status"] == "RESOLVED"
    assert mentions["下个月初"]["resolved_at"] is None
    resolved, granularity = resolved_sales_follow_up(draft)
    assert (resolved, granularity) == (datetime(2026, 11, 5), "DATE")


def test_meeting_title_date_is_not_a_follow_up_question() -> None:
    text = "2026年7月7日\n培训纪要\n线上会议讨论了版本差异。"
    draft = _attach(text, datetime(2026, 7, 8, 9, 0))
    mentions = draft.content_json["temporal_evidence"]["mentions"]
    assert mentions[0]["raw_text"] == "2026年7月7日"
    assert mentions[0]["role"] == "OTHER"
    assert temporal_waiting(draft) is None
    assert draft.content_json["next_follow_time_text"] == ""


def test_same_phrase_role_question_does_not_repeat_the_phrase() -> None:
    from app.services.assistant.temporal_evidence import StoredMention

    draft = _draft("下周三")
    mentions = []
    for index in (1, 2):
        mentions.append(
            StoredMention(
                mention_id=f"tm_{index}",
                raw_text="下周三",
                source_segment_id="seg_test",
                quote_start=0,
                quote_end=3,
                kind="RELATIVE_WEEKDAY",
                role="OTHER",
                ambiguity_reason="ROLE",
                resolution_status="AMBIGUOUS",
                anchor_at=ANCHOR,
            ).model_dump(mode="json")
        )
    draft.content_json["temporal_evidence"] = {"version": "temporal-evidence-v1", "mentions": mentions, "actions": []}
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["prompt"] == "“下周三”是客户完成时间，还是你下次联系时间？"
    assert [item["label"] for item in waiting["candidates"]] == ["客户完成时间", "我下次联系时间"]
    assert "下周三”和“下周三" not in waiting["prompt"]


def _temporal_reply(draft: TaskDraft, answer: str, *, anchor: datetime = datetime(2026, 11, 5, 10)) -> None:
    from app.services.assistant.action_evidence import SourceSegment
    from app.services.assistant.temporal_evidence import (
        apply_temporal_answer,
        temporal_answer_target,
        temporal_supplement_target,
    )

    target = temporal_answer_target(draft) or temporal_supplement_target(draft)
    if not draft.source_records:
        evidence = draft.content_json["temporal_evidence"]["mentions"][0]
        draft.source_records = [
            SourceSegment(
                segment_id=evidence["source_segment_id"],
                text=draft.source_segments[0],
                recorded_at=datetime.fromisoformat(evidence["anchor_at"]),
            )
        ]
    segment_id = f"seg_reply_{len(draft.source_records)}"
    draft.source_records.append(SourceSegment(segment_id=segment_id, text=answer, recorded_at=anchor))
    draft.source_segments.append(answer)
    apply_temporal_answer(
        draft,
        target_id=target,
        source_text="\n".join(record.text for record in draft.source_records),
        answer_segment_id=segment_id,
        mentions=[],
        actions=[],
    )


def test_online_meeting_today_is_communication_not_a_date_gap() -> None:
    draft = _attach("今天线上会议讨论了采购计划", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    mention = draft.content_json["temporal_evidence"]["mentions"][0]
    assert mention["role"] == "OTHER" and mention["resolved_at"] == "2026-11-05T00:00:00"


def test_today_contact_waits_for_status_and_planned_reuses_date() -> None:
    draft = _attach("今天联系客户", datetime(2026, 11, 5, 9))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "STATUS"
    apply_temporal_choice(draft, next(c["id"] for c in waiting["candidates"] if c["id"].endswith(":planned")))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 5), "DATE")


def test_single_role_choice_reuses_already_resolved_date() -> None:
    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    apply_temporal_choice(draft, next(c["id"] for c in waiting["candidates"] if c["id"].endswith(":sales")))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")


def test_date_supplement_during_role_wait_does_not_decide_ownership() -> None:
    draft = _attach("月底付款", datetime(2026, 11, 5, 9))
    action_id = draft.content_json["temporal_evidence"]["actions"][0]["action_id"]
    _temporal_reply(draft, "12月5号")
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    assert waiting["business_action_id"] == action_id
    apply_temporal_choice(draft, next(c["id"] for c in waiting["candidates"] if c["id"].endswith(":sales")))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")


def test_month_wait_accepts_full_date_and_equivalent_answer_is_one_fact() -> None:
    draft = _attach("我15号联系客户", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft)["reason"] == "MONTH"
    _temporal_reply(draft, "12月5号，也就是下个月5号")
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")
    active = [m for m in draft.content_json["temporal_evidence"]["mentions"] if m["state"] == "ACTIVE"]
    assert len(active) == 1
    assert {q["raw_text"] for q in active[0]["source_quotes"]} == {"12月5号", "下个月5号"}


def test_accepted_date_equivalent_keeps_original_source_anchor() -> None:
    draft = _attach("我12月5号联系客户", datetime(2026, 11, 5, 9))
    original = draft.content_json["temporal_evidence"]["mentions"][0]
    _temporal_reply(draft, "下个月5号")
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")
    active = [m for m in draft.content_json["temporal_evidence"]["mentions"] if m["state"] == "ACTIVE"]
    assert len(active) == 1
    assert active[0]["mention_id"] == original["mention_id"]
    assert active[0]["anchor_at"] == original["anchor_at"]


def test_bare_day_correction_inherits_only_the_matched_accepted_month() -> None:
    draft = _attach("我12月5号联系客户", datetime(2026, 11, 5, 9))
    bundle = draft.content_json["temporal_evidence"]
    bundle["actions"].append(
        {**bundle["actions"][0], "action_id": "act_other", "action_status": "COMMITTED", "temporal_mention_id": None}
    )
    original = draft.content_json["temporal_evidence"]["mentions"][0]
    _temporal_reply(draft, "不是5号，改成6号", anchor=datetime(2027, 1, 2, 10))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 6), "DATE")
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    assert next(m for m in evidence if m["mention_id"] == original["mention_id"])["state"] == "SUPERSEDED"
    replacement = next(m for m in evidence if m["state"] == "ACTIVE")
    assert replacement["correction_of"] == original["mention_id"]
    assert replacement["anchor_at"] == "2027-01-02T10:00:00"
    assert replacement["raw_text"] == "6号"


def test_primary_selection_keeps_other_actions_active_after_reload() -> None:
    draft = _attach_roles(
        "我12月5号联系客户，我12月6号发送方案",
        [
            ("SALES_FOLLOW_UP", "SALES", "我", "联系客户", "PLANNED"),
            ("SALES_FOLLOW_UP", "SALES", "我", "发送方案", "PLANNED"),
        ],
        datetime(2026, 11, 5, 9),
    )
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "PRIMARY"
    selected = waiting["candidates"][1]["id"]
    apply_temporal_choice(draft, selected)
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert temporal_waiting(restored) is None
    assert resolved_sales_follow_up(restored) == (datetime(2026, 12, 6), "DATE")
    evidence = restored.content_json["temporal_evidence"]
    assert all(a["state"] == "ACTIVE" for a in evidence["actions"])
    assert all(m["state"] == "ACTIVE" for m in evidence["mentions"])
    assert evidence["primary_action_id"] == selected.removeprefix("primary:")


def test_invalid_date_answer_retains_facts_and_specific_gap() -> None:
    draft = _attach("我大概明年联系客户", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "2027年2月30号")
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE"
    assert waiting["gap"] == "INVALID_DATE"
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert {m["raw_text"] for m in draft.content_json["temporal_evidence"]["mentions"]} == {"明年", "2027年2月30号"}


def test_date_answer_keeps_customer_date_independent_of_asked_sales_action() -> None:
    draft = _attach("我大概明年联系客户", datetime(2026, 11, 5, 9))
    original = draft.content_json["temporal_evidence"]["mentions"][0].copy()
    original_action = draft.content_json["temporal_evidence"]["actions"][0].copy()
    _temporal_reply(draft, "我2026年6月10日回访客户，客户2026年6月12日付款")
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))

    assert resolved_sales_follow_up(restored) == (datetime(2026, 6, 10), "DATE")
    assert temporal_waiting(restored) is None
    evidence = restored.content_json["temporal_evidence"]
    old = next(item for item in evidence["mentions"] if item["mention_id"] == original["mention_id"])
    assert old == {**original, "state": "SUPERSEDED"}
    sales = next(item for item in evidence["mentions"] if item["raw_text"] == "2026年6月10日")
    customer = next(item for item in evidence["mentions"] if item["raw_text"] == "2026年6月12日")
    assert sales["action_id"] == original_action["action_id"]
    assert sales["correction_of"] == original["mention_id"]
    assert sales["role"] == "SALES_FOLLOW_UP" and sales["state"] == "ACTIVE"
    assert customer["role"] == "CUSTOMER_COMMITMENT" and customer["owner"] == "客户"
    assert customer["resolved_at"] == "2026-06-12T00:00:00" and customer["state"] == "ACTIVE"
    assert customer["action_id"] != sales["action_id"]
    assert customer["correction_of"] is None
    action = next(item for item in evidence["actions"] if item["action_id"] == original_action["action_id"])
    assert action == {
        **original_action,
        "temporal_mention_id": sales["mention_id"],
        "revision": original_action["revision"] + 1,
    }
    assert restored.content_json["customer_commitments"][0]["resolved_on"] == "2026-06-12"
    assert restored.source_records[0].text == "我大概明年联系客户"


@pytest.mark.parametrize(
    "original,answer,reason,side",
    [
        ("12月5号付款", "12月6号", "ROLE", "sales"),
        ("今天联系客户", "12月6号", "STATUS", "planned"),
    ],
)
def test_pending_ownership_keeps_distinct_dates_until_date_choice(
    original: str, answer: str, reason: str, side: str
) -> None:
    draft = _attach(original, datetime(2026, 11, 5, 9))
    original_id = draft.content_json["temporal_evidence"]["mentions"][0]["mention_id"]
    _temporal_reply(draft, answer)
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == reason
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    assert next(item for item in evidence if item["mention_id"] == original_id)["state"] == "ACTIVE"
    apply_temporal_choice(draft, next(item["id"] for item in waiting["candidates"] if item["id"].endswith(f":{side}")))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE"
    assert waiting["gap"] == "DATE_CONFLICT"
    _temporal_reply(draft, answer)
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 6), "DATE")


def test_natural_status_reply_resolves_only_current_question() -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("今天联系客户", datetime(2026, 11, 5, 9))
    assert is_temporal_choice_answer(draft, "已经联系了")
    assert not is_temporal_choice_answer(draft, "明天联系另一位客户")
    _temporal_reply(draft, "已经联系了")
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert draft.content_json["temporal_evidence"]["actions"][0]["action_status"] == "COMPLETED"


def test_natural_role_reply_combines_date_without_reassigning_other_actions() -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("月底付款", datetime(2026, 11, 5, 9))
    assert is_temporal_choice_answer(draft, "12月5号，这是客户完成时间")
    assert not is_temporal_choice_answer(draft, "12月5号，我要发送新的方案")
    _temporal_reply(draft, "12月5号，这是客户完成时间")
    assert temporal_waiting(draft) is None
    active = [item for item in draft.content_json["temporal_evidence"]["mentions"] if item["state"] == "ACTIVE"]
    assert [(item["role"], item["resolved_at"]) for item in active] == [("CUSTOMER_COMMITMENT", "2026-12-05T00:00:00")]
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


def test_unknown_role_prose_does_not_answer_ownership_question() -> None:
    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "还要再看")
    assert temporal_waiting(draft)["reason"] == "ROLE"


def test_natural_role_correction_consumes_wait_and_binds_new_sales_date() -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "ROLE"
    assert is_temporal_choice_answer(draft, "都不是，下次联系时间是下周五")

    _temporal_reply(draft, "都不是，下次联系时间是下周五")

    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 13), "DATE")
    active = [item for item in draft.content_json["temporal_evidence"]["mentions"] if item["state"] == "ACTIVE"]
    old = next(item for item in draft.content_json["temporal_evidence"]["mentions"] if item["raw_text"] == "12月5号")
    assert old["state"] == "SUPERSEDED"
    assert len(active) == 1 and active[0]["raw_text"] == "下周五"
    assert active[0]["correction_of"] == old["mention_id"]


def test_role_correction_does_not_silently_choose_last_new_date() -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    answer = "都不是，下次联系时间是12月10日、12月11日回访客户"
    assert not is_temporal_choice_answer(draft, answer)
    _temporal_reply(draft, answer)
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert temporal_waiting(draft) is not None


def test_role_correction_preserves_unasked_action_after_reload() -> None:
    draft = _attach("12月5号付款，12月6号发送材料，12月7号审核合同", datetime(2026, 11, 5, 9))
    original = draft.content_json["temporal_evidence"]["mentions"][2]
    _temporal_reply(draft, "都不是，下次联系时间是下周五")
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    pending = temporal_waiting(restored)
    assert pending is not None and pending["reason"] == "ROLE"
    assert pending["mention_id"] == original["mention_id"]
    preserved = next(
        item
        for item in restored.content_json["temporal_evidence"]["mentions"]
        if item["mention_id"] == original["mention_id"]
    )
    assert preserved["state"] == "ACTIVE"


def test_later_role_answer_preserves_corrected_sales_binding() -> None:
    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "都不是，下次联系时间是下周五")
    extra = "12月20号付款"
    attach_model_evidence(
        draft, segment_id="later", segment_text=extra, anchor=datetime(2026, 11, 5, 9), mentions=[], actions=[]
    )
    from app.services.assistant.action_evidence import SourceSegment

    draft.source_records.append(SourceSegment(segment_id="later", text=extra, recorded_at=datetime(2026, 11, 5, 9)))
    draft.source_segments.append(extra)
    _temporal_reply(draft, "这是客户付款时间")
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert resolved_sales_follow_up(restored) == (datetime(2026, 11, 13), "DATE")
    assert temporal_waiting(restored) is None


def test_explicit_sales_follow_up_is_not_blocked_by_unrelated_record_times() -> None:
    text = "13:16：发送材料；15:51：完成微调并补充材料；下周五回访"
    draft = _attach(text, datetime(2026, 11, 5, 9))

    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 13), "DATE")
    assert [item["raw_text"] for item in draft.content_json["temporal_evidence"]["mentions"]] == ["下周五"]


@pytest.mark.parametrize("background", ["12月5号发送了材料", "12月5号完成了微调并补充材料", "我12月5号已经联系客户"])
def test_completed_event_does_not_block_planned_follow_up(background: str) -> None:
    draft = _attach(background + "，下周五回访", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 13), "DATE")
    assert draft.source_segments == [background + "，下周五回访"]


def test_completed_event_without_next_step_never_becomes_sales_date() -> None:
    draft = _attach("12月5号发送了材料", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")


@pytest.mark.parametrize(
    "answer",
    [
        "前面的 13:16、15:51 都是记录时间，下周五回访",
        "前面的时间都是记录时间，下周五回访",
        "不是前面的时间，改成下周五联系客户",
    ],
)
def test_record_time_rejection_consumes_current_wait(answer: str) -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    assert is_temporal_choice_answer(draft, answer)
    _temporal_reply(draft, answer)
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert temporal_waiting(restored) is None
    assert resolved_sales_follow_up(restored) == (datetime(2026, 11, 13), "DATE")


def test_record_time_rejection_does_not_consume_two_new_dates_as_one() -> None:
    from app.services.assistant.temporal_evidence import is_temporal_choice_answer

    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    answer = "前面的时间都是记录时间，12月10日、12月11日回访客户"
    assert not is_temporal_choice_answer(draft, answer)
    _temporal_reply(draft, answer)
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert resolved_sales_follow_up(restored) == (None, "UNKNOWN")
    assert temporal_waiting(restored) is not None
    evidence = restored.content_json["temporal_evidence"]["mentions"]
    assert {item["raw_text"] for item in evidence if item["state"] == "ACTIVE"} == {"12月5号", "12月10日", "12月11日"}


def test_model_omission_keeps_completed_evidence_out_of_sales_wait() -> None:
    text = "12月5号发送了材料，下周五回访"
    draft = _draft(text)
    attach_model_evidence(
        draft, segment_id="source", segment_text=text, anchor=datetime(2026, 11, 5, 9), mentions=[], actions=[]
    )
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 13), "DATE")
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    assert next(item for item in evidence if item["raw_text"] == "12月5号")["role"] == "OTHER"


@pytest.mark.parametrize("nomination", ["OTHER", "OMITTED", "COMPLETED"])
def test_original_clock_notes_do_not_block_explicit_follow_up(nomination: str) -> None:
    text = "今天和张总电话沟通了方案调整。\n13:16：发送材料\n15:51：完成微调并补充材料\n客户整体认可，下周五回访。"
    draft = _draft(text)
    follow_up = text.index("下周五")
    mentions = [_span("下周五", follow_up, follow_up + 3, "RELATIVE_WEEKDAY", "SALES_FOLLOW_UP", "follow")]
    actions = [_act("follow", "SALES", "回访张总", "PLANNED", follow_up, follow_up + 5, "我")]
    if nomination != "OMITTED":
        for index, (clock, body) in enumerate([("13:16", "发送材料"), ("15:51", "完成微调并补充材料")]):
            start = text.index(clock)
            ref = f"record{index}" if nomination == "COMPLETED" else ""
            role = "SALES_FOLLOW_UP" if ref else "OTHER"
            mentions.append(_span(clock, start, start + len(clock), "UNKNOWN", role, ref))
            if ref:
                action_start = text.index(body)
                actions.append(_act(ref, "SALES", body, "COMPLETED", action_start, action_start + len(body), "我"))
    for action in actions:
        action["evidence_quote"] = text[action["quote_start"] : action["quote_end"]]
    attach_model_evidence(
        draft,
        segment_id="original_clock",
        segment_text=text,
        anchor=datetime(2026, 11, 10, 15),
        mentions=mentions,
        actions=actions,
    )
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 20), "DATE")
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    assert next(item for item in evidence if item["raw_text"] == "今天")["communication_time"] is True
    assert all(item["ambiguity_reason"] is None for item in evidence)


def test_other_speaker_today_agenda_is_not_a_writable_business_date() -> None:
    text = (
        "00:00:12 主持人：今天和客户对齐交付计划。\n"
        "00:04:33 客户周工：服务器我们12月5号前到位。\n"
        "00:06:10 我：好的，我们12月8号开始部署。"
    )
    draft = _draft(text)
    attach_model_evidence(
        draft, segment_id="agenda", segment_text=text, anchor=datetime(2026, 11, 10, 15), mentions=[], actions=[]
    )
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    agenda = next(item for item in evidence if item["raw_text"] == "今天")
    assert agenda["role"] == "OTHER" and agenda["communication_time"] is True
    assert agenda["ambiguity_reason"] is None and agenda["action_id"] is None
    assert not any(
        item["evidence_quote"].startswith("今天和客户") for item in draft.content_json["temporal_evidence"]["actions"]
    )


def test_future_customer_completion_remains_customer_commitment() -> None:
    draft = _attach("客户承诺12月5号会完成付款，下周五回访", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 13), "DATE")
    evidence = draft.content_json["temporal_evidence"]["mentions"]
    assert next(item for item in evidence if item["raw_text"] == "12月5号")["role"] == "CUSTOMER_COMMITMENT"


@pytest.mark.parametrize(
    "nomination", ["OMITTED", "SALES_FOLLOW_UP", "COMPLETED_EVENT", "COMMUNICATION_TIME", "NON_BUSINESS_TIME"]
)
def test_future_sales_completion_date_is_not_a_completed_event(nomination: str) -> None:
    text = "我明天完成报价"
    draft = _draft(text)
    mentions = [] if nomination == "OMITTED" else [_span("明天", 1, 3, "RELATIVE_DAY", nomination, "")]
    attach_model_evidence(
        draft,
        segment_id="future",
        segment_text=text,
        anchor=datetime(2026, 11, 10, 15),
        mentions=mentions,
        actions=[],
    )
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 11), "DATE")
    assert temporal_waiting(draft) is None


def test_future_customer_completion_without_plan_marker_keeps_its_ownership() -> None:
    draft = _attach("客户明天完成付款，下周五回访", datetime(2026, 11, 10, 15))
    customer = next(item for item in draft.content_json["temporal_evidence"]["mentions"] if item["raw_text"] == "明天")
    assert customer["role"] == "CUSTOMER_COMMITMENT"
    assert customer["resolved_at"] == "2026-11-11T00:00:00"
    assert resolved_sales_follow_up(draft) == (datetime(2026, 11, 20), "DATE")
    assert temporal_waiting(draft) is None


@pytest.mark.parametrize("nomination", ["COMPLETED_EVENT", "COMMUNICATION_TIME", "NON_BUSINESS_TIME"])
def test_validated_past_nonbusiness_nomination_is_not_revived_by_first_person(nomination: str) -> None:
    text = "我2026年11月4日拜访客户"
    draft = _draft(text)
    attach_model_evidence(
        draft,
        segment_id="past",
        segment_text=text,
        anchor=datetime(2026, 11, 10, 15),
        mentions=[_span("2026年11月4日", 1, 11, "MONTH_DAY", nomination, "")],
        actions=[],
    )
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert temporal_waiting(draft) is None
    assert draft.content_json["temporal_evidence"]["mentions"][0]["role"] == "OTHER"


def test_record_time_rejection_consumes_all_rejected_candidates_after_reload() -> None:
    draft = _attach("12月5号付款，12月6号发送材料", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "前面的时间都是记录时间，下周五回访")
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert temporal_waiting(restored) is None
    assert resolved_sales_follow_up(restored) == (datetime(2026, 11, 13), "DATE")
    assert all(
        item["state"] == "SUPERSEDED"
        for item in restored.content_json["temporal_evidence"]["mentions"]
        if item["raw_text"] in {"12月5号", "12月6号"}
    )


def test_later_role_answer_cannot_relink_retired_equivalent_date() -> None:
    from app.services.assistant.action_evidence import SourceSegment

    draft = _attach("我12月5号联系客户", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "下个月5号")
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 5), "DATE")
    extra = "12月20号付款"
    attach_model_evidence(
        draft, segment_id="later", segment_text=extra, anchor=datetime(2026, 11, 5, 9), mentions=[], actions=[]
    )
    draft.source_records.append(SourceSegment(segment_id="later", text=extra, recorded_at=datetime(2026, 11, 5, 9)))
    draft.source_segments.append(extra)
    _temporal_reply(draft, "这是客户付款时间")
    restored = TaskDraft.model_validate(draft.model_dump(mode="json"))
    assert resolved_sales_follow_up(restored) == (datetime(2026, 12, 5), "DATE")
    assert temporal_waiting(restored) is None


def test_role_correction_with_date_gap_retires_old_role_question() -> None:
    draft = _attach("12月5号付款", datetime(2026, 11, 5, 9))
    _temporal_reply(draft, "都不是，下次联系时间是明年")
    waiting = temporal_waiting(draft)
    assert waiting is not None and waiting["reason"] == "DATE"
    assert waiting["mention_id"] != draft.content_json["temporal_evidence"]["mentions"][0]["mention_id"]


def test_factual_meeting_preparation_content_stays_communication_time() -> None:
    draft = _attach("今天线上会议讨论部署服务器的准备情况", datetime(2026, 11, 5, 9))
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (None, "UNKNOWN")
    assert draft.content_json["temporal_evidence"]["mentions"][0]["communication_time"]
    planned = _attach("今天计划召开线上会议讨论部署情况", datetime(2026, 11, 5, 9))
    assert not planned.content_json["temporal_evidence"]["mentions"][0]["communication_time"]


def test_scoped_date_answer_replaces_stale_canonical_meeting_deadline() -> None:
    from app.services.assistant.action_evidence import SourceSegment
    from app.services.assistant.temporal_evidence import apply_temporal_answer, temporal_answer_target

    text = "我大概明年联系叶老师确认试用结果"
    action = "大概明年联系叶老师确认试用结果"
    draft = _attach(text, datetime(2026, 11, 5), action_text=action)
    other = {"item_id": "other", "owner": "客户", "action": "明年采购", "due_date": "明年"}
    draft.next_action = DraftField(status="CANDIDATE", value=action)
    draft.content_json.update(
        {
            "next_action": action,
            "next_step_summary": f"我方{action}",
            "action_items": [{"item_id": "meeting-action", "owner": "我", "action": action, "due_date": "明年"}, other],
        }
    )
    answer = "12月5号，也就是下个月5号"
    draft.source_records = [
        SourceSegment(segment_id="seg_test", recorded_at=datetime(2026, 11, 5), text=text),
        SourceSegment(segment_id="answer", recorded_at=datetime(2026, 11, 5), text=answer),
    ]
    apply_temporal_answer(
        draft,
        target_id=temporal_answer_target(draft),
        source_text=f"{text}\n{answer}",
        answer_segment_id="answer",
        mentions=[],
        actions=[],
    )
    assert temporal_waiting(draft) is None
    assert draft.content_json["action_items"][0]["due_date"] == "2026年12月5日"
    assert "明年" not in draft.next_action.value
    assert "明年" not in draft.content_json["next_step_summary"]
    assert draft.content_json["action_items"][1] == other
    assert draft.source_records[0].text == text


@pytest.mark.parametrize("embedded", [False, True])
def test_answered_deadline_changes_only_matching_owner(embedded: bool) -> None:
    from app.services.assistant.action_evidence import SourceSegment
    from app.services.assistant.temporal_evidence import apply_temporal_answer, temporal_answer_target

    text = "我大概明年联系叶老师确认试用结果"
    action = "明年联系叶老师确认试用结果" if embedded else "联系叶老师确认试用结果"
    draft = _attach(text, datetime(2026, 11, 5), action_text=action)
    other = {"item_id": "customer", "owner": "客户", "action": action, "due_date": "明年"}
    draft.content_json.update(
        {
            "action_items": [{"item_id": "sales", "owner": "我", "action": action, "due_date": "明年"}, other.copy()],
            "next_step_summary": f"我方明年{action.removeprefix('明年')}",
        }
    )
    draft.source_records = [
        SourceSegment(segment_id="seg_test", text=text, recorded_at=datetime(2026, 11, 5)),
        SourceSegment(segment_id="answer", text="12月5号", recorded_at=datetime(2026, 11, 5)),
    ]
    apply_temporal_answer(
        draft,
        target_id=temporal_answer_target(draft),
        source_text=text + "\n12月5号",
        answer_segment_id="answer",
        mentions=[],
        actions=[],
    )
    assert draft.content_json["action_items"][0]["due_date"] == "2026年12月5日"
    assert draft.content_json["action_items"][1] == other
    assert "明年" not in draft.content_json["next_step_summary"]
    assert "明年" not in draft.content_json["sales_follow_up_text"]


@pytest.mark.parametrize(
    "action,scalar", [("明年联系客户", "我方明年联系客户"), ("联系客户，时间明年", "联系客户，时间明年")]
)
def test_sequential_corrections_update_owner_qualified_and_nonprefix_canonical_dates(action: str, scalar: str) -> None:
    draft = _attach("我明年联系客户", datetime(2026, 11, 5), action_text=action)
    draft.next_action = DraftField(status="CANDIDATE", value=scalar)
    draft.content_json.update(
        {
            "action_items": [{"owner": "我", "action": action, "due_date": "明年"}],
            "next_action": scalar,
            "next_step_summary": "我方" + action,
        }
    )
    _temporal_reply(draft, "12月5号")
    _temporal_reply(draft, "不是5号，改成6号")
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 6), "DATE")
    for value in (draft.next_action.value, draft.content_json["next_action"], draft.content_json["next_step_summary"]):
        assert "2026年12月6日" in value
        assert "明年" not in value and "12月5日" not in value
    assert draft.content_json["action_items"][0]["due_date"] == "2026年12月6日"
    assert draft.source_records[0].text == "我明年联系客户"


def test_date_answer_line_updates_paraphrased_primary_action_and_is_not_communication_time() -> None:
    action = "联系叶老师确认试用结果，核对部署成功率"
    draft = _attach("我大概明年联系叶老师确认试用结果，核对部署成功率", datetime(2026, 11, 5), action_text=action)
    paraphrase = "我方明年联系叶老师确认试用结果，并核对部署成功率。"
    draft.next_action = DraftField(status="CANDIDATE", value=paraphrase)
    draft.content_json.update({"next_action": paraphrase, "next_step_summary": paraphrase})
    _temporal_reply(draft, "12月6号")
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 6), "DATE")
    for value in (draft.next_action.value, draft.content_json["next_action"], draft.content_json["next_step_summary"]):
        assert "明年" not in value and "2026年12月6日" in value
    answer = next(m for m in draft.content_json["temporal_evidence"]["mentions"] if m["raw_text"] == "12月6号")
    assert answer["communication_time"] is False
    assert not any(n.startswith("沟通时间：2026-12-06") for n in draft.content_json["temporal_notices"])


SCREENSHOT = "客户：叶老师反馈本月底会完成部署服务器准备"
SUPPLEMENT = "下一步安排产品演示"


def _two_record_draft() -> TaskDraft:
    from app.services.assistant.action_evidence import SourceSegment

    draft = _draft(SCREENSHOT)
    draft.source_segments.append(SUPPLEMENT)
    draft.source_records = [
        SourceSegment(segment_id="seg_shot", text=SCREENSHOT, recorded_at=ANCHOR),
        SourceSegment(segment_id="seg_more", text=SUPPLEMENT, recorded_at=datetime(2026, 11, 2, 9)),
    ]
    return draft


def _source_mention(raw_text: str, start: int) -> dict[str, object]:
    return {
        "raw_text": raw_text,
        "quote_start": start,
        "quote_end": start + len(raw_text),
        "kind": "MONTH_SEGMENT",
        "role": "CUSTOMER_COMMITMENT",
        "owner": "叶老师",
        "action_ref": "",
        "confidence": 0.9,
    }


def test_whole_source_quote_binds_to_unbound_screenshot_record_and_its_anchor() -> None:
    draft = _two_record_draft()
    source = f"{SCREENSHOT}\n{SUPPLEMENT}"
    attach_source_evidence(
        draft,
        source_text=source,
        latest_segment_id="seg_more",
        mentions=[_source_mention("本月底", source.index("本月底"))],
        actions=[],
        scan_dates=False,
    )
    mention = next(m for m in draft.content_json["temporal_evidence"]["mentions"] if m["raw_text"] == "本月底")
    assert mention["source_segment_id"] == "seg_shot"
    assert SCREENSHOT[mention["quote_start"] : mention["quote_end"]] == "本月底"
    assert datetime.fromisoformat(mention["anchor_at"]) == ANCHOR


def test_whole_source_quote_outside_every_record_fails_closed() -> None:
    draft = _two_record_draft()
    with pytest.raises(TemporalContractError, match="not in the source"):
        attach_source_evidence(
            draft,
            source_text=f"{SCREENSHOT}\n{SUPPLEMENT}",
            latest_segment_id="seg_more",
            mentions=[_source_mention("下周五", 3)],
            actions=[],
            scan_dates=False,
        )
    assert "temporal_evidence" not in draft.content_json


# CRM-271: only the sales follow-up and an explicit customer commitment gate the card.
MINUTES_ANCHOR = datetime(2026, 12, 10, 10, 0)
SCENE = "客户产线分夜间和白天两班，我们要提供24小时响应。上周已经完成了现场调研。"


def _minutes_quote(text: str, raw: str, role: str, ref: str = "", **extra: object) -> dict[str, object]:
    start = text.index(raw)
    return {
        "raw_text": raw,
        "quote_start": start,
        "quote_end": start + len(raw),
        "kind": "UNKNOWN",
        "role": role,
        "owner": "",
        "action_ref": ref,
        "confidence": 0.9,
        **extra,
    }


def _minutes_action(text: str, quote: str, ref: str, owner_role: str, status: str, owner: str) -> dict[str, object]:
    start = text.index(quote)
    return {
        "action_ref": ref,
        "owner_role": owner_role,
        "owner_text": owner,
        "action_text": quote,
        "evidence_quote": quote,
        "quote_start": start,
        "quote_end": start + len(quote),
        "action_status": status,
    }


def _minutes(text: str, mentions: list[dict[str, object]], actions: list[dict[str, object]]) -> TaskDraft:
    draft = TaskDraft(
        content=DraftField(status="CANDIDATE", value=text),
        content_json={"content": text},
        source_segments=[text],
        source_records=[SourceSegment(segment_id="s1", text=text, recorded_at=MINUTES_ANCHOR)],
    )
    attach_model_evidence(
        draft, segment_id="s1", segment_text=text, anchor=MINUTES_ANCHOR, mentions=mentions, actions=actions
    )
    return draft


def _answer(draft: TaskDraft, text: str) -> None:
    segment_id = f"s{len(draft.source_records) + 1}"
    draft.source_records.append(SourceSegment(segment_id=segment_id, text=text, recorded_at=MINUTES_ANCHOR))
    draft.source_segments.append(text)
    target = temporal_answer_target(draft)
    assert target is not None
    apply_temporal_answer(
        draft,
        target_id=target,
        source_text="\n".join(record.text for record in draft.source_records),
        answer_segment_id=segment_id,
        mentions=[],
        actions=[],
    )
    project_draft(draft)


@pytest.mark.parametrize("scene_role", ["NON_BUSINESS_TIME", "OTHER", "SALES_FOLLOW_UP"])
def test_scene_and_history_times_never_ask_a_date(scene_role: str) -> None:
    text = SCENE + "下周一再找张总确认方案。"
    draft = _minutes(
        text,
        [
            *(_minutes_quote(text, raw, scene_role) for raw in ("夜间", "白天", "24小时")),
            _minutes_quote(text, "上周", "COMPLETED_EVENT", week_offset=-1),
            _minutes_quote(text, "下周一", "SALES_FOLLOW_UP", "s1", week_offset=1, weekday=1),
        ],
        [_minutes_action(text, "再找张总确认方案", "s1", "SALES", "PLANNED", "我")],
    )
    assert temporal_waiting(draft) is None
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 14), "DATE")
    assert draft.content.value == text


def test_vague_follow_up_blocks_with_a_role_labeled_prompt_until_dated() -> None:
    text = SCENE + "我们近期再联系客户确认方案。"
    draft = _minutes(
        text,
        [
            *(_minutes_quote(text, raw, "NON_BUSINESS_TIME") for raw in ("夜间", "白天", "24小时")),
            _minutes_quote(text, "近期", "SALES_FOLLOW_UP", "s1", vague=True),
        ],
        [_minutes_action(text, "再联系客户确认方案", "s1", "SALES", "PLANNED", "我们")],
    )
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["time_role"] == "SALES_FOLLOW_UP"
    assert waiting["prompt"] == "下次跟进时间“近期”无法确定为唯一日期，请补充具体日期。"
    _answer(draft, "下周一")
    assert temporal_waiting(draft) is None
    assert draft.next_follow_time.status == "ACCEPTED"
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 14), "DATE")


@pytest.mark.parametrize(
    "reading",
    [
        {"vague": True},
        # Live drift: the model reads the open two-month range as the whole of March.
        {"kind": "MONTH_SEGMENT", "month": 3, "segment": "WHOLE_MONTH"},
    ],
)
def test_vague_commitment_blocks_and_its_answer_dates_only_the_commitment(reading: dict[str, object]) -> None:
    text = "客户预计今年三四月份以后采购。下周一再找张总确认方案。"
    draft = _minutes(
        text,
        [
            _minutes_quote(text, "今年三四月份以后", "CUSTOMER_COMMITMENT", "c1", **reading),
            _minutes_quote(text, "下周一", "SALES_FOLLOW_UP", "s1", week_offset=1, weekday=1),
        ],
        [
            _minutes_action(text, "客户预计今年三四月份以后采购", "c1", "CUSTOMER", "COMMITTED", "客户"),
            _minutes_action(text, "再找张总确认方案", "s1", "SALES", "PLANNED", "我"),
        ],
    )
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["time_role"] == "CUSTOMER_COMMITMENT"
    assert waiting["prompt"] == "客户承诺的“今年三四月份以后”无法确定为唯一日期，请补充具体日期。"
    follow_time, next_action = draft.next_follow_time, draft.next_action
    _answer(draft, "下周三")
    assert temporal_waiting(draft) is None
    assert draft.next_follow_time == follow_time
    assert draft.next_action == next_action
    assert resolved_sales_follow_up(draft) == (datetime(2026, 12, 14), "DATE")
    [commitment] = draft.content_json["customer_commitments"]
    assert commitment["resolved_on"] == "2026-12-16"
    assert commitment["text"] == "客户预计下周三采购。"


@pytest.mark.parametrize(
    ("text", "raw", "reading"),
    [
        ("三天以后再联系客户确认方案。", "三天以后", {"day_offset": 3}),
        ("三个月以后再联系客户确认方案。", "三个月以后", {"day_offset": 90}),
        ("半月以后再联系客户确认方案。", "半月以后", {"day_offset": 15}),
        # A month named after the weekday is not part of the follow-up time.
        ("下周三三月份合同再联系客户确认方案。", "下周三", {"week_offset": 1, "weekday": 3}),
    ],
)
def test_exact_follow_up_beside_month_words_does_not_block(text: str, raw: str, reading: dict[str, object]) -> None:
    draft = _minutes(
        text,
        [_minutes_quote(text, raw, "SALES_FOLLOW_UP", "s1", **reading)],
        [_minutes_action(text, "再联系客户确认方案", "s1", "SALES", "PLANNED", "我")],
    )
    assert temporal_waiting(draft) is None


@pytest.mark.parametrize("raw", ["三月", "三月份", "三月份以后"])
def test_open_start_month_commitment_blocks_however_the_model_quotes_it(raw: str) -> None:
    text = "客户预计三月份以后采购。"
    reading = {"kind": "MONTH_SEGMENT", "month": 3, "segment": "WHOLE_MONTH"}
    draft = _minutes(
        text,
        [_minutes_quote(text, raw, "CUSTOMER_COMMITMENT", "c1", **reading)],
        [_minutes_action(text, "客户预计三月份以后采购", "c1", "CUSTOMER", "COMMITTED", "客户")],
    )
    waiting = temporal_waiting(draft)
    assert waiting is not None
    assert waiting["time_role"] == "CUSTOMER_COMMITMENT"


def test_next_action_without_a_time_does_not_block() -> None:
    text = SCENE + "后续我们继续推进方案。"
    draft = _minutes(
        text,
        [_minutes_quote(text, raw, "NON_BUSINESS_TIME") for raw in ("夜间", "白天", "24小时")],
        [_minutes_action(text, "继续推进方案", "s1", "SALES", "PLANNED", "我们")],
    )
    assert temporal_waiting(draft) is None
