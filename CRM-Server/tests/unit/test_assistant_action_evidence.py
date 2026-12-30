"""The evidence of the next step is the sales time the reading resolved, checked against the stored bundle."""
# ruff: noqa: RUF001

from datetime import datetime

from app.services.assistant.action_evidence import SourceSegment, reconcile_action_evidence, validate_action_evidence
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.llm_contracts import ActivityReading, ModelDraftAction, TimeSlotReading
from app.services.assistant.time_reading import attach_reading_evidence

ANCHOR = datetime(2026, 12, 23, 10)
TEXT = "今天给河南双汇的张工打了电话，我们 12 月 29 日前把方案发过去。"
DATED = ActivityReading(
    kind="PHONE_FOLLOW_UP",
    next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=29, action_text="把方案发过去"),
)


def _draft(reading: ActivityReading | None = None) -> TaskDraft:
    draft = TaskDraft(
        next_action=DraftField(status="CANDIDATE", value="把方案发过去"),
        content_json={"content": TEXT},
        source_segments=[TEXT],
        source_records=[SourceSegment(segment_id="seg_1", text=TEXT, recorded_at=ANCHOR)],
    )
    attach_reading_evidence(draft, reading if reading is not None else DATED, source_text=TEXT)
    return draft


def _active(draft: TaskDraft) -> list[dict]:
    return [item for item in draft.content_json["action_evidence"] if item["state"] == "ACTIVE"]


def test_the_resolved_sales_time_is_the_evidence_of_the_next_step() -> None:
    draft = _draft()

    reconcile_action_evidence(draft, "FOLLOW_UP")

    assert len(_active(draft)) == 1
    evidence = _active(draft)[0]
    assert (evidence["action"], evidence["owner"], evidence["due_date"]) == ("把方案发过去", "我", "12 月 29 日前")
    assert evidence["due_at"] == "2026-12-29T00:00:00" and evidence["granularity"] == "DATE"
    checked = validate_action_evidence(draft.content_json, evidence["action_id"], source_content=TEXT)
    assert checked is not None and checked.due_at == datetime(2026, 12, 29)


def test_evidence_that_no_longer_matches_the_bundle_or_the_source_authorizes_nothing() -> None:
    draft = _draft()
    reconcile_action_evidence(draft, "FOLLOW_UP")
    content = draft.content_json
    action_id = _active(draft)[0]["action_id"]

    without_mentions = {**content, "temporal_evidence": {**content["temporal_evidence"], "mentions": []}}
    assert validate_action_evidence(without_mentions, action_id, source_content=TEXT) is None
    assert validate_action_evidence(content, action_id, source_content="完全不同的原文") is None
    absent = {**content, "next_action_absence_reason": "客户暂停采购"}
    assert validate_action_evidence(absent, action_id, source_content=TEXT) is None


def test_a_changed_sales_time_supersedes_the_evidence_of_the_earlier_time() -> None:
    draft = _draft()
    reconcile_action_evidence(draft, "FOLLOW_UP")
    first = _active(draft)[0]

    moved = ActivityReading(
        kind="PHONE_FOLLOW_UP",
        next_follow_time=TimeSlotReading(raw_text="12 月 29 日前", month=12, day=26, action_text="把方案发过去"),
    )
    attach_reading_evidence(draft, moved, source_text=TEXT)
    reconcile_action_evidence(draft, "FOLLOW_UP")

    history = draft.content_json["action_evidence"]
    active = [item for item in history if item["state"] == "ACTIVE"]
    assert len(active) == 1 and active[0]["revision"] == first["revision"] + 1
    assert active[0]["due_at"] == "2026-12-26T00:00:00"
    earlier = next(item for item in history if item["action_id"] == first["action_id"] and item["revision"] == 1)
    assert earlier["state"] == "SUPERSEDED" and earlier["superseded_by"].endswith(str(first["revision"] + 1))


def test_a_time_that_cannot_pin_a_day_leaves_no_active_evidence() -> None:
    draft = _draft(
        ActivityReading(
            kind="PHONE_FOLLOW_UP",
            next_follow_time=TimeSlotReading(raw_text="月底前", vague=True, action_text="把方案发过去"),
        )
    )

    reconcile_action_evidence(draft, "FOLLOW_UP")

    assert _active(draft) == []


def test_an_explicitly_absent_next_step_retires_the_evidence() -> None:
    draft = _draft()
    reconcile_action_evidence(draft, "FOLLOW_UP")

    draft.next_action = DraftField(status="EXPLICITLY_NONE", value="客户暂停采购")
    reconcile_action_evidence(draft, "FOLLOW_UP")

    retired = draft.content_json["action_evidence"]
    assert retired and all(item["state"] == "EXPLICITLY_NONE" and item["due_at"] is None for item in retired)


