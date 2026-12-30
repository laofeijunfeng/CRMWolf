# ruff: noqa: RUF001, ANN401 -- Chinese user-facing copy; draft helpers accept dynamic service protocols.
"""Sales Assistant 3.5 Draft-as-Tool layer: deterministic draft tools inside the single Agent loop.

Design invariants (CRM-290 / 3.5 plan):
1. Model NEVER gets a commit tool. Draft tools only create/update/discard AssistantTask drafts and issue
   frozen confirmation/form cards. Real CRM commits happen exclusively via explicit button actions.
2. Every RBAC permission check, tenant isolation check, customer binding, CRM duplicate check, calendar
   arithmetic, and quality scoring executes deterministically inside these tools.
3. Reuses existing entity_tasks, entity_forms, activity_edit, confirmation, and task_state modules so the
   crm.agent.ui.v1 frontend protocol and CommitEngine remain 100% compatible with zero frontend rewrite.
"""

from __future__ import annotations

import contextlib
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.models.assistant import AssistantTask, AssistantTaskStatus
from app.models.user import User
from app.services.assistant.action_evidence import append_source, reconcile_action_evidence
from app.services.assistant.activity_draft import (
    ActivityDraftStepResult,
    gate_temporal_evidence,
    prepare_activity_confirmation,
    run_activity_intake_pipeline,
)
from app.services.assistant.activity_edit import (
    EDITABLE_ACTIVITY_FIELD_LABELS,
    ActivityEditValidationError,
    activity_edit_time,
    apply_activity_edits,
    editable_activity_fields,
)
from app.services.assistant.activity_marks import changed_marks
from app.services.assistant.capability_registry import (
    BY_KIND,
    CUSTOMER_ACTIVITY,
    CUSTOMER_CREATE,
    ENTITIES,
    INVOICE_TITLE_CREATE,
    OPPORTUNITY_CREATE,
    entity_capability,
)
from app.services.assistant.confirmation import (
    build_activity_confirmation,
    command_fingerprint,
    persist_activity_confirmation,
    restore_activity_confirmation,
)
from app.services.assistant.contracts import (
    DraftField,
    EntityDraft,
    EntityQuote,
    TaskAuthority,
    TaskDraft,
    TaskWaiting,
)
from app.services.assistant.entity_forms import EntityFormError, FormContext
from app.services.assistant.entity_tasks import (
    DUPLICATE_FIELD,
    _bind_and_issue,
    _customer,
    _issue_form,
    _permission_refusal,
    _resolve_customer,
)
from app.services.assistant.failure_contract import (
    AssistantStageFailure,
    classify_stage_failure,
    stage_user_message,
)
from app.services.assistant.model_transport import AssistantLLMError
from app.services.assistant.readiness import quality_gap
from app.services.assistant.task_state import (
    TaskUpdate,
    apply_task_update,
    load_authority,
    load_draft,
    load_waiting,
)
from app.services.assistant.temporal_evidence import resolved_sales_follow_up
from app.services.assistant.time_reading import typed_time
from app.services.assistant.write_catalogue import write_capabilities
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

if TYPE_CHECKING:
    from collections.abc import Mapping

    from sqlalchemy.orm import Session

    from app.services.assistant.intake import KindStructurer
    from app.services.assistant.loop.contracts import (
        DiscardDraftCall,
        InspectDraftCall,
        UpsertActivityDraftCall,
        UpsertEntityDraftCall,
    )
    from app.services.assistant.quality_gate import QualityGate


logger = logging.getLogger(__name__)

def is_heavy_draft_call(call: object) -> bool:
    """Whether a draft tool call runs multi-stage LLM structuring/scoring (needs 150s tier)."""
    if getattr(call, "tool", None) != "upsert_activity_draft":
        return False
    draft_id = getattr(call, "draft_id", None)
    source_text = getattr(call, "source_text", None)
    return not draft_id or bool((source_text or "").strip())
DRAFT_TOOL_NAMES: frozenset[str] = frozenset(
    {"upsert_entity_draft", "upsert_activity_draft", "discard_draft", "inspect_draft"}
)
DRAFT_MUTATION_TOOLS: frozenset[str] = frozenset(
    {"upsert_entity_draft", "upsert_activity_draft", "discard_draft"}
)
MAX_DRAFT_MUTATIONS_PER_TURN = 2

DraftState = Literal["DRAFTING", "READY_TO_CONFIRM", "COMMITTED", "DISCARDED", "UNKNOWN_COMMIT"]


class ActiveDraftSummary(BaseModel):
    """Compact summary of one active draft injected into the Agent loop context."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str
    kind: str
    label: str
    state: DraftState
    customer_name: str | None = None
    waiting_type: str | None = None
    waiting_field: str | None = None
    prompt: str | None = None
    editable_fields: dict[str, Any] = Field(default_factory=dict)
    gaps: list[str] = Field(default_factory=list)

@dataclass(frozen=True)
class DraftToolExecution:
    """Structured result from one draft tool execution, plus any task card issued."""

    payload: dict[str, Any]
    task_public_id: str | None = None
    card_issued: bool = False
    discarded: bool = False
    source: str = "草稿"
    conditions: tuple[str, ...] = ()


class DraftToolError(RuntimeError):
    """Typed failure from a draft tool (permission denied, not found, committed, invalid edit, stage failure)."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        stage: str | None = None,
        customer_public_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.stage = stage
        self.customer_public_id = customer_public_id

def _has_committed_primary_record(task: AssistantTask) -> bool:
    completing_kind = task.task_kind or CUSTOMER_ACTIVITY
    return any(
        isinstance(item, dict) and item.get("kind") == completing_kind
        for item in (task.committed_json or [])
    )


def _draft_state_for_task(task: AssistantTask) -> DraftState:
    if task.status == AssistantTaskStatus.CANCELLED:
        return "DISCARDED"
    if task.status == AssistantTaskStatus.COMPLETED or _has_committed_primary_record(task):
        return "COMMITTED"
    if task.last_error_code == "UNKNOWN_COMMIT_RESULT":
        return "UNKNOWN_COMMIT"
    waiting = load_waiting(task)
    if waiting is not None and waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT", "ENTITY_FORM"}:
        return "READY_TO_CONFIRM"
    return "DRAFTING"


def _task_label(task_kind: str) -> str:
    cap = BY_KIND.get(task_kind)
    if cap is not None:
        return cap.task_label
    return "草稿"


