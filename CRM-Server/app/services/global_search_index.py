"""Synchronous transaction-scoped index maintenance for CRM global quick search (CRM-316)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast
from weakref import WeakSet

from sqlalchemy import and_, delete, event, insert, inspect, select, update
from sqlalchemy.orm import Session

from app.models.contract import Contract
from app.models.customer import Contact, Customer
from app.models.customer_fact import CustomerFact, CustomerFactStatus
from app.models.customer_identity_term import (
    CustomerIdentityTerm,
    CustomerIdentityTermStatus,
    CustomerIdentityTermType,
)
from app.models.global_search import GlobalSearchEntityType, GlobalSearchEntry
from app.models.invoice import InvoiceApplication
from app.models.opportunity import Opportunity
from app.services.customer_alias_service import generated_aliases_for_customer_name
from app.utils.pinyin import build_multi_pinyin_index_fields, build_pinyin_index_fields
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from datetime import datetime

    from sqlalchemy import Table
    from sqlalchemy.engine import Connection

logger = logging.getLogger(__name__)

_ENGINES_WITH_TABLE: WeakSet[object] = WeakSet()
_LISTENERS_REGISTERED = False
_ALIAS_TERM_TYPES = (
    CustomerIdentityTermType.ALIAS,
    CustomerIdentityTermType.GENERATED_SHORT_NAME,
    CustomerIdentityTermType.HISTORICAL_MENTION,
)
_TABLE: Table = cast("Table", GlobalSearchEntry.__table__)


def _has_search_table(conn: Connection) -> bool:
    engine = conn.engine
    if engine in _ENGINES_WITH_TABLE:
        return True
    exists = inspect(conn).has_table(GlobalSearchEntry.__tablename__)
    if exists:
        _ENGINES_WITH_TABLE.add(engine)
    return exists


def _normalize_phone_digits(mobile: str | None) -> str | None:
    cleaned = (mobile or "").strip()
    if not cleaned:
        return None
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    return digits or cleaned

def _dedupe_aliases(account_name: str, raw_aliases: Iterable[str | None]) -> list[str]:
    norm_main = (account_name or "").strip().lower()
    seen: set[str] = set()
    result: list[str] = []
    for raw in raw_aliases:
        cleaned = (raw or "").strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key == norm_main or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return result[:20]


def _load_customer_aliases_map(
    conn: Connection,
    team_id: int,
    customers: Mapping[int, tuple[str, str, str | None, datetime | None]],
) -> dict[int, list[str]]:
    """Collect explicit aliases + deterministic short names for customers using core connection queries."""
    if not customers:
        return {}
    customer_ids = list(customers.keys())
    raw_by_customer: dict[int, list[str | None]] = {cid: [] for cid in customer_ids}
    inspector = inspect(conn)

    if inspector.has_table(CustomerFact.__tablename__):
        fact_rows = conn.execute(
            select(CustomerFact.customer_id, CustomerFact.subject, CustomerFact.content).where(
                CustomerFact.team_id == team_id,
                CustomerFact.customer_id.in_(customer_ids),
                CustomerFact.fact_type == "alias",
                CustomerFact.status == CustomerFactStatus.ACTIVE,
            )
        ).all()
        for cid, subject, content in fact_rows:
            bucket = raw_by_customer.get(int(cid))
            if bucket is not None:
                bucket.append(subject)
                bucket.append(content)

    if inspector.has_table(CustomerIdentityTerm.__tablename__):
        term_rows = conn.execute(
            select(CustomerIdentityTerm.customer_id, CustomerIdentityTerm.term).where(
                CustomerIdentityTerm.team_id == team_id,
                CustomerIdentityTerm.customer_id.in_(customer_ids),
                CustomerIdentityTerm.status == CustomerIdentityTermStatus.ACTIVE,
                CustomerIdentityTerm.term_type.in_(_ALIAS_TERM_TYPES),
            )
        ).all()
        for cid, term in term_rows:
            bucket = raw_by_customer.get(int(cid))
            if bucket is not None:
                bucket.append(term)

    result: dict[int, list[str]] = {}
    for cid, (_pub_id, account_name, _owner_id, _activity_at) in customers.items():
        generated = generated_aliases_for_customer_name(account_name)
        result[cid] = _dedupe_aliases(account_name, [*raw_by_customer[cid], *generated])
    return result


def _upsert_entry(conn: Connection, row: dict[str, Any]) -> None:
    existing_id = conn.execute(
        select(_TABLE.c.id).where(
            _TABLE.c.team_id == row["team_id"],
            _TABLE.c.entity_type == row["entity_type"],
            _TABLE.c.entity_id == row["entity_id"],
        )
    ).scalar_one_or_none()
    if existing_id is not None:
        update_values = {k: v for k, v in row.items() if k not in {"team_id", "entity_type", "entity_id"}}
        conn.execute(update(_TABLE).where(_TABLE.c.id == existing_id).values(**update_values))
    else:
        conn.execute(insert(_TABLE).values(**row))


def _delete_entry(conn: Connection, team_id: int, entity_type: str, entity_id: int) -> None:
    conn.execute(
        delete(_TABLE).where(
            _TABLE.c.team_id == team_id,
            _TABLE.c.entity_type == entity_type,
            _TABLE.c.entity_id == entity_id,
        )
    )


def _delete_customer_tree(conn: Connection, team_id: int, customer_id: int) -> None:
    conn.execute(
        delete(_TABLE).where(
            _TABLE.c.team_id == team_id,
            _TABLE.c.customer_id == customer_id,
        )
    )


def _make_entry_row(
    *,
    team_id: int,
    entity_type: str,
    entity_id: int,
    entity_public_id: str | None,
    customer_id: int | None,
    owner_id: str | None,
    applicant_id: str | None,
    primary_text: str,
    secondary_text: str | None,
    code_text: str | None,
    aliases: list[str],
    activity_at: datetime | None,
) -> dict[str, Any]:
    now = business_now()
    primary = (primary_text or "").strip()[:255]
    secondary = (secondary_text or "").strip()[:255] or None
    code = (code_text or "").strip()[:255] or None
    py_full, py_init = build_pinyin_index_fields(primary)
    sec_full, sec_init = build_pinyin_index_fields(secondary)
    alias_text = "|".join(aliases)[:2000] if aliases else None
    alias_full, alias_init = build_multi_pinyin_index_fields(aliases)
    return {
        "team_id": int(team_id),
        "entity_type": entity_type,
        "entity_id": int(entity_id),
        "entity_public_id": entity_public_id,
        "customer_id": int(customer_id) if customer_id is not None else None,
        "owner_id": str(owner_id) if owner_id is not None else None,
        "applicant_id": str(applicant_id) if applicant_id is not None else None,
        "primary_text": primary,
        "secondary_text": secondary,
        "code_text": code,
        "alias_text": alias_text,
        "pinyin_full": py_full or None,
        "pinyin_initials": py_init or None,
        "secondary_pinyin_full": sec_full or None,
        "secondary_pinyin_initials": sec_init or None,
        "alias_pinyin_full": alias_full or None,
        "alias_pinyin_initials": alias_init or None,
        "activity_at": activity_at or now,
        "updated_time": now,
    }


def _load_customers_meta(
    conn: Connection, team_id: int, customer_ids: Iterable[int]
) -> dict[int, tuple[str, str, str | None, datetime | None]]:
    ids = list({int(cid) for cid in customer_ids if cid is not None})
    if not ids:
        return {}
    rows = conn.execute(
        select(
            Customer.id,
            Customer.public_id,
            Customer.account_name,
            Customer.owner_id,
            Customer.last_modified_time,
        ).where(Customer.team_id == team_id, Customer.id.in_(ids))
    ).all()
    return {
        int(cid): (str(pub_id), str(account_name or ""), str(owner_id) if owner_id is not None else None, modified_at)
        for cid, pub_id, account_name, owner_id, modified_at in rows
    }


def _sync_customers_and_children(conn: Connection, team_id: int, customer_ids: set[int]) -> None:
    if not customer_ids:
        return
    customers_meta = _load_customers_meta(conn, team_id, customer_ids)
    # Remove entries for any customer that no longer exists
    for cid in customer_ids - set(customers_meta.keys()):
        _delete_customer_tree(conn, team_id, cid)
    if not customers_meta:
        return

    aliases_map = _load_customer_aliases_map(conn, team_id, customers_meta)
    for cid, (pub_id, account_name, owner_id, modified_at) in customers_meta.items():
        _upsert_entry(
            conn,
            _make_entry_row(
                team_id=team_id,
                entity_type=GlobalSearchEntityType.CUSTOMER,
                entity_id=cid,
                entity_public_id=pub_id,
                customer_id=cid,
                owner_id=owner_id,
                applicant_id=None,
                primary_text=account_name,
                secondary_text=None,
                code_text=pub_id,
                aliases=aliases_map.get(cid, []),
                activity_at=modified_at,
            ),
        )

    cids = list(customers_meta.keys())
    inspector = inspect(conn)

    # Refresh contacts under these customers
    if inspector.has_table(Contact.__tablename__):
        contact_rows = conn.execute(
            select(Contact.id, Contact.customer_id, Contact.name, Contact.mobile, Contact.updated_time).where(
                Contact.team_id == team_id, Contact.customer_id.in_(cids)
            )
        ).all()
        for contact_id, cid, name, mobile, updated_at in contact_rows:
            meta = customers_meta.get(int(cid))
            if meta is None:
                continue
            _upsert_entry(
                conn,
                _make_entry_row(
                    team_id=team_id,
                    entity_type=GlobalSearchEntityType.CONTACT,
                    entity_id=int(contact_id),
                    entity_public_id=None,
                    customer_id=int(cid),
                    owner_id=meta[2],
                    applicant_id=None,
                    primary_text=str(name or ""),
                    secondary_text=meta[1],
                    code_text=_normalize_phone_digits(mobile),
                    aliases=aliases_map.get(int(cid), []),
                    activity_at=updated_at,
                ),
            )

    # Refresh opportunities under these customers
    if inspector.has_table(Opportunity.__tablename__):
        opp_rows = conn.execute(
            select(
                Opportunity.id,
                Opportunity.public_id,
                Opportunity.customer_id,
                Opportunity.owner_id,
                Opportunity.opportunity_name,
                Opportunity.opportunity_number,
                Opportunity.last_modified_time,
            ).where(Opportunity.team_id == team_id, Opportunity.customer_id.in_(cids))
        ).all()
        for opp_id, pub_id, cid, owner_id, name, number, modified_at in opp_rows:
            meta = customers_meta.get(int(cid))
            if meta is None:
                continue
            _upsert_entry(
                conn,
                _make_entry_row(
                    team_id=team_id,
                    entity_type=GlobalSearchEntityType.OPPORTUNITY,
                    entity_id=int(opp_id),
                    entity_public_id=str(pub_id),
                    customer_id=int(cid),
                    owner_id=str(owner_id) if owner_id is not None else None,
                    applicant_id=None,
                    primary_text=str(name or ""),
                    secondary_text=meta[1],
                    code_text=str(number or "") or None,
                    aliases=aliases_map.get(int(cid), []),
                    activity_at=modified_at,
                ),
            )

    # Refresh non-deleted contracts under these customers
    contract_names: dict[int, str] = {}
    if inspector.has_table(Contract.__tablename__):
        contract_rows = conn.execute(
            select(
                Contract.id,
                Contract.customer_id,
                Contract.owner_id,
                Contract.contract_name,
                Contract.contract_number,
                Contract.last_modified_time,
                Contract.deleted_at,
            ).where(Contract.team_id == team_id, Contract.customer_id.in_(cids))
        ).all()
        for contract_id, cid, owner_id, name, number, modified_at, deleted_at in contract_rows:
            contract_names[int(contract_id)] = str(name or "")
            if deleted_at is not None:
                _delete_entry(conn, team_id, GlobalSearchEntityType.CONTRACT, int(contract_id))
                continue
            meta = customers_meta.get(int(cid))
            if meta is None:
                continue
            _upsert_entry(
                conn,
                _make_entry_row(
                    team_id=team_id,
                    entity_type=GlobalSearchEntityType.CONTRACT,
                    entity_id=int(contract_id),
                    entity_public_id=None,
                    customer_id=int(cid),
                    owner_id=str(owner_id) if owner_id is not None else None,
                    applicant_id=None,
                    primary_text=str(name or ""),
                    secondary_text=meta[1],
                    code_text=str(number or "") or None,
                    aliases=aliases_map.get(int(cid), []),
                    activity_at=modified_at,
                ),
            )

    # Refresh invoice applications under these customers
    if inspector.has_table(InvoiceApplication.__tablename__):
        inv_rows = conn.execute(
            select(
                InvoiceApplication.id,
                InvoiceApplication.customer_id,
                InvoiceApplication.contract_id,
                InvoiceApplication.applicant_id,
                InvoiceApplication.invoice_title_text,
                InvoiceApplication.application_number,
                InvoiceApplication.invoice_number,
                InvoiceApplication.last_modified_time,
            ).where(InvoiceApplication.team_id == team_id, InvoiceApplication.customer_id.in_(cids))
        ).all()
        for inv_id, cid, contract_id, applicant_id, title_text, app_no, inv_no, modified_at in inv_rows:
            meta = customers_meta.get(int(cid))
            if meta is None:
                continue
            contract_name = contract_names.get(int(contract_id), "")
            secondary = f"{meta[1]} {contract_name}".strip()
            code_parts = [part for part in (app_no, inv_no) if part]
            _upsert_entry(
                conn,
                _make_entry_row(
                    team_id=team_id,
                    entity_type=GlobalSearchEntityType.INVOICE,
                    entity_id=int(inv_id),
                    entity_public_id=None,
                    customer_id=int(cid),
                    owner_id=None,
                    applicant_id=str(applicant_id) if applicant_id is not None else None,
                    primary_text=str(title_text or ""),
                    secondary_text=secondary,
                    code_text=" ".join(code_parts) or None,
                    aliases=aliases_map.get(int(cid), []),
                    activity_at=modified_at,
                ),
            )


def _sync_single_entities(
    conn: Connection,
    team_id: int,
    *,
    contacts: list[Contact],
    opportunities: list[Opportunity],
    contracts: list[Contract],
    invoices: list[InvoiceApplication],
) -> None:
    effective_invoices: list[InvoiceApplication] = list(invoices)
    if contracts and inspect(conn).has_table(InvoiceApplication.__tablename__):
        contract_ids_touched = {int(ct.id) for ct in contracts if ct.id is not None}
        existing_inv_ids = {int(inv.id) for inv in effective_invoices if inv.id is not None}
        if contract_ids_touched:
            linked_rows = conn.execute(
                select(
                    InvoiceApplication.id,
                    InvoiceApplication.customer_id,
                    InvoiceApplication.contract_id,
                    InvoiceApplication.applicant_id,
                    InvoiceApplication.invoice_title_text,
                    InvoiceApplication.application_number,
                    InvoiceApplication.invoice_number,
                    InvoiceApplication.last_modified_time,
                ).where(
                    InvoiceApplication.team_id == team_id,
                    InvoiceApplication.contract_id.in_(contract_ids_touched),
                )
            ).all()
            for inv_id, cid, contract_id, applicant_id, title_text, app_no, inv_no, modified_at in linked_rows:
                if int(inv_id) in existing_inv_ids:
                    continue
                stub = InvoiceApplication(
                    id=int(inv_id),
                    team_id=team_id,
                    customer_id=int(cid),
                    contract_id=int(contract_id),
                    applicant_id=applicant_id,
                    invoice_title_text=title_text,
                    application_number=app_no,
                    invoice_number=inv_no,
                    last_modified_time=modified_at,
                )
                effective_invoices.append(stub)

    needed_cids: set[int] = set()
    for c in contacts:
        needed_cids.add(int(c.customer_id))
    for o in opportunities:
        needed_cids.add(int(o.customer_id))
    for ct in contracts:
        needed_cids.add(int(ct.customer_id))
    for inv in effective_invoices:
        needed_cids.add(int(inv.customer_id))
    if not needed_cids:
        return
    customers_meta = _load_customers_meta(conn, team_id, needed_cids)
    aliases_map = _load_customer_aliases_map(conn, team_id, customers_meta)

    for contact in contacts:
        cid = int(contact.customer_id)
        meta = customers_meta.get(cid)
        if meta is None:
            continue
        _upsert_entry(
            conn,
            _make_entry_row(
                team_id=team_id,
                entity_type=GlobalSearchEntityType.CONTACT,
                entity_id=int(contact.id),
                entity_public_id=None,
                customer_id=cid,
                owner_id=meta[2],
                applicant_id=None,
                primary_text=str(contact.name or ""),
                secondary_text=meta[1],
                code_text=_normalize_phone_digits(contact.mobile),
                aliases=aliases_map.get(cid, []),
                activity_at=contact.updated_time,
            ),
        )

    for opp in opportunities:
        cid = int(opp.customer_id)
        meta = customers_meta.get(cid)
        if meta is None:
            continue
        _upsert_entry(
            conn,
            _make_entry_row(
                team_id=team_id,
                entity_type=GlobalSearchEntityType.OPPORTUNITY,
                entity_id=int(opp.id),
                entity_public_id=str(opp.public_id),
                customer_id=cid,
                owner_id=str(opp.owner_id) if opp.owner_id is not None else None,
                applicant_id=None,
                primary_text=str(opp.opportunity_name or ""),
                secondary_text=meta[1],
                code_text=str(opp.opportunity_number or "") or None,
                aliases=aliases_map.get(cid, []),
                activity_at=opp.last_modified_time,
            ),
        )

    for contract in contracts:
        if contract.deleted_at is not None:
            _delete_entry(conn, team_id, GlobalSearchEntityType.CONTRACT, int(contract.id))
            continue
        cid = int(contract.customer_id)
        meta = customers_meta.get(cid)
        if meta is None:
            continue
        _upsert_entry(
            conn,
            _make_entry_row(
                team_id=team_id,
                entity_type=GlobalSearchEntityType.CONTRACT,
                entity_id=int(contract.id),
                entity_public_id=None,
                customer_id=cid,
                owner_id=str(contract.owner_id) if contract.owner_id is not None else None,
                applicant_id=None,
                primary_text=str(contract.contract_name or ""),
                secondary_text=meta[1],
                code_text=str(contract.contract_number or "") or None,
                aliases=aliases_map.get(cid, []),
                activity_at=contract.last_modified_time,
            ),
        )

    if effective_invoices:
        contract_ids = {int(inv.contract_id) for inv in effective_invoices if inv.contract_id is not None}
        contract_name_map: dict[int, str] = {}
        if contract_ids and inspect(conn).has_table(Contract.__tablename__):
            c_rows = conn.execute(
                select(Contract.id, Contract.contract_name).where(
                    Contract.team_id == team_id, Contract.id.in_(contract_ids)
                )
            ).all()
            contract_name_map = {int(cid): str(cname or "") for cid, cname in c_rows}
        for inv in effective_invoices:
            cid = int(inv.customer_id)
            meta = customers_meta.get(cid)
            if meta is None:
                continue
            cname = contract_name_map.get(int(inv.contract_id), "")
            secondary = f"{meta[1]} {cname}".strip()
            code_parts = [part for part in (inv.application_number, inv.invoice_number) if part]
            _upsert_entry(
                conn,
                _make_entry_row(
                    team_id=team_id,
                    entity_type=GlobalSearchEntityType.INVOICE,
                    entity_id=int(inv.id),
                    entity_public_id=None,
                    customer_id=cid,
                    owner_id=None,
                    applicant_id=str(inv.applicant_id) if inv.applicant_id is not None else None,
                    primary_text=str(inv.invoice_title_text or ""),
                    secondary_text=secondary,
                    code_text=" ".join(code_parts) or None,
                    aliases=aliases_map.get(cid, []),
                    activity_at=inv.last_modified_time,
                ),
            )


def _after_flush(session: Session, _flush_context: object) -> None:
    if session.info.get("_global_search_syncing"):
        return

    touched_customers: dict[int, set[int]] = {}
    deleted_customers: list[tuple[int, int]] = []
    deleted_entities: list[tuple[int, str, int]] = []
    upserted_contacts: dict[int, list[Contact]] = {}
    upserted_opps: dict[int, list[Opportunity]] = {}
    upserted_contracts: dict[int, list[Contract]] = {}
    upserted_invoices: dict[int, list[InvoiceApplication]] = {}

    for obj in session.deleted:
        if isinstance(obj, Customer) and obj.id is not None:
            deleted_customers.append((int(obj.team_id), int(obj.id)))
        elif isinstance(obj, Contact) and obj.id is not None:
            deleted_entities.append((int(obj.team_id), GlobalSearchEntityType.CONTACT, int(obj.id)))
        elif isinstance(obj, Opportunity) and obj.id is not None:
            deleted_entities.append((int(obj.team_id), GlobalSearchEntityType.OPPORTUNITY, int(obj.id)))
        elif isinstance(obj, Contract) and obj.id is not None:
            deleted_entities.append((int(obj.team_id), GlobalSearchEntityType.CONTRACT, int(obj.id)))
        elif isinstance(obj, InvoiceApplication) and obj.id is not None:
            deleted_entities.append((int(obj.team_id), GlobalSearchEntityType.INVOICE, int(obj.id)))
        elif (isinstance(obj, CustomerIdentityTerm) and obj.customer_id is not None) or (
            isinstance(obj, CustomerFact) and obj.fact_type == "alias" and obj.customer_id is not None
        ):
            touched_customers.setdefault(int(obj.team_id), set()).add(int(obj.customer_id))

    for obj in (*session.new, *session.dirty):
        if isinstance(obj, Customer) and obj.id is not None:
            touched_customers.setdefault(int(obj.team_id), set()).add(int(obj.id))
        elif isinstance(obj, Contact) and obj.id is not None:
            upserted_contacts.setdefault(int(obj.team_id), []).append(obj)
        elif isinstance(obj, Opportunity) and obj.id is not None:
            upserted_opps.setdefault(int(obj.team_id), []).append(obj)
        elif isinstance(obj, Contract) and obj.id is not None:
            upserted_contracts.setdefault(int(obj.team_id), []).append(obj)
        elif isinstance(obj, InvoiceApplication) and obj.id is not None:
            upserted_invoices.setdefault(int(obj.team_id), []).append(obj)
        elif (isinstance(obj, CustomerIdentityTerm) and obj.customer_id is not None) or (
            isinstance(obj, CustomerFact) and obj.fact_type == "alias" and obj.customer_id is not None
        ):
            touched_customers.setdefault(int(obj.team_id), set()).add(int(obj.customer_id))

    has_work = bool(
        touched_customers
        or deleted_customers
        or deleted_entities
        or upserted_contacts
        or upserted_opps
        or upserted_contracts
        or upserted_invoices
    )
    if not has_work:
        return

    conn = session.connection()
    if not _has_search_table(conn):
        return

    session.info["_global_search_syncing"] = True
    try:
        for team_id, customer_id in deleted_customers:
            _delete_customer_tree(conn, team_id, customer_id)
        for team_id, entity_type, entity_id in deleted_entities:
            _delete_entry(conn, team_id, entity_type, entity_id)
        for team_id, customer_ids in touched_customers.items():
            _sync_customers_and_children(conn, team_id, customer_ids)
        all_teams = set(upserted_contacts) | set(upserted_opps) | set(upserted_contracts) | set(upserted_invoices)
        for team_id in all_teams:
            already_synced_cids = touched_customers.get(team_id, set())
            contacts = [c for c in upserted_contacts.get(team_id, []) if int(c.customer_id) not in already_synced_cids]
            opps = [o for o in upserted_opps.get(team_id, []) if int(o.customer_id) not in already_synced_cids]
            contracts = [
                ct for ct in upserted_contracts.get(team_id, []) if int(ct.customer_id) not in already_synced_cids
            ]
            invoices = [
                inv for inv in upserted_invoices.get(team_id, []) if int(inv.customer_id) not in already_synced_cids
            ]
            _sync_single_entities(
                conn,
                team_id,
                contacts=contacts,
                opportunities=opps,
                contracts=contracts,
                invoices=invoices,
            )
    finally:
        session.info["_global_search_syncing"] = False


def register_global_search_listeners() -> None:
    """Attach transaction-scoped global search index listeners once per process."""
    global _LISTENERS_REGISTERED
    if _LISTENERS_REGISTERED:
        return
    event.listen(Session, "after_flush", _after_flush)
    _LISTENERS_REGISTERED = True


def backfill_global_search_index(conn: Connection, *, batch_size: int = 200) -> int:
    """Idempotently backfill all teams' existing searchable entities into ``crm_global_search_entries``."""
    if not _has_search_table(conn) or not inspect(conn).has_table(Customer.__tablename__):
        return 0
    rows = conn.execute(select(Customer.team_id, Customer.id).order_by(Customer.team_id, Customer.id)).all()
    by_team: dict[int, list[int]] = {}
    for team_id, customer_id in rows:
        by_team.setdefault(int(team_id), []).append(int(customer_id))
    total_customers = 0
    for team_id, cids in by_team.items():
        for offset in range(0, len(cids), batch_size):
            batch = set(cids[offset : offset + batch_size])
            _sync_customers_and_children(conn, team_id, batch)
            total_customers += len(batch)
    # Remove any stale entries referencing deleted contracts
    if inspect(conn).has_table(Contract.__tablename__):
        deleted_contracts = conn.execute(
            select(Contract.team_id, Contract.id).where(Contract.deleted_at.isnot(None))
        ).all()
        for team_id, contract_id in deleted_contracts:
            conn.execute(
                delete(_TABLE).where(
                    and_(
                        _TABLE.c.team_id == int(team_id),
                        _TABLE.c.entity_type == GlobalSearchEntityType.CONTRACT,
                        _TABLE.c.entity_id == int(contract_id),
                    )
                )
            )
    return total_customers
