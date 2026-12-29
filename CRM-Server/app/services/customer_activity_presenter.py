"""Map a CustomerActivity row plus pre-resolved references to its API response (CRM-262).

Callers resolve users/customer/lead themselves so list endpoints can batch the lookups.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from app.schemas.customer_activity import CustomerActivityResponse
from app.services.customer_activity_kinds import get_activity_kind_meta

if TYPE_CHECKING:
    from app.models.customer_activity import CustomerActivity


def _loads(value: str | None) -> dict[str, object] | None:
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def customer_activity_response_fields(
    activity: CustomerActivity,
    *,
    creator_info: dict[str, str | None] | None,
    owner_info: dict[str, str | None] | None,
    customer_info: dict[str, str] | None,
    original_lead_public_id: str | None,
) -> dict[str, Any]:
    meta = get_activity_kind_meta(activity.activity_kind)
    return {
        "id": activity.id,
        "customer_id": customer_info["id"] if customer_info else None,
        "original_lead_id": original_lead_public_id,
        "deal_journey_id": activity.deal_journey_id,
        "activity_kind": activity.activity_kind,
        "activity_category": meta["category"],
        "activity_label": meta["label"],
        "title": activity.title,
        "source_content": activity.source_content,
        "submission_source": activity.submission_source,
        "submission_id": activity.submission_id,
        "content_json": _loads(activity.content_json),
        "summary": activity.summary,
        "brief_summary": activity.brief_summary,
        "processing_status": activity.processing_status,
        "processing_error": activity.processing_error,
        "processed_at": activity.processed_at,
        "next_follow_time": activity.next_follow_time,
        "next_follow_time_source": activity.next_follow_time_source,
        "next_action": activity.next_action,
        "next_action_source": activity.next_action_source,
        "occurred_at": activity.occurred_at,
        "creator_id": activity.creator_id,
        "owner_id": activity.owner_id,
        "created_time": activity.created_time,
        "updated_time": activity.updated_time,
        "creator_info": creator_info,
        "owner_info": owner_info,
        "customer_info": customer_info,
        "effectiveness_score": activity.effectiveness_score,
        "effectiveness_is_valid": activity.effectiveness_is_valid,
        "effectiveness_reason": activity.effectiveness_reason,
        "effectiveness_detail_json": activity.effectiveness_detail_json,
        "effectiveness_status": activity.effectiveness_status,
        "effectiveness_evaluated_time": activity.effectiveness_evaluated_time,
        "effectiveness_error_message": activity.effectiveness_error_message,
        "source_task_id": getattr(activity, "source_task_id", None),
        "mentioned_user_ids": list(getattr(activity, "mentioned_user_ids", None) or []),
        # end fields
    }


def present_customer_activity(
    activity: CustomerActivity,
    *,
    creator_info: dict[str, str | None] | None,
    owner_info: dict[str, str | None] | None,
    customer_info: dict[str, str] | None,
    original_lead_public_id: str | None,
    post_commit: dict[str, Any] | None = None,
    durable_work: dict[str, Any] | None = None,
    created_todo_public_id: str | None = None,
    granted_collaborator_user_ids: list[int] | None = None,
) -> CustomerActivityResponse:
    return CustomerActivityResponse(
        **customer_activity_response_fields(
            activity,
            creator_info=creator_info,
            owner_info=owner_info,
            customer_info=customer_info,
            original_lead_public_id=original_lead_public_id,
        ),
        post_commit=post_commit,
        durable_work=durable_work,
        created_todo_public_id=created_todo_public_id,
        granted_collaborator_user_ids=list(granted_collaborator_user_ids or []),
    )
