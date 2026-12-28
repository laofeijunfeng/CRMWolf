"""Uncovered questions: one record per entry, and the weekly report bucketed by ISO week (CRM-295)."""
# ruff: noqa: RUF001 -- the strings under test are Chinese copy with native punctuation.

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, cast

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.crud.assistant_uncovered_question import insert_if_absent, team_rows_since
from app.models.assistant_uncovered_question import AssistantUncoveredQuestion
from app.services.assistant import uncovered_questions
from app.services.assistant.uncovered_questions import (
    UNCOVERED_REASONS,
    list_uncovered_questions,
    record_uncovered_question,
    weekly_uncovered_questions,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from sqlalchemy.engine import Connection, Engine

TEAM = 1
OTHER_TEAM = 9
USER = 2
CONVERSATION = 7
NOT_IN_CRM = "not_in_crm"
UNSUPPORTED = "unsupported_combination"
NO_COUNTS = dict.fromkeys(UNCOVERED_REASONS, 0)


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element: BigInteger, compiler: object, **kw: object) -> str:
    return "INTEGER"


def _transactional(engine: Engine) -> Engine:
    """Make SQLite sessions use real transactions, the way MySQL does.

    pysqlite alone begins a transaction only before a DML statement, so a savepoint taken after a bare SELECT would
    start a transaction of its own and be committed by its release.
    """

    @event.listens_for(engine, "connect")
    def stop_the_driver_from_beginning(dbapi_connection: Any, record: Any) -> None:
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def begin(conn: Connection) -> None:
        conn.exec_driver_sql("BEGIN")

    return engine


def _file_engine(path: Path) -> Engine:
    # A file keeps sessions on separate connections, so one session's uncommitted work is invisible to another.
    engine = create_engine(f"sqlite:///{path / 'uncovered.db'}")
    Base.metadata.create_all(engine, tables=[AssistantUncoveredQuestion.__table__])
    return engine


def _committed_rows(engine: Engine) -> list[tuple[str, str]]:
    """What another connection can see: only what has been committed."""
    with Session(engine) as reader:
        return [(row.entry_public_id, row.detail) for row in reader.query(AssistantUncoveredQuestion)]


@pytest.fixture
def db() -> Iterator[Session]:
    engine = _transactional(
        create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    )
    Base.metadata.create_all(engine, tables=[AssistantUncoveredQuestion.__table__])
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


def _freeze(monkeypatch: pytest.MonkeyPatch, now: datetime) -> None:
    monkeypatch.setattr(uncovered_questions, "business_now", lambda: now)


def _record(
    db: Session,
    entry: str,
    *,
    reason: str | None = NOT_IN_CRM,
    detail: str = "缺回款记录",
    team_id: int = TEAM,
    question: str = "",
) -> bool:
    return record_uncovered_question(
        db,
        team_id=team_id,
        user_id=USER,
        conversation_id=CONVERSATION,
        entry_public_id=entry,
        reason=reason,
        detail=detail,
        question=question,
    )


def _row(
    db: Session,
    entry: str,
    at: datetime,
    *,
    reason: str = NOT_IN_CRM,
    detail: str = "",
    team_id: int = TEAM,
    status: str = "OPEN",
    tags_json: dict[str, list[str]] | None = None,
    resolution_kind: str | None = None,
    resolution_ref: str | None = None,
    resolution_case: str | None = None,
    resolution_note: str | None = None,
) -> None:
    db.add(
        AssistantUncoveredQuestion(
            team_id=team_id,
            user_id=USER,
            conversation_id=CONVERSATION,
            entry_public_id=entry,
            reason=reason,
            detail=detail,
            status=status,
            tags_json=tags_json,
            resolution_kind=resolution_kind,
            resolution_ref=resolution_ref,
            resolution_case=resolution_case,
            resolution_note=resolution_note,
            created_time=at,
        )
    )
    db.commit()


def _at(day: date, hour: int = 10, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute))


