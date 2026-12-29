# ruff: noqa: RUF001 -- Chinese user-facing messages, labels, and docstrings.
"""Domain service for CRM-329 unified AI customer long-term notes and version history.

Enforces:
- Multi-tenant team_id isolation (404 across teams / cross-customer version IDs)
- Single-note convergence: CUSTOMER, DEAL_JOURNEY, OPPORTUNITY, CONTRACT all map to the owning customer's
  sole `scope_type='CUSTOMER'` note (`客户长期笔记`).
- Q1=1A permission boundary: viewing the requested entity grants read-only view of the customer's note;
  edit / manual refine / restore require customer write rights (customer owner with `customer:profile_edit:own`,
  `customer:profile_edit:all`, or active `CustomerMember` with `EDIT`/`FOLLOW_UP`). Pure primary-opportunity
  owners stay read-only; CONTRACT is always read-only.
- Atomic optimistic locking (`expected_version`) with structured 409 `NOTE_VERSION_CONFLICT` + `latest_note`.
- Automatic immutable snapshots in `crm_collaboration_note_versions` on every manual save, AI refine, or restore.
- Zero side effects on `crm_customer_activities`, customer touch dates, contracts, approvals, or Feishu jobs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError

from app.crud.collaboration_note import (
    collaboration_note_crud,
    collaboration_note_refine_job_crud,
)
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.crud.permission import permission_crud
from app.models.collaboration_note import (
    CollaborationNote,
    CollaborationNoteRefineStatus,
    CollaborationNoteScopeType,
    CollaborationNoteSourceType,
    CollaborationNoteVersion,
)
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
    CollaborationNoteContextSummary,
    CollaborationNoteEntityType,
    CollaborationNoteRefineRequest,
    CollaborationNoteRefineStatusLiteral,
    CollaborationNoteResponse,
    CollaborationNoteRestoreRequest,
    CollaborationNoteSaveRequest,
    CollaborationNoteScopeTypeLiteral,
    CollaborationNoteSourceTypeLiteral,
    CollaborationNoteUserSummary,
    CollaborationNoteVersionDetailResponse,
    CollaborationNoteVersionListResponse,
    CollaborationNoteVersionSummary,
    CustomerCollaborationOverviewResponse,
    RecentFormalActivityItem,
)
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS
from app.services.collaboration_note_ai_context import collaboration_note_ai_context_service
from app.services.collaboration_note_refine_job_service import (
    collaboration_note_refine_job_service,
)
from app.services.customer_activity_brief_summary import display_summary
from app.services.customer_activity_kinds import get_activity_kind_meta
from app.services.customer_activity_meeting_markdown import strip_internal_action_ids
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

_CONTRACT_READONLY_REASON = "合同详情仅支持只读查看所属客户的「客户长期笔记」"
_CONTRACT_WRITE_DENIED = "合同详情仅支持只读查看所属客户的「客户长期笔记」，请前往所属客户或业务旅程编辑"
_EMPTY_REFINE_CONTEXT_DETAIL = "当前客户暂无跟进记录、业务旅程或历史笔记可供提炼，请先记录跟进或手动编写"


@dataclass(frozen=True)
class _ResolvedNoteContext:
    entity_type: CollaborationNoteEntityType
    entity_public_id: str
    scope_type: CollaborationNoteScopeTypeLiteral
    scope_id: int
    customer: Customer
    opportunity: Opportunity | None
    primary_opportunity: Opportunity | None
    journey: CustomerDealJourney | None
    contract: Contract | None
    available: bool = True
    unavailable_reason: str | None = None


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


def _derive_fallback_title(content: str, customer_name: str = "") -> str:
    for raw_line in content.splitlines():
        line = _strip_markdown_line(raw_line)
        if line:
            if len(line) <= _AUTO_TITLE_MAX_CHARS:
                return line
            return f"{line[: _AUTO_TITLE_MAX_CHARS - 1].rstrip()}…"
    if customer_name:
        return f"{customer_name} · 客户全貌与协作纪要"[:_AUTO_TITLE_MAX_CHARS]
    return "客户长期笔记"


def _parse_context_summary(raw_json: str | None) -> CollaborationNoteContextSummary | None:
    if not raw_json:
        return None
    try:
        data = json.loads(raw_json)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    legacy_ids = data.get("absorbed_legacy_deal_note_ids")
    legacy_count = (
        len(legacy_ids)
        if isinstance(legacy_ids, list)
        else int(data.get("absorbed_legacy_deal_note_count") or 0)
    )
    manual_ver = data.get("absorbed_manual_version")
    return CollaborationNoteContextSummary(
        activity_count=max(0, int(data.get("activity_count") or 0)),
        journey_count=max(0, int(data.get("journey_count") or 0)),
        discussion_count=max(0, int(data.get("discussion_count") or 0)),
        absorbed_legacy_deal_note_count=max(0, legacy_count),
        absorbed_manual_version=int(manual_ver) if isinstance(manual_ver, int) and manual_ver >= 1 else None,
    )


def _format_version_source_label(
    source_type: str,
    *,
    actor: CollaborationNoteUserSummary | None,
    restored_from_version: int | None,
) -> str:
    if source_type == CollaborationNoteSourceType.AI_AUTO:
        return "AI 自动提炼"
    if source_type == CollaborationNoteSourceType.AI_MANUAL:
        return "AI 重新提炼"
    if source_type == CollaborationNoteSourceType.RESTORE:
        if restored_from_version is not None:
            return f"恢复自 v{restored_from_version}"
        return "版本恢复"
    if actor is not None and actor.name:
        return f"{actor.name}微调"
    return "人工微调"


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
        """Converge all entity types onto the owning customer's unique CUSTOMER long-term note."""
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
                scope_type="CUSTOMER",
                scope_id=int(customer.id),
                customer=customer,
                opportunity=primary_opp,
                primary_opportunity=primary_opp,
                journey=journey,
                contract=None,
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
            return _ResolvedNoteContext(
                entity_type="OPPORTUNITY",
                entity_public_id=str(opp.public_id),
                scope_type="CUSTOMER",
                scope_id=int(customer.id),
                customer=customer,
                opportunity=opp,
                primary_opportunity=primary_opp,
                journey=journey,
                contract=None,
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
        return _ResolvedNoteContext(
            entity_type="CONTRACT",
            entity_public_id=str(contract.id),
            scope_type="CUSTOMER",
            scope_id=int(customer.id),
            customer=customer,
            opportunity=opp,
            primary_opportunity=primary_opp,
            journey=journey,
            contract=contract,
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
        """Q1=1A edit policy: customer write rights only; CONTRACT & pure single-opp owners stay read-only."""
        if ctx.entity_type == "CONTRACT":
            return False, _CONTRACT_READONLY_REASON

        uid_str = str(user_id)
        member = members_map.get(user_id)
        has_collab_write = member is not None and member.access_level in _WRITABLE_MEMBER_LEVELS
        has_customer_edit = (
            "customer:profile_edit:all" in permission_codes
            or ("customer:profile_edit:own" in permission_codes and ctx.customer.owner_id == uid_str)
        )

        if has_collab_write or has_customer_edit:
            return True, None
        if member is not None and member.access_level == "VIEW":
            return False, "当前为仅查看协作成员，仅可阅读不可保存"
        if ctx.entity_type in {"DEAL_JOURNEY", "OPPORTUNITY"}:
            return False, "当前账号仅具该业务旅程/商机查看权，无客户编辑权，客户长期笔记保持只读"
        return False, "当前账号无该客户编辑权，仅可只读查看"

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
                detail="没有查看该单据客户长期笔记的权限",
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
        if ctx.entity_type == "CONTRACT":
            return "客户长期笔记", "来自所属客户 · 只读", "来自所属客户 · 只读"
        if ctx.entity_type in {"DEAL_JOURNEY", "OPPORTUNITY"}:
            return "客户长期笔记", "全客户共用 · AI 提炼", "全客户共用 · 唯一客户长期笔记"
        return "客户长期笔记", "AI 持续提炼", "跨交易通用 · 唯一客户长期笔记"

    def _load_recent_formal_activities(
        self,
        db: Session,
        *,
        team_id: int,
        customer_id: int,
        deal_journey_id: int | None,
        limit: int = _RECENT_ACTIVITIES_LIMIT,
    ) -> list[RecentFormalActivityItem]:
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
            if note.created_by_id is not None:
                user_ids.add(int(note.created_by_id))
            if note.updated_by_id is not None:
                user_ids.add(int(note.updated_by_id))
        users_by_id, role_names_by_user = self._load_users_and_roles(db, team_id, user_ids)

        version_count = (
            collaboration_note_crud.count_versions(db, team_id=team_id, note_id=int(note.id))
            if note is not None
            else 0
        )
        has_refine_context = collaboration_note_ai_context_service.has_refine_context(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        refine_job = collaboration_note_refine_job_crud.get_by_customer(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        refine_status: CollaborationNoteRefineStatusLiteral = "IDLE"
        refine_trigger_reason: str | None = None
        refine_error: str | None = None
        refine_updated_at: datetime | None = None
        if refine_job is not None:
            refine_trigger_reason = refine_job.trigger_reason
            refine_updated_at = refine_job.updated_time
            raw_st = str(refine_job.status)
            if raw_st == CollaborationNoteRefineStatus.PENDING:
                refine_status = "PENDING"
            elif raw_st == CollaborationNoteRefineStatus.RUNNING:
                refine_status = "RUNNING"
            elif raw_st == CollaborationNoteRefineStatus.FAILED:
                refine_status = "FAILED"
                refine_error = refine_job.last_error
            else:
                refine_status = "IDLE"

        last_source_type: CollaborationNoteSourceTypeLiteral | None = None
        if note is not None and note.last_source_type in CollaborationNoteSourceType.ALL:
            last_source_type = cast("CollaborationNoteSourceTypeLiteral", str(note.last_source_type))

        return CollaborationNoteResponse(
            available=True,
            unavailable_reason=None,
            exists=note is not None,
            public_id=str(note.public_id) if note is not None else None,
            scope_type="CUSTOMER",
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
                    int(note.created_by_id) if note.created_by_id is not None else None,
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
                    int(note.updated_by_id) if note.updated_by_id is not None else None,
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
            last_source_type=last_source_type,
            last_trigger_summary=note.last_trigger_summary if note is not None else None,
            context_summary=_parse_context_summary(note.context_stats_json) if note is not None else None,
            version_count=version_count,
            can_refine=can_edit,
            can_restore=can_edit,
            has_refine_context=has_refine_context,
            refine_status=refine_status,
            refine_trigger_reason=refine_trigger_reason,
            refine_error=refine_error,
            refine_updated_at=refine_updated_at,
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
        if latest_response.exists and latest_response.last_source_type in {"AI_AUTO", "AI_MANUAL"}:
            message = (
                f"检测到后台 AI 刚更新了 v{latest_response.version}，"
                "直接保存可能覆盖最新提炼内容；请先对比合并后再保存。"
            )
        elif latest_response.exists and latest_response.updated_by is not None:
            actor = latest_response.updated_by.name
            message = (
                f"检测到{actor}刚保存了 v{latest_response.version}，"
                "直接保存可能覆盖他的修改；请先对比合并后再保存。"
            )
        elif latest_response.exists:
            message = (
                f"检测到笔记刚更新为 v{latest_response.version}，"
                "直接保存可能覆盖最新修改；请先对比合并后再保存。"
            )
        else:
            message = "笔记状态已变化，请刷新后再保存。"

        detail_payload = CollaborationNoteConflictDetail(
            code="NOTE_VERSION_CONFLICT",
            message=message,
            latest_note=latest_response,
        ).model_dump(mode="json")
        return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail_payload)

    def _reload_conflict_exception(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: CollaborationNoteEntityType,
        entity_id: str,
        can_edit: bool,
        readonly_reason: str | None,
    ) -> HTTPException:
        db.rollback()
        fresh_ctx = self._resolve_context(db, team_id, entity_type, entity_id)
        fresh_members = self._active_customer_members_map(db, team_id, int(fresh_ctx.customer.id))
        latest = collaboration_note_crud.get_customer_note(
            db,
            team_id=team_id,
            customer_id=int(fresh_ctx.customer.id),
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

        note = collaboration_note_crud.get_customer_note(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
        )

        recent_activities: list[RecentFormalActivityItem] = []
        if include_recent_activities and ctx.entity_type in {"DEAL_JOURNEY", "OPPORTUNITY", "CUSTOMER"}:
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
        """Converged overview: single customer long-term note, deal_notes always empty."""
        customer_note = self.get_note(
            db,
            team_id=team_id,
            current_user=current_user,
            entity_type="CUSTOMER",
            entity_id=customer_public_id,
            include_recent_activities=False,
        )
        return CustomerCollaborationOverviewResponse(
            customer_public_id=customer_note.customer_public_id,
            customer_name=customer_note.customer_name,
            customer_note=customer_note,
            deal_notes=[],
            existing_note_count=1 if customer_note.exists else 0,
        )

    def save_note(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        payload: CollaborationNoteSaveRequest,
    ) -> CollaborationNoteResponse:
        if payload.entity_type == "CONTRACT":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_CONTRACT_WRITE_DENIED,
            )

        ctx = self._resolve_context(db, team_id, payload.entity_type, payload.entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)

        can_edit, readonly_reason = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)
        if not can_edit:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=readonly_reason or "没有编辑客户长期笔记的权限",
            )

        cleaned_content = payload.content.strip()
        cleaned_title = payload.title.strip()
        if not cleaned_title and not cleaned_content:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="笔记标题和正文不能同时为空",
            )
        final_title = cleaned_title or _derive_fallback_title(cleaned_content, str(ctx.customer.account_name))
        final_content = payload.content.rstrip()
        now = business_now()
        actor_name = str(current_user.name or "同事")
        trigger_summary = f"{actor_name}手动微调"

        existing = collaboration_note_crud.get_customer_note(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
        )
        note: CollaborationNote | None = None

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
                note = collaboration_note_crud.create(
                    db,
                    team_id=team_id,
                    scope_type=CollaborationNoteScopeType.CUSTOMER,
                    scope_id=int(ctx.customer.id),
                    customer_id=int(ctx.customer.id),
                    deal_journey_id=None,
                    title=final_title,
                    content=final_content,
                    user_id=user_id,
                    source_type=CollaborationNoteSourceType.MANUAL,
                    trigger_summary=trigger_summary,
                    now=now,
                )
                collaboration_note_crud.create_version_snapshot(
                    db,
                    team_id=team_id,
                    note_id=int(note.id),
                    customer_id=int(ctx.customer.id),
                    version=1,
                    title=final_title,
                    content=final_content,
                    source_type=CollaborationNoteSourceType.MANUAL,
                    trigger_summary=trigger_summary,
                    change_summary="首次手动创建客户长期笔记",
                    actor_user_id=user_id,
                    now=now,
                )
                db.commit()
                db.refresh(note)
            except IntegrityError as exc:
                raise self._reload_conflict_exception(
                    db,
                    team_id=team_id,
                    entity_type=payload.entity_type,
                    entity_id=payload.entity_id,
                    can_edit=can_edit,
                    readonly_reason=readonly_reason,
                ) from exc
        else:
            if existing is None:
                raise self._reload_conflict_exception(
                    db,
                    team_id=team_id,
                    entity_type=payload.entity_type,
                    entity_id=payload.entity_id,
                    can_edit=can_edit,
                    readonly_reason=readonly_reason,
                )
            updated = collaboration_note_crud.update_if_version_matches(
                db,
                note_id=int(existing.id),
                team_id=team_id,
                expected_version=payload.expected_version,
                title=final_title,
                content=final_content,
                user_id=user_id,
                source_type=CollaborationNoteSourceType.MANUAL,
                trigger_summary=trigger_summary,
                preserve_context_stats=True,
                now=now,
            )
            if not updated:
                raise self._reload_conflict_exception(
                    db,
                    team_id=team_id,
                    entity_type=payload.entity_type,
                    entity_id=payload.entity_id,
                    can_edit=can_edit,
                    readonly_reason=readonly_reason,
                )
            new_version = payload.expected_version + 1
            collaboration_note_crud.create_version_snapshot(
                db,
                team_id=team_id,
                note_id=int(existing.id),
                customer_id=int(ctx.customer.id),
                version=new_version,
                title=final_title,
                content=final_content,
                source_type=CollaborationNoteSourceType.MANUAL,
                trigger_summary=trigger_summary,
                change_summary="人工微调并保存",
                actor_user_id=user_id,
                context_stats_json=existing.context_stats_json,
                now=now,
            )
            db.commit()
            note = collaboration_note_crud.get_customer_note(
                db,
                team_id=team_id,
                customer_id=int(ctx.customer.id),
            )

        return self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=note,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
        )

    def trigger_refine(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        payload: CollaborationNoteRefineRequest,
    ) -> CollaborationNoteResponse:
        """Manually trigger immediate AI refinement or retry (Q2=2A: zero debounce)."""
        if payload.entity_type == "CONTRACT":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_CONTRACT_WRITE_DENIED,
            )
        ctx = self._resolve_context(db, team_id, payload.entity_type, payload.entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        can_edit, readonly_reason = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)
        if not can_edit:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=readonly_reason or "没有重新提炼客户长期笔记的权限",
            )

        has_context = collaboration_note_ai_context_service.has_refine_context(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        if not has_context:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=_EMPTY_REFINE_CONTEXT_DETAIL,
            )

        actor_name = str(current_user.name or "同事")
        collaboration_note_refine_job_service.enqueue_manual_in_transaction(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
            actor_user_id=user_id,
            trigger_reason=f"{actor_name}手动触发重新提炼",
        )
        db.commit()

        note = collaboration_note_crud.get_customer_note(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
        )
        return self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=note,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
        )

    def _build_version_summary(
        self,
        row: CollaborationNoteVersion,
        *,
        current_version: int,
        users_by_id: dict[int, User],
        role_names_by_user: dict[int, list[str]],
        customer_owner_id: str | None,
        members_map: dict[int, CustomerMember],
    ) -> CollaborationNoteVersionSummary:
        actor = self._build_user_summary(
            int(row.actor_user_id) if row.actor_user_id is not None else None,
            users_by_id=users_by_id,
            role_names_by_user=role_names_by_user,
            customer_owner_id=customer_owner_id,
            members_map=members_map,
        )
        src: CollaborationNoteSourceTypeLiteral = (
            cast("CollaborationNoteSourceTypeLiteral", str(row.source_type))
            if row.source_type in CollaborationNoteSourceType.ALL
            else "MANUAL"
        )
        return CollaborationNoteVersionSummary(
            public_id=str(row.public_id),
            version=int(row.version),
            title=str(row.title or ""),
            source_type=src,
            source_label=_format_version_source_label(
                src,
                actor=actor,
                restored_from_version=row.restored_from_version,
            ),
            trigger_summary=row.trigger_summary,
            change_summary=row.change_summary,
            restored_from_version=row.restored_from_version,
            actor=actor,
            created_time=row.created_time,
            is_current=int(row.version) == current_version,
        )

    def list_versions(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        entity_type: CollaborationNoteEntityType,
        entity_id: str,
        limit: int = 20,
        offset: int = 0,
    ) -> CollaborationNoteVersionListResponse:
        ctx = self._resolve_context(db, team_id, entity_type, entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        can_edit, _ = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)

        note = collaboration_note_crud.get_customer_note(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        if note is None:
            return CollaborationNoteVersionListResponse(
                note_public_id=None,
                current_version=0,
                total=0,
                can_restore=can_edit,
                items=[],
            )

        total = collaboration_note_crud.count_versions(db, team_id=team_id, note_id=int(note.id))
        rows = collaboration_note_crud.list_versions(
            db, team_id=team_id, note_id=int(note.id), limit=limit, offset=offset
        )
        actor_ids = {int(r.actor_user_id) for r in rows if r.actor_user_id is not None}
        users_by_id, role_names_by_user = self._load_users_and_roles(db, team_id, actor_ids)

        current_ver = int(note.version)
        items = [
            self._build_version_summary(
                row,
                current_version=current_ver,
                users_by_id=users_by_id,
                role_names_by_user=role_names_by_user,
                customer_owner_id=ctx.customer.owner_id,
                members_map=members_map,
            )
            for row in rows
        ]
        return CollaborationNoteVersionListResponse(
            note_public_id=str(note.public_id),
            current_version=current_ver,
            total=total,
            can_restore=can_edit,
            items=items,
        )

    def get_version_detail(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        version_public_id: str,
        entity_type: CollaborationNoteEntityType,
        entity_id: str,
    ) -> CollaborationNoteVersionDetailResponse:
        ctx = self._resolve_context(db, team_id, entity_type, entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        can_edit, _ = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)

        target = collaboration_note_crud.get_version_by_public_id(
            db, team_id=team_id, public_id=version_public_id.strip()
        )
        if target is None or int(target.customer_id) != int(ctx.customer.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="历史版本快照不存在")

        note = collaboration_note_crud.get_customer_note(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        current_ver = int(note.version) if note is not None else 0
        actor_ids = {int(target.actor_user_id)} if target.actor_user_id is not None else set()
        users_by_id, role_names_by_user = self._load_users_and_roles(db, team_id, actor_ids)
        summary = self._build_version_summary(
            target,
            current_version=current_ver,
            users_by_id=users_by_id,
            role_names_by_user=role_names_by_user,
            customer_owner_id=ctx.customer.owner_id,
            members_map=members_map,
        )
        return CollaborationNoteVersionDetailResponse(
            **summary.model_dump(),
            content=str(target.content or ""),
            context_summary=_parse_context_summary(target.context_stats_json),
            can_restore=can_edit and not summary.is_current,
        )

    def restore_version(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        version_public_id: str,
        payload: CollaborationNoteRestoreRequest,
    ) -> CollaborationNoteResponse:
        """Restore a historical snapshot by atomically creating a new incremented version."""
        if payload.entity_type == "CONTRACT":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=_CONTRACT_WRITE_DENIED,
            )
        ctx = self._resolve_context(db, team_id, payload.entity_type, payload.entity_id)
        user_id = int(current_user.id)
        permission_codes = self._user_permission_codes(db, user_id, team_id)
        members_map = self._assert_can_view(db, team_id, ctx, user_id, permission_codes)
        can_edit, readonly_reason = self._evaluate_edit_right(ctx, user_id, permission_codes, members_map)
        if not can_edit:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=readonly_reason or "没有恢复客户长期笔记历史版本的权限",
            )

        target = collaboration_note_crud.get_version_by_public_id(
            db, team_id=team_id, public_id=version_public_id.strip()
        )
        if target is None or int(target.customer_id) != int(ctx.customer.id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="历史版本快照不存在")

        existing = collaboration_note_crud.get_customer_note(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        if existing is None or int(existing.id) != int(target.note_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="当前客户长期笔记不存在")

        expected_ver = payload.expected_version if payload.expected_version is not None else int(existing.version)
        if int(existing.version) != expected_ver:
            raise self._reload_conflict_exception(
                db,
                team_id=team_id,
                entity_type=payload.entity_type,
                entity_id=payload.entity_id,
                can_edit=can_edit,
                readonly_reason=readonly_reason,
            )

        now = business_now()
        actor_name = str(current_user.name or "同事")
        trigger_summary = f"{actor_name}恢复自 v{target.version}"
        change_summary = f"恢复自 v{target.version}，已保留完整历史版本轨迹"

        updated = collaboration_note_crud.update_if_version_matches(
            db,
            note_id=int(existing.id),
            team_id=team_id,
            expected_version=expected_ver,
            title=str(target.title or ""),
            content=str(target.content or ""),
            user_id=user_id,
            source_type=CollaborationNoteSourceType.RESTORE,
            trigger_summary=trigger_summary,
            context_stats_json=target.context_stats_json or existing.context_stats_json,
            now=now,
        )
        if not updated:
            raise self._reload_conflict_exception(
                db,
                team_id=team_id,
                entity_type=payload.entity_type,
                entity_id=payload.entity_id,
                can_edit=can_edit,
                readonly_reason=readonly_reason,
            )

        new_version = expected_ver + 1
        collaboration_note_crud.create_version_snapshot(
            db,
            team_id=team_id,
            note_id=int(existing.id),
            customer_id=int(ctx.customer.id),
            version=new_version,
            title=str(target.title or ""),
            content=str(target.content or ""),
            source_type=CollaborationNoteSourceType.RESTORE,
            trigger_summary=trigger_summary,
            change_summary=change_summary,
            restored_from_version=int(target.version),
            actor_user_id=user_id,
            context_stats_json=target.context_stats_json or existing.context_stats_json,
            now=now,
        )
        db.commit()

        refreshed = collaboration_note_crud.get_customer_note(
            db, team_id=team_id, customer_id=int(ctx.customer.id)
        )
        return self._build_note_response(
            db,
            team_id=team_id,
            ctx=ctx,
            note=refreshed,
            can_edit=can_edit,
            readonly_reason=readonly_reason,
            members_map=members_map,
        )


collaboration_note_service = CollaborationNoteService()