def _task_customer_name(task: AssistantTask) -> str | None:
    draft = load_draft(task)
    if draft.entity is not None and draft.entity.customer_name:
        return draft.entity.customer_name
    if isinstance(draft.customer.value, str) and draft.customer.value.strip():
        return draft.customer.value.strip()
    return None


def list_active_drafts(
    db: Session,
    *,
    conversation_id: int | None,
    team_id: int,
    user_id: int,
    limit: int = 5,
) -> list[ActiveDraftSummary]:
    """Return compact summaries of ACTIVE drafts in this conversation for loop context injection."""
    if conversation_id is None:
        return []
    tasks = (
        db.query(AssistantTask)
        .filter(
            AssistantTask.conversation_id == conversation_id,
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
            AssistantTask.status == AssistantTaskStatus.ACTIVE,
        )
        .order_by(AssistantTask.last_modified_time.desc(), AssistantTask.id.desc())
        .limit(limit)
        .all()
    )
    summaries: list[ActiveDraftSummary] = []
    for task in tasks:
        waiting = load_waiting(task)
        editable: dict[str, Any] = {}
        if (
            task.task_kind == CUSTOMER_ACTIVITY
            and waiting is not None
            and waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT"}
            and waiting.field == "activity_write"
        ):
            editable = {
                k: v for k, v in editable_activity_fields(load_draft(task)).items() if v is not None
            }
        gaps: list[str] = []
        if waiting is not None and waiting.field:
            gaps.append(waiting.field)
        summaries.append(
            ActiveDraftSummary(
                draft_id=task.public_id,
                kind=task.task_kind,
                label=_task_label(task.task_kind),
                state=_draft_state_for_task(task),
                customer_name=_task_customer_name(task),
                waiting_type=str(waiting.type) if waiting is not None else None,
                waiting_field=waiting.field if waiting is not None else None,
                prompt=waiting.prompt if waiting is not None else None,
                editable_fields=editable,
                gaps=gaps,
            )
        )
    return summaries


def _owned_task(db: Session, *, draft_id: str, team_id: int, user_id: int) -> AssistantTask:
    task = (
        db.query(AssistantTask)
        .filter(
            AssistantTask.public_id == draft_id,
            AssistantTask.team_id == team_id,
            AssistantTask.user_id == user_id,
        )
        .one_or_none()
    )
    if task is None:
        raise DraftToolError("NOT_FOUND", "未找到对应的草稿")
    return task


def _load_user(db: Session, *, user_id: int) -> User:
    user = db.query(User).filter(User.id == user_id).one_or_none()
    if user is None:
        raise DraftToolError("PERMISSION_DENIED", "无法确认当前操作用户")
    return user


def _inspect_draft(
    db: Session,
    call: InspectDraftCall,
    *,
    team_id: int,
    user_id: int,
) -> DraftToolExecution:
    task = _owned_task(db, draft_id=call.draft_id, team_id=team_id, user_id=user_id)
    draft = load_draft(task)
    waiting = load_waiting(task)
    state = _draft_state_for_task(task)
    payload: dict[str, Any] = {
        "draft_id": task.public_id,
        "kind": task.task_kind,
        "label": _task_label(task.task_kind),
        "status": state,
        "customer_name": _task_customer_name(task),
        "waiting_type": str(waiting.type) if waiting is not None else None,
        "waiting_field": waiting.field if waiting is not None else None,
        "prompt": waiting.prompt if waiting is not None else None,
    }
    if state == "COMMITTED":
        payload["committed_receipts"] = task.committed_json or []
        payload["edit_guidance"] = "该记录已写入系统，不能在此修改，请到客户动态或对应业务页面处理。"
    elif task.task_kind == CUSTOMER_ACTIVITY:
        payload["editable_fields"] = editable_activity_fields(draft)
        payload["quality_score"] = draft.quality_score.value
        payload["score_reason"] = draft.score_reason
    elif draft.entity is not None:
        payload["fields"] = {
            k: v.value for k, v in draft.entity.fields.items() if v.value not in (None, "")
        }
        payload["submitted"] = draft.entity.submitted
    state_label = {
        "DRAFTING": "待补充",
        "READY_TO_CONFIRM": "待确认",
        "COMMITTED": "已提交",
        "UNKNOWN_COMMIT": "待核对",
        "CANCELLED": "已取消",
    }.get(state, "处理中")
    return DraftToolExecution(
        payload=payload,
        task_public_id=task.public_id,
        card_issued=False,
        source=f"查看草稿 · {_task_label(task.task_kind)}",
        conditions=(f"状态：{state_label}",),
    )


def _discard_draft(
    db: Session,
    call: DiscardDraftCall,
    *,
    team_id: int,
    user_id: int,
    allow_write: bool,
) -> DraftToolExecution:
    if not allow_write:
        raise DraftToolError("WRITE_NOT_ALLOWED", "当前仅支持查询，不能取消草稿")
    task = _owned_task(db, draft_id=call.draft_id, team_id=team_id, user_id=user_id)
    state = _draft_state_for_task(task)
    if state == "COMMITTED":
        raise DraftToolError("ALREADY_COMMITTED", "该记录已经写入系统，无法取消。")
    if state == "UNKNOWN_COMMIT":
        raise DraftToolError("UNKNOWN_COMMIT", "该草稿存在待核对的写入结果，请先完成核对。")
    label = _task_label(task.task_kind)
    if task.status != AssistantTaskStatus.CANCELLED:
        task.active_turn_id = None
        apply_task_update(
            db,
            task,
            TaskUpdate(
                status="CANCELLED",
                clear_waiting=True,
                action_actor="USER",
                action_name="cancel_task",
                action_input={"source": "loop_discard_draft", "reason": call.reason[:200]},
            ),
        )
        db.commit()
    msg = f"已取消{label}；这次没有写入。"
    return DraftToolExecution(
        payload={
            "draft_id": task.public_id,
            "kind": task.task_kind,
            "status": "DISCARDED",
            "message": msg,
        },
        task_public_id=task.public_id,
        card_issued=False,
        discarded=True,
        source=f"取消草稿 · {label}",
        conditions=("未写入 CRM",),
    )


def _check_entity_permission(
    entity_kind: str,
    permission_codes: frozenset[str],
) -> None:
    if entity_kind not in ENTITIES:
        raise DraftToolError("UNSUPPORTED_ENTITY", f"不支持的资料类型：{entity_kind}")
    cap = entity_capability(entity_kind)
    if cap.create_permission and cap.create_permission not in permission_codes:
        raise DraftToolError("PERMISSION_DENIED", cap.create_denied or f"缺少权限：{cap.create_permission}")


