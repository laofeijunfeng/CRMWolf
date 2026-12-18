"""Assistant settings services: preferences, conventions, saved questions, feedback and loop context (CRM-294)."""
# ruff: noqa: RUF001 -- Tests use the exact Chinese copy.

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.config import get_settings
from app.core.database import Base
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.assistant_settings import (
    AssistantEntryFeedback,
    AssistantSavedQuestion,
    AssistantTeamConvention,
    AssistantUserPreference,
)
from app.schemas.assistant_settings import AssistantPreferenceUpdate
from app.services.assistant import conventions, feedback, preferences, saved_questions
from app.services.assistant.conventions import ConventionConflict
from app.services.assistant.loop_context import build_loop_team_conventions, build_loop_user_preferences

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from sqlalchemy.orm import Session

TEAM = 1
USER = 2
OTHER_USER = 3
OTHER_TEAM = 9
MANAGE = "assistant:convention:manage:team"


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kw):
    return "INTEGER"


def _settings_db(extra_tables: tuple[object, ...] = ()) -> Session:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    tables = [
        model.__table__
        for model in (AssistantUserPreference, AssistantTeamConvention, AssistantSavedQuestion, AssistantEntryFeedback)
    ]
    Base.metadata.create_all(engine, tables=[*tables, *extra_tables])
    return sessionmaker(bind=engine)()


def _dispose(session: Session) -> None:
    session.get_bind().dispose()


@pytest.fixture
def db() -> Iterator[Session]:
    session = _settings_db()
    yield session
    _dispose(session)


@pytest.fixture
def feedback_db() -> Iterator[Session]:
    session = _settings_db((AssistantConversation.__table__, AssistantConversationEntry.__table__))
    yield session
    _dispose(session)


def _grant(monkeypatch: pytest.MonkeyPatch, *codes: str) -> None:
    granted = [SimpleNamespace(code=code) for code in codes]
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions", lambda *_args, **_kwargs: granted
    )


