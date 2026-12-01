"""Kind classification, canonical activity structuring and quality intake."""
# ruff: noqa: RUF001

from __future__ import annotations

import hashlib
import time
from typing import TYPE_CHECKING, NoReturn

from pydantic import ValidationError

from app.services.assistant.action_evidence import (
    append_source,
    is_action_deadline_correction,
    reconcile_action_evidence,
)
from app.services.assistant.activity_channel import kind_choice_candidates, kind_hint
from app.services.assistant.contracts import DraftField, TaskDraft, TaskWaiting
from app.services.assistant.events import (
    NullProgressReporter,
    ProgressReporter,
)
from app.services.assistant.events import (
    stage as mk_stage,
)
from app.services.assistant.failure_contract import (
    AssistantFailureCode,
    AssistantStageFailure,
    attempt_budget_remaining,
    classify_stage_failure,
    failure_cause,
    stage_user_message,
)
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.quality_gate import QualityGateOutcome
from app.services.assistant.segmented_structure import SINGLE_CALL_LIMIT, structure_in_segments
from app.services.assistant.task_state import TaskUpdate, apply_task_update
from app.services.customer_activity_ai.schemas import FollowUpContent, MeetingContent

_S_CLASSIFY = mk_stage("classify")


_S_STRUCTURE = mk_stage("structure")
_S_GATE = mk_stage("quality_gate")

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.services.assistant.intake import KindStructurer
    from app.services.assistant.quality_gate import QualityGate as QualityGateProtocol


_KIND_PROMPT = "这次沟通属于哪种活动？"


def kind_waiting(task: AssistantTask, *, source_text: str | None = None) -> TaskWaiting:
    return TaskWaiting(
        type="ACTIVITY_KIND",
        field="activity_kind",
        question_id=f"q_kind_{task.public_id}_{task.version}",
        prompt=_KIND_PROMPT,
        candidates=kind_choice_candidates(),
        hint=kind_hint(source_text or ""),
    )


def _merge_text(previous: str, incoming: str) -> str:
    previous, incoming = previous.strip(), incoming.strip()
    if not incoming or incoming == previous or incoming in previous:
        return previous
    if not previous or previous in incoming:
        return incoming
    return f"{previous}\n{incoming}"


def _merge_canonical(
    kind: str, previous: dict[str, object], incoming: dict[str, object], *, correction_text: str = ""
) -> dict[str, object]:
    schema = FollowUpContent if kind == "FOLLOW_UP" else MeetingContent
    base_previous = {"content": "", **previous} if kind == "FOLLOW_UP" and "content" not in previous else previous
    old = schema.model_validate(base_previous).model_dump(mode="json")
    new = schema.model_validate(incoming).model_dump(mode="json")
    merged = dict(old)
    for name in (
        "action_evidence",
        "source_records",
        "temporal_evidence",
        "customer_commitments",
        "sales_follow_up_text",
        "temporal_notices",
    ):
        if name in previous:
            merged[name] = previous[name]
    # Each pass organizes the whole source, so its facts replace the previous
    # pass; an empty value keeps what an earlier pass found.
    for name, value in new.items():
        if isinstance(value, str):
            if value.strip():
                merged[name] = value
        elif isinstance(value, list):
            if name == "action_items":
                actions = []
                corrected = list(old[name])
                correction_ids = {}
                for replacement in value:
                    owner, action = replacement["owner"].strip(), replacement["action"].strip()
                    matches = [
                        entry
                        for entry in corrected
                        if (entry["owner"].strip(), entry["action"].strip()) == (owner, action)
                    ]
                    if len(matches) == 1 and is_action_deadline_correction(correction_text, owner, action):
                        prior = matches[0]
                        corrected.remove(prior)
                        correction_ids[(owner, action, replacement.get("due_date"))] = prior.get("item_id")
                for item in [*corrected, *value]:
                    if not item.get("action", "").strip():
                        continue
                    key = (item["owner"].strip(), item["action"].strip(), item.get("due_date"))
                    if any((entry["owner"], entry["action"], entry.get("due_date")) == key for entry in actions):
                        continue
                    stable_id = next(
                        (
                            entry.get("item_id")
                            for entry in old[name]
                            if (entry["owner"].strip(), entry["action"].strip(), entry.get("due_date")) == key
                        ),
                        None,
                    )
                    actions.append(
                        {
                            **item,
                            "owner": key[0],
                            "action": key[1],
                            "item_id": stable_id
                            or correction_ids.get(key)
                            or f"act_{hashlib.sha256(repr(key).encode()).hexdigest()[:16]}",
                        }
                    )
                merged[name] = actions
            elif any(value):
                kept: list[object] = []
                for item in value:
                    if item and item not in kept:
                        kept.append(item)
                merged[name] = kept
        elif isinstance(value, dict) and any(value.values()):
            merged[name] = {key: list(dict.fromkeys(items)) for key, items in value.items()}
    return merged


