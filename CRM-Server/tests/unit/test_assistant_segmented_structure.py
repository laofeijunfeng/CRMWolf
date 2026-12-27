"""A transcript over 20k characters is organized segment by segment and merged (CRM-167)."""

import pytest
from pydantic import ValidationError

from app.models.assistant import AssistantTask
from app.services.assistant.activity_draft import run_activity_intake_pipeline
from app.services.assistant.coordinator import AssistantCoordinator, AssistantInput
from app.services.assistant.events import SSEProgressReporter
from app.services.assistant.failure_contract import AssistantFailureCode, AssistantStageFailure
from app.services.assistant.follow_up_context import RealFollowUpContext
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.llm_contracts import ActivityReading, KindDecision, StructureDraftResult
from app.services.assistant.segmented_structure import (
    SEGMENT_SIZE,
    SINGLE_CALL_LIMIT,
    merge_structured,
    split_transcript,
)
from tests.unit.assistant_fakes import as_reading
from tests.unit.test_assistant_stage_events import (  # noqa: F401
    PassGate,
    Structurer,
    _task,
    db_session,
)

# ruff: noqa: RUF001


def _transcript(chars: int) -> str:
    lines = []
    index = 0
    while sum(len(line) for line in lines) < chars:
        index += 1
        lines.append(f"第{index}句：广州睿狐科技有限公司确认 POC 可行，预算在走审批，我们下周三确认批复。\n")
    # Accepted input is stripped before it becomes a source record.
    return "".join(lines).rstrip()


class SegmentStructurer(Structurer):
    """Reports each chunk it saw; fails once on the configured call."""

    def __init__(self, fail_on: int | None = None, *, timeouts: frozenset[int] = frozenset()) -> None:
        self.chunks: list[str] = []
        self.fail_on = fail_on
        self.timeouts = timeouts

    async def read(self, db, *, team_id, user_text, question=None):
        return getattr(self, "reading", None) or ActivityReading(kind="FOLLOW_UP")

    async def structure(self, db, *, team_id, kind, user_text):
        self.chunks.append(user_text)
        if len(self.chunks) == self.fail_on:
            self.fail_on = None
            raise AssistantLLMError("模型服务响应超时")
        if len(self.chunks) in self.timeouts:
            raise AssistantLLMError("AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
        head = user_text.split("：", 1)[0]
        return StructureDraftResult(
            kind_confirmed=kind,
            content=f"{head}要点",
            customer_name="广州睿狐科技有限公司" if len(self.chunks) == 1 else "",
            next_action=f"{head}后确认批复",
        )


def test_split_covers_the_text_exactly_on_line_boundaries():
    text = _transcript(60_000)
    chunks = split_transcript(text)

    assert "".join(chunk for _, chunk in chunks) == text
    assert all(text[offset : offset + len(chunk)] == chunk for offset, chunk in chunks)
    assert all(len(chunk) <= SEGMENT_SIZE for _, chunk in chunks)
    assert all(chunk.endswith("\n") for _, chunk in chunks[:-1])
    assert split_transcript(text[:20_000]) == [(0, text[:20_000])]


def test_split_cuts_hard_when_a_window_has_no_boundary():
    text = "呢" * 20_001
    chunks = split_transcript(text)

    assert "".join(chunk for _, chunk in chunks) == text
    assert [len(chunk) for _, chunk in chunks] == [6000, 6000, 6000, 2001]


def test_merge_joins_the_segments_and_an_empty_later_next_step_keeps_the_earlier_one():
    text = _transcript(30_000)
    chunks = split_transcript(text)
    parts = [
        (
            offset,
            StructureDraftResult(
                kind_confirmed="FOLLOW_UP",
                content=chunk[:6],
                next_action="确认批复" if offset == 0 else "",
                content_json={"content": chunk[:6], "next_action": "确认批复" if offset == 0 else ""},
            ),
        )
        for offset, chunk in chunks
    ]

    merged = merge_structured("FOLLOW_UP", parts)

    assert merged.content == "\n".join(chunk[:6] for _, chunk in chunks)
    # An empty later next step does not erase the one stated earlier.
    assert merged.next_action == "确认批复" and merged.content_json["next_action"] == "确认批复"


async def test_long_transcript_is_organized_in_segments_with_real_progress(db_session):  # noqa: F811
    text = _transcript(60_000)
    total = len(split_transcript(text))
    structurer = SegmentStructurer()
    reporter = SSEProgressReporter()
    task = _task(db_session)

    task = (
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate(), reporter=reporter
        )
    ).task
    assert "".join(structurer.chunks) == text
    content = task.draft_json["content"]["value"]
    assert all(f"第{chunk.split('：', 1)[0][1:]}" in content for chunk in structurer.chunks)
    assert task.draft_json["next_action"]["value"] == structurer.chunks[-1].split("：", 1)[0] + "后确认批复"
    segments = [
        (data["phase"], data["segment"]["index"], data["segment"]["total"])
        for _, data in reporter.drain()
        if data.get("stage") == "structure"
    ]
    assert segments == [(phase, i, total) for i in range(1, total + 1) for phase in ("start", "done")]


