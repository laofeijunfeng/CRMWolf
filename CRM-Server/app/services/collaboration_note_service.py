# ruff: noqa: RUF001 -- Chinese user-facing messages, labels, and docstrings.
"""Domain service for CRM-325 two-layer collaboration notes (customer long-term & deal-journey).

Enforces:
- Multi-tenant team_id isolation (404 across teams)
- Strict entity view parity with InternalDiscussionService & deps.py
- Strict Q4=A edit rights (entity edit right OR active customer member EDIT/FOLLOW_UP; CONTRACT always read-only)
- Atomic optimistic locking (expected_version) with structured 409 NOTE_VERSION_CONFLICT + latest_note snapshot
- Read-only recent formal customer activities (Q5=A, T2) without 403 for opportunity-only owners
- Zero side effects on crm_customer_activities, customer touch dates, contracts, approvals, or Feishu jobs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.crud.collaboration_note import collaboration_note_crud
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.crud.permission import permission_crud
from app.models.collaboration_note import CollaborationNote, CollaborationNoteScopeType
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney
from app.models.opportunity import Opportunity
from app.models.role import Role
from app.models.user import User
from app.models.user_role import UserRole
from app.schemas.collaboration_note import (
    CollaborationNoteConflictDetail,
    CollaborationNoteEntityType,
    CollaborationNoteResponse,
    CollaborationNoteSaveRequest,
    CollaborationNoteScopeTypeLiteral,
    CollaborationNoteUserSummary,
    CustomerCollaborationOverviewResponse,
    CustomerDealNoteSummaryItem,
    RecentFormalActivityItem,
)
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS
from app.services.customer_activity_brief_summary import display_summary
from app.services.customer_activity_kinds import get_activity_kind_meta
from app.services.customer_activity_meeting_markdown import strip_internal_action_ids
from app.services.deal_journey_stage import (
    BOARD_STAGE_LABELS,
    BusinessJourneyContractSummary,
    BusinessJourneyInvoiceSummary,
    BusinessJourneyPaymentSummary,
    infer_board_stage,
    load_invoice_summaries,
)
from app.services.journey_metric_rules import load_journey_metrics
from app.utils.time import business_now

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

_SUPPORTED_ENTITY_TYPES = frozenset({"CUSTOMER", "OPPORTUNITY", "DEAL_JOURNEY", "CONTRACT"})
_WRITABLE_MEMBER_LEVELS = frozenset({"EDIT", "FOLLOW_UP"})
_MEMBER_ROLE_LABELS: dict[str, str] = {
    "SALES": "销售",
    "PRESALES": "售前",
    "DELIVERY": "交付",
    "SUPPORT": "客服",
    "OTHER": "协作",
}
_EXCERPT_MAX_CHARS = 180
_AUTO_TITLE_MAX_CHARS = 60
_RECENT_ACTIVITIES_LIMIT = 5

_MD_LINE_PREFIX_RE = re.compile(r"^\s*(?:#{1,6}\s+|-\s+\[[ xX]\]\s+|[-*+]\s+|>\s+)")
_MD_INLINE_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_MD_INLINE_CODE_RE = re.compile(r"`([^`]+)`")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")

_CONTRACT_READONLY_REASON = "合同详情仅支持只读对照所属旅程的大单协作笔记"
_CONTRACT_WRITE_DENIED = "合同详情仅支持只读查看所属旅程的大单协作笔记，请前往对应业务旅程或商机编辑"
_ORPHAN_OPPORTUNITY_REASON = "该商机尚未关联业务旅程，关联后可使用大单协作笔记"
_ORPHAN_CONTRACT_REASON = "该合同尚未关联业务旅程，暂无大单协作笔记"


@dataclass(frozen=True)
class _ResolvedNoteContext:
    entity_type: CollaborationNoteEntityType
    entity_public_id: str
    scope_type: CollaborationNoteScopeTypeLiteral
    scope_id: int | None
    customer: Customer
    opportunity: Opportunity | None
    primary_opportunity: Opportunity | None
    journey: CustomerDealJourney | None
    contract: Contract | None
    available: bool
    unavailable_reason: str | None


def _strip_markdown_line(line: str) -> str:
    cleaned = _MD_LINE_PREFIX_RE.sub("", line).strip()
    cleaned = _MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = _MD_INLINE_BOLD_RE.sub(r"\1", cleaned)
    cleaned = _MD_INLINE_CODE_RE.sub(r"\1", cleaned)
    return " ".join(cleaned.split())


def _build_note_excerpt(content: str, max_chars: int = _EXCERPT_MAX_CHARS) -> str:
    if not content:
        return ""
    parts: list[str] = []
    for raw_line in content.splitlines():
        line = _strip_markdown_line(raw_line)
        if not line:
            continue
        parts.append(line)
        if sum(len(part) for part in parts) >= max_chars:
            break
    joined = " · ".join(parts)
    if len(joined) <= max_chars:
        return joined
    return f"{joined[: max_chars - 1].rstrip()}…"


def _derive_fallback_title(content: str, scope_type: CollaborationNoteScopeTypeLiteral) -> str:
    for raw_line in content.splitlines():
        line = _strip_markdown_line(raw_line)
        if line:
            if len(line) <= _AUTO_TITLE_MAX_CHARS:
                return line
            return f"{line[: _AUTO_TITLE_MAX_CHARS - 1].rstrip()}…"
    return "客户长期笔记" if scope_type == CollaborationNoteScopeType.CUSTOMER else "大单协作笔记"


class CollaborationNoteService:
    """Core service backing /api/v1/collaboration-notes endpoints."""

    # ------------------------------------------------------------------
    # Entity resolution & permission checks
    # ------------------------------------------------------------------

    def _find_customer(self, db: Session, team_id: int, ident: str) -> Customer | None:
        if ident.isdigit():
            row = (
                db.query(Customer)
                .filter(Customer.team_id == team_id, Customer.id == int(ident))
                .first()
            )
            if row is not None:
                return row
        return (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.public_id == ident)
            .first()
        )

    def _require_customer_by_id(self, db: Session, team_id: int, customer_id: int) -> Customer:
        customer = (
            db.query(Customer)
            .filter(Customer.team_id == team_id, Customer.id == customer_id)
            .first()
        )
        if customer is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="所属客户不存在")
        return customer

    def _find_opportunity(self, db: Session, team_id: int, ident: str) -> Opportunity | None:
        if ident.isdigit():
            row = (
                db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.id == int(ident))
                .first()
            )
            if row is not None:
                return row
        return (
            db.query(Opportunity)
            .filter(Opportunity.team_id == team_id, Opportunity.public_id == ident)
            .first()
        )

    def _find_journey(self, db: Session, team_id: int, ident: str) -> CustomerDealJourney | None:
        if ident.isdigit():
            row = (
                db.query(CustomerDealJourney)
                .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id == int(ident))
                .first()
            )
            if row is not None:
                return row
        return (
            db.query(CustomerDealJourney)
            .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.public_id == ident)
            .first()
        )

    def _find_journey_by_id(self, db: Session, team_id: int, journey_id: int) -> CustomerDealJourney | None:
        return (
            db.query(CustomerDealJourney)
            .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id == journey_id)
            .first()
        )

    def _find_contract(self, db: Session, team_id: int, ident: str) -> Contract | None:
        if not ident.isdigit():
            return None
        return (
            db.query(Contract)
            .filter(
                Contract.team_id == team_id,
                Contract.id == int(ident),
                Contract.deleted_at.is_(None),
            )
            .first()
        )

    def _resolve_primary_opportunity(
        self,
        db: Session,
        team_id: int,
        journey: CustomerDealJourney | None,
    ) -> Opportunity | None:
        if journey is None or journey.primary_opportunity_id is None:
            return None
        return (
            db.query(Opportunity)
            .filter(
                Opportunity.team_id == team_id,
                Opportunity.id == journey.primary_opportunity_id,
            )
            .first()
        )

    def _resolve_context(
        self,
        db: Session,
        team_id: int,
        entity_type: CollaborationNoteEntityType,
        entity_id: str,
    ) -> _ResolvedNoteContext:
        if entity_type not in _SUPPORTED_ENTITY_TYPES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的单据类型")

        ident = str(entity_id).strip()
        if not ident:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少单据标识")

        if entity_type == "CUSTOMER":
            customer = self._find_customer(db, team_id, ident)
            if customer is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户不存在")
            return _ResolvedNoteContext(
                entity_type="CUSTOMER",
                entity_public_id=str(customer.public_id),
                scope_type="CUSTOMER",
                scope_id=int(customer.id),
                customer=customer,
                opportunity=None,
                primary_opportunity=None,
                journey=None,
                contract=None,
                available=True,
                unavailable_reason=None,
            )

        if entity_type == "DEAL_JOURNEY":
            journey = self._find_journey(db, team_id, ident)
            if journey is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="业务旅程不存在")
            customer = self._require_customer_by_id(db, team_id, int(journey.customer_id))
            primary_opp = self._resolve_primary_opportunity(db, team_id, journey)
            return _ResolvedNoteContext(
                entity_type="DEAL_JOURNEY",
                entity_public_id=str(journey.public_id),
                scope_type="DEAL_JOURNEY",
                scope_id=int(journey.id),
                customer=customer,
                opportunity=primary_opp,
                primary_opportunity=primary_opp,
                journey=journey,
                contract=None,
                available=True,
                unavailable_reason=None,
            )

        if entity_type == "OPPORTUNITY":
            opp = self._find_opportunity(db, team_id, ident)
            if opp is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="商机不存在")
            customer = self._require_customer_by_id(db, team_id, int(opp.customer_id))
            journey = (
                self._find_journey_by_id(db, team_id, int(opp.deal_journey_id))
                if opp.deal_journey_id is not None
                else None
            )
            if journey is None:
                journey = (
                    db.query(CustomerDealJourney)
                    .filter(
                        CustomerDealJourney.team_id == team_id,
                        CustomerDealJourney.primary_opportunity_id == opp.id,
                    )
                    .first()
                )
            primary_opp = self._resolve_primary_opportunity(db, team_id, journey) or opp
            available = journey is not None
            return _ResolvedNoteContext(
                entity_type="OPPORTUNITY",
                entity_public_id=str(opp.public_id),
                scope_type="DEAL_JOURNEY",
                scope_id=int(journey.id) if journey is not None else None,
                customer=customer,
                opportunity=opp,
                primary_opportunity=primary_opp,
                journey=journey,
                contract=None,
                available=available,
                unavailable_reason=None if available else _ORPHAN_OPPORTUNITY_REASON,
            )

        # CONTRACT
        contract = self._find_contract(db, team_id, ident)
        if contract is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="合同不存在")
        customer = self._require_customer_by_id(db, team_id, int(contract.customer_id))
        opp = (
            db.query(Opportunity)
            .filter(Opportunity.team_id == team_id, Opportunity.id == contract.opportunity_id)
            .first()
        )
        journey_id = int(contract.deal_journey_id) if contract.deal_journey_id is not None else None
        if journey_id is None and opp is not None and opp.deal_journey_id is not None:
            journey_id = int(opp.deal_journey_id)
        journey = self._find_journey_by_id(db, team_id, journey_id) if journey_id is not None else None
        if journey is None and opp is not None:
            journey = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.primary_opportunity_id == opp.id,
                )
                .first()
            )
        primary_opp = self._resolve_primary_opportunity(db, team_id, journey) or opp
        available = journey is not None
        return _ResolvedNoteContext(
            entity_type="CONTRACT",
            entity_public_id=str(contract.id),
            scope_type="DEAL_JOURNEY",
            scope_id=int(journey.id) if journey is not None else None,
            customer=customer,
            opportunity=opp,
            primary_opportunity=primary_opp,
            journey=journey,
            contract=contract,
            available=available,
            unavailable_reason=None if available else _ORPHAN_CONTRACT_REASON,
        )

    def _user_permission_codes(self, db: Session, user_id: int, team_id: int) -> frozenset[str]:
        return frozenset(p.code for p in permission_crud.get_user_permissions(db, user_id, team_id))

    def _active_customer_members_map(
        self,
        db: Session,
        team_id: int,
        customer_id: int,
    ) -> dict[int, CustomerMember]:
        rows = customer_member_crud.get_by_customer(db, team_id, customer_id)
        result: dict[int, CustomerMember] = {}
        for member in rows:
            if member.access_level in ACCESS_LEVEL_RANK and str(member.user_id).isdigit():
                result[int(member.user_id)] = member
        return result

    @staticmethod
    def _can_view_journey(
        *,
        customer: Customer,
        primary_opportunity: Opportunity | None,
        user_id: int,
        permission_codes: frozenset[str],
        active_collaborator_ids: set[int],
    ) -> bool:
        uid_str = str(user_id)
        if bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS) or user_id in active_collaborator_ids:
            return True
        if "customer:view:own" in permission_codes and customer.owner_id == uid_str:
            return True
        return (
            "opportunity:view:own" in permission_codes
            and primary_opportunity is not None
            and primary_opportunity.owner_id == uid_str
        )

    @classmethod
    def _can_view_context(
        cls,
        ctx: _ResolvedNoteContext,
        user_id: int,
        permission_codes: frozenset[str],
        active_collaborator_ids: set[int],
    ) -> bool:
        uid_str = str(user_id)
        is_collab = user_id in active_collaborator_ids

        if ctx.entity_type == "CUSTOMER":
            if "customer:view:all" in permission_codes or is_collab:
                return True
            return "customer:view:own" in permission_codes and ctx.customer.owner_id == uid_str

        if ctx.entity_type == "OPPORTUNITY":
            if "opportunity:view:all" in permission_codes or is_collab:
                return True
            return (
                "opportunity:view:own" in permission_codes
                and ctx.opportunity is not None
                and ctx.opportunity.owner_id == uid_str
            )

        if ctx.entity_type == "DEAL_JOURNEY":
            return cls._can_view_journey(
                customer=ctx.customer,
                primary_opportunity=ctx.primary_opportunity,
                user_id=user_id,
                permission_codes=permission_codes,
                active_collaborator_ids=active_collaborator_ids,
            )

        # CONTRACT
        if "contract:view:all" in permission_codes or is_collab:
            return True
        return (
            "contract:view:own" in permission_codes
            and ctx.contract is not None
            and ctx.contract.owner_id == uid_str
        )

    @staticmethod
    def _evaluate_edit_right(
        ctx: _ResolvedNoteContext,
        user_id: int,
        permission_codes: frozenset[str],
        members_map: dict[int, CustomerMember],
    ) -> tuple[bool, str | None]:
        """Strict Q4=A edit policy: entity edit right or EDIT/FOLLOW_UP collaborator; CONTRACT is read-only."""
        if ctx.entity_type == "CONTRACT":
            return False, _CONTRACT_READONLY_REASON
        if not ctx.available:
            return False, ctx.unavailable_reason

        uid_str = str(user_id)
        member = members_map.get(user_id)
        has_collab_write = member is not None and member.access_level in _WRITABLE_MEMBER_LEVELS
        has_customer_edit = (
            "customer:profile_edit:all" in permission_codes
            or ("customer:profile_edit:own" in permission_codes and ctx.customer.owner_id == uid_str)
        )

        if ctx.entity_type == "CUSTOMER":
            if has_collab_write or has_customer_edit:
                return True, None
            if member is not None and member.access_level == "VIEW":
                return False, "当前为仅查看协作成员，仅可阅读不可保存"
            return False, "当前账号无该客户编辑权，仅可只读查看"

        if ctx.entity_type == "OPPORTUNITY":
            has_opp_edit = (
                "opportunity:edit:all" in permission_codes
                or (
                    "opportunity:edit:own" in permission_codes
                    and ctx.opportunity is not None
                    and ctx.opportunity.owner_id == uid_str
                )
            )
            if has_collab_write or has_opp_edit or has_customer_edit:
                return True, None
            if member is not None and member.access_level == "VIEW":
                return False, "当前为仅查看协作成员，仅可阅读不可保存"
            return False, "当前账号无该商机编辑权，仅可只读查看"

        # DEAL_JOURNEY
        has_primary_opp_edit = (
            "opportunity:edit:all" in permission_codes
            or (
                "opportunity:edit:own" in permission_codes
                and ctx.primary_opportunity is not None
                and ctx.primary_opportunity.owner_id == uid_str
            )
        )
        if has_collab_write or has_primary_opp_edit or has_customer_edit:
            return True, None
        if member is not None and member.access_level == "VIEW":
            return False, "当前为仅查看协作成员，仅可阅读不可保存"
        return False, "当前账号无该业务旅程编辑权，仅可只读查看"

    def _assert_can_view(
        self,
        db: Session,
        team_id: int,
        ctx: _ResolvedNoteContext,
        user_id: int,
        permission_codes: frozenset[str],
    ) -> dict[int, CustomerMember]:
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        if not self._can_view_context(ctx, user_id, permission_codes, set(members_map)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有查看该单据协作笔记的权限",
            )
        return members_map

    # ------------------------------------------------------------------
    # Presentation helpers
    # ------------------------------------------------------------------

    def _load_users_and_roles(
        self,
        db: Session,
        team_id: int,
        user_ids: set[int],
    ) -> tuple[dict[int, User], dict[int, list[str]]]:
        if not user_ids:
            return {}, {}
        users = db.query(User).filter(User.id.in_(sorted(user_ids))).all()
        users_by_id = {int(u.id): u for u in users}
        role_rows = (
            db.query(UserRole.user_id, Role.name)
            .join(Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id))
            .filter(UserRole.team_id == team_id, UserRole.user_id.in_(sorted(user_ids)))
            .all()
        )
        role_names_by_user: dict[int, list[str]] = {}
        for uid, role_name in role_rows:
            role_names_by_user.setdefault(int(uid), []).append(str(role_name))
        return users_by_id, role_names_by_user

    @staticmethod
    def _build_user_summary(
        user_id: int | None,
        *,
        users_by_id: dict[int, User],
        role_names_by_user: dict[int, list[str]],
        customer_owner_id: str | None,
        members_map: dict[int, CustomerMember],
    ) -> CollaborationNoteUserSummary | None:
        if user_id is None:
            return None
        user = users_by_id.get(user_id)
        if user is None:
            return None
        role_label = ""
        if customer_owner_id and str(user_id) == customer_owner_id:
            role_label = "负责人"
        elif user_id in members_map:
            member = members_map[user_id]
            role_label = _MEMBER_ROLE_LABELS.get(member.member_role, "")
        if not role_label:
            roles = role_names_by_user.get(user_id, [])
            role_label = roles[0] if roles else ""
        return CollaborationNoteUserSummary(
            id=int(user.id),
            name=str(user.name),
            avatar_url=user.avatar_url,
            role_label=role_label,
        )

    @staticmethod
    def _scope_labels(ctx: _ResolvedNoteContext) -> tuple[str, str, str]:
        if ctx.scope_type == CollaborationNoteScopeType.CUSTOMER:
            return "客户长期笔记", "跨交易通用", "跨交易通用"
        if ctx.entity_type == "CONTRACT":
            return "大单协作笔记", "来自所属旅程 · 只读", "来自所属旅程 · 只读"
        if ctx.entity_type == "DEAL_JOURNEY":
            if ctx.primary_opportunity is not None and ctx.primary_opportunity.opportunity_number:
                shared = f"与主商机 {ctx.primary_opportunity.opportunity_number} 共用"
            else:
                shared = "旅程与商机共用"
            return "大单协作笔记", "旅程与商机共用", shared
        # OPPORTUNITY
        if ctx.journey is not None and ctx.journey.name:
            shared = f"与旅程「{ctx.journey.name}」共用"
        else:
            shared = "旅程与商机共用"
        return "大单协作笔记", "旅程与商机共用", shared

    def _load_recent_formal_activities(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        deal_journey_id: int | None,
        limit: int = _RECENT_ACTIVITIES_LIMIT,
    ) -> list[RecentFormalActivityItem]:
        """Q5=A + T2: up to 5 recent formal customer activities (current journey first, then customer fallback)."""
        collected: list[tuple[CustomerActivity, str, str]] = []
        seen_ids: set[int] = set()

        if deal_journey_id is not None:
            journey_rows = (
                db.query(CustomerActivity)
                .filter(
                    CustomerActivity.team_id == team_id,
                    CustomerActivity.customer_id == customer_id,
                    CustomerActivity.deal_journey_id == deal_journey_id,
                )
                .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
                .limit(limit)
                .all()
            )
            for row in journey_rows:
                row_id = int(row.id)
                seen_ids.add(row_id)
                collected.append((row, "journey", "本旅程"))

        remaining = limit - len(collected)
        if remaining > 0:
            fallback_query = db.query(CustomerActivity).filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.customer_id == customer_id,
            )
            if seen_ids:
                fallback_query = fallback_query.filter(~CustomerActivity.id.in_(sorted(seen_ids)))
            fallback_rows = (
                fallback_query.order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
                .limit(remaining)
                .all()
            )
            for row in fallback_rows:
                collected.append((row, "customer", "客户其他跟进"))

        if not collected:
            return []

        owner_ids = {int(row.owner_id) for row, _, _ in collected if str(row.owner_id).isdigit()}
        owner_names: dict[str, str] = {}
        if owner_ids:
            for user in db.query(User).filter(User.id.in_(sorted(owner_ids))).all():
                owner_names[str(user.id)] = str(user.name)

        items: list[RecentFormalActivityItem] = []
        for row, scope, scope_label in collected:
            activity_kind_val = str(row.activity_kind)
            kind_meta = get_activity_kind_meta(activity_kind_val)
            kind_label = kind_meta.get("label", activity_kind_val)
            brief_val = cast("str | None", row.brief_summary)
            summary_val = cast("str | None", row.summary)
            source_val = cast("str | None", row.source_content)
            summary_text = display_summary(brief_val, summary_val, source_val)
            raw_full = (source_val or "").strip() or (summary_val or "").strip()
            full_text = strip_internal_action_ids(raw_full)
            raw_title = cast("str | None", row.title)
            title_text = (raw_title or "").strip() or kind_label
            items.append(
                RecentFormalActivityItem(
                    id=int(row.id),
                    activity_kind=activity_kind_val,
                    activity_kind_label=kind_label,
                    title=title_text,
                    summary=summary_text or _build_note_excerpt(full_text, 90),
                    full_content=full_text,
                    effectiveness_score=(
                        int(row.effectiveness_score) if row.effectiveness_score is not None else None
                    ),
                    occurred_at=cast("datetime", row.occurred_at),
                    owner_name=owner_names.get(str(row.owner_id)),
                    scope="journey" if scope == "journey" else "customer",
                    scope_label=scope_label,
                )
            )
        return items

    def _build_note_response(
        self,
        db: Session,
        *,
        team_id: int,
        ctx: _ResolvedNoteContext,
        note: CollaborationNote | None,
        can_edit: bool,
        readonly_reason: str | None,
        members_map: dict[int, CustomerMember],
        recent_activities: list[RecentFormalActivityItem] | None = None,
    ) -> CollaborationNoteResponse:
        scope_label, scope_badge, shared_scope_label = self._scope_labels(ctx)
        user_ids: set[int] = set()
        if note is not None:
            user_ids.add(int(note.created_by_id))
            user_ids.add(int(note.updated_by_id))
        users_by_id, role_names_by_user = self._load_users_and_roles(db, team_id, user_ids)

        return CollaborationNoteResponse(
            available=ctx.available,
            unavailable_reason=ctx.unavailable_reason,
            exists=note is not None,
            public_id=str(note.public_id) if note is not None else None,
            scope_type=ctx.scope_type,
            scope_label=scope_label,
            scope_badge=scope_badge,
            shared_scope_label=shared_scope_label,
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_public_id,
            customer_public_id=str(ctx.customer.public_id),
            customer_name=str(ctx.customer.account_name),
            deal_journey_public_id=str(ctx.journey.public_id) if ctx.journey is not None else None,
            deal_journey_name=str(ctx.journey.name) if ctx.journey is not None else None,
            primary_opportunity_number=(
                str(ctx.primary_opportunity.opportunity_number)
                if ctx.primary_opportunity is not None and ctx.primary_opportunity.opportunity_number
                else None
            ),
            title=str(note.title) if note is not None else "",
            content=str(note.content) if note is not None else "",
            excerpt=_build_note_excerpt(str(note.content)) if note is not None else "",
            version=int(note.version) if note is not None else 0,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            created_by=(
                self._build_user_summary(
                    int(note.created_by_id),
                    users_by_id=users_by_id,
                    role_names_by_user=role_names_by_user,
                    customer_owner_id=ctx.customer.owner_id,
                    members_map=members_map,
                )
                if note is not None
                else None
            ),
            updated_by=(
                self._build_user_summary(
                    int(note.updated_by_id),
                    users_by_id=users_by_id,
                    role_names_by_user=role_names_by_user,
                    customer_owner_id=ctx.customer.owner_id,
                    members_map=members_map,
                )
                if note is not None
                else None
            ),
            created_time=note.created_time if note is not None else None,
            updated_time=note.updated_time if note is not None else None,
            recent_activities=recent_activities if recent_activities is not None else [],
        )

    def _build_conflict_exception(
        self,
        db: Session,
        *,
        team_id: int,
        ctx: _ResolvedNoteContext,
        latest_note_row: CollaborationNote | None,
        can_edit: bool,
        readonly_reason: str | None,
        members_map: dict[int, CustomerMember],
    ) -> HTTPException:
        latest_response = self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=latest_note_row,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
        )
        if latest_response.exists and latest_response.updated_by is not None:
            actor = latest_response.updated_by.name
            message = (
                f"检测到{actor}刚保存了 v{latest_response.version}，"
                "直接保存可能覆盖他的修改；请先对比合并后再保存。"
            )
        elif latest_response.exists:
            message = (
                f"检测到同事刚保存了 v{latest_response.version}，"
                "直接保存可能覆盖对方修改；请先对比合并后再保存。"
            )
        else:
            message = "笔记状态已变化，请刷新后再保存。"

        detail_payload = CollaborationNoteConflictDetail(
            code="NOTE_VERSION_CONFLICT",
            message=message,
            latest_note=latest_response,
        ).model_dump(mode="json")
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail_payload)

    # ------------------------------------------------------------------
    # Public operations
    # ------------------------------------------------------------------

    def get_note(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        entity_type: CollaborationNoteEntityType,
        entity_id: str,
        include_recent_activities: bool = False,
    ) -> CollaborationNoteResponse:
        ctx = self._resolve_context(db, team_id, entity_type, entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        can_edit, readonly_reason = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)

        note: CollaborationNote | None = None
        if ctx.available and ctx.scope_id is not None:
            note = collaboration_note_crud.get_by_scope(
                db,
                team_id=team_id,
                scope_type=ctx.scope_type,
                scope_id=ctx.scope_id,
            )

        recent_activities: list[RecentFormalActivityItem] = []
        if include_recent_activities and ctx.entity_type in {"DEAL_JOURNEY", "OPPORTUNITY"}:
            recent_activities = self._load_recent_formal_activities(
                db,
                team_id=team_id,
                customer_id=int(ctx.customer.id),
                deal_journey_id=int(ctx.journey.id) if ctx.journey is not None else None,
            )

        return self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=note,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
            recent_activities=recent_activities,
        )

    def get_customer_overview(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        customer_public_id: str,
    ) -> CustomerCollaborationOverviewResponse:
        ctx = self._resolve_context(db, team_id, "CUSTOMER", customer_public_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        customer_can_edit, customer_readonly_reason = self._evaluate_edit_right(
            ctx, user_id, permission_codes, members_map
        )

        customer_note_row = collaboration_note_crud.get_by_scope(
            db,
            team_id=team_id,
            scope_type=CollaborationNoteScopeType.CUSTOMER,
            scope_id=int(ctx.customer.id),
        )
        customer_note = self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=customer_note_row,
            can_edit=customer_can_edit,
            readonly_reason=customer_readonly_reason,
            members_map=members_map,
        )

        raw_deal_notes = collaboration_note_crud.list_deal_notes_by_customer(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
        )
        journey_ids = sorted({int(n.deal_journey_id) for n in raw_deal_notes if n.deal_journey_id is not None})
        journeys_by_id: dict[int, CustomerDealJourney] = {}
        primary_opps_by_id: dict[int, Opportunity] = {}
        if journey_ids:
            journeys = (
                db.query(CustomerDealJourney)
                .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(journey_ids))
                .all()
            )
            journeys_by_id = {int(j.id): j for j in journeys}
            opp_ids = sorted({int(j.primary_opportunity_id) for j in journeys if j.primary_opportunity_id is not None})
            if opp_ids:
                opps = (
                    db.query(Opportunity)
                    .filter(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
                    .all()
                )
                primary_opps_by_id = {int(o.id): o for o in opps}

        active_collab_ids = set(members_map)
        visible_deal_notes: list[tuple[CollaborationNote, CustomerDealJourney, Opportunity | None]] = []
        for note_row in raw_deal_notes:
            if note_row.deal_journey_id is None:
                continue
            journey = journeys_by_id.get(int(note_row.deal_journey_id))
            if journey is None:
                continue
            primary_opp = (
                primary_opps_by_id.get(int(journey.primary_opportunity_id))
                if journey.primary_opportunity_id is not None
                else None
            )
            if not self._can_view_journey(
                customer=ctx.customer,
                primary_opportunity=primary_opp,
                user_id=user_id,
                permission_codes=permission_codes,
                active_collaborator_ids=active_collab_ids,
            ):
                continue
            visible_deal_notes.append((note_row, journey, primary_opp))

        visible_journey_ids = sorted({int(j.id) for _, j, _ in visible_deal_notes})
        contract_summaries, payment_summaries, invoice_summaries = self._batch_stage_summaries(
            db, team_id, visible_journey_ids
        )
        author_ids = {int(note_row.updated_by_id) for note_row, _, _ in visible_deal_notes}
        users_by_id, role_names_by_user = self._load_users_and_roles(db, team_id, author_ids)

        deal_note_items: list[CustomerDealNoteSummaryItem] = []
        for note_row, journey, primary_opp in visible_deal_notes:
            jid = int(journey.id)
            stage_key = infer_board_stage(
                journey,
                primary_opp,
                contract_summaries.get(jid, BusinessJourneyContractSummary(count=0, signed_count=0, amount=0)),
                payment_summaries.get(
                    jid,
                    BusinessJourneyPaymentSummary(
                        plan_count=0, record_count=0, planned_amount=0, paid_amount=0, remaining_amount=0
                    ),
                ),
                invoice_summaries.get(
                    jid,
                    BusinessJourneyInvoiceSummary(
                        application_count=0, issued_count=0, applied_amount=0, issued_amount=0
                    ),
                ),
            )
            journey_ctx = _ResolvedNoteContext(
                entity_type="DEAL_JOURNEY",
                entity_public_id=str(journey.public_id),
                scope_type="DEAL_JOURNEY",
                scope_id=jid,
                customer=ctx.customer,
                opportunity=primary_opp,
                primary_opportunity=primary_opp,
                journey=journey,
                contract=None,
                available=True,
                unavailable_reason=None,
            )
            deal_can_edit, _ = self._evaluate_edit_right(journey_ctx, user_id, permission_codes, members_map)
            deal_note_items.append(
                CustomerDealNoteSummaryItem(
                    public_id=str(note_row.public_id),
                    deal_journey_public_id=str(journey.public_id),
                    deal_journey_name=str(journey.name),
                    journey_stage_key=stage_key,
                    journey_stage_label=BOARD_STAGE_LABELS.get(stage_key, "推进中"),
                    journey_status=str(journey.status),
                    primary_opportunity_number=(
                        str(primary_opp.opportunity_number)
                        if primary_opp is not None and primary_opp.opportunity_number
                        else None
                    ),
                    title=str(note_row.title) or "大单协作笔记",
                    excerpt=_build_note_excerpt(str(note_row.content)),
                    version=int(note_row.version),
                    can_edit=deal_can_edit,
                    updated_by=self._build_user_summary(
                        int(note_row.updated_by_id),
                        users_by_id=users_by_id,
                        role_names_by_user=role_names_by_user,
                        customer_owner_id=ctx.customer.owner_id,
                        members_map=members_map,
                    ),
                    updated_time=note_row.updated_time,
                )
            )

        existing_note_count = (1 if customer_note.exists else 0) + len(deal_note_items)
        return CustomerCollaborationOverviewResponse(
            customer_public_id=str(ctx.customer.public_id),
            customer_name=str(ctx.customer.account_name),
            customer_note=customer_note,
            deal_notes=deal_note_items,
            existing_note_count=existing_note_count,
        )

    def _batch_stage_summaries(
        self,
        db: Session,
        team_id: int,
        journey_ids: list[int],
    ) -> tuple[
        dict[int, BusinessJourneyContractSummary],
        dict[int, BusinessJourneyPaymentSummary],
        dict[int, BusinessJourneyInvoiceSummary],
    ]:
        if not journey_ids:
            return {}, {}, {}
        metrics_map = load_journey_metrics(db, team_id, journey_ids)
        contract_map = {jid: metrics.contract_summary for jid, metrics in metrics_map.items()}
        payment_map = {jid: metrics.payment_summary for jid, metrics in metrics_map.items()}
        invoice_map = load_invoice_summaries(db, team_id, journey_ids)
        return contract_map, payment_map, invoice_map

    def _reload_conflict_exception(
        self,
        db: Session,
        *,
        team_id: int,
        payload: CollaborationNoteSaveRequest,
        can_edit: bool,
        readonly_reason: str | None,
    ) -> HTTPException:
        # Roll back the outer transaction so MySQL 8 InnoDB REPEATABLE READ opens a fresh
        # MVCC read view and observes the concurrent writer's committed version.
        db.rollback()
        fresh_ctx = self._resolve_context(db, team_id, payload.entity_type, payload.entity_id)
        fresh_members = self._active_customer_members_map(db, team_id, int(fresh_ctx.customer.id))
        latest = (
            collaboration_note_crud.get_by_scope(
                db,
                team_id=team_id,
                scope_type=fresh_ctx.scope_type,
                scope_id=fresh_ctx.scope_id,
            )
            if fresh_ctx.scope_id is not None
            else None
        )
        return self._build_conflict_exception(
            db,
            team_id=team_id,
            ctx=fresh_ctx,
            latest_note_row=latest,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=fresh_members,
        )

    def save_note(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        payload: CollaborationNoteSaveRequest,
    ) -> CollaborationNoteResponse:
        # Hard backend guardrail: Contract drawer is strictly read-only.
        if payload.entity_type == "CONTRACT":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_CONTRACT_WRITE_DENIED,
            )

        ctx = self._resolve_context(db, team_id, payload.entity_type, payload.entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)

        if not ctx.available or ctx.scope_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=ctx.unavailable_reason or _ORPHAN_OPPORTUNITY_REASON,
            )

        can_edit, readonly_reason = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)
        if not can_edit:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=readonly_reason or "没有编辑该协作笔记的权限",
            )

        cleaned_content = payload.content.strip()
        cleaned_title = payload.title.strip()
        if not cleaned_title and not cleaned_content:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="笔记标题和正文不能同时为空",
            )
        final_title = cleaned_title or _derive_fallback_title(cleaned_content, ctx.scope_type)
        final_content = payload.content.rstrip()
        now = business_now()

        existing = collaboration_note_crud.get_by_scope(
            db,
            team_id=team_id,
            scope_type=ctx.scope_type,
            scope_id=ctx.scope_id,
        )

        if payload.expected_version == 0:
            if existing is not None:
                raise self._build_conflict_exception(
                    db,
                    team_id=team_id,
                    ctx=ctx,
                    latest_note_row=existing,
                    can_edit=can_edit,
                    readonly_reason=readonly_reason,
                    members_map=members_map,
                )
            try:
                with db.begin_nested():
                    saved = collaboration_note_crud.create(
                        db,
                        team_id=team_id,
                        scope_type=ctx.scope_type,
                        scope_id=ctx.scope_id,
                        customer_id=int(ctx.customer.id),
                        deal_journey_id=int(ctx.journey.id) if ctx.journey is not None else None,
                        title=final_title,
                        content=final_content,
                        user_id=user_id,
                        now=now,
                    )
            except IntegrityError:
                raise self._reload_conflict_exception(
                    db,
                    team_id=team_id,
                    payload=payload,
                    can_edit=can_edit,
                    readonly_reason=readonly_reason,
                ) from None
            db.commit()
            return self._build_note_response(
                db,
                team_id=team_id,
                ctx=ctx,
                note=saved,
                can_edit=can_edit,
                readonly_reason=readonly_reason,
                members_map=members_map,
            )

        # expected_version >= 1
        if existing is None:
            raise self._build_conflict_exception(
                db,
                team_id=team_id,
                ctx=ctx,
                latest_note_row=None,
                can_edit=can_edit,
                readonly_reason=readonly_reason,
                members_map=members_map,
            )

        updated = collaboration_note_crud.update_if_version_matches(
            db,
            note_id=int(existing.id),
            team_id=team_id,
            expected_version=payload.expected_version,
            title=final_title,
            content=final_content,
            user_id=user_id,
            now=now,
        )
        if not updated:
            raise self._reload_conflict_exception(
                db,
                team_id=team_id,
                payload=payload,
                can_edit=can_edit,
                readonly_reason=readonly_reason,
            )

        db.commit()
        db.expire_all()
        saved_row = cast(
            "CollaborationNote",
            collaboration_note_crud.get_by_scope(
                db,
                team_id=team_id,
                scope_type=ctx.scope_type,
                scope_id=ctx.scope_id,
            ),
        )
        return self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=saved_row,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
        )


collaboration_note_service = CollaborationNoteService()
