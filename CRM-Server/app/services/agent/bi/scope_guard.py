"""Multi-tenant permission intersection and row-level scope predicates for BI queries."""
# ruff: noqa: RUF001

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeAlias

from sqlalchemy import and_, exists, literal, or_, select

from app.crud.customer_member import customer_member_crud
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import QueryError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session
    from sqlalchemy.sql import ColumnElement

    from app.models.opportunity import Opportunity
    from app.services.agent.bi.semantic_registry import OwnPredicate, ThemeDefinition
    from app.services.agent.query.schemas import CRMResource
    from app.services.agent.tools.base import AgentToolContext

ScopeMode: TypeAlias = Literal["own", "all"]

_PREDICATE_LABELS: dict[OwnPredicate, str] = {
    "owner_or_member": "本人负责或参与",
    "owner": "本人负责",
    "contract_owner": "本人负责合同",
    "contract_creator": "本人创建合同",
    "journey_visibility": "本人负责或参与",
    "applicant": "本人申请",
    "customer_activity_visibility": "本人可见客户",
}


@dataclass(frozen=True, slots=True)
class ThemeScope:
    """Resolved visibility mode for one theme participating in a BI query."""

    theme_key: CRMResource
    mode: ScopeMode


@dataclass(frozen=True, slots=True)
class ScopeResolution:
    """Effective scope intersection across all themes touched by a BI query."""

    user_id: int
    team_id: int
    themes: tuple[ThemeScope, ...]
    effective_scope_label: str
    scope_clipped: bool
    clip_reason: str | None
    # The caller's codes, for own predicates that depend on which modules they may see (journeys).
    permission_codes: frozenset[str] = frozenset()

    def mode_for(self, theme_key: str) -> ScopeMode:
        for item in self.themes:
            if item.theme_key == theme_key:
                return item.mode
        raise KeyError(f"theme not present in scope resolution: {theme_key}")

    def verify_route_scope(self, base_theme_key: str) -> Literal["mine", "team"]:
        return "mine" if self.mode_for(base_theme_key) == "own" else "team"


def resolve_scope(
    context: AgentToolContext,
    base_theme: ThemeDefinition,
    involved_themes: Sequence[ThemeDefinition],
    requested_scope: str,
) -> ScopeResolution:
    """Resolve effective scope for base and every joined or denominator theme."""

    ordered: list[ThemeDefinition] = []
    seen: set[str] = set()
    for theme in (base_theme, *involved_themes):
        if theme.key not in seen:
            seen.add(theme.key)
            ordered.append(theme)

    resolved: list[ThemeScope] = []
    clip_reasons: list[str] = []

    for theme in ordered:
        has_all = theme.has_team(context.permission_codes)
        # The journey page also admits active customer collaborators; the assistant aggregate follows it.
        has_own = theme_visible(context, theme)
        if not (has_all or has_own):
            raise CRMQueryExecutionError(
                QueryError(
                    code="PERMISSION_DENIED",
                    message=f"aggregate over {theme.key} requires {theme.own_permission_text}",
                    retryable=False,
                )
            )
        if requested_scope == "mine":
            mode: ScopeMode = "own"
        elif has_all:
            mode = "all"
        else:
            mode = "own"
            predicate_label = _PREDICATE_LABELS[theme.own_predicate]
            clip_reasons.append(f"无 {theme.all_permission_text}，已裁剪为{predicate_label}的{theme.label}")
        resolved.append(ThemeScope(theme_key=theme.key, mode=mode))

    scope_clipped = bool(clip_reasons)
    clip_reason = "；".join(clip_reasons)[:500] if clip_reasons else None

    if requested_scope == "mine" or all(item.mode == "own" for item in resolved):
        # The journey page's own rule also admits customer collaborators; the record list says so, and so does this.
        label = "本人负责或参与" if base_theme.own_predicate == "journey_visibility" else "仅本人"
    elif all(item.mode == "all" for item in resolved):
        label = "团队全部数据"
    else:
        label = "团队（部分主题仅本人）"

    return ScopeResolution(
        user_id=context.user_id,
        team_id=context.team_id,
        themes=tuple(resolved),
        effective_scope_label=label,
        scope_clipped=scope_clipped,
        clip_reason=clip_reason,
        permission_codes=frozenset(context.permission_codes),
    )


def theme_visible(context: AgentToolContext, theme: ThemeDefinition) -> bool:
    """Whether the caller may query this theme at all: a view grant, or the journey page's member rule."""
    codes = frozenset(context.permission_codes)
    if theme.has_view(codes):
        return True
    return theme.own_predicate == "journey_visibility" and _is_customer_member(context)


def _is_customer_member(context: AgentToolContext) -> bool:
    if context.db is None:
        return False
    stmt = select(literal(1)).where(
        CustomerMember.team_id == context.team_id,
        CustomerMember.user_id == str(context.user_id),
        CustomerMember.is_active.is_(True),
    ).exists()
    return bool(context.db.execute(select(stmt)).scalar())