def _iso_week(day: date) -> str:
    """``YYYY-Www`` taken from the standard library's calendar, so a wrong ISO year cannot be typed in by hand."""
    iso = day.isocalendar()
    return f"{iso.year:04d}-W{iso.week:02d}"


def _iso_monday(day: date) -> str:
    iso = day.isocalendar()
    return date.fromisocalendar(iso.year, iso.week, 1).isoformat()


# --- recording -------------------------------------------------------------------------------------


def test_an_entry_is_recorded_once_and_the_caller_hears_whether_a_row_was_written(db: Session) -> None:
    first = _record(db, "acm_reply_1", detail="缺回款记录")
    again = _record(db, "acm_reply_1", reason=UNSUPPORTED, detail="换了个原因")
    other_entry = _record(db, "acm_reply_2", reason=UNSUPPORTED, detail="")

    assert (first, again, other_entry) == (True, False, True)
    rows = db.query(AssistantUncoveredQuestion).order_by(AssistantUncoveredQuestion.id)
    assert [
        (row.team_id, row.user_id, row.conversation_id, row.entry_public_id, row.reason, row.detail)
        for row in rows
    ] == [
        (TEAM, USER, CONVERSATION, "acm_reply_1", NOT_IN_CRM, "缺回款记录"),
        (TEAM, USER, CONVERSATION, "acm_reply_2", UNSUPPORTED, ""),
    ]


def test_the_same_entry_recorded_by_another_team_is_that_teams_record_not_a_duplicate(db: Session) -> None:
    assert _record(db, "acm_reply_1", detail="本团队") is True
    assert _record(db, "acm_reply_1", detail="外团队", team_id=OTHER_TEAM) is True

    assert db.query(AssistantUncoveredQuestion).count() == 2


@pytest.mark.parametrize("reason", ["unknown_reason", "", None])
def test_a_reason_outside_the_known_five_writes_nothing(db: Session, reason: str | None) -> None:
    assert _record(db, "acm_reply_1", reason=reason) is False

    db.commit()
    assert db.query(AssistantUncoveredQuestion).count() == 0


def test_detail_is_cut_to_one_thousand_characters(db: Session) -> None:
    assert _record(db, "acm_reply_1", detail="缺" * 1000) is True
    assert _record(db, "acm_reply_2", detail="缺" * 1001) is True

    assert [row.detail for row in db.query(AssistantUncoveredQuestion).order_by(AssistantUncoveredQuestion.id)] == [
        "缺" * 1000,
        "缺" * 1000,
    ]


def test_the_owners_own_sentence_is_never_stored_in_the_detail(db: Session) -> None:
    question = "今天天气怎么样，另外云杉科技有几个商机"

    assert _record(db, "acm_reply_1", detail=f"用户问「{question}」，天气不在 CRM 范围", question=question) is True
    assert _record(db, "acm_reply_2", detail="缺回款记录", question=question) is True

    assert [row.detail for row in db.query(AssistantUncoveredQuestion).order_by(AssistantUncoveredQuestion.id)] == [
        "用户问「…」，天气不在 CRM 范围",
        "缺回款记录",
    ]
    assert all(question not in (row.detail or "") for row in db.query(AssistantUncoveredQuestion))


def test_recording_leaves_the_commit_and_the_rollback_to_the_caller(tmp_path: Path) -> None:
    engine = _transactional(_file_engine(tmp_path))
    with Session(engine) as writer:
        assert _record(writer, "acm_reply_1") is True
        # The record is part of the entry completion: invisible until that commits, gone when that rolls back.
        assert _committed_rows(engine) == []
        writer.rollback()
        assert _committed_rows(engine) == []

        assert _record(writer, "acm_reply_2") is True
        writer.commit()
        assert _committed_rows(engine) == [("acm_reply_2", "缺回款记录")]
    engine.dispose()


