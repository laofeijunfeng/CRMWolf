"""Resolve assistant customer names to identities the user may act on."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.crud.permission import permission_crud
from app.services.customer_activity_access_policy import (
    CustomerActivityAccessDeniedError,
    CustomerActivityCustomerNotFoundError,
    customer_activity_access_policy,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.customer import Customer

logger = logging.getLogger(__name__)

CustomerResolutionAccess = Literal["follow_up", "view"]

CustomerResolutionStatus = Literal[
    "RESOLVED", "NOT_FOUND", "AMBIGUOUS", "PERMISSION_DENIED", "DEPENDENCY_FAILURE"
]


@dataclass(frozen=True)
class CustomerResolution:
    status: CustomerResolutionStatus
    customer: Customer | None
    candidates: list[dict[str, object]]


def _authorize_customer_identities(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    access: CustomerResolutionAccess,
    permission_codes: set[str],
    identities: list[object],
) -> tuple[list[Customer], list[dict[str, object]], bool]:
    from app.core.deps import user_can_view_customer
    from app.models.customer import Customer

    candidates: list[dict[str, object]] = []
    authorized: list[Customer] = []
    denied = False
    seen_public_ids: set[str] = set()
    seen_customer_ids: set[int] = set()
    for public_id in identities:
        if not isinstance(public_id, str) or not public_id:
            raise ValueError("identity resolver returned an invalid customer identifier")
        if public_id in seen_public_ids:
            continue
        seen_public_ids.add(public_id)
        if access == "view":
            found = db.query(Customer).filter(
                Customer.team_id == team_id, Customer.public_id == public_id
            ).one_or_none()
            if found is None:
                continue
            if not user_can_view_customer(db, team_id, found.id, user_id):
                denied = True
                continue
            customer = found
        else:
            try:
                customer = customer_activity_access_policy.resolve_customer(
                    db,
                    customer_identifier=public_id,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=permission_codes,
                )
            except CustomerActivityCustomerNotFoundError:
                continue
            except CustomerActivityAccessDeniedError:
                denied = True
                continue
        if customer.id in seen_customer_ids:
            continue
        seen_customer_ids.add(customer.id)
        authorized.append(customer)
        candidates.append({"id": customer.public_id, "account_name": customer.account_name})
    return authorized, candidates, denied


def _lookup_customer_identities_by_contact(db: Session, *, team_id: int, contact_name: str) -> list[str]:
    from app.models.customer import Contact, Customer

    exact_rows = (
        db.query(Customer.public_id)
        .join(Contact, Contact.customer_id == Customer.id)
        .filter(
            Contact.team_id == team_id,
            Customer.team_id == team_id,
            Contact.name == contact_name,
        )
        .order_by(Customer.id.asc())
        .all()
    )
    if exact_rows:
        return [public_id for (public_id,) in exact_rows]
    escaped = contact_name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    fuzzy_rows = (
        db.query(Customer.public_id)
        .join(Contact, Contact.customer_id == Customer.id)
        .filter(
            Contact.team_id == team_id,
            Customer.team_id == team_id,
            Contact.name.ilike(f"%{escaped}%", escape="\\"),
        )
        .order_by(Customer.id.asc())
        .all()
    )
    return [public_id for (public_id,) in fuzzy_rows]


def resolve_customer_candidates_for_assistant(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    customer_name: str,
    access: CustomerResolutionAccess = "follow_up",
    contact_name: str | None = None,
) -> CustomerResolution:
    """Find a customer without exposing or binding identities outside the user's access.

    ``follow_up`` admits customers the user may write follow-ups to; ``view`` admits
    visible customers and leaves the per-right check to the caller.

    A confident identity match is not authoritative when other matches exist.
    Disambiguation still requires the user to select an authorized customer.
    """
    from app.models.customer import Customer
    from app.services.customer_identity_resolution_service import customer_identity_resolution_service

    name = customer_name.strip()
    contact = (contact_name or "").strip()
    if not name and not contact:
        return CustomerResolution("NOT_FOUND", None, [])

    try:
        permission_codes = (
            {permission.code for permission in permission_crud.get_user_permissions(db, user_id, team_id)}
            if access == "follow_up"
            else set()
        )
        if name:
            exact = db.query(Customer).filter(Customer.team_id == team_id, Customer.account_name == name).limit(2).all()
            if exact:
                identities: list[object] = [customer.public_id for customer in exact]
                uniquely_identified = len(exact) == 1
            else:
                resolution = customer_identity_resolution_service.resolve(
                    db, team_id=team_id, query_text=name, lexical_items=[], semantic_items=[]
                )
                identities = [item.get("id") for item in resolution.items]
                uniquely_identified = (
                    resolution.metadata.get("identity_decision") == "auto_select" and len(identities) == 1
                )
            authorized, candidates, denied = _authorize_customer_identities(
                db,
                team_id=team_id,
                user_id=user_id,
                access=access,
                permission_codes=permission_codes,
                identities=identities,
            )
            if candidates:
                if uniquely_identified and len(authorized) == 1:
                    return CustomerResolution("RESOLVED", authorized[0], candidates)
                return CustomerResolution("AMBIGUOUS", None, candidates)
            if denied or not contact:
                return CustomerResolution("PERMISSION_DENIED" if denied else "NOT_FOUND", None, [])

        contact_identities = _lookup_customer_identities_by_contact(db, team_id=team_id, contact_name=contact)
        if not contact_identities:
            return CustomerResolution("NOT_FOUND", None, [])
        authorized, candidates, denied = _authorize_customer_identities(
            db,
            team_id=team_id,
            user_id=user_id,
            access=access,
            permission_codes=permission_codes,
            identities=list(contact_identities),
        )
        if not candidates:
            return CustomerResolution("PERMISSION_DENIED" if denied else "NOT_FOUND", None, [])
        if len(authorized) == 1:
            return CustomerResolution("RESOLVED", authorized[0], candidates)
        return CustomerResolution("AMBIGUOUS", None, candidates)
    except Exception:
        logger.exception("assistant customer resolution failed")
        return CustomerResolution("DEPENDENCY_FAILURE", None, [])

def resolve_customer_for_assistant(db: Session, *, team_id: int, customer_name: str) -> Customer | None:
    """Exact match first; on miss, fall back to unambiguous identity terms."""

    from app.crud.customer import customer_crud

    name = customer_name.strip()
    if not name:
        return None
    customer = customer_crud.get_by_name(db, name, team_id=team_id)
    if customer is not None:
        return customer

    from app.services.customer_identity_resolution_service import (
        customer_identity_resolution_service,
    )

    try:
        resolution = customer_identity_resolution_service.resolve(
            db,
            team_id=team_id,
            query_text=name,
            lexical_items=[],
            semantic_items=[],
        )
    except Exception:
        logger.warning("assistant identity resolution failed for %r", name, exc_info=True)
        return None

    if resolution.metadata.get("identity_decision") != "auto_select":
        return None
    items = resolution.items
    if len(items) != 1:
        return None
    public_id = items[0].get("id")
    if not isinstance(public_id, str) or not public_id:
        return None
    resolved = customer_crud.get_by_public_id(db, public_id, team_id=team_id)
    if resolved is not None:
        logger.info(
            "assistant resolved customer %r -> %s via identity terms",
            name,
            resolved.account_name,
        )
    return resolved
