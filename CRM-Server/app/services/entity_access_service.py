"""Unified 6-entity access resolution, assignee grouping, masking, and invalidation checks (CRM-319)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import or_

from app.constants.approval_phase import ApprovalPhase
from app.crud.customer_member import ACCESS_LEVEL_RANK
from app.crud.permission import permission_crud
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.invoice import InvoiceApplication, InvoiceApplicationStatus
from app.models.lead import Lead, LeadStatus
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentPlanStatus
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.sales_commitment import (
    FollowUpTask,
    FollowUpTaskLinkedEntityType,
    FollowUpTaskReminderSuppressedReason,
)
from app.models.team import UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import CATALOG_CODES

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from sqlalchemy.orm import Session


_VIEW_ACCESS_LEVELS = tuple(
    level for level, rank in ACCESS_LEVEL_RANK.items() if rank >= ACCESS_LEVEL_RANK["VIEW"]
)

ENTITY_TYPE_LABELS: dict[str, str] = {
    FollowUpTaskLinkedEntityType.LEAD: "线索",
    FollowUpTaskLinkedEntityType.CUSTOMER: "客户",
    FollowUpTaskLinkedEntityType.OPPORTUNITY: "商机",
    FollowUpTaskLinkedEntityType.CONTRACT: "合同",
    FollowUpTaskLinkedEntityType.PAYMENT_PLAN: "回款",
    FollowUpTaskLinkedEntityType.INVOICE: "发票",
    FollowUpTaskLinkedEntityType.DEAL_JOURNEY: "旅程",
}

ENTITY_TYPE_FULL_LABELS: dict[str, str] = {
    FollowUpTaskLinkedEntityType.LEAD: "线索",
    FollowUpTaskLinkedEntityType.CUSTOMER: "客户",
    FollowUpTaskLinkedEntityType.OPPORTUNITY: "商机",
    FollowUpTaskLinkedEntityType.CONTRACT: "合同",
    FollowUpTaskLinkedEntityType.PAYMENT_PLAN: "回款计划",
    FollowUpTaskLinkedEntityType.INVOICE: "发票",
    FollowUpTaskLinkedEntityType.DEAL_JOURNEY: "业务旅程",
}

INVALIDATION_WARNING_LABELS: dict[str, str] = {
    FollowUpTaskReminderSuppressedReason.ENTITY_REJECTED: "原单据审批已驳回",
    FollowUpTaskReminderSuppressedReason.ENTITY_REVOKED: "原合同已撤销",
    FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED: "原单据已作废",
    FollowUpTaskReminderSuppressedReason.ENTITY_LOST: "原商机已输单",
    FollowUpTaskReminderSuppressedReason.ENTITY_DELETED: "原单据已删除",
}

MASKED_ACCESS_TAG = "脱敏摘要 · 不露金额"


@dataclass(frozen=True)
class ResolvedEntityContext:
    entity_type: str
    entity_id: int
    canonical_id: str
    public_id: str | None
    customer_id: int | None
    customer_public_id: str | None
    customer_name: str
    deal_journey_id: int | None
    number: str | None
    title: str
    owner_id: str | None
    customer_owner_id: str | None
    primary_opportunity_owner_id: str | None
    invalidation_reason: str | None
    deleted: bool = False

    @property
    def entity_type_label(self) -> str:
        return ENTITY_TYPE_LABELS.get(self.entity_type, "单据")

    @property
    def entity_type_full_label(self) -> str:
        return ENTITY_TYPE_FULL_LABELS.get(self.entity_type, "单据")

    @property
    def status_warning(self) -> str | None:
        if self.invalidation_reason is None:
            return None
        return INVALIDATION_WARNING_LABELS.get(self.invalidation_reason, "原单据已失效")

    @property
    def authorized_display_label(self) -> str:
        if self.entity_type == FollowUpTaskLinkedEntityType.CUSTOMER:
            return self.customer_name or self.title
        if self.entity_type in {
            FollowUpTaskLinkedEntityType.CONTRACT,
            FollowUpTaskLinkedEntityType.INVOICE,
            FollowUpTaskLinkedEntityType.PAYMENT_PLAN,
        }:
            if self.number and self.customer_name:
                return f"{self.number} · {self.customer_name}"
            return self.number or self.title or self.customer_name
        return self.title or self.customer_name

    @property
    def masked_display_label(self) -> str:
        return self.customer_name or self.entity_type_label


@dataclass(frozen=True)
class JourneyChainEntityIds:
    journey_id: int
    journey_public_id: str
    customer_id: int
    opportunity_ids: frozenset[int]
    contract_ids: frozenset[int]
    payment_plan_ids: frozenset[int]
    invoice_ids: frozenset[int]


def _normalize_entity_type(entity_type: str) -> str:
    normalized = str(entity_type or "").strip().upper()
    if normalized not in FollowUpTaskLinkedEntityType.ALL:
        raise ValueError(f"不支持的单据类型: {entity_type}")
    return normalized


def _parse_int_id(value: str | int) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    text = str(value).strip()
    if text.isdigit():
        parsed = int(text)
        return parsed if parsed > 0 else None
    return None


def _can_view_context(
    context: ResolvedEntityContext,
    *,
    user_id: int,
    permission_codes: Collection[str],
    is_customer_collaborator: bool,
) -> bool:
    if context.deleted:
        return False
    uid = str(user_id)
    et = context.entity_type

    if et == FollowUpTaskLinkedEntityType.LEAD:
        if "lead:view:all" in permission_codes:
            return True
        return "lead:view:own" in permission_codes and context.owner_id == uid

    if et == FollowUpTaskLinkedEntityType.CUSTOMER:
        if "customer:view:all" in permission_codes:
            return True
        if is_customer_collaborator:
            return True
        return "customer:view:own" in permission_codes and context.customer_owner_id == uid

    if et == FollowUpTaskLinkedEntityType.OPPORTUNITY:
        if "opportunity:view:all" in permission_codes:
            return True
        if is_customer_collaborator:
            return True
        return "opportunity:view:own" in permission_codes and context.owner_id == uid

    if et == FollowUpTaskLinkedEntityType.CONTRACT:
        if "contract:view:all" in permission_codes:
            return True
        if "contract:view:own" in permission_codes and context.owner_id == uid:
            return True
        return is_customer_collaborator

    if et == FollowUpTaskLinkedEntityType.PAYMENT_PLAN:
        if "payment:view:all" in permission_codes:
            return True
        return "payment:view:own" in permission_codes and context.owner_id == uid

    if et == FollowUpTaskLinkedEntityType.INVOICE:
        if "invoice:view:all" in permission_codes:
            return True
        return "invoice:view:own" in permission_codes and context.owner_id == uid

    if et == FollowUpTaskLinkedEntityType.DEAL_JOURNEY:
        if "customer:view:all" in permission_codes or "opportunity:view:all" in permission_codes:
            return True
        if is_customer_collaborator:
            return True
        if "customer:view:own" in permission_codes and context.customer_owner_id == uid:
            return True
        return (
            "opportunity:view:own" in permission_codes
            and context.primary_opportunity_owner_id is not None
            and context.primary_opportunity_owner_id == uid
        )

    return False


def _contract_invalidation(contract: Contract | None) -> str | None:
    if contract is None or contract.deleted_at is not None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if contract.status == ContractStatus.REVOKED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_REVOKED
    if contract.status == ContractStatus.TERMINATED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
    if str(contract.approval_phase or "").lower() == ApprovalPhase.REJECTED.value:
        return FollowUpTaskReminderSuppressedReason.ENTITY_REJECTED
    return None


def _opportunity_invalidation(opportunity: Opportunity | None) -> str | None:
    if opportunity is None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if opportunity.status == OpportunityStatus.LOST.value:
        return FollowUpTaskReminderSuppressedReason.ENTITY_LOST
    if str(opportunity.approval_phase or "").lower() == ApprovalPhase.REJECTED.value:
        return FollowUpTaskReminderSuppressedReason.ENTITY_REJECTED
    return None


def _payment_plan_invalidation(plan: PaymentPlan | None, contract: Contract | None) -> str | None:
    if plan is None or contract is None or contract.deleted_at is not None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if plan.status == PaymentPlanStatus.INVALIDATED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
    if contract.status == ContractStatus.REVOKED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_REVOKED
    if contract.status == ContractStatus.TERMINATED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
    return None


def _invoice_invalidation(invoice: InvoiceApplication | None, contract: Contract | None) -> str | None:
    if invoice is None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if (
        invoice.status == InvoiceApplicationStatus.REJECTED
        or str(invoice.approval_phase or "").lower() == ApprovalPhase.REJECTED.value
    ):
        return FollowUpTaskReminderSuppressedReason.ENTITY_REJECTED
    if contract is not None and contract.deleted_at is not None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if contract is not None and contract.status == ContractStatus.REVOKED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_REVOKED
    return None


def _journey_invalidation(journey: CustomerDealJourney | None) -> str | None:
    if journey is None:
        return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
    if journey.status == DealJourneyStatus.ARCHIVED:
        return FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
    if journey.status == DealJourneyStatus.LOST:
        return FollowUpTaskReminderSuppressedReason.ENTITY_LOST
    return None


class EntityAccessService:
    """Single source of truth for 6-entity lookup, visibility checks, masking, and invalidation."""

    def resolve_entity(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: str,
        entity_identifier: str | int,
        include_deleted: bool = False,
    ) -> ResolvedEntityContext | None:
        et = _normalize_entity_type(entity_type)
        int_id = _parse_int_id(entity_identifier)
        str_id = str(entity_identifier).strip()
        if et == FollowUpTaskLinkedEntityType.LEAD:
            lead_q = db.query(Lead).filter(Lead.team_id == team_id)
            lead = (
                lead_q.filter(Lead.id == int_id).first()
                if int_id is not None
                else lead_q.filter(Lead.public_id == str_id).first()
            )
            if lead is None:
                return None
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(lead.id),
                canonical_id=str(lead.public_id),
                public_id=str(lead.public_id),
                customer_id=None,
                customer_public_id=None,
                customer_name="",
                deal_journey_id=None,
                number=None,
                title=str(lead.lead_name or ""),
                owner_id=str(lead.owner_id) if lead.owner_id else None,
                customer_owner_id=None,
                primary_opportunity_owner_id=None,
                invalidation_reason=(
                    FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
                    if lead.status == LeadStatus.INVALID
                    else None
                ),
                deleted=False,
            )


        if et == FollowUpTaskLinkedEntityType.CUSTOMER:
            q = db.query(Customer).filter(Customer.team_id == team_id)
            customer = (
                q.filter(Customer.id == int_id).first()
                if int_id is not None
                else q.filter(Customer.public_id == str_id).first()
            )
            if customer is None:
                return None
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(customer.id),
                canonical_id=str(customer.public_id),
                public_id=str(customer.public_id),
                customer_id=int(customer.id),
                customer_public_id=str(customer.public_id),
                customer_name=str(customer.account_name or ""),
                deal_journey_id=None,
                number=None,
                title=str(customer.account_name or ""),
                owner_id=str(customer.owner_id) if customer.owner_id else None,
                customer_owner_id=str(customer.owner_id) if customer.owner_id else None,
                primary_opportunity_owner_id=None,
                invalidation_reason=None,
                deleted=False,
            )

        if et == FollowUpTaskLinkedEntityType.OPPORTUNITY:
            q = db.query(Opportunity).filter(Opportunity.team_id == team_id)
            opp = (
                q.filter(Opportunity.id == int_id).first()
                if int_id is not None
                else q.filter(Opportunity.public_id == str_id).first()
            )
            if opp is None:
                return None
            customer = db.query(Customer).filter(Customer.team_id == team_id, Customer.id == opp.customer_id).first()
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(opp.id),
                canonical_id=str(opp.public_id),
                public_id=str(opp.public_id),
                customer_id=int(opp.customer_id),
                customer_public_id=str(customer.public_id) if customer else None,
                customer_name=str(customer.account_name or "") if customer else "",
                deal_journey_id=int(opp.deal_journey_id) if opp.deal_journey_id is not None else None,
                number=str(opp.opportunity_number or "") or None,
                title=str(opp.opportunity_name or ""),
                owner_id=str(opp.owner_id) if opp.owner_id else None,
                customer_owner_id=str(customer.owner_id) if customer and customer.owner_id else None,
                primary_opportunity_owner_id=str(opp.owner_id) if opp.owner_id else None,
                invalidation_reason=_opportunity_invalidation(opp),
                deleted=False,
            )

        if et == FollowUpTaskLinkedEntityType.CONTRACT:
            if int_id is None:
                return None
            contract = db.query(Contract).filter(Contract.team_id == team_id, Contract.id == int_id).first()
            if contract is None or (not include_deleted and contract.deleted_at is not None):
                return None
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.id == contract.customer_id).first()
            )
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(contract.id),
                canonical_id=str(contract.id),
                public_id=None,
                customer_id=int(contract.customer_id),
                customer_public_id=str(customer.public_id) if customer else None,
                customer_name=str(customer.account_name or "") if customer else "",
                deal_journey_id=int(contract.deal_journey_id) if contract.deal_journey_id is not None else None,
                number=str(contract.contract_number or "") or None,
                title=str(contract.contract_name or ""),
                owner_id=str(contract.owner_id) if contract.owner_id else None,
                customer_owner_id=str(customer.owner_id) if customer and customer.owner_id else None,
                primary_opportunity_owner_id=None,
                invalidation_reason=_contract_invalidation(contract),
                deleted=contract.deleted_at is not None,
            )

        if et == FollowUpTaskLinkedEntityType.PAYMENT_PLAN:
            if int_id is None:
                return None
            plan = db.query(PaymentPlan).filter(PaymentPlan.team_id == team_id, PaymentPlan.id == int_id).first()
            if plan is None:
                return None
            contract = db.query(Contract).filter(Contract.team_id == team_id, Contract.id == plan.contract_id).first()
            if contract is None or (not include_deleted and contract.deleted_at is not None):
                return None
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.id == contract.customer_id).first()
            )
            journey_id = plan.deal_journey_id if plan.deal_journey_id is not None else contract.deal_journey_id
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(plan.id),
                canonical_id=str(plan.id),
                public_id=None,
                customer_id=int(contract.customer_id),
                customer_public_id=str(customer.public_id) if customer else None,
                customer_name=str(customer.account_name or "") if customer else "",
                deal_journey_id=int(journey_id) if journey_id is not None else None,
                number=str(plan.plan_number or "") or None,
                title=str(plan.stage_name or plan.plan_number or ""),
                owner_id=str(contract.owner_id) if contract.owner_id else None,
                customer_owner_id=str(customer.owner_id) if customer and customer.owner_id else None,
                primary_opportunity_owner_id=None,
                invalidation_reason=_payment_plan_invalidation(plan, contract),
                deleted=contract.deleted_at is not None,
            )

        if et == FollowUpTaskLinkedEntityType.INVOICE:
            if int_id is None:
                return None
            invoice = (
                db.query(InvoiceApplication)
                .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.id == int_id)
                .first()
            )
            if invoice is None:
                return None
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.id == invoice.customer_id).first()
            )
            contract = (
                db.query(Contract).filter(Contract.team_id == team_id, Contract.id == invoice.contract_id).first()
            )
            journey_id = invoice.deal_journey_id
            if journey_id is None and contract is not None:
                journey_id = contract.deal_journey_id
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(invoice.id),
                canonical_id=str(invoice.id),
                public_id=None,
                customer_id=int(invoice.customer_id),
                customer_public_id=str(customer.public_id) if customer else None,
                customer_name=str(customer.account_name or "") if customer else "",
                deal_journey_id=int(journey_id) if journey_id is not None else None,
                number=str(invoice.application_number or "") or None,
                title=str(invoice.invoice_title_text or invoice.application_number or ""),
                owner_id=str(invoice.applicant_id) if invoice.applicant_id else None,
                customer_owner_id=str(customer.owner_id) if customer and customer.owner_id else None,
                primary_opportunity_owner_id=None,
                invalidation_reason=_invoice_invalidation(invoice, contract),
                deleted=bool(contract is not None and contract.deleted_at is not None),
            )

        if et == FollowUpTaskLinkedEntityType.DEAL_JOURNEY:
            q = db.query(CustomerDealJourney).filter(CustomerDealJourney.team_id == team_id)
            journey = (
                q.filter(CustomerDealJourney.id == int_id).first()
                if int_id is not None
                else q.filter(CustomerDealJourney.public_id == str_id).first()
            )
            if journey is None:
                return None
            customer = (
                db.query(Customer).filter(Customer.team_id == team_id, Customer.id == journey.customer_id).first()
            )
            primary_opp = None
            if journey.primary_opportunity_id is not None:
                primary_opp = (
                    db.query(Opportunity)
                    .filter(Opportunity.team_id == team_id, Opportunity.id == journey.primary_opportunity_id)
                    .first()
                )
            return ResolvedEntityContext(
                entity_type=et,
                entity_id=int(journey.id),
                canonical_id=str(journey.public_id),
                public_id=str(journey.public_id),
                customer_id=int(journey.customer_id),
                customer_public_id=str(customer.public_id) if customer else None,
                customer_name=str(customer.account_name or "") if customer else "",
                deal_journey_id=int(journey.id),
                number=str(journey.public_id),
                title=str(journey.name or ""),
                owner_id=(
                    str(primary_opp.owner_id)
                    if primary_opp and primary_opp.owner_id
                    else (str(customer.owner_id) if customer and customer.owner_id else None)
                ),
                customer_owner_id=str(customer.owner_id) if customer and customer.owner_id else None,
                primary_opportunity_owner_id=(
                    str(primary_opp.owner_id) if primary_opp and primary_opp.owner_id else None
                ),
                invalidation_reason=_journey_invalidation(journey),
                deleted=False,
            )

        return None

    def user_can_view_context(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        context: ResolvedEntityContext,
        permission_codes: Collection[str] | None = None,
    ) -> bool:
        if context.deleted:
            return False
        codes = (
            set(permission_codes)
            if permission_codes is not None
            else {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}
        )
        is_collaborator = (
            context.customer_id is not None
            and db.query(CustomerMember.id)
            .filter(
                CustomerMember.team_id == team_id,
                CustomerMember.customer_id == context.customer_id,
                CustomerMember.user_id == str(user_id),
                CustomerMember.is_active.is_(True),
                CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
            )
            .first()
            is not None
        )
        return _can_view_context(
            context,
            user_id=user_id,
            permission_codes=codes,
            is_customer_collaborator=is_collaborator,
        )

    def user_can_view_entity(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        entity_type: str,
        entity_identifier: str | int,
    ) -> bool:
        context = self.resolve_entity(
            db,
            team_id=team_id,
            entity_type=entity_type,
            entity_identifier=entity_identifier,
        )
        if context is None:
            return False
        return self.user_can_view_context(db, team_id=team_id, user_id=user_id, context=context)

    def detect_entity_invalidation_reason(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: str | None,
        entity_id: int | None,
    ) -> str | None:
        if not entity_type or entity_id is None:
            return None
        context = self.resolve_entity(
            db,
            team_id=team_id,
            entity_type=entity_type,
            entity_identifier=entity_id,
            include_deleted=True,
        )
        if context is None:
            return FollowUpTaskReminderSuppressedReason.ENTITY_DELETED
        return context.invalidation_reason

    def list_assignee_candidates(
        self,
        db: Session,
        *,
        team_id: int,
        entity_type: str,
        entity_identifier: str | int,
        current_user_id: int,
        business_type: str | None = None,
    ) -> dict[str, Any]:
        context = self.resolve_entity(
            db,
            team_id=team_id,
            entity_type=entity_type,
            entity_identifier=entity_identifier,
        )
        if context is None:
            raise ValueError("关联单据不存在")
        if not self.user_can_view_context(db, team_id=team_id, user_id=current_user_id, context=context):
            raise PermissionError("无权查看该关联单据")

        # 1. Batch-load all active team members
        members = (
            db.query(User)
            .join(UserTeam, (UserTeam.user_id == User.id) & (UserTeam.team_id == team_id))
            .filter(User.status == UserStatus.ACTIVE)
            .order_by(User.name.asc(), User.id.asc())
            .all()
        )
        member_ids = [int(u.id) for u in members]
        if not member_ids:
            return {
                "entity_type": context.entity_type,
                "entity_type_label": context.entity_type_full_label,
                "entity_label": context.authorized_display_label,
                "can_manage_customer_members": False,
                "recommended": [],
                "others": [],
                "authorized": [],
                "masked": [],
            }

        from app.core.deps import has_customer_right
        from app.models.sales_commitment import FollowUpTaskBusinessType
        from app.permissions.catalog import DELIVERY, FINANCE, PRESALES, SALES, SALES_DIRECTOR

        # 2. Batch-load roles (with template_key) for all team members
        role_rows = (
            db.query(UserRole.user_id, Role.id, Role.name, Role.template_key)
            .join(Role, (Role.id == UserRole.role_id) & (Role.team_id == UserRole.team_id))
            .filter(UserRole.team_id == team_id, UserRole.user_id.in_(member_ids))
            .all()
        )
        roles_by_user: dict[int, list[str]] = {}
        template_keys_by_user: dict[int, set[str]] = {}
        role_ids_by_user: dict[int, set[int]] = {}
        all_role_ids: set[int] = set()
        for uid, rid, rname, tkey in role_rows:
            uid_int = int(uid)
            rid_int = int(rid)
            roles_by_user.setdefault(uid_int, []).append(str(rname))
            if tkey:
                template_keys_by_user.setdefault(uid_int, set()).add(str(tkey))
            role_ids_by_user.setdefault(uid_int, set()).add(rid_int)
            all_role_ids.add(rid_int)

        # 3. Batch-load permission codes for those roles
        perms_by_role: dict[int, set[str]] = {}
        if all_role_ids:
            perm_rows = (
                db.query(RolePermission.role_id, Permission.code)
                .join(Permission, Permission.id == RolePermission.permission_id)
                .filter(
                    RolePermission.role_id.in_(all_role_ids),
                    Permission.code.in_(CATALOG_CODES),
                )
                .all()
            )
            for rid, code in perm_rows:
                perms_by_role.setdefault(int(rid), set()).add(str(code))

        # 4. Batch-load customer collaborators & access levels + check whether current user can grant
        collaborator_levels: dict[str, str] = {}
        can_manage_members = False
        customer_obj = None
        if context.customer_id is not None:
            customer_obj = (
                db.query(Customer)
                .filter(Customer.team_id == team_id, Customer.id == context.customer_id)
                .first()
            )
            collaborator_rows = (
                db.query(CustomerMember.user_id, CustomerMember.access_level)
                .filter(
                    CustomerMember.team_id == team_id,
                    CustomerMember.customer_id == context.customer_id,
                    CustomerMember.is_active.is_(True),
                    CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
                )
                .all()
            )
            collaborator_levels = {str(row[0]): str(row[1]) for row in collaborator_rows}
            if customer_obj is not None:
                cur_codes: set[str] = set()
                for rid in role_ids_by_user.get(current_user_id, set()):
                    cur_codes.update(perms_by_role.get(rid, set()))
                can_manage_members = has_customer_right(
                    db, customer_obj, team_id, current_user_id, "member", frozenset(cur_codes)
                )
        collaborator_ids = set(collaborator_levels)

        biz_key = str(business_type or FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP).strip().upper()
        biz_role_templates: dict[str, set[str]] = {
            FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP: {SALES, SALES_DIRECTOR},
            FollowUpTaskBusinessType.PRESALES_SUPPORT: {PRESALES},
            FollowUpTaskBusinessType.DELIVERY_AFTERSALES: {DELIVERY},
            FollowUpTaskBusinessType.RENEWAL_CALLBACK: {SALES, DELIVERY, SALES_DIRECTOR},
            FollowUpTaskBusinessType.CONTRACT_LEGAL: {FINANCE, SALES_DIRECTOR},
            FollowUpTaskBusinessType.FINANCE_PAYMENT: {FINANCE},
            FollowUpTaskBusinessType.OTHER_COLLABORATION: set(),
        }
        biz_role_keywords: dict[str, tuple[str, ...]] = {
            FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP: ("销售",),
            FollowUpTaskBusinessType.PRESALES_SUPPORT: ("售前",),
            FollowUpTaskBusinessType.DELIVERY_AFTERSALES: ("交付", "实施", "售后"),
            FollowUpTaskBusinessType.RENEWAL_CALLBACK: ("客户成功", "售后", "续费", "销售"),
            FollowUpTaskBusinessType.CONTRACT_LEGAL: ("法务", "商务", "合同", "财务"),
            FollowUpTaskBusinessType.FINANCE_PAYMENT: ("财务", "出纳", "会计"),
            FollowUpTaskBusinessType.OTHER_COLLABORATION: (),
        }
        biz_to_member_role: dict[str, str] = {
            FollowUpTaskBusinessType.CUSTOMER_FOLLOW_UP: "SALES",
            FollowUpTaskBusinessType.PRESALES_SUPPORT: "PRESALES",
            FollowUpTaskBusinessType.DELIVERY_AFTERSALES: "DELIVERY",
            FollowUpTaskBusinessType.RENEWAL_CALLBACK: "SUPPORT",
            FollowUpTaskBusinessType.CONTRACT_LEGAL: "OTHER",
            FollowUpTaskBusinessType.FINANCE_PAYMENT: "OTHER",
            FollowUpTaskBusinessType.OTHER_COLLABORATION: "OTHER",
        }
        preferred_templates = biz_role_templates.get(biz_key, set())
        preferred_keywords = biz_role_keywords.get(biz_key, ())
        recommended_member_role = biz_to_member_role.get(biz_key, "OTHER")

        authorized: list[dict[str, Any]] = []
        masked: list[dict[str, Any]] = []
        recommended: list[dict[str, Any]] = []
        others: list[dict[str, Any]] = []

        for member in members:
            uid_int = int(member.id)
            uid_str = str(uid_int)
            user_codes: set[str] = set()
            for rid in role_ids_by_user.get(uid_int, set()):
                user_codes.update(perms_by_role.get(rid, set()))

            is_collab = uid_str in collaborator_ids
            can_view = _can_view_context(
                context,
                user_id=uid_int,
                permission_codes=user_codes,
                is_customer_collaborator=is_collab,
            )
            role_names = roles_by_user.get(uid_int, [])
            user_templates = template_keys_by_user.get(uid_int, set())
            is_owner = context.owner_id == uid_str
            is_cust_owner = context.customer_owner_id == uid_str
            matches_role = bool(user_templates & preferred_templates) or any(
                kw in rname for rname in role_names for kw in preferred_keywords
            )
            is_recommended = matches_role or is_owner or is_collab
            if matches_role and (is_owner or is_collab):
                rec_reason = "角色匹配 · 客户团队"
            elif matches_role:
                rec_reason = "岗位推荐"
            elif is_owner:
                rec_reason = "当前负责人"
            elif is_collab:
                rec_reason = "客户协作成员"
            else:
                rec_reason = None

            existing_level = collaborator_levels.get(uid_str)
            needs_follow_up_grant = existing_level not in {"FOLLOW_UP", "EDIT"}
            can_grant_collab = bool(
                can_manage_members
                and customer_obj is not None
                and not is_cust_owner
                and needs_follow_up_grant
            )
            item = {
                "id": uid_str,
                "name": str(member.name or ""),
                "avatar_url": member.avatar_url,
                "role_names": role_names,
                "primary_role_name": role_names[0] if role_names else None,
                "can_view_entity": can_view,
                "is_owner": is_owner,
                "is_customer_collaborator": is_collab,
                "is_recommended": is_recommended,
                "can_grant_collaborator": can_grant_collab,
                "recommended_member_role": recommended_member_role,
                "recommendation_reason": rec_reason,
                "access_tag": None if can_view else MASKED_ACCESS_TAG,
            }
            if can_view:
                authorized.append(item)
            else:
                masked.append(item)
            if is_recommended:
                recommended.append(item)
            else:
                others.append(item)

        def _sort_recommended(item: dict[str, Any]) -> tuple[bool, bool, bool, bool, str]:
            return (
                item["recommendation_reason"] != "角色匹配 · 客户团队",
                item["recommendation_reason"] != "岗位推荐",
                not item["is_owner"],
                not item["is_customer_collaborator"],
                item["name"],
            )

        recommended.sort(key=_sort_recommended)
        others.sort(key=lambda item: (item["id"] != str(current_user_id), not item["can_view_entity"], item["name"]))
        authorized.sort(
            key=lambda item: (
                not item["is_recommended"],
                not item["is_owner"],
                item["id"] != str(current_user_id),
                item["name"],
            )
        )
        masked.sort(key=lambda item: (not item["is_recommended"], item["id"] != str(current_user_id), item["name"]))

        return {
            "entity_type": context.entity_type,
            "entity_type_label": context.entity_type_full_label,
            "entity_label": context.authorized_display_label,
            "can_manage_customer_members": can_manage_members,
            "recommended": recommended,
            "others": others,
            "authorized": authorized,
            "masked": masked,
        }

    def resolve_journey_chain_entity_ids(
        self,
        db: Session,
        *,
        team_id: int,
        journey_identifier: str | int,
    ) -> JourneyChainEntityIds | None:
        int_id = _parse_int_id(journey_identifier)
        str_id = str(journey_identifier).strip()
        q = db.query(CustomerDealJourney).filter(CustomerDealJourney.team_id == team_id)
        journey = (
            q.filter(CustomerDealJourney.id == int_id).first()
            if int_id is not None
            else q.filter(CustomerDealJourney.public_id == str_id).first()
        )
        if journey is None:
            return None

        opp_filter = [Opportunity.deal_journey_id == journey.id]
        if journey.primary_opportunity_id is not None:
            opp_filter.append(Opportunity.id == journey.primary_opportunity_id)
        opp_ids = {
            int(row[0])
            for row in db.query(Opportunity.id)
            .filter(Opportunity.team_id == team_id, or_(*opp_filter))
            .all()
        }

        contract_filter = [Contract.deal_journey_id == journey.id]
        if opp_ids:
            contract_filter.append(Contract.opportunity_id.in_(opp_ids))
        contract_ids = {
            int(row[0])
            for row in db.query(Contract.id)
            .filter(Contract.team_id == team_id, Contract.deleted_at.is_(None), or_(*contract_filter))
            .all()
        }

        plan_filter = [PaymentPlan.deal_journey_id == journey.id]
        if contract_ids:
            plan_filter.append(PaymentPlan.contract_id.in_(contract_ids))
        plan_ids = {
            int(row[0])
            for row in db.query(PaymentPlan.id)
            .filter(PaymentPlan.team_id == team_id, or_(*plan_filter))
            .all()
        }

        invoice_filter = [InvoiceApplication.deal_journey_id == journey.id]
        if contract_ids:
            invoice_filter.append(InvoiceApplication.contract_id.in_(contract_ids))
        if plan_ids:
            invoice_filter.append(InvoiceApplication.payment_plan_id.in_(plan_ids))
        invoice_ids = {
            int(row[0])
            for row in db.query(InvoiceApplication.id)
            .filter(InvoiceApplication.team_id == team_id, or_(*invoice_filter))
            .all()
        }

        return JourneyChainEntityIds(
            journey_id=int(journey.id),
            journey_public_id=str(journey.public_id),
            customer_id=int(journey.customer_id),
            opportunity_ids=frozenset(opp_ids),
            contract_ids=frozenset(contract_ids),
            payment_plan_ids=frozenset(plan_ids),
            invoice_ids=frozenset(invoice_ids),
        )

    def project_linked_entities_for_tasks(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        tasks: Iterable[FollowUpTask],
        customers_by_id: dict[int, Customer],
    ) -> dict[int, dict[str, Any]]:
        """Batch-project and permission-mask linked_entity payloads for a list of tasks."""
        task_list = list(tasks)
        if not task_list:
            return {}

        inspector = sa_inspect(db.connection())
        permission_codes = (
            {p.code for p in permission_crud.get_user_permissions(db, user_id, team_id)}
            if inspector.has_table("permissions")
            else set()
        )
        customer_ids = {int(t.customer_id) for t in task_list if t.customer_id is not None}
        collaborator_customer_ids: set[int] = set()
        if customer_ids and inspector.has_table("crm_customer_members"):
            rows = (
                db.query(CustomerMember.customer_id)
                .filter(
                    CustomerMember.team_id == team_id,
                    CustomerMember.user_id == str(user_id),
                    CustomerMember.customer_id.in_(customer_ids),
                    CustomerMember.is_active.is_(True),
                    CustomerMember.access_level.in_(_VIEW_ACCESS_LEVELS),
                )
                .all()
            )
            collaborator_customer_ids = {int(row[0]) for row in rows}

        # Collect entity IDs per type for batch loading
        lead_ids: set[int] = set()
        opp_ids: set[int] = set()
        contract_ids: set[int] = set()
        plan_ids: set[int] = set()
        invoice_ids: set[int] = set()
        journey_ids: set[int] = set()

        for task in task_list:
            et = task.linked_entity_type
            eid = task.linked_entity_id
            if not et or eid is None:
                continue
            eid_int = int(eid)
            if et == FollowUpTaskLinkedEntityType.LEAD:
                lead_ids.add(eid_int)
            elif et == FollowUpTaskLinkedEntityType.OPPORTUNITY:
                opp_ids.add(eid_int)
            elif et == FollowUpTaskLinkedEntityType.CONTRACT:
                contract_ids.add(eid_int)
            elif et == FollowUpTaskLinkedEntityType.PAYMENT_PLAN:
                plan_ids.add(eid_int)
            elif et == FollowUpTaskLinkedEntityType.INVOICE:
                invoice_ids.add(eid_int)
            elif et == FollowUpTaskLinkedEntityType.DEAL_JOURNEY:
                journey_ids.add(eid_int)

        leads_by_id: dict[int, Lead] = {}
        if lead_ids:
            leads_by_id = {
                int(lead.id): lead
                for lead in db.query(Lead)
                .filter(Lead.team_id == team_id, Lead.id.in_(lead_ids))
                .all()
            }

        opps_by_id: dict[int, Opportunity] = {}
        if opp_ids:
            opps_by_id = {
                int(o.id): o
                for o in db.query(Opportunity)
                .filter(Opportunity.team_id == team_id, Opportunity.id.in_(opp_ids))
                .all()
            }

        plans_by_id: dict[int, PaymentPlan] = {}
        if plan_ids:
            plans_by_id = {
                int(p.id): p
                for p in db.query(PaymentPlan)
                .filter(PaymentPlan.team_id == team_id, PaymentPlan.id.in_(plan_ids))
                .all()
            }
            contract_ids.update(int(p.contract_id) for p in plans_by_id.values())

        invoices_by_id: dict[int, InvoiceApplication] = {}
        if invoice_ids:
            invoices_by_id = {
                int(i.id): i
                for i in db.query(InvoiceApplication)
                .filter(InvoiceApplication.team_id == team_id, InvoiceApplication.id.in_(invoice_ids))
                .all()
            }
            contract_ids.update(int(i.contract_id) for i in invoices_by_id.values())

        contracts_by_id: dict[int, Contract] = {}
        if contract_ids:
            contracts_by_id = {
                int(c.id): c
                for c in db.query(Contract)
                .filter(Contract.team_id == team_id, Contract.id.in_(contract_ids))
                .all()
            }

        journeys_by_id: dict[int, CustomerDealJourney] = {}
        if journey_ids:
            journeys_by_id = {
                int(j.id): j
                for j in db.query(CustomerDealJourney)
                .filter(CustomerDealJourney.team_id == team_id, CustomerDealJourney.id.in_(journey_ids))
                .all()
            }
            extra_opp_ids = {
                int(j.primary_opportunity_id)
                for j in journeys_by_id.values()
                if j.primary_opportunity_id is not None and int(j.primary_opportunity_id) not in opps_by_id
            }
            if extra_opp_ids:
                for o in (
                    db.query(Opportunity)
                    .filter(Opportunity.team_id == team_id, Opportunity.id.in_(extra_opp_ids))
                    .all()
                ):
                    opps_by_id[int(o.id)] = o

        projected: dict[int, dict[str, Any]] = {}
        for task in task_list:
            customer = customers_by_id.get(int(task.customer_id)) if task.customer_id is not None else None
            customer_name = str(customer.account_name or "") if customer is not None else ""
            customer_public_id = str(customer.public_id) if customer is not None else None
            customer_owner_id = str(customer.owner_id) if customer is not None and customer.owner_id else None
            is_collab = int(task.customer_id) in collaborator_customer_ids if task.customer_id is not None else False

            et = task.linked_entity_type or FollowUpTaskLinkedEntityType.CUSTOMER
            eid = (
                int(task.linked_entity_id)
                if task.linked_entity_id is not None
                else (int(task.customer_id) if task.customer_id is not None else 0)
            )

            context: ResolvedEntityContext | None = None
            if et == FollowUpTaskLinkedEntityType.LEAD:
                lead = leads_by_id.get(eid)
                if lead is not None:
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(lead.id),
                        canonical_id=str(lead.public_id),
                        public_id=str(lead.public_id),
                        customer_id=None,
                        customer_public_id=None,
                        customer_name="",
                        deal_journey_id=None,
                        number=None,
                        title=str(lead.lead_name or ""),
                        owner_id=str(lead.owner_id) if lead.owner_id else None,
                        customer_owner_id=None,
                        primary_opportunity_owner_id=None,
                        invalidation_reason=(
                            FollowUpTaskReminderSuppressedReason.ENTITY_INVALIDATED
                            if lead.status == LeadStatus.INVALID
                            else None
                        ),
                        deleted=False,
                    )
            elif et == FollowUpTaskLinkedEntityType.CUSTOMER:
                if customer is not None:
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(customer.id),
                        canonical_id=str(customer.public_id),
                        public_id=str(customer.public_id),
                        customer_id=int(customer.id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=None,
                        number=None,
                        title=customer_name,
                        owner_id=customer_owner_id,
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=None,
                        invalidation_reason=None,
                        deleted=False,
                    )
            elif et == FollowUpTaskLinkedEntityType.OPPORTUNITY:
                opp = opps_by_id.get(eid)
                if opp is not None:
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(opp.id),
                        canonical_id=str(opp.public_id),
                        public_id=str(opp.public_id),
                        customer_id=int(opp.customer_id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=int(opp.deal_journey_id) if opp.deal_journey_id is not None else None,
                        number=str(opp.opportunity_number or "") or None,
                        title=str(opp.opportunity_name or ""),
                        owner_id=str(opp.owner_id) if opp.owner_id else None,
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=str(opp.owner_id) if opp.owner_id else None,
                        invalidation_reason=_opportunity_invalidation(opp),
                        deleted=False,
                    )
            elif et == FollowUpTaskLinkedEntityType.CONTRACT:
                contract = contracts_by_id.get(eid)
                if contract is not None:
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(contract.id),
                        canonical_id=str(contract.id),
                        public_id=None,
                        customer_id=int(contract.customer_id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=int(contract.deal_journey_id) if contract.deal_journey_id is not None else None,
                        number=str(contract.contract_number or "") or None,
                        title=str(contract.contract_name or ""),
                        owner_id=str(contract.owner_id) if contract.owner_id else None,
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=None,
                        invalidation_reason=_contract_invalidation(contract),
                        deleted=contract.deleted_at is not None,
                    )
            elif et == FollowUpTaskLinkedEntityType.PAYMENT_PLAN:
                plan = plans_by_id.get(eid)
                contract = contracts_by_id.get(int(plan.contract_id)) if plan is not None else None
                if plan is not None and contract is not None:
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(plan.id),
                        canonical_id=str(plan.id),
                        public_id=None,
                        customer_id=int(contract.customer_id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=(
                            int(plan.deal_journey_id)
                            if plan.deal_journey_id is not None
                            else (int(contract.deal_journey_id) if contract.deal_journey_id is not None else None)
                        ),
                        number=str(plan.plan_number or "") or None,
                        title=str(plan.stage_name or plan.plan_number or ""),
                        owner_id=str(contract.owner_id) if contract.owner_id else None,
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=None,
                        invalidation_reason=_payment_plan_invalidation(plan, contract),
                        deleted=contract.deleted_at is not None,
                    )
            elif et == FollowUpTaskLinkedEntityType.INVOICE:
                invoice = invoices_by_id.get(eid)
                if invoice is not None:
                    contract = contracts_by_id.get(int(invoice.contract_id))
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(invoice.id),
                        canonical_id=str(invoice.id),
                        public_id=None,
                        customer_id=int(invoice.customer_id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=(
                            int(invoice.deal_journey_id)
                            if invoice.deal_journey_id is not None
                            else (
                                int(contract.deal_journey_id)
                                if contract and contract.deal_journey_id is not None
                                else None
                            )
                        ),
                        number=str(invoice.application_number or "") or None,
                        title=str(invoice.invoice_title_text or invoice.application_number or ""),
                        owner_id=str(invoice.applicant_id) if invoice.applicant_id else None,
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=None,
                        invalidation_reason=_invoice_invalidation(invoice, contract),
                        deleted=bool(contract is not None and contract.deleted_at is not None),
                    )
            elif et == FollowUpTaskLinkedEntityType.DEAL_JOURNEY:
                journey = journeys_by_id.get(eid)
                if journey is not None:
                    primary_opp = (
                        opps_by_id.get(int(journey.primary_opportunity_id))
                        if journey.primary_opportunity_id is not None
                        else None
                    )
                    context = ResolvedEntityContext(
                        entity_type=et,
                        entity_id=int(journey.id),
                        canonical_id=str(journey.public_id),
                        public_id=str(journey.public_id),
                        customer_id=int(journey.customer_id),
                        customer_public_id=customer_public_id,
                        customer_name=customer_name,
                        deal_journey_id=int(journey.id),
                        number=str(journey.public_id),
                        title=str(journey.name or ""),
                        owner_id=(
                            str(primary_opp.owner_id)
                            if primary_opp and primary_opp.owner_id
                            else customer_owner_id
                        ),
                        customer_owner_id=customer_owner_id,
                        primary_opportunity_owner_id=(
                            str(primary_opp.owner_id) if primary_opp and primary_opp.owner_id else None
                        ),
                        invalidation_reason=_journey_invalidation(journey),
                        deleted=False,
                    )

            entity_type_label = ENTITY_TYPE_LABELS.get(et, "单据")
            if context is None or context.deleted:
                # Entity deleted / soft-deleted: always masked & non-navigable, zero sensitive data leak
                warning = INVALIDATION_WARNING_LABELS[FollowUpTaskReminderSuppressedReason.ENTITY_DELETED]
                projected[int(task.id)] = {
                    "entity_type": et,
                    "entity_type_label": entity_type_label,
                    "entity_id": None,
                    "public_id": None,
                    "customer_public_id": None,
                    "customer_name": customer_name or None,
                    "number": None,
                    "title": None,
                    "display_label": customer_name or entity_type_label,
                    "can_view": False,
                    "link_mode": "masked_todo",
                    "entity_deleted": True,
                    "entity_status_warning": warning,
                }
                continue

            can_view = _can_view_context(
                context,
                user_id=user_id,
                permission_codes=permission_codes,
                is_customer_collaborator=is_collab,
            )
            if can_view:
                projected[int(task.id)] = {
                    "entity_type": context.entity_type,
                    "entity_type_label": context.entity_type_label,
                    "entity_id": context.canonical_id,
                    "public_id": context.public_id,
                    "customer_public_id": context.customer_public_id,
                    "customer_name": context.customer_name or None,
                    "number": context.number,
                    "title": context.title or None,
                    "display_label": context.authorized_display_label,
                    "can_view": True,
                    "link_mode": "entity_drawer",
                    "entity_deleted": False,
                    "entity_status_warning": context.status_warning,
                }
            else:
                # Q1=A strict masking: expose only entity_type/label/customer_name; hide number/title/id/amount
                projected[int(task.id)] = {
                    "entity_type": context.entity_type,
                    "entity_type_label": context.entity_type_label,
                    "entity_id": None,
                    "public_id": None,
                    "customer_public_id": None,
                    "customer_name": context.customer_name or None,
                    "number": None,
                    "title": None,
                    "display_label": context.masked_display_label,
                    "can_view": False,
                    "link_mode": "masked_todo",
                    "entity_deleted": False,
                    "entity_status_warning": context.status_warning,
                }

        return projected


entity_access_service = EntityAccessService()
