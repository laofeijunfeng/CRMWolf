# ruff: noqa: RUF001 -- Chinese user-facing messages, labels, and docstrings.
"""Domain service for CRM-324 internal discussions, 3-tier mention candidates,
one-click VIEW collaborator grants, in-app @inbox, real-time redaction, and Feishu dispatch.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

from fastapi import HTTPException, status
from sqlalchemy import or_

from app.core.deps import has_customer_right
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.crud.internal_discussion import internal_discussion_crud
from app.crud.permission import permission_crud
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.internal_discussion import (
    DiscussionNotificationSourceKind,
    DiscussionNotificationType,
    InternalDiscussion,
    InternalDiscussionEntityType,
)
from app.models.opportunity import Opportunity
from app.models.outbound_notification_job import OutboundNotificationEventType
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import (
    CATALOG_CODES,
    DELIVERY,
    PRESALES,
    SALES,
    SALES_DIRECTOR,
)
from app.schemas.customer import (
    CustomerMemberAccessLevel,
    CustomerMemberCreate,
    CustomerMemberRole,
)
from app.schemas.internal_discussion import (
    AttachableTargetItem,
    DiscussionCreateRequest,
    DiscussionCreateResponse,
    DiscussionDeleteResponse,
    DiscussionEntityType,
    DiscussionInboxItem,
    DiscussionInboxListResponse,
    DiscussionItem,
    DiscussionListResponse,
    DiscussionMarkAllReadResponse,
    DiscussionMarkReadResponse,
    DiscussionMentionRef,
    DiscussionNotificationTypeLiteral,
    DiscussionOpenTarget,
    DiscussionResolveResponse,
    DiscussionScopeCounts,
    DiscussionScopeFilter,
    DiscussionSourceBadge,
    DiscussionUnreadCountResponse,
    DiscussionUpdateRequest,
    DiscussionUserSummary,
    MentionCandidateItem,
    MentionCandidatesResponse,
    RedactedDiscussionEntry,
    RedactedDiscussionThreadResponse,
    RedactedMentionCandidate,
    RedactedReplyCreateRequest,
    RedactedReplyCreateResponse,
)
from app.services.business_journey_query_service import JOURNEY_TEAM_WIDE_PERMISSIONS
from app.services.outbound_notification_job_service import (
    OutboundNotificationJobRequest,
    outbound_notification_job_service,
)
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Iterable

    from sqlalchemy.orm import Session
ENTITY_TYPE_LABELS: dict[str, str] = {
    InternalDiscussionEntityType.CUSTOMER: "客户",
    InternalDiscussionEntityType.OPPORTUNITY: "商机",
    InternalDiscussionEntityType.DEAL_JOURNEY: "业务旅程",
    InternalDiscussionEntityType.CONTRACT: "合同",
    InternalDiscussionEntityType.CUSTOMER_ACTIVITY: "客户跟进",
}

_MEMBER_ROLE_LABELS: dict[str, str] = {
    "SALES": "销售",
    "PRESALES": "售前",
    "DELIVERY": "交付",
    "SUPPORT": "客服",
    "OTHER": "协作",
}

_TEMPLATE_TO_MEMBER_ROLE: dict[str, CustomerMemberRole] = {
    SALES: CustomerMemberRole.SALES,
    SALES_DIRECTOR: CustomerMemberRole.SALES,
    PRESALES: CustomerMemberRole.PRESALES,
    DELIVERY: CustomerMemberRole.DELIVERY,
}

_DELETED_PLACEHOLDER_TEXT = "该讨论已被作者删除"
_EXCERPT_MAX_LEN = 220


@dataclass(frozen=True)
class ResolvedEntityContext:
    entity_type: DiscussionEntityType
    entity_numeric_id: int
    entity_public_id: str
    customer: Customer
    opportunity: Opportunity | None
    journey: CustomerDealJourney | None
    contract: Contract | None
    deal_journey_id: int | None
    display_title: str
    short_badge_label: str
    inbox_source_label: str
    feishu_entity_display: str
    activity: CustomerActivity | None = None

@dataclass(frozen=True)
class TeamUsersContext:
    users_by_id: dict[int, User]
    active_user_ids: set[int]
    role_names_by_user: dict[int, list[str]]
    template_keys_by_user: dict[int, list[str]]
    perms_by_user: dict[int, frozenset[str]]


def _scope_notice_for(entity_type: str) -> str:
    if entity_type == InternalDiscussionEntityType.CONTRACT:
        return "仅展示讨论正文与所属客户，不显示合同金额与条款"
    return "仅展示讨论正文与所属客户，不显示单据金额与条款"


def _feishu_scope_text_for(entity_type: str) -> str:
    if entity_type == InternalDiscussionEntityType.CONTRACT:
        return "仅展示讨论正文，不显示合同金额与条款"
    return "仅展示讨论正文，不显示单据金额与条款"


def _truncate_excerpt(text: str, max_len: int = _EXCERPT_MAX_LEN) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_len:
        return compact
    return f"{compact[: max_len - 1]}…"


def _is_active_user(user: User) -> bool:
    return user.status is None or user.status == UserStatus.ACTIVE


class InternalDiscussionService:
    """Core service backing /api/v1/discussions endpoints."""

    # ------------------------------------------------------------------
    # Entity & permission helpers (exact parity with deps.py & journey service)
    # ------------------------------------------------------------------

    def _resolve_entity(
        self,
        db: Session,
        team_id: int,
        entity_type: str,
        entity_identifier: str | int,
    ) -> ResolvedEntityContext:
        if entity_type not in InternalDiscussionEntityType.ALL:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="不支持的单据类型")

        ident = str(entity_identifier).strip()
        if not ident:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="缺少单据标识")

        if entity_type == InternalDiscussionEntityType.CUSTOMER:
            customer = self._find_customer(db, team_id, ident)
            if customer is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户不存在")
            return ResolvedEntityContext(
                entity_type="CUSTOMER",
                entity_numeric_id=int(customer.id),
                entity_public_id=str(customer.public_id),
                customer=customer,
                opportunity=None,
                journey=None,
                contract=None,
                deal_journey_id=None,
                display_title=customer.account_name,
                short_badge_label="客户",
                inbox_source_label=f"客户 · {customer.account_name}",
                feishu_entity_display=customer.account_name,
            )

        if entity_type == InternalDiscussionEntityType.OPPORTUNITY:
            opp = self._find_opportunity(db, team_id, ident)
            if opp is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="商机不存在")
            customer = self._require_customer_by_id(db, team_id, int(opp.customer_id))
            journey_id = int(opp.deal_journey_id) if opp.deal_journey_id is not None else None
            journey = self._find_journey_by_id(db, team_id, journey_id) if journey_id else None
            if journey is None:
                journey = (
                    db.query(CustomerDealJourney)
                    .filter(
                        CustomerDealJourney.team_id == team_id,
                        CustomerDealJourney.primary_opportunity_id == opp.id,
                    )
                    .first()
                )
                if journey is not None:
                    journey_id = int(journey.id)
            return ResolvedEntityContext(
                entity_type="OPPORTUNITY",
                entity_numeric_id=int(opp.id),
                entity_public_id=str(opp.public_id),
                customer=customer,
                opportunity=opp,
                journey=journey,
                contract=None,
                deal_journey_id=journey_id,
                display_title=opp.opportunity_name,
                short_badge_label=f"商机 {opp.opportunity_number}",
                inbox_source_label=f"商机 · {opp.opportunity_name}",
                feishu_entity_display=f"{opp.opportunity_name} ({opp.opportunity_number})",
            )

        if entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
            journey = self._find_journey(db, team_id, ident)
            if journey is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="业务旅程不存在")
            customer = self._require_customer_by_id(db, team_id, int(journey.customer_id))
            primary_opp = (
                db.query(Opportunity)
                .filter(
                    Opportunity.team_id == team_id,
                    Opportunity.id == journey.primary_opportunity_id,
                )
                .first()
                if journey.primary_opportunity_id is not None
                else None
            )
            return ResolvedEntityContext(
                entity_type="DEAL_JOURNEY",
                entity_numeric_id=int(journey.id),
                entity_public_id=str(journey.public_id),
                customer=customer,
                opportunity=primary_opp,
                journey=journey,
                contract=None,
                deal_journey_id=int(journey.id),
                display_title=str(journey.name),
                short_badge_label="本旅程",
                inbox_source_label=f"旅程 · {journey.name}",
                feishu_entity_display=str(journey.name),
            )

        if entity_type == InternalDiscussionEntityType.CUSTOMER_ACTIVITY:
            activity = self._find_activity(db, team_id, ident)
            if activity is None or activity.customer_id is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="客户活动不存在")
            customer = self._require_customer_by_id(db, team_id, int(activity.customer_id))
            journey_id = int(activity.deal_journey_id) if activity.deal_journey_id is not None else None
            journey = self._find_journey_by_id(db, team_id, journey_id) if journey_id else None
            raw_title = activity.title or activity.brief_summary or activity.source_content or "客户跟进"
            title_text = raw_title.strip()[:60]
            return ResolvedEntityContext(
                entity_type="CUSTOMER_ACTIVITY",
                entity_numeric_id=int(activity.id),
                entity_public_id=str(activity.id),
                customer=customer,
                opportunity=None,
                journey=journey,
                contract=None,
                deal_journey_id=journey_id,
                display_title=title_text,
                short_badge_label="客户跟进",
                inbox_source_label=f"跟进评论 · {customer.account_name}",
                feishu_entity_display=f"{customer.account_name} · {title_text}",
                activity=activity,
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
        journey = self._find_journey_by_id(db, team_id, journey_id) if journey_id else None
        if journey is None and opp is not None:
            journey = (
                db.query(CustomerDealJourney)
                .filter(
                    CustomerDealJourney.team_id == team_id,
                    CustomerDealJourney.primary_opportunity_id == opp.id,
                )
                .first()
            )
            if journey is not None:
                journey_id = int(journey.id)
        return ResolvedEntityContext(
            entity_type="CONTRACT",
            entity_numeric_id=int(contract.id),
            entity_public_id=str(contract.id),
            customer=customer,
            opportunity=opp,
            journey=journey,
            contract=contract,
            deal_journey_id=journey_id,
            display_title=contract.contract_name,
            short_badge_label=f"合同 {contract.contract_number}",
            inbox_source_label=f"合同 · {contract.contract_number}",
            feishu_entity_display=f"{contract.contract_name} ({contract.contract_number})",
        )

    def _find_activity(self, db: Session, team_id: int, ident: str) -> CustomerActivity | None:
        cleaned = ident.removeprefix("act_")
        if not cleaned.isdigit():
            return None
        return (
            db.query(CustomerActivity)
            .filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.id == int(cleaned),
            )
            .first()
        )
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

    def _load_team_users_context(self, db: Session, team_id: int) -> TeamUsersContext:
        user_rows = (
            db.query(User)
            .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
            .order_by(User.name.asc(), User.id.asc())
            .all()
        )
        users_by_id = {int(u.id): u for u in user_rows}
        active_user_ids = {int(u.id) for u in user_rows if _is_active_user(u)}

        role_rows = (
            db.query(UserRole.user_id, Role.name, Role.template_key)
            .join(Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id))
            .filter(UserRole.team_id == team_id)
            .all()
        )
        role_names_by_user: dict[int, list[str]] = {}
        template_keys_by_user: dict[int, list[str]] = {}
        for uid, role_name, template_key in role_rows:
            uid_int = int(uid)
            role_names_by_user.setdefault(uid_int, []).append(str(role_name))
            if template_key:
                template_keys_by_user.setdefault(uid_int, []).append(str(template_key))

        perm_rows = (
            db.query(UserRole.user_id, Permission.code)
            .join(Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id))
            .join(RolePermission, RolePermission.role_id == Role.id)
            .join(Permission, Permission.id == RolePermission.permission_id)
            .filter(UserRole.team_id == team_id, Permission.code.in_(CATALOG_CODES))
            .all()
        )
        perms_mutable: dict[int, set[str]] = {}
        for uid, code in perm_rows:
            perms_mutable.setdefault(int(uid), set()).add(str(code))
        perms_by_user = {uid: frozenset(codes) for uid, codes in perms_mutable.items()}

        return TeamUsersContext(
            users_by_id=users_by_id,
            active_user_ids=active_user_ids,
            role_names_by_user=role_names_by_user,
            template_keys_by_user=template_keys_by_user,
            perms_by_user=perms_by_user,
        )

    def _active_customer_members_map(
        self, db: Session, team_id: int, customer_id: int
    ) -> dict[int, CustomerMember]:
        rows = customer_member_crud.get_by_customer(db, team_id, customer_id)
        result: dict[int, CustomerMember] = {}
        for member in rows:
            if member.access_level in ACCESS_LEVEL_RANK and str(member.user_id).isdigit():
                result[int(member.user_id)] = member
        return result

    def get_user_permission_codes(self, db: Session, user_id: int, team_id: int) -> frozenset[str]:
        return self._user_permission_codes(db, user_id, team_id)

    def get_active_customer_members_map(
        self, db: Session, team_id: int, customer_id: int
    ) -> dict[int, CustomerMember]:
        return self._active_customer_members_map(db, team_id, customer_id)

    def _user_permission_codes(self, db: Session, user_id: int, team_id: int) -> frozenset[str]:
        return frozenset(p.code for p in permission_crud.get_user_permissions(db, user_id, team_id))
    @staticmethod
    def _has_team_wide_access(entity_type: str, permission_codes: frozenset[str]) -> bool:
        if entity_type in {
            InternalDiscussionEntityType.CUSTOMER,
            InternalDiscussionEntityType.CUSTOMER_ACTIVITY,
        }:
            return "customer:view:all" in permission_codes
        if entity_type == InternalDiscussionEntityType.OPPORTUNITY:
            return "opportunity:view:all" in permission_codes
        if entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
            return bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS)
        if entity_type == InternalDiscussionEntityType.CONTRACT:
            return "contract:view:all" in permission_codes
        return False
    @staticmethod
    def _can_view_resolved_entity(
        ctx: ResolvedEntityContext,
        user_id: int,
        permission_codes: frozenset[str],
        active_collaborator_ids: set[int],
    ) -> bool:
        uid_str = str(user_id)
        is_collab = user_id in active_collaborator_ids

        if ctx.entity_type in {
            InternalDiscussionEntityType.CUSTOMER,
            InternalDiscussionEntityType.CUSTOMER_ACTIVITY,
        }:
            if "customer:view:all" in permission_codes or is_collab:
                return True
            return "customer:view:own" in permission_codes and ctx.customer.owner_id == uid_str
        if ctx.entity_type == InternalDiscussionEntityType.OPPORTUNITY:
            if "opportunity:view:all" in permission_codes or is_collab:
                return True
            return (
                "opportunity:view:own" in permission_codes
                and ctx.opportunity is not None
                and ctx.opportunity.owner_id == uid_str
            )

        if ctx.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
            if bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS) or is_collab:
                return True
            if "customer:view:own" in permission_codes and ctx.customer.owner_id == uid_str:
                return True
            return (
                "opportunity:view:own" in permission_codes
                and ctx.opportunity is not None
                and ctx.opportunity.owner_id == uid_str
            )

        if ctx.entity_type == InternalDiscussionEntityType.CONTRACT:
            if "contract:view:all" in permission_codes or is_collab:
                return True
            return (
                "contract:view:own" in permission_codes
                and ctx.contract is not None
                and ctx.contract.owner_id == uid_str
            )

        return False

    def _assert_can_view_entity(
        self,
        db: Session,
        team_id: int,
        ctx: ResolvedEntityContext,
        user_id: int,
        permission_codes: frozenset[str],
    ) -> dict[int, CustomerMember]:
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        if not self._can_view_resolved_entity(ctx, user_id, permission_codes, set(members_map)):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有查看该单据内部讨论的权限",
            )
        return members_map

    @staticmethod
    def _can_view_customer(
        customer: Customer,
        user_id: int,
        permission_codes: frozenset[str],
        is_collab: bool,
    ) -> bool:
        if "customer:view:all" in permission_codes or is_collab:
            return True
        return "customer:view:own" in permission_codes and customer.owner_id == str(user_id)

    @staticmethod
    def _can_view_journey(
        journey: CustomerDealJourney,
        customer: Customer,
        primary_opp: Opportunity | None,
        user_id: int,
        permission_codes: frozenset[str],
        is_collab: bool,
    ) -> bool:
        if journey.status == DealJourneyStatus.ARCHIVED:
            return False
        if bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS) or is_collab:
            return True
        uid_str = str(user_id)
        if "customer:view:own" in permission_codes and customer.owner_id == uid_str:
            return True
        return (
            "opportunity:view:own" in permission_codes
            and primary_opp is not None
            and primary_opp.owner_id == uid_str
        )

    @classmethod
    def _resolve_destination_open_target(
        cls,
        *,
        customer: Customer,
        journey: CustomerDealJourney | None,
        journey_primary_opp: Opportunity | None,
        opportunity: Opportunity | None,
        contract: Contract | None,
        user_id: int,
        permission_codes: frozenset[str],
        is_collab: bool,
        activity_id: int | None = None,
    ) -> tuple[bool, DiscussionOpenTarget | None, str]:
        """CRM-332: Every authorized discussion/mention lands in Customer Detail -> 客户动态."""
        del journey_primary_opp
        if not cls._can_view_customer(customer, user_id, permission_codes, is_collab):
            return False, None, ""
        active_journey = journey if (journey is not None and journey.status != DealJourneyStatus.ARCHIVED) else None
        return (
            True,
            DiscussionOpenTarget(
                entity_type="CUSTOMER",
                customer_public_id=str(customer.public_id),
                opportunity_public_id=str(opportunity.public_id) if opportunity is not None else None,
                journey_public_id=str(active_journey.public_id) if active_journey is not None else None,
                contract_id=int(contract.id) if contract is not None else None,
                activity_id=activity_id,
            ),
            "客户动态",
        )

    def _journey_primary_opportunity(
        self,
        db: Session,
        team_id: int,
        ctx: ResolvedEntityContext,
    ) -> Opportunity | None:
        if ctx.journey is None or ctx.journey.primary_opportunity_id is None:
            return None
        if ctx.opportunity is not None and int(ctx.opportunity.id) == int(ctx.journey.primary_opportunity_id):
            return ctx.opportunity
        return (
            db.query(Opportunity)
            .filter(
                Opportunity.team_id == team_id,
                Opportunity.id == ctx.journey.primary_opportunity_id,
            )
            .first()
        )

    def _resolve_open_target_for_context(
        self,
        ctx: ResolvedEntityContext,
        *,
        journey_primary_opp: Opportunity | None,
        user_id: int,
        permission_codes: frozenset[str],
        active_collaborator_ids: set[int],
    ) -> tuple[bool, bool, DiscussionOpenTarget | None, str]:
        can_view_source = self._can_view_resolved_entity(
            ctx, user_id, permission_codes, active_collaborator_ids
        )
        if not can_view_source:
            return False, False, None, ""
        can_open_dest, open_target, dest_label = self._resolve_destination_open_target(
            customer=ctx.customer,
            journey=ctx.journey,
            journey_primary_opp=journey_primary_opp,
            opportunity=ctx.opportunity,
            contract=ctx.contract,
            user_id=user_id,
            permission_codes=permission_codes,
            is_collab=user_id in active_collaborator_ids,
            activity_id=int(ctx.activity.id) if ctx.activity is not None else None,
        )
        return can_view_source, can_open_dest, open_target, dest_label
    def _author_role_label(
        self,
        user_id: int,
        customer_owner_id: str | None,
        members_map: dict[int, CustomerMember],
        role_names_by_user: dict[int, list[str]],
    ) -> str:
        if customer_owner_id and str(user_id) == customer_owner_id:
            return "负责人"
        member = members_map.get(user_id)
        roles = role_names_by_user.get(user_id, [])
        primary_role = roles[0] if roles else ""
        if member is not None:
            role_label = _MEMBER_ROLE_LABELS.get(member.member_role, "")
            if member.member_role == "OTHER" and primary_role:
                return f"{primary_role} · 协作成员"
            return f"{role_label} · 协作成员" if role_label else "协作成员"
        return primary_role or "团队成员"

    def _build_user_summary(
        self,
        user_id: int,
        users_by_id: dict[int, User],
        customer_owner_id: str | None,
        members_map: dict[int, CustomerMember],
        role_names_by_user: dict[int, list[str]],
        *,
        redacted: bool = False,
    ) -> DiscussionUserSummary:
        user = users_by_id.get(user_id)
        name = user.name if user is not None else f"用户#{user_id}"
        avatar_url = user.avatar_url if user is not None else None
        if redacted:
            roles = role_names_by_user.get(user_id, [])
            role_label = roles[0] if roles else "团队成员"
        else:
            role_label = self._author_role_label(user_id, customer_owner_id, members_map, role_names_by_user)
        return DiscussionUserSummary(
            id=user_id,
            name=name,
            avatar_url=avatar_url,
            role_label=role_label,
        )

    @staticmethod
    def _build_mentions(
        mentioned_user_ids: Iterable[object] | None,
        users_by_id: dict[int, User],
    ) -> list[DiscussionMentionRef]:
        refs: list[DiscussionMentionRef] = []
        seen: set[int] = set()
        for raw in mentioned_user_ids or []:
            try:
                uid = int(str(raw))
            except (TypeError, ValueError):
                continue
            if uid in seen:
                continue
            seen.add(uid)
            user = users_by_id.get(uid)
            if user is not None:
                refs.append(DiscussionMentionRef(user_id=uid, name=user.name))
        return refs

    @staticmethod
    def _infer_member_role(template_keys: list[str]) -> CustomerMemberRole:
        for key in template_keys:
            mapped = _TEMPLATE_TO_MEMBER_ROLE.get(key)
            if mapped is not None:
                return mapped
        return CustomerMemberRole.OTHER

    # ------------------------------------------------------------------
    # Journey related entities & Q2=A filtering
    # ------------------------------------------------------------------

    def _load_journey_children(
        self,
        db: Session,
        team_id: int,
        journey: CustomerDealJourney,
        user_id: int,
        permission_codes: frozenset[str],
        active_collaborator_ids: set[int],
    ) -> tuple[list[Opportunity], list[Contract], bool, bool]:
        opp_clauses = [Opportunity.deal_journey_id == journey.id]
        if journey.primary_opportunity_id is not None:
            opp_clauses.append(Opportunity.id == journey.primary_opportunity_id)
        all_opps = (
            db.query(Opportunity)
            .filter(Opportunity.team_id == team_id, or_(*opp_clauses))
            .order_by(Opportunity.created_time.asc(), Opportunity.id.asc())
            .all()
        )
        all_opp_ids = [int(o.id) for o in all_opps]

        contract_clauses = [Contract.deal_journey_id == journey.id]
        if all_opp_ids:
            contract_clauses.append(Contract.opportunity_id.in_(all_opp_ids))
        all_contracts = (
            db.query(Contract)
            .filter(
                Contract.team_id == team_id,
                Contract.deleted_at.is_(None),
                or_(*contract_clauses),
            )
            .order_by(Contract.created_time.asc(), Contract.id.asc())
            .all()
        )

        is_collab = user_id in active_collaborator_ids
        uid_str = str(user_id)

        visible_opps = [
            opp
            for opp in all_opps
            if "opportunity:view:all" in permission_codes
            or is_collab
            or ("opportunity:view:own" in permission_codes and opp.owner_id == uid_str)
        ]
        visible_contracts = [
            contract
            for contract in all_contracts
            if "contract:view:all" in permission_codes
            or is_collab
            or ("contract:view:own" in permission_codes and contract.owner_id == uid_str)
        ]

        can_see_opp_scope = (
            "opportunity:view:all" in permission_codes
            or is_collab
            or len(visible_opps) > 0
        )
        can_see_contract_scope = (
            "contract:view:all" in permission_codes
            or is_collab
            or len(visible_contracts) > 0
        )
        return visible_opps, visible_contracts, can_see_opp_scope, can_see_contract_scope

    # ------------------------------------------------------------------
    # Public API methods
    # ------------------------------------------------------------------

    def list_discussions(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        entity_type: DiscussionEntityType,
        entity_id: str,
        scope: DiscussionScopeFilter = "all",
    ) -> DiscussionListResponse:
        ctx = self._resolve_entity(db, team_id, entity_type, entity_id)
        permission_codes = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._assert_can_view_entity(db, team_id, ctx, int(current_user.id), permission_codes)
        can_manage_members = has_customer_right(
            db, ctx.customer, team_id, int(current_user.id), "member", permission_codes
        )

        source_badges: dict[tuple[str, int], DiscussionSourceBadge] = {}
        attachable_targets: list[AttachableTargetItem] = []
        available_scopes: list[DiscussionScopeFilter] = ["all"]
        counts = DiscussionScopeCounts()

        if ctx.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY and ctx.journey is not None:
            visible_opps, visible_contracts, can_see_opp_scope, can_see_contract_scope = self._load_journey_children(
                db,
                team_id,
                ctx.journey,
                int(current_user.id),
                permission_codes,
                set(members_map),
            )
            available_scopes = ["all", "journey"]
            if can_see_opp_scope:
                available_scopes.append("opportunity")
            if can_see_contract_scope:
                available_scopes.append("contract")

            attachable_targets.append(
                AttachableTargetItem(
                    entity_type="DEAL_JOURNEY",
                    entity_id=str(ctx.journey.public_id),
                    label=f"本旅程 · {ctx.journey.name}",
                    short_label="本旅程",
                )
            )
            source_badges[(InternalDiscussionEntityType.DEAL_JOURNEY, int(ctx.journey.id))] = DiscussionSourceBadge(
                entity_type="DEAL_JOURNEY",
                entity_id=str(ctx.journey.public_id),
                label=f"本旅程 · {ctx.journey.name}",
                short_label="本旅程",
            )
            for opp in visible_opps:
                attachable_targets.append(
                    AttachableTargetItem(
                        entity_type="OPPORTUNITY",
                        entity_id=str(opp.public_id),
                        label=f"商机 {opp.opportunity_number} · {opp.opportunity_name}",
                        short_label=f"商机 {opp.opportunity_number}",
                    )
                )
                source_badges[(InternalDiscussionEntityType.OPPORTUNITY, int(opp.id))] = DiscussionSourceBadge(
                    entity_type="OPPORTUNITY",
                    entity_id=str(opp.public_id),
                    label=f"商机 {opp.opportunity_number} · {opp.opportunity_name}",
                    short_label=f"商机 {opp.opportunity_number}",
                )
            for contract in visible_contracts:
                attachable_targets.append(
                    AttachableTargetItem(
                        entity_type="CONTRACT",
                        entity_id=str(contract.id),
                        label=f"合同 {contract.contract_number} · {contract.contract_name}",
                        short_label=f"合同 {contract.contract_number}",
                    )
                )
                source_badges[(InternalDiscussionEntityType.CONTRACT, int(contract.id))] = DiscussionSourceBadge(
                    entity_type="CONTRACT",
                    entity_id=str(contract.id),
                    label=f"合同 {contract.contract_number} · {contract.contract_name}",
                    short_label=f"合同 {contract.contract_number}",
                )

            all_roots = internal_discussion_crud.list_roots_for_journey_aggregate(
                db,
                team_id,
                journey_id=int(ctx.journey.id),
                visible_opportunity_ids=[int(o.id) for o in visible_opps],
                visible_contract_ids=[int(c.id) for c in visible_contracts],
            )
            journey_count = sum(1 for r in all_roots if r.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY)
            opp_count = sum(1 for r in all_roots if r.entity_type == InternalDiscussionEntityType.OPPORTUNITY)
            contract_count = sum(1 for r in all_roots if r.entity_type == InternalDiscussionEntityType.CONTRACT)
            counts = DiscussionScopeCounts(
                all=len(all_roots),
                journey=journey_count,
                opportunity=opp_count,
                contract=contract_count,
            )

            effective_scope = scope if scope in available_scopes else "all"
            if effective_scope == "journey":
                filtered_roots = [r for r in all_roots if r.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY]
            elif effective_scope == "opportunity":
                filtered_roots = [r for r in all_roots if r.entity_type == InternalDiscussionEntityType.OPPORTUNITY]
            elif effective_scope == "contract":
                filtered_roots = [r for r in all_roots if r.entity_type == InternalDiscussionEntityType.CONTRACT]
            else:
                filtered_roots = all_roots
        else:
            attachable_targets.append(
                AttachableTargetItem(
                    entity_type=ctx.entity_type,
                    entity_id=ctx.entity_public_id,
                    label=f"{ctx.short_badge_label} · {ctx.display_title}"
                    if ctx.entity_type != InternalDiscussionEntityType.CUSTOMER
                    else ctx.display_title,
                    short_label=ctx.short_badge_label,
                )
            )
            filtered_roots = internal_discussion_crud.list_roots_for_entity(
                db, team_id, ctx.entity_type, ctx.entity_numeric_id
            )
            counts = DiscussionScopeCounts(all=len(filtered_roots))
            effective_scope = "all"

        replies = internal_discussion_crud.list_replies_by_parent_ids(
            db, team_id, [int(r.id) for r in filtered_roots]
        )
        replies_by_parent: dict[int, list[InternalDiscussion]] = {}
        for reply in replies:
            if reply.parent_id is not None:
                replies_by_parent.setdefault(int(reply.parent_id), []).append(reply)

        team_ctx = self._load_team_users_context(db, team_id)
        entity_public_id_map = self._entity_public_id_map_for_rows(
            db, team_id, filtered_roots, ctx
        )
        journey_public_id_map = self._journey_public_id_map(
            db, team_id, [r.deal_journey_id for r in filtered_roots if r.deal_journey_id is not None]
        )

        items = [
            self._serialize_discussion_item(
                row=root,
                parent_public_id=None,
                customer_public_id=str(ctx.customer.public_id),
                customer_owner_id=ctx.customer.owner_id,
                current_user_id=int(current_user.id),
                members_map=members_map,
                team_ctx=team_ctx,
                entity_public_id=entity_public_id_map.get(
                    (root.entity_type, int(root.entity_id)), ctx.entity_public_id
                ),
                deal_journey_public_id=(
                    journey_public_id_map.get(int(root.deal_journey_id))
                    if root.deal_journey_id is not None
                    else None
                ),
                source_badge=source_badges.get((root.entity_type, int(root.entity_id))),
                replies=[
                    self._serialize_discussion_item(
                        row=reply,
                        parent_public_id=str(root.public_id),
                        customer_public_id=str(ctx.customer.public_id),
                        customer_owner_id=ctx.customer.owner_id,
                        current_user_id=int(current_user.id),
                        members_map=members_map,
                        team_ctx=team_ctx,
                        entity_public_id=entity_public_id_map.get(
                            (root.entity_type, int(root.entity_id)), ctx.entity_public_id
                        ),
                        deal_journey_public_id=(
                            journey_public_id_map.get(int(reply.deal_journey_id))
                            if reply.deal_journey_id is not None
                            else None
                        ),
                        source_badge=None,
                        replies=[],
                    )
                    for reply in replies_by_parent.get(int(root.id), [])
                ],
            )
            for root in filtered_roots
        ]

        return DiscussionListResponse(
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_public_id,
            customer_public_id=str(ctx.customer.public_id),
            customer_name=ctx.customer.account_name,
            scope=effective_scope,
            available_scopes=available_scopes,
            counts=counts,
            total_count=counts.all,
            can_manage_customer_members=can_manage_members,
            attachable_targets=attachable_targets,
            items=items,
        )

    def list_mention_candidates(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        entity_type: DiscussionEntityType,
        entity_id: str,
        query: str = "",
    ) -> MentionCandidatesResponse:
        ctx = self._resolve_entity(db, team_id, entity_type, entity_id)
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._assert_can_view_entity(db, team_id, ctx, int(current_user.id), current_perms)
        can_grant = has_customer_right(db, ctx.customer, team_id, int(current_user.id), "member", current_perms)

        team_ctx = self._load_team_users_context(db, team_id)
        active_collaborator_ids = set(members_map)
        keyword = query.strip().lower()

        customer_team: list[MentionCandidateItem] = []
        authorized_team: list[MentionCandidateItem] = []
        unauthorized_team: list[MentionCandidateItem] = []

        for uid, user in team_ctx.users_by_id.items():
            if uid == int(current_user.id) or uid not in team_ctx.active_user_ids:
                continue

            perms = team_ctx.perms_by_user.get(uid, frozenset())
            is_owner = ctx.customer.owner_id == str(uid)
            is_member = uid in members_map
            has_access = self._can_view_resolved_entity(ctx, uid, perms, active_collaborator_ids)
            role_subtitle = self._author_role_label(
                uid, ctx.customer.owner_id, members_map, team_ctx.role_names_by_user
            )

            if keyword:
                haystack = f"{user.name} {role_subtitle} {user.email or ''}".lower()
                if keyword not in haystack:
                    continue

            if is_owner or is_member:
                if has_access:
                    customer_team.append(
                        MentionCandidateItem(
                            user_id=uid,
                            name=user.name,
                            avatar_url=user.avatar_url,
                            role_subtitle=role_subtitle,
                            access_tag="authorized",
                            access_label="有权看本单",
                            has_entity_access=True,
                            is_customer_owner=is_owner,
                            is_customer_member=is_member,
                            can_be_granted_collaborator=False,
                        )
                    )
                else:
                    unauthorized_team.append(
                        MentionCandidateItem(
                            user_id=uid,
                            name=user.name,
                            avatar_url=user.avatar_url,
                            role_subtitle=role_subtitle,
                            access_tag="unauthorized",
                            access_label="无单据查看权",
                            has_entity_access=False,
                            is_customer_owner=is_owner,
                            is_customer_member=is_member,
                            can_be_granted_collaborator=not is_owner and not is_member,
                        )
                    )
            elif has_access:
                team_wide = self._has_team_wide_access(ctx.entity_type, perms)
                authorized_team.append(
                    MentionCandidateItem(
                        user_id=uid,
                        name=user.name,
                        avatar_url=user.avatar_url,
                        role_subtitle=role_subtitle,
                        access_tag="team_wide" if team_wide else "authorized",
                        access_label="全团队可见" if team_wide else "有权看本单",
                        has_entity_access=True,
                        is_customer_owner=False,
                        is_customer_member=False,
                        can_be_granted_collaborator=False,
                    )
                )
            else:
                unauthorized_team.append(
                    MentionCandidateItem(
                        user_id=uid,
                        name=user.name,
                        avatar_url=user.avatar_url,
                        role_subtitle=role_subtitle,
                        access_tag="unauthorized",
                        access_label="无单据查看权",
                        has_entity_access=False,
                        is_customer_owner=False,
                        is_customer_member=False,
                        can_be_granted_collaborator=True,
                    )
                )

        # Keep customer owner first inside Group 1
        customer_team.sort(key=lambda item: (0 if item.is_customer_owner else 1, item.name))

        return MentionCandidatesResponse(
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_public_id,
            customer_public_id=str(ctx.customer.public_id),
            customer_name=ctx.customer.account_name,
            can_grant_collaborator=can_grant,
            customer_team=customer_team,
            authorized_team=authorized_team,
            unauthorized_team=unauthorized_team,
        )

    def create_discussion(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        payload: DiscussionCreateRequest,
    ) -> DiscussionCreateResponse:
        parent: InternalDiscussion | None = None
        if payload.parent_public_id:
            parent = internal_discussion_crud.get_by_public_id(db, team_id, payload.parent_public_id)
            if parent is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="被回复的讨论不存在")
            if parent.parent_id is not None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="仅支持单层回复")
            if parent.deleted_at is not None:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="该讨论已删除，无法继续回复")
            ctx = self._resolve_entity(db, team_id, parent.entity_type, parent.entity_id)
        else:
            ctx = self._resolve_entity(db, team_id, payload.entity_type, payload.entity_id)

        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._assert_can_view_entity(db, team_id, ctx, int(current_user.id), current_perms)
        team_ctx = self._load_team_users_context(db, team_id)

        # Validate & deduplicate mentioned_user_ids (same team active members only)
        mentioned_ids = self._validate_same_team_user_ids(
            payload.mentioned_user_ids, team_ctx.active_user_ids, error_detail="只能 @ 同团队活跃成员"
        )

        # Validate & apply one-click collaborator grants in the SAME transaction
        granted_ids: list[int] = []
        requested_grants = self._validate_same_team_user_ids(
            payload.grant_collaborator_user_ids,
            team_ctx.active_user_ids,
            error_detail="只能将同团队活跃成员加为客户协作成员",
        )
        if requested_grants:
            if not has_customer_right(db, ctx.customer, team_id, int(current_user.id), "member", current_perms):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="你没有管理该客户成员的权限",
                )
            for target_uid in requested_grants:
                # Edge case #1: never duplicate customer owner or downgrade existing active collaborator
                if ctx.customer.owner_id == str(target_uid):
                    continue
                if target_uid in members_map:
                    continue
                inferred_role = self._infer_member_role(team_ctx.template_keys_by_user.get(target_uid, []))
                member = customer_member_crud.create_or_restore(
                    db,
                    team_id=team_id,
                    customer_id=int(ctx.customer.id),
                    obj_in=CustomerMemberCreate(
                        user_id=str(target_uid),
                        member_role=inferred_role,
                        access_level=CustomerMemberAccessLevel.VIEW,
                        remark="内部讨论 @ 协作一键加入",
                    ),
                    created_by=str(current_user.id),
                    commit=False,
                )
                members_map[target_uid] = member
                granted_ids.append(target_uid)

        is_activity_comment = ctx.entity_type == InternalDiscussionEntityType.CUSTOMER_ACTIVITY
        source_activity_id = ctx.entity_numeric_id if is_activity_comment else None
        disc = internal_discussion_crud.create(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
            deal_journey_id=ctx.deal_journey_id,
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_numeric_id,
            source_activity_id=source_activity_id,
            parent_id=None if is_activity_comment else (int(parent.id) if parent is not None else None),
            author_id=int(current_user.id),
            content=payload.content,
            mentioned_user_ids=mentioned_ids,
        )
        root_id = int(disc.id) if is_activity_comment else (int(parent.id) if parent is not None else int(disc.id))

        recipient_types = self._compute_recipient_types(
            current_user_id=int(current_user.id),
            mentioned_ids=mentioned_ids,
            parent=None if is_activity_comment else parent,
            active_team_user_ids=team_ctx.active_user_ids,
        )
        if is_activity_comment and ctx.activity is not None:
            # Also notify the formal activity creator when a teammate comments on their follow-up.
            act_creator_uid = int(ctx.activity.creator_id) if str(ctx.activity.creator_id).isdigit() else 0
            if (
                act_creator_uid > 0
                and act_creator_uid != int(current_user.id)
                and act_creator_uid in team_ctx.active_user_ids
                and act_creator_uid not in recipient_types
            ):
                recipient_types[act_creator_uid] = DiscussionNotificationType.REPLY
        if recipient_types:
            internal_discussion_crud.create_notifications(
                db,
                team_id=team_id,
                discussion_id=int(disc.id),
                root_discussion_id=root_id,
                actor_user_id=int(current_user.id),
                recipient_types=recipient_types,
                source_kind=(
                    DiscussionNotificationSourceKind.ACTIVITY_COMMENT
                    if is_activity_comment
                    else DiscussionNotificationSourceKind.DISCUSSION
                ),
                source_activity_id=source_activity_id,
            )
        # Auto-clear the replying user's own unhandled @me notifications on this thread / activity.
        if is_activity_comment and source_activity_id is not None:
            internal_discussion_crud.mark_activity_notifications_read(
                db,
                team_id=team_id,
                recipient_user_id=int(current_user.id),
                source_activity_id=source_activity_id,
            )
        elif parent is not None:
            internal_discussion_crud.mark_thread_notifications_read(
                db,
                team_id=team_id,
                recipient_user_id=int(current_user.id),
                root_discussion_id=int(parent.id),
            )
        job_requests = self._enqueue_feishu_notifications(
            db,
            team_id=team_id,
            ctx=ctx,
            disc=disc,
            author=current_user,
            recipient_types=recipient_types,
            members_map=members_map,
            team_ctx=team_ctx,
        )

        db.commit()
        db.refresh(disc)
        self._kick_jobs(job_requests)

        source_badge = DiscussionSourceBadge(
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_public_id,
            label=ctx.inbox_source_label,
            short_label=ctx.short_badge_label,
        )
        item = self._serialize_discussion_item(
            row=disc,
            parent_public_id=str(parent.public_id) if parent is not None else None,
            customer_public_id=str(ctx.customer.public_id),
            customer_owner_id=ctx.customer.owner_id,
            current_user_id=int(current_user.id),
            members_map=members_map,
            team_ctx=team_ctx,
            entity_public_id=ctx.entity_public_id,
            deal_journey_public_id=str(ctx.journey.public_id) if ctx.journey is not None else None,
            source_badge=source_badge if parent is None else None,
            replies=[],
        )
        return DiscussionCreateResponse(item=item, granted_collaborator_user_ids=granted_ids)

    def update_discussion(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
        payload: DiscussionUpdateRequest,
    ) -> DiscussionItem:
        disc = internal_discussion_crud.get_by_public_id(db, team_id, public_id)
        if disc is None or disc.deleted_at is not None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="讨论不存在")
        if int(disc.author_id) != int(current_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只能编辑自己发布的讨论")

        team_ctx = self._load_team_users_context(db, team_id)
        if payload.mentioned_user_ids is not None:
            mentioned_ids = self._validate_same_team_user_ids(
                payload.mentioned_user_ids,
                team_ctx.active_user_ids,
                error_detail="只能 @ 同团队活跃成员",
            )
            disc.mentioned_user_ids = mentioned_ids

        now = business_now()
        disc.content = payload.content
        disc.edited_at = now
        disc.updated_time = now
        # Hard rule: editing a discussion NEVER creates notifications or enqueues Feishu jobs.
        db.commit()
        db.refresh(disc)

        ctx = self._resolve_entity(db, team_id, disc.entity_type, disc.entity_id)
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        parent = (
            internal_discussion_crud.get_by_id(db, team_id, int(disc.parent_id))
            if disc.parent_id is not None
            else None
        )
        return self._serialize_discussion_item(
            row=disc,
            parent_public_id=str(parent.public_id) if parent is not None else None,
            customer_public_id=str(ctx.customer.public_id),
            customer_owner_id=ctx.customer.owner_id,
            current_user_id=int(current_user.id),
            members_map=members_map,
            team_ctx=team_ctx,
            entity_public_id=ctx.entity_public_id,
            deal_journey_public_id=str(ctx.journey.public_id) if ctx.journey is not None else None,
            source_badge=None,
            replies=[],
        )

    def delete_discussion(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
    ) -> DiscussionDeleteResponse:
        disc = internal_discussion_crud.get_by_public_id(db, team_id, public_id)
        if disc is None or disc.deleted_at is not None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="讨论不存在")
        if int(disc.author_id) != int(current_user.id):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="只能删除自己发布的讨论")

        # Hard rule: deleting a discussion NEVER triggers Feishu notifications.
        if disc.parent_id is not None:
            parent_id = int(disc.parent_id)
            db.delete(disc)
            db.flush()
            parent = internal_discussion_crud.get_by_id(db, team_id, parent_id)
            if (
                parent is not None
                and parent.deleted_at is not None
                and internal_discussion_crud.count_replies(db, team_id, parent_id) == 0
            ):
                db.delete(parent)
            db.commit()
            return DiscussionDeleteResponse(public_id=public_id, mode="removed")

        # Q4=A: root with replies becomes placeholder; root without replies is permanently removed.
        reply_count = internal_discussion_crud.count_replies(db, team_id, int(disc.id))
        if reply_count > 0:
            now = business_now()
            disc.deleted_at = now
            disc.content = ""
            disc.mentioned_user_ids = []
            disc.updated_time = now
            db.commit()
            return DiscussionDeleteResponse(public_id=public_id, mode="placeholder")

        db.delete(disc)
        db.commit()
        return DiscussionDeleteResponse(public_id=public_id, mode="removed")

    def list_inbox(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        filter_mode: Literal["unread", "all"] = "unread",
        limit: int = 30,
        offset: int = 0,
    ) -> DiscussionInboxListResponse:
        unread_count = internal_discussion_crud.count_unread_notifications(db, team_id, int(current_user.id))
        rows, total = internal_discussion_crud.list_notifications(
            db,
            team_id,
            int(current_user.id),
            unread_only=(filter_mode == "unread"),
            limit=limit,
            offset=offset,
        )
        if not rows:
            return DiscussionInboxListResponse(unread_count=unread_count, total_count=total, items=[])

        disc_ids = {int(n.discussion_id) for n in rows if n.discussion_id is not None} | {
            int(n.root_discussion_id) for n in rows if n.root_discussion_id is not None
        }
        discussions = (
            db.query(InternalDiscussion)
            .filter(InternalDiscussion.team_id == team_id, InternalDiscussion.id.in_(list(disc_ids)))
            .all()
            if disc_ids
            else []
        )
        disc_by_id = {int(d.id): d for d in discussions}

        activity_ids = {int(n.source_activity_id) for n in rows if n.source_activity_id is not None} | {
            int(d.source_activity_id) for d in discussions if d.source_activity_id is not None
        }
        activities_by_id = (
            {
                int(a.id): a
                for a in db.query(CustomerActivity)
                .filter(CustomerActivity.team_id == team_id, CustomerActivity.id.in_(list(activity_ids)))
                .all()
            }
            if activity_ids
            else {}
        )

        customer_ids = {int(d.customer_id) for d in discussions} | {
            int(a.customer_id) for a in activities_by_id.values() if a.customer_id is not None
        }
        customers_by_id = (
            {
                int(c.id): c
                for c in db.query(Customer)
                .filter(Customer.team_id == team_id, Customer.id.in_(list(customer_ids)))
                .all()
            }
            if customer_ids
            else {}
        )
        opp_ids = {int(d.entity_id) for d in discussions if d.entity_type == InternalDiscussionEntityType.OPPORTUNITY}
        journey_ids = (
            {int(d.entity_id) for d in discussions if d.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY}
            | {int(d.deal_journey_id) for d in discussions if d.deal_journey_id is not None}
            | {int(a.deal_journey_id) for a in activities_by_id.values() if a.deal_journey_id is not None}
        )
        contract_ids = {int(d.entity_id) for d in discussions if d.entity_type == InternalDiscussionEntityType.CONTRACT}
        contracts_by_id = (
            {
                int(c.id): c
                for c in db.query(Contract)
                .filter(
                    Contract.team_id == team_id,
                    Contract.id.in_(list(contract_ids)),
                    Contract.deleted_at.is_(None),
                )
                .all()
            }
            if contract_ids
            else {}
        )
        for c in contracts_by_id.values():
            if c.opportunity_id is not None:
                opp_ids.add(int(c.opportunity_id))
            if c.deal_journey_id is not None:
                journey_ids.add(int(c.deal_journey_id))

        opps_by_id = (
            {
                int(o.id): o
                for o in db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(list(opp_ids)))
                .all()
            }
            if opp_ids
            else {}
        )
        for o in opps_by_id.values():
            if o.deal_journey_id is not None:
                journey_ids.add(int(o.deal_journey_id))

        journey_filters = []
        if journey_ids:
            journey_filters.append(CustomerDealJourney.id.in_(list(journey_ids)))
        if opp_ids:
            journey_filters.append(CustomerDealJourney.primary_opportunity_id.in_(list(opp_ids)))
        journeys_by_id = (
            {
                int(j.id): j
                for j in db.query(CustomerDealJourney)
                .filter(CustomerDealJourney.team_id == team_id, or_(*journey_filters))
                .all()
            }
            if journey_filters
            else {}
        )
        journeys_by_primary_opp_id = {
            int(j.primary_opportunity_id): j
            for j in journeys_by_id.values()
            if j.primary_opportunity_id is not None
        }
        missing_primary_opp_ids = {
            int(j.primary_opportunity_id)
            for j in journeys_by_id.values()
            if j.primary_opportunity_id is not None and int(j.primary_opportunity_id) not in opps_by_id
        }
        if missing_primary_opp_ids:
            for o in (
                db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(list(missing_primary_opp_ids)))
                .all()
            ):
                opps_by_id[int(o.id)] = o
        active_collab_customer_ids = customer_member_crud.active_customer_ids(
            db, team_id, int(current_user.id), customer_ids
        )
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        team_ctx = self._load_team_users_context(db, team_id)

        from app.services.collaboration_note_ai_context import redact_financial_amounts

        items: list[DiscussionInboxItem] = []
        for notif in rows:
            source_kind = cast(
                "Literal['DISCUSSION', 'ACTIVITY_COMMENT', 'ACTIVITY_MENTION']",
                notif.source_kind or DiscussionNotificationSourceKind.DISCUSSION,
            )
            if notif.discussion_id is None and notif.source_activity_id is not None:
                activity = activities_by_id.get(int(notif.source_activity_id))
                if activity is None or activity.customer_id is None:
                    continue
                customer = customers_by_id.get(int(activity.customer_id))
                if customer is None:
                    continue
                is_collab = int(customer.id) in active_collab_customer_ids
                can_view_cust = self._can_view_customer(customer, int(current_user.id), current_perms, is_collab)
                journey = (
                    journeys_by_id.get(int(activity.deal_journey_id))
                    if activity.deal_journey_id is not None
                    else None
                )
                active_journey = (
                    journey if (journey is not None and journey.status != DealJourneyStatus.ARCHIVED) else None
                )
                open_target = (
                    DiscussionOpenTarget(
                        entity_type="CUSTOMER",
                        customer_public_id=str(customer.public_id),
                        journey_public_id=str(active_journey.public_id) if active_journey is not None else None,
                        activity_id=int(activity.id),
                    )
                    if can_view_cust
                    else None
                )
                actor_summary = self._build_user_summary(
                    int(notif.actor_user_id),
                    team_ctx.users_by_id,
                    customer.owner_id,
                    {},
                    team_ctx.role_names_by_user,
                    redacted=not can_view_cust,
                )
                raw_text = (activity.brief_summary or activity.summary or activity.source_content or "").strip()
                safe_text = raw_text if can_view_cust else redact_financial_amounts(raw_text)[0]
                synth_id = f"act_{int(activity.id)}"
                items.append(
                    DiscussionInboxItem(
                        notification_public_id=str(notif.public_id),
                        discussion_public_id=synth_id,
                        root_discussion_public_id=synth_id,
                        source_kind=DiscussionNotificationSourceKind.ACTIVITY_MENTION,
                        source_activity_id=int(activity.id),
                        notification_type=cast("DiscussionNotificationTypeLiteral", notif.notification_type),
                        access_mode="full" if can_view_cust else "redacted",
                        actor=actor_summary,
                        content_preview=_truncate_excerpt(safe_text, 180),
                        is_deleted=False,
                        customer_name=customer.account_name,
                        entity_type="CUSTOMER_ACTIVITY",
                        entity_type_label=ENTITY_TYPE_LABELS["CUSTOMER_ACTIVITY"],
                        source_badge=(
                            f"正式跟进 · {customer.account_name}" if can_view_cust else "客户跟进 · 脱敏摘要"
                        ),
                        action_label="去回复" if can_view_cust else "脱敏回复",
                        is_read=bool(notif.is_read),
                        created_time=notif.created_time,
                        open_target=open_target,
                    )
                )
                continue

            if notif.discussion_id is None or notif.root_discussion_id is None:
                continue
            disc = disc_by_id.get(int(notif.discussion_id))
            root = disc_by_id.get(int(notif.root_discussion_id))
            if disc is None or root is None:
                continue
            customer = customers_by_id.get(int(disc.customer_id))
            if customer is None:
                continue

            entity_type = cast("DiscussionEntityType", disc.entity_type)
            entity_type_label = ENTITY_TYPE_LABELS.get(entity_type, "单据")
            has_access, open_target, full_source_badge = self._evaluate_inbox_entry_access(
                entity_type=entity_type,
                entity_id=int(disc.entity_id),
                customer=customer,
                opps_by_id=opps_by_id,
                journeys_by_id=journeys_by_id,
                journeys_by_primary_opp_id=journeys_by_primary_opp_id,
                contracts_by_id=contracts_by_id,
                user_id=int(current_user.id),
                permission_codes=current_perms,
                active_collab_customer_ids=active_collab_customer_ids,
                activities_by_id=activities_by_id,
            )

            actor_summary = self._build_user_summary(
                int(notif.actor_user_id),
                team_ctx.users_by_id,
                customer.owner_id,
                {},
                team_ctx.role_names_by_user,
                redacted=not has_access,
            )
            is_deleted = disc.deleted_at is not None
            content_preview = _DELETED_PLACEHOLDER_TEXT if is_deleted else _truncate_excerpt(disc.content, 180)
            notif_type = cast("DiscussionNotificationTypeLiteral", notif.notification_type)

            if has_access:
                items.append(
                    DiscussionInboxItem(
                        notification_public_id=str(notif.public_id),
                        discussion_public_id=str(disc.public_id),
                        root_discussion_public_id=str(root.public_id),
                        source_kind=source_kind,
                        source_activity_id=(
                            int(disc.source_activity_id) if disc.source_activity_id is not None else None
                        ),
                        notification_type=notif_type,
                        access_mode="full",
                        actor=actor_summary,
                        content_preview=content_preview,
                        is_deleted=is_deleted,
                        customer_name=customer.account_name,
                        entity_type=entity_type,
                        entity_type_label=entity_type_label,
                        source_badge=full_source_badge,
                        action_label="去回复",
                        is_read=bool(notif.is_read),
                        created_time=notif.created_time,
                        open_target=open_target,
                    )
                )
            else:
                # Strict redaction: NO entity title, NO contract number, NO open_target IDs
                items.append(
                    DiscussionInboxItem(
                        notification_public_id=str(notif.public_id),
                        discussion_public_id=str(disc.public_id),
                        root_discussion_public_id=str(root.public_id),
                        source_kind=source_kind,
                        source_activity_id=(
                            int(disc.source_activity_id) if disc.source_activity_id is not None else None
                        ),
                        notification_type=notif_type,
                        access_mode="redacted",
                        actor=actor_summary,
                        content_preview=content_preview,
                        is_deleted=is_deleted,
                        customer_name=customer.account_name,
                        entity_type=entity_type,
                        entity_type_label=entity_type_label,
                        source_badge=f"{entity_type_label} · 脱敏摘要",
                        action_label="脱敏回复",
                        is_read=bool(notif.is_read),
                        created_time=notif.created_time,
                        open_target=None,
                    )
                )
        return DiscussionInboxListResponse(
            unread_count=unread_count,
            total_count=total,
            items=items,
        )

    def get_unread_count(self, db: Session, *, team_id: int, current_user: User) -> DiscussionUnreadCountResponse:
        return DiscussionUnreadCountResponse(
            unread_count=internal_discussion_crud.count_unread_notifications(db, team_id, int(current_user.id))
        )

    def mark_notification_read(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        notification_public_id: str,
    ) -> DiscussionMarkReadResponse:
        updated = internal_discussion_crud.mark_notification_read(
            db,
            team_id=team_id,
            recipient_user_id=int(current_user.id),
            public_id=notification_public_id,
        )
        db.commit()
        unread = internal_discussion_crud.count_unread_notifications(db, team_id, int(current_user.id))
        return DiscussionMarkReadResponse(updated=updated, unread_count=unread)

    def mark_all_read(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
    ) -> DiscussionMarkAllReadResponse:
        updated_count = internal_discussion_crud.mark_all_notifications_read(
            db,
            team_id=team_id,
            recipient_user_id=int(current_user.id),
        )
        db.commit()
        return DiscussionMarkAllReadResponse(updated_count=updated_count, unread_count=0)

    def resolve_discussion(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
        mark_read: bool = False,
    ) -> DiscussionResolveResponse:
        if public_id.startswith("act_"):
            return self._resolve_activity_mention(
                db,
                team_id=team_id,
                current_user=current_user,
                public_id=public_id,
                mark_read=mark_read,
            )
        disc = internal_discussion_crud.get_by_public_id(db, team_id, public_id)
        if disc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该讨论不存在或已被删除")
        root = (
            internal_discussion_crud.get_by_id(db, team_id, int(disc.parent_id))
            if disc.parent_id is not None
            else disc
        )
        if root is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该讨论不存在或已被删除")

        ctx = self._resolve_entity(db, team_id, root.entity_type, root.entity_id)
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        journey_primary_opp = self._journey_primary_opportunity(db, team_id, ctx)
        can_view_source, can_open_full, open_target, _ = self._resolve_open_target_for_context(
            ctx,
            journey_primary_opp=journey_primary_opp,
            user_id=int(current_user.id),
            permission_codes=current_perms,
            active_collaborator_ids=set(members_map),
        )

        if can_open_full and open_target is not None:
            if mark_read:
                internal_discussion_crud.mark_thread_notifications_read(
                    db,
                    team_id=team_id,
                    recipient_user_id=int(current_user.id),
                    root_discussion_id=int(root.id),
                )
                db.commit()
            return DiscussionResolveResponse(
                access_mode="full",
                discussion_public_id=str(disc.public_id),
                root_discussion_public_id=str(root.public_id),
                customer_name=ctx.customer.account_name,
                entity_type=ctx.entity_type,
                entity_type_label=ENTITY_TYPE_LABELS[ctx.entity_type],
                open_target=open_target,
                redacted_thread=None,
            )

        # No full timeline access (missing source OR destination permission): verify source access or thread entitlement
        if not can_view_source and not internal_discussion_crud.user_has_thread_entitlement(
            db,
            team_id=team_id,
            root_discussion_id=int(root.id),
            user_id=int(current_user.id),
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="没有查看该讨论的权限",
            )
        if mark_read:
            internal_discussion_crud.mark_thread_notifications_read(
                db,
                team_id=team_id,
                recipient_user_id=int(current_user.id),
                root_discussion_id=int(root.id),
            )
            db.commit()

        team_ctx = self._load_team_users_context(db, team_id)
        if (
            root.entity_type == InternalDiscussionEntityType.CUSTOMER_ACTIVITY
            and root.source_activity_id is not None
            and ctx.activity is not None
        ):
            synth_id = f"act_{int(ctx.activity.id)}"
            redacted_thread = self._build_redacted_activity_thread(
                db,
                team_id=team_id,
                ctx=ctx,
                current_user_id=int(current_user.id),
                team_ctx=team_ctx,
                target_public_id=str(disc.public_id),
            )
            return DiscussionResolveResponse(
                access_mode="redacted",
                discussion_public_id=str(disc.public_id),
                root_discussion_public_id=synth_id,
                customer_name=ctx.customer.account_name,
                entity_type="CUSTOMER_ACTIVITY",
                entity_type_label=ENTITY_TYPE_LABELS["CUSTOMER_ACTIVITY"],
                open_target=None,
                redacted_thread=redacted_thread,
            )
        redacted_thread = self._build_redacted_thread(
            db,
            team_id=team_id,
            ctx=ctx,
            root=root,
            target_public_id=str(disc.public_id),
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        return DiscussionResolveResponse(
            access_mode="redacted",
            discussion_public_id=str(disc.public_id),
            root_discussion_public_id=str(root.public_id),
            customer_name=ctx.customer.account_name,
            entity_type=ctx.entity_type,
            entity_type_label=ENTITY_TYPE_LABELS[ctx.entity_type],
            open_target=None,
            redacted_thread=redacted_thread,
        )

    def create_redacted_reply(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
        payload: RedactedReplyCreateRequest,
    ) -> RedactedReplyCreateResponse:
        if public_id.startswith("act_"):
            return self._create_redacted_activity_comment(
                db,
                team_id=team_id,
                current_user=current_user,
                public_id=public_id,
                payload=payload,
            )
        disc = internal_discussion_crud.get_by_public_id(db, team_id, public_id)
        if disc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该讨论不存在或已被删除")
        root = (
            internal_discussion_crud.get_by_id(db, team_id, int(disc.parent_id))
            if disc.parent_id is not None
            else disc
        )
        if root is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="该讨论不存在或已被删除")
        if root.deleted_at is not None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="主讨论已删除，无法继续回复")
        if (
            root.entity_type == InternalDiscussionEntityType.CUSTOMER_ACTIVITY
            and root.source_activity_id is not None
        ):
            return self._create_redacted_activity_comment(
                db,
                team_id=team_id,
                current_user=current_user,
                public_id=f"act_{int(root.source_activity_id)}",
                payload=payload,
            )
        ctx = self._resolve_entity(db, team_id, root.entity_type, root.entity_id)
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        journey_primary_opp = self._journey_primary_opportunity(db, team_id, ctx)
        can_view_source, can_open_full, _, _ = self._resolve_open_target_for_context(
            ctx,
            journey_primary_opp=journey_primary_opp,
            user_id=int(current_user.id),
            permission_codes=current_perms,
            active_collaborator_ids=set(members_map),
        )
        if not can_view_source and not internal_discussion_crud.user_has_thread_entitlement(
            db,
            team_id=team_id,
            root_discussion_id=int(root.id),
            user_id=int(current_user.id),
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权回复该讨论")

        team_ctx = self._load_team_users_context(db, team_id)
        if can_open_full:
            allowed_mention_ids = team_ctx.active_user_ids
            mention_error_detail = "只能 @ 同团队活跃成员"
        else:
            existing_replies = internal_discussion_crud.list_replies_by_parent_ids(db, team_id, [int(root.id)])
            notified_ids = internal_discussion_crud.list_thread_notified_user_ids(
                db,
                team_id=team_id,
                root_discussion_id=int(root.id),
            )
            allowed_mention_ids = {
                int(root.author_id),
                *(int(r.author_id) for r in existing_replies),
                *notified_ids,
            } & team_ctx.active_user_ids
            mention_error_detail = "脱敏回复仅支持 @ 本讨论已参与同事"
        mentioned_ids = self._validate_same_team_user_ids(
            payload.mentioned_user_ids,
            allowed_mention_ids,
            error_detail=mention_error_detail,
        )

        reply = internal_discussion_crud.create(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
            deal_journey_id=ctx.deal_journey_id,
            entity_type=ctx.entity_type,
            entity_id=ctx.entity_numeric_id,
            parent_id=int(root.id),
            author_id=int(current_user.id),
            content=payload.content,
            mentioned_user_ids=mentioned_ids,
        )

        recipient_types = self._compute_recipient_types(
            current_user_id=int(current_user.id),
            mentioned_ids=mentioned_ids,
            parent=root,
            active_team_user_ids=team_ctx.active_user_ids,
        )
        if recipient_types:
            internal_discussion_crud.create_notifications(
                db,
                team_id=team_id,
                discussion_id=int(reply.id),
                root_discussion_id=int(root.id),
                actor_user_id=int(current_user.id),
                recipient_types=recipient_types,
            )

        job_requests = self._enqueue_feishu_notifications(
            db,
            team_id=team_id,
            ctx=ctx,
            disc=reply,
            author=current_user,
            recipient_types=recipient_types,
            members_map=members_map,
            team_ctx=team_ctx,
        )

        internal_discussion_crud.mark_thread_notifications_read(
            db,
            team_id=team_id,
            recipient_user_id=int(current_user.id),
            root_discussion_id=int(root.id),
        )
        if root.source_activity_id is not None:
            internal_discussion_crud.mark_activity_notifications_read(
                db,
                team_id=team_id,
                recipient_user_id=int(current_user.id),
                source_activity_id=int(root.source_activity_id),
            )
        db.commit()
        db.refresh(reply)
        self._kick_jobs(job_requests)

        thread = self._build_redacted_thread(
            db,
            team_id=team_id,
            ctx=ctx,
            root=root,
            target_public_id=str(reply.public_id),
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        reply_entry = self._serialize_redacted_entry(
            row=reply,
            parent_public_id=str(root.public_id),
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        return RedactedReplyCreateResponse(reply=reply_entry, thread=thread)

    # ------------------------------------------------------------------
    # Internal serialization & notification dispatch helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_same_team_user_ids(
        raw_ids: Iterable[int],
        active_team_user_ids: set[int],
        *,
        error_detail: str,
    ) -> list[int]:
        deduped: list[int] = []
        seen: set[int] = set()
        for uid in raw_ids:
            uid_int = int(uid)
            if uid_int in seen:
                continue
            if uid_int not in active_team_user_ids:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_detail)
            seen.add(uid_int)
            deduped.append(uid_int)
        return deduped

    @staticmethod
    def _compute_recipient_types(
        *,
        current_user_id: int,
        mentioned_ids: list[int],
        parent: InternalDiscussion | None,
        active_team_user_ids: set[int],
    ) -> dict[int, str]:
        recipients: dict[int, str] = {}
        if (
            parent is not None
            and parent.deleted_at is None
            and int(parent.author_id) != current_user_id
            and int(parent.author_id) in active_team_user_ids
        ):
            recipients[int(parent.author_id)] = DiscussionNotificationType.REPLY
        for uid in mentioned_ids:
            if uid != current_user_id and uid in active_team_user_ids:
                recipients[uid] = DiscussionNotificationType.MENTION
        return recipients

    def _enqueue_feishu_notifications(
        self,
        db: Session,
        *,
        team_id: int,
        ctx: ResolvedEntityContext,
        disc: InternalDiscussion,
        author: User,
        recipient_types: dict[int, str],
        members_map: dict[int, CustomerMember],
        team_ctx: TeamUsersContext,
    ) -> list[OutboundNotificationJobRequest]:
        if not recipient_types:
            return []

        active_collab_ids = set(members_map)
        journey_primary_opp = self._journey_primary_opportunity(db, team_id, ctx)
        grouped: dict[tuple[str, str, str], list[int]] = {}
        for uid, notif_type in recipient_types.items():
            perms = team_ctx.perms_by_user.get(uid, frozenset())
            _, can_open_full, _, dest_label = self._resolve_open_target_for_context(
                ctx,
                journey_primary_opp=journey_primary_opp,
                user_id=uid,
                permission_codes=perms,
                active_collaborator_ids=active_collab_ids,
            )
            mode = "authorized" if can_open_full else "redacted"
            grouped.setdefault((mode, notif_type, dest_label), []).append(uid)

        author_roles = team_ctx.role_names_by_user.get(int(author.id), [])
        author_role_label = author_roles[0] if author_roles else ""
        entity_type_label = ENTITY_TYPE_LABELS[ctx.entity_type]
        excerpt = _truncate_excerpt(disc.content)
        deep_link_path = f"/discussions/open/{disc.public_id}"

        requests: list[OutboundNotificationJobRequest] = []
        for (mode, notif_type, dest_label), user_ids in grouped.items():
            if mode == "authorized":
                payload: dict[str, object] = {
                    "mode": "authorized",
                    "notification_type": notif_type,
                    "discussion_public_id": str(disc.public_id),
                    "author_name": author.name,
                    "author_role_label": author_role_label,
                    "entity_type": ctx.entity_type,
                    "entity_type_label": entity_type_label,
                    "entity_display": ctx.feishu_entity_display,
                    "customer_name": ctx.customer.account_name,
                    "destination_label": dest_label,
                    "content_excerpt": excerpt,
                    "deep_link_path": deep_link_path,
                }
            else:
                # Strict redaction: NEVER place entity_display / contract_number / amount in redacted job payload
                payload = {
                    "mode": "redacted",
                    "notification_type": notif_type,
                    "discussion_public_id": str(disc.public_id),
                    "author_name": author.name,
                    "author_role_label": author_role_label,
                    "entity_type": ctx.entity_type,
                    "entity_type_label": entity_type_label,
                    "customer_name": ctx.customer.account_name,
                    "scope_text": _feishu_scope_text_for(ctx.entity_type),
                    "content_excerpt": excerpt,
                    "deep_link_path": deep_link_path,
                }

            req = outbound_notification_job_service.enqueue_business_event(
                db,
                team_id=team_id,
                event_type=OutboundNotificationEventType.DISCUSSION_NOTIFY,
                business_type=ctx.entity_type,
                business_id=ctx.entity_numeric_id,
                recipient_user_ids=user_ids,
                actor_id=str(author.id),
                payload_json=payload,
                idempotency_key=f"{team_id}:discussion:{disc.public_id}:{mode}:{notif_type}",
                commit=False,
            )
            if req is not None:
                requests.append(req)
        return requests

    @staticmethod
    def _kick_jobs(requests: list[OutboundNotificationJobRequest]) -> None:
        for req in requests:
            outbound_notification_job_service.kick(req)

    def _serialize_discussion_item(
        self,
        *,
        row: InternalDiscussion,
        parent_public_id: str | None,
        customer_public_id: str,
        customer_owner_id: str | None,
        current_user_id: int,
        members_map: dict[int, CustomerMember],
        team_ctx: TeamUsersContext,
        entity_public_id: str,
        deal_journey_public_id: str | None,
        source_badge: DiscussionSourceBadge | None,
        replies: list[DiscussionItem],
    ) -> DiscussionItem:
        is_deleted = row.deleted_at is not None
        is_author = int(row.author_id) == current_user_id
        return DiscussionItem(
            public_id=str(row.public_id),
            parent_public_id=parent_public_id,
            entity_type=cast("DiscussionEntityType", row.entity_type),
            entity_id=entity_public_id,
            customer_public_id=customer_public_id,
            deal_journey_public_id=deal_journey_public_id,
            source_activity_id=int(row.source_activity_id) if row.source_activity_id is not None else None,
            source_badge=source_badge,
            author=self._build_user_summary(
                int(row.author_id),
                team_ctx.users_by_id,
                customer_owner_id,
                members_map,
                team_ctx.role_names_by_user,
            ),
            content="" if is_deleted else str(row.content),
            mentions=[] if is_deleted else self._build_mentions(row.mentioned_user_ids, team_ctx.users_by_id),
            is_deleted=is_deleted,
            is_edited=bool(row.edited_at is not None and not is_deleted),
            can_edit=is_author and not is_deleted,
            can_delete=is_author and not is_deleted,
            created_time=row.created_time,
            edited_at=None if is_deleted else row.edited_at,
            replies=replies,
        )

    def _serialize_redacted_entry(
        self,
        *,
        row: InternalDiscussion,
        parent_public_id: str | None,
        current_user_id: int,
        team_ctx: TeamUsersContext,
    ) -> RedactedDiscussionEntry:
        is_deleted = row.deleted_at is not None
        is_author = int(row.author_id) == current_user_id
        return RedactedDiscussionEntry(
            public_id=str(row.public_id),
            parent_public_id=parent_public_id,
            author=self._build_user_summary(
                int(row.author_id),
                team_ctx.users_by_id,
                None,
                {},
                team_ctx.role_names_by_user,
                redacted=True,
            ),
            content="" if is_deleted else str(row.content),
            mentions=[] if is_deleted else self._build_mentions(row.mentioned_user_ids, team_ctx.users_by_id),
            is_deleted=is_deleted,
            is_edited=bool(row.edited_at is not None and not is_deleted),
            can_edit=is_author and not is_deleted,
            can_delete=is_author and not is_deleted,
            created_time=row.created_time,
            edited_at=None if is_deleted else row.edited_at,
        )

    def _build_redacted_thread(
        self,
        db: Session,
        *,
        team_id: int,
        ctx: ResolvedEntityContext,
        root: InternalDiscussion,
        target_public_id: str,
        current_user_id: int,
        team_ctx: TeamUsersContext,
    ) -> RedactedDiscussionThreadResponse:
        reply_rows = internal_discussion_crud.list_replies_by_parent_ids(db, team_id, [int(root.id)])
        notified_ids = internal_discussion_crud.list_thread_notified_user_ids(
            db,
            team_id=team_id,
            root_discussion_id=int(root.id),
        )
        participant_ids: list[int] = []
        for candidate_uid in [int(root.author_id), *(int(r.author_id) for r in reply_rows), *sorted(notified_ids)]:
            if (
                candidate_uid != current_user_id
                and candidate_uid in team_ctx.active_user_ids
                and candidate_uid not in participant_ids
            ):
                participant_ids.append(candidate_uid)
        mention_candidates: list[RedactedMentionCandidate] = []
        for uid in participant_ids:
            user = team_ctx.users_by_id.get(uid)
            if user is None:
                continue
            roles = team_ctx.role_names_by_user.get(uid, [])
            mention_candidates.append(
                RedactedMentionCandidate(
                    user_id=uid,
                    name=user.name,
                    avatar_url=user.avatar_url,
                    role_subtitle=roles[0] if roles else "团队成员",
                )
            )

        return RedactedDiscussionThreadResponse(
            root_discussion_public_id=str(root.public_id),
            target_discussion_public_id=target_public_id,
            customer_name=ctx.customer.account_name,
            entity_type=ctx.entity_type,
            entity_type_label=ENTITY_TYPE_LABELS[ctx.entity_type],
            scope_notice=_scope_notice_for(ctx.entity_type),
            root=self._serialize_redacted_entry(
                row=root,
                parent_public_id=None,
                current_user_id=current_user_id,
                team_ctx=team_ctx,
            ),
            replies=[
                self._serialize_redacted_entry(
                    row=reply,
                    parent_public_id=str(root.public_id),
                    current_user_id=current_user_id,
                    team_ctx=team_ctx,
                )
                for reply in reply_rows
            ],
            mention_candidates=mention_candidates,
        )

    def _entity_public_id_map_for_rows(
        self,
        db: Session,
        team_id: int,
        roots: list[InternalDiscussion],
        ctx: ResolvedEntityContext,
    ) -> dict[tuple[str, int], str]:
        mapping: dict[tuple[str, int], str] = {
            (ctx.entity_type, ctx.entity_numeric_id): ctx.entity_public_id,
            (InternalDiscussionEntityType.CUSTOMER, int(ctx.customer.id)): str(ctx.customer.public_id),
        }
        opp_ids = [
            int(r.entity_id)
            for r in roots
            if r.entity_type == InternalDiscussionEntityType.OPPORTUNITY
            and (r.entity_type, int(r.entity_id)) not in mapping
        ]
        if opp_ids:
            for o in db.query(Opportunity.id, Opportunity.public_id).filter(
                Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids)
            ):
                mapping[(InternalDiscussionEntityType.OPPORTUNITY, int(o.id))] = str(o.public_id)
        for r in roots:
            if r.entity_type == InternalDiscussionEntityType.CONTRACT:
                mapping[(InternalDiscussionEntityType.CONTRACT, int(r.entity_id))] = str(r.entity_id)
        return mapping

    def _journey_public_id_map(
        self, db: Session, team_id: int, journey_ids: list[int]
    ) -> dict[int, str]:
        unique_ids = list({int(jid) for jid in journey_ids})
        if not unique_ids:
            return {}
        rows = (
            db.query(CustomerDealJourney.id, CustomerDealJourney.public_id)
            .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(unique_ids))
            .all()
        )
        return {int(row.id): str(row.public_id) for row in rows}

    def serialize_timeline_discussion_items(
        self,
        db: Session,
        *,
        team_id: int,
        customer: Customer,
        current_user_id: int,
        roots: list[InternalDiscussion],
        members_map: dict[int, CustomerMember],
        journeys_by_id: dict[int, CustomerDealJourney],
        opps_by_id: dict[int, Opportunity],
        contracts_by_id: dict[int, Contract],
        opp_journey_id_by_opp_id: dict[int, int | None],
        contract_journey_id_by_contract_id: dict[int, int | None],
        locked_journey_id: int | None = None,
    ) -> dict[int, tuple[DiscussionItem, CustomerDealJourney | None]]:
        if not roots:
            return {}
        replies = internal_discussion_crud.list_replies_by_parent_ids(
            db, team_id, [int(r.id) for r in roots]
        )
        replies_by_parent: dict[int, list[InternalDiscussion]] = {}
        for reply in replies:
            if reply.parent_id is not None:
                replies_by_parent.setdefault(int(reply.parent_id), []).append(reply)
        team_ctx = self._load_team_users_context(db, team_id)
        customer_public_id = str(customer.public_id)
        result: dict[int, tuple[DiscussionItem, CustomerDealJourney | None]] = {}

        for root in roots:
            entity_public_id = customer_public_id
            linked_journey_id: int | None = None
            source_badge: DiscussionSourceBadge | None = None

            if root.entity_type == InternalDiscussionEntityType.CUSTOMER:
                entity_public_id = customer_public_id
            elif root.entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
                journey = journeys_by_id.get(int(root.entity_id))
                if journey is not None:
                    entity_public_id = str(journey.public_id)
                    linked_journey_id = int(journey.id)
                    short_label = (
                        "本旅程"
                        if locked_journey_id is not None and int(journey.id) == locked_journey_id
                        else str(journey.name)
                    )
                    source_badge = DiscussionSourceBadge(
                        entity_type="DEAL_JOURNEY",
                        entity_id=entity_public_id,
                        label=f"旅程 · {journey.name}",
                        short_label=short_label,
                    )
                else:
                    entity_public_id = str(root.entity_id)
            elif root.entity_type == InternalDiscussionEntityType.OPPORTUNITY:
                opp = opps_by_id.get(int(root.entity_id))
                if opp is not None:
                    entity_public_id = str(opp.public_id)
                    linked_journey_id = opp_journey_id_by_opp_id.get(int(opp.id))
                    source_badge = DiscussionSourceBadge(
                        entity_type="OPPORTUNITY",
                        entity_id=entity_public_id,
                        label=f"商机 {opp.opportunity_number} · {opp.opportunity_name}",
                        short_label=f"历史来源：商机 {opp.opportunity_number}",
                    )
                else:
                    entity_public_id = str(root.entity_id)
            elif root.entity_type == InternalDiscussionEntityType.CONTRACT:
                contract = contracts_by_id.get(int(root.entity_id))
                if contract is not None:
                    entity_public_id = str(contract.id)
                    linked_journey_id = contract_journey_id_by_contract_id.get(int(contract.id))
                    source_badge = DiscussionSourceBadge(
                        entity_type="CONTRACT",
                        entity_id=entity_public_id,
                        label=f"合同 {contract.contract_number} · {contract.contract_name}",
                        short_label=f"历史来源：合同 {contract.contract_number}",
                    )
                else:
                    entity_public_id = str(root.entity_id)

            if linked_journey_id is None and root.deal_journey_id is not None:
                candidate_jid = int(root.deal_journey_id)
                if candidate_jid in journeys_by_id:
                    linked_journey_id = candidate_jid
            linked_journey = journeys_by_id.get(linked_journey_id) if linked_journey_id is not None else None
            deal_journey_public_id = str(linked_journey.public_id) if linked_journey is not None else None

            serialized = self._serialize_discussion_item(
                row=root,
                parent_public_id=None,
                customer_public_id=customer_public_id,
                customer_owner_id=customer.owner_id,
                current_user_id=current_user_id,
                members_map=members_map,
                team_ctx=team_ctx,
                entity_public_id=entity_public_id,
                deal_journey_public_id=deal_journey_public_id,
                source_badge=source_badge,
                replies=[
                    self._serialize_discussion_item(
                        row=reply,
                        parent_public_id=str(root.public_id),
                        customer_public_id=customer_public_id,
                        customer_owner_id=customer.owner_id,
                        current_user_id=current_user_id,
                        members_map=members_map,
                        team_ctx=team_ctx,
                        entity_public_id=entity_public_id,
                        deal_journey_public_id=deal_journey_public_id,
                        source_badge=None,
                        replies=[],
                    )
                    for reply in replies_by_parent.get(int(root.id), [])
                ],
            )
            result[int(root.id)] = (serialized, linked_journey)
        return result

    def _evaluate_inbox_entry_access(
        self,
        *,
        entity_type: DiscussionEntityType,
        entity_id: int,
        customer: Customer,
        opps_by_id: dict[int, Opportunity],
        journeys_by_id: dict[int, CustomerDealJourney],
        journeys_by_primary_opp_id: dict[int, CustomerDealJourney],
        contracts_by_id: dict[int, Contract],
        user_id: int,
        permission_codes: frozenset[str],
        active_collab_customer_ids: set[int],
        activities_by_id: dict[int, CustomerActivity] | None = None,
    ) -> tuple[bool, DiscussionOpenTarget | None, str]:
        is_collab = int(customer.id) in active_collab_customer_ids
        uid_str = str(user_id)
        journey: CustomerDealJourney | None = None
        opp: Opportunity | None = None
        contract: Contract | None = None
        activity_id_ref: int | None = None
        full_source_badge = ""

        if entity_type == InternalDiscussionEntityType.CUSTOMER_ACTIVITY:
            can_view_source = self._can_view_customer(customer, user_id, permission_codes, is_collab)
            if not can_view_source:
                return False, None, ""
            act = (activities_by_id or {}).get(entity_id)
            activity_id_ref = entity_id
            if act is not None and act.deal_journey_id is not None:
                journey = journeys_by_id.get(int(act.deal_journey_id))
            full_source_badge = f"跟进评论 · {customer.account_name}"
        elif entity_type == InternalDiscussionEntityType.CUSTOMER:
            can_view_source = self._can_view_customer(customer, user_id, permission_codes, is_collab)
            if not can_view_source:
                return False, None, ""
            full_source_badge = f"客户 · {customer.account_name}"
        elif entity_type == InternalDiscussionEntityType.OPPORTUNITY:
            opp = opps_by_id.get(entity_id)
            if opp is None:
                return False, None, ""
            can_view_source = (
                "opportunity:view:all" in permission_codes
                or is_collab
                or ("opportunity:view:own" in permission_codes and opp.owner_id == uid_str)
            )
            if not can_view_source:
                return False, None, ""
            if opp.deal_journey_id is not None:
                journey = journeys_by_id.get(int(opp.deal_journey_id))
            if journey is None:
                journey = journeys_by_primary_opp_id.get(int(opp.id))
            full_source_badge = f"商机 · {opp.opportunity_name}"
        elif entity_type == InternalDiscussionEntityType.DEAL_JOURNEY:
            journey = journeys_by_id.get(entity_id)
            if journey is None:
                return False, None, ""
            primary_opp = (
                opps_by_id.get(int(journey.primary_opportunity_id))
                if journey.primary_opportunity_id is not None
                else None
            )
            opp = primary_opp
            can_view_source = (
                bool(permission_codes & JOURNEY_TEAM_WIDE_PERMISSIONS)
                or is_collab
                or ("customer:view:own" in permission_codes and customer.owner_id == uid_str)
                or (
                    "opportunity:view:own" in permission_codes
                    and primary_opp is not None
                    and primary_opp.owner_id == uid_str
                )
            )
            if not can_view_source:
                return False, None, ""
            full_source_badge = f"旅程 · {journey.name}"
        else:
            # CONTRACT
            contract = contracts_by_id.get(entity_id)
            if contract is None:
                return False, None, ""
            can_view_source = (
                "contract:view:all" in permission_codes
                or is_collab
                or ("contract:view:own" in permission_codes and contract.owner_id == uid_str)
            )
            if not can_view_source:
                return False, None, ""
            if contract.opportunity_id is not None:
                opp = opps_by_id.get(int(contract.opportunity_id))
            if contract.deal_journey_id is not None:
                journey = journeys_by_id.get(int(contract.deal_journey_id))
            if journey is None and opp is not None:
                if opp.deal_journey_id is not None:
                    journey = journeys_by_id.get(int(opp.deal_journey_id))
                if journey is None:
                    journey = journeys_by_primary_opp_id.get(int(opp.id))
            full_source_badge = f"合同 · {contract.contract_number}"

        journey_primary_opp = (
            opps_by_id.get(int(journey.primary_opportunity_id))
            if journey is not None and journey.primary_opportunity_id is not None
            else None
        )
        can_open_dest, open_target, _ = self._resolve_destination_open_target(
            customer=customer,
            journey=journey,
            journey_primary_opp=journey_primary_opp,
            opportunity=opp,
            contract=contract,
            user_id=user_id,
            permission_codes=permission_codes,
            is_collab=is_collab,
            activity_id=activity_id_ref,
        )
        if not can_open_dest or open_target is None:
            return False, None, ""
        return True, open_target, full_source_badge

    def _resolve_activity_mention(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
        mark_read: bool,
    ) -> DiscussionResolveResponse:
        ctx = self._resolve_entity(db, team_id, InternalDiscussionEntityType.CUSTOMER_ACTIVITY, public_id)
        assert ctx.activity is not None
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        can_view_source, can_open_full, open_target, _ = self._resolve_open_target_for_context(
            ctx,
            journey_primary_opp=None,
            user_id=int(current_user.id),
            permission_codes=current_perms,
            active_collaborator_ids=set(members_map),
        )
        synth_id = f"act_{int(ctx.activity.id)}"
        if can_open_full and open_target is not None:
            if mark_read:
                internal_discussion_crud.mark_activity_notifications_read(
                    db,
                    team_id=team_id,
                    recipient_user_id=int(current_user.id),
                    source_activity_id=int(ctx.activity.id),
                )
                db.commit()
            return DiscussionResolveResponse(
                access_mode="full",
                discussion_public_id=synth_id,
                root_discussion_public_id=synth_id,
                customer_name=ctx.customer.account_name,
                entity_type="CUSTOMER_ACTIVITY",
                entity_type_label=ENTITY_TYPE_LABELS["CUSTOMER_ACTIVITY"],
                open_target=open_target,
                redacted_thread=None,
            )
        if not can_view_source and not internal_discussion_crud.user_has_activity_entitlement(
            db,
            team_id=team_id,
            source_activity_id=int(ctx.activity.id),
            user_id=int(current_user.id),
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="没有查看该动态提醒的权限")
        if mark_read:
            internal_discussion_crud.mark_activity_notifications_read(
                db,
                team_id=team_id,
                recipient_user_id=int(current_user.id),
                source_activity_id=int(ctx.activity.id),
            )
            db.commit()
        team_ctx = self._load_team_users_context(db, team_id)
        redacted_thread = self._build_redacted_activity_thread(
            db,
            team_id=team_id,
            ctx=ctx,
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        return DiscussionResolveResponse(
            access_mode="redacted",
            discussion_public_id=synth_id,
            root_discussion_public_id=synth_id,
            customer_name=ctx.customer.account_name,
            entity_type="CUSTOMER_ACTIVITY",
            entity_type_label=ENTITY_TYPE_LABELS["CUSTOMER_ACTIVITY"],
            open_target=None,
            redacted_thread=redacted_thread,
        )

    def _build_redacted_activity_thread(
        self,
        db: Session,
        *,
        team_id: int,
        ctx: ResolvedEntityContext,
        current_user_id: int,
        team_ctx: TeamUsersContext,
        target_public_id: str | None = None,
    ) -> RedactedDiscussionThreadResponse:
        from app.services.collaboration_note_ai_context import redact_financial_amounts

        assert ctx.activity is not None
        synth_id = f"act_{int(ctx.activity.id)}"
        creator_uid = int(ctx.activity.creator_id) if str(ctx.activity.creator_id).isdigit() else 0
        raw_text = (ctx.activity.summary or ctx.activity.source_content or "").strip()
        safe_text, _ = redact_financial_amounts(raw_text)
        root_entry = RedactedDiscussionEntry(
            public_id=synth_id,
            parent_public_id=None,
            author=self._build_user_summary(
                creator_uid,
                team_ctx.users_by_id,
                None,
                {},
                team_ctx.role_names_by_user,
                redacted=True,
            ),
            content=_truncate_excerpt(safe_text, 400),
            mentions=self._build_mentions(list(ctx.activity.mentioned_user_ids or []), team_ctx.users_by_id),
            is_deleted=False,
            is_edited=False,
            can_edit=False,
            can_delete=False,
            created_time=ctx.activity.occurred_at or ctx.activity.created_time,
            edited_at=None,
        )
        comments = internal_discussion_crud.list_by_source_activity_ids(db, team_id, [int(ctx.activity.id)])
        reply_entries = [
            self._serialize_redacted_entry(
                row=c,
                parent_public_id=synth_id,
                current_user_id=current_user_id,
                team_ctx=team_ctx,
            )
            for c in comments
        ]
        participant_ids = (
            ({creator_uid} if creator_uid > 0 else set())
            | {int(uid) for uid in (ctx.activity.mentioned_user_ids or []) if int(uid) > 0}
            | {int(c.author_id) for c in comments}
        ) & team_ctx.active_user_ids
        candidates = [
            RedactedMentionCandidate(
                user_id=uid,
                name=str(team_ctx.users_by_id[uid].name or ""),
                avatar_url=team_ctx.users_by_id[uid].avatar_url,
                role_subtitle=" · ".join(team_ctx.role_names_by_user.get(uid, [])) or "团队成员",
            )
            for uid in sorted(participant_ids)
            if uid != current_user_id and uid in team_ctx.users_by_id
        ]
        return RedactedDiscussionThreadResponse(
            root_discussion_public_id=synth_id,
            target_discussion_public_id=target_public_id or synth_id,
            customer_name=ctx.customer.account_name,
            entity_type="CUSTOMER_ACTIVITY",
            entity_type_label=ENTITY_TYPE_LABELS["CUSTOMER_ACTIVITY"],
            scope_notice="仅展示已脱敏的跟进摘要与内部评论，不显示客户完整档案或任何报价金额。",
            root=root_entry,
            replies=reply_entries,
            mention_candidates=candidates,
        )

    def _create_redacted_activity_comment(
        self,
        db: Session,
        *,
        team_id: int,
        current_user: User,
        public_id: str,
        payload: RedactedReplyCreateRequest,
    ) -> RedactedReplyCreateResponse:
        ctx = self._resolve_entity(db, team_id, InternalDiscussionEntityType.CUSTOMER_ACTIVITY, public_id)
        assert ctx.activity is not None
        current_perms = self._user_permission_codes(db, int(current_user.id), team_id)
        members_map = self._active_customer_members_map(db, team_id, int(ctx.customer.id))
        can_view_source, can_open_full, _, _ = self._resolve_open_target_for_context(
            ctx,
            journey_primary_opp=None,
            user_id=int(current_user.id),
            permission_codes=current_perms,
            active_collaborator_ids=set(members_map),
        )
        if not can_view_source and not internal_discussion_crud.user_has_activity_entitlement(
            db,
            team_id=team_id,
            source_activity_id=int(ctx.activity.id),
            user_id=int(current_user.id),
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="无权回复该动态提醒")
        team_ctx = self._load_team_users_context(db, team_id)
        creator_uid = int(ctx.activity.creator_id) if str(ctx.activity.creator_id).isdigit() else 0
        existing_comments = internal_discussion_crud.list_by_source_activity_ids(db, team_id, [int(ctx.activity.id)])
        if can_open_full:
            allowed_mention_ids = team_ctx.active_user_ids
            mention_error_detail = "只能 @ 同团队活跃成员"
        else:
            allowed_mention_ids = (
                ({creator_uid} if creator_uid > 0 else set())
                | {int(uid) for uid in (ctx.activity.mentioned_user_ids or []) if int(uid) > 0}
                | {int(c.author_id) for c in existing_comments}
            ) & team_ctx.active_user_ids
            mention_error_detail = "脱敏回复仅支持 @ 本动态已参与同事"
        mentioned_ids = self._validate_same_team_user_ids(
            payload.mentioned_user_ids,
            allowed_mention_ids,
            error_detail=mention_error_detail,
        )
        comment = internal_discussion_crud.create(
            db,
            team_id=team_id,
            customer_id=int(ctx.customer.id),
            deal_journey_id=ctx.deal_journey_id,
            entity_type="CUSTOMER_ACTIVITY",
            entity_id=int(ctx.activity.id),
            source_activity_id=int(ctx.activity.id),
            parent_id=None,
            author_id=int(current_user.id),
            content=payload.content,
            mentioned_user_ids=mentioned_ids,
        )
        recipient_types: dict[int, str] = {}
        for uid in mentioned_ids:
            if uid != int(current_user.id) and uid in team_ctx.active_user_ids:
                recipient_types[uid] = DiscussionNotificationType.MENTION
        if (
            creator_uid > 0
            and creator_uid != int(current_user.id)
            and creator_uid in team_ctx.active_user_ids
            and creator_uid not in recipient_types
        ):
            recipient_types[creator_uid] = DiscussionNotificationType.REPLY
        if recipient_types:
            internal_discussion_crud.create_notifications(
                db,
                team_id=team_id,
                discussion_id=int(comment.id),
                root_discussion_id=int(comment.id),
                actor_user_id=int(current_user.id),
                recipient_types=recipient_types,
                source_kind=DiscussionNotificationSourceKind.ACTIVITY_COMMENT,
                source_activity_id=int(ctx.activity.id),
            )
        job_requests = self._enqueue_feishu_notifications(
            db,
            team_id=team_id,
            ctx=ctx,
            disc=comment,
            author=current_user,
            recipient_types=recipient_types,
            members_map=members_map,
            team_ctx=team_ctx,
        )
        internal_discussion_crud.mark_activity_notifications_read(
            db,
            team_id=team_id,
            recipient_user_id=int(current_user.id),
            source_activity_id=int(ctx.activity.id),
        )
        db.commit()
        db.refresh(comment)
        self._kick_jobs(job_requests)
        thread = self._build_redacted_activity_thread(
            db,
            team_id=team_id,
            ctx=ctx,
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        reply_entry = self._serialize_redacted_entry(
            row=comment,
            parent_public_id=f"act_{int(ctx.activity.id)}",
            current_user_id=int(current_user.id),
            team_ctx=team_ctx,
        )
        return RedactedReplyCreateResponse(reply=reply_entry, thread=thread)

    def serialize_activity_comments(
        self,
        db: Session,
        *,
        team_id: int,
        customer: Customer,
        current_user_id: int,
        activity_ids: list[int],
        members_map: dict[int, CustomerMember],
    ) -> dict[int, list[DiscussionItem]]:
        """Batch-serialize single-level internal comments mounted under formal activities."""
        if not activity_ids:
            return {}
        rows = internal_discussion_crud.list_by_source_activity_ids(db, team_id, activity_ids)
        if not rows:
            return {}
        team_ctx = self._load_team_users_context(db, team_id)
        grouped: dict[int, list[DiscussionItem]] = {}
        for row in rows:
            if row.source_activity_id is None:
                continue
            aid = int(row.source_activity_id)
            grouped.setdefault(aid, []).append(
                self._serialize_discussion_item(
                    row=row,
                    parent_public_id=None,
                    customer_public_id=str(customer.public_id),
                    customer_owner_id=customer.owner_id,
                    current_user_id=current_user_id,
                    members_map=members_map,
                    team_ctx=team_ctx,
                    entity_public_id=str(aid),
                    deal_journey_public_id=None,
                    source_badge=None,
                    replies=[],
                )
            )
        return grouped
internal_discussion_service = InternalDiscussionService()