def apply_structured_draft(
    task: AssistantTask,
    structured: object,
    *,
    correction_text: str = "",
    temporal_answer_id: str | None = None,
    model_source_text: str | None = None,
) -> TaskDraft:
    """Merge typed model facts while preserving user-accepted scalar slots."""
    draft = TaskDraft.model_validate(task.draft_json or {})
    original = draft.model_copy(deep=True)
    kind = task.activity_kind or getattr(structured, "kind_confirmed", "FOLLOW_UP")
    payload = getattr(structured, "content_json", None)
    if payload is None:
        payload = (
            {
                "content": getattr(structured, "content", ""),
                "next_action": getattr(structured, "next_action", ""),
                "next_follow_time_text": getattr(structured, "next_follow_time_text", ""),
            }
            if kind == "FOLLOW_UP"
            else {
                "meeting_subject": getattr(structured, "meeting_subject", ""),
                "key_minutes": [getattr(structured, "content", "")] if getattr(structured, "content", "") else [],
                "next_step_summary": getattr(structured, "next_action", ""),
            }
        )
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")
    draft.content_json = _merge_canonical(kind, draft.content_json, payload, correction_text=correction_text)
    if draft.participants.status == "ACCEPTED" and "participants" in original.content_json:
        # User-edited contacts outrank a re-organized pass, like accepted scalar slots.
        draft.content_json["participants"] = original.content_json["participants"]
    for slot_name, canonical_name in (
        ("content", "content" if kind == "FOLLOW_UP" else "key_minutes"),
        ("next_action", "next_action" if kind == "FOLLOW_UP" else "next_step_summary"),
        ("next_follow_time", "next_follow_time_text"),
        ("meeting_subject", "meeting_subject"),
    ):
        slot = getattr(draft, slot_name)
        if slot.status not in {"ACCEPTED", "EXPLICITLY_NONE"} or canonical_name not in draft.content_json:
            continue
        if slot.status == "EXPLICITLY_NONE":
            text = ""
            if slot_name == "next_action" and slot.value:
                draft.content_json["next_action_absence_reason"] = slot.value
        else:
            text = slot.value or ""
        draft.content_json[canonical_name] = (
            [text] if text and canonical_name == "key_minutes" else ([] if canonical_name == "key_minutes" else text)
        )
    if draft.next_action.status == "EXPLICITLY_NONE":
        draft.content_json["next_action" if kind == "FOLLOW_UP" else "next_step_summary"] = ""
        if kind != "FOLLOW_UP":
            draft.content_json["action_items"] = []
        draft.content_json["next_follow_time_text"] = ""
        draft.next_follow_time = DraftField(status="MISSING")

    def _patch(name: str, value: str, *, accumulate: bool = False) -> None:
        text = value.strip()
        if not text:
            return
        current = getattr(draft, name)
        if current.status in {"ACCEPTED", "EXPLICITLY_NONE"}:
            return
        merged = _merge_text(current.value or "", text) if accumulate else text
        setattr(draft, name, DraftField(status="CANDIDATE", value=merged))

    canonical = draft.content_json
    _patch("content", str(canonical.get("content") or "\n".join(canonical.get("key_minutes", []))), accumulate=False)
    _patch("next_action", str(canonical.get("next_action") or getattr(structured, "next_action", "")))
    if draft.next_action.status != "EXPLICITLY_NONE":
        _patch(
            "next_follow_time",
            str(canonical.get("next_follow_time_text") or getattr(structured, "next_follow_time_text", "")),
        )
    _patch("meeting_subject", str(canonical.get("meeting_subject") or getattr(structured, "meeting_subject", "")))
    _patch("participants", str(getattr(structured, "participants", "")))
    _patch("customer", str(getattr(structured, "customer_name", "")))
    mentions = list(getattr(structured, "temporal_mentions", []) or [])
    actions = list(getattr(structured, "actions", []) or [])
    from app.services.assistant.temporal_evidence import (
        TemporalContractError,
        apply_temporal_answer,
        attach_source_evidence,
    )

    if temporal_answer_id is not None:
        record = next((item for item in reversed(draft.source_records) if item.text == correction_text), None)
        if record is None or model_source_text is None:
            raise TemporalContractError("temporal answer has no source segment")
        # Answering a date wait cannot change customer binding or the next action.
        draft.customer = original.customer
        draft.next_action = original.next_action
        draft.content_json["next_action" if kind == "FOLLOW_UP" else "next_step_summary"] = (
            original.next_action.value or ""
        )
        apply_temporal_answer(
            draft,
            target_id=temporal_answer_id,
            source_text=model_source_text,
            answer_segment_id=record.segment_id,
            mentions=mentions,
            actions=actions,
        )
    else:
        latest = next((item for item in reversed(draft.source_records) if item.text == correction_text), None)
        attach_source_evidence(
            draft,
            source_text=(
                model_source_text
                if model_source_text is not None
                else "\n".join(item.text for item in draft.source_records)
            ),
            latest_segment_id=latest.segment_id if latest is not None else None,
            mentions=mentions,
            actions=actions,
            # Legacy drafts without an evidence bundle still resolve an explicitly
            # accepted date through their existing server-side confirmation parser.
            scan_dates=kind == "FOLLOW_UP"
            and not (
                original.next_follow_time.status == "ACCEPTED"
                and original.next_follow_time.value == correction_text
                and "temporal_evidence" not in original.content_json
            ),
        )
    return draft


