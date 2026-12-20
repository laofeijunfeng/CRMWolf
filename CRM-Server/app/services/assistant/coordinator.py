"""Coordinate durable intake, typed waits, frozen writes and CRM proposals."""
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, replace
from time import monotonic
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from app.models.assistant import AssistantTask, AssistantTaskStatus, AssistantWaitingType
from app.services.assistant.action_evidence import append_source, parse_deadline, reconcile_action_evidence
from app.services.assistant.activity_edit import (
    EDITABLE_ACTIVITY_FIELD_LABELS,
    ActivityEditValidationError,
    activity_edit_time,
    apply_activity_edits,
    editable_activity_channel_options,
    editable_activity_fields,
)
from app.services.assistant.confirmation import (
    build_activity_confirmation,
    command_fingerprint,
    execute_confirmation,
    persist_activity_confirmation,
    restore_activity_confirmation,
)
from app.services.assistant.contracts import DraftField, TaskAuthority, TaskDraft, TaskWaiting
from app.services.assistant.customer_resolution import resolve_customer_candidates_for_assistant
from app.services.assistant.events import NullProgressReporter, ProgressReporter, stage
from app.services.assistant.failure_contract import ACTIVITY_COMMIT_UNKNOWN_MESSAGE
from app.services.assistant.intake_flow import (
    _budget_exhausted,
    fail_model_stage,
    intake_step,
    kind_waiting,
    raise_quality_gate_failure,
)
from app.services.assistant.intent import INTENT_FIELD, not_written
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.reply_cards import ReplyCategory  # noqa: TC001
from app.services.assistant.segmented_structure import SINGLE_CALL_LIMIT
from app.services.assistant.task_operations import activity_commit_is_unknown
from app.services.assistant.task_state import (
    InvalidTaskTransitionError,
    TaskUpdate,
    apply_task_update,
    load_authority,
    load_draft,
    load_waiting,
)
from app.utils.time import resolve_follow_up_time

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from app.services.assistant.confirmation import ActivityWriter
    from app.services.assistant.intake import KindStructurer
    from app.services.assistant.proposals import ProposalExecutor
    from app.services.assistant.quality_gate import QualityGate

logger = logging.getLogger(__name__)


class AssistantInput(BaseModel):
    """One channel-normalized user submission."""

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=32, description="text | submit_field | confirm | cancel")
    text: str | None = Field(default=None, max_length=100_000, description="text or field answer payload")
    choice: str | None = Field(default=None, max_length=64, description="enum choice payload (kind, confirm)")
    values: dict[str, JsonValue] | None = None
    form_revision: int | None = None
    choices: list[str] | None = None
    suppress_week: bool = False
    reason: str | None = None
    # Natural-language correction: the exact quote the model bound the change to.
    correction_quote: str | None = Field(default=None, max_length=2000)
    # One sentence correcting several fields: every quote the model bound a change to.
    correction_quotes: list[str] | None = Field(default=None, max_length=6)


class CoordinatorReply(BaseModel):
    """What the coordinator produced for one submission."""

    model_config = ConfigDict(extra="forbid")

    task_public_id: str
    status: str
    message: str = Field(min_length=1, max_length=2000)
    waiting: TaskWaiting | None = None
    card: str | None = None
    reply_category: ReplyCategory | None = None


@dataclass(frozen=True)
class NextActionDecision:
    """Agent-LLM seam output: one action name plus candidate parameters."""

    action: str
    parameters: dict[str, object]


class NextActionChooser(Protocol):
    """Agent-LLM seam; production implementation is async."""

    async def choose(self, task: AssistantTask) -> NextActionDecision: ...


@dataclass
class CoordinatorOutcome:
    reply: CoordinatorReply
    task: AssistantTask
    start_followup: bool = False


