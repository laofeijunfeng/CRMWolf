"""Metadata shapes of the record registry (CRM-305): registered fields and explicit visibility rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.services.agent.bi.semantic_registry import AGGREGABLE_FIELD_KINDS, FieldKind

if TYPE_CHECKING:
    from app.services.agent.query.schemas import CRMFilterOperator, CRMResource

# The record query speaks the closed ``CRMFilterOperator`` vocabulary; each list endpoint speaks its own
# list-query vocabulary. One direction only: a record operator is offered when the page catalog accepts
# the list-query operator it maps to.
RECORD_OPERATOR_BY_TYPE: dict[str, dict[str, str]] = {
    "text": {"eq": "eq", "neq": "neq", "contains": "contains", "is_null": "is_empty"},
    "enum": {"eq": "eq", "neq": "neq", "in": "in", "not_in": "not_in", "contains": "contains", "is_null": "is_empty"},
    "date": {"eq": "eq", "gte": "after", "lte": "before", "between": "between", "is_null": "is_empty"},
    "number": {
        "eq": "eq",
        "neq": "neq",
        "gt": "gt",
        "gte": "gte",
        "lt": "lt",
        "lte": "lte",
        "between": "between",
        "is_null": "is_empty",
    },
}


class RecordRegistryError(ValueError):
    """A record object registration violates the data-foundation invariants."""


@dataclass(frozen=True)
class RecordField:
    """One registered field of a queryable object: readable name, meaning type, capabilities, relation target."""

    key: str
    label: str
    kind: FieldKind
    # The list-query key to send when it differs from the response key (``name`` is filtered as ``journey_name``).
    catalog_key: str | None = None
    filter_ops: frozenset[CRMFilterOperator] = frozenset()
    sortable: bool = False
    entity: CRMResource | None = None
    # Any one of these lets the caller filter, sort, aggregate or read this field; empty = the object rule suffices.
    view_codes: frozenset[str] = frozenset()

    @property
    def aggregable(self) -> bool:
        return self.kind in AGGREGABLE_FIELD_KINDS

    @property
    def temporal(self) -> bool:
        return self.kind in {"date", "datetime"}

    @property
    def query_key(self) -> str:
        return self.catalog_key or self.key


@dataclass(frozen=True)
class ObjectAccess:
    """Explicit visibility rule of one object. The same page endpoint still decides every row.

    * ``view_codes``: any one grants querying the object; empty means every team member may query it.
    * ``extra_codes``: when not empty, any one of these is required *in addition* to ``view_codes``.
    * ``team_codes``: any one grants the team-wide scope; ``all_or_nothing`` marks team master data that is
    * ``team_denied_hint``: what to say when the object can never be queried team-wide (approvals, own tasks).
    * ``member_access``: an active customer collaboration membership also grants the own scope (never team-wide).
    """

    view_codes: frozenset[str] = frozenset()
    extra_codes: frozenset[str] = frozenset()
    team_codes: frozenset[str] = frozenset()
    all_or_nothing: bool = False
    member_access: bool = False
    own_scope_label: str = "仅本人"
    team_denied_hint: str | None = None

    def allows(self, permission_codes: frozenset[str], *, member: bool = False) -> bool:
        if self.view_codes and not self.view_codes & permission_codes and not (self.member_access and member):
            return False
        return not self.extra_codes or bool(self.extra_codes & permission_codes)

    def grants_team(self, permission_codes: frozenset[str]) -> bool:
        if not self.allows(permission_codes):
            return False
        if self.all_or_nothing:
            return True
        return bool(self.team_codes & permission_codes)

    def catalog_scope(self, permission_codes: frozenset[str]) -> str:
        return "all" if self.grants_team(permission_codes) else "own"

    def denied_message(self, label: str) -> str:
        text = f"没有查看{label}的权限，需要以下任一权限：{'、'.join(sorted(self.view_codes))}"
        if self.extra_codes:
            text += f"；并且需要以下任一权限：{'、'.join(sorted(self.extra_codes))}"
        return text

    def team_denied_message(self, label: str) -> str:
        if self.team_denied_hint:
            return self.team_denied_hint
        return f"查看全团队{label}需要 {' 或 '.join(sorted(self.team_codes))}"