def _convention(
    db: Session,
    *,
    team_id: int = TEAM,
    kind: str = "guidance",
    title: str,
    draft: str,
    published: str | None = None,
    enabled: bool = True,
) -> AssistantTeamConvention:
    row = AssistantTeamConvention(
        team_id=team_id,
        kind=kind,
        title=title,
        draft_body=draft,
        published_body=published,
        enabled=enabled,
        created_by=USER,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _conversation(
    db: Session, *, team_id: int = TEAM, user_id: int = USER, public_id: str = "asc_owner", deleted: bool = False
) -> AssistantConversation:
    row = AssistantConversation(
        team_id=team_id,
        user_id=user_id,
        public_id=public_id,
        deleted_time=datetime(2026, 1, 1) if deleted else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _entry(
    db: Session,
    conversation: AssistantConversation,
    *,
    public_id: str,
    state: str = "READY",
    loop_actions: dict[str, object] | None = None,
) -> AssistantConversationEntry:
    command: dict[str, object] = {"operation": "text"}
    if loop_actions is not None:
        command["loop_actions"] = loop_actions
    row = AssistantConversationEntry(
        conversation_id=conversation.id,
        team_id=conversation.team_id,
        user_id=conversation.user_id,
        public_id=public_id,
        client_request_id=f"req-{public_id}",
        input_fingerprint="0" * 64,
        user_text="本月回款多少",
        command_json=command,
        state=state,
        reply_text="回答" if state == "READY" else None,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


# --- preferences -----------------------------------------------------------------------------------


def test_preference_save_rejects_unregistered_default_meaning(db: Session) -> None:
    for meaning in (
        {"ambiguity_key": "revenue", "value": "contract_signed_amount"},  # term is not registered
        {"ambiguity_key": "health", "value": "customer_status_distribution"},  # registered, no executable candidate
        {"ambiguity_key": "performance", "value": "gross_margin"},  # registered term, unregistered meaning
    ):
        with pytest.raises(ValueError, match="这个说法或含义没有登记"):
            preferences.save(
                db, team_id=TEAM, user_id=USER, update=AssistantPreferenceUpdate(default_meanings=[meaning])
            )
    assert db.query(AssistantUserPreference).count() == 0


def test_preference_save_accepts_a_registered_meaning_and_replaces_the_whole_row(db: Session) -> None:
    first = preferences.save(
        db,
        team_id=TEAM,
        user_id=USER,
        update=AssistantPreferenceUpdate(
            role_text=" 华东销售 ",
            default_meanings=[{"ambiguity_key": "performance", "value": "contract_signed_amount"}],
            feedback_sharing="never",
        ),
    )
    assert first.role_text == "华东销售"
    assert [(item.ambiguity_key, item.value, item.term, item.label) for item in first.default_meanings] == [
        ("performance", "contract_signed_amount", "业绩", "有效合同签约额")
    ]
    assert first.feedback_sharing == "never"
    assert first.updated_at is not None

    second = preferences.save(db, team_id=TEAM, user_id=USER, update=AssistantPreferenceUpdate())
    assert (second.role_text, second.default_meanings, second.feedback_sharing) == ("", [], "ask")
    assert db.query(AssistantUserPreference).count() == 1
    # Another member starts from the defaults, never from this row.
    assert preferences.get_view(db, team_id=TEAM, user_id=OTHER_USER).role_text == ""


def test_preference_view_without_a_row_returns_the_defaults(db: Session) -> None:
    assert preferences.get_view(db, team_id=TEAM, user_id=USER).model_dump() == {
        "role_text": "",
        "answer_style_text": "",
        "default_meanings": [],
        "feedback_sharing": "ask",
        "updated_at": None,
    }


def test_list_terms_returns_only_terms_with_executable_candidates(db: Session) -> None:
    terms = preferences.list_terms(db)

    assert [term.key for term in terms] == ["performance"]
    assert [candidate.value for candidate in terms[0].candidates] == [
        "contract_signed_amount",
        "confirmed_payment_amount",
        "won_opportunity_amount",
    ]
    assert all(candidate.label and candidate.definition for candidate in terms[0].candidates)


def test_loop_preferences_keep_registered_meanings_only_and_stay_per_user(db: Session) -> None:
    db.add(
        AssistantUserPreference(
            team_id=TEAM,
            user_id=USER,
            role_text="销售",
            answer_style_text="先给结论",
            default_meanings=[
                {"ambiguity_key": "performance", "value": "won_opportunity_amount"},
                {"ambiguity_key": "performance", "value": "retired_value"},
                {"ambiguity_key": "health", "value": "customer_status_distribution"},
            ],
        )
    )
    db.commit()

    loaded = build_loop_user_preferences(db, team_id=TEAM, user_id=USER)

    assert loaded.model_dump() == {
        "role_text": "销售",
        "answer_style_text": "先给结论",
        # A pair whose candidate the registry retired is dropped so the loop asks instead of guessing.
        "default_meanings": {"performance": "won_opportunity_amount"},
    }
    assert build_loop_user_preferences(db, team_id=TEAM, user_id=OTHER_USER).model_dump() == {
        "role_text": "",
        "answer_style_text": "",
        "default_meanings": {},
    }


# --- conventions -----------------------------------------------------------------------------------


def test_member_sees_only_published_bodies_while_the_manager_sees_drafts(db: Session) -> None:
    _convention(db, title="从未发布", draft="草稿正文")
    published = _convention(db, title="已发布", draft="改过的草稿", published="发布正文")
    disabled = _convention(db, title="已关闭", draft="关闭的正文", published="关闭的正文", enabled=False)
    _convention(db, team_id=OTHER_TEAM, title="别的团队", draft="外团队正文", published="外团队正文")

    member = conventions.list_for(db, team_id=TEAM, user_id=USER, can_manage=False)

    assert [item.public_id for item in member] == [published.public_id, disabled.public_id]
    assert [(item.body, item.draft_body, item.status, item.enabled) for item in member] == [
        ("发布正文", None, "published", True),
        ("关闭的正文", None, "disabled", False),
    ]

    manager = conventions.list_for(db, team_id=TEAM, user_id=USER, can_manage=True)

    assert [item.title for item in manager] == ["从未发布", "已发布", "已关闭"]
    assert [(item.body, item.draft_body, item.status) for item in manager] == [
        ("草稿正文", "草稿正文", "draft"),
        ("改过的草稿", "改过的草稿", "published"),
        ("关闭的正文", None, "disabled"),
    ]


def test_can_manage_follows_the_granted_catalog_permission(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _convention(db, title="草稿", draft="草稿正文")
    _convention(db, title="已发布", draft="发布正文", published="发布正文")

    _grant(monkeypatch)
    assert conventions.can_manage(db, team_id=TEAM, user_id=USER) is False
    assert [item.title for item in conventions.list_for(db, team_id=TEAM, user_id=USER)] == ["已发布"]

    _grant(monkeypatch, "customer:view:own")
    assert conventions.can_manage(db, team_id=TEAM, user_id=USER) is False

    _grant(monkeypatch, "customer:view:own", MANAGE)
    assert conventions.can_manage(db, team_id=TEAM, user_id=USER) is True
    assert [item.title for item in conventions.list_for(db, team_id=TEAM, user_id=USER)] == ["草稿", "已发布"]


def test_publish_enforces_the_in_effect_guidance_budget(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "ASSISTANT_GUIDANCE_MAX_CHARS", 25)
    first = conventions.create(db, team_id=TEAM, user_id=USER, kind="guidance", title="指导一", body="一" * 12)
    published = conventions.publish(
        db, team_id=TEAM, user_id=USER, public_id=first.public_id, expected_version=0
    )
    assert (published.status, published.version) == ("published", 1)
    assert published.published_at is not None
    stored = db.query(AssistantTeamConvention).filter_by(public_id=first.public_id).one()
    assert (stored.published_body, stored.published_by) == ("一" * 12, USER)
    second = conventions.create(db, team_id=TEAM, user_id=USER, kind="guidance", title="指导二", body="二" * 12)
    conventions.publish(db, team_id=TEAM, user_id=USER, public_id=second.public_id, expected_version=0)
    conventions.set_enabled(db, team_id=TEAM, public_id=second.public_id, enabled=False, expected_version=1)
    # Knowledge is fetched on demand and never counts toward the guidance total.
    knowledge = conventions.create(db, team_id=TEAM, user_id=USER, kind="knowledge", title="知识", body="知" * 30)
    conventions.publish(db, team_id=TEAM, user_id=USER, public_id=knowledge.public_id, expected_version=0)
    over = conventions.create(db, team_id=TEAM, user_id=USER, kind="guidance", title="指导三", body="三" * 14)

    with pytest.raises(ValueError, match="生效中的指导合计超过 3 万字") as rejected:
        conventions.publish(db, team_id=TEAM, user_id=USER, public_id=over.public_id, expected_version=0)

    assert not isinstance(rejected.value, ConventionConflict)
    kept = db.query(AssistantTeamConvention).filter_by(public_id=over.public_id).one()
    assert (kept.published_body, kept.version, kept.draft_body) == (None, 0, "三" * 14)

    # Closing the first row frees the budget; reopening it over the total is refused with the same copy.
    conventions.set_enabled(db, team_id=TEAM, public_id=first.public_id, enabled=False, expected_version=1)
    assert conventions.publish(
        db, team_id=TEAM, user_id=USER, public_id=over.public_id, expected_version=0
    ).status == "published"
    with pytest.raises(ValueError, match="生效中的指导合计超过 3 万字"):
        conventions.set_enabled(db, team_id=TEAM, public_id=first.public_id, enabled=True, expected_version=2)


def test_convention_writes_compare_and_set_the_version(db: Session) -> None:
    created = conventions.create(db, team_id=TEAM, user_id=USER, kind="knowledge", title="报价流程", body="先走审批")

    updated = conventions.update(
        db, team_id=TEAM, public_id=created.public_id, expected_version=0, title="报价与审批", body="先走审批，再报价"
    )

    assert (updated.version, updated.title, updated.body, updated.draft_body, updated.status) == (
        1,
        "报价与审批",
        "先走审批，再报价",
        "先走审批，再报价",
        "draft",
    )
    stale: list[Callable[[], object]] = [
        lambda: conventions.update(
            db, team_id=TEAM, public_id=created.public_id, expected_version=0, title="过期", body="过期"
        ),
        lambda: conventions.publish(db, team_id=TEAM, user_id=USER, public_id=created.public_id, expected_version=0),
        lambda: conventions.set_enabled(
            db, team_id=TEAM, public_id=created.public_id, enabled=False, expected_version=0
        ),
        lambda: conventions.delete(db, team_id=TEAM, public_id=created.public_id, expected_version=0),
    ]
    for call in stale:
        with pytest.raises(ConventionConflict, match="这份约定已在别处修改，请刷新后再试"):
            call()
    assert db.query(AssistantTeamConvention).one().title == "报价与审批"


def test_set_enabled_requires_a_published_convention(db: Session) -> None:
    draft = conventions.create(db, team_id=TEAM, user_id=USER, kind="knowledge", title="草稿", body="正文")

    with pytest.raises(ValueError, match="还没有发布") as rejected:
        conventions.set_enabled(db, team_id=TEAM, public_id=draft.public_id, enabled=False, expected_version=0)

    assert not isinstance(rejected.value, ConventionConflict)
    assert db.query(AssistantTeamConvention).one().version == 0


def test_convention_writes_never_reach_another_team(db: Session) -> None:
    created = conventions.create(db, team_id=TEAM, user_id=USER, kind="guidance", title="指导", body="正文")

    with pytest.raises(LookupError):
        conventions.update(db, team_id=OTHER_TEAM, public_id=created.public_id, expected_version=0, body="改写")
    with pytest.raises(LookupError):
        conventions.delete(db, team_id=OTHER_TEAM, public_id=created.public_id, expected_version=0)

    assert db.query(AssistantTeamConvention).one().draft_body == "正文"


def test_loop_conventions_carry_enabled_published_rows_of_the_team_in_id_order(db: Session) -> None:
    _convention(db, title="指导一", draft="指导一正文", published="指导一正文")
    _convention(db, title="未发布指导", draft="草稿")
    _convention(db, title="已关闭指导", draft="已关闭指导正文", published="已关闭指导正文", enabled=False)
    _convention(db, title="指导二", draft="指导二正文", published="指导二正文")
    _convention(db, title="知识一", kind="knowledge", draft="知识一正文", published="知识一正文")
    _convention(
        db, title="已关闭知识", kind="knowledge", draft="已关闭知识正文", published="已关闭知识正文", enabled=False
    )
    _convention(db, title="知识二", kind="knowledge", draft="知识二正文", published="知识二正文")
    _convention(db, title="未发布知识", kind="knowledge", draft="草稿")
    _convention(db, team_id=OTHER_TEAM, title="外团队指导", draft="外团队正文", published="外团队正文")

    loaded = build_loop_team_conventions(db, team_id=TEAM)

    assert loaded.guidance == [
        {"title": "指导一", "text": "指导一正文"},
        {"title": "指导二", "text": "指导二正文"},
    ]
    # Knowledge travels as titles; the body is fetched through lookup_knowledge.
    assert loaded.knowledge == ["知识一", "知识二"]
    assert build_loop_team_conventions(db, team_id=OTHER_TEAM).model_dump() == {
        "guidance": [{"title": "外团队指导", "text": "外团队正文"}],
        "knowledge": [],
    }


# --- saved questions -------------------------------------------------------------------------------


def test_saved_questions_are_per_user_and_listed_newest_first(db: Session) -> None:
    older = saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="旧问法", content="上月的回款", client_request_id="req-older-0001"
    )
    older.last_modified_time = datetime(2026, 1, 1)
    db.commit()
    newer = saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="新问法", content="本周的跟进", client_request_id="req-newer-0001"
    )
    saved_questions.create(
        db,
        team_id=TEAM,
        user_id=OTHER_USER,
        title="同事的问法",
        content="同事的内容",
        client_request_id="req-peer-00001",
    )
    saved_questions.create(
        db,
        team_id=OTHER_TEAM,
        user_id=USER,
        title="外团队问法",
        content="外团队的内容",
        client_request_id="req-other-team",
    )

    assert [item.public_id for item in saved_questions.list_own(db, team_id=TEAM, user_id=USER)] == [
        newer.public_id,
        older.public_id,
    ]
    assert saved_questions.list_own(db, team_id=OTHER_TEAM, user_id=USER)[0].title == "外团队问法"


def test_saved_question_create_replays_the_same_client_request_id(db: Session) -> None:
    first = saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="问法", content="本月回款", client_request_id="req-same-000001"
    )

    replayed = saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="改了标题", content="改了内容", client_request_id="req-same-000001"
    )
    peer = saved_questions.create(
        db, team_id=TEAM, user_id=OTHER_USER, title="问法", content="本月回款", client_request_id="req-same-000001"
    )

    assert (replayed.public_id, replayed.title, replayed.content) == (first.public_id, "问法", "本月回款")
    # The key is scoped to one member: somebody else may reuse it for their own question.
    assert peer.public_id != first.public_id
    assert db.query(AssistantSavedQuestion).count() == 2


