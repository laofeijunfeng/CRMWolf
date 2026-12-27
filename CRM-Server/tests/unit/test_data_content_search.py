# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Workspace-wide content search: keyword + semantic, visibility, snippets, degradation (CRM-292)."""

from __future__ import annotations

import time
from datetime import datetime

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.services.agent.data.content_search import ContentSearchEngine, mask_phones, snippet
from app.services.agent.data.contracts import ContentSearchQuery
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.tools.base import AgentToolContext
from app.services.customer_qdrant_index_service import CustomerEvidenceSearchResult

ALL = frozenset({"customer:view:all"})
OWN = frozenset({"customer:view:own"})


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type, _compiler, **_kwargs) -> str:  # type: ignore[no-untyped-def]
    return "INTEGER"


def _session() -> Session:
    engine = create_engine("sqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for table in (Customer.__table__, CustomerMember.__table__, CustomerActivity.__table__):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(db: Session, permissions: frozenset[str] = ALL, user_id: int = 42) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=7,
        user_id=user_id,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 5,
    )


def _activity(idx: int, customer_id: int, title: str, body: str, at: datetime, team_id: int = 7) -> CustomerActivity:
    return CustomerActivity(
        id=idx,
        team_id=team_id,
        customer_id=customer_id,
        title=title,
        summary=body[:40],
        source_content=body,
        activity_kind="meeting" if idx % 2 else "phone",
        occurred_at=at,
        owner_id="42",
        creator_id="42",
    )


def _seed(db: Session) -> None:
    db.add_all(
        [
            Customer(
                id=1,
                team_id=7,
                public_id="cus_a",
                account_name="星河制造",
                city="上海",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
            Customer(
                id=2,
                team_id=7,
                public_id="cus_b",
                account_name=" 华东智联",
                city="上海",
                industry="SaaS",
                owner_id="7",
                creator_id="7",
            ),
            Customer(
                id=3,
                team_id=8,
                public_id="cus_x",
                account_name="别团队",
                city="上海",
                industry="SaaS",
                owner_id="42",
                creator_id="42",
            ),
        ]
    )
    db.flush()
    db.add_all(
        [
            _activity(
                10,
                1,
                "线上会",
                "二期数据要落在私有云，数据安全是前提，联系人 13900002222 会后给材料",
                datetime(2026, 12, 10, 10, 0, 0),
            ),
            _activity(11, 1, "电话", "聊了报价，没有提安全", datetime(2026, 12, 11, 10, 0, 0)),
            _activity(12, 2, "拜访", "等保三级的证明再发一份，数据安全合规是前提", datetime(2026, 12, 5, 10, 0, 0)),
            _activity(13, 3, "别团队", "数据安全也要聊", datetime(2026, 12, 9, 10, 0, 0), team_id=8),
        ]
    )
    db.commit()


class _Embedding:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[int, str]] = []

    def embed_query(self, db: Session, team_id: int, text: str) -> list[float]:
        self.calls.append((team_id, text))
        if self.fail:
            raise RuntimeError("embedding unavailable")
        return [0.1, 0.2, 0.3]


class _Qdrant:
    def __init__(self, enabled: bool = True, hits: list[CustomerEvidenceSearchResult] | None = None) -> None:
        self.enabled = enabled
        self.hits = hits or []
        self.calls: list[dict[str, object]] = []

    def search_team_customer_evidence(self, **kwargs: object) -> list[CustomerEvidenceSearchResult]:
        self.calls.append(kwargs)
        return self.hits


def _hit(activity_id: str, customer_id: int, score: float) -> CustomerEvidenceSearchResult:
    return CustomerEvidenceSearchResult(
        id=activity_id,
        score=score,
        tenant_id=7,
        team_id=7,
        customer_id=customer_id,
        source_type="follow_up",
        source_object_id=activity_id,
        business_object_type="customer_activity",
        business_object_id=activity_id,
        title="语义命中",
        text="...",
    )


async def test_keyword_search_returns_the_users_own_words_and_masks_phones() -> None:
    db = _session()
    _seed(db)
    engine = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=_Qdrant(enabled=False))  # type: ignore[arg-type]

    result = await engine.run(ContentSearchQuery(query="数据安全", mode="keyword"), _ctx(db))

    assert result.status == "SUCCESS" and result.mode_used == "keyword"
    assert result.source_statement == "来源：客户活动的关键词检索"
    # The other team's activity never appears, whatever the caller's grants.
    assert [hit.activity.public_id for hit in result.hits] == ["10", "12"]
    security = next(hit for hit in result.hits if hit.activity.public_id == "10")
    assert "二期数据要落在私有云" in security.snippet
    assert "139****2222" in security.snippet and "13900002222" not in security.snippet
    assert security.activity.attributes == {"customer_public_id": "cus_a"}
    assert security.customer.public_id == "cus_a" and security.customer.display_name == "星河制造"
    assert {item.customer.public_id for item in result.by_customer} == {"cus_b", "cus_a"}
    star = next(item for item in result.by_customer if item.customer.public_id == "cus_a")
    assert star.hits == 1 and star.latest_at.startswith("2026-12-10")


