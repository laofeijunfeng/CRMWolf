# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

"""Metric registration request persistence and status context (CRM-293).

An approved request is the team's registered caliber (CRM-306): it is checked against the CRM-305 registries
when it is approved, so what the admin passed is something the query plane can still run.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import desc

from app.models.assistant_metric_request import AssistantMetricRequest
from app.schemas.assistant_metric_request import MetricRequestView
from app.services.agent.data.contracts import AggregateQuery
from app.services.agent.data.labels import object_label
from app.services.agent.data.measures import threshold_text, validate_registered_query
from app.services.agent.query.executor import CRMQueryExecutionError

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant_conversation import AssistantConversationEntry

STATUS_PENDING = "PENDING"
STATUS_APPROVED = "APPROVED"
STATUS_REJECTED = "REJECTED"
# Approved once, then switched off by an admin: it stays on record and no longer answers a threshold ask.
STATUS_RETIRED = "RETIRED"
# Rows written before CRM-306 kept ``str(query)`` here; their meaning is in ``query_json``.
_LEGACY_DEFINITION_PREFIX = "{"
_MAX_TITLE_LENGTH = 200


@dataclass(frozen=True)
class RegisteredCaliber:
    """An approved caliber the assistant applies by itself: the query is the registered threshold's query."""

    public_id: str
    title: str
    definition: str
    query: AggregateQuery


class InvalidDecision(ValueError):
    """The admin's decision cannot be stored as given; the API answers 422 with the reason."""

    status_code = 422


def restore_query(payload: object) -> AggregateQuery | None:
    """The stored caliber as a query, or None when it no longer fits the contract.

    A row comes from ``model_dump(mode="json")``: ``Decimal`` bounds are strings and the contract is strict,
    so the restore goes through JSON mode.
    """

    if not isinstance(payload, dict):
        return None
    try:
        return AggregateQuery.model_validate_json(json.dumps(payload, ensure_ascii=False))
    except ValueError:
        return None


def readable_definition(payload: object, fallback: str) -> str:
    """``合同 · 大合同占比 · 合同金额 ≥ ¥100万``: the caliber as a person reads it.

    ``fallback`` is returned when the stored caliber no longer parses.
    """

    query = restore_query(payload)
    if query is None:
        return fallback
    names = [ratio.label for ratio in query.ratios]
    names.extend(measure.label or measure.key for measure in query.measures)
    parts = [object_label(query.resource), " / ".join(dict.fromkeys(names)) or "指标"]
    if query.threshold is not None:
        parts.append(threshold_text(query.resource, query.threshold))
    return " · ".join(parts)


def view(row: AssistantMetricRequest) -> MetricRequestView:
    definition = row.definition_text
    if definition.startswith(_LEGACY_DEFINITION_PREFIX):
        definition = readable_definition(row.query_json, fallback=f"{object_label(row.resource)}指标")
    return MetricRequestView(
        public_id=str(row.public_id),
        title=row.title,
        definition_text=definition,
        resource=row.resource,
        status=row.status,
        threshold_field=row.threshold_field,
        threshold_value=row.threshold_value,
        admin_note=row.admin_note,
        created_time=row.created_time,
        updated_time=row.updated_time,
    )