def test_a_concurrent_record_of_the_same_entry_is_not_a_duplicate_nor_a_failure(tmp_path: Path) -> None:
    # pysqlite's default mode holds no transaction open after a bare SELECT, which is what lets the other
    # completion commit between this session's check and its insert; on MySQL the same interleaving needs no setup.
    engine = _file_engine(tmp_path)
    completions_elsewhere: list[bool] = []

    def finish_the_same_entry_elsewhere(session: Session, flush_context: object, instances: object) -> None:
        # Between this session's "not recorded yet" check and its insert, another completion commits the entry.
        if not completions_elsewhere:
            with Session(engine) as second:
                completions_elsewhere.append(_record(second, "acm_reply_1", detail="先到"))
                second.commit()

    # The other completion lands while this session is between its check and its insert.
    with Session(engine) as first:
        event.listen(first, "before_flush", finish_the_same_entry_elsewhere)

        assert _record(first, "acm_reply_1", detail="后到") is False

        event.remove(first, "before_flush", finish_the_same_entry_elsewhere)
        assert completions_elsewhere == [True]
        assert _committed_rows(engine) == [("acm_reply_1", "先到")]
        # The session is still usable for the entry completion it was in the middle of.
        assert _record(first, "acm_reply_2") is True
        first.commit()
    assert _committed_rows(engine) == [("acm_reply_1", "先到"), ("acm_reply_2", "缺回款记录")]
    engine.dispose()


def test_an_integrity_error_that_is_not_the_entry_race_is_raised_not_swallowed(db: Session) -> None:
    with pytest.raises(IntegrityError):
        insert_if_absent(
            db,
            team_id=cast("int", None),
            user_id=USER,
            conversation_id=CONVERSATION,
            entry_public_id="acm_reply_1",
            reason=NOT_IN_CRM,
            detail="",
        )


def test_team_rows_since_reads_the_teams_rows_from_that_moment_on_oldest_first(db: Session) -> None:
    _row(db, "before", datetime(2026, 11, 22, 23, 59, 59))
    _row(db, "tie_first", datetime(2026, 11, 24, 8, 0))
    _row(db, "at_since", datetime(2026, 11, 23, 0, 0))
    _row(db, "tie_second", datetime(2026, 11, 24, 8, 0))
    _row(db, "theirs", datetime(2026, 11, 25, 0, 0), team_id=OTHER_TEAM)

    rows = team_rows_since(db, team_id=TEAM, since=datetime(2026, 11, 23))

    # ``since`` is inclusive; rows sharing a time keep their insertion order.
    assert [(row.entry_public_id, row.created_time) for row in rows] == [
        ("at_since", datetime(2026, 11, 23, 0, 0)),
        ("tie_first", datetime(2026, 11, 24, 8, 0)),
        ("tie_second", datetime(2026, 11, 24, 8, 0)),
    ]


# --- weekly report ---------------------------------------------------------------------------------


def test_rows_land_in_their_iso_week_and_every_week_of_the_range_is_reported_oldest_first(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))  # Wednesday of 2026-W51
    _row(db, "before_the_range", datetime(2026, 11, 22, 23, 59, 59))  # Sunday 23:59:59 of the week before
    _row(db, "first_monday_midnight", datetime(2026, 11, 23, 0, 0))  # the range starts here, inclusive
    _row(db, "sunday_night", datetime(2026, 12, 6, 23, 59, 59), reason=UNSUPPORTED)
    _row(db, "monday_morning", datetime(2026, 12, 14, 8, 0))
    _row(db, "later_same_day", datetime(2026, 12, 14, 12, 0), detail="缺什么")

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=4)

    assert [(item.week, item.week_start, item.total) for item in result.weeks] == [
        (_iso_week(date(2026, 11, 23)), "2026-11-23", 1),
        (_iso_week(date(2026, 12, 6)), "2026-11-30", 1),
        (_iso_week(date(2026, 12, 7)), "2026-12-07", 0),
        (_iso_week(date(2026, 12, 14)), "2026-12-14", 2),
    ]
    # The label format of the contract: ISO year, "W", two-digit ISO week; the Monday as the week start.
    assert (result.weeks[3].week, result.weeks[3].week_start) == ("2026-W51", "2026-12-14")
    assert [item.by_reason for item in result.weeks] == [
        {**NO_COUNTS, NOT_IN_CRM: 1},
        {**NO_COUNTS, UNSUPPORTED: 1},
        NO_COUNTS,
        {**NO_COUNTS, NOT_IN_CRM: 2},
    ]
    assert result.total == 4 == sum(item.total for item in result.weeks)
    assert [(item.week, item.reason, item.detail, item.created_time) for item in result.examples] == [
        ("2026-W51", NOT_IN_CRM, "缺什么", "2026-12-14T12:00:00"),
        ("2026-W51", NOT_IN_CRM, "", "2026-12-14T08:00:00"),
        ("2026-W49", UNSUPPORTED, "", "2026-12-06T23:59:59"),
        ("2026-W48", NOT_IN_CRM, "", "2026-11-23T00:00:00"),
    ]


