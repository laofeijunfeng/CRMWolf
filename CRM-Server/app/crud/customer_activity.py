import json
import logging
from datetime import datetime

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.crud.deal_journey import deal_journey_crud
from app.models.customer_activity import CustomerActivity
from app.models.customer_activity_deletion import CustomerActivityDeletionTombstone
from app.models.lead import LeadFollowUp
from app.schemas.customer_activity import CustomerActivityCreate
from app.services.customer_activity_brief_summary import normalize_brief_summary
from app.services.customer_activity_contracts import CustomerActivitySubmissionSource
from app.services.customer_activity_kinds import get_activity_kind_meta
from app.services.customer_activity_meeting_markdown import (
    build_meeting_markdown_summary,
    strip_internal_action_ids,
)
from app.services.legacy_customer_activity_adapter import activity_kind_from_legacy_lead_method
from app.utils.time import business_now


class CustomerActivityJourneyNotFoundError(LookupError):
    """The requested deal journey does not belong to the activity's customer and team."""


logger = logging.getLogger(__name__)

JSONPrimitive = str | int | float | bool | None
JSONValue = JSONPrimitive | list["JSONValue"] | dict[str, "JSONValue"]
JSONObject = dict[str, JSONValue]
ACTIVITY_MARKDOWN_FORMAT_VERSION = 4
_HISTORICAL_PRESERVED_CONTENT_KEYS = (
    "participants",
    "next_action",
    "next_follow_time_text",
    "next_step_summary",
    "action_items",
    "next_action_absence_reason",
)


def target_markdown_format_version(activity_kind: str | None = None) -> int:
    del activity_kind
    return ACTIVITY_MARKDOWN_FORMAT_VERSION


def has_markdown_format_version(
    raw_content_json: str | dict[str, object] | None,
    *,
    min_version: int | None = None,
    activity_kind: str | None = None,
) -> bool:
    required_version = (
        min_version
        if min_version is not None
        else target_markdown_format_version(activity_kind)
    )
    parsed: object
    if isinstance(raw_content_json, dict):
        parsed = raw_content_json
    elif isinstance(raw_content_json, str) and raw_content_json.strip():
        try:
            parsed = json.loads(raw_content_json)
        except ValueError:
            return False
    else:
        return False
    if not isinstance(parsed, dict):
        return False
    version = parsed.get("markdown_format_version")
    return isinstance(version, int) and not isinstance(version, bool) and version >= required_version


def stamp_markdown_format_version(
    content_json: JSONObject | None,
    *,
    activity_kind: str | None = None,
    version: int | None = None,
) -> JSONObject:
    stamped: JSONObject = dict(content_json) if isinstance(content_json, dict) else {}
    stamped["markdown_format_version"] = (
        version if version is not None else target_markdown_format_version(activity_kind)
    )
    return stamped


def _json_dumps(value: JSONValue) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)
def _default_content_json(activity_kind: str, source_content: str, next_action: str | None = None) -> JSONObject:
    del activity_kind
    return {
        "content": source_content,
        "participants": {"internal": [], "customer": []},
        "action_items": [],
        "risks": [],
        "next_action": next_action or "",
        "next_follow_time_text": "",
        "next_action_absence_reason": "",
    }


def _upsert_customer_activity_evidence(
    db: Session,
    activity: CustomerActivity,
    *,
    commit: bool = True,
    required: bool = False,
) -> None:
    try:
        from app.services.customer_vector_document_service import customer_vector_document_service

        customer_vector_document_service.upsert_customer_activity(db, activity, commit=commit)
    except Exception:
        logger.exception("客户活动证据元数据写入失败: activity_id=%s", activity.id)
        if required:
            raise


def _mark_customer_activity_evidence_deleted(db: Session, activity: CustomerActivity) -> None:
    activity_id = activity.id
    try:
        from app.services.customer_vector_document_service import customer_vector_document_service

        customer_vector_document_service.mark_customer_activity_deleted(db, activity, commit=False)
    except Exception:
        logger.exception("客户活动证据元数据删除标记失败: activity_id=%s", activity_id)
        raise