def apply_theme_scope(theme: ThemeDefinition, scope: ScopeResolution) -> ColumnElement[bool]:
    """Build the SQLAlchemy predicate enforcing tenant isolation and theme scope."""

    model = theme.model
    team_clause: ColumnElement[bool] = model.team_id == scope.team_id
    if scope.mode_for(theme.key) == "all":
        return team_clause

    uid = str(scope.user_id)
    if theme.own_predicate == "owner_or_member":
        own_clause: ColumnElement[bool] = customer_own_predicate(scope.team_id, uid)
    elif theme.own_predicate == "owner":
        own_clause = model.owner_id == uid
    elif theme.own_predicate == "contract_owner":
        own_clause = Contract.owner_id == uid
    elif theme.own_predicate == "contract_creator":
        own_clause = Contract.creator_id == uid
    elif theme.own_predicate == "journey_visibility":
        from app.services.business_journey_query_service import journey_own_scope_clause

        # The same predicate the journey page applies: customer owner, opportunity owner or active member,
        # each branch only for the modules the caller may view (CRM-305). Correlated on the journey row's own
        # keys, so it needs no display join.
        own_clause = journey_own_scope_clause(
            team_id=scope.team_id,
            user_id=scope.user_id,
            permission_codes=scope.permission_codes,
            customer_id=model.customer_id,
            opportunity_id=model.primary_opportunity_id,
        )
    elif theme.own_predicate == "applicant":
        own_clause = model.applicant_id == uid
    elif theme.own_predicate == "customer_activity_visibility":
        customer_visible = exists(
            select(literal(1)).where(
                Customer.team_id == scope.team_id,
                Customer.id == model.customer_id,
                customer_own_predicate(scope.team_id, uid),
            )
        )
        own_clause = or_(
            customer_visible,
            and_(model.customer_id.is_(None), model.owner_id == uid),
        )
    else:
        raise ValueError(f"unsupported own_predicate: {theme.own_predicate}")
    return and_(team_clause, own_clause)


def customer_own_predicate(team_id: int, uid: str) -> ColumnElement[bool]:
    """Canonical ADR 0010 §4 `:own` SQL predicate for customers (owner or active member)."""

    member_exists = exists(
        select(literal(1)).where(
            CustomerMember.team_id == team_id,
            CustomerMember.customer_id == Customer.id,
            CustomerMember.user_id == uid,
            CustomerMember.is_active.is_(True),
        )
    )
    return or_(Customer.owner_id == uid, member_exists)


def require_customer_visibility_clauses(
    codes: frozenset[str],
    team_id: int,
    uid: str,
) -> list[ColumnElement[bool]]:
    """Return customer visibility SQL clauses, or raise PERMISSION_DENIED if lacking view grant."""

    if "customer:view:all" in codes:
        return []
    if "customer:view:own" in codes:
        return [customer_own_predicate(team_id, uid)]
    raise CRMQueryExecutionError(
        QueryError(
            code="PERMISSION_DENIED",
            message="需要 customer:view:own 或 customer:view:all 权限",
            retryable=False,
        )
    )


def payment_plan_own_predicate(uid: str) -> ColumnElement[bool]:
    """Canonical `:own` SQL predicate for payment plans (joined via Contract)."""

    return Contract.owner_id == uid


def payment_record_own_predicate(uid: str) -> ColumnElement[bool]:
    """Canonical `:own` SQL predicate for payment records (joined via Contract)."""

    return Contract.creator_id == uid


def can_view_customer_row(
    db: Session,
    team_id: int,
    uid: str,
    codes: frozenset[str],
    customer: Customer,
) -> bool:
    """ADR 0010 §4 customer row visibility: `:all` or (`:own` AND (owner or active member))."""

    if "customer:view:all" in codes:
        return True
    if "customer:view:own" not in codes:
        return False
    if customer.owner_id == uid:
        return True
    return bool(customer_member_crud.has_access(db, team_id, int(customer.id), uid, "VIEW"))


def can_view_opportunity_row(uid: str, codes: frozenset[str], opportunity: Opportunity) -> bool:
    """ADR 0010 §4 opportunity row visibility: `:all` or (`:own` AND owner); never customer_members."""

    return "opportunity:view:all" in codes or ("opportunity:view:own" in codes and opportunity.owner_id == uid)


def can_view_contract_row(uid: str, codes: frozenset[str], contract: Contract) -> bool:
    """ADR 0010 §4 contract row visibility: `:all` or (`:own` AND owner)."""

    return "contract:view:all" in codes or ("contract:view:own" in codes and contract.owner_id == uid)


def can_view_payment_plan_row(uid: str, codes: frozenset[str], contract: Contract | None) -> bool:
    """ADR 0010 §4 payment plan row visibility: `:all` or (`:own` AND contract owner)."""

    if "payment:view:all" in codes:
        return True
    return "payment:view:own" in codes and contract is not None and contract.owner_id == uid


def can_view_payment_record_row(uid: str, codes: frozenset[str], contract: Contract | None) -> bool:
    """ADR 0010 §4 payment record row visibility: `:all` or (`:own` AND contract creator)."""

    if "payment:view:all" in codes:
        return True
    return "payment:view:own" in codes and contract is not None and contract.creator_id == uid