def test_every_reason_the_loop_can_record_is_recorded(db: Session) -> None:
    for index, reason in enumerate(UNCOVERED_REASONS):
        assert _record(db, f"acm_reply_{index}", reason=reason) is True

    assert [row.reason for row in db.query(AssistantUncoveredQuestion).order_by(AssistantUncoveredQuestion.id)] == list(
        UNCOVERED_REASONS
    )


def test_each_record_is_counted_in_exactly_one_line_of_the_breakdown(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))
    for index, reason in enumerate(UNCOVERED_REASONS):
        _row(db, f"acm_reply_{index}", _at(date(2026, 12, 15), 9 + index), reason=reason)

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=1)

    # Whatever reasons the loop may record one day, no record falls outside the breakdown.
    assert result.total == len(UNCOVERED_REASONS)
    assert (result.weeks[0].total, sum(result.weeks[0].by_reason.values())) == (len(UNCOVERED_REASONS),) * 2
    assert sorted(result.weeks[0].by_reason.values(), reverse=True) == [1] * len(UNCOVERED_REASONS) + [0] * (
        len(result.weeks[0].by_reason) - len(UNCOVERED_REASONS)
    )


def test_late_december_and_early_january_days_share_the_iso_week_of_the_iso_year(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(monkeypatch, _at(date(2027, 1, 6)))  # Wednesday of 2027-W01
    _row(db, "december_sunday", datetime(2026, 12, 27, 23, 59, 59))
    for index, day in enumerate((date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 1))):
        _row(db, f"week_53_{index}", _at(day))
    _row(db, "first_monday_of_2027", datetime(2027, 1, 4, 0, 0))

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=3)

    # 2026 is a long ISO year: Dec 29 to 31 are its week 53, and Jan 1 to 3 2027 belong to that same week.
    # The ISO year of these days is 2026 although the calendar year of the last two is 2027.
    assert date(2026, 12, 31).isocalendar().year == 2026
    assert date(2027, 1, 1).isocalendar().year == 2026 != date(2027, 1, 1).year
    assert [item.week for item in result.weeks] == [
        _iso_week(date(2026, 12, 27)),
        _iso_week(date(2026, 12, 29)),
        _iso_week(date(2027, 1, 4)),
    ]
    assert (result.weeks[1].week, result.weeks[1].week_start) == (
        _iso_week(date(2027, 1, 1)),
        _iso_monday(date(2026, 12, 29)),
    )
    assert (result.weeks[1].week, result.weeks[1].week_start) == ("2026-W53", "2026-12-28")
    assert [item.total for item in result.weeks] == [1, 3, 1]
    assert [item.week for item in result.examples] == [
        _iso_week(date(2027, 1, 4)),
        _iso_week(date(2027, 1, 1)),
        _iso_week(date(2026, 12, 31)),
        _iso_week(date(2026, 12, 29)),
        _iso_week(date(2026, 12, 27)),
    ]


