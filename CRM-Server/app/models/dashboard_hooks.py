"""Automatic SQLAlchemy status-transition logging for non-opportunity stateful CRM objects (CRM-314).

Opportunities and business journeys already persist stage history in
``crm_opportunity_stage_snapshots`` and ``crm_deal_journey_events``.
This module appends compact rows into ``crm_dashboard_status_transitions`` for
``lead``, ``contract``, ``payment_plan``, and ``invoice`` inside the same DB
transaction whenever a record is created or its ``status`` changes.

To keep isolated partial-table unit tests safe, every write checks whether
``crm_dashboard_status_transitions`` exists on the bound engine (caching positive
checks per engine via ``WeakSet``).
"""

from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING
from weakref import WeakSet

from sqlalchemy import event, insert, select
from sqlalchemy import inspect as sa_inspect

from app.models.contract import Contract
from app.models.dashboard import DashboardStatusTransition
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead
from app.models.payment import PaymentPlan
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.engine import Connection, Engine

_REGISTERED = False
_ENGINES_WITH_TABLE: WeakSet[Engine] = WeakSet()

_TRACKED_MODELS: tuple[tuple[type[object], str, str], ...] = (
    (Lead, "lead", "status"),
    (Contract, "contract", "status"),
    (PaymentPlan, "payment_plan", "status"),
    (InvoiceApplication, "invoice", "status"),
)


def _normalize_status_value(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, Enum):
        return str(value.value)
    return str(value)


def _table_available(connection: Connection) -> bool:
    engine = connection.engine
    if engine in _ENGINES_WITH_TABLE:
        return True
    if sa_inspect(connection).has_table(DashboardStatusTransition.__tablename__):
        _ENGINES_WITH_TABLE.add(engine)
        return True
    return False


def _resolve_operator_id(target: object) -> str | None:
    for attr in ("updated_by", "created_by", "applicant_id", "owner_id"):
        raw = getattr(target, attr, None)
        if raw is not None and str(raw).strip():
            return str(raw)
    return None


def _record_transition(
    connection: Connection,
    *,
    object_key: str,
    field_key: str,
    target: object,
    from_value: str | None,
    to_value: str | None,
) -> None:
    if to_value is None or from_value == to_value:
        return
    team_id = getattr(target, "team_id", None)
    record_id = getattr(target, "id", None)
    if team_id is None or record_id is None:
        return
    if not _table_available(connection):
        return
    connection.execute(
        insert(DashboardStatusTransition).values(
            team_id=int(team_id),
            object_key=object_key,
            field_key=field_key,
            record_id=int(record_id),
            from_value=from_value,
            to_value=to_value,
            occurred_at=business_now(),
            operator_id=_resolve_operator_id(target),
        )
    )


def _make_insert_listener(object_key: str, field_key: str) -> Callable[[object, Connection, object], None]:
    def _after_insert(_mapper: object, connection: Connection, target: object) -> None:
        to_val = _normalize_status_value(getattr(target, field_key, None))
        _record_transition(
            connection,
            object_key=object_key,
            field_key=field_key,
            target=target,
            from_value=None,
            to_value=to_val,
        )

    return _after_insert


def _make_before_update_listener(
    model_cls: type[object],
    field_key: str,
) -> Callable[[object, Connection, object], None]:
    info_key = f"_dashboard_prev_{field_key}"

    def _before_update(_mapper: object, connection: Connection, target: object) -> None:
        state = sa_inspect(target)
        if state is None:
            return
        attr = state.attrs.get(field_key)
        if attr is None:
            return
        hist = attr.history
        if not hist.has_changes():
            state.info.pop(info_key, None)
            return
        if hist.deleted:
            state.info[info_key] = hist.deleted[0]
            return
        # Attribute was expired before mutation (e.g. after commit() with expire_on_commit=True):
        # read exact pre-update column value before UPDATE runs.
        record_id = getattr(target, "id", None)
        table = getattr(model_cls, "__table__", None)
        if record_id is not None and table is not None and field_key in table.c:
            prev = connection.execute(select(table.c[field_key]).where(table.c.id == record_id)).scalar_one_or_none()
            state.info[info_key] = prev
        else:
            state.info.pop(info_key, None)

    return _before_update


def _make_update_listener(object_key: str, field_key: str) -> Callable[[object, Connection, object], None]:
    info_key = f"_dashboard_prev_{field_key}"

    def _after_update(_mapper: object, connection: Connection, target: object) -> None:
        state = sa_inspect(target)
        if state is None:
            return
        attr = state.attrs.get(field_key)
        if attr is None:
            return
        hist = attr.history
        if not hist.has_changes():
            state.info.pop(info_key, None)
            return
        old_raw = state.info.pop(info_key, hist.deleted[0] if hist.deleted else None)
        new_raw = hist.added[0] if hist.added else getattr(target, field_key, None)
        _record_transition(
            connection,
            object_key=object_key,
            field_key=field_key,
            target=target,
            from_value=_normalize_status_value(old_raw),
            to_value=_normalize_status_value(new_raw),
        )

    return _after_update


def register_dashboard_status_transition_hooks() -> None:
    """Register idempotent ORM listeners for tracked stateful CRM objects."""
    global _REGISTERED
    if _REGISTERED:
        return
    for model_cls, object_key, field_key in _TRACKED_MODELS:
        event.listen(model_cls, "after_insert", _make_insert_listener(object_key, field_key))
        event.listen(model_cls, "before_update", _make_before_update_listener(model_cls, field_key))
        event.listen(model_cls, "after_update", _make_update_listener(object_key, field_key))
    _REGISTERED = True