# ---------------------------------------------------------------- acts the model read with a typed due date


def _act(**overrides: object) -> ModelDraftAction:
    values: dict[str, object] = {
        "action_ref": "a1",
        "owner_role": "SALES",
        "owner_text": "小李",
        "action_text": "准备报价",
        "action_status": "PLANNED",
        "due": "2026-12-30",
        "evidence_quote": "小李准备报价",
        "quote_start": 0,
        "quote_end": 6,
    }
    return ModelDraftAction(**{**values, **overrides})  # type: ignore[arg-type]


def _minutes(text: str) -> TaskDraft:
    return TaskDraft(
        next_action=DraftField(status="CANDIDATE", value="准备报价"),
        content_json={"content": text},
        source_segments=[text],
        source_records=[SourceSegment(segment_id="seg_minutes", text=text, recorded_at=ANCHOR)],
    )


def test_the_owners_own_dated_acts_become_evidence_and_validate_against_the_source() -> None:
    draft = _minutes("小李准备报价，2026-12-30 前发出")

    reconcile_action_evidence(draft, "ONLINE_MEETING", [_act()])

    assert len(_active(draft)) == 1
    evidence = _active(draft)[0]
    assert (evidence["owner"], evidence["action"], evidence["due_at_text"]) == ("小李", "准备报价", "2026-12-30")
    assert evidence["due_at"] == "2026-12-30T00:00:00" and evidence["granularity"] == "DATE"
    checked = validate_action_evidence(
        draft.content_json, evidence["action_id"], source_content="小李准备报价，2026-12-30 前发出"
    )
    assert checked is not None and checked.due_at == datetime(2026, 12, 30)
    # The evidence is only as good as the stored source: other words, no task.
    assert validate_action_evidence(draft.content_json, evidence["action_id"], source_content="别的原文") is None


def test_acts_that_are_not_the_owners_own_or_have_no_date_are_not_evidence() -> None:
    draft = _minutes("客户承诺周五前付款；小李随后安排演示")

    reconcile_action_evidence(
        draft,
        "FOLLOW_UP",
        [
            _act(
                owner_role="CUSTOMER",
                owner_text="客户",
                action_text="付款",
                action_status="COMMITTED",
                evidence_quote="客户承诺周五前付款",
                quote_end=9,
            ),
            _act(action_text="安排演示", due="", evidence_quote="小李随后安排演示", quote_start=10, quote_end=18),
        ],
    )

    assert draft.content_json["action_evidence"] == []


def test_an_act_whose_date_is_not_iso_or_whose_quote_is_not_in_the_source_is_skipped_under_scheme_a() -> None:
    draft = _minutes("小李准备报价，2026-12-30 前发出")
    reconcile_action_evidence(
        draft,
        "FOLLOW_UP",
        [
            _act(action_ref="bad_due", due="下周三"),
            _act(action_ref="bad_quote", evidence_quote="没说过的话"),
            _act(action_ref="good", due="2026-12-30"),
        ],
    )
    active = _active(draft)
    assert len(active) == 1
    assert active[0]["due_at_text"] == "2026-12-30"
    assert (
        validate_action_evidence(
            draft.content_json, active[0]["action_id"], source_content="小李准备报价，2026-12-30 前发出"
        )
        is not None
    )
    assert validate_action_evidence(draft.content_json, active[0]["action_id"], source_content="篡改后的原文") is None

def test_an_act_that_is_the_read_next_step_is_not_counted_twice() -> None:
    draft = _draft()
    reconcile_action_evidence(
        draft,
        "FOLLOW_UP",
        [
            _act(
                owner_text="",
                action_text="把方案发过去",
                due="2026-12-29",
                evidence_quote="12 月 29 日前把方案发过去",
                quote_start=TEXT.index("12"),
                quote_end=TEXT.index("。"),
            )
        ],
    )

    assert len(_active(draft)) == 1 and _active(draft)[0]["due_at_text"] == "12 月 29 日前"


def test_a_dated_act_that_changes_keeps_one_active_evidence_and_marks_what_it_replaced() -> None:
    draft = _minutes("小李准备报价，2026-12-30 前发出")
    reconcile_action_evidence(draft, "ONLINE_MEETING", [_act()])

    reconcile_action_evidence(draft, "ONLINE_MEETING", [_act(due="2026-12-31")])

    history = draft.content_json["action_evidence"]
    assert len(history) == 2 and [item["state"] for item in history] == ["SUPERSEDED", "ACTIVE"]
    assert history[0]["superseded_by"] == f"{history[1]['action_id']}:2"
    assert history[1]["revision"] == 2 and history[1]["due_at_text"] == "2026-12-31"