POST_COMMIT_RELEVANT_FIELDS = frozenset(
    {
        "activity_kind",
        "source_content",
        "content_json",
        "summary",
        "next_follow_time",
        "next_follow_time_source",
        "next_action",
        "next_action_source",
        "occurred_at",
        "owner_id",
        "customer_id",
    }
)


def _post_commit_value(value: object) -> object:
    """Normalize mutable/serialized activity values before revision comparison."""

    if isinstance(value, dict):
        return _json_dumps(value)
    return value


def _post_commit_fields_changed(db_obj: CustomerActivity, values: dict[str, object]) -> bool:
    return any(
        field in POST_COMMIT_RELEVANT_FIELDS
        and _post_commit_value(getattr(db_obj, field, None)) != _post_commit_value(value)
        for field, value in values.items()
    )


class CustomerActivityCRUD:
    def get_by_id(self, db: Session, activity_id: int, team_id: int | None = None) -> CustomerActivity | None:
        query = db.query(CustomerActivity).filter(CustomerActivity.id == activity_id)
        if team_id is not None:
            query = query.filter(CustomerActivity.team_id == team_id)
        return query.first()

    def get_by_submission_id(
        self,
        db: Session,
        *,
        team_id: int,
        submission_id: str,
    ) -> CustomerActivity | None:
        return (
            db.query(CustomerActivity)
            .filter(
                CustomerActivity.team_id == team_id,
                CustomerActivity.submission_id == submission_id,
            )
            .one_or_none()
        )

    def get_by_customer_id(
        self,
        db: Session,
        customer_id: int,
        team_id: int | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[CustomerActivity], int]:
        query = db.query(CustomerActivity).filter(CustomerActivity.customer_id == customer_id)
        if team_id is not None:
            query = query.filter(CustomerActivity.team_id == team_id)
        total = query.count()
        activities = (
            query.order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )
        activities.reverse()
        return activities, total

    def get_latest_by_customer_id(self, db: Session, *, customer_id: int, team_id: int) -> CustomerActivity | None:
        return (
            db.query(CustomerActivity)
            .filter(CustomerActivity.team_id == team_id, CustomerActivity.customer_id == customer_id)
            .order_by(CustomerActivity.occurred_at.desc(), CustomerActivity.id.desc())
            .first()
        )

    def get_by_original_lead_id(
        self,
        db: Session,
        lead_id: int,
        team_id: int | None = None,
    ) -> list[CustomerActivity]:
        query = db.query(CustomerActivity).filter(CustomerActivity.original_lead_id == lead_id)
        if team_id is not None:
            query = query.filter(CustomerActivity.team_id == team_id)
        return query.order_by(CustomerActivity.occurred_at.asc(), CustomerActivity.id.asc()).all()

    def get_unfinished_ai_activities(self, db: Session, limit: int = 100) -> list[CustomerActivity]:
        return (
            db.query(CustomerActivity)
            .filter(
                or_(
                    CustomerActivity.processing_status.in_(["PENDING", "PROCESSING"]),
                    CustomerActivity.effectiveness_status == "GENERATING",
                )
            )
            .order_by(CustomerActivity.updated_time.asc(), CustomerActivity.id.asc())
            .limit(limit)
            .all()
        )

    def create(
        self,
        db: Session,
        obj_in: CustomerActivityCreate,
        customer_id: int,
        creator_id: str,
        team_id: int,
        operator_name: str | None = None,
        original_lead_id: int | None = None,
        owner_id: str | None = None,
        submission_source: str | None = None,
        submission_id: str | None = None,
        submission_fingerprint: str | None = None,
        source_task_id: int | None = None,
        commit: bool = True,
    ) -> CustomerActivity:
        from app.services.deal_journey_service import deal_journey_service
        from app.services.operation_log_service import operation_log_service

        data = obj_in.model_dump()
        binding_mode = data.pop("deal_journey_binding_mode", "auto")
        data.pop("grant_collaborator_user_ids", None)
        data.pop("attached_todo", None)
        raw_mentions = data.pop("mentioned_user_ids", None)
        normalized_mentions: list[int] = []
        if isinstance(raw_mentions, list):
            seen_mentions: set[int] = set()
            for uid in raw_mentions:
                try:
                    int_uid = int(uid)
                except (TypeError, ValueError):
                    continue
                if int_uid > 0 and int_uid not in seen_mentions:
                    seen_mentions.add(int_uid)
                    normalized_mentions.append(int_uid)
        data["mentioned_user_ids"] = normalized_mentions or None
        if source_task_id is not None:
            data["source_task_id"] = source_task_id
        effectiveness_detail = data.get("effectiveness_detail_json")
        if isinstance(effectiveness_detail, (dict, list)):
            data["effectiveness_detail_json"] = _json_dumps(effectiveness_detail)
        content_json = data.pop("content_json", None) or _default_content_json(
            data["activity_kind"],
            data["source_content"],
            data.get("next_action"),
        )
        data["customer_id"] = customer_id
        data["creator_id"] = creator_id
        data["owner_id"] = owner_id or creator_id
        data["team_id"] = team_id
        data["activity_revision"] = 1
        data["submission_source"] = (
            submission_source
            or data.get("submission_source")
            or CustomerActivitySubmissionSource.FORM.value
        )
        data["content_json"] = _json_dumps(content_json)
        data["submission_id"] = submission_id or data.get("submission_id")
        data["submission_fingerprint"] = submission_fingerprint
        data["occurred_at"] = data.get("occurred_at") or business_now()
        if data.get("next_follow_time") is not None and not data.get("next_follow_time_source"):
            data["next_follow_time_source"] = "USER"
        if data.get("next_action") and not data.get("next_action_source"):
            data["next_action_source"] = "USER"
        if original_lead_id:
            data["original_lead_id"] = original_lead_id

        if data.get("summary") is None:
            data["summary"] = self.build_summary(data["activity_kind"], content_json, data["source_content"])
        if data.get("title") is None:
            data["title"] = self.build_title(data["activity_kind"], content_json)

        journey_public_id = data.pop("deal_journey_public_id", None)
        journey = None
        if binding_mode == "customer_only":
            journey = None
        elif journey_public_id is not None:
            journey = deal_journey_crud.get_by_public_id(db, journey_public_id, team_id, customer_id=customer_id)
            if journey is None:
                raise CustomerActivityJourneyNotFoundError("业务旅程不存在或不属于当前客户")
        else:
            try:
                journey = deal_journey_service.infer_for_customer(
                    db, customer_id, team_id, operator_user_id=creator_id
                )
            except TypeError:
                journey = deal_journey_service.infer_for_customer(db, customer_id, team_id)
        if journey:
            data["deal_journey_id"] = journey.id
        db_obj = CustomerActivity(**data)
        db.add(db_obj)
        db.flush()

        from app.models.deal_journey import DealJourneyEventType, DealJourneySourceType

        label = get_activity_kind_meta(db_obj.activity_kind)["label"]
        is_assistant2 = db_obj.submission_source == CustomerActivitySubmissionSource.ASSISTANT_2.value
        deal_journey_service.record_event(
            db,
            deal_journey_id=db_obj.deal_journey_id,
            team_id=team_id,
            customer_id=customer_id,
            event_type=DealJourneyEventType.ACTIVITY_ADDED,
            source_type=DealJourneySourceType.CUSTOMER_ACTIVITY,
            source_id=db_obj.id,
            event_time=db_obj.occurred_at,
            actor_id=creator_id,
            summary=f"新增客户活动: {label}",
            metadata={"submission_source": db_obj.submission_source},
            enqueue_customer_intelligence=not is_assistant2,
        )
        if (
            db_obj.id is not None
            and db_obj.deal_journey_id is None
            and db_obj.submission_source != CustomerActivitySubmissionSource.AUTOMATION.value
        ):
            from app.services.automation.events import enqueue_deal_journey_event

            enqueue_deal_journey_event(
                db,
                team_id=team_id,
                customer_id=customer_id,
                deal_journey_id=None,
                event_type=DealJourneyEventType.ACTIVITY_ADDED,
                source_type=DealJourneySourceType.CUSTOMER_ACTIVITY,
                source_id=int(db_obj.id),
                event_time=db_obj.occurred_at,
                actor_id=creator_id,
                summary=f"新增客户活动: {label}",
                metadata={"submission_source": db_obj.submission_source},
            )


        operation_log_service.log_customer_activity(
            db=db,
            customer_id=customer_id,
            activity_content=db_obj.summary or db_obj.source_content,
            activity_kind=label,
            operator_id=creator_id,
            operator_name=operator_name,
            next_follow_time=db_obj.next_follow_time.strftime("%Y-%m-%d") if db_obj.next_follow_time else None,
            next_action=db_obj.next_action,
            team_id=team_id,
            activity_id=db_obj.id,
            commit=False,
            required=is_assistant2,
        )
        _upsert_customer_activity_evidence(db, db_obj, commit=False, required=is_assistant2)
        if commit:
            db.commit()
            db.refresh(db_obj)
        else:
            db.flush()
        return db_obj

    def migrate_from_lead(
        self,
        db: Session,
        lead_id: int,
        new_customer_id: int,
        team_id: int,
        *,
        commit: bool = True,
    ) -> list[CustomerActivity]:
        lead_follow_ups = db.query(LeadFollowUp).filter(
            LeadFollowUp.lead_id == lead_id, LeadFollowUp.team_id == team_id,
        ).all()
        migrated = []
        for lead_follow_up in lead_follow_ups:
            kind = activity_kind_from_legacy_lead_method(lead_follow_up.method)
            content_json = _default_content_json(kind, lead_follow_up.content, lead_follow_up.next_action)
            activity = CustomerActivity(
                customer_id=new_customer_id,
                team_id=team_id,
                submission_source=CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value,
                deal_journey_id=None,
                original_lead_id=lead_id,
                activity_kind=kind,
                title=self.build_title(kind, content_json),
                source_content=lead_follow_up.content,
                content_json=_json_dumps(content_json),
                summary=self.build_summary(kind, content_json, lead_follow_up.content),
                processing_status="PENDING",
                processing_error=None,
                processed_at=None,
                effectiveness_status=None,
                effectiveness_error_message=None,
                next_follow_time=lead_follow_up.next_follow_time,
                next_follow_time_source="MIGRATED" if lead_follow_up.next_follow_time else None,
                next_action=lead_follow_up.next_action,
                next_action_source="MIGRATED" if lead_follow_up.next_action else None,
                occurred_at=lead_follow_up.created_time or business_now(),
                creator_id=lead_follow_up.creator_id,
                owner_id=lead_follow_up.creator_id,
                created_time=lead_follow_up.created_time,
            )
            db.add(activity)
            migrated.append(activity)
        if commit:
            db.commit()
            for activity in migrated:
                db.refresh(activity)
                _upsert_customer_activity_evidence(db, activity)
        else:
            db.flush()
            for activity in migrated:
                _upsert_customer_activity_evidence(db, activity, commit=False)
        return migrated


    @staticmethod
    def _lock_current_activity(db: Session, activity: CustomerActivity) -> CustomerActivity:
        # Lock the customer's publication fence before reading mutable source
        # identity. RR identity-map objects and snapshot SELECTs are not current.
        team_id, customer_id = activity.team_id, activity.customer_id
        with db.no_autoflush:
            current = (
                db.query(CustomerActivity)
                .filter(CustomerActivity.id == activity.id)
                .populate_existing()
                .with_for_update()
                .one_or_none()
            )
        if current is None or current.team_id != team_id or current.customer_id != customer_id:
            raise ValueError("客户活动归属已变化")
        return current

    def apply_finalization(
        self,
        db: Session,
        activity: CustomerActivity,
        *,
        title: str | None,
        content_json: JSONObject,
        summary: str | None,
        brief_summary: str | None = None,
        next_action: str | None,
        next_action_source: str | None,
        next_follow_time: datetime | None,
        next_follow_time_source: str | None,
        effectiveness_score: int | None = None,
        effectiveness_is_valid: bool | None = None,
        effectiveness_reason: str | None = None,
        effectiveness_detail_json: str | None = None,
        increment_revision: bool,
        commit: bool = True,
    ) -> CustomerActivity:
        """Persist one canonical structured-and-scored activity result."""

        activity = self._lock_current_activity(db, activity)
        if activity.submission_source == CustomerActivitySubmissionSource.CUTOVER_MIGRATION.value:
            next_action = None
            next_action_source = None
            next_follow_time = None
            next_follow_time_source = None
        final_content_json = (
            content_json
            if activity.submission_source == CustomerActivitySubmissionSource.ASSISTANT_2.value
            else stamp_markdown_format_version(
                content_json,
                activity_kind=activity.activity_kind,
            )
        )
        resolved_summary = strip_internal_action_ids(
            summary
            or self.build_summary(
                activity.activity_kind,
                final_content_json,
                activity.source_content,
            )
        )[:4000]
        structured_values: dict[str, object] = {
            "content_json": final_content_json,
            "summary": resolved_summary,
        }
        if isinstance(next_action, str):
            next_action = strip_internal_action_ids(next_action) or None
        if next_action is not None:
            structured_values["next_action"] = next_action
            structured_values["next_action_source"] = next_action_source or "AI_EXTRACTED"
        if next_follow_time is not None:
            structured_values["next_follow_time"] = next_follow_time
            structured_values["next_follow_time_source"] = next_follow_time_source or "AI_EXTRACTED"

        revision_changed = _post_commit_fields_changed(activity, structured_values)
        activity.title = title or self.build_title(activity.activity_kind, final_content_json)
        activity.content_json = _json_dumps(final_content_json)
        activity.summary = resolved_summary
        activity.brief_summary = normalize_brief_summary(brief_summary)
        if next_action is not None:
            activity.next_action = next_action
            activity.next_action_source = str(structured_values["next_action_source"])
        if next_follow_time is not None:
            activity.next_follow_time = next_follow_time
            activity.next_follow_time_source = str(structured_values["next_follow_time_source"])
        if increment_revision and revision_changed:
            activity.activity_revision = int(activity.activity_revision or 1) + 1

        now = business_now()
        activity.processing_status = "COMPLETED"
        activity.processing_error = None
        activity.processed_at = now
        activity.effectiveness_score = effectiveness_score
        activity.effectiveness_is_valid = effectiveness_is_valid
        activity.effectiveness_reason = effectiveness_reason
        activity.effectiveness_detail_json = effectiveness_detail_json
        if effectiveness_score is not None:
            activity.effectiveness_status = "COMPLETED"
            activity.effectiveness_evaluated_time = now
        else:
            activity.effectiveness_status = None
            activity.effectiveness_evaluated_time = None
        activity.effectiveness_error_message = None
        _upsert_customer_activity_evidence(db, activity, commit=False)
        if commit:
            db.commit()
            db.refresh(activity)
        else:
            db.flush()
        return activity

    @classmethod
    def _is_meaningful_content_value(cls, value: object) -> bool:
        if value is None:
            return False
        if isinstance(value, str):
            return bool(value.strip())
        if isinstance(value, list):
            return len(value) > 0
        if isinstance(value, dict):
            return any(cls._is_meaningful_content_value(v) for v in value.values())
        return True

    @classmethod
    def _merge_historical_content_json(
        cls,
        existing_content: JSONObject,
        incoming_content: JSONObject | None,
    ) -> JSONObject:
        merged: JSONObject = dict(existing_content)
        if not isinstance(incoming_content, dict):
            return merged
        for key, new_val in incoming_content.items():
            existing_val = existing_content.get(key)
            if key in _HISTORICAL_PRESERVED_CONTENT_KEYS and cls._is_meaningful_content_value(existing_val):
                merged[key] = existing_val
                continue
            if isinstance(existing_val, dict) and isinstance(new_val, dict):
                merged_nested = dict(existing_val)
                for sub_key, sub_val in new_val.items():
                    if cls._is_meaningful_content_value(sub_val) or sub_key not in merged_nested:
                        merged_nested[sub_key] = sub_val
                merged[key] = merged_nested
                continue
            if cls._is_meaningful_content_value(new_val) or key not in merged:
                merged[key] = new_val
        return merged

    def apply_historical_markdown_upgrade(
        self,
        db: Session,
        activity: CustomerActivity,
        *,
        title: str | None,
        content_json: JSONObject | None,
        summary: str | None,
        commit: bool = True,
    ) -> CustomerActivity:
        """Upgrade a legacy activity's Markdown summary while locking all historical facts."""

        resolved_summary = strip_internal_action_ids(summary or "").replace("\r\n", "\n").strip()[:4000]
        if not resolved_summary:
            raise ValueError("历史活动 Markdown 升级失败：模型未返回有效 summary")

        if not isinstance(content_json, dict):
            raise ValueError("历史活动 Markdown 升级失败：模型未返回有效 content_json")
        incoming_body = str(content_json.get("content") or "").strip()
        if not incoming_body:
            raise ValueError("历史活动 Markdown 升级失败：模型未返回有效 content_json.content")

        activity = self._lock_current_activity(db, activity)
        existing_content: JSONObject = {}
        if isinstance(activity.content_json, str) and activity.content_json.strip():
            try:
                parsed = json.loads(activity.content_json)
                if isinstance(parsed, dict):
                    existing_content = parsed
            except ValueError:
                existing_content = {}
        merged_content = self._merge_historical_content_json(existing_content, content_json)
        stamped_content_json = stamp_markdown_format_version(
            merged_content,
            activity_kind=activity.activity_kind,
        )
        if not (activity.title or "").strip() and title:
            activity.title = title.strip()[:255]
        activity.content_json = _json_dumps(stamped_content_json)
        activity.summary = resolved_summary
        if isinstance(activity.next_action, str) and "act_" in activity.next_action:
            activity.next_action = strip_internal_action_ids(activity.next_action) or None
        _upsert_customer_activity_evidence(db, activity, commit=False)
        if commit:
            db.commit()
            db.refresh(activity)
        else:
            db.flush()
        return activity

    def stamp_historical_markdown_version(
        self,
        db: Session,
        activity: CustomerActivity,
        *,
        commit: bool = True,
    ) -> CustomerActivity:
        """Mark a legacy activity as current-format without touching any text or fact field."""

        activity = self._lock_current_activity(db, activity)
        existing_content: JSONObject = {}
        if isinstance(activity.content_json, str) and activity.content_json.strip():
            try:
                parsed = json.loads(activity.content_json)
                if isinstance(parsed, dict):
                    existing_content = parsed
            except ValueError:
                existing_content = {}
        activity.content_json = _json_dumps(
            stamp_markdown_format_version(existing_content, activity_kind=activity.activity_kind)
        )
        if commit:
            db.commit()
            db.refresh(activity)
        else:
            db.flush()
        return activity

    def get_delete_impact(self, db: Session, *, activity_id: int, team_id: int) -> tuple[int, int]:
        """Return (comment_count, derived_todo_count) attached to one customer activity."""
        from sqlalchemy import inspect as sa_inspect

        from app.models.internal_discussion import InternalDiscussion
        from app.models.sales_commitment import FollowUpTask, FollowUpTaskSourceType

        inspector = sa_inspect(db.connection())
        comment_count = 0
        if inspector.has_table("crm_internal_discussions"):
            comment_count = (
                db.query(InternalDiscussion.id)
                .filter(
                    InternalDiscussion.team_id == team_id,
                    InternalDiscussion.source_activity_id == activity_id,
                    InternalDiscussion.deleted_at.is_(None),
                )
                .count()
            )
        derived_todo_count = 0
        if inspector.has_table("crm_follow_up_tasks"):
            derived_todo_count = (
                db.query(FollowUpTask.id)
                .filter(
                    FollowUpTask.team_id == team_id,
                    FollowUpTask.source_activity_id == activity_id,
                    FollowUpTask.source_type == FollowUpTaskSourceType.MANUAL,
                )
                .count()
            )
        return comment_count, derived_todo_count

    def delete(
        self,
        db: Session,
        db_obj: CustomerActivity,
        *,
        commit: bool = True,
        deleted_by: str | None = None,
    ) -> CustomerActivity:
        from sqlalchemy import inspect as sa_inspect

        from app.models.internal_discussion import DiscussionNotification, InternalDiscussion
        from app.models.sales_commitment import FollowUpTask

        db_obj = self._lock_current_activity(db, db_obj)
        _mark_customer_activity_evidence_deleted(db, db_obj)
        inspector = sa_inspect(db.connection())
        # Q2=A: Cascade-delete attached internal comments & unhandled @me notifications;
        # unlink derived todos (SET NULL) so they remain alive in Todo Hub & customer todo bar.
        if inspector.has_table("crm_internal_discussions"):
            comment_ids = [
                int(row[0])
                for row in db.query(InternalDiscussion.id)
                .filter(
                    InternalDiscussion.team_id == db_obj.team_id,
                    InternalDiscussion.source_activity_id == db_obj.id,
                )
                .all()
            ]
            if inspector.has_table("crm_discussion_notifications"):
                if comment_ids:
                    db.query(DiscussionNotification).filter(
                        DiscussionNotification.team_id == db_obj.team_id,
                        DiscussionNotification.discussion_id.in_(comment_ids),
                    ).delete(synchronize_session=False)
                db.query(DiscussionNotification).filter(
                    DiscussionNotification.team_id == db_obj.team_id,
                    DiscussionNotification.source_activity_id == db_obj.id,
                ).delete(synchronize_session=False)
            if comment_ids:
                db.query(InternalDiscussion).filter(
                    InternalDiscussion.team_id == db_obj.team_id,
                    InternalDiscussion.id.in_(comment_ids),
                ).delete(synchronize_session=False)
        elif inspector.has_table("crm_discussion_notifications"):
            db.query(DiscussionNotification).filter(
                DiscussionNotification.team_id == db_obj.team_id,
                DiscussionNotification.source_activity_id == db_obj.id,
            ).delete(synchronize_session=False)
        if inspector.has_table("crm_follow_up_tasks"):
            db.query(FollowUpTask).filter(
                FollowUpTask.team_id == db_obj.team_id,
                FollowUpTask.source_activity_id == db_obj.id,
            ).update({FollowUpTask.source_activity_id: None}, synchronize_session=False)
            db.query(FollowUpTask).filter(
                FollowUpTask.team_id == db_obj.team_id,
                FollowUpTask.completed_activity_id == db_obj.id,
            ).update({FollowUpTask.completed_activity_id: None}, synchronize_session=False)
        if db_obj.customer_id is not None:
            db.add(
                CustomerActivityDeletionTombstone(
                    team_id=db_obj.team_id,
                    customer_id=db_obj.customer_id,
                    activity_id=db_obj.id,
                    deal_journey_id=db_obj.deal_journey_id,
                    submission_source=db_obj.submission_source,
                    activity_occurred_at=db_obj.occurred_at,
                    activity_revision=db_obj.activity_revision,
                    deleted_by=deleted_by,
                )
            )
            db.flush()
        db.delete(db_obj)
        if commit:
            db.commit()
        else:
            db.flush()
        return db_obj

    def build_title(
        self,
        activity_kind: str,
        content_json: JSONObject,
        *,
        meeting_subject: str | None = None,
    ) -> str:
        meta = get_activity_kind_meta(activity_kind)
        if meta["category"] == "MEETING":
            subject = str(meeting_subject or content_json.get("meeting_subject") or "").strip()
            return subject or meta["label"]
        return meta["label"]

    def build_summary(self, activity_kind: str, content_json: JSONObject, source_content: str) -> str:
        content = content_json.get("content") if isinstance(content_json, dict) else None
        if isinstance(content, str) and content.strip():
            return content.strip()[:4000]
        meta = get_activity_kind_meta(activity_kind)
        if meta["category"] == "MEETING":
            return build_meeting_markdown_summary(content_json, source_content)
        return str(source_content or "")[:4000]


customer_activity_crud = CustomerActivityCRUD()
