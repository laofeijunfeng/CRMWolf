# ruff: noqa: RUF001 -- Chinese copy uses native punctuation.
"""Team conventions (CRM-294): guidance the assistant always follows and knowledge it looks up on demand.

Writing needs ``assistant:convention:manage:team``; every other member reads published bodies only.
A convention shapes wording and supplies reference text. It never widens permissions, replaces a
registered metric rule or skips a confirmation.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from app.core.config import get_settings
from app.crud.permission import permission_crud
from app.models.assistant_settings import AssistantTeamConvention
from app.schemas.assistant_settings import ConventionView
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.schemas.assistant_settings import ConventionKind, ConventionStatus

logger = logging.getLogger(__name__)

CONFLICT_MESSAGE = "这份约定已在别处修改，请刷新后再试"
GUIDANCE_BUDGET_MESSAGE = "生效中的指导合计超过 3 万字，请精简后再发布"
UNPUBLISHED_MESSAGE = "这份约定还没有发布，发布后才能启用或关闭"


class ConventionConflict(ValueError):
    """The convention changed after the caller read it; the caller must refresh and retry."""


def _status(row: AssistantTeamConvention) -> ConventionStatus:
    if row.published_body is None:
        return "draft"
    return "published" if row.enabled else "disabled"


def view(row: AssistantTeamConvention, *, can_manage: bool) -> ConventionView:
    draft_differs = row.draft_body != row.published_body
    return ConventionView(
        public_id=row.public_id,
        kind=cast("ConventionKind", row.kind),
        title=row.title,
        # A convention manager works on the draft; everybody else only ever sees what was published.
        body=row.draft_body if can_manage and draft_differs else row.published_body or "",
        draft_body=row.draft_body if can_manage and draft_differs else None,
        status=_status(row),
        enabled=row.enabled,
        version=row.version,
        published_at=row.published_at,
        last_modified_time=row.last_modified_time,
    )


def _holds_manage_permission(db: Session, *, team_id: int, user_id: int) -> bool:
    return any(
        permission.code == "assistant:convention:manage:team"
        for permission in permission_crud.get_user_permissions(db, user_id, team_id)
    )


def can_manage(db: Session, *, team_id: int, user_id: int) -> bool:
    """Only the granted catalog permission decides; no role name, preference or convention is consulted."""
    return _holds_manage_permission(db, team_id=team_id, user_id=user_id)


def list_for(db: Session, *, team_id: int, user_id: int, can_manage: bool | None = None) -> list[ConventionView]:
    """Members get published bodies only; a convention manager also gets drafts and unpublished rows."""
    manage = can_manage if can_manage is not None else _holds_manage_permission(db, team_id=team_id, user_id=user_id)
    query = db.query(AssistantTeamConvention).filter(AssistantTeamConvention.team_id == team_id)
    if not manage:
        query = query.filter(AssistantTeamConvention.published_body.isnot(None))
    return [view(row, can_manage=manage) for row in query.order_by(AssistantTeamConvention.id).all()]


def create(
    db: Session, *, team_id: int, user_id: int, kind: ConventionKind, title: str, body: str
) -> ConventionView:
    row = AssistantTeamConvention(team_id=team_id, kind=kind, title=title, draft_body=body, created_by=user_id)
    db.add(row)
    db.commit()
    db.refresh(row)
    return view(row, can_manage=True)


def update(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    expected_version: int,
    title: str | None = None,
    body: str | None = None,
) -> ConventionView:
    """Edit the draft only; what is published stays in effect until the next publish."""
    row = _owned(db, team_id=team_id, public_id=public_id)
    _check_version(row, expected_version)
    if title is not None:
        row.title = title
    if body is not None:
        row.draft_body = body
    row.version += 1
    db.commit()
    db.refresh(row)
    return view(row, can_manage=True)


def publish(db: Session, *, team_id: int, user_id: int, public_id: str, expected_version: int) -> ConventionView:
    row = _owned(db, team_id=team_id, public_id=public_id)
    _check_version(row, expected_version)
    if row.kind == "guidance" and row.enabled:
        _check_guidance_budget(db, team_id=team_id, body=row.draft_body, exclude=row.id)
    row.published_body = row.draft_body
    row.published_at = business_now()
    row.published_by = user_id
    row.version += 1
    db.commit()
    db.refresh(row)
    logger.info(
        "assistant_convention_published team=%s convention=%s kind=%s version=%s",
        team_id,
        row.public_id,
        row.kind,
        row.version,
    )
    return view(row, can_manage=True)


def set_enabled(
    db: Session, *, team_id: int, public_id: str, enabled: bool, expected_version: int
) -> ConventionView:
    """Turn a published convention on or off; an unpublished one has nothing to switch."""
    row = _owned(db, team_id=team_id, public_id=public_id)
    _check_version(row, expected_version)
    if row.published_body is None:
        raise ValueError(UNPUBLISHED_MESSAGE)
    if enabled and row.kind == "guidance":
        _check_guidance_budget(db, team_id=team_id, body=row.published_body, exclude=row.id)
    row.enabled = enabled
    row.version += 1
    db.commit()
    db.refresh(row)
    return view(row, can_manage=True)


def delete(db: Session, *, team_id: int, public_id: str, expected_version: int) -> None:
    row = _owned(db, team_id=team_id, public_id=public_id)
    _check_version(row, expected_version)
    db.delete(row)
    db.commit()


def _owned(db: Session, *, team_id: int, public_id: str) -> AssistantTeamConvention:
    # The row lock makes the version compare-and-set atomic on MySQL; SQLite ignores it.
    # Another team's convention answers exactly like a missing one.
    row = (
        db.query(AssistantTeamConvention)
        .filter_by(team_id=team_id, public_id=public_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        raise LookupError("这份约定不存在")
    return row


def _check_version(row: AssistantTeamConvention, expected_version: int) -> None:
    if row.version != expected_version:
        raise ConventionConflict(CONFLICT_MESSAGE)


def _check_guidance_budget(db: Session, *, team_id: int, body: str, exclude: int) -> None:
    """Guidance that stays in effect after this write must fit the budget the prompt can carry."""
    in_effect = (
        db.query(AssistantTeamConvention.published_body)
        .filter(
            AssistantTeamConvention.team_id == team_id,
            AssistantTeamConvention.kind == "guidance",
            AssistantTeamConvention.enabled.is_(True),
            AssistantTeamConvention.published_body.isnot(None),
            AssistantTeamConvention.id != exclude,
        )
        .all()
    )
    used = sum(len(published) for (published,) in in_effect if published)
    if used + len(body) > int(get_settings().ASSISTANT_GUIDANCE_MAX_CHARS):
        raise ValueError(GUIDANCE_BUDGET_MESSAGE)


__all__ = [
    "CONFLICT_MESSAGE",
    "ConventionConflict",
    "can_manage",
    "create",
    "delete",
    "list_for",
    "publish",
    "set_enabled",
    "update",
    "view",
]