def apply_quality_score(draft: TaskDraft, score: int) -> TaskDraft:
    """Record the server gate score onto the draft for card display."""

    draft.quality_score = DraftField(status="CANDIDATE", value=str(score))
    return draft


_FAILURE_CAUSE_LIMIT = 500


def _structuring_failure(exc: BaseException, *, stage: str) -> dict[str, object]:
    """Classify a structuring failure and keep the underlying exception visible."""

    from app.services.assistant.temporal_evidence import ActionContractError, TemporalContractError

    decisive: BaseException = exc
    cursor: BaseException | None = exc
    while cursor is not None:
        if isinstance(cursor, ActionContractError):
            decisive = cursor
            break
        if isinstance(cursor, TemporalContractError):
            decisive = cursor
            break
        cursor = cursor.__cause__
    if isinstance(decisive, ActionContractError):
        failure = "action_evidence"
    elif isinstance(decisive, TemporalContractError):
        failure = "temporal_evidence"
    elif stage == "apply" and isinstance(exc, ValidationError):
        failure = "draft_merge"
    elif stage == "reconcile":
        failure = "action_evidence"
    else:
        failure = "provider_schema"
    root = exc
    while root.__cause__ is not None:
        root = root.__cause__
    cause = f"{type(root).__name__}: {root}"
    if root is not exc:
        cause = f"{type(exc).__name__}: {exc} ({cause})"
    return {
        "accepted": False,
        "retryable": True,
        "failure": failure,
        "error_type": type(decisive).__name__,
        "cause": cause[:_FAILURE_CAUSE_LIMIT],
    }