async def test_failed_segment_resumes_without_reorganizing_saved_ones(db_session):  # noqa: F811
    text = _transcript(60_000)
    total = len(split_transcript(text))
    structurer = SegmentStructurer(fail_on=3)
    task = _task(db_session)

    reporter = SSEProgressReporter()
    with pytest.raises(AssistantStageFailure):
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate(), reporter=reporter
        )
    assert ("failed", 3) in [
        (data["phase"], data["segment"]["index"]) for _, data in reporter.drain() if data.get("stage") == "structure"
    ]
    db_session.rollback()
    task = db_session.get(AssistantTask, task.id)

    task = (
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate()
        )
    ).task
    # Two saved segments, one failed call, then the remaining total - 2 segments.
    assert len(structurer.chunks) == 3 + total - 2
    assert "".join(structurer.chunks[3:]) == text[len("".join(structurer.chunks[:2])) :]
    assert task.draft_json["content"]["status"] != "MISSING"


async def test_a_timed_out_segment_is_read_once_more_before_the_turn_fails(db_session):  # noqa: F811
    text = _transcript(60_000)
    total = len(split_transcript(text))
    structurer = SegmentStructurer(timeouts=frozenset({3}))
    reporter = SSEProgressReporter()
    task = (
        await run_activity_intake_pipeline(
            db_session,
            _task(db_session),
            user_text=text,
            structurer=structurer,
            quality_gate=PassGate(),
            reporter=reporter,
        )
    ).task

    assert len(structurer.chunks) == total + 1
    assert structurer.chunks[2] == structurer.chunks[3]
    events = [
        (data["phase"], data["segment"]["index"]) for _, data in reporter.drain() if data.get("stage") == "structure"
    ]
    assert "failed" not in [phase for phase, _ in events]
    # The retry reports again so the overdue-turn sweeper measures its window from the retry.
    assert [phase for phase, index in events if index == 3] == ["start", "start", "done"]
    assert task.draft_json["content"]["status"] != "MISSING"

    # A second timeout on the same segment ends the turn; reprocessing resumes at that segment.
    structurer = SegmentStructurer(timeouts=frozenset({3, 4}))
    task = _task(db_session)
    with pytest.raises(AssistantStageFailure):
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate()
        )
    assert len(structurer.chunks) == 4
    db_session.rollback()
    task = db_session.get(AssistantTask, task.id)

    task = (
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate()
        )
    ).task
    assert structurer.chunks[4] == structurer.chunks[2]
    assert len(structurer.chunks) == 4 + total - 2
    assert task.draft_json["content"]["status"] != "MISSING"


async def test_input_within_one_call_is_organized_once(db_session):  # noqa: F811
    structurer = SegmentStructurer()
    reporter = SSEProgressReporter()
    text = _transcript(19_000)

    await run_activity_intake_pipeline(
        db_session,
        _task(db_session),
        user_text=text,
        structurer=structurer,
        quality_gate=PassGate(),
        reporter=reporter,
    )
    assert structurer.chunks == [text]
    assert all("segment" not in data for _, data in reporter.drain())


def test_input_over_100k_is_refused():
    AssistantInput(kind="text", text="呢" * 100_000)
    with pytest.raises(ValidationError):
        AssistantInput(kind="text", text="呢" * 100_001)


async def test_follow_up_channel_is_classified_from_the_opening_of_a_long_transcript(db_session):  # noqa: F811
    seen: list[str] = []

    class Recording(Structurer):
        async def read(self, db, *, team_id, user_text, question=None):
            reading = getattr(self, "reading", None)
            return reading or as_reading(await self.classify(db, team_id=team_id, user_text=user_text))

        async def classify(self, db, *, team_id, user_text):
            seen.append(user_text)
            return KindDecision(kind="UNCLEAR")

    text = _transcript(30_000)
    outcome = await run_activity_intake_pipeline(
        db_session,
        _task(db_session),
        user_text=text,
        structurer=Recording(),
        quality_gate=PassGate(),
        follow_up=RealFollowUpContext(None),
        reporter=SSEProgressReporter(),
    )

    assert seen == [text[:SINGLE_CALL_LIMIT]]
    assert outcome.waiting is not None

async def test_reprocessing_a_kind_answer_resumes_the_segments_it_left_unread(db_session):  # noqa: F811
    class Unclear(SegmentStructurer):
        async def read(self, db, *, team_id, user_text, question=None):
            reading = getattr(self, "reading", None)
            return reading or as_reading(await self.classify(db, team_id=team_id, user_text=user_text))

        async def classify(self, db, *, team_id, user_text):
            return KindDecision(kind="UNCLEAR")

    text = _transcript(30_000)
    total = len(split_transcript(text))
    structurer = Unclear(timeouts=frozenset({2, 3}))
    coordinator = AssistantCoordinator(structurer=structurer, quality_gate=PassGate())
    task = _task(db_session, goal=text)
    task = (
        await run_activity_intake_pipeline(
            db_session, task, user_text=text, structurer=structurer, quality_gate=PassGate()
        )
    ).task
    answer = AssistantInput(kind="submit_field", choice="OFFLINE_MEETING")
    with pytest.raises(AssistantStageFailure):
        await coordinator.handle_task(db_session, task, answer)
    db_session.rollback()
    task = db_session.get(AssistantTask, task.id)

    # Reprocess replays the same answer; the kind card is gone, the transcript is still unread.
    task = (await coordinator.handle_task(db_session, task, answer)).task
    assert "".join(structurer.chunks[3:]) == text[len(structurer.chunks[0]) :]
    assert len(structurer.chunks) == 3 + total - 1
    assert task.draft_json["content"]["status"] != "MISSING"