def _merge_extracted_quotes(
    existing: list[EntityQuote],
    incoming: Mapping[str, Any],
    allowed_keys: Mapping[str, str],
) -> tuple[list[EntityQuote], dict[str, Any]]:
    """Merge incoming field values into EntityQuote list (for module.prepare) and direct overrides."""
    by_key: dict[str, EntityQuote] = {item.key: item for item in existing}
    direct_overrides: dict[str, Any] = {}
    for key, val in incoming.items():
        if val is None:
            continue
        text = str(val).strip() if not isinstance(val, (bool, int, float, list)) else str(val)
        if not text:
            continue
        if key in allowed_keys:
            by_key[key] = EntityQuote(key=key, value=text[:2000], quote=text[:2000])
        else:
            direct_overrides[key] = val
    return list(by_key.values())[:40], direct_overrides


def _normalize_opportunity_overrides(overrides: dict[str, Any]) -> None:
    """Normalize Chinese labels for opportunity select fields into canonical CRM enum values."""
    from app.services.assistant.entity_forms.opportunity import _PERPETUAL, _PURCHASE_WORDS

    raw_purchase = overrides.get("purchase_type")
    if isinstance(raw_purchase, str) and raw_purchase.strip():
        upper = raw_purchase.strip().upper()
        if upper in {"NEW", "RENEWAL", "EXPANSION"}:
            overrides["purchase_type"] = upper
        else:
            mapped = next((kind for word, kind in _PURCHASE_WORDS if word in raw_purchase), None)
            if mapped is not None:
                overrides["purchase_type"] = mapped
            else:
                overrides.pop("purchase_type", None)
    raw_license = overrides.get("license_type")
    if isinstance(raw_license, str) and raw_license.strip():
        upper = raw_license.strip().upper()
        if upper in {"SUBSCRIPTION", "PERPETUAL"}:
            overrides["license_type"] = upper
        elif _PERPETUAL.search(raw_license):
            overrides["license_type"] = "PERPETUAL"
        elif "订阅" in raw_license or "按年" in raw_license:
            overrides["license_type"] = "SUBSCRIPTION"
        else:
            overrides.pop("license_type", None)


def _entity_execution_from_outcome(
    task: AssistantTask,
    entity_kind: str,
    title: str,
) -> DraftToolExecution:
    waiting = load_waiting(task)
    draft = load_draft(task)
    entity = draft.entity
    state = _draft_state_for_task(task)
    duplicate_found = waiting is not None and waiting.field == DUPLICATE_FIELD
    payload: dict[str, Any] = {
        "draft_id": task.public_id,
        "entity_kind": entity_kind,
        "status": state,
        "waiting_type": str(waiting.type) if waiting is not None else None,
        "waiting_field": waiting.field if waiting is not None else None,
        "prompt": waiting.prompt if waiting is not None else None,
        "hint": waiting.hint if waiting is not None else None,
        "bound_customer": (
            {"public_id": entity.customer_public_id, "name": entity.customer_name}
            if entity is not None and entity.customer_public_id
            else None
        ),
        "duplicate_found": duplicate_found,
        "candidates": [
            {"id": c.get("id"), "label": c.get("label")}
            for c in (waiting.candidates if waiting is not None else [])[:8]
        ],
        "card_issued": waiting is not None,
    }
    return DraftToolExecution(
        payload=payload,
        task_public_id=task.public_id,
        card_issued=waiting is not None,
        source=f"准备草稿 · {title}",
        conditions=(
            *(("发现重名记录，请确认是否复用",) if duplicate_found else ()),
            *(("已生成确认卡片",) if state == "READY_TO_CONFIRM" else ()),
        ),
    )


def _upsert_entity_draft(
    db: Session,
    call: UpsertEntityDraftCall,
    *,
    conversation_id: int | None,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    allow_write: bool,
    raw_question: str | None = None,
) -> DraftToolExecution:
    if not allow_write:
        raise DraftToolError("WRITE_NOT_ALLOWED", "当前仅支持查询，不能创建或修改草稿")
    _check_entity_permission(call.entity_kind, permission_codes)
    user = _load_user(db, user_id=user_id)
    cap = entity_capability(call.entity_kind)
    module = cap.form

    if call.draft_id:
        task = _owned_task(db, draft_id=call.draft_id, team_id=team_id, user_id=user_id)
        state = _draft_state_for_task(task)
        if state == "COMMITTED":
            raise DraftToolError("ALREADY_COMMITTED", "该记录已经写入系统，不能在这里修改；请到对应业务页面处理。")
        if task.status != AssistantTaskStatus.ACTIVE:
            raise DraftToolError("TASK_NOT_ACTIVE", "该草稿已结束，请重新发起新建。")
        if task.task_kind != call.entity_kind:
            raise DraftToolError("KIND_MISMATCH", "草稿类型与请求不一致")
    else:
        now = business_now()
        initial_source = (call.source_text or raw_question or "").strip()[:100_000]
        initial_entity = EntityDraft(
            kind=call.entity_kind,
            source_text=initial_source,
        )
        task = AssistantTask(
            public_id=generate_public_id("ast"),
            team_id=team_id,
            user_id=user_id,
            conversation_id=conversation_id,
            task_kind=call.entity_kind,
            goal=(initial_source or f"新建{cap.title}")[:500],
            status=AssistantTaskStatus.ACTIVE,
            version=1,
            draft_json=TaskDraft(entity=initial_entity).model_dump(mode="json"),
            created_time=now,
            last_modified_time=now,
        )
        db.add(task)
        db.flush()

    draft = load_draft(task)
    entity = draft.entity or EntityDraft(kind=call.entity_kind)
    merged_quotes, direct_overrides = _merge_extracted_quotes(
        list(entity.extracted),
        call.fields or {},
        module.EXTRACT_KEYS,
    )
    if call.entity_kind == OPPORTUNITY_CREATE and direct_overrides:
        _normalize_opportunity_overrides(direct_overrides)
    submitted_map = dict(entity.submitted)
    if direct_overrides or (call.draft_id and call.fields):
        kind_submitted = dict(submitted_map.get(call.entity_kind) or {})
        for k, v in direct_overrides.items():
            kind_submitted[k] = v
        if call.draft_id and call.fields and call.entity_kind in submitted_map:
            for k, v in call.fields.items():
                if v is not None and str(v).strip() != "" and k in module.EXTRACT_KEYS:
                    kind_submitted[k] = v
        if kind_submitted:
            submitted_map[call.entity_kind] = kind_submitted
    customer_name = (call.customer_name or "").strip()[:200] or entity.customer_name
    if call.entity_kind == INVOICE_TITLE_CREATE and not customer_name:
        from app.services.assistant.entity_forms.invoice_title import customer_lookup

        customer_name = customer_lookup(merged_quotes)

    source_text = (
        (call.source_text or "").strip()[:100_000]
        or entity.source_text
        or (raw_question or "").strip()[:100_000]
    )
    entity = entity.model_copy(
        update={
            "extracted": merged_quotes,
            "submitted": submitted_map,
            "customer_name": customer_name,
            "source_text": source_text,
        }
    )
    draft = draft.model_copy(update={"entity": entity})
    task.draft_json = draft.model_dump(mode="json")
    db.flush()

    try:
        if call.entity_kind == CUSTOMER_CREATE:
            refusal = _permission_refusal(db, task, module.KIND, None)
            if refusal is not None:
                db.rollback()
                raise DraftToolError("PERMISSION_DENIED", refusal)
            ctx = FormContext(db, task, user, None, entity)
            entity = entity.model_copy(update={"fields": module.prepare(ctx, entity.extracted)})
            outcome = _issue_form(db, task, module, user, entity, action_name="issue_entity_form")
            db.commit()
            return _entity_execution_from_outcome(outcome.task, call.entity_kind, cap.title)

        target_pid = call.customer_public_id or entity.customer_public_id
        bound_customer = _customer(db, task, target_pid) if target_pid else None
        if bound_customer is None:
            outcome = _resolve_customer(db, task, module, user, entity)
            db.commit()
            return _entity_execution_from_outcome(outcome.task, call.entity_kind, cap.title)

        refusal = _permission_refusal(db, task, call.entity_kind, bound_customer)
        if refusal is not None:
            db.rollback()
            raise DraftToolError("PERMISSION_DENIED", refusal)

        outcome = _bind_and_issue(db, task, module, user, entity, bound_customer)
        db.commit()
        return _entity_execution_from_outcome(outcome.task, call.entity_kind, cap.title)
    except EntityFormError as exc:
        db.rollback()
        raise DraftToolError("FORM_PRECONDITION", str(exc)) from exc