def test_saved_question_create_caps_the_questions_per_member(db: Session) -> None:
    limit = get_settings().ASSISTANT_SAVED_QUESTIONS_MAX
    for index in range(limit):
        saved_questions.create(
            db,
            team_id=TEAM,
            user_id=USER,
            title=f"问法{index}",
            content="内容",
            client_request_id=f"req-cap-{index:08d}",
        )

    with pytest.raises(ValueError, match="我的问法最多保存 50 条"):
        saved_questions.create(
            db, team_id=TEAM, user_id=USER, title="多出的一条", content="内容", client_request_id="req-cap-overflow"
        )
    # At the cap a replay still returns the saved question, and another member has their own cap.
    assert saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="问法0", content="内容", client_request_id="req-cap-00000000"
    ).title == "问法0"
    assert saved_questions.create(
        db, team_id=TEAM, user_id=OTHER_USER, title="同事的问法", content="内容", client_request_id="req-cap-peer"
    ).public_id
    assert db.query(AssistantSavedQuestion).filter_by(user_id=USER).count() == limit


def test_saved_question_update_and_delete_only_reach_the_members_own_rows(db: Session) -> None:
    created = saved_questions.create(
        db, team_id=TEAM, user_id=USER, title="问法", content="内容", client_request_id="req-update-0001"
    )
    forbidden: list[Callable[[], object]] = [
        lambda: saved_questions.update(
            db, team_id=TEAM, user_id=OTHER_USER, public_id=created.public_id, title="x", content="y"
        ),
        lambda: saved_questions.update(
            db, team_id=OTHER_TEAM, user_id=USER, public_id=created.public_id, title="x", content="y"
        ),
        lambda: saved_questions.delete(db, team_id=TEAM, user_id=OTHER_USER, public_id=created.public_id),
        lambda: saved_questions.update(db, team_id=TEAM, user_id=USER, public_id="asq_missing", title="x", content="y"),
        lambda: saved_questions.delete(db, team_id=TEAM, user_id=USER, public_id="asq_missing"),
    ]
    for call in forbidden:
        with pytest.raises(LookupError):
            call()

    updated = saved_questions.update(
        db, team_id=TEAM, user_id=USER, public_id=created.public_id, title="新标题", content="新内容"
    )

    assert (updated.public_id, updated.title, updated.content) == (created.public_id, "新标题", "新内容")
    saved_questions.delete(db, team_id=TEAM, user_id=USER, public_id=created.public_id)
    assert saved_questions.list_own(db, team_id=TEAM, user_id=USER) == []


