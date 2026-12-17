# ruff: noqa: RUF001 -- Chinese user-facing copy and fixtures use native punctuation.
"""Workspace-wide search over follow-up records and meeting minutes (CRM-292, decision Q7=A).

Keyword search runs in SQL over the activity text columns inside the caller's customer visibility.
Semantic search reuses the team evidence collection, restricted to indexed activities, and is
post-filtered by the same visibility rule. Nothing the caller may not view is ever returned; when the
vector path is unavailable the result says so instead of pretending nothing matched.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from datetime import time as day_time
from decimal import Decimal
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from sqlalchemy import exists, literal, or_, select

from app.core.list_query.catalogs.common import escape_like_wildcards
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.services.agent.data.contracts import (
    ContentCustomerSummary,
    ContentHit,
    ContentSearchQuery,
    ContentSearchResult,
)
from app.services.agent.query.schemas import EntityRef
from app.services.customer_embedding_service import CustomerEmbeddingService, customer_embedding_service
from app.services.customer_evidence_retriever import DEFAULT_MIN_SCORE
from app.services.customer_qdrant_index_service import CustomerQdrantIndexService, customer_qdrant_index_service

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Query, Session
    from sqlalchemy.sql.elements import ColumnElement

    from app.services.agent.tools.base import AgentToolContext
    from app.services.customer_qdrant_index_service import SourceType

SEMANTIC_SOURCE_TYPES: tuple[SourceType, ...] = ("follow_up",)
SNIPPET_RADIUS = 40
SEMANTIC_SNIPPET_LENGTH = 80
_PHONE = re.compile(r"(1[3-9]\d)(\d{4})(\d{4})")
SOURCE_STATEMENTS = {
    "hybrid": "来源：客户活动的全文与语义检索",
    "keyword": "来源：客户活动的关键词检索",
    "semantic": "来源：客户活动的语义检索",
}
DEGRADED_STATEMENT = "向量检索不可用，已只按关键词检索"


class SemanticUnavailable(Exception):
    """The embedding or vector path could not run; the caller degrades to keyword search."""


def mask_phones(text: str) -> str:
    return _PHONE.sub(lambda match: f"{match.group(1)}****{match.group(3)}", text)


def snippet(text: str, needle: str) -> str:
    """The user's own words around the first match; the start of the text for semantic-only hits."""

    body = mask_phones(text.replace("\n", " "))
    index = body.find(needle) if needle else -1
    if index < 0:
        return body[:SEMANTIC_SNIPPET_LENGTH].strip()
    start = max(0, index - SNIPPET_RADIUS)
    return body[start : index + len(needle) + SNIPPET_RADIUS].strip()