def _resolve_activity_follow_time(
    edited_draft: TaskDraft,
    existing_cmd: Mapping[str, Any],
) -> tuple[datetime | None, str]:
    edited_time = activity_edit_time(edited_draft.content_json, "next_follow_time")
    if edited_time is not None:
        dt, gran = edited_time
        if dt is not None and gran == "DATE":
            dt = dt.replace(hour=9)
        return dt, gran
    temporal = edited_draft.content_json.get("temporal_evidence")
    if isinstance(temporal, dict) and temporal.get("version") == "temporal-evidence-v1":
        resolved = resolved_sales_follow_up(edited_draft)
        if resolved is not None:
            return resolved
    time_text = (edited_draft.next_follow_time.value or "").strip()
    if time_text:
        typed = typed_time(time_text)
        if typed is not None:
            dt, gran = typed
            if dt is not None and gran == "DATE":
                dt = dt.replace(hour=9)
            return dt, gran
    raw_prev = existing_cmd.get("next_follow_time")
    prev_gran = str(existing_cmd.get("next_follow_time_granularity") or "UNKNOWN")
    if isinstance(raw_prev, str) and raw_prev.strip():
        try:
            return datetime.fromisoformat(raw_prev), prev_gran
        except ValueError:
            pass
    return None, "UNKNOWN"


def _activity_execution_from_step(
    step: ActivityDraftStepResult,
    *,
    source: str,
) -> DraftToolExecution:
    task = step.task
    draft = load_draft(task)
    waiting = step.waiting or load_waiting(task)
    state = _draft_state_for_task(task)
    card_issued = waiting is not None and waiting.type in {
        "CONFIRMATION",
        "CONFIRMATION_EDIT",
        "ACTIVITY_KIND",
        "OBJECT_SELECTION",
        "FIELD",
    }
    payload: dict[str, Any] = {
        "draft_id": task.public_id,
        "kind": task.task_kind,
        "activity_kind": task.activity_kind,
        "status": state,
        "customer_name": _task_customer_name(task),
        "quality_score": draft.quality_score.value,
        "score_reason": draft.score_reason,
        "waiting_type": str(waiting.type) if waiting is not None else None,
        "waiting_field": waiting.field if waiting is not None else None,
        "prompt": step.message or (waiting.prompt if waiting is not None else ""),
        "action_id": waiting.action_id if waiting is not None else None,
        "card_issued": card_issued,
    }
    if state == "READY_TO_CONFIRM":
        payload["editable_fields"] = editable_activity_fields(draft)
    if waiting is not None and waiting.candidates:
        payload["candidates"] = waiting.candidates[:10]
    if step.error_code:
        payload["error_code"] = step.error_code
    conds: list[str] = []
    if payload["customer_name"]:
        conds.append(f"客户：{payload['customer_name']}")
    if state == "READY_TO_CONFIRM":
        conds.append("已生成确认卡")
    elif waiting is not None and waiting.field:
        field_labels = {
            "customer": "客户",
            "communication_time": "沟通时间",
            "next_follow_time": "下次跟进时间",
            "temporal_choice": "时间",
            "activity_kind": "活动类型",
            "activity_write": "沟通内容",
        }
        conds.append(f"待补充：{field_labels.get(waiting.field, '信息')}")
    return DraftToolExecution(
        payload=payload,
        task_public_id=task.public_id,
        card_issued=card_issued,
        source=source,
        conditions=tuple(conds),
    )


def _cancel_blank_mode1_task(db: Session, *, task_public_id: str, reason: str) -> None:
    """Cancel a newly created Mode-1 blank task after intake failure so no ghost ACTIVE draft lingers."""

    with contextlib.suppress(Exception):
        db.rollback()
    try:
        task = db.query(AssistantTask).filter(AssistantTask.public_id == task_public_id).one_or_none()
        if task is None or task.status == AssistantTaskStatus.CANCELLED or _has_committed_primary_record(task):
            return
        task.active_turn_id = None
        apply_task_update(
            db,
            task,
            TaskUpdate(
                status="CANCELLED",
                clear_waiting=True,
                action_actor="SYSTEM",
                action_name="cleanup_failed_draft",
                action_result={"reason": reason[:120]},
            ),
        )
        db.commit()
    except Exception:
        logger.exception("failed to cancel blank Mode-1 draft task: task_public_id=%s", task_public_id)
        with contextlib.suppress(Exception):
            db.rollback()