# --- feedback --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sharing", "consent", "shared"),
    [
        ("always", False, True),
        ("ask", True, True),
        ("ask", False, False),
        ("never", True, False),
    ],
)
def test_feedback_sharing_follows_the_saved_preference(
    feedback_db: Session, sharing: str, consent: bool, shared: bool
) -> None:
    preferences.save(
        feedback_db, team_id=TEAM, user_id=USER, update=AssistantPreferenceUpdate(feedback_sharing=sharing)
    )
    entry = _entry(feedback_db, _conversation(feedback_db), public_id="acm_reply_1", loop_actions={"read_only": True})

    result = feedback.record(
        feedback_db,
        team_id=TEAM,
        user_id=USER,
        conversation_id="asc_owner",
        entry_id=entry.public_id,
        rating="not_useful",
        share_consent=consent,
    )

    assert result.model_dump() == {"rating": "not_useful", "shared": shared}
    assert feedback_db.query(AssistantEntryFeedback).one().shared is shared


def test_feedback_without_a_preference_asks_for_consent_and_keeps_one_row_per_entry(
    feedback_db: Session,
) -> None:
    entry = _entry(feedback_db, _conversation(feedback_db), public_id="acm_reply_1", loop_actions={"read_only": True})

    declined = feedback.record(
        feedback_db,
        team_id=TEAM,
        user_id=USER,
        conversation_id="asc_owner",
        entry_id=entry.public_id,
        rating="useful",
        share_consent=False,
    )
    accepted = feedback.record(
        feedback_db,
        team_id=TEAM,
        user_id=USER,
        conversation_id="asc_owner",
        entry_id=entry.public_id,
        rating="not_useful",
        share_consent=True,
    )

    assert declined.model_dump() == {"rating": "useful", "shared": False}
    assert accepted.model_dump() == {"rating": "not_useful", "shared": True}
    row = feedback_db.query(AssistantEntryFeedback).one()
    assert (row.rating, row.shared, row.team_id, row.user_id, row.entry_public_id) == (
        "not_useful",
        True,
        TEAM,
        USER,
        entry.public_id,
    )