def _budget_exhausted() -> bool:
    remaining = attempt_budget_remaining()
    return remaining is not None and remaining < 1


def fail_model_stage(
    db: Session,
    task: AssistantTask,
    exc: BaseException,
    *,
    stage: str,
    draft: TaskDraft | None = None,
    detail: dict[str, object] | None = None,
) -> NoReturn:
    """Flush one technical failure. The caller must already have committed the source."""

    public_stage = "structure" if stage in {"apply", "reconcile"} else stage
    code, retryable, origin = classify_stage_failure(exc, public_stage)
    if draft is not None and public_stage == "structure":
        draft.quality_score = DraftField(status="MISSING")
        draft.score_reason = None
        draft.score_detail = {}
    message = stage_user_message(code=code, stage=public_stage, activity_kind=task.activity_kind)
    payload: dict[str, object] = dict(detail or {})
    payload.update(
        code=code.value,
        stage=public_stage,
        retryable=retryable,
        failure_origin=origin,
        message=message,
    )
    action_name = {
        "classify": "classify_kind",
        "quality_gate": "quality_gate",
    }.get(public_stage, "structure_draft")
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            draft=draft,
            error_code=code.value,
            action_actor="SYSTEM",
            action_name=action_name,
            action_result=payload,
        ),
    )
    raise AssistantStageFailure(
        code=code,
        stage=public_stage,
        retryable=retryable,
        user_message=message,
        task_public_id=result.task.public_id,
        failure_origin=origin,
    )


def _record_structuring_failure(
    db: Session,
    task: AssistantTask,
    draft: TaskDraft,
    exc: BaseException,
    *,
    stage: str,
) -> NoReturn:
    detail = _structuring_failure(exc, stage=stage)
    code, _, _ = classify_stage_failure(exc, "structure")
    if detail["failure"] == "provider_schema" and code is AssistantFailureCode.UPSTREAM_TIMEOUT:
        detail["failure"] = "upstream_timeout"
    fail_model_stage(db, task, exc, stage=stage, draft=draft, detail=detail)


def raise_quality_gate_failure(db: Session, task: AssistantTask, exc: BaseException) -> NoReturn:
    """Persist a technical quality failure and stop the turn. Never asks a field."""

    fail_model_stage(
        db,
        task,
        exc,
        stage="quality_gate",
        detail={
            "passed": False,
            "failure": "quality_gate",
            "error_type": type(exc).__name__,
            "cause": failure_cause(exc),
        },
    )