def resolve_activity_draft_customer_public_id(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    conversation_id: int | None,
    customer_public_id: str | None = None,
    draft_id: str | None = None,
) -> str | None:
    """Best-effort, RBAC-checked customer target for activity draft failure fallback links."""

    candidate = customer_public_id.strip() if isinstance(customer_public_id, str) else ""
    if not candidate and isinstance(draft_id, str) and draft_id.strip():
        try:
            q = db.query(AssistantTask).filter(
                AssistantTask.public_id == draft_id.strip(),
                AssistantTask.team_id == team_id,
                AssistantTask.user_id == user_id,
            )
            if conversation_id is not None:
                q = q.filter(AssistantTask.conversation_id == conversation_id)
            existing = q.one_or_none()
            if existing is not None:
                auth_pid = load_authority(existing).customer_public_id
                if isinstance(auth_pid, str) and auth_pid.strip():
                    candidate = auth_pid.strip()
        except Exception:
            return None
    if not candidate:
        return None
    try:
        resolved = _resolve_bound_customer_for_activity(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            customer_public_id=candidate,
        )
    except Exception:
        return None
    return str(resolved.public_id) if resolved is not None else None

def _draft_error_from_exception(
    exc: Exception,
    *,
    stage: str,
    activity_kind: str | None = None,
    customer_public_id: str | None = None,
) -> DraftToolError:
    if isinstance(exc, DraftToolError):
        if exc.customer_public_id is not None or customer_public_id is None:
            return exc
        return DraftToolError(
            exc.code,
            exc.message,
            retryable=exc.retryable,
            stage=exc.stage,
            customer_public_id=customer_public_id,
        )
    if isinstance(exc, AssistantStageFailure):
        return DraftToolError(
            exc.code.value,
            exc.user_message,
            retryable=exc.retryable,
            stage=exc.stage,
            customer_public_id=customer_public_id,
        )
    code, retryable, _ = classify_stage_failure(exc, stage)
    message = stage_user_message(code=code, stage=stage, activity_kind=activity_kind)
    return DraftToolError(
        code.value,
        message,
        retryable=retryable,
        stage=stage,
        customer_public_id=customer_public_id,
    )


_TERMINAL_STEP_RETRYABLE_CODES: frozenset[str] = frozenset(
    {"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE", "MODEL_OUTPUT_INVALID", "CUSTOMER_LOCATOR_UNAVAILABLE"}
)


def _resolve_bound_customer_for_activity(
    db: Session,
    *,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    customer_public_id: str | None,
) -> Any | None:
    if not customer_public_id:
        return None
    from app.services.customer_activity_access_policy import (
        CustomerActivityAccessDeniedError,
        CustomerActivityCustomerNotFoundError,
        customer_activity_access_policy,
    )

    try:
        return customer_activity_access_policy.resolve_customer(
            db,
            customer_identifier=customer_public_id,
            team_id=team_id,
            user_id=user_id,
            permission_codes=set(permission_codes),
        )
    except CustomerActivityAccessDeniedError as exc:
        raise DraftToolError(
            "PERMISSION_DENIED",
            "没有权限记录该客户活动，请联系团队管理员确认客户访问权限。",
            retryable=False,
        ) from exc
    except CustomerActivityCustomerNotFoundError:
        return None