class ContentSearchEngine:
    def __init__(
        self,
        embedding_service: CustomerEmbeddingService | None = None,
        qdrant_index_service: CustomerQdrantIndexService | None = None,
    ) -> None:
        self.embedding_service = embedding_service or customer_embedding_service
        self.qdrant_index_service = qdrant_index_service or customer_qdrant_index_service

    async def run(self, query: ContentSearchQuery, context: AgentToolContext) -> ContentSearchResult:
        db = context.db
        team_id, uid, codes = context.team_id, str(context.user_id), context.permission_codes
        needle = query.query.strip()
        visibility = self._visibility(codes, team_id, uid)

        activities: dict[int, CustomerActivity] = {}
        scores: dict[int, Decimal] = {}
        degraded: str | None = None
        keyword_ran = query.mode in {"hybrid", "keyword"}

        if keyword_ran:
            like = f"%{escape_like_wildcards(needle)}%"
            window = min(query.limit * 3, 100)
            rows = (
                self._base_query(db, query, team_id, visibility)
                .filter(
                    or_(
                        CustomerActivity.title.ilike(like),
                        CustomerActivity.brief_summary.ilike(like),
                        CustomerActivity.summary.ilike(like),
                        CustomerActivity.source_content.ilike(like),
                    )
                )
                .limit(window)
                .all()
            )
            for row in rows:
                activities[int(row.id)] = row

        if query.mode in {"hybrid", "semantic"}:
            if not self.qdrant_index_service.enabled:
                degraded = DEGRADED_STATEMENT
            else:
                try:
                    semantic_hits = self._semantic(db, needle, team_id, query)
                except SemanticUnavailable:
                    semantic_hits = []
                    degraded = DEGRADED_STATEMENT
                wanted = [int(hit.source_object_id) for hit in semantic_hits if hit.source_object_id.isdigit()]
                for hit in semantic_hits:
                    if hit.source_object_id.isdigit() and hit.score >= DEFAULT_MIN_SCORE:
                        scores[int(hit.source_object_id)] = Decimal(str(hit.score))
                if wanted:
                    rows = (
                        self._base_query(db, query, team_id, visibility)
                        .filter(CustomerActivity.id.in_(wanted))
                        .limit(min(query.limit * 3, 100))
                        .all()
                    )
                    for row in rows:
                        activities.setdefault(int(row.id), row)

        customer_ids = {int(row.customer_id) for row in activities.values() if row.customer_id is not None}
        customers = (
            {
                int(item.id): item
                for item in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(customer_ids)).all()
            }
            if customer_ids
            else {}
        )

        # Scored hits first (highest score), then everything else newest first.
        ordered = sorted(
            activities.values(),
            key=lambda row: (
                0 if int(row.id) in scores else 1,
                -float(scores.get(int(row.id), Decimal(0))),
                -row.occurred_at.timestamp(),
            ),
        )
        hits = [
            self._hit(row, customers.get(int(row.customer_id)), needle, scores.get(int(row.id)))
            for row in ordered[: query.limit]
        ]

        mode_used = "keyword" if (query.mode == "hybrid" and degraded is not None) else query.mode
        by_customer: dict[str, ContentCustomerSummary] = {}
        for hit in hits:
            key = hit.customer.public_id
            current = by_customer.get(key)
            if current is None:
                by_customer[key] = ContentCustomerSummary(
                    customer=hit.customer, hits=1, latest_at=hit.occurred_at, snippets=[hit.snippet]
                )
                continue
            by_customer[key] = ContentCustomerSummary(
                customer=current.customer,
                hits=current.hits + 1,
                latest_at=max(current.latest_at, hit.occurred_at),
                snippets=[*current.snippets, hit.snippet][:3],
            )
        return ContentSearchResult(
            query_id=f"qry_{uuid4().hex}",
            status="SUCCESS" if hits else "EMPTY",
            mode_used=mode_used,
            source_statement=SOURCE_STATEMENTS[mode_used],
            degraded_reason=degraded,
            scope_label="全部客户" if "customer:view:all" in codes else "只含你有权查看的客户",
            hits=hits,
            by_customer=list(by_customer.values()),
        )

    # ------------------------------------------------------------------ helpers

    def _base_query(
        self,
        db: Session,
        query: ContentSearchQuery,
        team_id: int,
        visibility: list[ColumnElement[bool]],
    ) -> Query[CustomerActivity]:
        start = datetime.combine(date.fromisoformat(query.since), day_time.min) if query.since else None
        end = (
            datetime.combine(date.fromisoformat(query.until), day_time.min) + timedelta(days=1) if query.until else None
        )
        clauses: list[ColumnElement[bool]] = [CustomerActivity.customer_id.is_not(None)]
        if start is not None:
            clauses.append(CustomerActivity.occurred_at >= start)
        if end is not None:
            clauses.append(CustomerActivity.occurred_at < end)
        if query.customer_public_id is not None:
            clauses.append(Customer.public_id == query.customer_public_id)
        return (
            db.query(CustomerActivity)
            .join(Customer, Customer.id == CustomerActivity.customer_id)
            .filter(CustomerActivity.team_id == team_id, Customer.team_id == team_id, *clauses, *visibility)
            .order_by(CustomerActivity.occurred_at.desc())
        )

    def _semantic(self, db: Session, needle: str, team_id: int, query: ContentSearchQuery) -> Sequence[Any]:
        try:
            vector = self.embedding_service.embed_query(db, team_id, needle)
        except Exception as exc:
            # The embedding service raises one typed error for every unavailable cause; any other
            # failure is equally "no semantic path", never a reason to widen the keyword search.
            raise SemanticUnavailable from exc
        window = min(max(query.limit * 3, 8), 96)
        return self.qdrant_index_service.search_team_customer_evidence(
            query_vector=vector,
            tenant_id=team_id,
            team_id=team_id,
            limit=window,
            source_types=SEMANTIC_SOURCE_TYPES,
        )

    @staticmethod
    def _visibility(codes: frozenset[str], team_id: int, uid: str) -> list[ColumnElement[bool]]:
        if "customer:view:all" in codes:
            return []
        if "customer:view:own" not in codes:
            return [literal(False)]
        member = exists(
            select(literal(1)).where(
                CustomerMember.team_id == team_id,
                CustomerMember.customer_id == Customer.id,
                CustomerMember.user_id == uid,
                CustomerMember.is_active.is_(True),
            )
        )
        return [or_(Customer.owner_id == uid, member)]

    @staticmethod
    def _hit(row: CustomerActivity, customer: Customer | None, needle: str, score: Decimal | None) -> ContentHit:
        customer_public_id = customer.public_id if customer else str(row.customer_id)
        customer_name = str(customer.account_name) if customer else customer_public_id
        return ContentHit(
            activity=EntityRef(
                ref_id=f"eref_customer_activity_{row.id}"[:128],
                resource="customer_activity",
                public_id=str(row.id),
                display_name=str(row.title or "跟进记录")[:200],
                attributes={"customer_public_id": customer_public_id},
            ),
            customer=EntityRef(
                ref_id=f"eref_customer_{customer_public_id}"[:128],
                resource="customer",
                public_id=customer_public_id[:128],
                display_name=customer_name[:200],
            ),
            occurred_at=row.occurred_at.isoformat(),
            kind=str(row.activity_kind or "follow_up"),
            snippet=snippet(str(row.source_content or row.summary or row.title or ""), needle)[:400],
            score=score,
        )