class AssistantCoordinator:
    """Owns waiting-state routing; never extracts business fields itself."""

    def __init__(
        self,
        next_action_chooser: NextActionChooser,
        structurer: KindStructurer | None = None,
        writer: ActivityWriter | None = None,
        proposal_executor: ProposalExecutor | None = None,
        quality_gate: object | None = None,
        follow_up: object | None = None,
    ) -> None:
        self._next_action_chooser = next_action_chooser
        self._structurer = structurer
        self._writer = writer
        self._proposal_executor = proposal_executor
        self._quality_gate = quality_gate
        self._follow_up = follow_up

    async def handle_task(
        self,
        db: Session,
        task: AssistantTask,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        if reporter is None:
            reporter = NullProgressReporter()
        if task.status in {"COMPLETED", "CANCELLED", "FAILED"}:
            raise InvalidTaskTransitionError(
                f"task {task.public_id} is terminal ({task.status}); no further transitions"
            )

        if activity_commit_is_unknown(task):
            raise InvalidTaskTransitionError(ACTIVITY_COMMIT_UNKNOWN_MESSAGE)

        waiting = load_waiting(task)

        if user_input.kind == "cancel":
            return self._cancel(db, task)
        if (
            waiting is not None
            and waiting.type == AssistantWaitingType.OBJECT_SELECTION
            and waiting.field == INTENT_FIELD
        ):
            return await self._answer_intent(db, task, user_input, reporter)
        if task.task_kind != "customer_activity":
            from app.services.assistant.entity_tasks import handle_entity_task

            return await handle_entity_task(db, task, user_input, reporter=reporter)
        if user_input.kind == "continue_proposals":
            if waiting is not None or not any(
                item.get("kind") == "customer_activity" for item in task.committed_json or []
            ):
                raise InvalidTaskTransitionError("proposal continuation requires a committed activity")
            listed = await self._offer_profile_or_none(db, task, reporter)
            if listed is not None:
                return listed
            handled = await self._open_follow_up_or_none(db, task, reporter)
            if handled is not None:
                return handled
            from app.services.assistant.proposals import offer_next_proposal

            updated, message, _ = await offer_next_proposal(db, task, reporter=reporter)
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=updated.public_id,
                    status=updated.status,
                    message=message,
                    waiting=load_waiting(updated),
                ),
                updated,
            )

        if waiting is not None:
            return await self._answer_waiting(db, task, waiting, user_input, reporter=reporter)

        if user_input.kind == "reopen_confirmation":
            return self._reopen_confirmation(db, task)

        if user_input.text:
            from app.services.assistant.temporal_evidence import (
                is_temporal_supplement_candidate,
                temporal_supplement_target,
            )

            target_id = temporal_supplement_target(load_draft(task))
            if target_id is not None and is_temporal_supplement_candidate(user_input.text):
                return await self._apply_temporal_text(db, task, user_input.text, target_id, reporter)

        if (
            not user_input.text
            and user_input.choice == "activity"
            and load_draft(task).content.status == "MISSING"
            and bool((task.goal or "").strip())
        ):
            # Retry of an intent-selection turn after clear_waiting already committed.
            return await self.handle_task(db, task, AssistantInput(kind="text", text=task.goal), reporter)

        if (
            not user_input.text
            and task.activity_kind is not None
            and load_draft(task).content.status == "MISSING"
        ):
            # Reprocessing an answer whose card is already closed: the goal text was never organized.
            structured = await self._structure_goal(db, task, reporter)
            if isinstance(structured, CoordinatorOutcome):
                return structured
            task = structured
        elif self._structurer is not None and user_input.text:
            if self._follow_up is not None and task.activity_kind not in {"ONLINE_MEETING", "OFFLINE_MEETING"}:
                begun = await self._begin_follow_up(db, task, user_input.text, reporter, accept_source=True)
                if isinstance(begun, CoordinatorOutcome):
                    return begun
                task = begun
            else:
                task, message, paused_waiting, failed = await intake_step(
                    db, task, user_input.text, self._structurer, gate=self._quality_gate, reporter=reporter
                )
                if failed or paused_waiting is not None:
                    return CoordinatorOutcome(
                        reply=CoordinatorReply(
                            task_public_id=task.public_id,
                            status=task.status,
                            message=message,
                            waiting=paused_waiting,
                            reply_category="cannot_handle" if failed else None,
                        ),
                        task=task,
                    )

        return await self._prepare_confirmation(db, task, reporter=reporter)

    async def _answer_intent(
        self, db: Session, task: AssistantTask, user_input: AssistantInput, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        """The user settles entity-vs-activity once; the original sentence then runs on the chosen path."""

        if user_input.choice == "cancel":
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    status=AssistantTaskStatus.CANCELLED,
                    clear_waiting=True,
                    action_actor="USER",
                    action_name="select_intent",
                    action_result={"choice": "cancel"},
                ),
            ).task
            db.commit()
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message=not_written("好的，这次不记录"),
                    waiting=None,
                    reply_category="cancelled",
                ),
                task,
            )
        task = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                task_kind="customer_activity" if user_input.choice == "activity" else None,
                action_actor="USER",
                action_name="select_intent",
                action_result={"choice": user_input.choice},
            ),
        ).task
        db.commit()
        return await self.handle_task(db, task, AssistantInput(kind="text", text=task.goal), reporter)

    def _cancel(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        from app.services.assistant.proposals import has_unresolved_proposal_claim
        from app.services.assistant.turns import AssistantStateConflict, has_frozen_disposition_settlement

        if has_unresolved_proposal_claim(db, task):
            raise AssistantStateConflict(
                "商机提交结果待核对，暂不能取消。" if task.task_kind == "customer_activity"
                else "上次保存结果待核对，暂不能取消。"
            )
        if has_frozen_disposition_settlement(task):
            raise AssistantStateConflict("历史任务结果待核对，暂不能取消。")
        # D29: a cancelled activity lists no profile items; the rep can still save them directly.
        uncommitted_activity = task.task_kind == "customer_activity" and not any(
            item.get("kind") == "customer_activity" for item in task.committed_json or []
        )
        cancelled_message = "已停下这件事。资料可以直接让我单独保存" if uncommitted_activity else "已停下这件事"
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                status=AssistantTaskStatus.CANCELLED,
                clear_waiting=True,
                action_actor="USER",
                action_name="cancel_task",
                action_input={"source": "explicit_user_cancel", "input_kind": "cancel"},
            ),
        )
        logger.info(
            "assistant_task_cancelled source=explicit_user_cancel task=%s",
            result.task.public_id,
        )
        return CoordinatorOutcome(
            reply=CoordinatorReply(
                task_public_id=result.task.public_id,
                status=result.task.status,
                message=cancelled_message,
                reply_category="cancelled",
            ),
            task=result.task,
        )

    async def _answer_waiting(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        if reporter is None:
            reporter = NullProgressReporter()
        """Waiting replies patch exactly one field; no model call happens."""

        if waiting.type == AssistantWaitingType.CONFIRMATION:
            return await self._answer_confirmation(db, task, user_input, reporter=reporter)
        if waiting.type == AssistantWaitingType.CONFIRMATION_EDIT:
            return await self._answer_activity_edit(db, task, waiting, user_input, reporter=reporter)
        if waiting.type == AssistantWaitingType.PROPOSAL_FORM:
            return await self._answer_proposal_form(db, task, waiting, user_input, reporter=reporter)
        if waiting.type == AssistantWaitingType.ACTIVITY_KIND:
            return await self._answer_activity_kind(db, task, user_input, reporter=reporter)
        if waiting.type == AssistantWaitingType.OBJECT_SELECTION:
            return await self._answer_object_selection(db, task, waiting, user_input, reporter=reporter)
        if waiting.type == AssistantWaitingType.FOLLOW_UP_DISPOSITION:
            return await self._answer_open_follow_up(db, task, user_input)
        if waiting.type == AssistantWaitingType.PROFILE_PROPOSALS:
            return await self._answer_profile(db, task, user_input, reporter)
        if waiting.field == "temporal_choice":
            return await self._answer_temporal_choice(db, task, waiting, user_input, reporter=reporter)
        return await self._answer_field(db, task, waiting, user_input, reporter=reporter)

    async def _prepare_confirmation(
        self,
        db: Session,
        task: AssistantTask,
        *,
        reporter: ProgressReporter | None = None,
        pending_draft: TaskDraft | None = None,
        edit_action: str | None = None,
        edit_input: dict[str, object] | None = None,
    ) -> CoordinatorOutcome:
        reporter = reporter or NullProgressReporter()
        draft = pending_draft if pending_draft is not None else load_draft(task)
        from app.services.assistant.temporal_evidence import temporal_waiting
        edited_time = activity_edit_time(draft.content_json, "next_follow_time")

        if edited_time is None and temporal_waiting(draft) is not None:
            gated = await self._gate_temporal_evidence(
                db, task, draft, persist_waiting=pending_draft is None
            )
            if isinstance(gated, CoordinatorOutcome):
                return gated
        if draft.quality_score.status != "CANDIDATE":
            return await self._advance(db, task, reporter)
        if task.authority_json.get("frozen_activity_command") and edit_action is None and pending_draft is None:
            # An authorized edit re-signs the card in the same transition that replaces the draft.
            raise InvalidTaskTransitionError("frozen activity requires its matching waiting action")
        temporal = draft.content_json.get("temporal_evidence")
        next_follow_time_granularity: str
        if edited_time is not None:
            next_follow_time, next_follow_time_granularity = edited_time
            if next_follow_time is not None and next_follow_time_granularity == "DATE":
                next_follow_time = next_follow_time.replace(hour=9)
        elif isinstance(temporal, dict) and temporal.get("version") == "temporal-evidence-v1":
            gated = await self._gate_temporal_evidence(
                db, task, draft, persist_waiting=pending_draft is None
            )
            if isinstance(gated, CoordinatorOutcome):
                return gated
            task, next_follow_time, next_follow_time_granularity = gated
            if pending_draft is None:
                draft = load_draft(task)
        else:
            time_text = (draft.next_follow_time.value or "").strip()
            source = next((record for record in reversed(draft.source_records) if time_text in record.text), None)
            next_follow_time_granularity = "UNKNOWN"
            if source is not None and time_text:
                resolved, granularity = parse_deadline(time_text, anchor=source.recorded_at)
                next_follow_time_granularity = granularity
                if resolved is not None and granularity == "DATE":
                    next_follow_time = resolved.replace(hour=9)
                else:
                    next_follow_time = resolved
            else:
                next_follow_time = resolve_follow_up_time(time_text, base=task.created_time) if time_text else None
                if time_text:
                    _, next_follow_time_granularity = parse_deadline(time_text, anchor=task.created_time)
            if time_text and (
                next_follow_time is None
                or (
                    draft.next_follow_time.status != "ACCEPTED"
                    and not any(time_text in segment for segment in draft.source_segments)
                )
            ):
                waiting = TaskWaiting(
                    type=AssistantWaitingType.FIELD,
                    field="next_follow_time",
                    question_id=f"q_time_{task.public_id}_{task.version}",
                    prompt="下次跟进时间无法确定，请提供具体日期和时间。",
                )
                result = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        waiting=waiting,
                        action_actor="SYSTEM",
                        action_name="ask_follow_up_time",
                        action_result={"reason": "UNRESOLVED_TIME"},
                    ),
                )
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=result.task.public_id,
                        status=result.task.status,
                        message=waiting.prompt,
                        waiting=load_waiting(result.task),
                    ),
                    result.task,
                )
        customer_id = task.authority_json.get("customer_public_id")
        if customer_id:
            from app.crud.permission import permission_crud
            from app.services.customer_activity_access_policy import (
                CustomerActivityAccessDeniedError,
                CustomerActivityCustomerNotFoundError,
                customer_activity_access_policy,
            )

            codes = {
                permission.code for permission in permission_crud.get_user_permissions(db, task.user_id, task.team_id)
            }
            try:
                customer = customer_activity_access_policy.resolve_customer(
                    db,
                    customer_identifier=customer_id,
                    team_id=task.team_id,
                    user_id=task.user_id,
                    permission_codes=codes,
                )
            except CustomerActivityAccessDeniedError:
                return self._customer_permission_denied(db, task)
            except CustomerActivityCustomerNotFoundError:
                return self._ask_customer(db, task, code="NOT_FOUND")
        elif draft.customer.value:
            resolution = resolve_customer_candidates_for_assistant(
                db,
                team_id=task.team_id,
                user_id=task.user_id,
                customer_name=draft.customer.value,
            )
            if resolution.status == "RESOLVED":
                customer = resolution.customer
            elif resolution.status == "AMBIGUOUS":
                waiting = TaskWaiting(
                    type=AssistantWaitingType.OBJECT_SELECTION,
                    field="customer",
                    question_id=f"q_cust_{task.public_id}_{task.version}",
                    prompt="请选择这次沟通对应的客户。",
                    candidates=resolution.candidates,
                )
                result = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        waiting=waiting,
                        action_actor="SYSTEM",
                        action_name="choose_customer",
                        action_result={"candidate_count": len(resolution.candidates)},
                    ),
                )
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=task.public_id,
                        status=task.status,
                        message=waiting.prompt,
                        waiting=load_waiting(result.task),
                    ),
                    result.task,
                )
            elif resolution.status == "DEPENDENCY_FAILURE":
                raise RuntimeError("customer resolution unavailable")
            elif resolution.status == "PERMISSION_DENIED":
                return self._customer_permission_denied(db, task)
            else:
                return self._ask_customer(db, task, code="NOT_FOUND")
        else:
            return self._ask_customer(db, task)
        context_card = None
        scoped_authority: dict[str, object] | None = None
        context_cleared_opportunity = False
        if self._follow_up is not None and (task.activity_kind or "") == "FOLLOW_UP":
            attached = await self._attach_follow_up_context(
                db, task, customer, reporter, pending_draft=pending_draft
            )
            if isinstance(attached, CoordinatorOutcome):
                return attached
            scoped_authority, context_card, context_cleared_opportunity = attached
        command, waiting = build_activity_confirmation(
            task,
            draft=draft,
            customer=customer,
            next_follow_time=next_follow_time,
            next_follow_time_granularity=next_follow_time_granularity,
            context_card=context_card,
        )
        updated, waiting = persist_activity_confirmation(
            db,
            task,
            draft=draft,
            command=command,
            waiting=waiting,
            action_name=edit_action or "freeze_activity",
            action_input=edit_input,
            context_authority=scoped_authority,
            clear_opportunity=context_cleared_opportunity and edit_action is not None,
        )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=updated.public_id, status=updated.status, message=waiting.prompt, waiting=waiting
            ),
            updated,
        )

    def _ask_customer(self, db: Session, task: AssistantTask, *, code: str | None = None) -> CoordinatorOutcome:
        waiting = TaskWaiting(
            type=AssistantWaitingType.FIELD,
            field="customer",
            question_id=f"q_customer_{task.public_id}_{task.version}",
            prompt="未找到对应客户，请核对并提供客户准确名称。" if code else "请提供客户准确名称。",
        )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                waiting=waiting,
                error_code=code,
                action_actor="SYSTEM",
                action_name="ask_customer_name",
                action_result={"code": code} if code else {},
            ),
        )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=task.public_id,
                status=task.status,
                message=waiting.prompt,
                waiting=load_waiting(result.task),
            ),
            result.task,
        )

    def _customer_permission_denied(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                error_code="PERMISSION_DENIED",
                action_actor="SYSTEM",
                action_name="customer_permission_denied",
                action_result={"code": "PERMISSION_DENIED"},
            ),
        )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=task.public_id,
                status=task.status,
                message="没有权限记录该客户活动，请联系管理员确认客户访问权限。",
                reply_category="cannot_handle",
            ),
            result.task,
        )

    async def _answer_object_selection(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        if reporter is None:
            reporter = NullProgressReporter()
        from app.crud.permission import permission_crud
        from app.services.customer_activity_access_policy import customer_activity_access_policy

        if waiting.field == "opportunity":
            return await self._answer_opportunity_selection(db, task, waiting, user_input)
        customer_id = user_input.choice
        if customer_id not in {item.get("id") for item in waiting.candidates}:
            raise InvalidTaskTransitionError("customer choice is not in the signed waiting card")
        codes = {permission.code for permission in permission_crud.get_user_permissions(db, task.user_id, task.team_id)}
        customer = customer_activity_access_policy.resolve_customer(
            db,
            customer_identifier=customer_id,
            team_id=task.team_id,
            user_id=task.user_id,
            permission_codes=codes,
        )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                clear_follow_up_opportunity=True,
                authority=TaskAuthority(customer_public_id=customer.public_id),
                action_actor="USER",
                action_name="select_customer",
                action_result={"customer_public_id": customer.public_id},
            ),
        )
        return await self._continue_after_customer(db, result.task, reporter=reporter)

    async def _gate_temporal_evidence(
        self, db: Session, task: AssistantTask, draft: TaskDraft, *, persist_waiting: bool = True
    ) -> CoordinatorOutcome | tuple[AssistantTask, datetime | None, str]:
        from app.services.assistant.temporal_evidence import project_draft, resolved_sales_follow_up, temporal_waiting

        project_draft(draft)
        spec = temporal_waiting(draft)
        if spec is not None:
            raw_candidates = spec.get("candidates")
            if isinstance(raw_candidates, list):
                candidates = [item for item in raw_candidates if isinstance(item, dict)]
            else:
                candidates = []
            waiting = TaskWaiting(
                type=AssistantWaitingType.FIELD,
                field="temporal_choice" if candidates else "next_follow_time",
                question_id=f"q_time_{task.public_id}_{task.version}",
                prompt=str(spec["prompt"]),
                candidates=candidates,
                temporal_target={
                    "mention_id": spec.get("mention_id"),
                    "business_action_id": spec.get("business_action_id"),
                    "reason": spec["reason"],
                    "time_role": spec.get("time_role", "SALES_FOLLOW_UP"),
                },
            )
            if not persist_waiting:
                # The caller holds an unsaved draft and will publish this waiting state with it.
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=task.public_id, status=task.status, message=waiting.prompt, waiting=waiting
                    ),
                    task,
                )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="ask_temporal_evidence",
                    action_result={"reason": spec["reason"], "candidate_count": len(candidates)},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=waiting.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        resolved, granularity = resolved_sales_follow_up(draft)
        if resolved is not None and granularity == "DATE":
            # Same unspoken-time default as the legacy path: remind at 09:00.
            resolved = resolved.replace(hour=9)
        if not persist_waiting:
            return task, resolved, granularity
        result = apply_task_update(
            db,
            task,
            TaskUpdate(draft=draft, action_actor="SYSTEM", action_name="project_temporal_evidence"),
        )
        return result.task, resolved, granularity

    async def _answer_temporal_choice(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        from app.services.assistant.temporal_evidence import (
            TemporalContractError,
            apply_temporal_choice,
            match_temporal_choice_id,
        )

        if reporter is None:
            reporter = NullProgressReporter()
        if not self._temporal_wait_matches(task, waiting):
            return await self._refresh_temporal_wait(db, task)
        choice = (user_input.choice or "").strip()
        if not choice:
            choice = match_temporal_choice_id(waiting.candidates, user_input.text or "") or ""
        offered = {str(item.get("id")) for item in waiting.candidates if isinstance(item, dict)}
        if not choice or choice not in offered:
            if user_input.text and user_input.text.strip():
                target = waiting.temporal_target
                if target is not None and target.mention_id is not None:
                    return await self._apply_temporal_text(
                        db, task, user_input.text.strip(), target.mention_id, reporter
                    )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id, status=task.status, message=waiting.prompt, waiting=waiting
                ),
                task,
            )
        draft = load_draft(task)
        try:
            apply_temporal_choice(draft, choice)
        except TemporalContractError:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id, status=task.status, message=waiting.prompt, waiting=waiting
                ),
                task,
            )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                draft=draft,
                action_actor="USER",
                action_name="choose_temporal_evidence",
                action_input={"choice": choice},
                action_result={"accepted": True},
            ),
        )
        updated = result.task
        from app.services.assistant.temporal_evidence import temporal_waiting

        if temporal_waiting(load_draft(updated)) is not None:
            gated = await self._gate_temporal_evidence(db, updated, load_draft(updated))
            if isinstance(gated, CoordinatorOutcome):
                return gated
        if self._quality_gate is not None:
            scored = await self._rescore_temporal_choice(db, updated, reporter)
            if isinstance(scored, CoordinatorOutcome):
                return scored
            updated = scored
        return await self._prepare_confirmation(db, updated, reporter=reporter)

    @staticmethod
    def _temporal_wait_matches(task: AssistantTask, waiting: TaskWaiting) -> bool:
        from app.services.assistant.temporal_evidence import temporal_waiting

        spec = temporal_waiting(load_draft(task))
        target = waiting.temporal_target
        return bool(
            spec is not None
            and target is not None
            and target.mention_id == spec.get("mention_id")
            and target.business_action_id == spec.get("business_action_id")
            and target.reason == spec.get("reason")
        )

    async def _refresh_temporal_wait(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        """Reissue legacy/stale evidence questions; never accept an unbound scalar."""
        from app.services.assistant.temporal_evidence import temporal_waiting

        if temporal_waiting(load_draft(task)) is None:
            waiting = TaskWaiting(
                type="FIELD",
                field="content",
                question_id=f"q_context_{task.public_id}_{task.version}",
                prompt="已保留原有信息；还无法确定这个日期对应哪个动作，请补充是谁要做什么。",
            )
            updated = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=waiting,
                    clear_frozen_activity_command=True,
                    action_actor="SYSTEM",
                    action_name="clarify_temporal_context",
                ),
            ).task
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=updated.public_id,
                    status=updated.status,
                    message=waiting.prompt,
                    waiting=load_waiting(updated),
                ),
                updated,
            )
        updated = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                clear_frozen_activity_command=True,
                action_actor="SYSTEM",
                action_name="refresh_temporal_target",
            ),
        ).task
        return await self._prepare_confirmation(db, updated)

    async def _apply_temporal_text(
        self, db: Session, task: AssistantTask, text: str, target_id: str, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        from app.services.assistant.temporal_evidence import (
            apply_temporal_answer,
            is_temporal_choice_answer,
            is_temporal_supplement,
            is_temporal_supplement_candidate,
            temporal_waiting,
        )

        scoped_answer = is_temporal_supplement(text) or is_temporal_choice_answer(load_draft(task), text)
        candidate_answer = is_temporal_supplement_candidate(text)
        if not scoped_answer and self._structurer is not None and (candidate_answer or self._quality_gate is not None):
            updated = apply_task_update(
                db,
                task,
                TaskUpdate(
                    clear_waiting=True,
                    clear_frozen_activity_command=True,
                    action_actor="USER",
                    action_name="accept_temporal_supplement",
                ),
            ).task
            updated, message, paused, failed = await intake_step(
                db,
                updated,
                text,
                self._structurer,
                gate=self._quality_gate,
                reporter=reporter,
                from_waiting=True,
                temporal_answer_id=target_id,
            )
            if failed or paused is not None:
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=updated.public_id,
                        status=updated.status,
                        message=message,
                        waiting=paused,
                        reply_category="cannot_handle" if failed else None,
                    ),
                    updated,
                )
            return await self._prepare_confirmation(db, updated, reporter=reporter)

        draft = load_draft(task)
        append_source(db, task, draft, text)
        record = next(record for record in reversed(draft.source_records) if record.text == text)
        apply_temporal_answer(
            draft,
            target_id=target_id,
            source_text="\n".join(record.text for record in draft.source_records),
            answer_segment_id=record.segment_id,
            mentions=[],
            actions=[],
        )
        updated = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                clear_waiting=True,
                clear_frozen_activity_command=True,
                action_actor="USER",
                action_name="answer_temporal_evidence",
                action_input={"target_id": target_id, "segment_id": record.segment_id},
            ),
        ).task
        if temporal_waiting(draft) is not None:
            gated = await self._gate_temporal_evidence(db, updated, draft)
            if isinstance(gated, CoordinatorOutcome):
                return gated
        if self._quality_gate is not None:
            scored = await self._rescore_temporal_choice(db, updated, reporter)
            if isinstance(scored, CoordinatorOutcome):
                return scored
            updated = scored
        return await self._prepare_confirmation(db, updated, reporter=reporter)

    @staticmethod
    def _retire_edited_confirmation(db: Session, task: AssistantTask) -> None:
        """Retire a superseded card and its waiting state before an edit failure commits.

        Dropping only the frozen command would leave a card whose action id and version
        still match, so admission would pass and the failure would surface inside the
        write. Clearing both makes the task restart from a fresh submission instead.
        """
        if not (task.authority_json or {}).get("frozen_activity_command"):
            return
        apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_frozen_activity_command=True,
                clear_waiting=True,
                action_actor="SYSTEM",
                action_name="retire_activity_edit",
                action_result={"reason": "edit_did_not_publish"},
            ),
        )

    async def _rescore_edited_draft(
        self, db: Session, task: AssistantTask, draft: TaskDraft, reporter: ProgressReporter
    ) -> CoordinatorOutcome | TaskDraft:
        """Score an edited draft in memory; the caller publishes the result with the card."""
        from typing import cast

        gate = cast("QualityGate", self._quality_gate)
        reporter.stage_start(stage("quality_gate"))
        started = monotonic()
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
        except (AssistantLLMError, TimeoutError, ValueError, TypeError) as exc:
            self._retire_edited_confirmation(db, task)
            raise_quality_gate_failure(db, task, exc)
        reporter.stage_done(stage("quality_gate"), ms=int((monotonic() - started) * 1000), score=gate_outcome.score)
        if not gate_outcome.passed:
            gap = TaskWaiting(
                type=AssistantWaitingType.FIELD,
                field=gate_outcome.gap_field or "content",
                question_id=f"q_gap_{task.public_id}_{task.version + 1}",
                prompt=gate_outcome.question or "请补充这次沟通的关键信息。",
                gate_stage="quality",
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    clear_frozen_activity_command=True,
                    waiting=gap,
                    action_actor="SYSTEM",
                    action_name="ask_quality_gap",
                    action_result={"passed": False, "score": gate_outcome.score},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=gap.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        draft.quality_score = DraftField(status="CANDIDATE", value=str(gate_outcome.score))
        draft.score_reason = gate_outcome.reason
        draft.score_detail = gate_outcome.detail or {}
        return draft

    async def _rescore_temporal_choice(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome | AssistantTask:
        from typing import cast

        gate = cast("QualityGate", self._quality_gate)
        draft = load_draft(task)
        reporter.stage_start(stage("quality_gate"))
        started = monotonic()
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
        except (AssistantLLMError, TimeoutError, ValueError, TypeError) as exc:
            raise_quality_gate_failure(db, task, exc)
        reporter.stage_done(stage("quality_gate"), ms=int((monotonic() - started) * 1000), score=gate_outcome.score)
        if not gate_outcome.passed:
            gap = TaskWaiting(
                type=AssistantWaitingType.FIELD,
                field=gate_outcome.gap_field or "content",
                question_id=f"q_gap_{task.public_id}_{task.version}",
                prompt=gate_outcome.question or "请补充这次沟通的关键信息。",
                gate_stage="quality",
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(waiting=gap, action_actor="SYSTEM", action_name="ask_quality_gap"),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=gap.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        draft.quality_score = DraftField(status="CANDIDATE", value=str(gate_outcome.score))
        draft.score_reason = gate_outcome.reason
        draft.score_detail = gate_outcome.detail or {}
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                action_actor="SYSTEM",
                action_name="quality_gate",
                action_result={"passed": True, "score": gate_outcome.score},
            ),
        )
        return result.task

    async def _answer_field(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        from app.services.assistant.intake_flow import _merge_text

        if reporter is None:
            reporter = NullProgressReporter()
        field_name = waiting.field or ""
        text = (user_input.text or "").strip()
        if not text:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message=waiting.prompt,
                    waiting=waiting,
                ),
                task,
            )
        if self._follow_up is not None and field_name == "customer" and (task.activity_kind or "") == "FOLLOW_UP":
            return await self._answer_follow_up_customer(db, task, text, reporter)

        draft = load_draft(task)
        if field_name == "next_follow_time" and "temporal_evidence" in draft.content_json:
            if not self._temporal_wait_matches(task, waiting):
                return await self._refresh_temporal_wait(db, task)
            target = waiting.temporal_target
            if target is None or target.mention_id is None:
                return await self._refresh_temporal_wait(db, task)
            return await self._apply_temporal_text(db, task, text, target.mention_id, reporter)
        slot: DraftField | None = getattr(draft, field_name, None)
        if slot is None or field_name == "quality_score":
            raise ValueError(f"waiting field {field_name!r} is not a user-editable draft slot")
        explicit_none = user_input.choice == "EXPLICITLY_NONE"
        if explicit_none and field_name != "next_action":
            raise InvalidTaskTransitionError("explicit absence is only supported for next action")

        value = _merge_text(slot.value or "", text) if field_name == "content" else None if explicit_none else text
        status = (
            "EXPLICITLY_NONE"
            if explicit_none
            else "CANDIDATE"
            if field_name == "content" and self._structurer is not None
            else "ACCEPTED"
        )
        setattr(draft, field_name, DraftField(status=status, value=value))
        append_source(db, task, draft, text)
        if field_name != "customer":
            kind = task.activity_kind or "FOLLOW_UP"
            canonical_field = {
                "content": "content",
                "next_action": "next_action",
                "next_follow_time": "next_follow_time_text",
            }.get(field_name)
            if canonical_field is not None and (field_name != "content" or self._structurer is None):
                draft.content_json[canonical_field] = value or ""
            if explicit_none:
                draft.content_json["next_action_absence_reason"] = text
                draft.content_json["action_items"] = []
                draft.content_json["next_follow_time_text"] = ""
                draft.next_follow_time = DraftField(status="MISSING")
                reconcile_action_evidence(draft, kind)
            draft.quality_score = DraftField(status="MISSING")
            draft.score_reason = None
            draft.score_detail = {}

        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                draft=draft,
                action_actor="USER",
                action_name="submit_field",
                action_input={"field": field_name, "choice": user_input.choice, "text": text[:2000]},
                action_result={"accepted": True},
            ),
        )
        updated = result.task
        if field_name != "customer" and self._structurer is not None and self._quality_gate is not None:
            updated, message, paused, failed = await intake_step(
                db,
                updated,
                text,
                self._structurer,
                gate=self._quality_gate,
                reporter=reporter,
                from_waiting=True,
                temporal_answer_id=None,
            )
            if failed or paused is not None:
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=updated.public_id,
                        status=updated.status,
                        message=message,
                        waiting=paused,
                        reply_category="cannot_handle" if failed else None,
                    ),
                    updated,
                )
        return await self._prepare_confirmation(db, updated, reporter=reporter)

    def _activity_edit_form(
        self, db: Session, task: AssistantTask, *,
        error: ActivityEditValidationError | None = None,
        submitted: dict[str, JsonValue] | None = None,
    ) -> CoordinatorOutcome:
        self._require_editable_activity(task)
        draft = load_draft(task)
        values = editable_activity_fields(draft)
        fields: list[dict[str, object]] = []
        contacts = values.get("participants")
        for key, label, limit in (
            ("communication_time", "沟通时间（日期或日期时间）", 64),
            ("internal_participants", "我方参会人（每行一位）", 2000),
            ("customer_participants", "客户参会人（每行一位）", 2000),
            ("summary", "摘要", 300),
            ("next_action", "下一步", 2000),
            ("next_follow_time", "下次跟进时间（日期或日期时间）", 64),
        ):
            # A rejected submission comes back exactly as typed, not as the frozen default.
            value = submitted[key] if submitted is not None and key in submitted else values.get(key)
            if (submitted is None or key not in submitted) and key.endswith("_participants") and isinstance(contacts, dict):
                names = contacts.get(key.removesuffix("_participants"))
                value = "\n".join(str(name) for name in names) if isinstance(names, list) else None
            failed = error is not None and (
                error.field == key or (error.field == "participants" and key.endswith("_participants"))
            )
            fields.append({
                "key": key, "label": label, "field_type": "textarea" if limit > 64 else "text",
                "min_length": 1 if key == "summary" else 0, "max_length": limit,
                "required": key == "summary", "default_value": value,
                "error_message": self._edit_error_text(error) if failed else None,
                "placeholder": "例如 2026-11-24 或 2026-11-24T15:00" if limit == 64 else None,
            })
        from app.services.customer_activity_kinds import get_activity_kind_meta

        fields.insert(1, {
            "key": "channel_kind", "label": "沟通方式", "field_type": "select",
            "default_value": submitted.get("channel_kind") if submitted and "channel_kind" in submitted
            else values.get("channel_kind"),
            "options": [{"value": kind, "label": get_activity_kind_meta(kind)["label"]}
                        for kind in editable_activity_channel_options(draft)],
            "error_message": self._edit_error_text(error) if error and error.field == "channel_kind" else None,
        })
        old = load_waiting(task)
        # The edit form counts its own revisions; the confirmation's revision is the task version.
        revision = (old.form_revision if old and old.type == "CONFIRMATION_EDIT" else None) or 0
        waiting = TaskWaiting(
            type="CONFIRMATION_EDIT", field="activity_write",
            question_id=f"q_edit_{task.public_id}_{revision + 1}",
            prompt="修改活动内容", form_revision=revision + 1, form_fields=fields,
            hint="请检查标记的字段；这次没有写入。" if error else "客户、评分和执行状态不能在这里修改。",
        )
        result = apply_task_update(db, task, TaskUpdate(
            waiting=waiting, preserve_version=True, action_actor="USER",
            action_name="reject_activity_edit" if error else "request_activity_edit",
            action_result={"field": error.field} if error else {},
        ))
        return self._waiting_outcome(result.task, waiting.prompt)

    def _correct_activity_edit_form(
        self, db: Session, task: AssistantTask, waiting: TaskWaiting, values: dict[str, JsonValue],
    ) -> CoordinatorOutcome:
        """Re-issue the open edit form with the corrected field as its new default.

        Nothing reaches the draft: the user still submits the form. Other defaults stay as
        issued, so earlier chat corrections survive; the client keeps fields the user typed.
        """

        from app.utils.time import business_now
        self._require_editable_activity(task)
        (field,) = values
        label = EDITABLE_ACTIVITY_FIELD_LABELS.get(field, "这项")
        try:
            corrected, _ = apply_activity_edits(load_draft(task), values, anchor=business_now())
        except ActivityEditValidationError as exc:
            return self._waiting_outcome(task, f"{label}没有修改：{exc.message}这次没有写入。")
        value = editable_activity_fields(corrected)[field]
        if field == "participants":
            contacts = value if isinstance(value, dict) else {}
            defaults: dict[str, object] = {}
            for group in ("internal", "customer"):
                names = contacts.get(group)
                defaults[f"{group}_participants"] = (
                    "\n".join(str(name) for name in names) if isinstance(names, list) else None
                )
        else:
            defaults = {field: value}
        fields = [
            {**item, "default_value": defaults[key], "error_message": None}
            if isinstance(key := item.get("key"), str) and key in defaults else item
            for item in waiting.form_fields or []
        ]
        revision = (waiting.form_revision or 0) + 1
        patched = TaskWaiting(
            type="CONFIRMATION_EDIT", field="activity_write",
            question_id=f"q_edit_{task.public_id}_{revision}",
            prompt=waiting.prompt, form_revision=revision, form_fields=fields,
            hint=f"已按你的话更新{label}；提交后才会写入。",
        )
        result = apply_task_update(db, task, TaskUpdate(
            waiting=patched, preserve_version=True, action_actor="USER",
            action_name="correct_activity_form", action_input={"fields": [field], "values": values},
        ))
        return self._waiting_outcome(result.task, f"已更新表单里的{label}，提交后才会写入。")

    @staticmethod
    def _edit_error_text(error: ActivityEditValidationError) -> str:
        """Name the field the way the form does; the internal key never reaches the user."""

        label = EDITABLE_ACTIVITY_FIELD_LABELS.get(error.field, "这项")
        return f"{label}：{error.message}"[:500]

    @staticmethod
    def _waiting_outcome(task: AssistantTask, message: str) -> CoordinatorOutcome:
        return CoordinatorOutcome(
            CoordinatorReply(task_public_id=task.public_id, status=task.status, message=message,
                             waiting=load_waiting(task)), task,
        )

    @staticmethod
    def _require_editable_activity(task: AssistantTask) -> None:
        command = load_authority(task).frozen_activity_command
        if (
            task.waiting_field != "activity_write" or command is None
            or command.get("execution_status") != "PENDING"
            or command.get("fingerprint") != command_fingerprint(command)
            or task.last_error_code == "UNKNOWN_COMMIT_RESULT"
        ):
            raise InvalidTaskTransitionError("activity is no longer editable")

    async def _answer_activity_edit(
        self, db: Session, task: AssistantTask, waiting: TaskWaiting, user_input: AssistantInput,
        *, reporter: ProgressReporter,
    ) -> CoordinatorOutcome:
        if user_input.kind == "correct_activity":
            return self._correct_activity_edit_form(db, task, waiting, user_input.values or {})
        if user_input.kind != "submit_form" or user_input.form_revision != waiting.form_revision:
            raise InvalidTaskTransitionError("activity edit is no longer current")
        if user_input.choice == "cancel":
            restored, frozen = restore_activity_confirmation(db, task)
            return self._waiting_outcome(restored, frozen.prompt)
        submitted = dict(user_input.values or {})
        values = dict(submitted)
        groups = {"internal_participants": "internal", "customer_participants": "customer"}
        if values.keys() & groups.keys():
            current = editable_activity_fields(load_draft(task))["participants"]
            contacts = dict(current) if isinstance(current, dict) else {}
            for key, group in groups.items():
                if key not in values:
                    continue
                raw = values.pop(key)
                if raw is not None and not isinstance(raw, str):
                    return self._activity_edit_form(db, task, submitted=submitted, error=ActivityEditValidationError(
                        "participants", "联系人必须为姓名列表。",
                    ))
                contacts[group] = [name.strip() for name in (raw or "").splitlines() if name.strip()]
            values["participants"] = contacts
        return await self._apply_activity_edit(
            db, task, values, reporter=reporter, submitted=submitted,
        )

    async def _apply_activity_edit(
        self, db: Session, task: AssistantTask, values: dict[str, JsonValue], *,
        reporter: ProgressReporter, correction: bool = False,
        submitted: dict[str, JsonValue] | None = None, quote: str | None = None,
        quotes: list[str] | None = None,
    ) -> CoordinatorOutcome:
        from app.services.assistant.activity_marks import changed_marks
        from app.utils.time import business_now
        self._require_editable_activity(task)

        before_draft = load_draft(task)
        previous: dict[str, str] = {}
        try:
            draft, changed = apply_activity_edits(before_draft, values, anchor=business_now())
            # What the card showed before this edit; only the fields that moved get a strikethrough old value.
            previous = changed_marks(before_draft, draft)
        except ActivityEditValidationError as exc:
            label = EDITABLE_ACTIVITY_FIELD_LABELS.get(exc.field, "这项")
            if correction:
                return self._waiting_outcome(task, f"{label}没有修改：{exc.message}这次没有写入。")
            return self._activity_edit_form(db, task, error=exc, submitted=submitted)
        if not changed:
            restored, frozen = restore_activity_confirmation(db, task, action_name="no_change_activity_edit")
            return self._waiting_outcome(restored, frozen.prompt)
        if self._quality_gate is None:
            raise InvalidTaskTransitionError("activity edit requires a quality gate")
        # One authorized edit is one authority advance: score the edited draft first, then
        # publish draft, score, context and the re-signed card in a single compare-and-swap.
        draft.quality_score = DraftField(status="MISSING")
        draft.score_reason = None
        scored = await self._rescore_edited_draft(db, task, draft, reporter)
        if isinstance(scored, CoordinatorOutcome):
            return scored
        cited = [item for item in (quotes or []) if item] or ([quote] if quote else [])
        return await self._prepare_confirmation(
            db,
            task,
            reporter=reporter,
            pending_draft=scored,
            edit_action="correct_activity_draft" if correction else "edit_activity_draft",
            # The audit trail keeps what the user said and what it replaced, as feedback corpus.
            edit_input={
                "fields": list(values),
                "values": values,
                **({"previous": previous} if previous else {}),
                **({"quote": cited[0]} if cited else {}),
                **({"quotes": cited} if len(cited) > 1 else {}),
            },
        )

    async def _answer_proposal_form(
        self, db: Session, task: AssistantTask, waiting: TaskWaiting, user_input: AssistantInput,
        *, reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        from app.services.assistant.proposals import settle_proposal, validate_proposal_form_submission

        if user_input.kind != "submit_form" or user_input.form_revision != waiting.form_revision:
            raise InvalidTaskTransitionError("proposal form is no longer current")
        accepted = user_input.choice != "cancel"
        if accepted and user_input.values is None:
            raise InvalidTaskTransitionError("proposal form requires values")
        proposal, invalid = validate_proposal_form_submission(db, task, waiting, values=user_input.values)
        if invalid is not None:
            return self._waiting_outcome(invalid, "请检查表单；这次没有创建商机。")
        updated, message, _ = await settle_proposal(
            db, task, accepted=accepted, executor=self._proposal_executor, form_proposal=proposal,
            reporter=reporter,
        )
        return self._waiting_outcome(updated, message)

    async def _answer_confirmation(
        self,
        db: Session,
        task: AssistantTask,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        if reporter is None:
            reporter = NullProgressReporter()
        choice = (user_input.choice or "").strip().lower()

        if (task.waiting_field or "").startswith("proposal:"):
            from app.services.assistant.opportunity_form import OpportunityFormError
            from app.services.assistant.proposals import (
                has_proposal_claim,
                open_opportunity_proposal_form,
                settle_proposal,
            )

            waiting = load_waiting(task)
            if (
                choice == "confirm"
                and task.waiting_field == "proposal:opportunity_create"
                and waiting is not None
                and not has_proposal_claim(db, task, waiting)
            ):
                try:
                    return self._waiting_outcome(open_opportunity_proposal_form(db, task, waiting), "请填写商机信息。")
                except OpportunityFormError as exc:
                    return self._waiting_outcome(task, str(exc))
            updated, message, _ = await settle_proposal(
                db, task, accepted=choice == "confirm", executor=self._proposal_executor,
                reporter=reporter,
            )
            return self._waiting_outcome(updated, message)
        if user_input.kind == "request_edit":
            return self._activity_edit_form(db, task)
        if user_input.kind == "correct_activity":
            return await self._apply_activity_edit(
                db, task, user_input.values or {}, reporter=reporter, correction=True,
                quote=user_input.correction_quote,
                quotes=user_input.correction_quotes,
            )
        if user_input.kind == "text" and user_input.text:
            from app.services.assistant.temporal_evidence import (
                is_temporal_supplement_candidate,
                temporal_supplement_target,
            )

            target_id = temporal_supplement_target(load_draft(task))
            if target_id is not None and is_temporal_supplement_candidate(user_input.text):
                return await self._apply_temporal_text(db, task, user_input.text.strip(), target_id, reporter)
            waiting = load_waiting(task)
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message=waiting.prompt if waiting else "请按当前提示继续。",
                    waiting=waiting,
                    reply_category="needs_info",
                ),
                task,
            )

        if self._writer is None:
            from app.services.assistant.turns import AssistantConfigurationError

            raise AssistantConfigurationError("confirmation submitted but no activity writer is configured")
        if user_input.kind in {"revise_activity_kind", "revise_confirmation_metadata"}:
            return self._revise_activity_kind(
                db, task, user_input.choice or "", metadata_only=user_input.kind == "revise_confirmation_metadata"
            )
        if choice == "confirm":
            command = load_authority(task).frozen_activity_command
            if isinstance(command, dict) and command.get("channel_status") == "required":
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=task.public_id,
                        status=task.status,
                        message="请先选择活动类型。",
                        waiting=load_waiting(task),
                        reply_category="needs_info",
                    ),
                    task,
                )
            import time as _time

            from app.services.assistant.events import stage as mk_stage

            reporter.stage_start(mk_stage("write"))
            _t0 = _time.monotonic()
            updated, message = await execute_confirmation(db, task, writer=self._writer)
            reporter.stage_done(mk_stage("write"), ms=int((_time.monotonic() - _t0) * 1000))
            # A permission change refused the write before anything was written: the card is retired, the
            # content stays, and the reply offers the way back to it (the server re-checks on confirm).
            refused = updated.waiting_type is None and updated.last_error_code == "PERMISSION_DENIED"
            return CoordinatorOutcome(
                reply=CoordinatorReply(
                    task_public_id=updated.public_id,
                    status=updated.status,
                    message=message,
                    card="write_refused" if refused else None,
                    reply_category="cannot_handle" if refused else None,
                ),
                task=updated,
                start_followup=any(item.get("kind") == "customer_activity" for item in updated.committed_json or []),
            )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                clear_frozen_activity_command=True,
                action_actor="USER",
                action_name="reject_confirmation",
                action_result={"reason": user_input.reason},
            ),
        )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=result.task.public_id,
                status=result.task.status,
                message="没有写入。需要时再说一次就行。",
                reply_category="cancelled",
            ),
            result.task,
        )

    def _reopen_confirmation(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        """「回到确认卡」: the same frozen content under a fresh card; nothing is re-organized here."""

        from app.services.assistant.confirmation import reopen_activity_confirmation

        updated, waiting = reopen_activity_confirmation(db, task)
        # The card is the reply: its prompt is the message, so no second line of prose repeats it.
        return self._waiting_outcome(updated, waiting.prompt)

    async def _answer_activity_kind(
        self,
        db: Session,
        task: AssistantTask,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        from app.services.assistant.activity_channel import (
            CANONICAL_KINDS,
            FOLLOW_UP_KINDS,
            apply_channel_resolution,
            selected_kind,
        )

        if reporter is None:
            reporter = NullProgressReporter()
        kind = user_input.choice or ""
        if kind not in CANONICAL_KINDS:
            # A card issued before the flat choice existed still offers the old
            # labels. Re-issue the question so the tab heals on the next render.
            draft = load_draft(task)
            source_text = "\n".join(record.text for record in draft.source_records)
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=kind_waiting(task, source_text=source_text),
                    action_actor="SYSTEM",
                    action_name="reissue_activity_kind",
                    action_result={"rejected_choice": user_input.choice},
                ),
            )
            db.commit()
            db.refresh(result.task)
            return CoordinatorOutcome(
                reply=CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message="请从卡片给出的活动类型中选择。",
                    waiting=load_waiting(result.task),
                    reply_category="needs_info",
                ),
                task=result.task,
            )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                activity_kind="FOLLOW_UP" if kind in FOLLOW_UP_KINDS else kind,
                action_actor="USER",
                action_name="select_activity_kind",
                action_input={"kind": kind},
                action_result={"accepted": True, "choice": kind},
            ),
        )
        # The concrete kind is final: freeze it before any structuring so the
        # follow-up path never re-classifies and no second type card appears.
        updated = apply_task_update(
            db,
            result.task,
            TaskUpdate(
                draft=apply_channel_resolution(load_draft(result.task), selected_kind(kind)),
                action_actor="SYSTEM",
                action_name="remember_activity_kind",
                action_result={"kind": kind, "source": "user"},
            ),
        ).task
        db.commit()
        db.refresh(updated)
        # Continue structuring from the original goal text instead of letting
        # the chooser end an unstructured task.
        structured = await self._structure_goal(db, updated, reporter)
        if isinstance(structured, CoordinatorOutcome):
            return structured
        return await self._prepare_confirmation(db, structured, reporter=reporter)

    async def _structure_goal(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> AssistantTask | CoordinatorOutcome:
        """Organize the already-accepted goal text under the task's chosen kind."""

        if self._follow_up is not None and task.activity_kind not in {"ONLINE_MEETING", "OFFLINE_MEETING"}:
            return await self._begin_follow_up(db, task, task.goal, reporter, accept_source=False)
        if self._structurer is None:
            return task
        task, message, paused_waiting, failed = await intake_step(
            db, task, task.goal, self._structurer, gate=self._quality_gate, reporter=reporter, accept_source=False
        )
        if failed or paused_waiting is not None:
            return CoordinatorOutcome(
                reply=CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message=message,
                    waiting=paused_waiting,
                    reply_category="cannot_handle" if failed else None,
                ),
                task=task,
            )
        return task

    async def _offer_profile_or_none(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome | None:
        """D29: the profile list comes before the open follow-up and opportunity proposals."""

        from app.services.assistant.profile_proposals import PROMPT, offer_profile_proposals

        listed = await offer_profile_proposals(db, task, reporter)
        if listed is None:
            return None
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=listed.public_id, status=listed.status, message=PROMPT,
                waiting=load_waiting(listed), card="profile_proposals",
            ),
            listed,
        )

    async def _answer_profile(
        self, db: Session, task: AssistantTask, user_input: AssistantInput, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        from app.services.assistant.profile_proposals import answer_profile_proposals

        if user_input.kind != "submit_field" or not user_input.choice:
            raise InvalidTaskTransitionError("profile proposals take one issued choice")
        updated, message, finished = answer_profile_proposals(db, task, user_input.choice)
        if not finished:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=updated.public_id,
                    status=updated.status,
                    message=message,
                    waiting=load_waiting(updated),
                    card="profile_proposals",
                    reply_category="needs_info",
                ),
                updated,
            )
        following = await self._advance(db, updated, reporter)
        reply = following.reply.model_copy(
            update={
                "message": f"{message}。{following.reply.message}"[:2000],
                "reply_category": following.reply.reply_category or "needs_info",
            }
        )
        return replace(following, reply=reply)

    async def _open_follow_up_or_none(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome | None:
        from app.services.assistant.open_follow_up_disposition import advance_open_follow_up

        outcome = await advance_open_follow_up(db, task, reporter=reporter)
        if outcome is None:
            return None
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=outcome.task.public_id,
                status=outcome.task.status,
                message=outcome.message,
                waiting=load_waiting(outcome.task),
                card="follow_up_disposition",
            ),
            outcome.task,
            start_followup=outcome.start_followup,
        )

    async def _answer_open_follow_up(
        self,
        db: Session,
        task: AssistantTask,
        user_input: AssistantInput,
    ) -> CoordinatorOutcome:
        from app.services.assistant.open_follow_up_disposition import (
            refresh_open_follow_up_waiting,
            settle_open_follow_up,
        )

        if user_input.choices is None:
            outcome = refresh_open_follow_up_waiting(db, task)
        else:
            outcome = await settle_open_follow_up(
                db, task, choices=user_input.choices, suppress_week=user_input.suppress_week,
            )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=outcome.task.public_id,
                status=outcome.task.status,
                message=outcome.message,
                waiting=load_waiting(outcome.task),
                card="follow_up_disposition",
            ),
            outcome.task,
            start_followup=outcome.start_followup,
        )

    async def _advance(self, db: Session, task: AssistantTask, reporter: ProgressReporter) -> CoordinatorOutcome:
        """No waiting: server-gated proposal flow, then chooser nomination."""

        draft = load_draft(task)
        if (
            draft.content.status == "ACCEPTED"
            and any(str(item.get("kind", "")) == "customer_activity" for item in task.committed_json or [])
            and task.status == AssistantTaskStatus.ACTIVE
        ):
            listed = await self._offer_profile_or_none(db, task, reporter)
            if listed is not None:
                return listed
            handled = await self._open_follow_up_or_none(db, task, reporter)
            if handled is not None:
                return handled
            from app.services.assistant.proposals import offer_next_proposal

            proposed_task, message, offered = await offer_next_proposal(db, task, reporter=reporter)
            if offered or proposed_task.status == AssistantTaskStatus.COMPLETED:
                return CoordinatorOutcome(
                    reply=CoordinatorReply(
                        task_public_id=proposed_task.public_id,
                        status=proposed_task.status,
                        message=message,
                        waiting=load_waiting(proposed_task),
                    ),
                    task=proposed_task,
                )
        if task.budget_steps >= task.budget_max_steps:
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    error_code="CHOOSER_BUDGET_EXHAUSTED",
                    action_actor="SYSTEM",
                    action_name="budget_exhausted",
                    action_result={"steps": task.budget_steps},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message="自动处理次数已用完，请人工处理；本次没有写入新活动。",
                    reply_category="cannot_handle",
                ),
                result.task,
            )
        reserved = apply_task_update(
            db,
            task,
            TaskUpdate(
                action_actor="SYSTEM",
                action_name="chooser_nomination",
                action_result={"reserved": True},
            ),
        )
        task = reserved.task
        try:
            decision = await self._next_action_chooser.choose(task)
        except (AssistantLLMError, TimeoutError, ValueError, TypeError, ValidationError) as exc:
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    error_code="CHOOSER_UNAVAILABLE",
                    action_actor="SYSTEM",
                    action_name="chooser_failed",
                    action_result={"error_type": type(exc).__name__},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message="自动处理暂不可用，请稍后重试；本次没有写入新活动。",
                    reply_category="cannot_handle",
                ),
                result.task,
            )
        if decision.action == "end" and not any(
            receipt.get("kind") == "customer_activity" for receipt in (task.committed_json or [])
        ):
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    error_code="END_NOT_ALLOWED",
                    action_actor="SYSTEM",
                    action_name="reject_premature_end",
                    action_result={"reason": "no_committed_activity"},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message="尚未写入客户活动，无法结束；请补充所需内容。",
                    reply_category="cannot_handle",
                ),
                result.task,
            )
        if decision.action == "end":
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    status=AssistantTaskStatus.COMPLETED,
                    action_actor="MODEL",
                    action_name="end",
                    action_result={"reason": decision.parameters.get("reason", "goal_reached")},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message="本次记录已处理完成。",
                ),
                result.task,
            )
        if decision.action == "ask_field":
            field = decision.parameters.get("field")
            prompt = decision.parameters.get("prompt")
            allowed = {"customer", "content", "next_action", "next_follow_time"}
            if (
                field in allowed
                and isinstance(prompt, str)
                and prompt.strip()
                and getattr(draft, field).status not in {"ACCEPTED", "EXPLICITLY_NONE"}
            ):
                return self._ask_field(db, task, decision.parameters)
        # Unknown nominations fail closed: recorded, task stays queryable.
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                error_code="UNKNOWN_ACTION_NOMINATED",
                action_actor="MODEL",
                action_name=decision.action,
                action_result={"accepted": False, "reason": "unknown action for current state"},
            ),
        )
        return CoordinatorOutcome(
            reply=CoordinatorReply(
                task_public_id=result.task.public_id,
                status=result.task.status,
                message="我暂时不确定下一步该怎么处理，请稍后再试。",
                reply_category="cannot_handle",
            ),
            task=result.task,
        )

    async def _classify_channel(
        self,
        db: Session,
        task: AssistantTask,
        user_text: str,
        reporter: ProgressReporter,
        *,
        accept_source: bool,
    ) -> CoordinatorOutcome | AssistantTask:
        import time

        from app.services.assistant.activity_channel import apply_channel_resolution, resolve_channel
        from app.services.assistant.events import stage as mk_stage
        from app.services.assistant.noise import record_noise

        draft = load_draft(task)
        if accept_source and append_source(db, task, draft, user_text):
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    action_actor="USER",
                    action_name="accept_source",
                    action_result={"segment_id": draft.source_records[-1].segment_id},
                ),
            ).task
            db.commit()
            db.refresh(task)
            draft = load_draft(task)
        if _budget_exhausted():
            fail_model_stage(db, task, TimeoutError(), stage="classify", draft=draft)
        reporter.stage_start(mk_stage("classify"))
        started = time.monotonic()
        try:
            # The opening of a long transcript decides its channel; noise is still recorded on the full text.
            decision = await self._structurer.classify(
                db, team_id=task.team_id, user_text=user_text[:SINGLE_CALL_LIMIT]
            )
        except (AssistantLLMError, TimeoutError, ValueError, TypeError, ValidationError) as exc:
            fail_model_stage(db, task, exc, stage="classify", draft=draft)
        reporter.stage_done(mk_stage("classify"), ms=int((time.monotonic() - started) * 1000))
        draft = load_draft(task)
        channel_text = record_noise(draft, user_text, decision)
        resolution = resolve_channel(channel_text, decision, model_failed=False)
        if resolution.status == "family_unclear":
            if accept_source:
                append_source(db, task, draft, user_text)
            waiting = kind_waiting(task, source_text=channel_text)
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=draft,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="ask_activity_kind",
                    action_result={"reason": resolution.reason},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=waiting.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        allowed_families = {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}
        family = resolution.family if resolution.family in allowed_families else "FOLLOW_UP"
        draft = apply_channel_resolution(draft, resolution)
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                activity_kind=family,
                action_actor="SYSTEM",
                action_name="set_activity_kind",
                action_result={
                    "kind": resolution.kind,
                    "family": family,
                    "source": resolution.source or "unresolved",
                    "status": resolution.status,
                },
            ),
        )
        return result.task

    def _revise_activity_kind(
        self, db: Session, task: AssistantTask, kind: str, *, metadata_only: bool
    ) -> CoordinatorOutcome:
        from app.services.assistant.confirmation import revise_frozen_activity_kind

        try:
            updated, waiting = revise_frozen_activity_kind(db, task, kind, metadata_only=metadata_only)
        except ValueError:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message="这个活动类型不在可修改范围内。",
                    waiting=load_waiting(task),
                    reply_category="cannot_handle",
                ),
                task,
            )
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=updated.public_id,
                status=updated.status,
                message=waiting.prompt,
                waiting=waiting,
            ),
            updated,
        )

    async def _begin_follow_up(
        self,
        db: Session,
        task: AssistantTask,
        user_text: str,
        reporter: ProgressReporter,
        *,
        accept_source: bool,
    ) -> CoordinatorOutcome | AssistantTask:
        """Classify, bind the customer, then structure. Meetings stay on the old intake path."""

        if self._structurer is None or self._follow_up is None:
            raise RuntimeError("follow-up context requires a structurer")
        async def _discard_task(bg: asyncio.Task[tuple[str, int]] | None) -> None:
            if bg is None:
                return
            if not bg.done():
                bg.cancel()
            try:
                await bg
            except (asyncio.CancelledError, Exception):
                return

        kind = task.activity_kind
        needs_channel = kind is None or (kind == "FOLLOW_UP" and load_draft(task).channel_status is None)
        needs_locate = not load_authority(task).customer_public_id
        locate_task: asyncio.Task[tuple[str, int]] | None = None
        if needs_channel:
            if accept_source and kind is None:
                draft = load_draft(task)
                if append_source(db, task, draft, user_text):
                    task = apply_task_update(
                        db,
                        task,
                        TaskUpdate(
                            draft=draft,
                            action_actor="USER",
                            action_name="accept_source",
                            action_result={"segment_id": draft.source_records[-1].segment_id},
                        ),
                    ).task
                    db.commit()
                    db.refresh(task)
            if needs_locate and not _budget_exhausted():
                follow_up = self._follow_up

                async def _run_locate() -> tuple[str, int]:
                    locate_started = monotonic()
                    found = await follow_up.locate_customer(db, team_id=task.team_id, user_text=user_text)
                    return found, int((monotonic() - locate_started) * 1000)

                locate_task = asyncio.create_task(_run_locate())
            try:
                classified = await self._classify_channel(
                    db, task, user_text, reporter, accept_source=False
                )
            except BaseException:
                await _discard_task(locate_task)
                raise
            if isinstance(classified, CoordinatorOutcome):
                await _discard_task(locate_task)
                return classified
            task = classified
            kind = task.activity_kind
        if kind != "FOLLOW_UP":
            await _discard_task(locate_task)
            updated, message, paused, failed = await intake_step(
                db,
                task,
                user_text,
                self._structurer,
                gate=self._quality_gate,
                reporter=reporter,
                accept_source=accept_source,
            )
            if failed or paused is not None:
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=updated.public_id,
                        status=updated.status,
                        message=message,
                        waiting=paused,
                        reply_category="cannot_handle" if failed else None,
                    ),
                    updated,
                )
            return updated
        if not load_authority(task).customer_public_id:
            reporter.stage_start(stage("locate"))
            started = monotonic()
            try:
                if locate_task is not None:
                    customer_name, locate_ms = await locate_task
                else:
                    customer_name = await self._follow_up.locate_customer(db, team_id=task.team_id, user_text=user_text)
                    locate_ms = int((monotonic() - started) * 1000)
            except AssistantLLMError:
                reporter.stage_failed(stage("locate"))
                result = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        error_code="CUSTOMER_LOCATOR_UNAVAILABLE",
                        action_actor="SYSTEM",
                        action_name="locate_customer",
                        action_result={"accepted": False, "retryable": True},
                    ),
                )
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=result.task.public_id,
                        status=result.task.status,
                        message="客户暂时没有识别出来，请稍后重试。",
                        reply_category="cannot_handle",
                    ),
                    result.task,
                )
            reporter.stage_done(stage("locate"), ms=locate_ms)
            if not str(customer_name or "").strip():
                draft = load_draft(task)
                if accept_source:
                    append_source(db, task, draft, user_text)
                    apply_task_update(
                        db,
                        task,
                        TaskUpdate(draft=draft, action_actor="USER", action_name="accept_source"),
                    )
                return self._ask_customer(db, task)
            resolution = resolve_customer_candidates_for_assistant(
                db, team_id=task.team_id, user_id=task.user_id, customer_name=str(customer_name)
            )
            if resolution.status == "AMBIGUOUS":
                draft = load_draft(task)
                if accept_source:
                    append_source(db, task, draft, user_text)
                waiting = TaskWaiting(
                    type=AssistantWaitingType.OBJECT_SELECTION,
                    field="customer",
                    question_id=f"q_cust_{task.public_id}_{task.version}",
                    prompt="请选择这次沟通对应的客户。",
                    candidates=resolution.candidates,
                )
                result = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        draft=draft,
                        waiting=waiting,
                        action_actor="SYSTEM",
                        action_name="choose_customer",
                        action_result={"candidate_count": len(resolution.candidates)},
                    ),
                )
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=result.task.public_id,
                        status=result.task.status,
                        message=waiting.prompt,
                        waiting=load_waiting(result.task),
                    ),
                    result.task,
                )
            if resolution.status == "RESOLVED" and resolution.customer is not None:
                draft = load_draft(task)
                draft.customer = DraftField(status="ACCEPTED", value=resolution.customer.account_name)
                if accept_source:
                    append_source(db, task, draft, user_text)
                result = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        draft=draft,
                        authority=TaskAuthority(customer_public_id=resolution.customer.public_id),
                        action_actor="SYSTEM",
                        action_name="bind_customer",
                        action_result={"customer_public_id": resolution.customer.public_id},
                    ),
                )
                task = result.task
            elif resolution.status == "DEPENDENCY_FAILURE":
                raise RuntimeError("customer resolution unavailable")
            elif resolution.status == "PERMISSION_DENIED":
                return self._customer_permission_denied(db, task)
            else:
                draft = load_draft(task)
                if accept_source:
                    append_source(db, task, draft, user_text)
                    apply_task_update(
                        db, task, TaskUpdate(draft=draft, action_actor="USER", action_name="accept_source")
                    )
                return self._ask_customer(db, task, code="NOT_FOUND")
        else:
            await _discard_task(locate_task)
        segments = load_draft(task).source_segments
        fresh = accept_source and bool(user_text.strip()) and user_text.strip() not in segments
        # intake_step organizes every source record; the text passed is only the
        # latest input, which owns the evidence this pass must bind.
        intake_text = user_text if fresh or user_text.strip() in segments or not segments else segments[-1]
        updated, message, paused, failed = await intake_step(
            db,
            task,
            intake_text,
            self._structurer,
            gate=self._quality_gate,
            reporter=reporter,
            accept_source=fresh,
        )
        if failed or paused is not None:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=updated.public_id,
                    status=updated.status,
                    message=message,
                    waiting=paused,
                    reply_category="cannot_handle" if failed else None,
                ),
                updated,
            )
        return updated

    async def _continue_after_customer(
        self, db: Session, task: AssistantTask, *, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        draft = load_draft(task)
        needs_structure = (
            self._follow_up is not None
            and (task.activity_kind or "") == "FOLLOW_UP"
            and self._structurer is not None
            and draft.quality_score.status != "CANDIDATE"
        )
        if needs_structure:
            text = draft.source_segments[-1] if draft.source_segments else task.goal
            updated, message, paused, failed = await intake_step(
                db,
                task,
                text,
                self._structurer,
                gate=self._quality_gate,
                reporter=reporter,
                accept_source=False,
            )
            if failed or paused is not None:
                return CoordinatorOutcome(
                    CoordinatorReply(
                        task_public_id=updated.public_id,
                        status=updated.status,
                        message=message,
                        waiting=paused,
                        reply_category="cannot_handle" if failed else None,
                    ),
                    updated,
                )
            task = updated
        return await self._prepare_confirmation(db, task, reporter=reporter)

    async def _answer_follow_up_customer(
        self, db: Session, task: AssistantTask, customer_name: str, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        resolution = resolve_customer_candidates_for_assistant(
            db, team_id=task.team_id, user_id=task.user_id, customer_name=customer_name
        )
        if resolution.status == "AMBIGUOUS":
            waiting = TaskWaiting(
                type=AssistantWaitingType.OBJECT_SELECTION,
                field="customer",
                question_id=f"q_cust_{task.public_id}_{task.version}",
                prompt="请选择这次沟通对应的客户。",
                candidates=resolution.candidates,
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    clear_waiting=True,
                    clear_follow_up_opportunity=True,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="choose_customer",
                    action_result={"candidate_count": len(resolution.candidates)},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=waiting.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        if resolution.status != "RESOLVED" or resolution.customer is None:
            if resolution.status == "DEPENDENCY_FAILURE":
                raise RuntimeError("customer resolution unavailable")
            if resolution.status == "PERMISSION_DENIED":
                return self._customer_permission_denied(db, task)
            return self._ask_customer(db, task, code="NOT_FOUND")
        draft = load_draft(task)
        draft.customer = DraftField(status="ACCEPTED", value=resolution.customer.account_name)
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                clear_follow_up_opportunity=True,
                draft=draft,
                authority=TaskAuthority(customer_public_id=resolution.customer.public_id),
                action_actor="USER",
                action_name="submit_customer",
                action_result={"customer_public_id": resolution.customer.public_id},
            ),
        )
        return await self._continue_after_customer(db, result.task, reporter=reporter)

    async def _answer_opportunity_selection(
        self, db: Session, task: AssistantTask, waiting: TaskWaiting, user_input: AssistantInput
    ) -> CoordinatorOutcome:
        from app.services.assistant.follow_up_context import load_visible_opportunity

        choice = user_input.choice or ""
        if choice not in {item.get("id") for item in waiting.candidates}:
            raise InvalidTaskTransitionError("opportunity choice is not in the signed waiting card")
        customer_id = load_authority(task).customer_public_id
        if not customer_id:
            raise InvalidTaskTransitionError("opportunity choice requires a bound customer")
        from app.crud.permission import permission_crud
        from app.services.customer_activity_access_policy import customer_activity_access_policy

        codes = {item.code for item in permission_crud.get_user_permissions(db, task.user_id, task.team_id)}
        customer = customer_activity_access_policy.resolve_customer(
            db,
            customer_identifier=customer_id,
            team_id=task.team_id,
            user_id=task.user_id,
            permission_codes=codes,
        )
        row = load_visible_opportunity(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer_id=int(customer.id),
            public_id=choice,
            permission_codes=codes,
        )
        if row is None:
            raise InvalidTaskTransitionError("opportunity choice is no longer visible")
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                authority=TaskAuthority(
                    customer_public_id=customer.public_id,
                    opportunity_public_id=row.public_id,
                    opportunity_stage_name=row.current_stage_name or "",
                ),
                action_actor="USER",
                action_name="select_opportunity",
                action_result={"opportunity_public_id": row.public_id},
            ),
        )
        return await self._prepare_confirmation(db, result.task)

    async def _attach_follow_up_context(
        self,
        db: Session,
        task: AssistantTask,
        customer: object,
        reporter: ProgressReporter,
        *,
        pending_draft: TaskDraft | None = None,
    ) -> CoordinatorOutcome | tuple[dict[str, object], dict[str, object] | None, bool]:
        """Read context only. The caller publishes authority together with the frozen card."""
        from app.services.assistant.follow_up_context import OPPORTUNITY_PROMPT

        if self._follow_up is None:
            raise RuntimeError("follow-up context is not configured")
        authority = load_authority(task)
        draft = load_draft(task)
        user_text = "\n".join(draft.source_segments)
        reporter.stage_start(stage("context"))
        started = monotonic()
        pack = self._follow_up.read_evidence(db, team_id=task.team_id, user_id=task.user_id, customer=customer)
        if all(status != "failed" for status in (
            pack.activities_status, pack.tasks_status, pack.opportunities_status, pack.commitments_status,
        )):
            reporter.stage_done(stage("context"), ms=int((monotonic() - started) * 1000))
        else:
            reporter.stage_failed(stage("context"))
        choice = await self._follow_up.choose_opportunity(
            db,
            team_id=task.team_id,
            user_id=task.user_id,
            customer=customer,
            user_text=user_text,
            pack=pack,
            bound_public_id=authority.opportunity_public_id,
            bound_stage=authority.opportunity_stage_name,
        )
        if choice.kind == "ask":
            waiting = TaskWaiting(
                type=AssistantWaitingType.OBJECT_SELECTION,
                field="opportunity",
                question_id=f"q_opp_{task.public_id}_{task.version}",
                prompt=OPPORTUNITY_PROMPT,
                candidates=[dict(item) for item in choice.candidates],
            )
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    draft=pending_draft,
                    clear_follow_up_opportunity=True,
                    # An edit in flight replaces the old card; dropping it here lets the
                    # answered clarification re-freeze the edited draft instead of stranding it.
                    clear_frozen_activity_command=pending_draft is not None,
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="choose_opportunity",
                    action_result={"candidate_count": len(choice.candidates)},
                ),
            )
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=result.task.public_id,
                    status=result.task.status,
                    message=waiting.prompt,
                    waiting=load_waiting(result.task),
                ),
                result.task,
            )
        cleared = not (choice.kind == "bound" and choice.public_id)
        context_authority: dict[str, object] | None = None
        if cleared:
            if pending_draft is None:
                # Non-edit confirmation keeps its original audit transition.
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        clear_follow_up_opportunity=True,
                        action_actor="SYSTEM",
                        action_name="clear_opportunity",
                        action_result={"reason": choice.kind},
                    ),
                ).task
        elif pending_draft is None:
            task = apply_task_update(
                db,
                task,
                TaskUpdate(
                    authority=TaskAuthority(
                        customer_public_id=customer.public_id,
                        opportunity_public_id=choice.public_id,
                        opportunity_stage_name=choice.stage or "",
                    ),
                    action_actor="SYSTEM",
                    action_name="bind_opportunity",
                    action_result={"opportunity_public_id": choice.public_id},
                ),
            ).task
        if not cleared:
            context_authority = {
                "opportunity_public_id": choice.public_id,
                "opportunity_stage_name": choice.stage or "",
            }
        judged = pending_draft if pending_draft is not None else draft
        card = await self._follow_up.judge(
            db, team_id=task.team_id, pack=pack, choice=choice,
            source_records=judged.source_records, content_json=judged.content_json,
            reporter=reporter,
        )
        return context_authority or {}, card.as_command(), cleared

    def _ask_field(self, db: Session, task: AssistantTask, parameters: dict[str, object]) -> CoordinatorOutcome:
        field_name = str(parameters.get("field", ""))
        if field_name not in {"customer", "content", "next_action", "next_follow_time"}:
            raise ValueError(f"cannot ask for unknown field {field_name!r}")
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                error_code="BUSINESS_GAP",
                action_actor="SYSTEM",
                action_name="business_gap",
                action_result={"field": field_name},
            ),
        )
        task = result.task
        waiting = TaskWaiting(
            type=AssistantWaitingType.FIELD,
            field=field_name,
            question_id=f"q_{task.public_id}_{task.version + 1}",
            prompt=str(parameters.get("prompt", f"请补充{field_name}")),
        )
        result = apply_task_update(
            db,
            task,
            TaskUpdate(
                waiting=waiting,
                action_actor="MODEL",
                action_name="ask_field",
                action_input={"field": field_name},
                action_result={"paused": True, "prompt": waiting.prompt},
            ),
        )
        return CoordinatorOutcome(
            reply=CoordinatorReply(
                task_public_id=result.task.public_id,
                status=result.task.status,
                message=waiting.prompt,
                waiting=waiting,
            ),
            task=result.task,
        )