async def intake_step(
    db: Session,
    task: AssistantTask,
    user_text: str,
    structurer: KindStructurer,
    gate: QualityGateProtocol | None = None,
    reporter: ProgressReporter | None = None,
    from_waiting: bool = False,
    accept_source: bool = True,
    temporal_answer_id: str | None = None,
) -> tuple[AssistantTask, str, TaskWaiting | None, bool]:
    """Run one intake pass; returns (task, message, waiting, failed)."""

    if reporter is None:
        reporter = NullProgressReporter()

    accepted_draft = TaskDraft.model_validate(task.draft_json or {})
    accepted = append_source(db, task, accepted_draft, user_text) if accept_source else False
    if (
        temporal_answer_id is None
        and accept_source
        and not accepted
        and accepted_draft.quality_score.status == "CANDIDATE"
    ):
        return task, "整理稿已就绪。", None, False
    accepted_draft.quality_score = DraftField(status="MISSING")
    accepted_draft.score_reason = None
    accepted_draft.score_detail = {}
    if accepted_draft.model_dump(mode="json") != (task.draft_json or {}):
        task = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=accepted_draft,
                action_actor="USER",
                action_name="accept_source",
                action_result={
                    "segment_id": accepted_draft.source_records[-1].segment_id
                    if accepted_draft.source_records
                    else None
                },
            ),
        ).task
        db.commit()
        db.refresh(task)
    if from_waiting:
        if task.activity_kind is None:
            raise ValueError("field answer requires a selected activity kind")
    elif task.activity_kind is None:
        draft = TaskDraft.model_validate(task.draft_json or {})
        if _budget_exhausted():
            fail_model_stage(db, task, TimeoutError(), stage="classify", draft=draft)
        reporter.stage_start(_S_CLASSIFY)
        _t0 = time.monotonic()
        try:
            # The opening of a long transcript decides its kind; noise is still recorded on the full text.
            decision = await structurer.classify(
                db, team_id=task.team_id, user_text=user_text[:SINGLE_CALL_LIMIT]
            )
        except (AssistantLLMError, TimeoutError, ValueError, TypeError, ValidationError) as exc:
            fail_model_stage(db, task, exc, stage="classify", draft=draft)
        reporter.stage_done(_S_CLASSIFY, ms=int((time.monotonic() - _t0) * 1000))
        from app.services.assistant.noise import record_noise

        noted_draft = TaskDraft.model_validate(task.draft_json or {})
        channel_text = record_noise(noted_draft, user_text, decision)
        if decision.kind == "UNCLEAR":
            waiting = kind_waiting(task, source_text=channel_text)
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=waiting,
                    draft=noted_draft,
                    action_actor="SYSTEM",
                    action_name="ask_activity_kind",
                    action_result={"reason": decision.reason},
                ),
            )
            return result.task, waiting.prompt, waiting, False
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                activity_kind=decision.kind,
                draft=noted_draft,
                action_actor="SYSTEM",
                action_name="set_activity_kind",
                action_result={"kind": decision.kind, "source": "classifier"},
            ),
        )
        task = result.task

    draft = TaskDraft.model_validate(task.draft_json or {})
    # A saved draft from this same input is scored again, not organized again.
    # Kind changes pass accept_source=False and still organize.
    reuse_structure = (
        accept_source
        and not from_waiting
        and temporal_answer_id is None
        and not accepted
        and task.activity_kind is not None
        and draft.content.status == "CANDIDATE"
        and bool((draft.content.value or "").strip())
    )
    structured_model = ""
    if not reuse_structure:
        if _budget_exhausted():
            fail_model_stage(db, task, TimeoutError(), stage="structure", draft=draft)

        # Every pass organizes the whole original input (screenshot plus every
        # supplement), so a supplement after a timeout never loses earlier sources.
        structure_text = "\n".join(record.text for record in draft.source_records) or user_text
        try:
            if len(structure_text) > SINGLE_CALL_LIMIT:
                structured = await structure_in_segments(
                    db,
                    task,
                    structurer,
                    kind=task.activity_kind or "FOLLOW_UP",
                    text=structure_text,
                    reporter=reporter,
                    stage=_S_STRUCTURE,
                )
            else:
                reporter.stage_start(_S_STRUCTURE)
                _t0 = time.monotonic()
                structured = await structurer.structure(
                    db, team_id=task.team_id, kind=task.activity_kind or "FOLLOW_UP", user_text=structure_text
                )
                reporter.stage_done(_S_STRUCTURE, ms=int((time.monotonic() - _t0) * 1000))
        except (AssistantLLMError, TimeoutError, ValueError, TypeError, ValidationError) as exc:
            # Technical failure keeps the task ACTIVE but must not look like success.
            _record_structuring_failure(db, task, draft, exc, stage="structure")
        structured_model = getattr(structured, "structuring_model", "") or ""

        try:
            draft = apply_structured_draft(
                task,
                structured,
                correction_text=user_text,
                temporal_answer_id=temporal_answer_id,
                model_source_text=structure_text,
            )
        except (ValueError, TypeError, ValidationError) as exc:
            draft = TaskDraft.model_validate(task.draft_json or {})
            _record_structuring_failure(db, task, draft, exc, stage="apply")
        try:
            reconcile_action_evidence(draft, task.activity_kind or "FOLLOW_UP")
        except (ValueError, TypeError, ValidationError) as exc:
            draft = TaskDraft.model_validate(task.draft_json or {})
            _record_structuring_failure(db, task, draft, exc, stage="reconcile")
        draft.quality_score = DraftField(status="MISSING")
        draft.score_reason = None
        draft.score_detail = {}
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                action_actor="SYSTEM",
                action_name="structure_draft",
                action_result={"accepted": True, "kind_confirmed": getattr(structured, "kind_confirmed", None)},
            ),
        )
        task = result.task

    if gate is None:
        return task, "已整理完成。", None, False

    draft = TaskDraft.model_validate(task.draft_json or {})
    # No budget pre-check here: once organizing saved a draft, scoring is still
    # attempted. The transport still caps the call by the remaining attempt budget.
    reporter.stage_start(_S_GATE)
    _t0 = time.monotonic()
    try:
        gate_outcome = await gate.evaluate(
            db,
            team_id=task.team_id,
            user_text="\n".join(draft.source_segments),
            content=draft.content.value or "",
            next_action=draft.next_action.value or "",
            kind=task.activity_kind or "FOLLOW_UP",
            content_json=draft.content_json,
        )
        if (
            not isinstance(gate_outcome, QualityGateOutcome)
            or not isinstance(gate_outcome.score, int)
            or isinstance(gate_outcome.score, bool)
            or not 0 <= gate_outcome.score <= 100
            or not isinstance(gate_outcome.passed, bool)
            or not isinstance(gate_outcome.reason, str)
            or not gate_outcome.reason.strip()
            or (gate_outcome.detail is not None and not isinstance(gate_outcome.detail, dict))
        ):
            raise ValueError("quality gate returned an invalid outcome")
        reporter.stage_done(_S_GATE, ms=int((time.monotonic() - _t0) * 1000), score=gate_outcome.score)
    except (AssistantLLMError, TimeoutError, ValueError, TypeError) as exc:
        raise_quality_gate_failure(db, task, exc)

    draft.score_reason = gate_outcome.reason
    draft.score_detail = {
        **(gate_outcome.detail or {}),
        "structuring_model_name": structured_model or None,
    }
    # Scoring and next-action presence are independent prerequisites.
    from app.services.assistant.temporal_evidence import commitment_only

    action_present = (
        draft.next_action.status == "EXPLICITLY_NONE"
        or bool((draft.next_action.value or "").strip())
        or commitment_only(draft)
    )
    passed = gate_outcome.passed and action_present
    if passed:
        apply_quality_score(draft, gate_outcome.score)
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            draft=draft,
            action_actor="SYSTEM",
            action_name="quality_gate",
            action_result={"passed": passed, "score": gate_outcome.score, "reason": gate_outcome.reason},
        ),
    )
    task = result.task
    from app.services.assistant.temporal_evidence import temporal_waiting

    if temporal_waiting(draft) is not None:
        return task, "仍需确认当前动作的时间信息。", None, False
    if passed:
        return task, "已整理完成。", None, False

    if not action_present:
        gap_field, question = "next_action", "下一步是谁在什么时间做什么？如暂无下一步，请明确说明。"
    else:
        gap_field = gate_outcome.gap_field or "content"
        question = gate_outcome.question or "请补充这次沟通的关键信息。"

    gap = TaskWaiting(
        type="FIELD",
        field=gap_field,
        question_id=f"q_gap_{task.public_id}_{task.version}",
        prompt=question,
    )
    result = apply_task_update(
        db,
        task,
        TaskUpdate(
            waiting=gap,
            action_actor="SYSTEM",
            action_name="ask_quality_gap",
            action_result={"prompt": gap.prompt},
        ),
    )
    return result.task, gap.prompt, gap, False
