"""Canonical authorization policy for customer activity and follow-up writes."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.crud.customer import customer_crud
from app.crud.customer_member import ACCESS_LEVEL_RANK, customer_member_crud
from app.models.customer import CustomerMember
from app.services.write_policy import WRITE_PERMISSIONS

if TYPE_CHECKING:
    from collections.abc import Collection

    from sqlalchemy.orm import Session

    from app.models.customer import Customer


class CustomerActivityAccessError(RuntimeError):
    """Base authorization error for customer activity operations."""


class CustomerActivityCustomerNotFoundError(CustomerActivityAccessError):
    """The customer does not exist in the requested team."""


class CustomerActivityAccessDeniedError(CustomerActivityAccessError):
    """The user cannot create activity or follow-up records for the customer."""


class CustomerActivityAccessPolicy:
    """Resolve one team-owned customer and enforce the canonical activity-write rule (write policy)."""

    def resolve_customer(
        self,
        db: Session,
        *,
        customer_identifier: int | str,
        team_id: int,
        user_id: int,
        permission_codes: Collection[str],
    ) -> Customer:
        customer = (
            customer_crud.get_by_id(db, customer_identifier, team_id)
            if isinstance(customer_identifier, int)
            else customer_crud.get_by_public_id(db, str(customer_identifier), team_id)
        )
        if customer is None:
            raise CustomerActivityCustomerNotFoundError("customer not found")

        # (own, all) as the write policy declares them; a collaborator's membership sits between the two.
        own_code, all_code = WRITE_PERMISSIONS["customer_activity"]
        if all_code in permission_codes:
            return customer
        if customer_member_crud.has_access(
            db=db,
            team_id=team_id,
            customer_id=customer.id,
            user_id=str(user_id),
            required_level="FOLLOW_UP",
        ):
            return customer
        if customer.owner_id == str(user_id) and own_code in permission_codes:
            return customer

        raise CustomerActivityAccessDeniedError("customer activity access denied")

    def can_record_any(self, db: Session, *, team_id: int, user_id: int, permission_codes: Collection[str]) -> bool:
        """Whether this account can record an activity for any customer at all.

        The same three ways ``resolve_customer`` grants access, asked before a task is opened: a role right
        for every customer, a role right for the ones it owns, or an active follow-up membership somewhere.
        An account with none of them can never finish a record, so the nomination is refused up front.
        """

        if "customer:follow_up:all" in permission_codes or "customer:follow_up:own" in permission_codes:
            return True
        follow_up_rank = ACCESS_LEVEL_RANK.get("FOLLOW_UP", 0)
        member = (
            db.query(CustomerMember)
            .filter(
                CustomerMember.team_id == team_id,
                CustomerMember.user_id == str(user_id),
                CustomerMember.is_active == True,  # noqa: E712
            )
            .first()
        )
        return member is not None and ACCESS_LEVEL_RANK.get(member.access_level, 0) >= follow_up_rank


customer_activity_access_policy = CustomerActivityAccessPolicy()
