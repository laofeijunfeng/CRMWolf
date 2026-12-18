"""Assistant settings HTTP contracts: ownership, server-side permission and error mapping (CRM-294)."""
# ruff: noqa: RUF001 -- Tests use the exact Chinese copy.

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api import assistant_settings
from app.core import deps
from app.core.config import get_settings
from app.core.database import Base, get_db
from app.models.assistant_settings import (
    AssistantEntryFeedback,
    AssistantSavedQuestion,
    AssistantTeamConvention,
    AssistantUserPreference,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.orm import Session

BASE = "/v1/assistant"
TEAM = 1
USER = 2
OTHER_USER = 3
MANAGE = "assistant:convention:manage:team"
CONVENTIONS = [
    lambda: ("POST", f"{BASE}/conventions", {"kind": "guidance", "title": "称呼", "body": "称呼客户为「您」。"}),
    lambda: ("PATCH", f"{BASE}/conventions/atc_x", {"title": "新标题", "expected_version": 0}),
    lambda: ("POST", f"{BASE}/conventions/atc_x/publish", {"expected_version": 0}),
    lambda: ("POST", f"{BASE}/conventions/atc_x/enabled", {"enabled": False, "expected_version": 0}),
    lambda: ("DELETE", f"{BASE}/conventions/atc_x", {"expected_version": 0}),
]


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(
        engine,
        tables=[
            model.__table__
            for model in (
                AssistantUserPreference,
                AssistantTeamConvention,
                AssistantSavedQuestion,
                AssistantEntryFeedback,
            )
        ],
    )
    session = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(assistant_settings.router)
    state = SimpleNamespace(db=session, permissions=[], user=SimpleNamespace(id=USER))

    def _session() -> Iterator[Session]:
        yield session

    app.dependency_overrides[get_db] = _session
    app.dependency_overrides[deps.get_current_user_team] = lambda: TEAM
    app.dependency_overrides[deps.get_current_active_user] = lambda: state.user
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [SimpleNamespace(code=code) for code in state.permissions],
    )
    state.client = TestClient(app)
    yield state
    session.close()
    engine.dispose()


def _send(env: SimpleNamespace, method: str, path: str, body: object = None):
    return env.client.request(method, path, json=body) if body is not None else env.client.request(method, path)


def test_convention_writes_are_forbidden_without_the_permission(env: SimpleNamespace) -> None:
    for prepare in CONVENTIONS:
        method, path, body = prepare()
        assert _send(env, method, path, body).status_code == 403, (method, path)

    assert env.db.query(AssistantTeamConvention).count() == 0
    # Reading stays open to every member.
    assert env.client.get(f"{BASE}/conventions").status_code == 200


def test_convention_lifecycle_maps_service_errors_and_hides_drafts_from_members(env: SimpleNamespace) -> None:
    env.permissions.append(MANAGE)
    created = env.client.post(
        f"{BASE}/conventions", json={"kind": "guidance", "title": " 称呼 ", "body": " 称呼客户为「您」。 "}
    )

    assert created.status_code == 201
    convention = created.json()
    path = f"{BASE}/conventions/{convention['public_id']}"
    assert (
        convention["title"],
        convention["body"],
        convention["draft_body"],
        convention["status"],
        convention["version"],
        convention["enabled"],
        convention["published_at"],
    ) == ("称呼", "称呼客户为「您」。", "称呼客户为「您」。", "draft", 0, True, None)

    unpublished = env.client.post(f"{path}/enabled", json={"enabled": False, "expected_version": 0})
    assert (unpublished.status_code, unpublished.json()["detail"]) == (422, "这份约定还没有发布，发布后才能启用或关闭")
    stale = env.client.patch(path, json={"title": "新标题", "expected_version": 5})
    assert (stale.status_code, stale.json()["detail"]) == (409, "这份约定已在别处修改，请刷新后再试")
    missing = env.client.patch(f"{BASE}/conventions/atc_missing", json={"title": "新标题", "expected_version": 0})
    assert missing.status_code == 404
    assert _send(env, "DELETE", path).status_code == 422  # the version travels in the body
    assert env.db.query(AssistantTeamConvention).one().version == 0

    published = env.client.post(f"{path}/publish", json={"expected_version": 0})

    assert published.status_code == 200
    assert (published.json()["status"], published.json()["version"]) == ("published", 1)
    assert published.json()["published_at"]
    edited = env.client.patch(path, json={"body": "改过的正文", "expected_version": 1})
    assert [edited.json()[key] for key in ("body", "draft_body", "status")] == ["改过的正文", "改过的正文", "published"]

    env.permissions.clear()
    member_view = [
        (item["body"], item["draft_body"], item["status"]) for item in env.client.get(f"{BASE}/conventions").json()
    ]

    assert member_view == [("称呼客户为「您」。", None, "published")]

    env.permissions.append(MANAGE)
    disabled = env.client.post(f"{path}/enabled", json={"enabled": False, "expected_version": 2})
    assert (disabled.status_code, disabled.json()["status"], disabled.json()["enabled"]) == (200, "disabled", False)
    env.permissions.clear()
    assert [item["status"] for item in env.client.get(f"{BASE}/conventions").json()] == ["disabled"]

    env.permissions.append(MANAGE)
    assert _send(env, "DELETE", path, {"expected_version": 1}).status_code == 409
    assert _send(env, "DELETE", path, {"expected_version": 3}).status_code == 204
    assert env.client.get(f"{BASE}/conventions").json() == []
    assert _send(env, "DELETE", path, {"expected_version": 3}).status_code == 404