def test_a_december_day_can_belong_to_the_first_week_of_the_next_iso_year(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(monkeypatch, _at(date(2026, 1, 2)))  # Friday of 2026-W01
    _row(db, "december_sunday", datetime(2025, 12, 28, 23, 59, 59))
    _row(db, "december_monday", _at(date(2025, 12, 29), 8))
    _row(db, "new_year", _at(date(2026, 1, 1), 8))

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=2)

    # Dec 29 2025 is the Monday of 2026-W01: its ISO year is 2026 although its calendar year is 2025.
    assert date(2025, 12, 29).isocalendar().year == 2026 != date(2025, 12, 29).year
    assert [(item.week, item.week_start, item.total) for item in result.weeks] == [
        (_iso_week(date(2025, 12, 28)), _iso_monday(date(2025, 12, 28)), 1),
        (_iso_week(date(2025, 12, 29)), _iso_monday(date(2025, 12, 29)), 2),
    ]
    assert (result.weeks[1].week, result.weeks[1].week_start) == ("2026-W01", "2025-12-29")


@pytest.mark.parametrize("weeks", [1, 52])
def test_the_range_has_exactly_the_requested_weeks_including_the_current_and_the_empty_ones(
    db: Session, monkeypatch: pytest.MonkeyPatch, weeks: int
) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))
    _row(db, "last_week", _at(date(2026, 12, 9)))

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=weeks)

    assert len(result.weeks) == weeks
    assert (result.weeks[-1].week, result.weeks[-1].week_start) == ("2026-W51", "2026-12-14")
    assert result.weeks[-1].total == 0 and result.weeks[-1].by_reason == NO_COUNTS
    assert sum(item.total for item in result.weeks) == result.total == (1 if weeks == 52 else 0)
    assert len(result.examples) == result.total


def test_the_report_spans_twelve_weeks_by_default_and_is_empty_without_records(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))

    result = weekly_uncovered_questions(db, team_id=TEAM)

    assert len(result.weeks) == 12
    assert (result.weeks[0].week, result.weeks[0].week_start) == ("2026-W40", "2026-09-28")
    assert all(item.total == 0 and item.by_reason == NO_COUNTS for item in result.weeks)
    assert (result.total, result.examples) == (0, [])


@pytest.mark.parametrize("weeks", [0, 53, -1])
def test_weeks_outside_one_to_fifty_two_are_rejected(db: Session, weeks: int) -> None:
    with pytest.raises(ValueError):
        weekly_uncovered_questions(db, team_id=TEAM, weeks=weeks)


def test_another_teams_rows_never_appear_in_the_report(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))
    _row(db, "mine", _at(date(2026, 12, 15), 9), detail="本团队")
    # Another team's newest record, under the same entry id: that team's record, not this team's duplicate.
    _row(db, "mine", _at(date(2026, 12, 16), 9), detail="外团队", team_id=OTHER_TEAM)
    _row(db, "theirs", _at(date(2026, 12, 16), 9, 30), reason=UNSUPPORTED, detail="外团队二", team_id=OTHER_TEAM)

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=1)

    assert result.total == 1
    assert (result.weeks[0].total, result.weeks[0].by_reason) == (1, {**NO_COUNTS, NOT_IN_CRM: 1})
    assert [item.detail for item in result.examples] == ["本团队"]


