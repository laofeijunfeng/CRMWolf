"""Records the user pointed the assistant at: a customer, an opportunity or a contract (CRM-294).

The client only names them (`@` pick or the page it came from); existence, team and visibility are
checked here against the same rules the timeline uses, and the model only ever sees the resolved name.
"""

# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from sqlalchemy.exc import SQLAlchemyError

from app.models.customer import Customer
from app.models.opportunity import Opportunity
from app.services.agent.data.timeline import resolve_visible_subject
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import EntityRef

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

    from app.models.contract import Contract
    from app.schemas.assistant_conversation import ConversationRecordRef
    from app.services.agent.query.schemas import CRMResource

UNVIEWABLE_RECORD_MESSAGE = "指定的记录不存在或你没有查看权限，请重新选择。"
RECORD_KINDS: frozenset[str] = frozenset({"customer", "opportunity", "contract"})


class UnviewableRecordError(ValueError):
    """The named record is missing, belongs to another team, or is outside the caller's read scope."""


@dataclass(frozen=True)
class ResolvedRecord:
    kind: str
    id: str
    name: str


def _display_name(found: Customer | Opportunity | Contract, fallback_id: str) -> str:
    """The record's own name, clipped to chip length; an unnamed record is shown by its id."""

    name = (
        found.account_name
        if isinstance(found, Customer)
        else found.opportunity_name
        if isinstance(found, Opportunity)
        else found.contract_name
    )
    cleaned = (name or "").strip()
    return cleaned[:200] if cleaned else fallback_id


def resolve_records(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    records: Sequence[ConversationRecordRef],
    permission_codes: frozenset[str],
) -> list[ResolvedRecord]:
    """Validate and name every record the request points at; fail closed on the first unviewable one."""

    resolved: list[ResolvedRecord] = []
    for record in records:
        if record.kind not in RECORD_KINDS:
            raise UnviewableRecordError(UNVIEWABLE_RECORD_MESSAGE)
        subject = EntityRef(
            ref_id=f"{record.kind}:{record.id}",
            resource=cast("CRMResource", record.kind),
            public_id=record.id,
            display_name=record.id,
        )
        try:
            found = resolve_visible_subject(
                db, team_id=team_id, user_id=str(user_id), permission_codes=permission_codes, subject=subject
            )
        except (CRMQueryExecutionError, ValueError, SQLAlchemyError) as exc:
            raise UnviewableRecordError(UNVIEWABLE_RECORD_MESSAGE) from exc
        resolved.append(ResolvedRecord(kind=record.kind, id=record.id, name=_display_name(found, record.id)))
    return resolved