def test_feedback_rejects_entries_that_are_not_the_members_own_read_only_answer(feedback_db: Session) -> None:
    owner = _conversation(feedback_db)
    _entry(feedback_db, owner, public_id="acm_write", loop_actions={"read_only": False})
    _entry(feedback_db, owner, public_id="acm_plain")
    _entry(feedback_db, owner, public_id="acm_running", state="ROUTING", loop_actions={"read_only": True})
    peer = _conversation(feedback_db, user_id=OTHER_USER, public_id="asc_peer")
    _entry(feedback_db, peer, public_id="acm_peer", loop_actions={"read_only": True})
    _entry(feedback_db, owner, public_id="acm_ready", loop_actions={"read_only": True})
    deleted = _conversation(feedback_db, public_id="asc_deleted", deleted=True)
    _entry(feedback_db, deleted, public_id="acm_deleted", loop_actions={"read_only": True})
    other_team = _conversation(feedback_db, team_id=OTHER_TEAM, public_id="asc_team9")
    _entry(feedback_db, other_team, public_id="acm_team9", loop_actions={"read_only": True})

    for conversation_id, entry_id in [
        ("asc_owner", "acm_write"),  # a write answer is never rated
        ("asc_owner", "acm_plain"),  # no read-only answer was recorded on it
        ("asc_owner", "acm_running"),  # not finished
        ("asc_owner", "acm_peer"),  # the entry belongs to another conversation
        ("asc_peer", "acm_peer"),  # somebody else's conversation
        ("asc_owner", "acm_missing"),
        ("asc_missing", "acm_ready"),
        ("asc_deleted", "acm_deleted"),
        ("asc_team9", "acm_team9"),
    ]:
        with pytest.raises(LookupError):
            feedback.record(
                feedback_db,
                team_id=TEAM,
                user_id=USER,
                conversation_id=conversation_id,
                entry_id=entry_id,
                rating="useful",
                share_consent=True,
            )

    assert feedback_db.query(AssistantEntryFeedback).count() == 0