async def test_visibility_owns_scope_hides_other_owners_and_other_teams() -> None:
    db = _session()
    _seed(db)
    db.add(
        CustomerMember(
            id=1,
            team_id=7,
            customer_id=2,
            user_id="42",
            is_active=True,
            access_level="VIEW",
            member_role="SALES",
            created_by="42",
        )
    )
    db.commit()
    engine = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=_Qdrant(enabled=False))  # type: ignore[arg-type]

    result = await engine.run(ContentSearchQuery(query="数据安全", mode="keyword"), _ctx(db, OWN))

    # Owner of customer 1, member of customer 2, nothing in team 8.
    assert sorted(hit.activity.public_id for hit in result.hits) == ["10", "12"]
    assert result.scope_label == "只含你有权查看的客户"

    with pytest.raises(CRMQueryExecutionError) as excinfo:
        await engine.run(ContentSearchQuery(query="数据安全", mode="keyword"), _ctx(db, frozenset()))
    assert excinfo.value.error.code == "PERMISSION_DENIED"


async def test_semantic_hits_merge_with_keyword_and_are_post_filtered_by_visibility() -> None:
    db = _session()
    _seed(db)
    qdrant = _Qdrant(hits=[_hit("11", 1, 0.9), _hit("13", 3, 0.95), _hit("12", 2, 0.5), _hit("99", 1, 0.2)])
    engine = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=qdrant)  # type: ignore[arg-type]

    result = await engine.run(
        ContentSearchQuery(query="数据安全", mode="hybrid", since="2026-12-01", until="2026-12-31"), _ctx(db)
    )

    assert result.mode_used == "hybrid" and result.degraded_reason is None
    ids = [hit.activity.public_id for hit in result.hits]
    # Team 8 (13) never leaks; the low-score hit and the unknown id are dropped; scored hits rank first.
    # Team 8 (13) never leaks; low-score and unknown ids are dropped; scored hits rank by score, then recency.
    assert ids == ["11", "12", "10"]
    assert result.hits[0].score is not None and result.hits[0].score > result.hits[1].score
    assert result.by_customer[0].customer.public_id == "cus_a"
    assert result.by_customer[0].hits == 2
    assert qdrant.calls[0]["source_types"] == ("follow_up",)
    assert qdrant.calls[0]["limit"] == 60


async def test_unavailable_vector_path_degrades_to_keyword_and_says_so() -> None:
    db = _session()
    _seed(db)
    engine = ContentSearchEngine(embedding_service=_Embedding(fail=True), qdrant_index_service=_Qdrant())  # type: ignore[arg-type]

    result = await engine.run(ContentSearchQuery(query="数据安全", mode="hybrid"), _ctx(db))

    assert result.mode_used == "keyword"
    assert result.degraded_reason == "向量检索不可用，已只按关键词检索"
    assert result.source_statement == "来源：客户活动的关键词检索"
    assert [hit.activity.public_id for hit in result.hits] == ["10", "12"]


async def test_customer_scope_and_time_window_narrow_both_paths() -> None:
    db = _session()
    _seed(db)
    qdrant = _Qdrant(hits=[_hit("10", 1, 0.9)])
    engine = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=qdrant)  # type: ignore[arg-type]

    result = await engine.run(
        ContentSearchQuery(
            query="报价", mode="hybrid", customer_public_id="cus_a", since="2026-12-11", until="2026-12-12"
        ),
        _ctx(db),
    )

    # Keyword hit 11 is inside the window; semantic hit 10 is outside it and must not sneak in.
    assert [hit.activity.public_id for hit in result.hits] == ["11"]


def test_snippet_and_masking_helpers() -> None:
    assert mask_phones("手机 13812345678") == "手机 138****5678"
    assert snippet("前文", "不存在") == "前文"
    long_text = "甲" * 100 + "数据安全" + "乙" * 100
    assert snippet(long_text, "数据安全").count("甲") == 40


@pytest.mark.parametrize(
    ("query", "code"),
    [
        (ContentSearchQuery(query="数据安全", mode="semantic"), "EMPTY"),
    ],
)
async def test_semantic_only_mode_without_the_vector_service_is_an_honest_empty(
    query: ContentSearchQuery, code: str
) -> None:
    db = _session()
    _seed(db)
    engine = ContentSearchEngine(embedding_service=_Embedding(), qdrant_index_service=_Qdrant(enabled=False))  # type: ignore[arg-type]
    result = await engine.run(query, _ctx(db))
    assert result.status == code and result.degraded_reason is not None
