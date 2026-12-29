"""Button-driven CommitEngine coordinator: frozen writes, card choices, and post-commit CRM proposals.

Natural-language intake, gap-filling, and pre-confirmation edits all run inside the 3.5 single Agent loop
(`loop/runner.py` + `loop/draft_tools.py` + `activity_draft.py`). This module handles ONLY explicit button
actions (confirm, cancel, submit_form, card selections, reopen_confirmation) and post-commit proposal chains.
"""
# ruff: noqa: RUF001

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, replace
from time import monotonic
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.models.assistant import AssistantTask, AssistantTaskStatus, AssistantWaitingType
from app.services.assistant.activity_draft import (
    ActivityDraftStepResult,
    gate_temporal_evidence,
    prepare_activity_confirmation,
    run_activity_intake_pipeline,
)
from app.services.assistant.confirmation import (
    execute_confirmation,
    restore_activity_confirmation,
    revise_frozen_activity_kind,
    revise_frozen_deal_journey,
)
from app.services.assistant.contracts import TaskAuthority, TaskWaiting
from app.services.assistant.events import NullProgressReporter, ProgressReporter, stage
from app.services.assistant.failure_contract import ACTIVITY_COMMIT_UNKNOWN_MESSAGE
from app.services.assistant.intake_flow import intake_step, kind_waiting, raise_quality_gate_failure
from app.services.assistant.llm import AssistantLLMError
from app.services.assistant.readiness import quality_gap
from app.services.assistant.reply_cards import ReplyCategory  # noqa: TC001
from app.services.assistant.task_operations import activity_commit_is_unknown
from app.services.assistant.task_state import (
    InvalidTaskTransitionError,
    TaskUpdate,
    apply_task_update,
    load_authority,
    load_draft,
    load_waiting,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.assistant.confirmation import ActivityWriter
    from app.services.assistant.intake import KindStructurer
    from app.services.assistant.next_step import NextStepPlanner
    from app.services.assistant.proposals import ProposalExecutor

logger = logging.getLogger(__name__)


class AssistantInput(BaseModel):
    """One channel-normalized button or protocol submission."""

    model_config = ConfigDict(extra="forbid")

    kind: str = Field(min_length=1, max_length=32, description="submit_field | submit_form | confirm | cancel")
    text: str | None = Field(default=None, max_length=100_000, description="optional payload")
    choice: str | None = Field(default=None, max_length=64, description="enum choice payload (kind, confirm)")
    values: dict[str, JsonValue] | None = None
    form_revision: int | None = None
    choices: list[str] | None = None
    suppress_week: bool = False
    reason: str | None = None


class CoordinatorReply(BaseModel):
    """What the coordinator produced for one submission."""

    model_config = ConfigDict(extra="forbid")

    task_public_id: str
    status: str
    message: str = Field(min_length=1, max_length=2000)
    waiting: TaskWaiting | None = None
    card: str | None = None
    reply_category: ReplyCategory | None = None


@dataclass
class CoordinatorOutcome:
    reply: CoordinatorReply
    task: AssistantTask
    start_followup: bool = False


class AssistantCoordinator:
    """Button/CommitEngine state router for confirmed writes, card selections, and post-commit proposals."""

    def __init__(
        self,
        *,
        structurer: KindStructurer | None = None,
        writer: ActivityWriter | None = None,
        proposal_executor: ProposalExecutor | None = None,
        quality_gate: object | None = None,
        follow_up: object | None = None,
        planner: NextStepPlanner | None = None,
    ) -> None:
        self._structurer = structurer
        self._writer = writer
        self._proposal_executor = proposal_executor
        self._quality_gate = quality_gate
        self._follow_up = follow_up
        self._planner = planner

    @staticmethod
    def _from_draft_step(step: ActivityDraftStepResult) -> CoordinatorOutcome:
        return CoordinatorOutcome(
            reply=CoordinatorReply(
                task_public_id=step.task.public_id,
                status=step.task.status,
                message=step.message,
                waiting=step.waiting,
                reply_category=step.reply_category,
            ),
            task=step.task,
        )

    @staticmethod
    def _waiting_outcome(task: AssistantTask, message: str) -> CoordinatorOutcome:
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=task.public_id,
                status=task.status,
                message=message,
                waiting=load_waiting(task),
            ),
            task,
        )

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

        if user_input.kind == "cancel":
            return self._cancel(db, task)
        if task.task_kind != "customer_activity":
            from app.services.assistant.entity_tasks import handle_entity_task

            return await handle_entity_task(db, task, user_input, reporter=reporter)

        waiting = load_waiting(task)
        if user_input.kind == "continue_proposals":
            if waiting is not None or not any(
                item.get("kind") == "customer_activity" for item in task.committed_json or []
            ):
                raise InvalidTaskTransitionError("proposal continuation requires a committed activity")
            return await self._continue_proposals(db, task, reporter)

        if waiting is not None:
            return await self._answer_waiting(db, task, waiting, user_input, reporter=reporter)

        if user_input.kind == "reopen_confirmation":
            return self._reopen_confirmation(db, task)

        if (
            not user_input.text
            and task.activity_kind is not None
            and load_draft(task).content.status == "MISSING"
            and self._structurer is not None
        ):
            step = await run_activity_intake_pipeline(
                db,
                task,
                user_text=task.goal,
                structurer=self._structurer,
                quality_gate=self._quality_gate,  # type: ignore[arg-type]
                follow_up=self._follow_up,
                reporter=reporter,
                accept_source=False,
            )
            return self._from_draft_step(step)

        raise InvalidTaskTransitionError("活动草稿创建与补充已统一至单循环草稿工具，当前任务无待处理卡片")
    def _cancel(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        from app.services.assistant.proposals import has_unresolved_proposal_claim
        from app.services.assistant.turns import AssistantStateConflict, has_frozen_disposition_settlement

        if has_unresolved_proposal_claim(db, task):
            raise AssistantStateConflict(
                "商机提交结果待核对，暂不能取消。"
                if task.task_kind == "customer_activity"
                else "上次保存结果待核对，暂不能取消。"
            )
        if has_frozen_disposition_settlement(task):
            raise AssistantStateConflict("历史任务结果待核对，暂不能取消。")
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
        logger.info("assistant_task_cancelled source=explicit_user_cancel task=%s", result.task.public_id)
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
        if waiting.type == AssistantWaitingType.CONFIRMATION_EDIT:
            task = restore_activity_confirmation(db, task, action_name="retire_activity_edit_form")[0]
        if waiting.type in {AssistantWaitingType.CONFIRMATION, AssistantWaitingType.CONFIRMATION_EDIT}:
            return await self._answer_confirmation(db, task, user_input, reporter=reporter)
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
        if waiting.type == AssistantWaitingType.FIELD and waiting.field == "next_action":
            return await self._answer_legacy_next_action(db, task, waiting, user_input, reporter=reporter)
        raise InvalidTaskTransitionError("请直接发送文字补充信息，或点击当前卡片按钮。")

    async def _prepare_confirmation(
        self,
        db: Session,
        task: AssistantTask,
        *,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        step = await prepare_activity_confirmation(
            db,
            task,
            follow_up=self._follow_up,
            reporter=reporter,
        )
        return self._from_draft_step(step)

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
            assert self._structurer is not None
            text = draft.source_segments[-1] if draft.source_segments else task.goal
            updated, message, paused, failed = await intake_step(
                db,
                task,
                text,
                self._structurer,
                gate=self._quality_gate,  # type: ignore[arg-type]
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

    async def _answer_opportunity_selection(
        self, db: Session, task: AssistantTask, waiting: TaskWaiting, user_input: AssistantInput
    ) -> CoordinatorOutcome:
        from app.crud.permission import permission_crud
        from app.services.assistant.follow_up_context import load_visible_opportunity
        from app.services.customer_activity_access_policy import customer_activity_access_policy

        choice = user_input.choice or ""
        if choice not in {item.get("id") for item in waiting.candidates}:
            raise InvalidTaskTransitionError("opportunity choice is not in the signed waiting card")
        customer_id = load_authority(task).customer_public_id
        if not customer_id:
            raise InvalidTaskTransitionError("opportunity choice requires a bound customer")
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
            temporal_waiting,
        )

        if reporter is None:
            reporter = NullProgressReporter()
        choice = (user_input.choice or "").strip()
        offered = {str(item.get("id")) for item in waiting.candidates if isinstance(item, dict)}
        if not choice or choice not in offered:
            return self._waiting_outcome(task, waiting.prompt)
        draft = load_draft(task)
        try:
            apply_temporal_choice(draft, choice)
        except TemporalContractError:
            return self._waiting_outcome(task, waiting.prompt)
        updated = apply_task_update(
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
        ).task
        if temporal_waiting(load_draft(updated)) is not None:
            gated = gate_temporal_evidence(db, updated, load_draft(updated))
            if isinstance(gated, ActivityDraftStepResult):
                return self._from_draft_step(gated)
        if self._quality_gate is not None:
            scored = await self._rescore_temporal_choice(db, updated, reporter)
            if isinstance(scored, CoordinatorOutcome):
                return scored
            updated = scored
        return await self._prepare_confirmation(db, updated, reporter=reporter)

    async def _rescore_temporal_choice(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> AssistantTask | CoordinatorOutcome:
        from app.services.assistant.intake_flow import apply_quality_score
        from app.services.assistant.quality_gate import QualityGateOutcome
        from app.services.assistant.readiness import gap_waiting

        draft = load_draft(task)
        reporter.stage_start(stage("quality_gate"))
        started = monotonic()
        try:
            gate_outcome = await self._quality_gate.evaluate(  # type: ignore[union-attr]
                db,
                team_id=task.team_id,
                user_text="\n".join(draft.source_segments),
                content=draft.content.value or "",
                next_action=draft.next_action.value or "",
                kind=task.activity_kind or "FOLLOW_UP",
                content_json=draft.content_json,
            )
            if not isinstance(gate_outcome, QualityGateOutcome):
                raise ValueError("quality gate returned an invalid outcome")
            reporter.stage_done(stage("quality_gate"), ms=int((monotonic() - started) * 1000), score=gate_outcome.score)
        except (AssistantLLMError, TimeoutError, ValueError, TypeError) as exc:
            raise_quality_gate_failure(db, task, exc)

        draft.score_reason = gate_outcome.reason
        draft.score_detail = {**(gate_outcome.detail or {})}
        passed = gate_outcome.passed
        if passed:
            apply_quality_score(draft, gate_outcome.score)
        updated = apply_task_update(
            db,
            task,
            TaskUpdate(
                draft=draft,
                action_actor="SYSTEM",
                action_name="quality_gate",
                action_result={"passed": passed, "score": gate_outcome.score, "reason": gate_outcome.reason},
            ),
        ).task
        owed = quality_gap(gate_outcome) if not passed else None
        if owed is not None:
            waiting = gap_waiting(owed, f"q_gap_{updated.public_id}_{updated.version}")
            result = apply_task_update(
                db,
                updated,
                TaskUpdate(
                    waiting=waiting,
                    action_actor="SYSTEM",
                    action_name="ask_quality_gap",
                    action_result={"field": owed.field, "prompt": waiting.prompt},
                ),
            )
            return self._waiting_outcome(result.task, waiting.prompt)
        return updated

    async def _answer_legacy_next_action(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        reporter: ProgressReporter | None = None,
    ) -> CoordinatorOutcome:
        """Backward-compatible handler for legacy in-flight next_action field waits."""
        from app.services.assistant.action_evidence import append_source, reconcile_action_evidence
        from app.services.assistant.contracts import DraftField
        from app.services.assistant.intake_flow import apply_quality_score

        if reporter is None:
            reporter = NullProgressReporter()
        if user_input.kind not in {"submit_field", "text"}:
            raise InvalidTaskTransitionError("请直接发送文字补充信息，或点击当前卡片按钮。")

        draft = load_draft(task)
        raw_text = (user_input.text or "").strip()
        if user_input.choice == "EXPLICITLY_NONE":
            reason_text = raw_text or "暂无下一步计划"
            draft.next_action = DraftField(status="EXPLICITLY_NONE", value=None)
            draft.content_json["next_action"] = ""
            draft.content_json["next_action_absence_reason"] = reason_text
            draft.content_json["action_items"] = []
            draft.content_json["next_follow_time_text"] = ""
            draft.next_follow_time = DraftField(status="MISSING")
            reconcile_action_evidence(draft, task.activity_kind or "FOLLOW_UP")
            if raw_text:
                append_source(db, task, draft, raw_text)
        elif raw_text:
            draft.next_action = DraftField(status="ACCEPTED", value=raw_text)
            draft.content_json["next_action"] = raw_text
            append_source(db, task, draft, raw_text)
        else:
            return self._waiting_outcome(task, waiting.prompt)

        if (
            draft.quality_score.status != "CANDIDATE"
            and self._structurer is None
            and self._quality_gate is None
            and (
                draft.score_detail.get("sufficient") is True
                or (draft.score_detail.get("is_valid") is True and isinstance(draft.score_detail.get("score"), int))
            )
        ):
            raw_score = draft.score_detail.get("score")
            apply_quality_score(draft, int(raw_score) if isinstance(raw_score, int) else None)
        updated = apply_task_update(
            db,
            task,
            TaskUpdate(
                clear_waiting=True,
                draft=draft,
                action_actor="USER",
                action_name="submit_field",
                action_input={
                    "field": "next_action",
                    "choice": user_input.choice,
                    "text": raw_text[:500] if raw_text else None,
                },
                action_result={"accepted": True, "legacy_next_action": True},
            ),
        ).task

        if self._structurer is not None:
            intake_text = raw_text or (draft.source_segments[-1] if draft.source_segments else updated.goal or "")
            step = await run_activity_intake_pipeline(
                db,
                updated,
                user_text=intake_text,
                structurer=self._structurer,
                quality_gate=self._quality_gate,  # type: ignore[arg-type]
                follow_up=self._follow_up,
                reporter=reporter,
                accept_source=False,
            )
            return self._from_draft_step(step)

        if self._quality_gate is not None and load_draft(updated).quality_score.status != "CANDIDATE":
            scored = await self._rescore_temporal_choice(db, updated, reporter)
            if isinstance(scored, CoordinatorOutcome):
                return scored
            updated = scored

        return await self._prepare_confirmation(db, updated, reporter=reporter)

    async def _answer_proposal_form(
        self,
        db: Session,
        task: AssistantTask,
        waiting: TaskWaiting,
        user_input: AssistantInput,
        *,
        reporter: ProgressReporter | None = None,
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
            db,
            task,
            accepted=accepted,
            executor=self._proposal_executor,
            form_proposal=proposal,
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
                db,
                task,
                accepted=choice == "confirm",
                executor=self._proposal_executor,
                reporter=reporter,
            )
            return self._waiting_outcome(updated, message)

        if self._writer is None:
            from app.services.assistant.turns import AssistantConfigurationError

            raise AssistantConfigurationError("confirmation submitted but no activity writer is configured")
        if user_input.kind in {"revise_activity_kind", "revise_confirmation_metadata"}:
            raw_choice = user_input.choice or ""
            if user_input.kind == "revise_confirmation_metadata" and raw_choice.startswith("journey:"):
                return self._revise_deal_journey(db, task, raw_choice)
            return self._revise_activity_kind(
                db, task, raw_choice, metadata_only=user_input.kind == "revise_confirmation_metadata"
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
            reporter.stage_start(stage("write"))
            started = monotonic()
            updated, message = await execute_confirmation(db, task, writer=self._writer)
            reporter.stage_done(stage("write"), ms=int((monotonic() - started) * 1000))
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

    def _revise_activity_kind(
        self, db: Session, task: AssistantTask, kind: str, *, metadata_only: bool
    ) -> CoordinatorOutcome:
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
        return self._waiting_outcome(updated, waiting.prompt)

    def _revise_deal_journey(
        self, db: Session, task: AssistantTask, choice: str
    ) -> CoordinatorOutcome:
        try:
            updated, waiting = revise_frozen_deal_journey(db, task, choice)
        except ValueError:
            return CoordinatorOutcome(
                CoordinatorReply(
                    task_public_id=task.public_id,
                    status=task.status,
                    message="该业务旅程不在可修改范围内。",
                    waiting=load_waiting(task),
                    reply_category="cannot_handle",
                ),
                task,
            )
        return self._waiting_outcome(updated, waiting.prompt)

    def _reopen_confirmation(self, db: Session, task: AssistantTask) -> CoordinatorOutcome:
        from app.services.assistant.confirmation import reopen_activity_confirmation

        updated, waiting = reopen_activity_confirmation(db, task)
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
            result = apply_task_update(
                db,
                task,
                TaskUpdate(
                    waiting=kind_waiting(task),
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
        updated = apply_task_update(
            db,
            result.task,
            TaskUpdate(
                draft=apply_channel_resolution(load_draft(result.task), selected_kind(kind)),  # type: ignore[arg-type]
                action_actor="SYSTEM",
                action_name="remember_activity_kind",
                action_result={"kind": kind, "source": "user"},
            ),
        ).task
        db.commit()
        db.refresh(updated)
        if self._structurer is None:
            return await self._prepare_confirmation(db, updated, reporter=reporter)
        step = await run_activity_intake_pipeline(
            db,
            updated,
            user_text=updated.goal,
            structurer=self._structurer,
            quality_gate=self._quality_gate,  # type: ignore[arg-type]
            follow_up=self._follow_up,
            reporter=reporter,
            accept_source=False,
        )
        return self._from_draft_step(step)

    async def _offer_profile_or_none(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome | None:
        from app.services.assistant.profile_proposals import PROMPT, offer_profile_proposals

        listed = await offer_profile_proposals(db, task, reporter)
        if listed is None:
            return None
        return CoordinatorOutcome(
            CoordinatorReply(
                task_public_id=listed.public_id,
                status=listed.status,
                message=PROMPT,
                waiting=load_waiting(listed),
                card="profile_proposals",
            ),
            listed,
        )

    async def _continue_proposals(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        from app.services.assistant import profile_proposals
        from app.services.assistant import proposals as proposals_mod
        from app.services.assistant.crm_proposal_commands import source_activity
        from app.services.assistant.opportunity_nominator import OpportunityNominator

        authority = load_authority(task)
        can_parallelize = (
            authority.profile_proposals is None
            and authority.proposal_queue is None
            and proposals_mod.offer_next_proposal is proposals_mod._REAL_OFFER_NEXT_PROPOSAL
        )
        if can_parallelize:
            text = profile_proposals._source(task)
            activity = source_activity(db, task)
            if text.strip() and activity is not None:
                reporter.stage_start(stage("propose"))
                propose_started = monotonic()

                async def _run_profile() -> object:
                    return await profile_proposals.extract_profile_items(db, task, text)

                async def _run_nominate() -> object:
                    with db.begin_nested():
                        return await OpportunityNominator().nominate(db, task, activity)

                profile_res, nom_res = await asyncio.gather(
                    _run_profile(),
                    _run_nominate(),
                    return_exceptions=True,
                )
                items = []
                if isinstance(profile_res, BaseException):
                    logger.warning(
                        "assistant profile extraction failed task=%s",
                        task.public_id,
                        exc_info=profile_res,
                    )
                else:
                    try:
                        items = profile_proposals._verified(text, profile_res)
                        items = profile_proposals._apply_pre_match_hooks(db, task, items)
                    except Exception:
                        logger.warning(
                            "assistant profile extraction failed task=%s",
                            task.public_id,
                            exc_info=True,
                        )
                        items = []
                if items:
                    reporter.stage_done(stage("propose"), ms=int((monotonic() - propose_started) * 1000))
                    listed = apply_task_update(
                        db,
                        task,
                        TaskUpdate(
                            authority=TaskAuthority(profile_proposals=items),
                            waiting=profile_proposals._waiting(task, items),
                            action_actor="SYSTEM",
                            action_name="offer_profile_proposals",
                            action_result={"count": len(items)},
                        ),
                    ).task
                    return CoordinatorOutcome(
                        CoordinatorReply(
                            task_public_id=listed.public_id,
                            status=listed.status,
                            message=profile_proposals.PROMPT,
                            waiting=load_waiting(listed),
                            card="profile_proposals",
                        ),
                        listed,
                    )
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        authority=TaskAuthority(profile_proposals=[]),
                        action_actor="SYSTEM",
                        action_name="profile_proposals_none",
                    ),
                ).task
                handled = await self._open_follow_up_or_none(db, task, reporter)
                if handled is not None:
                    reporter.stage_done(stage("propose"), ms=int((monotonic() - propose_started) * 1000))
                    return handled
                precomputed_nominations = None if isinstance(nom_res, BaseException) else nom_res
                precomputed_nomination_error = nom_res if isinstance(nom_res, BaseException) else None
                updated, message, _ = await proposals_mod.offer_next_proposal(
                    db,
                    task,
                    reporter=reporter,
                    planner=self._planner,
                    precomputed_nominations=precomputed_nominations,
                    precomputed_nomination_error=precomputed_nomination_error,
                    propose_started=propose_started,
                )
                return self._waiting_outcome(updated, message)

        listed = await self._offer_profile_or_none(db, task, reporter)
        if listed is not None:
            return listed
        handled = await self._open_follow_up_or_none(db, task, reporter)
        if handled is not None:
            return handled
        offer_kwargs: dict[str, object] = {"reporter": reporter}
        if self._planner is not None or proposals_mod.offer_next_proposal is proposals_mod._REAL_OFFER_NEXT_PROPOSAL:
            offer_kwargs["planner"] = self._planner
        updated, message, _ = await proposals_mod.offer_next_proposal(db, task, **offer_kwargs)
        return self._waiting_outcome(updated, message)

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
        following = await self._advance_proposals(db, updated, reporter)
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
                db,
                task,
                choices=user_input.choices,
                suppress_week=user_input.suppress_week,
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

    async def _advance_proposals(
        self, db: Session, task: AssistantTask, reporter: ProgressReporter
    ) -> CoordinatorOutcome:
        """Advance post-commit profile, open follow-up disposition, and CRM proposal queue."""
        listed = await self._offer_profile_or_none(db, task, reporter)
        if listed is not None:
            return listed
        handled = await self._open_follow_up_or_none(db, task, reporter)
        if handled is not None:
            return handled
        from app.services.assistant import proposals as proposals_mod

        offer_kwargs: dict[str, object] = {"reporter": reporter}
        if self._planner is not None or proposals_mod.offer_next_proposal is proposals_mod._REAL_OFFER_NEXT_PROPOSAL:
            offer_kwargs["planner"] = self._planner
        proposed_task, message, _ = await proposals_mod.offer_next_proposal(db, task, **offer_kwargs)
        return self._waiting_outcome(proposed_task, message)