async def _upsert_activity_draft(
    db: Session,
    call: UpsertActivityDraftCall,
    *,
    team_id: int,
    user_id: int,
    conversation_id: int | None,
    permission_codes: frozenset[str],
    allow_write: bool,
    structurer: KindStructurer | None = None,
    quality_gate: QualityGate | None = None,
    follow_up: Any | None = None,
    mentioned_customer_public_id: str | None = None,
    raw_question: str | None = None,
) -> DraftToolExecution:
    if not allow_write:
        raise DraftToolError("WRITE_NOT_ALLOWED", "当前仅支持查询，不能修改或创建跟进草稿")
    allowed_caps = {item["key"] for item in write_capabilities(permission_codes)}
    if "activity" not in allowed_caps:
        raise DraftToolError("PERMISSION_DENIED", "登录人缺少新建客户活动的权限，无法修改或创建跟进草稿。")
    from app.services.customer_activity_access_policy import customer_activity_access_policy

    if not customer_activity_access_policy.can_record_any(
        db, team_id=team_id, user_id=user_id, permission_codes=permission_codes
    ):
        raise DraftToolError("PERMISSION_DENIED", "你没有记录客户活动的权限；这次没有写入。")

    # Mode 1: Create new activity/meeting draft from scratch inside the single loop.
    if not call.draft_id:
        if structurer is None:
            raise DraftToolError("STRUCTURER_UNAVAILABLE", "活动整理服务暂未就绪，请稍后重试。")
        raw_text = (call.source_text or "").strip()
        full_q = (raw_question or "").strip()
        # Preserve full untruncated long transcripts (>4000 chars) that the prompt truncated.
        if full_q and (not raw_text or (len(full_q) > 4000 and len(raw_text) < len(full_q) // 2)):
            source_text = full_q
        else:
            source_text = raw_text or full_q
        if not source_text:
            parts = [
                p
                for p in (
                    call.customer_name,
                    call.summary,
                    call.next_action,
                    call.next_follow_time,
                )
                if p and str(p).strip()
            ]
            source_text = " ".join(parts).strip()
        if not source_text:
            raise DraftToolError("MISSING_SOURCE", "请提供本次沟通或会议的具体内容。")

        target_cust_pid = call.customer_public_id or mentioned_customer_public_id
        bound_customer = _resolve_bound_customer_for_activity(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            customer_public_id=target_cust_pid,
        )
        bound_customer_pid = str(bound_customer.public_id) if bound_customer is not None else None

        now = business_now()
        task = AssistantTask(
            public_id=generate_public_id("ast"),
            team_id=team_id,
            user_id=user_id,
            conversation_id=conversation_id,
            task_kind=CUSTOMER_ACTIVITY,
            status=AssistantTaskStatus.ACTIVE,
            goal=source_text[:100_000],
            draft_json=TaskDraft().model_dump(mode="json"),
            authority_json={},
            committed_json=[],
            version=1,
            created_time=now,
            last_modified_time=now,
        )
        db.add(task)
        db.flush()
        task_public_id = task.public_id

        if bound_customer is not None:
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=TaskDraft(customer=DraftField(status="ACCEPTED", value=str(bound_customer.account_name))),
                    authority=TaskAuthority(customer_public_id=bound_customer_pid),
                    action_actor="SYSTEM",
                    action_name="bind_mentioned_customer",
                ),
            ).task

        try:
            step = await run_activity_intake_pipeline(
                db,
                task,
                user_text=source_text,
                structurer=structurer,
                quality_gate=quality_gate,
                follow_up=follow_up,
                explicit_activity_kind=call.activity_kind,
                explicit_customer_name=call.customer_name,
                accept_source=True,
            )
        except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
            _cancel_blank_mode1_task(db, task_public_id=task_public_id, reason=type(exc).__name__)
            resolved_customer_pid = bound_customer_pid or resolve_activity_draft_customer_public_id(
                db,
                team_id=team_id,
                user_id=user_id,
                permission_codes=permission_codes,
                conversation_id=conversation_id,
                draft_id=task_public_id,
            )
            raise _draft_error_from_exception(
                exc,
                stage="structure",
                activity_kind=call.activity_kind,
                customer_public_id=resolved_customer_pid,
            ) from exc
        except BaseException as exc:
            _cancel_blank_mode1_task(db, task_public_id=task_public_id, reason=type(exc).__name__)
            raise
        if step.error_code == "PERMISSION_DENIED" or (
            step.waiting is None and step.reply_category == "cannot_handle" and step.error_code
        ):
            step_code = str(step.error_code)
            _cancel_blank_mode1_task(db, task_public_id=task_public_id, reason=step_code)
            resolved_customer_pid = (
                None
                if step_code == "PERMISSION_DENIED"
                else (
                    bound_customer_pid
                    or resolve_activity_draft_customer_public_id(
                        db,
                        team_id=team_id,
                        user_id=user_id,
                        permission_codes=permission_codes,
                        conversation_id=conversation_id,
                        draft_id=task_public_id,
                    )
                )
            )
            raise DraftToolError(
                step_code,
                step.message,
                retryable=step_code in _TERMINAL_STEP_RETRYABLE_CODES,
                stage="locate",
                customer_public_id=resolved_customer_pid,
            )
        db.commit()
        return _activity_execution_from_step(step, source="创建活动草稿")

    task = _owned_task(db, draft_id=call.draft_id, team_id=team_id, user_id=user_id)
    state = _draft_state_for_task(task)
    if state == "COMMITTED":
        raise DraftToolError(
            "ALREADY_COMMITTED",
            "这条跟进记录已经写入系统，不能在这里修改；请到客户动态页面修改。",
        )
    if state == "UNKNOWN_COMMIT":
        raise DraftToolError(
            "UNKNOWN_COMMIT",
            "该草稿存在待核对的写入结果，请先完成核对。",
        )
    if task.status != AssistantTaskStatus.ACTIVE or task.task_kind != CUSTOMER_ACTIVITY:
        raise DraftToolError("TASK_NOT_ACTIVE", "当前没有可修改的活动草稿。")
    waiting = load_waiting(task)
    authority = load_authority(task)
    existing_cmd = authority.frozen_activity_command
    is_ready_confirm = (
        waiting is not None
        and waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT"}
        and waiting.field == "activity_write"
        and existing_cmd is not None
        and existing_cmd.get("execution_status") == "PENDING"
        and existing_cmd.get("fingerprint") == command_fingerprint(existing_cmd)
    )

    existing_customer_pid = authority.customer_public_id or (
        str(existing_cmd.get("customer_public_id") or "") if isinstance(existing_cmd, dict) else ""
    ) or None

    # Mode 2: Supplement / gap-fill a DRAFTING activity task (customer, score, time, kind, legacy next_action).
    if not is_ready_confirm:
        draft = load_draft(task)
        time_answer_text = (call.next_follow_time or call.source_text or "").strip()
        if (
            waiting is not None
            and waiting.temporal_target is not None
            and waiting.temporal_target.mention_id is not None
            and time_answer_text
            and not call.summary
            and not call.next_action
            and not call.customer_name
            and not call.customer_public_id
            and not call.explicit_no_next_action
        ):
            from app.services.assistant.intake_flow import apply_quality_score
            from app.services.assistant.readiness import gap_waiting
            from app.services.assistant.temporal_evidence import TemporalContractError, temporal_waiting
            from app.services.assistant.time_reading import is_bare_time_answer, read_time_answer

            append_source(db, task, draft, time_answer_text)
            try:
                gap, slot = await read_time_answer(
                    db,
                    structurer,
                    draft,
                    team_id=team_id,
                    target_id=waiting.temporal_target.mention_id,
                    question=waiting.prompt,
                    text=time_answer_text,
                )
            except TemporalContractError:
                gap, slot = "UNRECOGNIZED", None
            except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
                db.rollback()
                raise _draft_error_from_exception(
                    exc,
                    stage="classify",
                    activity_kind=task.activity_kind,
                    customer_public_id=existing_customer_pid,
                ) from exc
            except BaseException:
                db.rollback()
                raise
            if gap is not None:
                gated = gate_temporal_evidence(db, task, draft)
                db.commit()
                if isinstance(gated, ActivityDraftStepResult):
                    return _activity_execution_from_step(gated, source="补充活动时间")
            elif slot is None or is_bare_time_answer(time_answer_text, slot):
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        clear_waiting=True,
                        draft=draft,
                        action_actor="USER",
                        action_name="answer_temporal_evidence",
                        action_input={"text": time_answer_text[:500]},
                    ),
                ).task
                if temporal_waiting(load_draft(task)) is not None:
                    gated = gate_temporal_evidence(db, task, load_draft(task))
                    db.commit()
                    if isinstance(gated, ActivityDraftStepResult):
                        return _activity_execution_from_step(gated, source="补充活动时间")
                if quality_gate is not None:
                    cur_draft = load_draft(task)
                    try:
                        score_res = await quality_gate.evaluate(
                            db,
                            team_id=team_id,
                            user_text="\n".join(cur_draft.source_segments),
                            content=cur_draft.content.value or "",
                            next_action=cur_draft.next_action.value or "",
                            kind=task.activity_kind or "FOLLOW_UP",
                            content_json=cur_draft.content_json,
                        )
                    except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
                        db.rollback()
                        raise _draft_error_from_exception(
                            exc,
                            stage="quality_gate",
                            activity_kind=task.activity_kind,
                            customer_public_id=existing_customer_pid,
                        ) from exc
                    except BaseException:
                        db.rollback()
                        raise
                    cur_draft.score_reason = score_res.reason
                    cur_draft.score_detail = {**(score_res.detail or {})}
                    passed = score_res.passed
                    if passed:
                        apply_quality_score(cur_draft, score_res.score)
                    task = apply_task_update(
                        db,
                        task,
                        TaskUpdate(
                            draft=cur_draft,
                            action_actor="SYSTEM",
                            action_name="quality_gate",
                            action_result={"passed": passed, "score": score_res.score, "reason": score_res.reason},
                        ),
                    ).task
                    owed = quality_gap(score_res) if not passed else None
                    if owed is not None:
                        gap_wait = gap_waiting(owed, f"q_gap_{task.public_id}_{task.version}")
                        res_gap = apply_task_update(
                            db,
                            task,
                            TaskUpdate(
                                waiting=gap_wait,
                                action_actor="SYSTEM",
                                action_name="ask_quality_gap",
                                action_result={"field": owed.field, "prompt": gap_wait.prompt},
                            ),
                        )
                        db.commit()
                        return _activity_execution_from_step(
                            ActivityDraftStepResult(task=res_gap.task, message=gap_wait.prompt, waiting=gap_wait),
                            source="补充活动时间",
                        )
                try:
                    step = await prepare_activity_confirmation(db, task, follow_up=follow_up)
                except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
                    db.rollback()
                    raise _draft_error_from_exception(
                        exc,
                        stage="structure",
                        activity_kind=task.activity_kind,
                        customer_public_id=existing_customer_pid,
                    ) from exc
                except BaseException:
                    db.rollback()
                    raise
                if step.error_code == "PERMISSION_DENIED":
                    db.rollback()
                    raise DraftToolError("PERMISSION_DENIED", step.message, retryable=False)
                db.commit()
                return _activity_execution_from_step(step, source="补充活动时间")
        if structurer is None:
            raise DraftToolError("STRUCTURER_UNAVAILABLE", "活动整理服务暂未就绪，请稍后重试。")
        supplement_parts: list[str] = []
        if call.source_text and call.source_text.strip():
            supplement_parts.append(call.source_text.strip())
        if call.summary and call.summary.strip():
            supplement_parts.append(call.summary.strip())
        if call.next_action and call.next_action.strip():
            draft.next_action = DraftField(status="ACCEPTED", value=call.next_action.strip())
            draft.content_json["next_action"] = call.next_action.strip()
            supplement_parts.append(call.next_action.strip())
        if call.explicit_no_next_action:
            reason_text = (call.source_text or raw_question or "暂无下一步计划").strip()
            draft.next_action = DraftField(status="EXPLICITLY_NONE", value=None)
            draft.content_json["next_action"] = ""
            draft.content_json["next_action_absence_reason"] = reason_text
            draft.content_json["action_items"] = []
            draft.content_json["next_follow_time_text"] = ""
            draft.next_follow_time = DraftField(status="MISSING")
            reconcile_action_evidence(draft, task.activity_kind or "FOLLOW_UP")
        if call.next_follow_time and call.next_follow_time.strip():
            time_str = call.next_follow_time.strip()
            draft.next_follow_time = DraftField(status="ACCEPTED", value=time_str)
            draft.content_json["next_follow_time_text"] = time_str
            supplement_parts.append(time_str)
        supplement_text = "\n".join(dict.fromkeys(supplement_parts)).strip()
        if supplement_text:
            append_source(db, task, draft, supplement_text)
            draft.quality_score = DraftField(status="MISSING")
            draft.score_reason = None
            draft.score_detail = {}

        bound_customer = _resolve_bound_customer_for_activity(
            db,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            customer_public_id=call.customer_public_id,
        )
        update_authority = (
            TaskAuthority(customer_public_id=str(bound_customer.public_id))
            if bound_customer is not None
            else None
        )
        if bound_customer is not None:
            draft.customer = DraftField(status="ACCEPTED", value=str(bound_customer.account_name))
        task = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                draft=draft,
                authority=update_authority,
                action_actor="USER",
                action_name="supplement_activity_draft",
                action_input={"has_source": bool(supplement_text), "customer_name": call.customer_name},
            ),
        ).task
        intake_input = supplement_text or (draft.source_segments[-1] if draft.source_segments else task.goal or "")
        mode2_customer_pid = str(bound_customer.public_id) if bound_customer is not None else existing_customer_pid
        try:
            step = await run_activity_intake_pipeline(
                db,
                task,
                user_text=intake_input,
                structurer=structurer,
                quality_gate=quality_gate,
                follow_up=follow_up,
                explicit_activity_kind=call.activity_kind,
                explicit_customer_name=call.customer_name,
                accept_source=False,
            )
        except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
            db.rollback()
            raise _draft_error_from_exception(
                exc,
                stage="structure",
                activity_kind=call.activity_kind or task.activity_kind,
                customer_public_id=mode2_customer_pid,
            ) from exc
        except BaseException:
            db.rollback()
            raise
        if step.error_code == "PERMISSION_DENIED" or (
            step.waiting is None and step.reply_category == "cannot_handle" and step.error_code
        ):
            step_code = str(step.error_code)
            db.rollback()
            raise DraftToolError(
                step_code,
                step.message,
                retryable=step_code in _TERMINAL_STEP_RETRYABLE_CODES,
                stage="locate",
                customer_public_id=mode2_customer_pid,
            )
        db.commit()
        return _activity_execution_from_step(step, source="补充活动草稿")
    edit_values: dict[str, Any] = {}
    if call.communication_time is not None:
        edit_values["communication_time"] = call.communication_time
    if call.activity_kind is not None:
        edit_values["channel_kind"] = call.activity_kind
    if call.participants is not None:
        edit_values["participants"] = call.participants
    if call.summary is not None:
        edit_values["summary"] = call.summary
    if call.next_action is not None:
        edit_values["next_action"] = call.next_action
    if call.next_follow_time is not None:
        edit_values["next_follow_time"] = call.next_follow_time

    if not edit_values:
        raise DraftToolError("NO_CHANGES", "未提供需要修改的字段。")

    before_draft = load_draft(task)
    try:
        edited_draft, changed = apply_activity_edits(before_draft, edit_values)
        previous = changed_marks(before_draft, edited_draft)
    except ActivityEditValidationError as exc:
        label = EDITABLE_ACTIVITY_FIELD_LABELS.get(exc.field, "这项")
        raise DraftToolError("INVALID_EDIT", f"「{label}」没有修改：{exc.message}这次没有写入。") from exc

    if not changed:
        restored, frozen = restore_activity_confirmation(db, task, action_name="no_change_activity_edit")
        db.commit()
        return DraftToolExecution(
            payload={
                "draft_id": restored.public_id,
                "status": "READY_TO_CONFIRM",
                "changed_fields": {},
                "prompt": frozen.prompt,
                "action_id": frozen.action_id,
                "card_issued": True,
                "note": "字段内容未发生变化，保留原确认卡。",
            },
            task_public_id=restored.public_id,
            card_issued=True,
            source="更新活动草稿",
            conditions=("内容无变化",),
        )

    if quality_gate is not None:
        try:
            score_res = await quality_gate.evaluate(
                db,
                team_id=team_id,
                user_text="\n".join(edited_draft.source_segments) or (edited_draft.content.value or ""),
                content=str(edited_draft.content_json.get("content") or edited_draft.content.value or ""),
                next_action=str(edited_draft.next_action.value or ""),
                kind=(
                    "ONLINE_MEETING"
                    if edited_draft.channel_kind == "ONLINE_MEETING"
                    else "OFFLINE_MEETING"
                    if edited_draft.channel_kind == "OFFLINE_MEETING"
                    else task.activity_kind or "FOLLOW_UP"
                ),
                content_json=edited_draft.content_json or None,
            )
        except (AssistantStageFailure, AssistantLLMError, TimeoutError, ValidationError) as exc:
            db.rollback()
            raise _draft_error_from_exception(
                exc,
                stage="quality_gate",
                activity_kind=task.activity_kind,
                customer_public_id=existing_customer_pid,
            ) from exc
        except BaseException:
            db.rollback()
            raise
        edited_draft = edited_draft.model_copy(
            update={
                "quality_score": DraftField(status="CANDIDATE", value=str(score_res.score)),
                "score_reason": score_res.reason,
                "score_detail": score_res.detail or {},
            }
        )
        owed = quality_gap(score_res)
        if owed is not None:
            gap_waiting = TaskWaiting(
                type="FIELD",
                field=owed.field,
                question_id=f"q_gap_{task.public_id}_{task.version}",
                prompt=owed.question,
                gate_stage="quality",
            )
            updated_gap = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=edited_draft,
                    clear_frozen_activity_command=True,
                    waiting=gap_waiting,
                    action_actor="SYSTEM",
                    action_name="ask_quality_gap",
                    action_result={"passed": False, "score": score_res.score, "prompt": gap_waiting.prompt},
                ),
            ).task
            db.commit()
            return DraftToolExecution(
                payload={
                    "draft_id": updated_gap.public_id,
                    "status": "DRAFTING",
                    "quality_passed": False,
                    "quality_score": score_res.score,
                    "prompt": gap_waiting.prompt,
                    "card_issued": True,
                    "note": "修改后内容还不够完整，请继续补充后再确认。",
                },
                task_public_id=updated_gap.public_id,
                card_issued=True,
                source="更新跟进草稿",
                conditions=("内容待补充",),
            )

    customer_pid = authority.customer_public_id or str(existing_cmd.get("customer_public_id") or "")
    customer = _customer(db, task, customer_pid) if customer_pid else None
    if customer is None:
        raise DraftToolError("MISSING_CUSTOMER", "活动草稿缺少关联客户，无法重签确认卡。")

    next_follow_time, next_follow_time_granularity = _resolve_activity_follow_time(edited_draft, existing_cmd)
    command, new_waiting_draft = build_activity_confirmation(
        task,
        draft=edited_draft,
        customer=customer,
        next_follow_time=next_follow_time,
        next_follow_time_granularity=next_follow_time_granularity,
        context_card=existing_cmd if isinstance(existing_cmd, dict) else None,
    )
    updated_task, new_waiting = persist_activity_confirmation(
        db,
        task,
        draft=edited_draft,
        command=command,
        waiting=new_waiting_draft,
        action_name="correct_activity_draft",
        action_input={
            "fields": list(edit_values),
            "values": edit_values,
            **({"previous": previous} if previous else {}),
            **({"quote": call.quote} if call.quote else {}),
        },
    )
    db.commit()
    return DraftToolExecution(
        payload={
            "draft_id": updated_task.public_id,
            "status": "READY_TO_CONFIRM",
            "changed_fields": previous,
            "quality_score": edited_draft.quality_score.value,
            "editable_fields": editable_activity_fields(edited_draft),
            "action_id": new_waiting.action_id,
            "prompt": new_waiting.prompt,
            "card_issued": True,
        },
        task_public_id=updated_task.public_id,
        card_issued=True,
        source="更新活动草稿",
        conditions=tuple(
            f"已修改：{EDITABLE_ACTIVITY_FIELD_LABELS.get(k, k)}" for k in list(previous or edit_values)[:4]
        ),
    )