def create_from_action(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    entry: AssistantConversationEntry,
    action_id: str,
) -> AssistantMetricRequest:
    existing = (
        db.query(AssistantMetricRequest)
        .filter_by(team_id=team_id, source_entry_id=entry.public_id, action_id=action_id)
        .one_or_none()
    )
    if existing is not None:
        return existing
    loop_actions = entry.command_json.get("loop_actions")
    if not isinstance(loop_actions, dict):
        raise ValueError("这条回答没有可登记的口径。")
    payload = loop_actions.get("metric_request")
    if not isinstance(payload, dict) or payload.get("action_id") != action_id:
        raise ValueError("这个登记动作已失效，请重新回答后再试。")
    query = payload.get("query")
    if not isinstance(query, dict):
        raise ValueError("这条回答没有可登记的查询定义。")
    labels: list[str] = []
    for key in ("measures", "ratios"):
        items = query.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("label"), str):
                    labels.append(str(item["label"]))
    resource = str(query.get("resource") or "metric")
    title = " / ".join(labels)[:_MAX_TITLE_LENGTH] if labels else f"{object_label(resource)}指标"
    threshold = query.get("threshold")
    threshold_value = None
    if isinstance(threshold, dict):
        if threshold.get("gte") is not None:
            threshold_value = f"≥ {threshold['gte']}"
        elif threshold.get("top_fraction") is not None:
            threshold_value = f"前 {threshold['top_fraction']}"
    row = AssistantMetricRequest(
        team_id=team_id,
        user_id=user_id,
        title=title,
        definition_text=readable_definition(query, fallback=title),
        resource=resource,
        query_json=query,
        threshold_field=str(payload.get("threshold_field") or "") or None,
        threshold_value=threshold_value,
        source_conversation_id=entry.conversation_id,
        source_entry_id=entry.public_id,
        action_id=action_id,
        status=STATUS_PENDING,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_for_team(db: Session, *, team_id: int, status: str | None = None, limit: int = 100) -> list[MetricRequestView]:
    query = db.query(AssistantMetricRequest).filter(AssistantMetricRequest.team_id == team_id)
    if status:
        query = query.filter(AssistantMetricRequest.status == status)
    rows = query.order_by(desc(AssistantMetricRequest.id)).limit(limit).all()
    return [view(row) for row in rows]


def list_own(db: Session, *, team_id: int, user_id: int, limit: int = 50) -> list[MetricRequestView]:
    """The member's own requests in this team, newest first: the status and outcome the assistant shows them."""

    rows = (
        db.query(AssistantMetricRequest)
        .filter(AssistantMetricRequest.team_id == team_id, AssistantMetricRequest.user_id == user_id)
        .order_by(desc(AssistantMetricRequest.id))
        .limit(limit)
        .all()
    )
    return [view(row) for row in rows]


def registered_calibers(
    db: Session, *, team_id: int, resource: str | None = None, field: str | None = None
) -> list[RegisteredCaliber]:
    """The team's calibers in effect, each one still runnable against the registries; oldest approval first.

    A caliber the registries no longer support (a field or rule retired after the approval) is left out here
    rather than failing the question; the admin list still shows it.
    """

    rows = (
        db.query(AssistantMetricRequest)
        .filter(AssistantMetricRequest.team_id == team_id, AssistantMetricRequest.status == STATUS_APPROVED)
        .order_by(AssistantMetricRequest.id)
        .all()
    )
    calibers: list[RegisteredCaliber] = []
    for row in rows:
        query = restore_query(row.query_json)
        if query is None or query.threshold is None:
            continue
        if resource is not None and query.resource != resource:
            continue
        if field is not None and query.threshold.field != field:
            continue
        try:
            validate_registered_query(query)
        except CRMQueryExecutionError:
            continue
        calibers.append(
            RegisteredCaliber(
                public_id=str(row.public_id),
                title=row.title,
                definition=readable_definition(row.query_json, fallback=row.title),
                query=query,
            )
        )
    return calibers


def _same_threshold(left: AggregateQuery, right: AggregateQuery) -> bool:
    if left.threshold is None or right.threshold is None:
        return False
    return json.dumps(left.threshold.model_dump(mode="json"), sort_keys=True) == json.dumps(
        right.threshold.model_dump(mode="json"), sort_keys=True
    )


def _ensure_registrable(db: Session, row: AssistantMetricRequest) -> None:
    """An approval only lands on a caliber the query plane can still run and that is not already in effect."""

    query = restore_query(row.query_json)
    if query is None:
        raise InvalidDecision("这条口径已不符合当前查询约定，不能通过。")
    if query.threshold is None:
        raise InvalidDecision("这条口径没有门槛，不能登记为常用指标。")
    try:
        validate_registered_query(query)
    except CRMQueryExecutionError as exc:
        raise InvalidDecision(f"这条口径不能通过：{exc.error.message}") from exc
    approved = db.query(AssistantMetricRequest).filter(
        AssistantMetricRequest.team_id == row.team_id,
        AssistantMetricRequest.status == STATUS_APPROVED,
        AssistantMetricRequest.id != row.id,
    ).all()
    for other in approved:
        other_query = restore_query(other.query_json)
        if other_query is not None and other_query.resource == query.resource and _same_threshold(query, other_query):
            raise InvalidDecision(f"已有一条相同的生效口径「{other.title}」，不用重复通过。")


def _locked_request(db: Session, *, team_id: int, public_id: str) -> AssistantMetricRequest:
    row = (
        db.query(AssistantMetricRequest)
        .filter_by(team_id=team_id, public_id=public_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        raise ValueError("指标登记申请不存在。")
    return row


def decide(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    admin_user_id: int,
    approved: bool,
    note: str,
) -> MetricRequestView:
    """Apply the admin's decision; a rejection carries its reason, a refusal to approve explains what is wrong."""

    row = _locked_request(db, team_id=team_id, public_id=public_id)
    if row.status != STATUS_PENDING:
        raise ValueError("这个申请已经处理过。")
    reason = note.strip()
    if approved:
        _ensure_registrable(db, row)
    elif not reason:
        # The submitter only ever learns why from this line; a rejection without it tells them nothing.
        raise InvalidDecision("请填写不通过理由，提交人将据此修改口径。")
    row.status = STATUS_APPROVED if approved else STATUS_REJECTED
    row.admin_user_id = admin_user_id
    row.admin_note = reason or None
    db.commit()
    db.refresh(row)
    return view(row)


def retire(db: Session, *, team_id: int, public_id: str, admin_user_id: int, note: str) -> MetricRequestView:
    """Switch an approved caliber off: it stays on record with the reason and no longer answers a threshold ask."""

    row = _locked_request(db, team_id=team_id, public_id=public_id)
    if row.status != STATUS_APPROVED:
        # Answered like a decision on a handled request (409): the admin's page rereads the list on that status.
        raise ValueError("这条口径已不在生效中。")
    reason = note.strip()
    if not reason:
        raise InvalidDecision("请填写停用理由。")
    row.status = STATUS_RETIRED
    row.admin_user_id = admin_user_id
    row.admin_note = reason
    db.commit()
    db.refresh(row)
    return view(row)


__all__ = [
    "STATUS_APPROVED",
    "STATUS_PENDING",
    "STATUS_REJECTED",
    "STATUS_RETIRED",
    "InvalidDecision",
    "RegisteredCaliber",
    "create_from_action",
    "decide",
    "list_for_team",
    "list_own",
    "readable_definition",
    "registered_calibers",
    "restore_query",
    "retire",
    "view",
]