def test_publish_over_the_guidance_budget_is_422_and_keeps_the_draft(
    env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ASSISTANT_GUIDANCE_MAX_CHARS", 5)
    env.permissions.append(MANAGE)
    created = env.client.post(f"{BASE}/conventions", json={"kind": "guidance", "title": "指导", "body": "一二三四五六"})

    path = f"{BASE}/conventions/{created.json()['public_id']}/publish"
    rejected = env.client.post(path, json={"expected_version": 0})

    assert (rejected.status_code, rejected.json()["detail"]) == (422, "生效中的指导合计超过 3 万字，请精简后再发布")
    row = env.db.query(AssistantTeamConvention).one()
    assert (row.draft_body, row.published_body, row.version) == ("一二三四五六", None, 0)


def test_preferences_round_trip_and_reject_unregistered_meanings(env: SimpleNamespace) -> None:
    empty = env.client.get(f"{BASE}/preferences")

    assert empty.status_code == 200
    assert empty.json() == {
        "role_text": "",
        "answer_style_text": "",
        "default_meanings": [],
        "feedback_sharing": "ask",
        "updated_at": None,
    }
    rejected = env.client.put(
        f"{BASE}/preferences",
        json={"role_text": "销售", "default_meanings": [{"ambiguity_key": "revenue", "value": "amount"}]},
    )
    assert (rejected.status_code, rejected.json()["detail"]) == (422, "这个说法或含义没有登记")
    assert env.client.put(f"{BASE}/preferences", json={"feedback_sharing": "sometimes"}).status_code == 422
    assert env.db.query(AssistantUserPreference).count() == 0

    saved = env.client.put(
        f"{BASE}/preferences",
        json={
            "role_text": "华东销售",
            "answer_style_text": "先给结论",
            "default_meanings": [{"ambiguity_key": "performance", "value": "won_opportunity_amount"}],
            "feedback_sharing": "never",
        },
    )

    assert saved.status_code == 200
    assert saved.json() == {
        "role_text": "华东销售",
        "answer_style_text": "先给结论",
        "default_meanings": [
            {"ambiguity_key": "performance", "value": "won_opportunity_amount", "term": "业绩", "label": "赢单商机金额"}
        ],
        "feedback_sharing": "never",
        "updated_at": saved.json()["updated_at"],
    }
    assert env.client.get(f"{BASE}/preferences").json() == saved.json()
    # A PUT replaces the whole preference: what it no longer carries is cleared.
    assert env.client.put(f"{BASE}/preferences", json={}).json()["default_meanings"] == []
    env.user = SimpleNamespace(id=OTHER_USER)
    assert env.client.get(f"{BASE}/preferences").json()["feedback_sharing"] == "ask"


def test_ambiguity_terms_list_only_answerable_terms(env: SimpleNamespace) -> None:
    response = env.client.get(f"{BASE}/ambiguity-terms")

    assert response.status_code == 200
    assert [term["key"] for term in response.json()] == ["performance"]
    assert response.json()[0]["candidates"][0] == {
        "value": "contract_signed_amount",
        "label": "有效合同签约额",
        "definition": "按签署日期统计，自动剔除草稿、撤销与软删合同",
    }


def test_saved_questions_are_per_member_and_idempotent_by_request_key(env: SimpleNamespace) -> None:
    body = {"title": "回款问法", "content": "本月回款多少", "client_request_id": "req-question-0001"}
    created = env.client.post(f"{BASE}/saved-questions", json=body)

    assert created.status_code == 201
    public_id = created.json()["public_id"]
    replayed = env.client.post(f"{BASE}/saved-questions", json=body | {"title": "改了标题"})
    assert replayed.status_code == 201
    assert (replayed.json()["public_id"], replayed.json()["title"]) == (public_id, "回款问法")
    for invalid in (
        {"title": "   ", "content": "内容", "client_request_id": "req-12345678"},
        {"title": "问法", "content": "内" * 2001, "client_request_id": "req-12345678"},
        {"title": "问法", "content": "内容", "client_request_id": "short"},
        {"title": "问法", "content": "内容"},
    ):
        assert env.client.post(f"{BASE}/saved-questions", json=invalid).status_code == 422
    assert env.db.query(AssistantSavedQuestion).count() == 1

    env.user = SimpleNamespace(id=OTHER_USER)
    path = f"{BASE}/saved-questions/{public_id}"

    assert env.client.get(f"{BASE}/saved-questions").json() == []
    assert env.client.patch(path, json={"title": "x", "content": "y"}).status_code == 404
    assert _send(env, "DELETE", path).status_code == 404

    env.user = SimpleNamespace(id=USER)
    updated = env.client.patch(path, json={"title": "新标题", "content": "新内容"})

    assert updated.status_code == 200
    assert [updated.json()[key] for key in ("public_id", "title", "content")] == [public_id, "新标题", "新内容"]
    listing = env.client.get(f"{BASE}/saved-questions").json()
    assert set(listing[0]) == {"public_id", "title", "content", "last_modified_time"}
    assert _send(env, "DELETE", path).status_code == 204
    assert env.client.get(f"{BASE}/saved-questions").json() == []
