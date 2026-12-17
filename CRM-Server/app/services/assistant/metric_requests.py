"""Metric registration request persistence and status context (CRM-293)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import desc

from app.models.assistant_metric_request import AssistantMetricRequest
from app.schemas.assistant_metric_request import MetricRequestView

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant_conversation import AssistantConversationEntry


def view(row: AssistantMetricRequest) -> MetricRequestView:
    return MetricRequestView(
        public_id=str(row.public_id),
        title=row.title,
        definition_text=row.definition_text,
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
        raise ValueError("这个登记动作已失效，请重新回答后再试。")  # noqa: RUF001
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
    title = " / ".join(labels)[:200] if labels else f"{resource} 指标"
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
        definition_text=str(query),
        resource=resource,
        query_json=query,
        threshold_field=str(payload.get("threshold_field") or "") or None,
        threshold_value=threshold_value,
        source_conversation_id=entry.conversation_id,
        source_entry_id=entry.public_id,
        action_id=action_id,
        status="PENDING",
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


def decide(
    db: Session,
    *,
    team_id: int,
    public_id: str,
    admin_user_id: int,
    approved: bool,
    note: str,
) -> MetricRequestView:
    row = (
        db.query(AssistantMetricRequest)
        .filter_by(team_id=team_id, public_id=public_id)
        .with_for_update()
        .one_or_none()
    )
    if row is None:
        raise ValueError("指标登记申请不存在。")
    if row.status != "PENDING":
        raise ValueError("这个申请已经处理过。")
    row.status = "APPROVED" if approved else "REJECTED"
    row.admin_user_id = admin_user_id
    row.admin_note = note or None
    db.commit()
    db.refresh(row)
    return view(row)


def recent_for_user(db: Session, *, team_id: int, user_id: int, limit: int = 5) -> list[dict[str, object]]:
    rows = (
        db.query(AssistantMetricRequest)
        .filter(AssistantMetricRequest.team_id == team_id, AssistantMetricRequest.user_id == user_id)
        .order_by(desc(AssistantMetricRequest.id))
        .limit(limit)
        .all()
    )
    return [
        {
            "title": row.title,
            "status": row.status,
            "resource": row.resource,
            "threshold_value": row.threshold_value,
            "created_time": row.created_time.isoformat(),
            "admin_note": row.admin_note,
        }
        for row in rows
    ]


__all__ = ["create_from_action", "decide", "list_for_team", "recent_for_user"]
