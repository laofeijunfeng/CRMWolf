# ruff: noqa: RUF001 -- Chinese user-facing CRM labels and punctuation.
"""Global quick search, on-demand activity search, and user recent views service (CRM-316)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Literal, Protocol, cast

from sqlalchemy import and_, delete, exists, false, func, literal, or_, select

from app.core.deps import contract_finance_view
from app.core.list_query.catalogs.common import escape_like_wildcards
from app.crud.customer_member import ACCESS_LEVEL_RANK
from app.crud.permission import permission_crud
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.customer_fact import CustomerFact, CustomerFactStatus
from app.models.customer_identity_term import (
    CustomerIdentityTerm,
    CustomerIdentityTermStatus,
    CustomerIdentityTermType,
)
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.global_search import GlobalSearchEntityType, GlobalSearchEntry, UserRecentView
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.user import User
from app.schemas.global_search import (
    ActivityMatchSource,
    ActivitySearchItem,
    ActivitySearchResponse,
    HighlightRange,
    QuickSearchCounts,
    QuickSearchGroup,
    QuickSearchItem,
    QuickSearchResponse,
    RecentEntityType,
    RecentOpenTargetType,
    RecentViewItem,
    RecentViewsResponse,
    SearchBadge,
    SearchBadgeTone,
    SearchEntityType,
    SearchFilterType,
    SubtitleSegment,
)
from app.services.business_journey_query_service import (
    JOURNEY_TEAM_WIDE_PERMISSIONS,
    journey_visibility_clause,
)
from app.services.customer_activity_kinds import ACTIVITY_KIND_META
from app.services.customer_analysis_rules import days_until_license_expiry
from app.services.customer_embedding_service import customer_embedding_service
from app.services.customer_evidence_retriever import DEFAULT_MIN_SCORE
from app.services.customer_qdrant_index_service import (
    CustomerEvidenceSearchResult,
    SourceType,
    customer_qdrant_index_service,
)
from app.services.global_search_index import register_global_search_listeners
from app.services.industry_display_service import industry_display_service
from app.utils.pinyin import (
    TextMatchResult,
    compact_alnum,
    mask_mobile_number,
    match_masked_mobile_spans,
    match_text,
    normalize_search_query,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from datetime import datetime
    from typing import TypeAlias

    from sqlalchemy.orm import InstrumentedAttribute, Session
    from sqlalchemy.sql import ColumnElement

    _IntCol: TypeAlias = (
        ColumnElement[int | None]
        | ColumnElement[int]
        | InstrumentedAttribute[int | None]
        | InstrumentedAttribute[int]
    )
    _StrCol: TypeAlias = (
        ColumnElement[str | None]
        | ColumnElement[str]
        | InstrumentedAttribute[str | None]
        | InstrumentedAttribute[str]
    )
logger = logging.getLogger(__name__)

# Ensure index sync hooks are registered whenever the search service is loaded.
register_global_search_listeners()

_VIEW_ACCESS_LEVELS = tuple(
    level for level, rank in ACCESS_LEVEL_RANK.items() if rank >= ACCESS_LEVEL_RANK["VIEW"]
)
_GROUP_ORDER: tuple[SearchEntityType, ...] = ("customer", "contact", "opportunity", "contract", "invoice")
_GROUP_LABELS: dict[SearchEntityType, str] = {
    "customer": "客户",
    "contact": "联系人",
    "opportunity": "商机",
    "contract": "合同",
    "invoice": "发票",
}
_CONTRACT_STATUS_META: dict[str, tuple[str, SearchBadgeTone]] = {
    ContractStatus.DRAFT: ("草稿", "neutral"),
    ContractStatus.PENDING_REVIEW: ("待审批", "warning"),
    ContractStatus.SIGNED: ("已签署", "info"),
    ContractStatus.EFFECTIVE: ("履约中", "success"),
    ContractStatus.EXPIRED: ("已到期", "neutral"),
    ContractStatus.TERMINATED: ("已终止", "danger"),
    ContractStatus.REVOKED: ("已撤销", "danger"),
}
_INVOICE_STATUS_META: dict[str, tuple[str, SearchBadgeTone]] = {
    InvoiceApplicationStatus.DRAFT: ("草稿", "neutral"),
    InvoiceApplicationStatus.PENDING_REVIEW: ("待审批", "warning"),
    InvoiceApplicationStatus.APPROVED: ("已批准", "info"),
    InvoiceApplicationStatus.REJECTED: ("已驳回", "danger"),
    InvoiceApplicationStatus.ISSUED: ("已开票", "success"),
}
_JOURNEY_STATUS_META: dict[str, tuple[str, SearchBadgeTone]] = {
    DealJourneyStatus.ACTIVE: ("跟进中", "info"),
    DealJourneyStatus.WON: ("已赢单", "success"),
    DealJourneyStatus.COMPLETED: ("已完成", "success"),
    DealJourneyStatus.LOST: ("已输单", "neutral"),
    DealJourneyStatus.ARCHIVED: ("已归档", "neutral"),
}
_SEMANTIC_SOURCE_TYPES: tuple[SourceType, ...] = ("follow_up",)
_MAX_RECENT_STORED_PER_USER = 30
_MAX_SQL_CANDIDATES = 600
_SNIPPET_RADIUS = 45
_SNIPPET_MAX_LEN = 140


def _to_ranges(spans: tuple[tuple[int, int], ...]) -> list[HighlightRange]:
    return [HighlightRange(start=s, end=e) for s, e in spans if e > s]


def _first_monogram(text: str | None) -> str:
    cleaned = (text or "").strip()
    return cleaned[0] if cleaned else "?"


def _format_cny(amount: Decimal | float | int | None) -> str:
    if amount is None:
        return "¥0"
    dec = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    if dec == dec.to_integral_value():
        return f"¥{int(dec):,}"
    return f"¥{dec:,.2f}"


def _mask_phones_in_text(text: str) -> str:
    """Mask any 11-digit mainland mobile numbers inside free text."""
    from app.services.agent.data.content_search import mask_phones

    return mask_phones(text)


def _collab_exists_clause(
    team_id: int,
    uid_str: str,
    customer_id_col: _IntCol,
) -> ColumnElement[bool]:
    return exists(
        select(literal(1)).where(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == customer_id_col,
            CustomerMember.user_id == uid_str,
            CustomerMember.is_active.is_(True),
            CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
        )
    )


def _customer_visible_clause(
    team_id: int,
    uid_str: str,
    codes: frozenset[str],
    customer_id_col: _IntCol,
    owner_id_col: _StrCol,
) -> ColumnElement[bool]:
    if "customer:view:all" in codes:
        return literal(True)
    collab = _collab_exists_clause(team_id, uid_str, customer_id_col)
    if "customer:view:own" in codes:
        return or_(owner_id_col == uid_str, collab)
    return collab

def _entry_visibility_clause(team_id: int, uid_str: str, codes: frozenset[str]) -> ColumnElement[bool]:
    """Row-level visibility predicate over GlobalSearchEntry matching authoritative deps.py rules."""
    collab = _collab_exists_clause(team_id, uid_str, GlobalSearchEntry.customer_id)
    branches: list[ColumnElement[bool]] = []

    # Customer + Contact share customer visibility
    if "customer:view:all" in codes:
        cust_cond: ColumnElement[bool] = literal(True)
    elif "customer:view:own" in codes:
        cust_cond = or_(GlobalSearchEntry.owner_id == uid_str, collab)
    else:
        cust_cond = collab
    branches.append(
        and_(
            GlobalSearchEntry.entity_type.in_(
                (GlobalSearchEntityType.CUSTOMER, GlobalSearchEntityType.CONTACT)
            ),
            cust_cond,
        )
    )

    # Opportunity: view:all, active collaborator on customer, or (view:own and owner)
    if "opportunity:view:all" in codes:
        opp_cond: ColumnElement[bool] = literal(True)
    elif "opportunity:view:own" in codes:
        opp_cond = or_(GlobalSearchEntry.owner_id == uid_str, collab)
    else:
        opp_cond = collab
    branches.append(and_(GlobalSearchEntry.entity_type == GlobalSearchEntityType.OPPORTUNITY, opp_cond))

    # Contract: view:all, (view:own and owner), or active collaborator on customer (CRM-302)
    if "contract:view:all" in codes:
        contract_cond: ColumnElement[bool] = literal(True)
    elif "contract:view:own" in codes:
        contract_cond = or_(GlobalSearchEntry.owner_id == uid_str, collab)
    else:
        contract_cond = collab
    branches.append(and_(GlobalSearchEntry.entity_type == GlobalSearchEntityType.CONTRACT, contract_cond))

    # Invoice: view:all or (view:own and applicant); collaborators do NOT gain invoice visibility
    if "invoice:view:all" in codes:
        branches.append(GlobalSearchEntry.entity_type == GlobalSearchEntityType.INVOICE)
    elif "invoice:view:own" in codes:
        branches.append(
            and_(
                GlobalSearchEntry.entity_type == GlobalSearchEntityType.INVOICE,
                GlobalSearchEntry.applicant_id == uid_str,
            )
        )

    return or_(*branches) if branches else false()


def _sql_token_clause(token: str) -> ColumnElement[bool]:
    like_raw = f"%{escape_like_wildcards(token)}%"
    clauses: list[ColumnElement[bool]] = [
        GlobalSearchEntry.primary_text.ilike(like_raw),
        GlobalSearchEntry.secondary_text.ilike(like_raw),
        GlobalSearchEntry.code_text.ilike(like_raw),
        GlobalSearchEntry.alias_text.ilike(like_raw),
    ]
    compact = compact_alnum(token)
    if compact:
        like_compact = f"%{escape_like_wildcards(compact)}%"
        clauses.extend(
            [
                GlobalSearchEntry.code_text.ilike(like_compact),
                GlobalSearchEntry.pinyin_full.ilike(like_compact),
                GlobalSearchEntry.pinyin_initials.ilike(like_compact),
                GlobalSearchEntry.secondary_pinyin_full.ilike(like_compact),
                GlobalSearchEntry.secondary_pinyin_initials.ilike(like_compact),
                GlobalSearchEntry.alias_pinyin_full.ilike(like_compact),
                GlobalSearchEntry.alias_pinyin_initials.ilike(like_compact),
            ]
        )
        if 2 <= len(compact) <= 10 and compact.isalpha():
            subseq = "%" + "%".join(compact) + "%"
            clauses.extend(
                [
                    GlobalSearchEntry.pinyin_initials.ilike(subseq),
                    GlobalSearchEntry.secondary_pinyin_initials.ilike(subseq),
                    GlobalSearchEntry.alias_pinyin_initials.ilike(subseq),
                ]
            )
    return or_(*clauses)


def _match_text_multi(text: str | None, raw_query: str, tokens: list[str]) -> TextMatchResult | None:
    """Try full query match first, then combine per-token spans for multi-word queries."""
    if not text:
        return None
    direct = match_text(text, raw_query)
    if direct is not None:
        return direct
    if len(tokens) <= 1:
        return None
    collected: list[tuple[int, int]] = []
    best_tier = 0
    best_kind = ""
    for tok in tokens:
        res = match_text(text, tok)
        if res is not None:
            collected.extend(res.spans)
            if res.tier > best_tier:
                best_tier = res.tier
                best_kind = res.kind
    if not collected and best_tier == 0:
        return None
    # Merge collected spans
    ordered = sorted(collected)
    merged: list[tuple[int, int]] = []
    for s, e in ordered:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return TextMatchResult(tier=max(best_tier - 5, 40), kind=best_kind or "contains", spans=tuple(merged))


@dataclass(slots=True)
class _ScoredEntry:
    entry: GlobalSearchEntry
    score: int
    primary_spans: tuple[tuple[int, int], ...]
    code_spans: tuple[tuple[int, int], ...]
    secondary_spans: tuple[tuple[int, int], ...]
    matched_alias: str | None
    matched_alias_spans: tuple[tuple[int, int], ...]


def _match_contact_phone_multi(
    raw_mobile: str | None,
    raw_query: str,
    tokens: list[str],
) -> tuple[TextMatchResult | None, tuple[tuple[int, int], ...]]:
    """Match contact mobile against full query or digit-bearing tokens with safe masked spans."""
    raw_digits = "".join(ch for ch in (raw_mobile or "") if ch.isdigit())
    if not raw_digits:
        return (None, ())

    candidates_q: list[str] = []
    if len(tokens) <= 1:
        digits_full = "".join(ch for ch in raw_query if ch.isdigit())
        if digits_full:
            candidates_q.append(digits_full)
    else:
        for tok in tokens:
            tok_digits = "".join(ch for ch in tok if ch.isdigit())
            if tok_digits:
                candidates_q.append(tok_digits)

    best_tier = 0
    best_kind = ""
    collected_spans: list[tuple[int, int]] = []
    matched_any = False
    for digits_q in candidates_q:
        if digits_q not in raw_digits:
            continue
        matched_any = True
        _masked, safe_spans = match_masked_mobile_spans(raw_mobile, digits_q)
        collected_spans.extend(safe_spans)
        if digits_q == raw_digits:
            tier, kind = 100, "exact"
        elif raw_digits.startswith(digits_q) or raw_digits.endswith(digits_q):
            tier, kind = 90, "prefix"
        else:
            tier, kind = 75, "contains"
        if tier > best_tier:
            best_tier = tier
            best_kind = kind

    if not matched_any:
        return (None, ())

    ordered = sorted(collected_spans)
    merged: list[tuple[int, int]] = []
    for s, e in ordered:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    merged_tuple = tuple(merged)
    return (TextMatchResult(tier=best_tier, kind=best_kind or "contains", spans=merged_tuple), merged_tuple)


def _score_entry(entry: GlobalSearchEntry, raw_query: str, tokens: list[str]) -> _ScoredEntry | None:
    """Compute relevance score and field highlight spans for one index candidate."""
    aliases = [a for a in (entry.alias_text or "").split("|") if a]
    contact_raw_digits = (
        "".join(ch for ch in (entry.code_text or "") if ch.isdigit())
        if entry.entity_type == GlobalSearchEntityType.CONTACT
        else ""
    )

    # For multi-token queries, every token must match at least one indexed field
    if len(tokens) > 1:
        for tok in tokens:
            tok_digits = "".join(ch for ch in tok if ch.isdigit())
            contact_digit_hit = (
                entry.entity_type == GlobalSearchEntityType.CONTACT
                and bool(tok_digits)
                and tok_digits in contact_raw_digits
            )
            hit_any = (
                contact_digit_hit
                or match_text(entry.primary_text, tok) is not None
                or (entry.secondary_text is not None and match_text(entry.secondary_text, tok) is not None)
                or (entry.code_text is not None and match_text(entry.code_text, tok) is not None)
                or any(match_text(al, tok) is not None for al in aliases)
            )
            if not hit_any:
                return None

    primary_match = _match_text_multi(entry.primary_text, raw_query, tokens)
    secondary_match = _match_text_multi(entry.secondary_text, raw_query, tokens)

    code_match: TextMatchResult | None = None
    code_spans: tuple[tuple[int, int], ...] = ()
    if entry.code_text:
        if entry.entity_type == GlobalSearchEntityType.CONTACT:
            code_match, code_spans = _match_contact_phone_multi(entry.code_text, raw_query, tokens)
        else:
            code_match = _match_text_multi(entry.code_text, raw_query, tokens)
            if code_match is not None:
                code_spans = code_match.spans

    best_alias: str | None = None
    best_alias_match: TextMatchResult | None = None
    for alias in aliases:
        res = _match_text_multi(alias, raw_query, tokens)
        if res is not None and (best_alias_match is None or res.tier > best_alias_match.tier):
            best_alias = alias
            best_alias_match = res

    candidates: list[int] = []
    if primary_match is not None:
        candidates.append(primary_match.tier + 20)
    if code_match is not None:
        candidates.append(code_match.tier + 18)
    if best_alias_match is not None:
        boost = 12 if entry.entity_type == GlobalSearchEntityType.CUSTOMER else 4
        candidates.append(best_alias_match.tier + boost)
    if secondary_match is not None:
        candidates.append(secondary_match.tier + 6)

    if not candidates:
        return None

    return _ScoredEntry(
        entry=entry,
        score=max(candidates),
        primary_spans=primary_match.spans if primary_match is not None else (),
        code_spans=code_spans,
        secondary_spans=secondary_match.spans if secondary_match is not None else (),
        matched_alias=best_alias,
        matched_alias_spans=best_alias_match.spans if best_alias_match is not None else (),
    )


def _load_user_names(db: Session, raw_ids: Iterable[str | None]) -> dict[str, str]:
    int_ids: set[int] = set()
    for raw in raw_ids:
        if raw and str(raw).isdigit():
            int_ids.add(int(raw))
    if not int_ids:
        return {}
    rows = db.execute(select(User.id, User.name).where(User.id.in_(int_ids))).all()
    return {str(uid): str(name or "") for uid, name in rows}


def _load_explicit_customer_aliases(db: Session, team_id: int, customer_ids: set[int]) -> dict[int, str]:
    """Return one concise explicit alias per customer for optional badge display."""
    if not customer_ids:
        return {}
    result: dict[int, str] = {}
    fact_rows = db.execute(
        select(CustomerFact.customer_id, CustomerFact.subject, CustomerFact.content).where(
            CustomerFact.team_id == team_id,
            CustomerFact.customer_id.in_(customer_ids),
            CustomerFact.fact_type == "alias",
            CustomerFact.status == CustomerFactStatus.ACTIVE,
        )
    ).all()
    for cid, subject, content in fact_rows:
        candidate = (subject or content or "").strip()
        if candidate and len(candidate) <= 24 and int(cid) not in result:
            result[int(cid)] = candidate

    missing = customer_ids - set(result.keys())
    if missing:
        term_rows = db.execute(
            select(CustomerIdentityTerm.customer_id, CustomerIdentityTerm.term).where(
                CustomerIdentityTerm.team_id == team_id,
                CustomerIdentityTerm.customer_id.in_(missing),
                CustomerIdentityTerm.status == CustomerIdentityTermStatus.ACTIVE,
                CustomerIdentityTerm.term_type == CustomerIdentityTermType.ALIAS,
            )
        ).all()
        for cid, term in term_rows:
            candidate = (term or "").strip()
            if candidate and len(candidate) <= 24 and int(cid) not in result:
                result[int(cid)] = candidate
    return result


def _load_customer_last_touchpoints(db: Session, team_id: int, customer_ids: set[int]) -> dict[int, datetime]:
    if not customer_ids:
        return {}
    rows = db.execute(
        select(CustomerActivity.customer_id, func.max(CustomerActivity.occurred_at))
        .where(
            CustomerActivity.team_id == team_id,
            CustomerActivity.customer_id.in_(customer_ids),
        )
        .group_by(CustomerActivity.customer_id)
    ).all()
    return {int(cid): ts for cid, ts in rows if cid is not None and ts is not None}


def _customer_license_badge(customer: Customer, today_dt: datetime) -> SearchBadge | None:
    days = days_until_license_expiry(
        customer.license_expiry_date,
        bool(customer.license_is_permanent),
        today_dt.date(),
    )
    if days is None:
        return None
    if days < 0:
        return SearchBadge(label=f"授权已过期 {abs(days)} 天", tone="danger")
    if days == 0:
        return SearchBadge(label="授权今日到期", tone="danger")
    if days <= 30:
        return SearchBadge(label=f"授权剩 {days} 天", tone="warning")
    return None


def _opportunity_badge(opp: Opportunity) -> SearchBadge:
    if opp.status == OpportunityStatus.WON.value:
        return SearchBadge(label="已赢单", tone="success")
    if opp.status == OpportunityStatus.LOST.value:
        return SearchBadge(label="已输单", tone="neutral")
    if opp.current_stage_name:
        return SearchBadge(label=opp.current_stage_name, tone="warning")
    return SearchBadge(label="跟进中", tone="info")


def _contract_badge(status: str) -> SearchBadge:
    label, tone = _CONTRACT_STATUS_META.get(status, (status, "neutral"))
    return SearchBadge(label=label, tone=tone)


def _invoice_badge(status: str) -> SearchBadge:
    label, tone = _INVOICE_STATUS_META.get(status, (status, "neutral"))
    return SearchBadge(label=label, tone=tone)


def _journey_badge(status: str) -> SearchBadge:
    label, tone = _JOURNEY_STATUS_META.get(status, (status, "neutral"))
    return SearchBadge(label=label, tone=tone)


def _load_collaborator_customer_ids(
    db: Session, team_id: int, user_id: int, customer_ids: set[int]
) -> set[int]:
    if not customer_ids:
        return set()
    rows = db.execute(
        select(CustomerMember.customer_id).where(
            CustomerMember.team_id == team_id,
            CustomerMember.user_id == str(user_id),
            CustomerMember.customer_id.in_(customer_ids),
            CustomerMember.is_active.is_(True),
            CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
        )
    ).all()
    return {int(cid) for (cid,) in rows}


def _extract_activity_snippet(row: CustomerActivity, tokens: list[str]) -> str:
    """Pick the best activity text, mask any phones, and return a focused excerpt."""
    candidates = [row.summary, row.source_content, row.brief_summary, row.title]
    cleaned_texts = [
        _mask_phones_in_text(" ".join((text or "").split())) for text in candidates if (text or "").strip()
    ]
    if not cleaned_texts:
        return ""

    # Prefer the first text containing any query token (case-insensitive)
    for body in cleaned_texts:
        lower_body = body.lower()
        for tok in tokens:
            idx = lower_body.find(tok.lower())
            if idx >= 0:
                start = max(0, idx - _SNIPPET_RADIUS)
                end = min(len(body), idx + len(tok) + _SNIPPET_RADIUS + 20)
                excerpt = body[start:end].strip()
                if start > 0:
                    excerpt = f"…{excerpt}"
                if end < len(body):
                    excerpt = f"{excerpt}…"
                return excerpt

    body = cleaned_texts[0]
    if len(body) <= _SNIPPET_MAX_LEN:
        return body
    return f"{body[:_SNIPPET_MAX_LEN].strip()}…"


class _EmbeddingClient(Protocol):
    def embed_query(self, db: Session, team_id: int, query: str) -> Sequence[float]: ...


class _QdrantClient(Protocol):
    @property
    def enabled(self) -> bool: ...

    def search_team_customer_evidence(
        self,
        *,
        query_vector: Sequence[float],
        tenant_id: int,
        team_id: int,
        limit: int = 10,
        source_types: Sequence[SourceType] | None = None,
    ) -> list[CustomerEvidenceSearchResult]: ...


class GlobalSearchService:
    """Orchestrates Tier-1 instant search, Tier-2 on-demand activity search, and user recent views."""

    def __init__(
        self,
        embedding_service: _EmbeddingClient | None = None,
        qdrant_index_service: _QdrantClient | None = None,
    ) -> None:
        self.embedding_service: _EmbeddingClient = embedding_service or customer_embedding_service
        self.qdrant_index_service: _QdrantClient = qdrant_index_service or customer_qdrant_index_service
    # ------------------------------------------------------------------ Tier 1
    def quick_search(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        query: str,
        entity_type: SearchFilterType = "all",
        limit: int | None = None,
    ) -> QuickSearchResponse:
        raw_query = (query or "").strip()
        if not raw_query:
            return QuickSearchResponse(query="", selected_type=entity_type)

        norm_query = normalize_search_query(raw_query)
        tokens = [tok for tok in norm_query.split() if tok][:6]
        if not tokens:
            return QuickSearchResponse(query=raw_query, selected_type=entity_type)

        permission_codes = frozenset(p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id))
        uid_str = str(current_user.id)
        per_group_limit = limit if limit is not None else (5 if entity_type == "all" else 20)
        per_group_limit = max(1, min(per_group_limit, 50))

        visibility_clause = _entry_visibility_clause(team_id, uid_str, permission_codes)
        token_clauses = [_sql_token_clause(tok) for tok in tokens]

        candidate_rows = (
            db.query(GlobalSearchEntry)
            .filter(
                GlobalSearchEntry.team_id == team_id,
                GlobalSearchEntry.entity_type.in_(GlobalSearchEntityType.SEARCHABLE),
                visibility_clause,
                *token_clauses,
            )
            .order_by(GlobalSearchEntry.activity_at.desc(), GlobalSearchEntry.id.desc())
            .limit(_MAX_SQL_CANDIDATES)
            .all()
        )

        scored_by_type: dict[SearchEntityType, list[_ScoredEntry]] = {et: [] for et in _GROUP_ORDER}
        for row in candidate_rows:
            scored = _score_entry(row, raw_query, tokens)
            if scored is None:
                continue
            et = cast("SearchEntityType", row.entity_type)
            if et in scored_by_type:
                scored_by_type[et].append(scored)

        # Sort each category by score DESC, activity_at DESC
        for et in _GROUP_ORDER:
            scored_by_type[et].sort(
                key=lambda item: (
                    item.score,
                    item.entry.activity_at.timestamp() if item.entry.activity_at else 0.0,
                    item.entry.id,
                ),
                reverse=True,
            )

        # Hydrate the selected slice per category and re-verify live DB visibility & non-deletion
        groups: list[QuickSearchGroup] = []
        counts_map: dict[SearchEntityType, int] = {et: len(scored_by_type[et]) for et in _GROUP_ORDER}
        target_types: tuple[SearchEntityType, ...] = _GROUP_ORDER if entity_type == "all" else (entity_type,)

        now = business_now()
        for et in target_types:
            candidates = scored_by_type[et]
            if not candidates:
                continue
            # Oversample slightly in case a live row vanished between index read & hydration
            slice_candidates = candidates[: per_group_limit + 5]
            hydrated = self._hydrate_group(
                db=db,
                team_id=team_id,
                current_user=current_user,
                permission_codes=permission_codes,
                entity_type=et,
                scored_entries=slice_candidates,
                raw_query=raw_query,
                tokens=tokens,
                now=now,
            )
            dropped = len(slice_candidates) - len(hydrated)
            if dropped > 0:
                counts_map[et] = max(len(hydrated), counts_map[et] - dropped)
            if hydrated:
                groups.append(
                    QuickSearchGroup(
                        entity_type=et,
                        label=_GROUP_LABELS[et],
                        total=counts_map[et],
                        items=hydrated[:per_group_limit],
                    )
                )

        counts = QuickSearchCounts(
            all=sum(counts_map.values()),
            customer=counts_map["customer"],
            contact=counts_map["contact"],
            opportunity=counts_map["opportunity"],
            contract=counts_map["contract"],
            invoice=counts_map["invoice"],
        )
        return QuickSearchResponse(
            query=raw_query,
            selected_type=entity_type,
            counts=counts,
            groups=groups,
        )

    def _hydrate_group(
        self,
        *,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        entity_type: SearchEntityType,
        scored_entries: list[_ScoredEntry],
        raw_query: str,
        tokens: list[str],
        now: datetime,
    ) -> list[QuickSearchItem]:
        if entity_type == "customer":
            return self._hydrate_customers(db, team_id, current_user, permission_codes, scored_entries, now)
        if entity_type == "contact":
            return self._hydrate_contacts(
                db, team_id, current_user, permission_codes, scored_entries, raw_query, tokens
            )
        if entity_type == "opportunity":
            return self._hydrate_opportunities(db, team_id, current_user, permission_codes, scored_entries)
        if entity_type == "contract":
            return self._hydrate_contracts(db, team_id, current_user, permission_codes, scored_entries)
        return self._hydrate_invoices(db, team_id, current_user, permission_codes, scored_entries, raw_query, tokens)

    def _hydrate_customers(
        self,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        scored_entries: list[_ScoredEntry],
        now: datetime,
    ) -> list[QuickSearchItem]:
        ids = [int(item.entry.entity_id) for item in scored_entries]
        rows = db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(ids)).all()
        by_id = {int(c.id): c for c in rows}
        collab_ids = (
            set()
            if "customer:view:all" in permission_codes
            else _load_collaborator_customer_ids(db, team_id, current_user.id, set(by_id.keys()))
        )
        uid_str = str(current_user.id)
        owner_names = _load_user_names(db, [c.owner_id for c in rows])
        touchpoints = _load_customer_last_touchpoints(db, team_id, set(by_id.keys()))
        explicit_aliases = _load_explicit_customer_aliases(db, team_id, set(by_id.keys()))
        industry_cache: dict[str, str | None] = {}

        items: list[QuickSearchItem] = []
        for scored in scored_entries:
            customer = by_id.get(int(scored.entry.entity_id))
            if customer is None:
                continue
            if not (
                "customer:view:all" in permission_codes
                or int(customer.id) in collab_ids
                or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
            ):
                continue

            parts: list[SubtitleSegment] = []
            if customer.city:
                parts.append(SubtitleSegment(text=customer.city))
            if customer.industry:
                if customer.industry not in industry_cache:
                    industry_cache[customer.industry] = industry_display_service.display_name(db, customer.industry)
                ind_name = industry_cache[customer.industry]
                if ind_name:
                    parts.append(SubtitleSegment(text=ind_name))
            owner_name = owner_names.get(str(customer.owner_id or ""))
            if owner_name:
                parts.append(SubtitleSegment(text=f"负责人 {owner_name}"))
            last_tp = touchpoints.get(int(customer.id))
            if last_tp is not None:
                days_ago = max(0, (now.date() - last_tp.date()).days)
                parts.append(
                    SubtitleSegment(text="今天有跟进" if days_ago == 0 else f"最近跟进 {days_ago} 天前")
                )
            else:
                parts.append(SubtitleSegment(text="暂无跟进"))

            shown_alias = scored.matched_alias or explicit_aliases.get(int(customer.id))
            alias_spans = _to_ranges(scored.matched_alias_spans) if scored.matched_alias else []
            items.append(
                QuickSearchItem(
                    entity_type="customer",
                    entity_id=customer.public_id,
                    open_target_type="customer",
                    open_target_id=customer.public_id,
                    title=customer.account_name,
                    title_highlights=_to_ranges(scored.primary_spans),
                    matched_alias=shown_alias,
                    matched_alias_highlights=alias_spans,
                    subtitle_parts=parts,
                    badge=_customer_license_badge(customer, now),
                    monogram=_first_monogram(customer.account_name),
                )
            )
        return items

    def _hydrate_contacts(
        self,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        scored_entries: list[_ScoredEntry],
        raw_query: str,
        tokens: list[str],
    ) -> list[QuickSearchItem]:
        ids = [int(item.entry.entity_id) for item in scored_entries]
        rows = db.query(Contact).filter(Contact.team_id == team_id, Contact.id.in_(ids)).all()
        by_id = {int(c.id): c for c in rows}
        cids = {int(c.customer_id) for c in rows}
        customers = (
            {
                int(c.id): c
                for c in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(cids)).all()
            }
            if cids
            else {}
        )
        collab_ids = (
            set()
            if "customer:view:all" in permission_codes
            else _load_collaborator_customer_ids(db, team_id, current_user.id, set(customers.keys()))
        )
        uid_str = str(current_user.id)

        # Preserve relevance order, breaking equal scores with primary contact first
        ranked = sorted(
            scored_entries,
            key=lambda s: (
                s.score,
                1 if (by_id.get(int(s.entry.entity_id)) and by_id[int(s.entry.entity_id)].is_primary == 1) else 0,
            ),
            reverse=True,
        )

        items: list[QuickSearchItem] = []
        for scored in ranked:
            contact = by_id.get(int(scored.entry.entity_id))
            if contact is None:
                continue
            customer = customers.get(int(contact.customer_id))
            if customer is None:
                continue
            if not (
                "customer:view:all" in permission_codes
                or int(customer.id) in collab_ids
                or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
            ):
                continue

            parts: list[SubtitleSegment] = [
                SubtitleSegment(
                    text=customer.account_name,
                    highlights=_to_ranges(scored.secondary_spans),
                )
            ]
            if contact.position:
                parts.append(SubtitleSegment(text=contact.position))
            masked_mobile = mask_mobile_number(contact.mobile)
            _, mobile_spans = _match_contact_phone_multi(contact.mobile, raw_query, tokens)
            if masked_mobile:
                parts.append(
                    SubtitleSegment(
                        text=masked_mobile,
                        highlights=_to_ranges(mobile_spans),
                        mono=True,
                    )
                )

            tag = "主联系人" if contact.is_primary == 1 else ("决策人" if contact.is_decision_maker == 1 else None)
            items.append(
                QuickSearchItem(
                    entity_type="contact",
                    entity_id=str(contact.id),
                    open_target_type="customer",
                    open_target_id=customer.public_id,
                    open_hint="打开所属客户",
                    title=contact.name,
                    title_highlights=_to_ranges(scored.primary_spans),
                    title_tag=tag,
                    subtitle_parts=parts,
                    monogram=_first_monogram(contact.name),
                )
            )
        return items

    def _hydrate_opportunities(
        self,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        scored_entries: list[_ScoredEntry],
    ) -> list[QuickSearchItem]:
        ids = [int(item.entry.entity_id) for item in scored_entries]
        rows = db.query(Opportunity).filter(Opportunity.team_id == team_id, Opportunity.id.in_(ids)).all()
        by_id = {int(o.id): o for o in rows}
        cids = {int(o.customer_id) for o in rows}
        customers = (
            {
                int(c.id): c
                for c in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(cids)).all()
            }
            if cids
            else {}
        )
        collab_ids = (
            set()
            if "opportunity:view:all" in permission_codes
            else _load_collaborator_customer_ids(db, team_id, current_user.id, cids)
        )
        owner_names = _load_user_names(db, [o.owner_id for o in rows])
        uid_str = str(current_user.id)

        items: list[QuickSearchItem] = []
        for scored in scored_entries:
            opp = by_id.get(int(scored.entry.entity_id))
            if opp is None:
                continue
            if not (
                "opportunity:view:all" in permission_codes
                or int(opp.customer_id) in collab_ids
                or ("opportunity:view:own" in permission_codes and opp.owner_id == uid_str)
            ):
                continue

            customer = customers.get(int(opp.customer_id))
            parts: list[SubtitleSegment] = []
            if customer is not None:
                parts.append(
                    SubtitleSegment(text=customer.account_name, highlights=_to_ranges(scored.secondary_spans))
                )
            parts.append(SubtitleSegment(text=_format_cny(opp.total_amount), mono=True))
            if opp.expected_closing_date is not None:
                parts.append(SubtitleSegment(text=f"预计 {opp.expected_closing_date.isoformat()}", mono=True))
            owner_name = owner_names.get(str(opp.owner_id or ""))
            if owner_name:
                parts.append(SubtitleSegment(text=f"负责人 {owner_name}"))

            items.append(
                QuickSearchItem(
                    entity_type="opportunity",
                    entity_id=opp.public_id,
                    open_target_type="opportunity",
                    open_target_id=opp.public_id,
                    title=opp.opportunity_name,
                    title_highlights=_to_ranges(scored.primary_spans),
                    code=opp.opportunity_number if scored.code_spans else None,
                    code_highlights=_to_ranges(scored.code_spans) if scored.code_spans else [],
                    subtitle_parts=parts,
                    badge=_opportunity_badge(opp),
                )
            )
        return items

    def _hydrate_contracts(
        self,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        scored_entries: list[_ScoredEntry],
    ) -> list[QuickSearchItem]:
        ids = [int(item.entry.entity_id) for item in scored_entries]
        rows = (
            db.query(Contract)
            .filter(Contract.team_id == team_id, Contract.id.in_(ids), Contract.deleted_at.is_(None))
            .all()
        )
        by_id = {int(c.id): c for c in rows}
        cids = {int(c.customer_id) for c in rows}
        customers = (
            {
                int(c.id): c
                for c in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(cids)).all()
            }
            if cids
            else {}
        )
        collab_ids = (
            set()
            if "contract:view:all" in permission_codes
            else _load_collaborator_customer_ids(db, team_id, current_user.id, cids)
        )
        uid_str = str(current_user.id)

        items: list[QuickSearchItem] = []
        for scored in scored_entries:
            contract = by_id.get(int(scored.entry.entity_id))
            if contract is None:
                continue
            if not (
                "contract:view:all" in permission_codes
                or ("contract:view:own" in permission_codes and contract.owner_id == uid_str)
                or int(contract.customer_id) in collab_ids
            ):
                continue

            customer = customers.get(int(contract.customer_id))
            parts: list[SubtitleSegment] = []
            if customer is not None:
                parts.append(
                    SubtitleSegment(text=customer.account_name, highlights=_to_ranges(scored.secondary_spans))
                )
            parts.append(SubtitleSegment(text=_format_cny(contract.total_amount), mono=True))

            # T5: collaborator contract read access NEVER leaks payment amounts without payment view scope
            finance_view = contract_finance_view(contract, current_user.id, permission_codes)
            if finance_view.payment:
                total = contract.total_amount or Decimal(0)
                paid = contract.total_paid_amount or Decimal(0)
                pct = round(float(paid / total) * 100) if total > 0 else 0
                pct = max(0, min(pct, 100))
                parts.append(SubtitleSegment(text=f"已回款 {_format_cny(paid)} ({pct}%)", mono=True))

            items.append(
                QuickSearchItem(
                    entity_type="contract",
                    entity_id=str(contract.id),
                    open_target_type="contract",
                    open_target_id=str(contract.id),
                    title=contract.contract_name,
                    title_highlights=_to_ranges(scored.primary_spans),
                    code=contract.contract_number,
                    code_highlights=_to_ranges(scored.code_spans),
                    subtitle_parts=parts,
                    badge=_contract_badge(contract.status),
                )
            )
        return items

    def _hydrate_invoices(
        self,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        scored_entries: list[_ScoredEntry],
        raw_query: str,
        tokens: list[str],
    ) -> list[QuickSearchItem]:
        if "invoice:view:all" not in permission_codes and "invoice:view:own" not in permission_codes:
            return []
        ids = [int(item.entry.entity_id) for item in scored_entries]
        rows = (
            db.query(InvoiceApplication)
            .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.id.in_(ids))
            .all()
        )
        by_id = {int(inv.id): inv for inv in rows}
        cids = {int(inv.customer_id) for inv in rows}
        contract_ids = {int(inv.contract_id) for inv in rows}
        customers = (
            {
                int(c.id): c
                for c in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(cids)).all()
            }
            if cids
            else {}
        )
        contracts = (
            {
                int(c.id): c
                for c in db.query(Contract).filter(Contract.team_id == team_id, Contract.id.in_(contract_ids)).all()
            }
            if contract_ids
            else {}
        )
        uid_str = str(current_user.id)

        items: list[QuickSearchItem] = []
        for scored in scored_entries:
            inv = by_id.get(int(scored.entry.entity_id))
            if inv is None:
                continue
            if "invoice:view:all" not in permission_codes and inv.applicant_id != uid_str:
                continue

            title = (inv.invoice_title_text or inv.application_number).strip()
            customer = customers.get(int(inv.customer_id))
            contract = contracts.get(int(inv.contract_id))

            app_num_match = _match_text_multi(inv.application_number, raw_query, tokens)
            parts: list[SubtitleSegment] = []
            if customer is not None:
                cust_match = _match_text_multi(customer.account_name, raw_query, tokens)
                parts.append(
                    SubtitleSegment(
                        text=customer.account_name,
                        highlights=_to_ranges(cust_match.spans) if cust_match else [],
                    )
                )
            if contract is not None and contract.contract_name:
                con_match = _match_text_multi(contract.contract_name, raw_query, tokens)
                parts.append(
                    SubtitleSegment(
                        text=contract.contract_name,
                        highlights=_to_ranges(con_match.spans) if con_match else [],
                    )
                )
            parts.append(SubtitleSegment(text=_format_cny(inv.invoice_amount), mono=True))
            if inv.issued_time is not None:
                parts.append(SubtitleSegment(text=f"开票 {inv.issued_time.strftime('%Y-%m-%d')}", mono=True))
            elif inv.created_time is not None:
                parts.append(SubtitleSegment(text=f"申请 {inv.created_time.strftime('%Y-%m-%d')}", mono=True))
            if inv.invoice_number:
                inv_num_match = _match_text_multi(inv.invoice_number, raw_query, tokens)
                if inv_num_match is not None:
                    # Offset highlights by prefix length "票号 " (3 chars)
                    shifted = [HighlightRange(start=s + 3, end=e + 3) for s, e in inv_num_match.spans if e > s]
                    parts.append(SubtitleSegment(text=f"票号 {inv.invoice_number}", highlights=shifted, mono=True))

            items.append(
                QuickSearchItem(
                    entity_type="invoice",
                    entity_id=str(inv.id),
                    open_target_type="invoice",
                    open_target_id=str(inv.id),
                    title=title,
                    title_highlights=_to_ranges(scored.primary_spans),
                    code=inv.application_number,
                    code_highlights=_to_ranges(app_num_match.spans) if app_num_match else [],
                    subtitle_parts=parts,
                    badge=_invoice_badge(inv.status),
                )
            )
        return items

    # ------------------------------------------------------------------ Tier 2
    def search_activities(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        query: str,
        limit: int = 20,
    ) -> ActivitySearchResponse:
        raw_query = (query or "").strip()
        permission_codes = frozenset(p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id))
        scope_label = "含全部客户" if "customer:view:all" in permission_codes else "仅含你有权查看的客户"
        if not raw_query:
            return ActivitySearchResponse(
                query="",
                mode_used="hybrid" if self.qdrant_index_service.enabled else "keyword",
                scope_label=scope_label,
                total=0,
                items=[],
            )

        uid_str = str(current_user.id)
        safe_limit = max(1, min(limit, 50))
        tokens = [tok for tok in raw_query.split() if tok][:6]
        visibility_clause = _customer_visible_clause(
            team_id, uid_str, permission_codes, Customer.id, Customer.owner_id
        )

        # 1. Keyword match (multi-term AND across title/brief_summary/summary/source_content/customer name)
        token_predicates: list[ColumnElement[bool]] = []
        for tok in tokens:
            like = f"%{escape_like_wildcards(tok)}%"
            token_predicates.append(
                or_(
                    CustomerActivity.title.ilike(like),
                    CustomerActivity.brief_summary.ilike(like),
                    CustomerActivity.summary.ilike(like),
                    CustomerActivity.source_content.ilike(like),
                    Customer.account_name.ilike(like),
                )
            )

        keyword_rows = (
            db.query(CustomerActivity)
            .join(Customer, Customer.id == CustomerActivity.customer_id)
            .filter(
                CustomerActivity.team_id == team_id,
                Customer.team_id == team_id,
                CustomerActivity.customer_id.is_not(None),
                visibility_clause,
                *token_predicates,
            )
            .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
            .limit(min(safe_limit * 3, 90))
            .all()
        )

        activities_by_id: dict[int, CustomerActivity] = {}
        keyword_ids: set[int] = set()
        for row in keyword_rows:
            aid = int(row.id)
            activities_by_id[aid] = row
            keyword_ids.add(aid)

        # 2. On-demand semantic match with graceful keyword fallback
        semantic_scores: dict[int, float] = {}
        degraded_reason: str | None = None
        mode_used: Literal["hybrid", "keyword"] = "hybrid"

        if not self.qdrant_index_service.enabled:
            mode_used = "keyword"
            degraded_reason = "当前仅按关键词匹配跟进记录"
        else:
            try:
                query_vector = self.embedding_service.embed_query(db, team_id, raw_query)
                semantic_hits = self.qdrant_index_service.search_team_customer_evidence(
                    query_vector=query_vector,
                    tenant_id=team_id,
                    team_id=team_id,
                    limit=min(max(safe_limit * 3, 12), 60),
                    source_types=_SEMANTIC_SOURCE_TYPES,
                )
                wanted_ids: list[int] = []
                for hit in semantic_hits:
                    if hit.source_object_id and hit.source_object_id.isdigit() and hit.score >= DEFAULT_MIN_SCORE:
                        aid = int(hit.source_object_id)
                        semantic_scores[aid] = max(semantic_scores.get(aid, 0.0), float(hit.score))
                        if aid not in activities_by_id:
                            wanted_ids.append(aid)
                if wanted_ids:
                    sem_rows = (
                        db.query(CustomerActivity)
                        .join(Customer, Customer.id == CustomerActivity.customer_id)
                        .filter(
                            CustomerActivity.team_id == team_id,
                            Customer.team_id == team_id,
                            CustomerActivity.id.in_(wanted_ids),
                            visibility_clause,
                        )
                        .all()
                    )
                    for row in sem_rows:
                        activities_by_id[int(row.id)] = row
            except Exception as exc:
                logger.warning("global_search.activities semantic search degraded: %s", exc)
                mode_used = "keyword"
                degraded_reason = "语义检索暂不可用，已切换为关键词匹配"

        if not activities_by_id:
            return ActivitySearchResponse(
                query=raw_query,
                mode_used=mode_used,
                degraded_reason=degraded_reason,
                scope_label=scope_label,
                total=0,
                items=[],
            )

        # Rank: hybrid > keyword > semantic (by score), then occurred_at DESC
        def _rank_key(row: CustomerActivity) -> tuple[int, float, float]:
            aid = int(row.id)
            in_kw = aid in keyword_ids
            sem_score = semantic_scores.get(aid, 0.0)
            in_sem = aid in semantic_scores
            if in_kw and in_sem:
                bucket = 3
            elif in_kw:
                bucket = 2
            else:
                bucket = 1
            occ_ts = row.occurred_at.timestamp() if row.occurred_at else 0.0
            return (bucket, sem_score, occ_ts)

        ordered = sorted(activities_by_id.values(), key=_rank_key, reverse=True)
        total_matched = len(ordered)
        selected = ordered[:safe_limit]

        cids = {int(row.customer_id) for row in selected if row.customer_id is not None}
        customers = (
            {
                int(c.id): c
                for c in db.query(Customer).filter(Customer.team_id == team_id, Customer.id.in_(cids)).all()
            }
            if cids
            else {}
        )
        author_names = _load_user_names(db, [str(row.creator_id or row.owner_id or "") for row in selected])

        items: list[ActivitySearchItem] = []
        for row in selected:
            if row.customer_id is None:
                continue
            customer = customers.get(int(row.customer_id))
            if customer is None:
                continue
            aid = int(row.id)
            in_kw = aid in keyword_ids
            in_sem = aid in semantic_scores
            match_source: ActivityMatchSource = (
                "hybrid" if (in_kw and in_sem) else ("keyword" if in_kw else "semantic")
            )
            kind_str = str(row.activity_kind)
            meta = ACTIVITY_KIND_META.get(kind_str)
            is_meeting = bool(meta and meta.get("category") == "MEETING")
            kind_label = "会议纪要" if is_meeting else "跟进记录"
            author_key = str(row.creator_id or row.owner_id or "")
            items.append(
                ActivitySearchItem(
                    activity_id=aid,
                    customer_public_id=customer.public_id,
                    customer_name=customer.account_name,
                    customer_monogram=_first_monogram(customer.account_name),
                    activity_kind=kind_str,
                    activity_kind_label=kind_label,
                    is_meeting=is_meeting,
                    match_source=match_source,
                    occurred_at=cast("datetime", row.occurred_at),
                    author_name=author_names.get(author_key) or None,
                    snippet=_extract_activity_snippet(row, tokens),
                    highlight_terms=tokens,
                )
            )

        return ActivitySearchResponse(
            query=raw_query,
            mode_used=mode_used,
            degraded_reason=degraded_reason,
            scope_label=scope_label,
            total=total_matched,
            items=items,
        )

    # ------------------------------------------------------------ Recent Views
    def record_recent_view(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        entity_type: RecentEntityType,
        entity_id: str,
    ) -> bool:
        permission_codes = frozenset(p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id))
        canonical_id = self._resolve_authorized_recent_entity_id(
            db=db,
            team_id=team_id,
            current_user=current_user,
            permission_codes=permission_codes,
            entity_type=entity_type,
            entity_id=entity_id.strip(),
        )
        if canonical_id is None:
            return False

        now = business_now()
        existing = (
            db.query(UserRecentView)
            .filter(
                UserRecentView.team_id == team_id,
                UserRecentView.user_id == current_user.id,
                UserRecentView.entity_type == entity_type,
                UserRecentView.entity_id == canonical_id,
            )
            .first()
        )
        if existing is not None:
            existing.viewed_at = now
        else:
            db.add(
                UserRecentView(
                    team_id=team_id,
                    user_id=current_user.id,
                    entity_type=entity_type,
                    entity_id=canonical_id,
                    viewed_at=now,
                )
            )
        db.flush()

        # Keep at most _MAX_RECENT_STORED_PER_USER rows per (team_id, user_id)
        keep_ids = [
            int(row_id)
            for (row_id,) in db.execute(
                select(UserRecentView.id)
                .where(
                    UserRecentView.team_id == team_id,
                    UserRecentView.user_id == current_user.id,
                )
                .order_by(UserRecentView.viewed_at.desc(), UserRecentView.id.desc())
                .limit(_MAX_RECENT_STORED_PER_USER)
            ).all()
        ]
        if keep_ids:
            db.execute(
                delete(UserRecentView).where(
                    UserRecentView.team_id == team_id,
                    UserRecentView.user_id == current_user.id,
                    UserRecentView.id.notin_(keep_ids),
                )
            )
        db.commit()
        return True

    def list_recent_views(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        limit: int = 8,
    ) -> RecentViewsResponse:
        safe_limit = max(1, min(limit, 20))
        permission_codes = frozenset(p.code for p in permission_crud.get_user_permissions(db, current_user.id, team_id))
        uid_str = str(current_user.id)

        raw_rows = (
            db.query(UserRecentView)
            .filter(
                UserRecentView.team_id == team_id,
                UserRecentView.user_id == current_user.id,
            )
            .order_by(UserRecentView.viewed_at.desc(), UserRecentView.id.desc())
            .limit(_MAX_RECENT_STORED_PER_USER)
            .all()
        )
        if not raw_rows:
            return RecentViewsResponse(items=[])

        hydrated = self._hydrate_recent_views(
            db=db,
            team_id=team_id,
            current_user=current_user,
            uid_str=uid_str,
            permission_codes=permission_codes,
            rows=raw_rows,
        )
        return RecentViewsResponse(items=hydrated[:safe_limit])

    def _resolve_authorized_recent_entity_id(
        self,
        *,
        db: Session,
        team_id: int,
        current_user: User,
        permission_codes: frozenset[str],
        entity_type: RecentEntityType,
        entity_id: str,
    ) -> str | None:
        uid_str = str(current_user.id)
        if not entity_id:
            return None

        if entity_type == "customer":
            cust_q = db.query(Customer).filter(Customer.team_id == team_id)
            customer = (
                cust_q.filter(Customer.id == int(entity_id)).first()
                if entity_id.isdigit()
                else cust_q.filter(Customer.public_id == entity_id).first()
            )
            if customer is None:
                return None
            collab = _load_collaborator_customer_ids(db, team_id, current_user.id, {int(customer.id)})
            if (
                "customer:view:all" in permission_codes
                or int(customer.id) in collab
                or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
            ):
                return customer.public_id
            return None

        if entity_type == "contact":
            if not entity_id.isdigit():
                return None
            contact = db.query(Contact).filter(Contact.team_id == team_id, Contact.id == int(entity_id)).first()
            if contact is None:
                return None
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.id == contact.customer_id).first()
            )
            if customer is None:
                return None
            collab = _load_collaborator_customer_ids(db, team_id, current_user.id, {int(customer.id)})
            if (
                "customer:view:all" in permission_codes
                or int(customer.id) in collab
                or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
            ):
                return str(contact.id)
            return None

        if entity_type == "opportunity":
            opp_q = db.query(Opportunity).filter(Opportunity.team_id == team_id)
            opp = (
                opp_q.filter(Opportunity.id == int(entity_id)).first()
                if entity_id.isdigit()
                else opp_q.filter(Opportunity.public_id == entity_id).first()
            )
            if opp is None:
                return None
            collab = _load_collaborator_customer_ids(db, team_id, current_user.id, {int(opp.customer_id)})
            if (
                "opportunity:view:all" in permission_codes
                or int(opp.customer_id) in collab
                or ("opportunity:view:own" in permission_codes and opp.owner_id == uid_str)
            ):
                return opp.public_id
            return None

        if entity_type == "contract":
            if not entity_id.isdigit():
                return None
            contract = (
                db.query(Contract)
                .filter(Contract.team_id == team_id, Contract.id == int(entity_id), Contract.deleted_at.is_(None))
                .first()
            )
            if contract is None:
                return None
            collab = _load_collaborator_customer_ids(db, team_id, current_user.id, {int(contract.customer_id)})
            if (
                "contract:view:all" in permission_codes
                or ("contract:view:own" in permission_codes and contract.owner_id == uid_str)
                or int(contract.customer_id) in collab
            ):
                return str(contract.id)
            return None

        if entity_type == "invoice":
            if not entity_id.isdigit():
                return None
            inv = (
                db.query(InvoiceApplication)
                .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.id == int(entity_id))
                .first()
            )
            if inv is None:
                return None
            if "invoice:view:all" in permission_codes or (
                "invoice:view:own" in permission_codes and inv.applicant_id == uid_str
            ):
                return str(inv.id)
            return None

        if entity_type == "deal_journey":
            journey_q = db.query(CustomerDealJourney).filter(CustomerDealJourney.team_id == team_id)
            if entity_id.isdigit():
                journey_q = journey_q.filter(CustomerDealJourney.id == int(entity_id))
            else:
                journey_q = journey_q.filter(CustomerDealJourney.public_id == entity_id)
            j_clause = journey_visibility_clause(
                team_id=team_id,
                user_id=current_user.id,
                permission_codes=permission_codes,
            )
            if j_clause is not None:
                journey_q = journey_q.filter(j_clause)
            journey = journey_q.first()
            if journey is None:
                return None
            return str(journey.public_id)

        return None

    def _hydrate_recent_views(
        self,
        *,
        db: Session,
        team_id: int,
        current_user: User,
        uid_str: str,
        permission_codes: frozenset[str],
        rows: list[UserRecentView],
    ) -> list[RecentViewItem]:
        now = business_now()
        customer_pubs = {r.entity_id for r in rows if r.entity_type == "customer"}
        contact_ids = {int(r.entity_id) for r in rows if r.entity_type == "contact" and r.entity_id.isdigit()}
        opp_pubs = {r.entity_id for r in rows if r.entity_type == "opportunity"}
        contract_ids = {int(r.entity_id) for r in rows if r.entity_type == "contract" and r.entity_id.isdigit()}
        invoice_ids = {int(r.entity_id) for r in rows if r.entity_type == "invoice" and r.entity_id.isdigit()}
        journey_pubs = {r.entity_id for r in rows if r.entity_type == "deal_journey"}

        contacts_by_id = (
            {
                int(c.id): c
                for c in db.query(Contact).filter(Contact.team_id == team_id, Contact.id.in_(contact_ids)).all()
            }
            if contact_ids
            else {}
        )
        opps_by_pub = (
            {
                str(o.public_id): o
                for o in db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.public_id.in_(opp_pubs))
                .all()
            }
            if opp_pubs
            else {}
        )
        contracts_by_id = (
            {
                int(c.id): c
                for c in db.query(Contract)
                .filter(Contract.team_id == team_id, Contract.id.in_(contract_ids), Contract.deleted_at.is_(None))
                .all()
            }
            if contract_ids
            else {}
        )
        invoices_by_id = (
            {
                int(inv.id): inv
                for inv in db.query(InvoiceApplication)
                .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.id.in_(invoice_ids))
                .all()
            }
            if invoice_ids
            else {}
        )
        journeys_by_pub: dict[str, CustomerDealJourney] = {}
        if journey_pubs:
            jq = db.query(CustomerDealJourney).filter(
                CustomerDealJourney.team_id == team_id,
                CustomerDealJourney.public_id.in_(journey_pubs),
            )
            j_clause = journey_visibility_clause(
                team_id=team_id,
                user_id=current_user.id,
                permission_codes=permission_codes,
            )
            if j_clause is not None:
                jq = jq.filter(j_clause)
            journeys_by_pub = {str(j.public_id): j for j in jq.all()}

        # Batch-load all referenced customers by public_id or numeric id
        needed_customer_ids: set[int] = set()
        for c in contacts_by_id.values():
            needed_customer_ids.add(int(c.customer_id))
        for o in opps_by_pub.values():
            needed_customer_ids.add(int(o.customer_id))
        for ct in contracts_by_id.values():
            needed_customer_ids.add(int(ct.customer_id))
        for inv in invoices_by_id.values():
            needed_customer_ids.add(int(inv.customer_id))
        for j in journeys_by_pub.values():
            needed_customer_ids.add(int(j.customer_id))

        cust_predicates: list[ColumnElement[bool]] = []
        if customer_pubs:
            cust_predicates.append(Customer.public_id.in_(customer_pubs))
        if needed_customer_ids:
            cust_predicates.append(Customer.id.in_(needed_customer_ids))
        customers_list = (
            db.query(Customer).filter(Customer.team_id == team_id, or_(*cust_predicates)).all()
            if cust_predicates
            else []
        )
        customers_by_id = {int(c.id): c for c in customers_list}
        customers_by_pub = {str(c.public_id): c for c in customers_list}

        all_customer_ids = set(customers_by_id.keys())
        collab_ids = (
            all_customer_ids
            if (
                "customer:view:all" in permission_codes
                and "opportunity:view:all" in permission_codes
                and "contract:view:all" in permission_codes
                and bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS)
            )
            else _load_collaborator_customer_ids(db, team_id, current_user.id, all_customer_ids)
        )

        # Contract names for invoice subtitles
        inv_contract_ids = {int(inv.contract_id) for inv in invoices_by_id.values()} - set(contracts_by_id.keys())
        extra_contracts = (
            {
                int(c.id): c
                for c in db.query(Contract).filter(Contract.team_id == team_id, Contract.id.in_(inv_contract_ids)).all()
            }
            if inv_contract_ids
            else {}
        )
        all_contracts = {**contracts_by_id, **extra_contracts}

        owner_names = _load_user_names(
            db,
            [
                *[c.owner_id for c in customers_list],
                *[o.owner_id for o in opps_by_pub.values()],
            ],
        )

        items: list[RecentViewItem] = []
        for row in rows:
            etype = cast("RecentEntityType", row.entity_type)

            if etype == "customer":
                customer = customers_by_pub.get(row.entity_id)
                if customer is None:
                    continue
                if not (
                    "customer:view:all" in permission_codes
                    or int(customer.id) in collab_ids
                    or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
                ):
                    continue
                sub_parts = ["客户"]
                if customer.city:
                    sub_parts.append(customer.city)
                owner = owner_names.get(str(customer.owner_id or ""))
                if owner:
                    sub_parts.append(owner)
                items.append(
                    RecentViewItem(
                        entity_type="customer",
                        entity_id=customer.public_id,
                        open_target_type="customer",
                        open_target_id=customer.public_id,
                        title=customer.account_name,
                        subtitle=" · ".join(sub_parts),
                        badge=_customer_license_badge(customer, now),
                        monogram=_first_monogram(customer.account_name),
                        viewed_at=row.viewed_at,
                    )
                )
                continue

            if etype == "contact" and row.entity_id.isdigit():
                contact = contacts_by_id.get(int(row.entity_id))
                if contact is None:
                    continue
                customer = customers_by_id.get(int(contact.customer_id))
                if customer is None:
                    continue
                if not (
                    "customer:view:all" in permission_codes
                    or int(customer.id) in collab_ids
                    or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
                ):
                    continue
                sub_parts = ["联系人", customer.account_name]
                if contact.position:
                    sub_parts.append(contact.position)
                masked = mask_mobile_number(contact.mobile)
                if masked:
                    sub_parts.append(masked)
                items.append(
                    RecentViewItem(
                        entity_type="contact",
                        entity_id=str(contact.id),
                        open_target_type="customer",
                        open_target_id=customer.public_id,
                        title=contact.name,
                        subtitle=" · ".join(sub_parts),
                        monogram=_first_monogram(contact.name),
                        viewed_at=row.viewed_at,
                    )
                )
                continue

            if etype == "opportunity":
                opp = opps_by_pub.get(row.entity_id)
                if opp is None:
                    continue
                if not (
                    "opportunity:view:all" in permission_codes
                    or int(opp.customer_id) in collab_ids
                    or ("opportunity:view:own" in permission_codes and opp.owner_id == uid_str)
                ):
                    continue
                customer = customers_by_id.get(int(opp.customer_id))
                sub_parts = ["商机"]
                if customer is not None:
                    sub_parts.append(customer.account_name)
                if opp.current_stage_name:
                    sub_parts.append(opp.current_stage_name)
                sub_parts.append(_format_cny(opp.total_amount))
                items.append(
                    RecentViewItem(
                        entity_type="opportunity",
                        entity_id=opp.public_id,
                        open_target_type="opportunity",
                        open_target_id=opp.public_id,
                        title=opp.opportunity_name,
                        subtitle=" · ".join(sub_parts),
                        badge=_opportunity_badge(opp),
                        viewed_at=row.viewed_at,
                    )
                )
                continue

            if etype == "contract" and row.entity_id.isdigit():
                contract = contracts_by_id.get(int(row.entity_id))
                if contract is None:
                    continue
                if not (
                    "contract:view:all" in permission_codes
                    or ("contract:view:own" in permission_codes and contract.owner_id == uid_str)
                    or int(contract.customer_id) in collab_ids
                ):
                    continue
                customer = customers_by_id.get(int(contract.customer_id))
                sub_parts = ["合同"]
                if customer is not None:
                    sub_parts.append(customer.account_name)
                sub_parts.append(_format_cny(contract.total_amount))
                items.append(
                    RecentViewItem(
                        entity_type="contract",
                        entity_id=str(contract.id),
                        open_target_type="contract",
                        open_target_id=str(contract.id),
                        title=contract.contract_name,
                        subtitle=" · ".join(sub_parts),
                        code=contract.contract_number,
                        badge=_contract_badge(contract.status),
                        viewed_at=row.viewed_at,
                    )
                )
                continue

            if etype == "invoice" and row.entity_id.isdigit():
                inv_row = invoices_by_id.get(int(row.entity_id))
                if inv_row is None:
                    continue
                if "invoice:view:all" not in permission_codes and not (
                    "invoice:view:own" in permission_codes and inv_row.applicant_id == uid_str
                ):
                    continue
                customer = customers_by_id.get(int(inv_row.customer_id))
                contract = all_contracts.get(int(inv_row.contract_id))
                sub_parts = ["发票"]
                if customer is not None:
                    sub_parts.append(customer.account_name)
                if contract is not None and contract.contract_name:
                    sub_parts.append(contract.contract_name)
                sub_parts.append(_format_cny(inv_row.invoice_amount))
                items.append(
                    RecentViewItem(
                        entity_type="invoice",
                        entity_id=str(inv_row.id),
                        open_target_type="invoice",
                        open_target_id=str(inv_row.id),
                        title=(inv_row.invoice_title_text or inv_row.application_number).strip(),
                        subtitle=" · ".join(sub_parts),
                        code=inv_row.application_number,
                        badge=_invoice_badge(inv_row.status),
                        viewed_at=row.viewed_at,
                    )
                )
                continue

            if etype == "deal_journey":
                journey = journeys_by_pub.get(row.entity_id)
                if journey is None:
                    continue
                customer = customers_by_id.get(int(journey.customer_id))
                sub_parts = ["业务旅程"]
                if customer is not None:
                    sub_parts.append(customer.account_name)
                open_type: RecentOpenTargetType = "deal_journey"
                items.append(
                    RecentViewItem(
                        entity_type="deal_journey",
                        entity_id=str(journey.public_id),
                        open_target_type=open_type,
                        open_target_id=str(journey.public_id),
                        open_customer_id=customer.public_id if customer is not None else None,
                        title=str(journey.name),
                        subtitle=" · ".join(sub_parts),
                        badge=_journey_badge(str(journey.status)),
                        viewed_at=row.viewed_at,
                    )
                )

        return items


global_search_service = GlobalSearchService()