async def execute_draft_tool(
    call: UpsertEntityDraftCall | UpsertActivityDraftCall | DiscardDraftCall | InspectDraftCall,
    *,
    db: Session,
    team_id: int,
    user_id: int,
    permission_codes: frozenset[str],
    conversation_id: int | None,
    allow_write: bool,
    structurer: KindStructurer | None = None,
    quality_gate: QualityGate | None = None,
    follow_up: Any | None = None,
    mentioned_customer_public_id: str | None = None,
    raw_question: str | None = None,
) -> DraftToolExecution:
    """Execute one draft tool deterministically inside the loop's tool boundary."""
    if call.tool == "inspect_draft":
        return _inspect_draft(db, call, team_id=team_id, user_id=user_id)
    if call.tool == "discard_draft":
        return _discard_draft(db, call, team_id=team_id, user_id=user_id, allow_write=allow_write)
    if call.tool == "upsert_entity_draft":
        return _upsert_entity_draft(
            db,
            call,
            conversation_id=conversation_id,
            team_id=team_id,
            user_id=user_id,
            permission_codes=permission_codes,
            allow_write=allow_write,
            raw_question=raw_question,
        )
    return await _upsert_activity_draft(
        db,
        call,
        team_id=team_id,
        user_id=user_id,
        conversation_id=conversation_id,
        permission_codes=permission_codes,
        allow_write=allow_write,
        structurer=structurer,
        quality_gate=quality_gate,
        follow_up=follow_up,
        mentioned_customer_public_id=mentioned_customer_public_id,
        raw_question=raw_question,
    )


__all__ = [
    "DRAFT_MUTATION_TOOLS",
    "DRAFT_TOOL_NAMES",
    "MAX_DRAFT_MUTATIONS_PER_TURN",
    "ActiveDraftSummary",
    "DraftState",
    "DraftToolError",
    "DraftToolExecution",
    "execute_draft_tool",
    "is_heavy_draft_call",
    "list_active_drafts",
]