def test_examples_are_the_twenty_newest_records_newest_first(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _freeze(monkeypatch, _at(date(2026, 12, 16)))
    monday = datetime(2026, 12, 14)
    for index in range(25):
        _row(db, f"entry_{index:02d}", monday + timedelta(minutes=index), detail=f"缺 {index}")
    _row(db, "same_minute", monday + timedelta(minutes=24), detail="同一分钟")  # ties go to the later record
    _row(db, "theirs", _at(date(2026, 12, 16), 9), detail="外团队", team_id=OTHER_TEAM)  # newer than all of ours

    result = weekly_uncovered_questions(db, team_id=TEAM, weeks=4)

    assert result.total == 26 and result.weeks[-1].total == 26
    assert [item.detail for item in result.examples] == ["同一分钟", *[f"缺 {index}" for index in range(24, 5, -1)]]
    assert (result.examples[0].week, result.examples[0].reason, result.examples[0].created_time) == (
        "2026-W51",
        NOT_IN_CRM,
        "2026-12-14T00:24:00",
    )


# --- admin backlog list & search (Q1=A) ------------------------------------------------------------


def test_list_uncovered_questions_search_matches_fields_tags_resolution_and_reason_labels(db: Session) -> None:
    base = datetime(2026, 12, 21, 9, 0)  # 2026-W52
    _row(
        db,
        "by_detail",
        base,
        reason=NOT_IN_CRM,
        detail="缺少客户毛利率字段",
        tags_json={"objects": ["Contract"], "fields": ["contract.actual_margin"], "calibers": ["rule:gross_margin"]},
    )
    _row(
        db,
        "by_resolution",
        base + timedelta(minutes=1),
        reason=UNSUPPORTED,
        detail="跨对象组合统计",
        status="RESOLVED",
        resolution_kind="registry",
        resolution_ref="Metric.NetRetention",
        resolution_case="gc_Net_Retention_Parity",
        resolution_note="已补充留存口径",
    )
    _row(
        db,
        "by_dismiss_note",
        base + timedelta(minutes=2),
        reason="out_of_scope",
        detail="天气查询",
        status="DISMISSED",
        resolution_note="非 CRM 业务范围",
    )

    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="毛利率").items] == [
        "by_detail"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="  CONTRACT ").items] == [
        "by_detail"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="ACTUAL_MARGIN").items] == [
        "by_detail"
    ]
    assert [
        item.entry_public_id
        for item in list_uncovered_questions(db, team_id=TEAM, q="rule:gross_margin").items
    ] == ["by_detail"]
    assert [
        item.entry_public_id
        for item in list_uncovered_questions(db, team_id=TEAM, q="metric.netretention").items
    ] == ["by_resolution"]
    assert [
        item.entry_public_id
        for item in list_uncovered_questions(db, team_id=TEAM, q="GC_NET_RETENTION").items
    ] == ["by_resolution"]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="留存口径").items] == [
        "by_resolution"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="缺少数据或字段").items] == [
        "by_detail"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="暂不支持组合").items] == [
        "by_resolution"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="超出能力范围").items] == [
        "by_dismiss_note"
    ]
    assert [item.entry_public_id for item in list_uncovered_questions(db, team_id=TEAM, q="2026-w52").items] == [
        "by_dismiss_note",
        "by_resolution",
        "by_detail",
    ]


def test_list_uncovered_questions_search_paginates_on_filtered_total(db: Session) -> None:
    base = datetime(2026, 12, 21, 9, 0)
    for index in range(5):
        _row(db, f"match_{index}", base + timedelta(minutes=index), detail=f"毛利率缺口 #{index}")
    for index in range(3):
        _row(db, f"other_{index}", base + timedelta(minutes=10 + index), detail=f"无关记录 {index}")

    page1 = list_uncovered_questions(db, team_id=TEAM, q="毛利率", limit=2, offset=0)
    page2 = list_uncovered_questions(db, team_id=TEAM, q="毛利率", limit=2, offset=2)
    page3 = list_uncovered_questions(db, team_id=TEAM, q="毛利率", limit=2, offset=4)

    assert page1.total == 5
    assert [item.entry_public_id for item in page1.items] == ["match_4", "match_3"]
    assert page2.total == 5
    assert [item.entry_public_id for item in page2.items] == ["match_2", "match_1"]
    assert page3.total == 5
    assert [item.entry_public_id for item in page3.items] == ["match_0"]


def test_list_uncovered_questions_search_preserves_team_isolation(db: Session) -> None:
    base = datetime(2026, 12, 21, 9, 0)
    _row(db, "mine", base, detail="专属毛利率指标", team_id=TEAM)
    _row(db, "theirs", base + timedelta(minutes=1), detail="专属毛利率指标", team_id=OTHER_TEAM)

    result = list_uncovered_questions(db, team_id=TEAM, q="专属毛利率")

    assert result.total == 1
    assert [item.entry_public_id for item in result.items] == ["mine"]
