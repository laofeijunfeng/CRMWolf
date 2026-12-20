"""Conversation orchestration over the existing task/turn/CRM atomic boundaries."""
# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from functools import cached_property
from time import monotonic
from typing import TYPE_CHECKING, Literal, NamedTuple, Protocol, cast, get_args
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.exceptions import is_database_schema_mismatch
from app.core.logging import get_logger
from app.crud import assistant_conversation as crud
from app.schemas.assistant import AssistantTaskView, SubmitInputRequest
from app.schemas.assistant_conversation import (
    ConversationAttachmentRef,
    ConversationBoundary,
    ConversationChoiceRequest,
    ConversationClarificationRequest,
    ConversationCommandRequest,
    ConversationDecision,
    ConversationDispositionProjection,
    ConversationFocusRequest,
    ConversationKindRequest,
    ConversationLink,
    ConversationListResponse,
    ConversationMessage,
    ConversationMessageAttachment,
    ConversationMessageRecord,
    ConversationPaginationRequest,
    ConversationPendingCounts,
    ConversationProjection,
    ConversationReanswerRequest,
    ConversationRecordRef,
    ConversationRefinementRequest,
    ConversationReply,
    ConversationRequestStatus,
    ConversationSummary,
    ConversationTextRequest,
    ConversationView,
    ConversationWaitingHint,
    PreparedSubmission,
)
from app.services import file_storage as file_storage_module
from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY
from app.services.agent.principal import AgentPrincipal
from app.services.agent.query.cursor import decode_offset_cursor, encode_offset_cursor
from app.services.agent.query.result_sets import sign_query_results
from app.services.agent.query.schemas import CRMQuerySpec, EntityRef
from app.services.agent.semantic_plan import AgentSemanticPlan
from app.services.agent.ui.schemas import AgentErrorCode, AgentUIEnvelope, PaginationBlock, TurnUIPlan
from app.services.assistant import loop_context, pending_summary
from app.services.assistant.capability_registry import BY_KIND, capability, entity_capability, entity_kind_for
from app.services.assistant.context_records import ResolvedRecord, UnviewableRecordError, resolve_records
from app.services.assistant.contracts import (
    ENTITY_KINDS,
    AcceptedProposalReceipt,
    DraftField,
    EntityCreateReceipt,
    TaskAuthority,
    TaskDraft,
    TaskKind,
)
from app.services.assistant.conversation_router import ConversationRootClassifier
from app.services.assistant.failure_contract import (
    ACTIVITY_COMMIT_UNKNOWN_MESSAGE,
    ATTEMPT_DEADLINE_SECONDS,
    AssistantFailureCode,
    attempt_budget_remaining,
    bind_absolute_attempt_deadline,
    is_root_failure_code,
    reset_attempt_deadline,
    root_failure_code,
    root_failure_presentation,
    root_failure_retryable,
)
from app.services.assistant.intent import (
    IntentVerdict,
    judge_intent,
    not_written,
    open_verdict_task,
    verdict_for_explicit_action,
)
from app.services.assistant.loop.contracts import (
    UNCOVERED_REASONS,
    LoopRecordContext,
    LoopResult,
    LoopTraceStep,
    LoopTraceStepStatus,
    LoopUserPreferences,
)
from app.services.assistant.loop.trace import process_item_from_trace_step
from app.services.assistant.model_transport import AssistantLLMError
from app.services.assistant.preferences import registered_meaning
from app.services.assistant.presentation import task_view
from app.services.assistant.reply_cards import ReplyCategory, parse_reply_category
from app.services.assistant.segmented_structure import SINGLE_CALL_LIMIT
from app.services.assistant.task_operations import activity_commit_is_unknown
from app.services.assistant.task_state import TaskUpdate, apply_task_update, load_authority, load_draft, load_waiting
from app.services.assistant.turns import (
    AssistantRequestConflict,
    AssistantStateConflict,
    accept_create,
    accept_submit,
    schedule_turn,
)
from app.services.assistant.vision import (
    AttachmentVisionExtractor,
    OpenAIAttachmentVisionExtractor,
    VisionUnsupportedError,
    compose_multimodal_text,
)
from app.services.file_storage import ASSISTANT_ATTACHMENT_RETENTION_DAYS
from app.utils.public_id import generate_public_id
from app.utils.time import business_now

logger = get_logger(__name__)
_LOOP_STOP_REQUESTS: set[str] = set()
# The stored record context of a send: carried into a re-answer or a re-judged sentence so the loop and the
# write intake see the same @ / page records the owner attached to the original question.
_RECORD_CONTEXT_KEYS = ("records", "record_names", "mentioned_customer_public_id", "mentioned_customer_name")
# The error block only accepts the closed error code set; a data-layer code outside it maps to the wire equivalent.
_ERROR_BLOCK_CODES: frozenset[str] = frozenset(get_args(AgentErrorCode))

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from sqlalchemy.orm import Session

    from app.models.assistant import AssistantTask
    from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
    from app.models.assistant_metric_request import AssistantMetricRequest
    from app.models.customer import Customer
    from app.schemas.assistant_trace import EntryTrace
    from app.services.agent.bi.ambiguity_registry import AmbiguityCandidate
    from app.services.agent.bi.orchestrator import (
        AnalysisContextState,
        BIAnalyticsOrchestrator,
        BIClarificationOption,
        BIOrchestrationResult,
        IssuedClarificationRecord,
        IssuedRefinementRecord,
        StepCallback,
    )
    from app.services.agent.orchestrator.query_executor import CRMQueryAgentExecutor
    from app.services.agent.query import CRMQueryAgentModelConfig
    from app.services.agent.query.executor import CRMQueryExecutor
    from app.services.agent.query.schemas import CRMQueryResult
    from app.services.agent.ui.composer import AgentUIComposer, AgentUIComposition
    from app.services.assistant.contracts import TaskWaiting
    from app.services.assistant.loop.contracts import WaitContext
    from app.services.assistant.loop.runner import QueryLoopRunner


class RootClassifier(Protocol):
    async def classify(
        self,
        db: Session,
        *,
        team_id: int,
        text: str,
        tasks: list[dict[str, object]],
        focused_task_public_id: str | None,
        recent_messages: list[dict[str, str]],
    ) -> ConversationDecision: ...


CORRECTION_UNCLEAR_MESSAGE = not_written("没听明白要改哪一项。请说明要修改的内容，例如“日期是周三不是周二”")


def _stored_links(raw: object) -> list[ConversationLink]:
    return [ConversationLink.model_validate(item) for item in raw[:4]] if isinstance(raw, list) else []


def _stored_attachments(raw: object) -> list[ConversationAttachmentRef]:
    if not isinstance(raw, list):
        return []
    result: list[ConversationAttachmentRef] = []
    for item in raw[:3]:
        try:
            result.append(ConversationAttachmentRef.model_validate(item))
        except ValidationError:
            continue
    return result


def _message_attachments(row: AssistantConversationEntry) -> list[ConversationMessageAttachment]:
    """Expired = past retention AND purged; a young missing file stays `expired=False` and fails to load."""
    refs = _stored_attachments(row.command_json.get("attachments"))
    if not refs:
        return []
    retained = row.created_time > business_now() - timedelta(days=ASSISTANT_ATTACHMENT_RETENTION_DAYS)
    storage = file_storage_module.file_storage_service
    return [
        ConversationMessageAttachment(
            **ref.model_dump(), expired=not retained and not storage.file_exists(ref.file_url)
        )
        for ref in refs
    ]


def _effective_text(entry: AssistantConversationEntry) -> str:
    raw = entry.command_json.get("effective_text")
    if isinstance(raw, str) and raw.strip():
        return raw
    return compose_multimodal_text(entry.user_text, entry.command_json.get("vision_extract"))


def _inherit_question(target: AssistantConversationEntry, source: AssistantConversationEntry) -> None:
    """A turn that answers for an earlier question (a card's choice, a re-answer) keeps that question and its
    records, so that re-answering it later re-asks the question and never the option's label."""

    # What the owner typed, without what the server added for an image: only this goes back into the composer
    # by「编辑重问」. A re-answer turn or a card answer has no text of its own, so the question it kept is used.
    typed = source.command_json.get("reask_text")
    if not (isinstance(typed, str) and typed.strip()):
        typed = source.user_text
    target.command_json = {
        **target.command_json,
        "effective_text": _effective_text(source),
        **{key: source.command_json[key] for key in _RECORD_CONTEXT_KEYS if key in source.command_json},
        **({"reask_text": typed} if typed.strip() else {}),
    }


_CARD_CHOICE_OPERATIONS = frozenset({"bi_clarification", "loop_clarification"})


def _reask_text(row: AssistantConversationEntry) -> str | None:
    """What「编辑重问」puts back for a card's answer: the question behind the card, as the owner typed it.
    Only a card choice's message carries it; every other message puts back its own text."""

    if row.command_json.get("operation") not in _CARD_CHOICE_OPERATIONS:
        return None
    typed = row.command_json.get("reask_text")
    return typed if isinstance(typed, str) and typed.strip() else None


def _trace_from_process(process_steps: list[dict[str, object]]) -> list[LoopTraceStep]:
    """The record of a turn the pipeline ran outside the loop: one trace step per process step it showed."""

    steps: list[LoopTraceStep] = []
    for index, item in enumerate(process_steps, start=1):
        status = item.get("status")
        elapsed = item.get("elapsed_ms")
        elapsed_ms = elapsed if isinstance(elapsed, int) and not isinstance(elapsed, bool) else 0
        steps.append(
            LoopTraceStep(
                step=index,
                title=str(item.get("title") or f"第 {index} 步"),
                status=cast("LoopTraceStepStatus", status) if status in _TRACE_STEP_STATUSES else "COMPLETED",
                elapsed_ms=elapsed_ms,
                # A pipeline step is execution only: whatever was measured belongs to the tool, never a model.
                tool_ms=elapsed_ms,
            )
        )
    return steps


_TRACE_STEP_STATUSES = frozenset(get_args(LoopTraceStepStatus))


_QUERY_PROCESS_TITLES = (("route", "理解查询意图"), ("query", "查询 CRM 数据"))

_BARE_CONFIRMATION_TEXT = frozenset({"确认", "确定", "好的", "好", "是", "对", "可以", "没问题", "同意"})


def _normalized_wait_text(text: str) -> str:
    return text.strip().strip("。！!，, ")


def _bare_confirmation(text: str) -> bool:
    return _normalized_wait_text(text) in _BARE_CONFIRMATION_TEXT


def _text_is_supplement(text: str) -> bool:
    return bool(text.strip()) and not _bare_confirmation(text)


_UNVIEWABLE_MENTION_MESSAGE = "未找到该客户或你暂无查看权限，请确认客户名称后重新查询。"
# A selected BI option whose query hit a transient failure keeps the choice and offers a query-only retry.
_CLARIFICATION_RETRYABLE_CODES = frozenset({"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE", "QUERY_EXECUTION_FAILED"})


class ConversationService:
    def __init__(
        self,
        classifier: RootClassifier | None = None,
        *,
        query_executor: CRMQueryAgentExecutor | None = None,
        query_spec_executor: CRMQueryExecutor | None = None,
        bi_orchestrator: BIAnalyticsOrchestrator | None = None,
        vision_extractor: AttachmentVisionExtractor | None = None,
        loop_runner: QueryLoopRunner | None = None,
    ) -> None:
        self.classifier = classifier or ConversationRootClassifier()
        # The shared query runtime is resolved on first use: the API module builds
        # this service at import time, before settings and model clients are needed.
        self._query_executor = query_executor
        self._query_spec_executor = query_spec_executor
        self._bi_orchestrator = bi_orchestrator
        self._loop_runner = loop_runner
        self.vision_extractor: AttachmentVisionExtractor = vision_extractor or OpenAIAttachmentVisionExtractor()

    @property
    def _loop(self) -> QueryLoopRunner:
        if self._loop_runner is None:
            from app.services.assistant.loop.runner import QueryLoopRunner

            self._loop_runner = QueryLoopRunner()
        return self._loop_runner

    @cached_property
    def _composer(self) -> AgentUIComposer:
        from app.services.agent.ui.composer import AgentUIComposer

        return AgentUIComposer()

    def _bi_orchestrator_instance(self) -> BIAnalyticsOrchestrator:
        if self._bi_orchestrator is None:
            from app.services.agent.bi.orchestrator import BIAnalyticsOrchestrator

            self._bi_orchestrator = BIAnalyticsOrchestrator()
        return self._bi_orchestrator

    def open(self, db: Session, *, team_id: int, user_id: int) -> ConversationView:
        conversation, created = crud.open_conversation(db, team_id=team_id, user_id=user_id)
        if created:
            crud.bootstrap_active(db, conversation)
        focused = crud.owned_task(db, conversation, conversation.focused_task_public_id)
        if focused is not None and activity_commit_is_unknown(focused) and focused.active_turn_id is None:
            from sqlalchemy.orm import sessionmaker

            from app.services.assistant.confirmation import reconcile_unknown_activity
            from app.services.assistant.task_state import TaskStateConflictError

            try:
                reconciled = reconcile_unknown_activity(
                    db,
                    focused,
                    actor_type="SYSTEM",
                    actor_id=user_id,
                    reason="conversation_open",
                )
                if reconciled.outcome in {"WRITTEN", "NOT_WRITTEN"}:
                    db.commit()
                    if reconciled.followup_turn_id is not None:
                        schedule_turn(
                            reconciled.followup_turn_id,
                            factory=sessionmaker(bind=db.get_bind(), autoflush=False),
                        )
            except TaskStateConflictError:
                db.rollback()
        return self.read(db, team_id=team_id, user_id=user_id, conversation_id=conversation.public_id)

    def create_conversation_summary(self, db: Session, *, team_id: int, user_id: int) -> ConversationSummary:
        """Start a conversation for this owner and return its history-list row, the same shape the list returns.

        The latest empty conversation is reused instead of piling up blanks.
        """

        latest = crud.latest_conversation(db, team_id=team_id, user_id=user_id)
        conversation = (
            latest
            if latest is not None and not crud.has_entries(db, latest)
            else crud.create_conversation(db, team_id=team_id, user_id=user_id)
        )
        counts = pending_summary.counts_by_conversation(pending_summary.collect(db, team_id=team_id, user_id=user_id))
        return _conversation_summary(db, conversation, counts.get(conversation.id))

    def list_conversations(
        self, db: Session, *, team_id: int, user_id: int, q: str = "", cursor: str | None = None
    ) -> ConversationListResponse:
        """The owner's conversations, newest activity first; each row carries its own pending counts."""

        rows, next_cursor = crud.list_conversations(db, team_id=team_id, user_id=user_id, q=q, cursor=cursor)
        items = pending_summary.collect(db, team_id=team_id, user_id=user_id)
        counts = pending_summary.counts_by_conversation(items)
        return ConversationListResponse(
            items=[_conversation_summary(db, row, counts.get(row.id)) for row in rows], next_cursor=next_cursor
        )

    def rename_conversation(
        self, db: Session, *, team_id: int, user_id: int, public_id: str, title: str, expected_version: int
    ) -> ConversationSummary:
        conversation = self._conversation(db, team_id, user_id, public_id)
        cleaned = " ".join(title.split())
        if not cleaned:
            raise crud.ConversationConflict("请输入会话标题。")
        crud.rename_conversation(db, conversation, title=cleaned[:80], expected_version=expected_version)
        counts = pending_summary.counts_by_conversation(pending_summary.collect(db, team_id=team_id, user_id=user_id))
        return _conversation_summary(db, conversation, counts.get(conversation.id))

    def delete_conversation(self, db: Session, *, team_id: int, user_id: int, public_id: str) -> None:
        """Deleting is irreversible for the owner: unsent drafts are voided, written facts are untouched."""

        from app.services.assistant.proposals import has_unresolved_proposal_claim
        from app.services.assistant.task_state import InvalidTaskTransitionError, TaskStateConflictError
        from app.services.assistant.turns import has_frozen_disposition_settlement

        conversation = self._conversation(db, team_id, user_id, public_id)
        if conversation.busy_entry_id is not None:
            raise crud.ConversationConflict("这段对话还有正在处理的内容，处理完再删除。")
        tasks = crud.active_tasks(db, conversation)
        for task in tasks:
            if task.active_turn_id is not None:
                raise crud.ConversationConflict("这段对话还有正在处理的内容，处理完再删除。")
            if (
                activity_commit_is_unknown(task)
                or has_unresolved_proposal_claim(db, task)
                or has_frozen_disposition_settlement(task)
            ):
                raise crud.ConversationConflict("这段对话还有结果待核对的内容，核对后再删除。")
        # Every draft goes first, in the same transaction as the delete: nothing is left half-deleted.
        for task in tasks:
            try:
                apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        status="CANCELLED",
                        clear_waiting=True,
                        action_actor="USER",
                        action_name="conversation_deleted",
                        action_input={"source": "conversation_delete"},
                    ),
                )
            except (InvalidTaskTransitionError, TaskStateConflictError) as exc:
                db.rollback()
                raise crud.ConversationConflict("这段对话里有暂时不能作废的草稿，处理后再删除。") from exc
        crud.soft_delete_conversation(db, conversation)
        db.commit()

    def read(
        self, db: Session, *, team_id: int, user_id: int, conversation_id: str, before: int | None = None
    ) -> ConversationView:
        conversation = self._conversation(db, team_id, user_id, conversation_id)
        db.refresh(conversation)
        rows, older = crud.page(db, conversation, before=before)
        backfilled_record_names = self._backfill_record_names(
            db, team_id=conversation.team_id, user_id=conversation.user_id, rows=rows
        )
        messages: list[ConversationMessage] = []
        for row in rows:
            try:
                entry_messages = self._messages(db, conversation, row)
            except SQLAlchemyError:
                raise
            except Exception as exc:
                if is_database_schema_mismatch(exc):
                    raise
                logger.warning(
                    "assistant history entry projection failed: entry=%s error_type=%s",
                    row.public_id,
                    type(exc).__name__,
                )
                entry_messages = self._unavailable_messages(row)
            if backfilled_record_names:
                for msg in entry_messages:
                    if msg.role != "user":
                        continue
                    for record in msg.records:
                        if record.name is None:
                            record.name = backfilled_record_names.get(f"{record.kind}:{record.id}")
            messages.extend(entry_messages)
        self._stamp_card_outcomes(messages, rows)
        focused = crud.owned_task(db, conversation, conversation.focused_task_public_id)
        pending = (
            crud.owned_entry(db, conversation, conversation.pending_choice_id)
            if conversation.pending_choice_id
            else None
        )
        focused_view = task_view(focused, db) if focused else None
        pending_choice = (
            ConversationBoundary(
                entry_id=pending.public_id,
                prompt=pending.reply_text or "是接着刚才，还是另记一件？",
                kind="wait_assignment"
                if pending.command_json.get("boundary_kind") == "wait_assignment"
                else "task_boundary",
            )
            if pending
            else None
        )
        from app.services.assistant.ui_projection import finalize_assistant_ui

        finalize_assistant_ui(messages, focused_task=focused_view, pending_choice=pending_choice)
        return ConversationView(
            public_id=conversation.public_id,
            version=conversation.version,
            title=conversation.title,
            focused_task=focused_view,
            pending_choice=pending_choice,
            waiting_hint=_waiting_hint(db, conversation, focused_view),
            messages=messages,
            older_cursor=older,
            has_pending_request=conversation.busy_entry_id is not None,
        )

    def request_status(
        self, db: Session, *, team_id: int, user_id: int, conversation_id: str, client_request_id: str
    ) -> ConversationRequestStatus:
        """Answer whether a request whose response was lost landed. Never writes or schedules."""

        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.request_entry(db, conversation, client_request_id)
        state: Literal["none", "running", "not_saved", "saved"]
        if entry is None:
            state = "none"
        elif entry.state in {"ROUTING", "ROUTED"}:
            # not_saved only where crud.claim would resume the same key; anything else stays
            # running so the client never offers a resend the server would refuse or duplicate.
            lease = conversation.lease_expires_at
            resumable = conversation.busy_entry_id == entry.public_id and lease is not None and lease <= business_now()
            state = "not_saved" if resumable else "running"
        else:
            state = "running" if self._turn_in_flight(db, conversation, entry) else "saved"
        return ConversationRequestStatus(
            state=state,
            conversation=self.read(db, team_id=team_id, user_id=user_id, conversation_id=conversation.public_id),
        )

    def _turn_in_flight(
        self, db: Session, conversation: AssistantConversation, entry: AssistantConversationEntry
    ) -> bool:
        task = crud.owned_task(db, conversation, entry.task_public_id)
        if task is None or not entry.turn_public_id:
            return False
        turn = crud.owned_turn(db, conversation, task, entry.turn_public_id)
        return turn is not None and turn.status in {"PENDING", "RUNNING"}

    @staticmethod
    def _stamp_card_outcomes(messages: list[ConversationMessage], rows: list[AssistantConversationEntry]) -> None:
        """Remember how each confirmation card on this page was answered.

        A card keeps its 「已确认 / 已取消」 after a reload only if the answer is read back from the entry
        that carried it; the card's own snapshot still shows the wait it was issued for.
        """

        answered: dict[str, str] = {}
        for row in rows:
            command = row.command_json if isinstance(row.command_json, dict) else {}
            prepared = command.get("prepared_input")
            if not isinstance(prepared, dict):
                continue
            action_id = prepared.get("action_id")
            choice = prepared.get("choice")
            if prepared.get("kind") == "confirm" and isinstance(action_id, str) and choice in {"confirm", "reject"}:
                answered[action_id] = str(choice)
        if not answered:
            return
        for message in messages:
            waiting = message.task.waiting if message.task is not None else None
            if waiting is None or waiting.action_id not in answered:
                continue
            message.card_outcome = answered[waiting.action_id]

    def _messages(
        self, db: Session, conversation: AssistantConversation, row: AssistantConversationEntry
    ) -> list[ConversationMessage]:
        at = row.created_time.isoformat()
        result: list[ConversationMessage] = []
        attachments = _message_attachments(row)
        explicit_action = _stored_explicit_action(row.command_json.get("explicit_action"))
        records = _message_records(row)
        if row.user_text or attachments or explicit_action is not None or records:
            result.append(
                ConversationMessage(
                    id=f"{row.public_id}:user",
                    role="user",
                    text=row.user_text,
                    at=at,
                    attachments=attachments,
                    explicit_action=explicit_action,
                    records=records,
                    reask_text=_reask_text(row),
                )
            )
        owned = crud.owned_task(db, conversation, row.task_public_id)
        if row.command_json.get("operation") == "legacy" and owned:
            result.extend(self._legacy_messages(db, conversation, row, owned))
        if row.reply_text:
            try:
                snapshot = AssistantTaskView.model_validate(row.task_snapshot_json) if row.task_snapshot_json else None
            except ValidationError:
                snapshot = None
            root_failure = is_root_failure_code(row.error_code)
            reconcile_activity = (
                not root_failure
                and row.command_json.get("operation") == "reconcile_activity"
                and snapshot is not None
                and any(r.kind == "customer_activity" for r in snapshot.committed)
            )
            raw_query_ui = row.command_json.get("query_ui")
            raw_process_steps = row.command_json.get("process_steps")
            raw_ui_plan = row.command_json.get("ui_plan")
            ui_plan: TurnUIPlan | None = None
            if isinstance(raw_ui_plan, dict):
                try:
                    ui_plan = TurnUIPlan.model_validate(raw_ui_plan)
                except ValidationError:
                    ui_plan = None
            result.append(
                ConversationMessage(
                    id=f"{row.public_id}:reply",
                    role="assistant",
                    text=row.reply_text,
                    at=at,
                    task=snapshot,
                    links=_stored_links(row.command_json.get("links")),
                    boundary=ConversationBoundary(
                        entry_id=row.public_id,
                        prompt=row.reply_text,
                        kind="wait_assignment"
                        if row.command_json.get("boundary_kind") == "wait_assignment"
                        else "task_boundary",
                    )
                    if row.state == "CHOICE"
                    else None,
                    outcome="failure" if root_failure else "activity_written" if reconcile_activity else None,
                    error_code=row.error_code if root_failure else None,
                    retryable=bool(row.error_retryable) if root_failure else None,
                    projection=self._activity_projection(snapshot) if reconcile_activity else None,
                    query_ui=raw_query_ui if isinstance(raw_query_ui, dict) else None,
                    ui_plan=ui_plan,
                    process_steps=raw_process_steps if isinstance(raw_process_steps, list) else [],
                    process_title=cast("str | None", row.command_json.get("process_title"))
                    if isinstance(row.command_json.get("process_title"), str)
                    else None,
                    process_summary=cast("str | None", row.command_json.get("process_summary"))
                    if isinstance(row.command_json.get("process_summary"), str)
                    else None,
                    process_elapsed_ms=cast("int | None", row.command_json.get("process_elapsed_ms"))
                    if isinstance(row.command_json.get("process_elapsed_ms"), int)
                    else None,
                    loop_actions=cast("dict[str, object] | None", row.command_json.get("loop_actions"))
                    if isinstance(row.command_json.get("loop_actions"), dict)
                    else None,
                    reply_category=parse_reply_category(row.command_json.get("reply_category")),
                    merged_write_card=row.command_json.get("write_merge") is True,
                )
            )
        next_id = row.turn_public_id
        seen: set[str] = set()
        # 先查再写 (CRM-296): the answer on this entry nominated one task; that task's first card is part of
        # the same message (process + answer + card) and never a message of its own. Later turns stay separate.
        from app.services.assistant.confirmation import reopenable_activity_refusal

        command = row.command_json if isinstance(row.command_json, dict) else {}
        merge_task_id = command.get("write_task_public_id") if command.get("write_merge") is True else None
        reply_index = next(
            (index for index, item in enumerate(result) if item.id == f"{row.public_id}:reply"), None
        )
        card_merged = False
        while owned and next_id and next_id not in seen and len(seen) < 50:
            seen.add(next_id)
            turn = crud.owned_turn(db, conversation, owned, next_id)
            if turn is None:
                break
            next_id = None
            turn_stage_steps: dict[str, dict[str, object]] = {}
            for event in crud.turn_events(db, turn):
                data = event.data_json
                if event.event == "stage" and isinstance(data, dict):
                    _collect_stage_step(turn_stage_steps, data)
                    continue
                if event.event not in {"waiting", "error"}:
                    continue
                try:
                    snapshot = AssistantTaskView.model_validate(data["task"]) if event.event == "waiting" else None
                    if snapshot and snapshot.public_id != owned.public_id:
                        raise ValueError("snapshot belongs to another task")
                    message = data.get("message")
                    if not isinstance(message, str) or not message:
                        raise ValueError("missing result message")
                    error_code = data.get("code") if event.event == "error" else None
                    retryable = data.get("retryable") if event.event == "error" else None
                    card = data.get("card")
                    is_activity = (
                        snapshot is not None
                        and row.command_json.get("waiting_field") == "activity_write"
                        and any(r.kind == "customer_activity" for r in snapshot.committed)
                        and turn.input_json.get("kind") == "confirm"
                        and turn.input_json.get("choice") == "confirm"
                    )
                    proposal_receipt = (
                        AcceptedProposalReceipt.model_validate(data["proposal_receipt"])
                        if "proposal_receipt" in data
                        else None
                    )
                    entity_receipt = (
                        EntityCreateReceipt.model_validate(data["entity_receipt"]) if "entity_receipt" in data else None
                    )
                    result.append(
                        ConversationMessage(
                            id=f"{row.public_id}:{turn.public_id}:{event.seq}",
                            role="assistant",
                            text=message,
                            at=event.created_time.isoformat(),
                            task=snapshot,
                            outcome="failure"
                            if event.event == "error"
                            else "activity_written"
                            if is_activity
                            else "follow_up_disposition"
                            if card == "follow_up_disposition"
                            else "proposal_unavailable"
                            if snapshot and snapshot.proposal_outcome is not None and snapshot.waiting is None
                            else "task_completed"
                            if snapshot
                            and snapshot.status == "COMPLETED"
                            and snapshot.waiting is None
                            and proposal_receipt is None
                            and entity_receipt is None
                            else None,
                            error_code=error_code if isinstance(error_code, str) else None,
                            retryable=retryable if isinstance(retryable, bool) else None,
                            projection=self._structured_projection(snapshot, card=card, is_activity=is_activity),
                            proposal_receipt=proposal_receipt,
                            entity_receipt=entity_receipt,
                            process_steps=list(turn_stage_steps.values())
                            if any(step.get("key") != "route" for step in turn_stage_steps.values())
                            else [],
                            reply_category=parse_reply_category(data.get("reply_category")),
                            # The way back is offered only while the task still qualifies: after the owner
                            # returned to the card, or the task moved on, the old notice is history.
                            write_refused=card == "write_refused",
                            write_reopenable=card == "write_refused"
                            and owned is not None
                            and reopenable_activity_refusal(owned),
                        )
                    )
                    if (
                        not card_merged
                        and event.event == "waiting"
                        and snapshot is not None
                        and snapshot.waiting is not None
                        and reply_index is not None
                        and merge_task_id == snapshot.public_id
                    ):
                        self._merge_write_card(result[reply_index], result.pop())
                        card_merged = True
                    followup = data.get("next_turn_id")
                    next_id = followup if isinstance(followup, str) else None
                except (ValidationError, ValueError, KeyError):
                    result.append(
                        ConversationMessage(
                            id=f"{row.public_id}:{turn.public_id}:{event.seq}:invalid",
                            role="assistant",
                            text="这条历史结果暂时无法显示",
                            at=event.created_time.isoformat(),
                            outcome="failure",
                            error_code="INTERNAL_ERROR",
                            retryable=False,
                        )
                    )
        return result

    @staticmethod
    def _merge_write_card(reply: ConversationMessage, card: ConversationMessage) -> None:
        """Fold the nominated task's first card into the answer that nominated it (ADR 0011 §4).

        The card is the frozen snapshot its waiting event stored, so it stays readable as history after the
        owner answers it. The process block lists the read steps and the structuring stages in one sequence.
        """

        reply.task = card.task
        reply.outcome = card.outcome
        steps: list[dict[str, object]] = []
        seen_keys: set[object] = set()
        for step in (*reply.process_steps, *card.process_steps):
            key = step.get("key")
            if key in seen_keys:
                continue
            seen_keys.add(key)
            steps.append(step)
        reply.process_steps = steps
        summary, elapsed_ms = _process_summary(steps)
        reply.process_summary = summary
        reply.process_elapsed_ms = elapsed_ms

    @staticmethod
    def _activity_projection(snapshot: AssistantTaskView | None) -> ConversationProjection | None:
        if snapshot is None:
            return None
        activity_id = next(
            (receipt.public_id for receipt in snapshot.committed if receipt.kind == "customer_activity"),
            None,
        )
        return ConversationProjection(activity_public_id=activity_id) if activity_id else None

    @classmethod
    def _structured_projection(
        cls, snapshot: AssistantTaskView | None, *, card: object, is_activity: bool
    ) -> ConversationProjection | None:
        """Project only durable activity receipts and minted disposition batches."""
        activity = cls._activity_projection(snapshot) if is_activity else None
        disposition = None
        if snapshot is not None and card == "follow_up_disposition":
            payload = snapshot.follow_up_disposition
            if isinstance(payload, dict):
                batch_id = payload.get("batch_id")
                items = payload.get("items")
                if isinstance(batch_id, str) and batch_id.strip() and isinstance(items, list):
                    item_ids = [
                        item["item_id"]
                        for item in items
                        if isinstance(item, dict) and isinstance(item.get("item_id"), str) and item["item_id"].strip()
                    ]
                    role: Literal["NONE", "CURRENT", "FINAL"] = (
                        "FINAL"
                        if payload.get("status") == "DONE"
                        else "CURRENT"
                        if snapshot.status == "ACTIVE"
                        and snapshot.waiting is not None
                        and snapshot.waiting.type == "FOLLOW_UP_DISPOSITION"
                        else "NONE"
                    )
                    disposition = ConversationDispositionProjection(
                        task_public_id=snapshot.public_id,
                        batch_id=batch_id,
                        item_ids=item_ids,
                        card_role=role,
                        version=snapshot.version,
                    )
        if activity is None and disposition is None:
            return None
        return ConversationProjection(
            activity_public_id=activity.activity_public_id if activity is not None else None,
            disposition=disposition,
        )

    @staticmethod
    def _unavailable_messages(row: AssistantConversationEntry) -> list[ConversationMessage]:
        at = row.created_time.isoformat()
        messages: list[ConversationMessage] = []
        attachments = _message_attachments(row)
        explicit_action = _stored_explicit_action(row.command_json.get("explicit_action"))
        records = _message_records(row)
        if row.user_text or attachments or explicit_action is not None or records:
            messages.append(
                ConversationMessage(
                    id=f"{row.public_id}:user",
                    role="user",
                    text=row.user_text,
                    at=at,
                    attachments=attachments,
                    explicit_action=explicit_action,
                    records=records,
                )
            )
        messages.append(
            ConversationMessage(
                id=f"{row.public_id}:unavailable",
                role="assistant",
                text="这条历史结果暂时无法显示",
                at=at,
                outcome="failure",
                error_code="INTERNAL_ERROR",
                retryable=False,
            )
        )
        return messages

    def _legacy_messages(
        self, db: Session, conversation: AssistantConversation, row: AssistantConversationEntry, task: AssistantTask
    ) -> list[ConversationMessage]:
        from app.services.assistant.history import legacy_messages

        messages = legacy_messages(task, crud.legacy_actions(db, conversation, task), row.public_id)
        if row.reply_text and row.task_snapshot_json:
            try:
                snapshot = AssistantTaskView.model_validate(row.task_snapshot_json)
                current = snapshot.waiting
                messages = [
                    message
                    for message in messages
                    if not (
                        current
                        and message.task
                        and message.task.waiting
                        and message.task.waiting.question_id == current.question_id
                        and message.task.waiting.confirmation_payload == current.confirmation_payload
                    )
                ]
            except ValidationError:
                pass  # The independently valid immutable actions remain readable.
        return messages

    def _conversation(self, db: Session, team_id: int, user_id: int, conversation_id: str) -> AssistantConversation:
        result = crud.owned_conversation(db, team_id=team_id, user_id=user_id, public_id=conversation_id)
        if result is None:
            raise crud.ConversationNotFound("这段对话不存在或已被删除，请刷新后重试。")
        db.refresh(result)
        return result

    def _reply(
        self, db: Session, conversation: AssistantConversation, entry: AssistantConversationEntry
    ) -> ConversationReply:
        task = crud.owned_task(db, conversation, entry.task_public_id)
        submission = None
        if task and entry.turn_public_id:
            turn = crud.owned_turn(db, conversation, task, entry.turn_public_id)
            if turn:
                payload = SubmitInputRequest.model_validate(
                    {
                        **{
                            key: value
                            for key, value in turn.input_json.items()
                            if key
                            in {
                                "kind",
                                "text",
                                "choice",
                                "values",
                                "form_revision",
                                "choices",
                                "suppress_week",
                                "reason",
                            }
                        },
                        "client_request_id": f"conv-turn-{entry.public_id}",
                        "action_id": entry.command_json.get("action_id"),
                        "expected_version": entry.command_json.get("task_version"),
                    }
                )
                submission = PreparedSubmission(task_public_id=task.public_id, turn_id=turn.public_id, input=payload)
                if turn.status in {"PENDING", "RUNNING"}:
                    schedule_turn(turn.id)
        return ConversationReply(
            conversation=self.read(
                db, team_id=conversation.team_id, user_id=conversation.user_id, conversation_id=conversation.public_id
            ),
            submission=submission,
        )

    def _finish_message(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        message: str,
        task: AssistantTask | None = None,
        *,
        lease_version: int,
        links: tuple[ConversationLink, ...] = (),
        reply_category: ReplyCategory | None = None,
    ) -> ConversationReply:
        if task is not None:
            entry.task_public_id = task.public_id
        entry.reply_text = message
        entry.state = "READY"
        command_updates: dict[str, object] = {}
        if links:
            entry.command_json = {**entry.command_json, "links": [link.model_dump(mode="json") for link in links]}
        if reply_category is not None:
            command_updates["reply_category"] = reply_category
        if command_updates:
            entry.command_json = {**entry.command_json, **command_updates}
        entry.task_snapshot_json = task_view(task, db).model_dump(mode="json") if task else None
        crud.save(
            db,
            conversation,
            entry,
            finish=True,
            focus=task.public_id if task is not None else None,
            lease_version=lease_version,
        )
        return self._reply(db, conversation, entry)

    async def submit_text(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        request: ConversationTextRequest,
        authorization: str | None = None,
        on_step: StepCallback | None = None,
        on_accepted: Callable[[str, int], Awaitable[None]] | None = None,
    ) -> ConversationReply:
        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        raw = request.text.strip()
        if not raw and not request.attachments and request.explicit_action not in ENTITY_KINDS:
            raise crud.ConversationConflict("请输入这次客户沟通的内容。")
        payload: dict[str, object] = {"operation": "text", "text": raw}
        mentioned_customer_id = _mentioned_customer_id(request.records)
        if mentioned_customer_id:
            payload["mentioned_customer_public_id"] = mentioned_customer_id
        if request.records:
            # Only what the client sent: the claim fingerprints this, and a resend must digest the same.
            payload["records"] = [record.model_dump(mode="json") for record in request.records]
        # A resend of a stored request answers from storage, so its records are not looked up again; a new send
        # is rejected whole, before anything is claimed, when a record is missing or outside the caller's read scope.
        resolved_records: list[ResolvedRecord] = []
        if request.records and crud.request_entry(db, conversation, request.client_request_id) is None:
            try:
                resolved_records = resolve_records(
                    db,
                    team_id=team_id,
                    user_id=user_id,
                    records=request.records,
                    permission_codes=frozenset(self._user_permission_codes(db, team_id=team_id, user_id=user_id)),
                )
            except UnviewableRecordError as exc:
                raise crud.ConversationConflict(str(exc)) from exc
        if request.attachments:
            payload["attachments"] = [item.model_dump(mode="json") for item in request.attachments]
        if request.explicit_action:
            payload["explicit_action"] = request.explicit_action
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload=payload,
            text=raw,
            expected_version=request.expected_version,
            supersede_wait_choice=True,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        if on_accepted is not None:
            await on_accepted(entry.public_id, conversation.version)
        self._store_record_names(db, entry, team_id=team_id, user_id=user_id, resolved=resolved_records)
        return await self._process_root_entry(
            db, conversation, entry, lease_version=lease_version, authorization=authorization, on_step=on_step
        )

    def _store_record_names(
        self,
        db: Session,
        entry: AssistantConversationEntry,
        *,
        team_id: int,
        user_id: int,
        resolved: list[ResolvedRecord],
    ) -> None:
        """Name the records of a stored send once, after the claim.

        Names are server data: they never enter the request fingerprint, and a resend never rewrites the snapshot.
        """

        stored = entry.command_json.get("record_names")
        names: dict[str, object] = dict(stored) if isinstance(stored, dict) else {}
        for record in resolved:
            current = names.get(f"{record.kind}:{record.id}")
            if not (isinstance(current, str) and current.strip()):
                names[f"{record.kind}:{record.id}"] = record.name
        customer_id = entry.command_json.get("mentioned_customer_public_id")
        customer_name = names.get(f"customer:{customer_id}") if isinstance(customer_id, str) else None
        if not isinstance(customer_name, str) and isinstance(customer_id, str) and customer_id.strip():
            # A send stored before CRM-294 carries only the customer id: name it under the same read check, once.
            customer = self._resolve_mentioned_customer(
                db, team_id=team_id, user_id=user_id, public_id=customer_id, require_write=False
            )
            if customer is not None and customer.account_name and customer.account_name.strip():
                customer_name = customer.account_name.strip()
                names[f"customer:{customer.public_id}"] = customer_name
        if names == (stored if isinstance(stored, dict) else {}) and (
            customer_name is None or entry.command_json.get("mentioned_customer_name") == customer_name
        ):
            return
        command: dict[str, object] = {**entry.command_json, "record_names": names}
        if isinstance(customer_name, str):
            command["mentioned_customer_name"] = customer_name
        entry.command_json = command
        db.commit()

    async def retry_entry(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: str,
        entry_id: str,
        expected_version: int,
        authorization: str | None = None,
    ) -> ConversationReply:
        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.owned_entry(db, conversation, entry_id)
        if entry is None:
            raise crud.ConversationConflict("会话状态已变化，请刷新后重试。")
        if entry.command_json.get("operation") == "bi_clarification":
            lease_version = crud.claim_clarification_retry(db, conversation, entry, expected_version=expected_version)
            return await self._rerun_clarification(
                db, conversation, entry, lease_version=lease_version, authorization=authorization
            )
        lease_version = crud.claim_root_retry(db, conversation, entry, expected_version=expected_version)
        return await self._process_root_entry(
            db, conversation, entry, lease_version=lease_version, authorization=authorization
        )

    async def reanswer(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        request: ConversationReanswerRequest,
        authorization: str | None = None,
    ) -> ConversationReply:
        """Re-run one read-only answer as a new assistant message; the original stays untouched."""

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        source = crud.owned_entry(db, conversation, request.entry_id)
        if source is None or source.state != "READY":
            raise crud.ConversationConflict("原回答已不可重新回答，请刷新后重试。")
        loop_actions = source.command_json.get("loop_actions")
        if not isinstance(loop_actions, dict) or loop_actions.get("read_only") is not True:
            raise crud.ConversationConflict("只有只读回答可以重新回答。")
        payload: dict[str, object] = {
            "operation": "reanswer",
            "source_entry_id": source.public_id,
            "mode": request.mode,
        }
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload=payload,
            text="",
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        entry.command_json = {**entry.command_json, "reanswer_source": source.public_id}
        _inherit_question(entry, source)
        crud.save(db, conversation, entry, lease_version=lease_version)
        tasks = crud.candidates(db, conversation)
        return await self._process_loop_entry(
            db,
            conversation,
            entry,
            lease_version=lease_version,
            authorization=authorization,
            on_step=None,
            text=_effective_text(source),
            tasks=tasks,
            allow_write=False,
            mode=request.mode,
        )

    def create_metric_request(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        conversation_id: str,
        entry_id: str,
        action_id: str,
    ) -> AssistantMetricRequest:
        from app.services.assistant.metric_requests import create_from_action

        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.owned_entry(db, conversation, entry_id)
        if entry is None:
            raise crud.ConversationConflict("这条回答已不可用，请刷新后重试。")
        try:
            return create_from_action(db, team_id=team_id, user_id=user_id, entry=entry, action_id=action_id)
        except ValueError as exc:
            raise crud.ConversationConflict(str(exc)) from exc

    def stop_entry(self, db: Session, *, team_id: int, user_id: int, conversation_id: str, entry_id: str) -> bool:
        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.owned_entry(db, conversation, entry_id)
        if entry is None or entry.state not in {"ROUTING", "ROUTED"}:
            return False
        _LOOP_STOP_REQUESTS.add(entry.public_id)
        return True

    def entry_trace(
        self, db: Session, *, team_id: int, user_id: int, conversation_id: str, entry_id: str
    ) -> EntryTrace:
        """The stored trace of one of the owner's entries; another owner's entry reads as nonexistent."""

        from app.services.assistant.trace import build_entry_trace

        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.owned_entry(db, conversation, entry_id)
        if entry is None:
            raise crud.ConversationNotFound("这条回答不存在或已被删除，请刷新后重试。")
        return build_entry_trace(entry)

    async def _process_root_entry(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        on_step: StepCallback | None = None,
    ) -> ConversationReply:
        stored = entry.command_json.get("root_deadline")
        deadline = (
            datetime.fromisoformat(stored)
            if isinstance(stored, str)
            else entry.created_time + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
        )
        if not isinstance(stored, str):
            entry.command_json = {**entry.command_json, "root_deadline": deadline.isoformat()}
        token = bind_absolute_attempt_deadline(deadline)
        try:
            return await self._process_root_attempt(
                db, conversation, entry, lease_version=lease_version, authorization=authorization, on_step=on_step
            )
        finally:
            reset_attempt_deadline(token)

    async def _process_root_attempt(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        on_step: StepCallback | None = None,
    ) -> ConversationReply:
        if entry.state == "ROUTING":
            remaining = attempt_budget_remaining()
            if remaining is not None and remaining <= 0 and not self._resumes_stored_nomination(entry):
                # A stored nomination is resumed below and starts its own budget, so an expired loop
                # budget must not fail the entry before the task it already opened gets its turn.
                return self._finish_root_failure(
                    db,
                    conversation,
                    entry,
                    AssistantLLMError("模型服务响应超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT),
                    lease_version=lease_version,
                )
            tasks = crud.candidates(db, conversation)
            recent = self.read(
                db, team_id=conversation.team_id, user_id=conversation.user_id, conversation_id=conversation.public_id
            ).messages[-12:]
            recent_messages = [{"role": message.role, "text": message.text[:2000]} for message in recent]
            try:
                attachments = _stored_attachments(entry.command_json.get("attachments"))
                if attachments and not isinstance(entry.command_json.get("vision_extract"), str):
                    vision_extract = await self.vision_extractor.extract(
                        db,
                        team_id=conversation.team_id,
                        user_id=conversation.user_id,
                        attachments=attachments,
                        user_text=entry.user_text,
                    )
                    effective_text = compose_multimodal_text(entry.user_text, vision_extract)
                    entry.command_json = {
                        **entry.command_json,
                        "vision_extract": vision_extract,
                        "effective_text": effective_text,
                    }
                    crud.save(db, conversation, entry, lease_version=lease_version)
                effective_text = _effective_text(entry)
                explicit_action = _stored_explicit_action(entry.command_json.get("explicit_action"))
                if explicit_action is not None:
                    decision = _explicit_action_decision(explicit_action)
                elif self._loop_runner is not None:
                    return await self._process_loop_entry(
                        db,
                        conversation,
                        entry,
                        lease_version=lease_version,
                        authorization=authorization,
                        on_step=on_step,
                        text=effective_text,
                        tasks=tasks,
                    )
                else:
                    decision = await self._classify_root(
                        db,
                        conversation,
                        entry,
                        lease_version=lease_version,
                        text=effective_text,
                        tasks=tasks,
                        recent_messages=recent_messages,
                    )
                    plan = decision.semantic_plan
                    if (
                        decision.task_relation == "CONTINUE_TASK"
                        and decision.boundary == "CONTINUE"
                        and decision.target_task_public_id is None
                        and decision.route in {"WORKFLOW", "CLARIFY"}
                        and min(decision.confidence, plan.confidence) >= 0.8
                        and plan.speech_act == "PROVIDE_SUPPLEMENT"
                        and plan.business_object == "CUSTOMER_ACTIVITY"
                        and plan.operation == "CREATE"
                        and plan.customer_reference
                    ):
                        referenced = crud.referenced_candidates(
                            db, conversation, customer_reference=plan.customer_reference
                        )
                        if referenced:
                            tasks = referenced
                            decision = await self._classify_root(
                                db,
                                conversation,
                                entry,
                                lease_version=lease_version,
                                text=effective_text,
                                tasks=tasks,
                                recent_messages=recent_messages,
                            )
            except crud.ConversationConflict:
                raise
            except AssistantLLMError as exc:
                return self._finish_root_failure(db, conversation, entry, exc, lease_version=lease_version)
            except Exception as exc:
                return self._finish_root_failure(
                    db,
                    conversation,
                    entry,
                    AssistantLLMError("处理失败", code=AssistantFailureCode.INTERNAL_ERROR, cause=exc),
                    lease_version=lease_version,
                )
            entry.decision_json = decision.model_dump(mode="json")
            entry.command_json = {**entry.command_json, "route_candidate_ids": [task.public_id for task in tasks]}
            entry.state = "ROUTED"
            crud.save(db, conversation, entry, lease_version=lease_version)
        return await self._route(
            db, conversation, entry, lease_version=lease_version, authorization=authorization, on_step=on_step
        )

    async def _process_loop_entry(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        on_step: StepCallback | None,
        text: str,
        tasks: list[AssistantTask],
        allow_write: bool = True,
        mode: str = "answer",
    ) -> ConversationReply:
        """3.0 entry: the session-aware loop. A write the model nominates opens its own task here; the old
        root classifier only serves callers built without a loop runner."""

        team_id, user_id = conversation.team_id, conversation.user_id
        # Permissions are resolved first and never read a preference: a preference only shapes wording and defaults.
        permission_codes = frozenset(self._user_permission_codes(db, team_id=team_id, user_id=user_id))
        preferences = loop_context.build_loop_user_preferences(db, team_id=team_id, user_id=user_id)
        wait = self._current_wait(db, conversation, tasks)
        # A nomination the server already accepted is durable on the entry. A lease-recovered re-run must
        # not ask the model again: a different answer this time would strand the task the first run opened.
        resumed = allow_write and self._resumes_stored_nomination(entry)
        if resumed:
            stored = cast("dict[str, object]", entry.command_json.get("write_nomination"))
            result = LoopResult(
                kind="answer" if stored.get("kind") == "answer" else "nominate_write",
                write_nomination={"capability": str(stored.get("capability") or "")},
                read_only=False,
            )
        else:
            try:
                result = await self._loop.run(
                    db,
                    team_id=team_id,
                    user_id=user_id,
                    conversation_id=conversation.id,
                    question=text,
                    permission_codes=permission_codes,
                    authorization=authorization,
                    wait=wait,
                    entry_public_id=entry.public_id,
                    mode=mode,
                    records=_stored_records(entry),
                    preferences=preferences,
                    conventions=loop_context.build_loop_team_conventions(db, team_id=team_id),
                    on_step=on_step,
                    stop_check=self._loop_stop_check(db, conversation, entry),
                    allow_write=allow_write,
                )
            finally:
                _LOOP_STOP_REQUESTS.discard(entry.public_id)
            self._record_loop_outcome(entry, result)
        if result.kind == "ask":
            settled = await self._settle_by_preference(
                db,
                conversation,
                entry,
                result=result,
                preferences=preferences,
                lease_version=lease_version,
                authorization=authorization,
            )
            if settled is not None:
                return settled
        if result.write_nomination is not None:
            # A write nomination (or an answer carrying one) opens its own task and signs its card here;
            # an answer that came with it keeps its own message (ADR 0011 §4: answer first, then the card).
            return await self._open_nominated_write(
                db,
                conversation,
                entry,
                result=result,
                lease_version=lease_version,
                allow_write=allow_write,
                permission_codes=permission_codes,
                resumed=resumed,
            )
        if result.kind == "answer_wait":
            if wait is not None and (result.wait_answer or {}).get("target_wait_id") != wait.task_public_id:
                return self._ask_wait_assignment(db, conversation, entry, text=text, lease_version=lease_version)
            return await self._answer_wait(
                db,
                conversation,
                entry,
                lease_version=lease_version,
                authorization=authorization,
                result=result,
                text=text,
                wait=wait,
            )
        return self._finish_loop_result(db, conversation, entry, result, lease_version=lease_version)

    @staticmethod
    def _record_loop_outcome(entry: AssistantConversationEntry, result: object) -> None:
        """Every loop result leaves its trace and outcome on the entry, whichever path goes on to finish it."""

        assert isinstance(result, LoopResult)
        stored = entry.command_json if isinstance(entry.command_json, dict) else {}
        trace = [step.model_dump(mode="json") for step in result.trace]
        previous = stored.get("loop_trace")
        if isinstance(previous, list) and previous and previous != trace:
            # A second loop run on the same entry (a re-answer) keeps the first one.
            stored = crud.archive_loop_trace(stored)
        entry.command_json = {
            **stored,
            "loop_trace": trace,
            "loop_outcome": {"kind": result.kind, "reason": result.outcome_reason or None},
        }

    def _current_wait(
        self, db: Session, conversation: AssistantConversation, tasks: list[AssistantTask]
    ) -> WaitContext | None:
        from app.services.assistant.loop.contracts import WaitContext

        focused = crud.owned_task(db, conversation, conversation.focused_task_public_id)
        ordered = [focused, *tasks] if focused is not None else list(tasks)
        seen: set[int] = set()
        for task in ordered:
            if task.id in seen:
                continue
            seen.add(task.id)
            if task.status != "ACTIVE":
                continue
            waiting = load_waiting(task)
            if waiting is None:
                continue
            draft = load_draft(task)
            return WaitContext(
                task_public_id=task.public_id,
                task_kind=task.task_kind,
                waiting=waiting,
                customer_name=(draft.customer.value or None) if draft.customer.value else None,
            )
        return None

    async def _settle_by_preference(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        result: LoopResult,
        preferences: LoopUserPreferences,
        lease_version: int,
        authorization: str | None,
    ) -> ConversationReply | None:
        """ADR 0011 §3: a registered ambiguity the owner gave a default meaning is answered without a card.

        It runs the same deterministic execution a click runs. When that fails the ordinary card stays
        answerable, so the question is never lost. A threshold ask is never settled here.
        """

        from app.services.agent.bi.orchestrator import BIActionValidationError, validate_issued_clarification
        from app.services.assistant.loop.runner import reanswer_actions

        target = _preference_target(result, preferences)
        if target is None:
            return None
        record, option, candidate = target
        try:
            validate_issued_clarification(
                record,
                value=option.value,
                conversation_id=conversation.id,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
            )
        except BIActionValidationError:
            return None
        started = monotonic()
        try:
            orchestration = await self._run_clarification(
                db, conversation, record=record, option=option, authorization=authorization
            )
        except Exception as exc:
            db.rollback()
            logger.warning(
                "assistant preference caliber execution failed: entry=%s error_type=%s",
                entry.public_id,
                type(exc).__name__,
            )
            return None
        elapsed_ms = int((monotonic() - started) * 1000)
        term = AMBIGUITY_REGISTRY[record.ambiguity_key].term
        label = candidate.label
        caliber = f"「{term}」＝「{label}」"
        trace = list(result.trace)
        if trace and trace[-1].status == "WAITING":
            # The card the owner never saw is recorded as skipped, not as something still waiting for them.
            trace[-1] = trace[-1].model_copy(update={"status": "SKIPPED", "description": caliber})
        trace.append(
            LoopTraceStep(
                step=len(trace) + 1,
                title=_PREFERENCE_CALIBER_TITLE,
                status="COMPLETED",
                description=caliber,
                elapsed_ms=elapsed_ms,
                tool_ms=elapsed_ms,
            )
        )
        # The whole trace goes through the same projection as every other step, so the block and the record
        # stay one source: the waiting step now reads as skipped, and the preference step is added.
        loop_steps: list[dict[str, object]] = [
            process_item_from_trace_step(step).model_dump(mode="json") for step in trace
        ]
        summary, elapsed = _process_summary([*loop_steps, *orchestration.process_steps])
        settled = _settled_clarification(record, value=option.value, preference_default=True)
        return self._finish_bi_orchestration(
            db,
            conversation,
            entry,
            orchestration,
            lease_version=lease_version,
            lead=_BiLead(
                text=f"按你的偏好，「{term}」按「{label}」计算；可以在下方核对。",
                steps=loop_steps,
                command={
                    "bi_clarification": settled,
                    "loop_actions": {
                        **result.loop_actions,
                        "read_only": True,
                        "bi_clarification": settled,
                        # A read-only answer like any other: the action row appears with it (ADR 0013 §4).
                        "suggested_actions": [
                            action.model_dump(mode="json") for action in reanswer_actions(entry.public_id)
                        ],
                        "text_mentions": [],
                    },
                    "loop_trace": [step.model_dump(mode="json") for step in trace],
                    "loop_outcome": {"kind": "answer", "reason": None},
                    "process_title": _PROCESS_TITLE,
                    "process_summary": summary,
                    "process_elapsed_ms": elapsed,
                },
            ),
        )

    @staticmethod
    def _resumes_stored_nomination(entry: AssistantConversationEntry) -> bool:
        """Whether an earlier attempt of this entry already got a nomination accepted and no turn yet exists."""

        return entry.turn_public_id is None and isinstance(entry.command_json.get("write_nomination"), dict)

    def _loop_stop_check(
        self, db: Session, conversation: AssistantConversation, entry: AssistantConversationEntry
    ) -> Callable[[], bool] | None:
        del db, conversation
        return lambda: entry.public_id in _LOOP_STOP_REQUESTS

    def _loop_result_command(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        result: LoopResult,
    ) -> tuple[dict[str, object], str]:
        """The stored command and reply text of one loop result; shared by the plain and the merged finish."""

        from app.services.assistant.loop.composer import compose_text_block

        # Results built outside the loop (the threshold selection) reach the store only through here.
        self._record_loop_outcome(entry, result)
        blocks = list(result.blocks)
        if not blocks and result.text:
            blocks = [compose_text_block(result.text)]
        serialized_blocks: list[dict[str, object]] = []
        text_mentions: list[dict[str, object]] = []
        for block in blocks:
            payload = block.model_dump(mode="json")
            raw_mentions = payload.pop("entity_mentions", None)
            if isinstance(raw_mentions, list):
                text_mentions.extend(item for item in raw_mentions if isinstance(item, dict))
            serialized_blocks.append(payload)
        process_steps = list(result.process_steps)
        if not process_steps:
            process_steps = [
                {"key": "loop_1", "title": "理解问题", "status": "COMPLETED", "elapsed_ms": 0, "clipped": False}
            ]
        process_summary, elapsed_ms = _process_summary(process_steps)
        query_ui: dict[str, object] = {
            "blocks": serialized_blocks,
            "suggested_actions": [],
            "route": "CLARIFY" if result.kind == "ask" else "QUERY",
            "analysis_context_chips": [],
        }
        command: dict[str, object] = {
            **entry.command_json,
            "query_ui": query_ui,
            "process_steps": process_steps,
            "loop_outcome": {"kind": result.kind, "reason": result.outcome_reason or None},
            "process_title": _PROCESS_TITLE,
            "process_summary": process_summary,
            "process_elapsed_ms": elapsed_ms,
            "links": list(result.links),
            "loop_actions": {
                **result.loop_actions,
                "read_only": result.read_only,
                "suggested_actions": [action.model_dump(mode="json") for action in result.suggested_actions],
                "text_mentions": text_mentions,
            },
        }
        if result.clarification is not None:
            command["loop_clarification"] = result.clarification
            query_ui["clarification_expires_at"] = result.clarification.get("expires_at")
        bi_record = result.loop_actions.get("bi_clarification")
        if isinstance(bi_record, dict):
            command["bi_clarification"] = bi_record
            query_ui["clarification_expires_at"] = bi_record.get("expires_at")
        if result.kind == "cannot_answer" and result.outcome_reason in UNCOVERED_REASONS:
            # The copy already tells the owner this was noted; the row is what makes that true.
            from app.services.assistant.uncovered_questions import record_uncovered_question

            record_uncovered_question(
                db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                conversation_id=conversation.id,
                entry_public_id=entry.public_id,
                reason=str(result.outcome_reason),
                detail=result.outcome_detail,
            )
        return command, (result.text or "已处理。")

    def _finish_loop_result(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        result: object,
        *,
        lease_version: int,
    ) -> ConversationReply:
        assert isinstance(result, LoopResult)
        command, text = self._loop_result_command(db, conversation, entry, result)
        entry.command_json = command
        return self._finish_message(
            db,
            conversation,
            entry,
            text,
            lease_version=lease_version,
            reply_category=None,
        )

    async def _open_nominated_write(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        result: LoopResult,
        lease_version: int,
        allow_write: bool,
        permission_codes: frozenset[str],
        resumed: bool = False,
    ) -> ConversationReply:
        """Server decision on a write nomination: open one task, ask for its card, never write here.

        The capability key came from the model and is checked here again against the role catalogue, so the
        decision never depends on the loop having done it. A sentence that also answered keeps its read-only
        answer on this entry; the new task's first wait is projected into that same message (one display
        slot, one interaction). ``resumed`` means an earlier attempt already stored this nomination on the
        entry: its answer is on disk too, and only the task and its first turn are (re)created.
        """

        from app.services.assistant.failure_contract import (
            ATTEMPT_DEADLINE_SECONDS,
            bind_absolute_attempt_deadline,
        )
        from app.services.assistant.write_catalogue import allowed_keys, capability_for

        nomination = result.write_nomination or {}
        key = str(nomination.get("capability") or "").strip()
        capability = capability_for(key)
        if capability is None or not allow_write:
            return self._finish_message(
                db,
                conversation,
                entry,
                "这句话我没有识别成可以在这里记录的写入；可以换个说法，或到对应业务页面处理。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        if key not in allowed_keys(permission_codes):
            return self._finish_message(
                db,
                conversation,
                entry,
                "你没有新建这项记录的权限；这次没有开任务，也没有写入。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        merged = entry.command_json.get("write_merge") is True if resumed else bool((result.text or "").strip())
        text = (entry.reply_text or "") if resumed else ""
        if merged and not resumed:
            # Keep this entry's own answer and steps; the card is merged into the same message later.
            command, text = self._loop_result_command(db, conversation, entry, result)
            command = {
                **command,
                "query_ui": {**cast("dict[str, object]", command["query_ui"]), "write_merge": True},
                "write_capability": key,
                "write_merge": True,
                # With a card in the same message the follow-up questions are not offered (one main interaction).
                "loop_actions": {
                    **cast("dict[str, object]", command["loop_actions"]),
                    "suggested_actions": [
                        action
                        for action in cast(
                            "list[dict[str, object]]",
                            cast("dict[str, object]", command["loop_actions"])["suggested_actions"],
                        )
                        if action.get("type") != "ask_question"
                    ],
                },
            }
            entry.command_json = command
            entry.reply_text = text
        # ADR 0011 §2: the 180 s task flow starts when the nomination is accepted, not when the sentence
        # arrived, so the loop's own budget is never spent on organizing. The nomination itself is stored
        # with it, which is what lets a lease-recovered re-run reopen the same task instead of asking again;
        # such a re-run is the same acceptance, so it starts the task flow's budget afresh.
        deadline = business_now() + timedelta(seconds=ATTEMPT_DEADLINE_SECONDS)
        entry.command_json = {
            **entry.command_json,
            "root_deadline": deadline.isoformat(),
            **({} if resumed else {"write_nomination": {"kind": result.kind, "capability": key}}),
        }
        bind_absolute_attempt_deadline(deadline)
        crud.save(db, conversation, entry, lease_version=lease_version)  # lease fence before any task acceptance
        task = self._open_nominated_task(db, conversation, entry, capability=capability)
        if merged:
            entry.command_json = {
                **entry.command_json,
                "write_task_public_id": task.public_id,
                "query_ui": {
                    **cast("dict[str, object]", entry.command_json["query_ui"]),
                    "write_task_public_id": task.public_id,
                },
            }
        own_wait = load_waiting(task)
        if own_wait is not None:
            # The screenshot case: the task itself first asks whether this is a record or a profile.
            # With an answer on this entry the question's card is merged into that answer (one message,
            # one interaction); the answer text and its blocks stay as they are.
            return self._finish_message(
                db,
                conversation,
                entry,
                text if merged else own_wait.prompt,
                task,
                lease_version=lease_version,
                reply_category=None if merged else "needs_info",
            )
        if merged:
            # The reply message carries the nominated task from the start, so the read model and the Web
            # host can tell which answer this task's first card belongs to.
            entry.task_public_id = task.public_id
            entry.task_snapshot_json = task_view(task, db).model_dump(mode="json")
        return self._accept(
            db,
            conversation,
            entry,
            task,
            SubmitInputRequest(
                kind="text",
                text=_effective_text(entry),
                client_request_id=f"conv-turn-{entry.public_id}",
            ),
            lease_version=lease_version,
        )

    def _open_nominated_task(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        capability: object,
    ) -> AssistantTask:
        """Open (or reuse after a lease-recovered retry) the one task this entry nominated."""

        from app.services.assistant.intent import IntentVerdict, open_verdict_task

        kind = str(getattr(capability, "task_kind", "customer_activity"))
        needs_choice = bool(getattr(capability, "needs_choice", False))
        key = f"conv-create-{entry.public_id}"
        existing = crud.task_by_create_key(db, conversation, key)
        if existing is not None:
            return existing
        route = "intent_question" if needs_choice else ("activity" if kind == "customer_activity" else "entity")
        verdict = IntentVerdict(route=route, task_kind=kind)  # type: ignore[arg-type]
        task = open_verdict_task(
            db,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            key=key,
            goal=_effective_text(entry),
            verdict=verdict,
            conversation_id=conversation.id,
        )
        if load_authority(task).customer_public_id is None:
            mentioned_id = entry.command_json.get("mentioned_customer_public_id")
            mentioned = self._resolve_mentioned_customer(
                db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                public_id=mentioned_id if isinstance(mentioned_id, str) else None,
                require_write=True,
            )
            if mentioned is not None:
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        draft=TaskDraft(customer=DraftField(status="ACCEPTED", value=str(mentioned.account_name))),
                        authority=TaskAuthority(customer_public_id=str(mentioned.public_id)),
                        action_actor="SYSTEM",
                        action_name="bind_mentioned_customer",
                    ),
                ).task
                db.commit()
        return task

    def _ask_wait_assignment(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        text: str,
        lease_version: int,
    ) -> ConversationReply:
        prompt = "你是在回答上面的问题，还是另说一件事？"
        entry.reply_text = prompt
        entry.state = "CHOICE"
        entry.command_json = {
            **entry.command_json,
            "boundary_kind": "wait_assignment",
            "wait_assignment_text": text,
        }
        crud.save(
            db,
            conversation,
            entry,
            finish=True,
            pending_choice=entry.public_id,
            lease_version=lease_version,
        )
        return self._reply(db, conversation, entry)

    async def _answer_wait(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        result: object,
        text: str,
        wait: WaitContext | None,
    ) -> ConversationReply:
        from app.schemas.assistant_conversation import ActivityCorrection
        from app.services.assistant.loop.contracts import LoopResult

        del authorization

        assert isinstance(result, LoopResult)
        payload = result.wait_answer or {}
        if wait is None or payload.get("target_wait_id") != wait.task_public_id:
            return self._finish_message(
                db,
                conversation,
                entry,
                "这张卡的状态已变化，请按当前提示继续。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        task = crud.owned_task(db, conversation, wait.task_public_id)
        if task is None or task.status != "ACTIVE":
            return self._finish_message(
                db,
                conversation,
                entry,
                "这张卡的状态已变化，请按当前提示继续。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        waiting = load_waiting(task)
        if waiting is None:
            return self._finish_message(
                db,
                conversation,
                entry,
                "这张卡的状态已变化，请按当前提示继续。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        answer_kind = payload.get("answer_kind")
        if answer_kind == "confirm":
            return self._finish_message(
                db,
                conversation,
                entry,
                waiting.prompt,
                task,
                lease_version=lease_version,
                reply_category="needs_info",
            )
        if answer_kind == "correction":
            if waiting.type not in {"CONFIRMATION", "CONFIRMATION_EDIT"} or waiting.field != "activity_write":
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    waiting.prompt,
                    task,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            items: list[ActivityCorrection] = []
            raw_corrections = payload.get("corrections")
            if isinstance(raw_corrections, list) and raw_corrections:
                for item in raw_corrections[:6]:
                    if not isinstance(item, dict):
                        continue
                    quote = str(item.get("quote") or "")
                    field = str(item.get("field") or "")
                    if not quote.strip() or quote not in text or not field:
                        return self._finish_message(
                            db,
                            conversation,
                            entry,
                            waiting.prompt,
                            task,
                            lease_version=lease_version,
                            reply_category="needs_info",
                        )
                    items.append(
                        ActivityCorrection(
                            field=field,
                            new_value=cast("str | None", item.get("value")),
                            quote=quote,
                        )
                    )
            else:
                quote = str(payload.get("quote") or "")
                if not quote.strip() or quote not in text:
                    return self._finish_message(
                        db,
                        conversation,
                        entry,
                        waiting.prompt,
                        task,
                        lease_version=lease_version,
                        reply_category="needs_info",
                    )
                items.append(
                    ActivityCorrection(
                        field=str(payload.get("field") or "activity_write"),
                        new_value=cast("str | None", payload.get("value")),
                        quote=quote,
                    )
                )
            if not items:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    waiting.prompt,
                    task,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            entry.command_json = {
                **entry.command_json,
                "correction": items[0].model_dump(mode="json"),
                "corrections": [item.model_dump(mode="json") for item in items],
            }
            return self._accept(
                db,
                conversation,
                entry,
                task,
                SubmitInputRequest(
                    kind="text",
                    text=text,
                    client_request_id=f"conv-turn-{entry.public_id}",
                    action_id=waiting.action_id,
                    expected_version=waiting.expected_version,
                ),
                lease_version=lease_version,
            )
        if answer_kind == "field_value":
            value = str(payload.get("value") or "").strip()
            if not value:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    waiting.prompt,
                    task,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            return self._accept(
                db,
                conversation,
                entry,
                task,
                SubmitInputRequest(
                    kind="submit_field",
                    text=value,
                    client_request_id=f"conv-turn-{entry.public_id}",
                    action_id=waiting.action_id,
                    expected_version=waiting.expected_version,
                ),
                lease_version=lease_version,
            )
        if answer_kind == "supplement" and _text_is_supplement(text):
            allowed = waiting.type in {"FIELD", "OBJECT_SELECTION", "ACTIVITY_KIND", "ENTITY_FORM"} or (
                waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT"} and waiting.field == "activity_write"
            )
            if allowed:
                if waiting.type in {"CONFIRMATION", "CONFIRMATION_EDIT"} and _bare_confirmation(text):
                    return self._finish_message(
                        db,
                        conversation,
                        entry,
                        waiting.prompt,
                        task,
                        lease_version=lease_version,
                        reply_category="needs_info",
                    )
                target = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        require_no_active_turn=True,
                        clear_waiting=True,
                        clear_frozen_activity_command=True,
                        action_actor="USER",
                        action_name="supplement_activity_draft",
                    ),
                ).task
                db.commit()
                return self._accept(
                    db,
                    conversation,
                    entry,
                    target,
                    SubmitInputRequest(kind="text", text=text, client_request_id=f"conv-turn-{entry.public_id}"),
                    lease_version=lease_version,
                )
        return self._finish_message(
            db,
            conversation,
            entry,
            waiting.prompt,
            task,
            lease_version=lease_version,
            reply_category="needs_info",
        )

    async def _classify_root(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        text: str,
        tasks: list[AssistantTask],
        recent_messages: list[dict[str, str]],
    ) -> ConversationDecision:
        remaining = attempt_budget_remaining()
        if remaining is not None and remaining <= 0:
            self._close_root_stage(db, conversation, entry, ms=0, lease_version=lease_version)
            raise AssistantLLMError("模型服务响应超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
        stored_events = entry.command_json.get("root_stages")
        events = list(stored_events) if isinstance(stored_events, list) else []
        events.append({"stage": "route", "phase": "start"})
        entry.command_json = {**entry.command_json, "root_stages": events}
        crud.save(db, conversation, entry, lease_version=lease_version)
        started = monotonic()
        try:
            has_active_write_waiting = any(load_waiting(task) is not None for task in tasks)
            latest_bi_ctx = None if has_active_write_waiting else self._latest_analysis_context(db, conversation)
            classify_kwargs: dict[str, object] = {
                "team_id": conversation.team_id,
                # Routing reads the opening; a long transcript is organized in segments later.
                "text": text[:SINGLE_CALL_LIMIT],
                "tasks": self._root_context(tasks),
                "focused_task_public_id": conversation.focused_task_public_id,
                "recent_messages": recent_messages,
            }
            if "analysis_context" in inspect.signature(self.classifier.classify).parameters:
                classify_kwargs["analysis_context"] = (
                    latest_bi_ctx.to_router_summary() if latest_bi_ctx is not None else None
                )
            decision = await self.classifier.classify(db, **classify_kwargs)  # type: ignore[arg-type]
            remaining = attempt_budget_remaining()
            if remaining is not None and remaining <= 0:
                raise AssistantLLMError("模型服务响应超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
            done = {"stage": "route", "phase": "done", "ms": int((monotonic() - started) * 1000)}
            entry.command_json = {**entry.command_json, "root_stages": [*events, done]}
            crud.save(db, conversation, entry, lease_version=lease_version)
            return decision
        except crud.ConversationConflict:
            raise
        except AssistantLLMError:
            self._close_root_stage(
                db,
                conversation,
                entry,
                ms=int((monotonic() - started) * 1000),
                lease_version=lease_version,
            )
            raise
        except Exception as exc:
            self._close_root_stage(
                db,
                conversation,
                entry,
                ms=int((monotonic() - started) * 1000),
                lease_version=lease_version,
            )
            raise AssistantLLMError("处理失败", code=AssistantFailureCode.INTERNAL_ERROR, cause=exc) from exc

    @staticmethod
    def _close_root_stage(
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        ms: int,
        lease_version: int,
    ) -> None:
        """Record the failed route stage so a retry replays why the attempt stopped."""

        events = entry.command_json.get("root_stages")
        stored = list(events) if isinstance(events, list) else []
        if stored and stored[-1].get("phase") == "failed":
            return
        entry.command_json = {
            **entry.command_json,
            "root_stages": [*stored, {"stage": "route", "phase": "failed", "ms": ms}],
        }
        crud.save(db, conversation, entry, lease_version=lease_version)

    def _finish_root_failure(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        exc: AssistantLLMError,
        *,
        lease_version: int,
    ) -> ConversationReply:
        code = root_failure_code(exc.code)
        logger.warning(
            "assistant root model failure: entry=%s code=%s error_type=%s",
            entry.public_id,
            code.value,
            type(exc.cause).__name__ if exc.cause is not None else type(exc).__name__,
        )
        entry.reply_text = (
            str(exc) if isinstance(exc, VisionUnsupportedError) else root_failure_presentation(code).message
        )
        entry.error_code = code.value
        entry.error_retryable = root_failure_retryable(code)
        entry.state = "READY"
        crud.save(db, conversation, entry, finish=True, lease_version=lease_version)
        return self._reply(db, conversation, entry)

    @staticmethod
    def _root_context(tasks: list[AssistantTask]) -> list[dict[str, object]]:
        context: list[dict[str, object]] = []
        for task in tasks:
            draft = load_draft(task)
            wait = load_waiting(task)
            context.append(
                {
                    "public_id": task.public_id,
                    "goal": task.goal[:2000],
                    "customer": draft.customer.value,
                    "status": task.status,
                    "activity_written": any(r.get("kind") == "customer_activity" for r in task.committed_json or []),
                    "waiting": wait.model_dump(mode="json", include={"type", "field", "prompt"}) if wait else None,
                }
            )
        return context

    async def _route(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        on_step: StepCallback | None = None,
    ) -> ConversationReply:
        decision = ConversationDecision.model_validate(entry.decision_json)
        if entry.task_public_id and isinstance(entry.command_json.get("prepared_input"), dict):
            task = crud.owned_task(db, conversation, entry.task_public_id)
            if task is None:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    not_written("原沟通已不可用"),
                    lease_version=lease_version,
                    reply_category="cannot_handle",
                )
            return self._accept(
                db,
                conversation,
                entry,
                task,
                SubmitInputRequest.model_validate(entry.command_json["prepared_input"]),
                lease_version=lease_version,
            )
        plan = decision.semantic_plan
        explicit_action = _stored_explicit_action(entry.command_json.get("explicit_action"))
        if explicit_action is not None:
            verdict = verdict_for_explicit_action(explicit_action)
        else:
            supplemented = self._route_entity_text(db, conversation, entry, decision, lease_version=lease_version)
            if supplemented is not None:
                return supplemented
            verdict = judge_intent(
                plan,
                decision.confidence,
                has_attachments=bool(_stored_attachments(entry.command_json.get("attachments"))),
            )
        if verdict.route == "refuse":
            return self._finish_message(
                db,
                conversation,
                entry,
                verdict.message,
                lease_version=lease_version,
                links=verdict.links,
                reply_category=verdict.reply_category,
            )
        if verdict.route == "bi_analytics":
            waiting_target = (
                crud.owned_task(db, conversation, decision.target_task_public_id)
                if decision.field_answer and decision.target_task_public_id
                else None
            )
            if waiting_target is None or load_waiting(waiting_target) is None:
                return await self._handle_bi_analytics(
                    db,
                    conversation,
                    entry,
                    lease_version=lease_version,
                    authorization=authorization,
                    on_step=on_step,
                )
        if verdict.route == "query":
            return await self._handle_query(
                db, conversation, entry, lease_version=lease_version, authorization=authorization
            )
        if verdict.route in {"entity", "intent_question"}:
            return self._create_entity_task(db, conversation, entry, verdict, lease_version=lease_version)
        target = crud.owned_task(db, conversation, decision.target_task_public_id)
        supplied_ids = entry.command_json.get("route_candidate_ids")
        if plan.speech_act == "CORRECT":
            from app.services.assistant.activity_edit import EDITABLE_ACTIVITY_FIELDS

            correction = decision.correction
            if target is not None and activity_commit_is_unknown(target):
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    ACTIVITY_COMMIT_UNKNOWN_MESSAGE,
                    target,
                    lease_version=lease_version,
                    reply_category="cannot_handle",
                )
            waiting = load_waiting(target) if target else None
            if (
                target is None
                or target.status != "ACTIVE"
                or target.active_turn_id is not None
                or not isinstance(supplied_ids, list)
                or target.public_id not in supplied_ids
                or decision.boundary != "CONTINUE"
                or decision.task_relation != "CONTINUE_TASK"
                or waiting is None
                or waiting.type not in {"CONFIRMATION", "CONFIRMATION_EDIT"}
                or waiting.field != "activity_write"
                or any(r.get("kind") == "customer_activity" for r in target.committed_json or [])
            ):
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    not_written("这项不能在这里修改"),
                    lease_version=lease_version,
                    reply_category="cannot_handle",
                )
            if decision.route == "CLARIFY" or correction is None:
                # "Not sure what to change" is not a refusal: keep the card and ask once.
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    CORRECTION_UNCLEAR_MESSAGE,
                    target,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            effective = _effective_text(entry)
            if not correction.quote.strip() or correction.quote not in effective:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    CORRECTION_UNCLEAR_MESSAGE,
                    target,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            if correction.field not in EDITABLE_ACTIVITY_FIELDS:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    not_written("这项不能在这里修改"),
                    target,
                    lease_version=lease_version,
                    reply_category="cannot_handle",
                )
            entry.command_json = {**entry.command_json, "correction": correction.model_dump(mode="json")}
            return self._accept(
                db,
                conversation,
                entry,
                target,
                SubmitInputRequest(
                    kind="text",
                    text=effective,
                    client_request_id=f"conv-turn-{entry.public_id}",
                    action_id=waiting.action_id,
                    expected_version=waiting.expected_version,
                ),
                lease_version=lease_version,
            )
        if decision.boundary != "NEW" and (
            target is None or not isinstance(supplied_ids, list) or decision.target_task_public_id not in supplied_ids
        ):
            return self._finish_message(
                db,
                conversation,
                entry,
                not_written("请说明要接回哪次客户沟通"),
                lease_version=lease_version,
                reply_category="needs_info",
            )
        if decision.boundary == "AMBIGUOUS" and target:
            name = load_draft(target).customer.value
            entry.reply_text = f"这句是接着刚才的{name}，还是另记一件？" if name else "这句是接着刚才，还是另记一件？"
            entry.state = "CHOICE"
            crud.save(db, conversation, entry, finish=True, pending_choice=entry.public_id, lease_version=lease_version)
            return self._reply(db, conversation, entry)
        if decision.route != "WORKFLOW":
            return self._finish_message(
                db,
                conversation,
                entry,
                not_written("请补充这次沟通的客户和要记录的内容"),
                lease_version=lease_version,
                reply_category="needs_info",
            )
        return self._dispatch(
            db,
            conversation,
            entry,
            target=target if decision.boundary == "CONTINUE" else None,
            lease_version=lease_version,
        )

    def _route_entity_text(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        decision: ConversationDecision,
        *,
        lease_version: int,
    ) -> ConversationReply | None:
        """D19: the open entity form takes the text first; else exactly one parked draft may resume."""

        from app.services.assistant.entity_tasks import is_defer_text

        plan = decision.semantic_plan
        text = _effective_text(entry)
        supplementing = plan.speech_act in {"PROVIDE_SUPPLEMENT", "CORRECT"}
        focused = crud.owned_task(db, conversation, decision.target_task_public_id) or crud.owned_task(
            db, conversation, conversation.focused_task_public_id
        )
        waiting = load_waiting(focused) if focused is not None else None
        if (
            focused is not None
            and waiting is not None
            and focused.status == "ACTIVE"
            and focused.task_kind != "customer_activity"
            and focused.active_turn_id is None
        ):
            if waiting.type == "ENTITY_FORM" and (supplementing or is_defer_text(text)):
                return self._accept_text(db, conversation, entry, focused, waiting, lease_version=lease_version)
            if (
                waiting.field == "customer"
                and waiting.type in {"FIELD", "OBJECT_SELECTION"}
                and (supplementing or decision.field_answer)
                and text.strip()
            ):
                # The reply to 「存到哪个客户」: the name it carries is looked up next (CRM-195).
                return self._accept_text(
                    db, conversation, entry, focused, waiting, kind="submit_field", lease_version=lease_version
                )
        if plan.speech_act != "PROVIDE_SUPPLEMENT" or (
            focused is not None and focused.status == "ACTIVE" and focused.task_kind == "customer_activity"
        ):
            return None
        drafts = crud.deferred_entity_tasks(db, conversation)
        kind = entity_kind_for(plan.business_object, "CREATE")
        if kind is not None:
            drafts = [task for task in drafts if task.task_kind == kind]
        named = [task for task in drafts if (name := _draft_customer(task)) and name in text]
        drafts = named or drafts
        if not drafts:
            return None
        if len(drafts) > 1:
            listed = "、".join(
                f"{_draft_customer(task) or '未定客户'}的{entity_capability(task.task_kind).task_label}"
                for task in drafts[:5]
            )
            return self._finish_message(
                db,
                conversation,
                entry,
                not_written(f"待补充里有几份草稿：{listed}。要补到哪一份？请先在「待补充」里打开它"),
                lease_version=lease_version,
                reply_category="needs_info",
            )
        task = drafts[0]
        parked = load_waiting(task)
        if task.active_turn_id is not None or parked is None:
            return None
        return self._accept_text(db, conversation, entry, task, parked, lease_version=lease_version)

    def _accept_text(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        task: AssistantTask,
        waiting: TaskWaiting,
        *,
        kind: Literal["text", "submit_field"] = "text",
        lease_version: int,
    ) -> ConversationReply:
        return self._accept(
            db,
            conversation,
            entry,
            task,
            SubmitInputRequest(
                kind=kind,
                text=_effective_text(entry),
                client_request_id=f"conv-turn-{entry.public_id}",
                action_id=waiting.action_id,
                expected_version=waiting.expected_version,
            ),
            lease_version=lease_version,
        )

    async def choose(
        self, db: Session, *, team_id: int, user_id: int, request: ConversationChoiceRequest
    ) -> ConversationReply:
        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        previous = crud.request_entry(db, conversation, request.client_request_id)
        source = crud.owned_entry(db, conversation, request.entry_id)
        if source is None or (
            previous is None and (source.public_id != conversation.pending_choice_id or source.state != "CHOICE")
        ):
            raise crud.ConversationConflict("这个选择已过期，请同步最新会话。")
        choice_payload: dict[str, object] = {
            "operation": "choice",
            "entry_id": request.entry_id,
            "choice": request.choice,
        }
        pointing = source.command_json.get("boundary_kind") == "wait_assignment"
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload=choice_payload,
            text=(
                ("回答上面的问题" if pointing else "接着刚才")
                if request.choice == "CONTINUE"
                else "算了，不记了"
                if request.choice == "CANCEL"
                else ("另说一件事" if pointing else "另记一件")
            ),
            expected_version=request.expected_version,
            choice_id=source.public_id,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        if request.choice == "CANCEL":
            return self._finish_message(
                db,
                conversation,
                entry,
                "当前这件已停下，之前的对话仍保留。",
                lease_version=lease_version,
                reply_category="cancelled",
            )
        if source.command_json.get("boundary_kind") == "wait_assignment":
            source_text = _effective_text(source)
            entry.command_json = {
                **entry.command_json,
                "text": source_text,
                "effective_text": source_text,
                "choice_payload": choice_payload,
                # The record context belongs to the sentence being re-judged, not to the answer itself.
                **{key: source.command_json[key] for key in _RECORD_CONTEXT_KEYS if key in source.command_json},
            }
            crud.save(db, conversation, entry, lease_version=lease_version)
            tasks = crud.candidates(db, conversation)
            return await self._process_loop_entry(
                db,
                conversation,
                entry,
                lease_version=lease_version,
                authorization=None,
                on_step=None,
                text=source_text,
                tasks=tasks,
                allow_write=request.choice == "NEW",
            )
        decision = ConversationDecision.model_validate(source.decision_json)
        target = crud.owned_task(db, conversation, decision.target_task_public_id)
        if request.choice == "CONTINUE" and target is None:
            return self._finish_message(
                db,
                conversation,
                entry,
                "原沟通状态已变化，请重新说明客户和沟通内容。",
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        source_text = _effective_text(source)
        entry.command_json = {
            **entry.command_json,
            "text": source_text,
            "effective_text": source_text,
            "choice_payload": choice_payload,
        }
        entry.decision_json = source.decision_json
        entry.state = "ROUTED"
        crud.save(db, conversation, entry, lease_version=lease_version)
        return self._dispatch(
            db,
            conversation,
            entry,
            target=target if request.choice == "CONTINUE" else None,
            lease_version=lease_version,
        )

    def _dispatch(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        target: AssistantTask | None,
        lease_version: int,
    ) -> ConversationReply:
        crud.save(db, conversation, entry, lease_version=lease_version)  # lease fence before any task acceptance
        text = str(entry.command_json.get("effective_text") or entry.command_json.get("text") or entry.user_text)
        if ConversationDecision.model_validate(entry.decision_json).resume_only:
            if target is None:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    not_written("请说明要接回哪次客户沟通"),
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
            waiting = load_waiting(target)
            return self._finish_message(
                db,
                conversation,
                entry,
                waiting.prompt if waiting else "已接回这次沟通；原记录保持不变，可以继续描述补充内容。",
                target,
                lease_version=lease_version,
                reply_category="needs_info",
            )
        if entry.task_public_id and isinstance(entry.command_json.get("prepared_input"), dict):
            prepared_task = crud.owned_task(db, conversation, entry.task_public_id)
            if prepared_task is None:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    not_written("原沟通已不可用"),
                    lease_version=lease_version,
                    reply_category="cannot_handle",
                )
            return self._accept(
                db,
                conversation,
                entry,
                prepared_task,
                SubmitInputRequest.model_validate(entry.command_json["prepared_input"]),
                lease_version=lease_version,
            )
        if target is not None and activity_commit_is_unknown(target):
            return self._finish_message(
                db,
                conversation,
                entry,
                ACTIVITY_COMMIT_UNKNOWN_MESSAGE,
                target,
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        if (
            target is None
            or target.status != "ACTIVE"
            or target.task_kind != "customer_activity"
            or any(r.get("kind") == "customer_activity" for r in target.committed_json or [])
        ):
            source = target
            target = accept_create(
                db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                key=f"conv-create-{entry.public_id}",
                goal=text,
                conversation_id=conversation.id,
            )
            if source and target.version == 0:
                authority = load_authority(source)
                draft = load_draft(source)
                if authority.customer_public_id and draft.customer.value:
                    from app.services.assistant.customer_resolution import resolve_customer_candidates_for_assistant

                    resolved = resolve_customer_candidates_for_assistant(
                        db,
                        team_id=conversation.team_id,
                        user_id=conversation.user_id,
                        customer_name=draft.customer.value,
                    )
                    if resolved.customer and resolved.customer.public_id == authority.customer_public_id:
                        target = apply_task_update(
                            db,
                            target,
                            TaskUpdate(
                                draft=TaskDraft(
                                    customer=DraftField(status="ACCEPTED", value=str(resolved.customer.account_name))
                                ),
                                authority=TaskAuthority(customer_public_id=str(resolved.customer.public_id)),
                                action_actor="SYSTEM",
                                action_name="inherit_conversation_customer",
                            ),
                        ).task
                        db.commit()
            if target.version == 0 and load_authority(target).customer_public_id is None:
                mentioned_id = entry.command_json.get("mentioned_customer_public_id")
                mentioned = self._resolve_mentioned_customer(
                    db,
                    team_id=conversation.team_id,
                    user_id=conversation.user_id,
                    public_id=mentioned_id if isinstance(mentioned_id, str) else None,
                    require_write=True,
                )
                if mentioned is not None:
                    target = apply_task_update(
                        db,
                        target,
                        TaskUpdate(
                            draft=TaskDraft(customer=DraftField(status="ACCEPTED", value=str(mentioned.account_name))),
                            authority=TaskAuthority(customer_public_id=str(mentioned.public_id)),
                            action_actor="SYSTEM",
                            action_name="bind_mentioned_customer",
                        ),
                    ).task
                    db.commit()
        waiting = load_waiting(target)
        if target.active_turn_id is not None:
            return self._finish_message(
                db,
                conversation,
                entry,
                "这次沟通仍在处理中，请同步后继续。",
                target,
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        decision = ConversationDecision.model_validate(entry.decision_json)
        from app.services.assistant.temporal_evidence import (
            is_temporal_choice_answer,
            is_temporal_supplement_candidate,
            temporal_supplement_target,
        )

        temporal_field_answer = (
            waiting is not None
            and (
                decision.field_answer
                or is_temporal_supplement_candidate(text)
                or is_temporal_choice_answer(load_draft(target), text)
            )
            and waiting.type == "FIELD"
            and (
                waiting.temporal_target is not None
                or waiting.field == "temporal_choice"
                or (waiting.field == "next_follow_time" and "temporal_evidence" in load_draft(target).content_json)
            )
        )
        temporal_correction = bool(
            waiting is not None
            and waiting.type == "CONFIRMATION"
            and waiting.field == "activity_write"
            and decision.semantic_plan.speech_act == "PROVIDE_SUPPLEMENT"
            and is_temporal_supplement_candidate(text)
            and temporal_supplement_target(load_draft(target)) is not None
        )
        if (
            waiting is not None
            and not temporal_correction
            and not temporal_field_answer
            and not (waiting.type == "FIELD" and decision.field_answer)
        ):
            if decision.semantic_plan.speech_act == "PROVIDE_SUPPLEMENT" and (
                waiting.type in {"FIELD", "OBJECT_SELECTION", "ACTIVITY_KIND"}
                or (waiting.type == "CONFIRMATION" and waiting.field == "activity_write")
            ):
                target = apply_task_update(
                    db,
                    target,
                    TaskUpdate(
                        require_no_active_turn=True,
                        clear_waiting=True,
                        clear_frozen_activity_command=True,
                        action_actor="USER",
                        action_name="supplement_activity_draft",
                    ),
                ).task
                db.commit()
                waiting = None
            else:
                return self._finish_message(
                    db,
                    conversation,
                    entry,
                    waiting.prompt,
                    target,
                    lease_version=lease_version,
                    reply_category="needs_info",
                )
        payload = SubmitInputRequest(
            kind="text" if temporal_correction else "submit_field" if waiting else "text",
            text=text,
            client_request_id=f"conv-turn-{entry.public_id}",
            action_id=waiting.action_id if waiting else None,
            expected_version=waiting.expected_version if waiting else None,
        )
        return self._accept(db, conversation, entry, target, payload, lease_version=lease_version)

    def _create_entity_task(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        verdict: IntentVerdict,
        *,
        lease_version: int,
    ) -> ConversationReply:
        """One record = one task; an unsure create first asks entity-vs-activity on that task."""

        task = open_verdict_task(
            db,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            key=f"conv-create-{entry.public_id}",
            goal=_effective_text(entry),
            verdict=verdict,
            conversation_id=conversation.id,
        )
        if verdict.route == "intent_question":
            waiting = load_waiting(task)
            prompt = waiting.prompt if waiting is not None else "已按你的选择继续处理。"
            return self._finish_message(
                db, conversation, entry, prompt, task, lease_version=lease_version, reply_category="needs_info"
            )
        if load_authority(task).customer_public_id is None:
            mentioned_id = entry.command_json.get("mentioned_customer_public_id")
            mentioned = self._resolve_mentioned_customer(
                db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                public_id=mentioned_id if isinstance(mentioned_id, str) else None,
                require_write=True,
            )
            if mentioned is not None:
                task = apply_task_update(
                    db,
                    task,
                    TaskUpdate(
                        draft=TaskDraft(customer=DraftField(status="ACCEPTED", value=str(mentioned.account_name))),
                        authority=TaskAuthority(customer_public_id=str(mentioned.public_id)),
                        action_actor="SYSTEM",
                        action_name="bind_mentioned_customer",
                    ),
                ).task
                db.commit()
        return self._accept(
            db,
            conversation,
            entry,
            task,
            SubmitInputRequest(
                kind="text", text=_effective_text(entry), client_request_id=f"conv-turn-{entry.public_id}"
            ),
            lease_version=lease_version,
        )

    def _accept(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        task: AssistantTask,
        payload: SubmitInputRequest,
        *,
        lease_version: int,
    ) -> ConversationReply:
        entry.task_public_id = task.public_id
        entry.command_json = {
            **entry.command_json,
            "action_id": payload.action_id,
            "task_version": payload.expected_version,
            "prepared_input": payload.model_dump(mode="json"),
        }
        crud.save(db, conversation, entry, focus=task.public_id, lease_version=lease_version)
        try:
            turn, _ = accept_submit(
                db,
                task=task,
                key=payload.client_request_id,
                input_data=payload.turn_input(),
                action_id=payload.action_id,
                expected_version=payload.expected_version,
                prepared_metadata={
                    key: entry.command_json[key]
                    for key in ("correction", "corrections", "root_deadline", "root_stages")
                    if key in entry.command_json
                },
            )
        except (AssistantRequestConflict, AssistantStateConflict):
            db.refresh(task)
            return self._finish_message(
                db,
                conversation,
                entry,
                "这张卡片状态已变化，请按当前提示继续；这次没有新增写入。",
                task,
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        entry.turn_public_id = turn.public_id
        entry.state = "READY"
        crud.save(db, conversation, entry, finish=True, focus=task.public_id, lease_version=lease_version)
        return self._reply(db, conversation, entry)

    async def command(
        self, db: Session, *, team_id: int, user_id: int, request: ConversationCommandRequest
    ) -> ConversationReply:
        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        payload = request.input
        if payload.kind == "text":
            raise crud.ConversationConflict("普通文本必须先判断这次沟通的归属。")
        previous = crud.request_entry(db, conversation, payload.client_request_id)
        normalized = {
            "operation": "command",
            "task_public_id": request.task_public_id,
            **payload.model_dump(
                mode="json",
                exclude={"values", "form_revision", "choices", "suppress_week", "reason"},
            ),
            **{key: value for key, value in payload.turn_input().items() if key not in {"kind", "text", "choice"}},
        }
        if previous is None and request.task_public_id != conversation.focused_task_public_id:
            raise crud.ConversationConflict("这张卡片不是当前沟通，请先接回对应沟通。")
        task = crud.owned_task(db, conversation, request.task_public_id)
        if task is None:
            raise crud.ConversationConflict("这次沟通不存在。")
        from app.services.assistant.history import command_label

        label = command_label(
            payload,
            load_waiting(task),
            profile_proposals=load_authority(task).profile_proposals,
        )
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=payload.client_request_id,
            payload=normalized,
            text=label,
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        if "waiting_field" not in entry.command_json:
            current_wait = load_waiting(task)
            entry.command_json = {**entry.command_json, "waiting_field": current_wait.field if current_wait else None}
        prepared = payload.model_copy(update={"client_request_id": f"conv-turn-{entry.public_id}"})
        return self._accept(db, conversation, entry, task, prepared, lease_version=lease_version)

    async def resume(
        self, db: Session, *, team_id: int, user_id: int, conversation_id: str, authorization: str | None = None
    ) -> ConversationReply:
        """Resume only this owner's persisted request, using its original idempotency key."""
        conversation = self._conversation(db, team_id, user_id, conversation_id)
        entry = crud.owned_entry(db, conversation, conversation.busy_entry_id) if conversation.busy_entry_id else None
        if entry is None:
            return ConversationReply(
                conversation=self.read(db, team_id=team_id, user_id=user_id, conversation_id=conversation.public_id)
            )
        stored = entry.command_json
        common = {
            "client_request_id": entry.client_request_id,
            "expected_version": conversation.version,
            "conversation_id": conversation.public_id,
        }
        if stored.get("operation") == "text":
            text_payload: dict[str, object] = {**common, "text": entry.user_text}
            stored_records = stored.get("records")
            if isinstance(stored_records, list):
                text_payload["records"] = stored_records
            elif isinstance(stored.get("mentioned_customer_public_id"), str):
                text_payload["records"] = [
                    {"kind": "customer", "id": stored["mentioned_customer_public_id"], "source": "mention"}
                ]
            if isinstance(stored.get("attachments"), list):
                text_payload["attachments"] = stored["attachments"]
            if isinstance(stored.get("explicit_action"), str):
                text_payload["explicit_action"] = stored["explicit_action"]
            return await self.submit_text(
                db,
                team_id=team_id,
                user_id=user_id,
                request=ConversationTextRequest.model_validate(text_payload),
                authorization=authorization,
            )
        if stored.get("operation") == "pagination":
            return await self.paginate(
                db,
                team_id=team_id,
                user_id=user_id,
                request=ConversationPaginationRequest.model_validate({**common, "action_id": stored.get("action_id")}),
                authorization=authorization,
            )
        if stored.get("operation") == "choice":
            return await self.choose(
                db,
                team_id=team_id,
                user_id=user_id,
                request=ConversationChoiceRequest.model_validate(
                    {**common, "entry_id": stored.get("entry_id"), "choice": stored.get("choice")}
                ),
            )
        if stored.get("operation") == "command":
            payload = {key: value for key, value in stored.items() if key in SubmitInputRequest.model_fields}
            return await self.command(
                db,
                team_id=team_id,
                user_id=user_id,
                request=ConversationCommandRequest.model_validate(
                    {
                        "conversation_id": conversation.public_id,
                        "expected_version": conversation.version,
                        "task_public_id": stored.get("task_public_id"),
                        "input": payload,
                    }
                ),
            )
        if stored.get("operation") == "kind":
            return self.change_kind(
                db,
                team_id=team_id,
                user_id=user_id,
                request=ConversationKindRequest.model_validate(
                    {key: value for key, value in stored.items() if key != "operation"}
                ),
            )
        raise crud.ConversationConflict("上次发送暂时无法恢复，请保留当前对话并联系管理员。")

    def focus(self, db: Session, *, team_id: int, user_id: int, request: ConversationFocusRequest) -> ConversationReply:
        """Open one waiting task of this conversation: only focus moves; its current wait renders as the live card."""

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        task = crud.owned_task(db, conversation, request.task_public_id)
        if task is None or task.status != "ACTIVE" or task.waiting_type is None:
            raise crud.ConversationConflict("这张卡片已经处理完了，请刷新后重试。")
        crud.focus_task(db, conversation, task, expected_version=request.expected_version)
        return ConversationReply(
            conversation=self.read(db, team_id=team_id, user_id=user_id, conversation_id=conversation.public_id),
            submission=None,
        )

    def change_kind(
        self, db: Session, *, team_id: int, user_id: int, request: ConversationKindRequest
    ) -> ConversationReply:
        from app.services.assistant.history import KIND_LABELS
        from app.services.assistant.task_operations import reset_activity_kind
        from app.services.assistant.task_state import InvalidTaskTransitionError, TaskStateConflictError

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        previous = crud.request_entry(db, conversation, request.client_request_id)
        if previous is None and conversation.focused_task_public_id != request.task_public_id:
            raise crud.ConversationConflict("这张卡片不是当前沟通，请先接回对应沟通。")
        task = crud.owned_task(db, conversation, request.task_public_id)
        if task is None:
            raise crud.ConversationConflict("这次沟通不存在。")
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload={"operation": "kind", **request.model_dump(mode="json")},
            text=f"改为{KIND_LABELS[request.kind]}",
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        try:
            if task.version != request.task_version:
                raise TaskStateConflictError("卡片版本已变化")
            task = reset_activity_kind(db, task, request.kind)
        except (TaskStateConflictError, InvalidTaskTransitionError):
            db.rollback()
            db.refresh(task)
            return self._finish_message(
                db,
                conversation,
                entry,
                "这张卡片状态已变化，请按当前提示继续；这次没有新增写入。",
                task,
                lease_version=lease_version,
                reply_category="cannot_handle",
            )
        entry.task_public_id = task.public_id
        return self._finish_message(
            db,
            conversation,
            entry,
            f"已切换为{KIND_LABELS[request.kind]}，请重新描述这次沟通。",
            task,
            lease_version=lease_version,
            reply_category="needs_info",
        )

    async def paginate(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        request: ConversationPaginationRequest,
        authorization: str | None = None,
    ) -> ConversationReply:
        """Re-run a server-issued page of an earlier query: deterministic, no model call."""

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        spec = self._lookup_pagination_action(db, conversation, request.action_id)
        raw_query = spec.get("query") if spec is not None else None
        cursor = spec.get("cursor") if spec is not None else None
        result_set_id = spec.get("result_set_id") if spec is not None else None
        page = spec.get("page") if spec is not None else None
        if (
            not isinstance(raw_query, str)
            or not isinstance(result_set_id, str)
            or (cursor is not None and not isinstance(cursor, str))
            or not isinstance(page, int)
            or isinstance(page, bool)
        ):
            raise crud.ConversationConflict("该分页操作已失效，请重新查询。")
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload={"operation": "pagination", "action_id": request.action_id},
            text=f"查看第 {page} 页",
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        from app.services.agent.orchestrator.query_executor import QueryExecutionConfigurationError
        from app.services.agent.tools.base import AgentToolContext

        try:
            if not authorization:
                raise QueryExecutionConfigurationError("assistant pagination requires the caller's bearer credential")
            query = CRMQuerySpec.model_validate_json(raw_query).model_copy(update={"cursor": cursor})
            codes = self._user_permission_codes(db, team_id=conversation.team_id, user_id=conversation.user_id)
            result = await self._crm_query_spec_executor().execute(
                query,
                AgentToolContext(
                    db=db,
                    team_id=conversation.team_id,
                    user_id=conversation.user_id,
                    session_id=conversation.id,
                    authorization=authorization,
                    permission_codes=frozenset(codes),
                    deadline_at=monotonic() + self._query_budget_seconds(),
                ),
            )
            result = sign_query_results([result.model_copy(update={"result_set_id": result_set_id})])[0]
            composition = self._composer.compose_query_page(result, text=f"这是第 {page} 页结果。")
            page_block, actions = self._query_pagination(composition, [result])
        except Exception as exc:
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status=None
            )
        return self._finish_query(
            db,
            conversation,
            entry,
            composition,
            lease_version=lease_version,
            page_block=page_block,
            actions=actions,
            process_status=None,
        )

    async def refine(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        request: ConversationRefinementRequest,
        authorization: str | None = None,
    ) -> ConversationReply:
        """Deterministically execute a server-issued BI QueryRefinementAction without LLM calls."""

        from app.services.agent.bi.orchestrator import validate_issued_refinement
        from app.services.agent.tools.base import AgentToolContext

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        source_entry, record = self._lookup_bi_refinement(db, conversation, request.action_id)
        validated = validate_issued_refinement(
            record,
            conversation_id=conversation.id,
            team_id=team_id,
            user_id=user_id,
        )
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload={"operation": "bi_refinement", "action_id": request.action_id},
            text=validated.label,
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        if source_entry is not None:
            raw_actions = source_entry.command_json.get("refinement_actions")
            stored_actions = dict(raw_actions) if isinstance(raw_actions, dict) else {}
            consumed_record = validated.model_copy(update={"consumed_at": datetime.now(UTC).isoformat()})
            stored_actions[request.action_id] = consumed_record.model_dump(mode="json")
            source_entry.command_json = {**source_entry.command_json, "refinement_actions": stored_actions}
            db.commit()
        try:
            codes = self._user_permission_codes(db, team_id=conversation.team_id, user_id=conversation.user_id)
            tool_context = AgentToolContext(
                db=db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                session_id=conversation.id,
                authorization=authorization or "",
                permission_codes=frozenset(codes),
                deadline_at=monotonic() + self._query_budget_seconds(),
            )
            orchestration = await self._bi_orchestrator_instance().execute_spec(
                spec=validated.target_spec,
                tool_context=tool_context,
                conversation_id=conversation.id,
                previous_context=validated.base_context,
            )
        except Exception as exc:
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status="FAILED"
            )
        return self._finish_bi_orchestration(db, conversation, entry, orchestration, lease_version=lease_version)

    async def clarify(
        self,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        request: ConversationClarificationRequest,
        authorization: str | None = None,
    ) -> ConversationReply:
        """Deterministically execute a user-selected S5 BI clarification option and freeze the card."""

        from app.services.agent.bi.orchestrator import BIActionValidationError, validate_issued_clarification

        conversation = self._conversation(db, team_id, user_id, request.conversation_id)
        loop_source, loop_record = self._lookup_loop_clarification(db, conversation, request.submit_action_id)
        if loop_record is not None:
            return await self._execute_loop_clarification(
                db,
                conversation,
                request=request,
                source_entry=loop_source,
                record=loop_record,
                authorization=authorization,
            )
        source_entry, record = self._lookup_bi_clarification(db, conversation, request.submit_action_id)
        validated, option = validate_issued_clarification(
            record,
            value=request.value,
            conversation_id=conversation.id,
            team_id=team_id,
            user_id=user_id,
        )
        # A card the user moved past is history (read-only in the projection); its candidates are not consent.
        if source_entry is not None and crud.latest_replied_entry(db, conversation) not in (None, source_entry):
            raise BIActionValidationError("ACTION_EXPIRED", "该口径选择已过期，请重新提问。")
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload={
                "operation": "bi_clarification",
                "submit_action_id": request.submit_action_id,
                "value": request.value,
            },
            text=option.label,
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        if source_entry is not None:
            # The answer can be re-answered (ADR 0013 §4): it keeps the question the card asked.
            _inherit_question(entry, source_entry)
            crud.save(db, conversation, entry, lease_version=lease_version)
            updated_cmd = _settle_waiting_step(
                {
                    **source_entry.command_json,
                    "bi_clarification": _settled_clarification(validated, value=option.value),
                },
                f"已选：{option.label}",
            )
            raw_query_ui = updated_cmd.get("query_ui")
            if isinstance(raw_query_ui, dict):
                updated_cmd["query_ui"] = {
                    **raw_query_ui,
                    "clarification_frozen": True,
                    "clarification_selected_value": option.value,
                }
            source_entry.command_json = updated_cmd
            db.commit()
        return await self._execute_clarification(
            db,
            conversation,
            entry,
            record=validated,
            option=option,
            lease_version=lease_version,
            authorization=authorization,
        )

    def _lookup_loop_clarification(
        self, db: Session, conversation: AssistantConversation, submit_action_id: str
    ) -> tuple[AssistantConversationEntry | None, object | None]:
        from app.models.assistant_conversation import AssistantConversationEntry
        from app.services.assistant.loop.contracts import IssuedLoopClarification

        rows = (
            db.query(AssistantConversationEntry)
            .filter(
                AssistantConversationEntry.conversation_id == conversation.id,
                AssistantConversationEntry.team_id == conversation.team_id,
                AssistantConversationEntry.user_id == conversation.user_id,
            )
            .order_by(AssistantConversationEntry.id.desc())
            .limit(50)
            .all()
        )
        for row in rows:
            raw = row.command_json.get("loop_clarification")
            if not isinstance(raw, dict) or raw.get("submit_action_id") != submit_action_id:
                continue
            try:
                return row, IssuedLoopClarification.model_validate(raw, strict=False)
            except ValidationError:
                return row, None
        return None, None

    async def _execute_loop_clarification(
        self,
        db: Session,
        conversation: AssistantConversation,
        *,
        request: ConversationClarificationRequest,
        source_entry: AssistantConversationEntry | None,
        record: object,
        authorization: str | None,
    ) -> ConversationReply:
        from app.services.agent.data.contracts import MeasureResult
        from app.services.agent.data.tools import DataReadTools
        from app.services.agent.tools.base import AgentToolContext
        from app.services.agent.ui.schemas import RequestMetricRegistrationAction
        from app.services.assistant.loop.composer import compose_error, compose_measure_blocks, compose_text_block
        from app.services.assistant.loop.contracts import (
            AggregateCall,
            IssuedLoopClarification,
            LoopResult,
            LoopTraceStep,
        )
        from app.services.assistant.loop.runner import reanswer_actions
        from app.services.assistant.loop.tools import LoopToolExecutor, LoopToolResult, trace_call

        assert isinstance(record, IssuedLoopClarification)
        if source_entry is None:
            raise crud.ConversationConflict("这个口径选择已过期，请重新提问。")
        latest = crud.latest_replied_entry(db, conversation)
        if latest is not None and latest.id != source_entry.id:
            raise crud.ConversationConflict("这个口径选择已过期，请重新提问。")
        if record.consumed_at is not None:
            raise crud.ConversationConflict("这个口径选择已经处理过，请重新提问。")
        try:
            expires_at = datetime.fromisoformat(record.expires_at)
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=UTC)
        except ValueError as exc:
            raise crud.ConversationConflict("这个口径选择已过期，请重新提问。") from exc
        if expires_at <= datetime.now(UTC):
            raise crud.ConversationConflict("这个口径选择已过期，请重新提问。")
        try:
            index = int(request.value)
            if index < 0:
                raise IndexError(index)
            candidate = record.options[index]
        except (ValueError, IndexError) as exc:
            raise crud.ConversationConflict("这个门槛选项已失效，请重新选择。") from exc
        entry, execute, lease_version = crud.claim(
            db,
            conversation,
            key=request.client_request_id,
            payload={
                "operation": "loop_clarification",
                "submit_action_id": request.submit_action_id,
                "value": request.value,
            },
            text=candidate.label,
            expected_version=request.expected_version,
        )
        if not execute:
            return self._reply(db, conversation, entry)
        # Re-answering this answer re-asks the question behind the card, not the threshold the owner picked.
        _inherit_question(entry, source_entry)
        consumed = record.model_copy(
            update={
                "consumed_at": datetime.now(UTC).isoformat(),
                "selected_value": request.value,
            }
        )
        raw_query_ui = source_entry.command_json.get("query_ui")
        updated_query_ui = dict(raw_query_ui) if isinstance(raw_query_ui, dict) else {}
        updated_query_ui["clarification_frozen"] = True
        updated_query_ui["clarification_selected_value"] = request.value
        source_entry.command_json = _settle_waiting_step(
            {
                **source_entry.command_json,
                "loop_clarification": consumed.model_dump(mode="json"),
                "query_ui": updated_query_ui,
            },
            f"已选：{candidate.label}",
        )
        db.commit()

        query = record.query_template.model_copy(update={"threshold": candidate.threshold})
        codes = frozenset(self._user_permission_codes(db, team_id=conversation.team_id, user_id=conversation.user_id))
        deadline_at = monotonic() + 5
        tool_context = AgentToolContext(
            db=db,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            session_id=conversation.id,
            authorization=authorization or "",
            permission_codes=codes,
            deadline_at=deadline_at,
        )
        # The same executor the loop uses, so the chosen threshold is traced and audited like any other call.
        try:
            chosen = AggregateCall(tool="aggregate", query=query)
        except ValidationError:
            # A card issued before candidates were checked against the query contract cannot be computed.
            chosen = None
        executed = (
            await LoopToolExecutor(DataReadTools()).execute(chosen, tool_context, deadline_at=deadline_at)
            if chosen is not None
            else LoopToolResult(
                tool="aggregate",
                ok=False,
                error_code="QUERY_INVALID",
                error_message="门槛只能用于占比，这个指标不能按门槛计算",
            )
        )
        step = LoopTraceStep(
            step=1,
            title="按所选门槛计算",
            status="COMPLETED" if executed.ok else "FAILED",
            elapsed_ms=executed.elapsed_ms,
            tool_ms=executed.elapsed_ms,
            calls=[trace_call(executed, call_index=0)],
        )
        if not executed.ok or not isinstance(executed.result, MeasureResult):
            logger.warning("loop threshold calculation failed: code=%s", executed.error_code)
            reason = f"（{executed.error_message}）" if executed.error_message else ""
            code = executed.error_code if executed.error_code in _ERROR_BLOCK_CODES else "UPSTREAM_UNAVAILABLE"
            return self._finish_loop_result(
                db,
                conversation,
                entry,
                LoopResult(
                    kind="cannot_answer",
                    text="按这个门槛计算失败，未给出数字；可以重新选择门槛或稍后再试。",
                    blocks=[
                        compose_error(
                            code=code,
                            title="按这个门槛计算失败",
                            message=f"没有执行成功{reason}，未给出数字；可以重新选择门槛或稍后再试。",
                        )
                    ],
                    process_steps=[process_item_from_trace_step(step).model_dump(mode="json")],
                    trace=[step],
                    suggested_actions=reanswer_actions(entry.public_id),
                    read_only=True,
                ),
                lease_version=lease_version,
            )
        measure = executed.result
        blocks = [
            compose_text_block(
                f"按你确认的「{candidate.label}」计算；口径由你确认。",
                block_id="b_threshold_text",
            ),
            *compose_measure_blocks(measure, block_id="b_threshold_measure"),
        ]
        action_id = f"metric_req_{uuid4().hex[:16]}"
        result = LoopResult(
            kind="answer",
            text=f"按你确认的「{candidate.label}」计算；口径由你确认。",
            blocks=blocks,
            process_steps=[process_item_from_trace_step(step).model_dump(mode="json")],
            trace=[step],
            suggested_actions=[
                *reanswer_actions(entry.public_id),
                RequestMetricRegistrationAction(
                    type="request_metric_registration",
                    action_id=action_id,
                    label="把这个口径登记成常用指标",
                ),
            ],
            loop_actions={
                "read_only": True,
                "metric_request": {
                    "action_id": action_id,
                    "query": query.model_dump(mode="json"),
                    "threshold_field": record.threshold_field,
                },
            },
            read_only=True,
        )
        return self._finish_loop_result(db, conversation, entry, result, lease_version=lease_version)

    async def _execute_clarification(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        record: IssuedClarificationRecord,
        option: BIClarificationOption,
        lease_version: int,
        authorization: str | None,
    ) -> ConversationReply:
        """Run exactly the selected option: no model call, no new card, even on a retry."""

        from app.services.agent.query.executor import CRMQueryExecutionError

        try:
            orchestration = await self._run_clarification(
                db, conversation, record=record, option=option, authorization=authorization
            )
        except CRMQueryExecutionError as exc:
            if exc.error.code in _CLARIFICATION_RETRYABLE_CODES:
                return self._finish_clarification_retryable(
                    db,
                    conversation,
                    entry,
                    label=option.label,
                    lease_version=lease_version,
                )
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status="FAILED"
            )
        except Exception as exc:
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status="FAILED"
            )
        return self._finish_bi_orchestration(db, conversation, entry, orchestration, lease_version=lease_version)

    async def _run_clarification(
        self,
        db: Session,
        conversation: AssistantConversation,
        *,
        record: IssuedClarificationRecord,
        option: BIClarificationOption,
        authorization: str | None,
    ) -> BIOrchestrationResult:
        """Execute exactly one issued option under the caller's own read scope; raises whatever the query raised."""

        from app.services.agent.tools.base import AgentToolContext

        codes = self._user_permission_codes(db, team_id=conversation.team_id, user_id=conversation.user_id)
        tool_context = AgentToolContext(
            db=db,
            team_id=conversation.team_id,
            user_id=conversation.user_id,
            session_id=conversation.id,
            authorization=authorization or "",
            permission_codes=frozenset(codes),
            deadline_at=monotonic() + self._query_budget_seconds(),
        )
        return await self._bi_orchestrator_instance().execute_spec(
            spec=option.query_spec,
            tool_context=tool_context,
            conversation_id=conversation.id,
            previous_context=record.base_context,
            locked_definitions={record.ambiguity_key: option.locked_definition},
        )

    def _finish_clarification_retryable(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        label: str,
        lease_version: int,
    ) -> ConversationReply:
        """The selection stands (the card stays 已选); only the query can be retried, without a new card."""

        composition = self._composer.compose_bi_clarification_failure(label=label, entry_id=entry.public_id)
        entry.command_json = {
            **entry.command_json,
            "query_ui": {
                "blocks": [block.model_dump(mode="json") for block in composition.body.blocks],
                "suggested_actions": [action.model_dump(mode="json") for action in composition.body.suggested_actions],
                "route": "QUERY",
            },
            "process_steps": [
                {"key": "route", "title": "识别数据分析意图", "status": "COMPLETED"},
                {"key": "bi_execute", "title": "执行所选口径查询", "status": "FAILED"},
            ],
            "clarification_retryable": True,
        }
        return self._finish_message(db, conversation, entry, composition.content, lease_version=lease_version)

    async def _rerun_clarification(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
    ) -> ConversationReply:
        """Retry of a clarification result: the already-consumed choice is re-executed, never re-asked."""

        submit_action_id = entry.command_json.get("submit_action_id")
        value = entry.command_json.get("value")
        source_entry: AssistantConversationEntry | None = None
        record = None
        if isinstance(submit_action_id, str):
            source_entry, record = self._lookup_bi_clarification(db, conversation, submit_action_id)
        if source_entry is not None and not isinstance(entry.command_json.get("effective_text"), str):
            # An answer stored before card answers kept their question: its retry still re-asks the question.
            _inherit_question(entry, source_entry)
            crud.save(db, conversation, entry, lease_version=lease_version)
        option = (
            next((item for item in record.options if item.value == value), None)
            if record is not None and isinstance(value, str)
            else None
        )
        if record is None or option is None:
            # The issued record is gone: the choice cannot be rebuilt, so this is not retryable anymore.
            entry.command_json = {k: v for k, v in entry.command_json.items() if k != "clarification_retryable"}
            return self._finish_query_failure(
                db,
                conversation,
                entry,
                ValueError("所选口径的记录已不存在"),
                lease_version=lease_version,
                process_status="FAILED",
            )
        return await self._execute_clarification(
            db,
            conversation,
            entry,
            record=record,
            option=option,
            lease_version=lease_version,
            authorization=authorization,
        )

    async def _handle_bi_analytics(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
        on_step: StepCallback | None = None,
    ) -> ConversationReply:
        from app.services.agent.tools.base import AgentToolContext

        previous_context = self._latest_analysis_context(db, conversation)
        try:
            codes = self._user_permission_codes(db, team_id=conversation.team_id, user_id=conversation.user_id)
            tool_context = AgentToolContext(
                db=db,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
                session_id=conversation.id,
                authorization=authorization or "",
                permission_codes=frozenset(codes),
                deadline_at=monotonic() + self._query_budget_seconds(),
            )
            orchestration = await self._bi_orchestrator_instance().handle_question(
                text=_effective_text(entry),
                original_text=entry.user_text,
                tool_context=tool_context,
                conversation_id=conversation.id,
                previous_context=previous_context,
                on_step=on_step,
            )
        except Exception as exc:
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status="FAILED"
            )
        return self._finish_bi_orchestration(db, conversation, entry, orchestration, lease_version=lease_version)

    def _finish_bi_orchestration(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        orchestration: BIOrchestrationResult,
        *,
        lease_version: int,
        lead: _BiLead | None = None,
    ) -> ConversationReply:
        from app.services.agent.ui._bi_evidence import (
            audit_bi_blocks,
            authenticated_bi_clarification,
            authenticated_bi_suggestions,
            bi_plain_content,
            notice_action_ids,
            prioritized_bi_blocks,
            selected_bi_blocks,
        )
        from app.services.agent.ui.schemas import ChartBlock, InteractionBlock
        from app.services.assistant.loop.composer import compose_text_block
        from app.services.assistant.ui_projection import project_assistant_message

        # The server's own note stays ahead of the evidence; every other text block sorts after it.
        lead_block = compose_text_block(lead.text, block_id="b_caliber_note").model_dump(mode="json") if lead else None
        process_steps = [*lead.steps, *orchestration.process_steps] if lead else orchestration.process_steps

        composition = self._composer.compose_bi_result(orchestration)
        serialized_blocks = [block.model_dump(mode="json") for block in composition.body.blocks]
        blocks, audit_limitations = audit_bi_blocks(orchestration, serialized_blocks)
        clarification = authenticated_bi_clarification(orchestration)
        blocks = [block for block in blocks if block.get("type") != "interaction" or block == clarification]
        limitations = (*orchestration.limitations, *audit_limitations)

        def display(items: list[dict[str, object]]) -> list[dict[str, object]]:
            return [*([lead_block] if lead_block else []), *prioritized_bi_blocks(items, limitations)]

        query_ui_payload: dict[str, object] = {
            "blocks": display(blocks),
            "suggested_actions": authenticated_bi_suggestions(orchestration, composition.body.suggested_actions),
            "result_set_id": composition.body.metadata.result_set_id,
            "route": "CLARIFY" if clarification is not None and clarification in blocks else "QUERY",
        }
        if composition.body.metadata.analysis_context_chips is not None:
            query_ui_payload["analysis_context_chips"] = [
                chip.model_dump(mode="json") for chip in composition.body.metadata.analysis_context_chips
            ]

        def project() -> AgentUIEnvelope | None:
            message = ConversationMessage(
                id=f"{entry.public_id}:reply",
                role="assistant",
                text=bi_plain_content([lead_block, *blocks] if lead_block else blocks),
                at=entry.created_time.isoformat(),
                query_ui=query_ui_payload,
                process_steps=process_steps,
            )
            envelope = project_assistant_message(message, active_waiting=False, active_boundary=False)
            return envelope if envelope is not None and envelope.metadata.route in {"QUERY", "CLARIFY"} else None

        # Apply the same limits and envelope validation as immediate rendering and replay.
        selected = project()
        blocks = [block.model_dump(mode="json") for block in selected_bi_blocks(selected)]
        active_clarification = clarification is not None and clarification in blocks
        if orchestration.interaction_block is not None and not active_clarification:
            limitations += ("口径选择未能展示，请重新说明要查询的口径；尚未执行查询。",)
        blocks, projected_limitations = audit_bi_blocks(orchestration, blocks)
        limitations += projected_limitations
        if selected is None and not limitations:
            limitations = ("未能展示可核对的分析结果。",)
        query_ui_payload.update(
            blocks=display(blocks),
            suggested_actions=[action.model_dump(mode="json") for action in selected.suggested_actions]
            if selected
            else [],
            route="CLARIFY" if active_clarification else "QUERY",
        )
        final = project()
        if final is None:
            return self._finish_query_failure(
                db,
                conversation,
                entry,
                ValueError("BI answer envelope could not be projected"),
                lease_version=lease_version,
                process_status="FAILED",
            )
        retained = selected_bi_blocks(final)
        blocks = [block.model_dump(mode="json") for block in retained]
        query_ui_payload.update(
            blocks=blocks,
            suggested_actions=[action.model_dump(mode="json") for action in final.suggested_actions],
            result_set_id=final.metadata.result_set_id,
            route=final.metadata.route,
        )
        # An explicit empty list preserves the validated absence of chips without triggering replay fallback.
        query_ui_payload["analysis_context_chips"] = [
            chip.model_dump(mode="json") for chip in final.metadata.analysis_context_chips or ()
        ]
        retained_ids = {action.action_id for action in final.suggested_actions}
        retained_ids.update(
            category.drilldown_action_id
            for block in retained
            if isinstance(block, ChartBlock)
            for category in block.categories or ()
            if category.drilldown_action_id is not None
        )
        # Follow-ups rendered inside notices are executable only through their stored records.
        retained_ids.update(notice_action_ids(blocks))
        update: dict[str, object] = {
            "query_ui": query_ui_payload,
            "process_steps": process_steps,
        }
        if orchestration.analysis_context is not None:
            update["analysis_context"] = orchestration.analysis_context.model_dump(mode="json")
        update["refinement_actions"] = {
            action_id: rec.model_dump(mode="json")
            for action_id, rec in orchestration.issued_refinements.items()
            if action_id in retained_ids
        }
        if orchestration.issued_clarification is not None and any(
            isinstance(block, InteractionBlock) and block.state == "ACTIVE" and wire == clarification
            for block, wire in zip(retained, blocks, strict=True)
        ):
            update["bi_clarification"] = orchestration.issued_clarification.model_dump(mode="json")
            # The server projects the card as EXPIRED once this passes (CRM-286); replay needs no client clock.
            query_ui_payload["clarification_expires_at"] = orchestration.issued_clarification.expires_at
        extra = lead.command if lead is not None else {}
        if lead is None and entry.command_json.get("operation") == "bi_clarification":
            # A caliber card's answer is a read-only answer like any other (ADR 0013 §4): it can be rated and
            # re-answered, and the message action row appears with it. Its turn is on record like any other:
            # the pipeline's own steps become the trace, so「这一轮的记录」is never empty for it.
            from app.services.assistant.loop.runner import reanswer_actions

            trace = _trace_from_process(process_steps)
            answered = orchestration.analytics_result is not None and not orchestration.unanswered
            outcome = "answer"
            if not answered:
                # Nothing to show for the question (no permission, over the limit, a result that could not be
                # checked): the turn is on record as not answered, with the step that stopped it when the
                # pipeline left none.
                outcome = "cannot_answer"
                if not trace:
                    reason = next(
                        (
                            text
                            for text in (*limitations, *(item.reason_text for item in orchestration.unanswered))
                            if text
                        ),
                        "没有回答。",
                    )
                    trace = [LoopTraceStep(step=1, title="查询 CRM 数据", status="FAILED", description=reason[:2000])]
            extra = {
                "loop_actions": {
                    "read_only": True,
                    "suggested_actions": [
                        action.model_dump(mode="json") for action in reanswer_actions(entry.public_id)
                    ],
                },
                "loop_trace": [step.model_dump(mode="json") for step in trace],
                "loop_outcome": {"kind": outcome, "reason": None},
            }
        command = {**entry.command_json, **update, **extra}
        if "bi_clarification" not in update and "bi_clarification" not in extra:
            command.pop("bi_clarification", None)
        # A finished (re)run is no longer a retryable clarification failure.
        command.pop("clarification_retryable", None)
        entry.command_json = command
        return self._finish_message(db, conversation, entry, bi_plain_content(blocks), lease_version=lease_version)

    async def _handle_query(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        *,
        lease_version: int,
        authorization: str | None,
    ) -> ConversationReply:
        team_id, user_id = conversation.team_id, conversation.user_id
        codes = self._user_permission_codes(db, team_id=team_id, user_id=user_id)
        selected_entity: EntityRef | None = None
        mentioned = entry.command_json.get("mentioned_customer_public_id")
        if isinstance(mentioned, str) and mentioned.strip():
            customer = self._resolve_mentioned_customer(
                db, team_id=team_id, user_id=user_id, public_id=mentioned, permission_codes=codes
            )
            if customer is None:
                return self._finish_query(
                    db,
                    conversation,
                    entry,
                    self._composer.compose_query_text(_UNVIEWABLE_MENTION_MESSAGE),
                    lease_version=lease_version,
                    process_status="COMPLETED",
                )
            selected_entity = EntityRef(
                ref_id=f"eref_customer_{customer.public_id}",
                resource="customer",
                public_id=customer.public_id,
                display_name=customer.account_name[:200],
            )
        from app.services.agent.orchestrator.contracts import QueryExecutionInput, RootRuntimeContext
        from app.services.agent.orchestrator.query_executor import QueryExecutionConfigurationError

        try:
            if not authorization:
                raise QueryExecutionConfigurationError("assistant query requires the caller's bearer credential")
            result = await self._crm_query_agent_executor().execute(
                QueryExecutionInput(
                    text=_effective_text(entry),
                    # The conversation id stands in for the Agent session id: both scope
                    # one owner's audited tool calls and neither leaves the server.
                    principal=AgentPrincipal(
                        team_id=team_id,
                        user_id=user_id,
                        session_id=conversation.id,
                        permission_codes=sorted(codes),
                    ),
                    selected_entity=selected_entity,
                ),
                runtime=RootRuntimeContext(
                    db=db,
                    authorization=authorization,
                    permission_codes=frozenset(codes),
                    query_model_config=self._query_model_config(db, team_id=team_id),
                    deadline_at=monotonic() + self._query_budget_seconds(),
                ),
            )
            signed = sign_query_results(result.query_results)
            composition = self._composer.compose_query_result(result.model_copy(update={"query_results": signed}))
            page_block, actions = self._query_pagination(composition, signed)
        except Exception as exc:
            return self._finish_query_failure(
                db, conversation, entry, exc, lease_version=lease_version, process_status="FAILED"
            )
        return self._finish_query(
            db,
            conversation,
            entry,
            composition,
            lease_version=lease_version,
            page_block=page_block,
            actions=actions,
            process_status="COMPLETED",
        )

    def _crm_query_agent_executor(self) -> CRMQueryAgentExecutor:
        if self._query_executor is None:
            from app.services.agent.orchestrator.runtime import get_crm_query_agent_executor

            self._query_executor = get_crm_query_agent_executor()
        return self._query_executor

    def _crm_query_spec_executor(self) -> CRMQueryExecutor:
        if self._query_spec_executor is None:
            from app.services.agent.orchestrator.runtime import get_crm_query_spec_executor

            self._query_spec_executor = get_crm_query_spec_executor()
        return self._query_spec_executor

    @staticmethod
    def _query_model_config(db: Session, *, team_id: int) -> CRMQueryAgentModelConfig:
        from fastapi import HTTPException

        from app.services.agent.langchain_runtime import load_agent_model_configs
        from app.services.agent.orchestrator.query_executor import QueryExecutionConfigurationError

        try:
            return load_agent_model_configs(db, team_id=team_id)[1]
        except HTTPException as exc:
            raise QueryExecutionConfigurationError(str(exc.detail)) from exc

    @staticmethod
    def _query_budget_seconds() -> float:
        limit = float(get_settings().AGENT_TIMEOUT)
        remaining = attempt_budget_remaining()
        return limit if remaining is None else min(limit, max(0.0, remaining))

    @staticmethod
    def _query_pagination(
        composition: AgentUIComposition, results: list[CRMQueryResult]
    ) -> tuple[dict[str, object] | None, dict[str, dict[str, object]]]:
        """Issue previous/next actions for the listed result set, re-runnable without a model."""

        result_set_id = composition.body.metadata.result_set_id
        listed = any(
            block.type == "entity_list" and block.result_set_id == result_set_id for block in composition.body.blocks
        )
        result = next((item for item in results if item.result_set_id == result_set_id), None)
        if result_set_id is None or not listed or result is None or result.executed_query is None or not result.rows:
            return None, {}
        query = result.executed_query
        if result.resource == "follow_up_task" and any(item.field == "tracking_content" for item in query.filters):
            # Semantic task retrieval is server-mode dependent; a plain re-run would page another set.
            return None, {}
        actions: dict[str, dict[str, object]] = {}

        def issue(cursor: str | None) -> str:
            action_id = generate_public_id("pg")
            actions[action_id] = {
                "query": query.model_dump_json(),
                "cursor": cursor,
                "result_set_id": result_set_id,
                "page": decode_offset_cursor(cursor) // query.page_size + 1,
            }
            return action_id

        offset = decode_offset_cursor(query.cursor)
        previous_offset = max(0, offset - query.page_size)
        previous_id = issue(encode_offset_cursor(previous_offset) if previous_offset else None) if offset > 0 else None
        next_id = issue(result.next_cursor) if result.next_cursor else None
        if previous_id is None and next_id is None:
            return None, {}
        block = PaginationBlock(
            id="b_pagination_1",
            type="pagination",
            result_set_id=result_set_id,
            range_start=offset + 1,
            range_end=offset + len(result.rows),
            total=result.total,
            previous_action_id=previous_id,
            next_action_id=next_id,
        )
        return block.model_dump(mode="json"), actions

    def _finish_query(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        composition: AgentUIComposition,
        *,
        lease_version: int,
        process_status: Literal["COMPLETED", "FAILED"] | None,
        page_block: dict[str, object] | None = None,
        actions: dict[str, dict[str, object]] | None = None,
    ) -> ConversationReply:
        blocks = [block.model_dump(mode="json") for block in composition.body.blocks]
        if page_block is not None:
            blocks.append(page_block)
        update: dict[str, object] = {
            "query_ui": {"blocks": blocks, "result_set_id": composition.body.metadata.result_set_id},
            "pagination_actions": actions or {},
        }
        if process_status is not None:
            update["process_steps"] = [
                {"key": key, "title": title, "status": "COMPLETED" if key == "route" else process_status}
                for key, title in _QUERY_PROCESS_TITLES
            ]
        entry.command_json = {**entry.command_json, **update}
        return self._finish_message(db, conversation, entry, composition.content, lease_version=lease_version)

    def _finish_query_failure(
        self,
        db: Session,
        conversation: AssistantConversation,
        entry: AssistantConversationEntry,
        exc: Exception,
        *,
        lease_version: int,
        process_status: Literal["FAILED"] | None,
    ) -> ConversationReply:
        from app.services.agent.orchestrator.query_executor import query_execution_error

        error = query_execution_error(exc)
        if error.code == "QUERY_EXECUTION_FAILED":
            logger.exception("assistant query failed: entry=%s", entry.public_id, exc_info=exc)
        else:
            logger.warning(
                "assistant query rejected: entry=%s code=%s message=%s cause=%s",
                entry.public_id,
                error.code,
                error.message,
                exc,
            )
        return self._finish_query(
            db,
            conversation,
            entry,
            self._composer.compose_query_failure(error),
            lease_version=lease_version,
            process_status=process_status,
        )

    @staticmethod
    def _user_permission_codes(db: Session, *, team_id: int, user_id: int) -> set[str]:
        from app.crud.permission import permission_crud

        return {permission.code for permission in permission_crud.get_user_permissions(db, user_id, team_id)}

    @classmethod
    def _can_view_customer(
        cls,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        customer: Customer,
        permission_codes: set[str],
    ) -> bool:
        if "customer:view:all" in permission_codes:
            return True
        from app.crud.customer_member import customer_member_crud

        if customer_member_crud.has_access(
            db=db,
            team_id=team_id,
            customer_id=customer.id,
            user_id=str(user_id),
            required_level="VIEW",
        ):
            return True
        return "customer:view:own" in permission_codes and customer.owner_id == str(user_id)

    @classmethod
    def _resolve_mentioned_customer(
        cls,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        public_id: str | None,
        require_write: bool = False,
        permission_codes: set[str] | None = None,
    ) -> Customer | None:
        if not public_id or not public_id.strip():
            return None
        normalized = public_id.strip()
        codes = (
            permission_codes
            if permission_codes is not None
            else cls._user_permission_codes(db, team_id=team_id, user_id=user_id)
        )
        if require_write:
            from app.services.customer_activity_access_policy import (
                CustomerActivityAccessDeniedError,
                CustomerActivityCustomerNotFoundError,
                customer_activity_access_policy,
            )

            try:
                return customer_activity_access_policy.resolve_customer(
                    db,
                    customer_identifier=normalized,
                    team_id=team_id,
                    user_id=user_id,
                    permission_codes=codes,
                )
            except (CustomerActivityCustomerNotFoundError, CustomerActivityAccessDeniedError):
                return None
        from app.models.customer import Customer

        customer = (
            db.query(Customer).filter(Customer.team_id == team_id, Customer.public_id == normalized).one_or_none()
        )
        if customer is None:
            return None
        if not cls._can_view_customer(db, team_id=team_id, user_id=user_id, customer=customer, permission_codes=codes):
            return None
        return customer

    @classmethod
    def _backfill_record_names(
        cls,
        db: Session,
        *,
        team_id: int,
        user_id: int,
        rows: list[AssistantConversationEntry],
    ) -> dict[str, str]:
        """Batch-resolve readable customer names for records whose send-time snapshot has none."""
        missing_ids: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for record in _message_records(row):
                if record.kind != "customer" or record.name is not None or record.id in seen:
                    continue
                seen.add(record.id)
                missing_ids.append(record.id)
        if not missing_ids:
            return {}
        from app.models.customer import Customer

        codes = cls._user_permission_codes(db, team_id=team_id, user_id=user_id)
        customers = db.query(Customer).filter(Customer.team_id == team_id, Customer.public_id.in_(missing_ids)).all()
        resolved: dict[str, str] = {}
        for customer in customers:
            name = (customer.account_name or "").strip()
            if not name:
                continue
            if cls._can_view_customer(db, team_id=team_id, user_id=user_id, customer=customer, permission_codes=codes):
                resolved[f"customer:{customer.public_id}"] = name
        return resolved

    @staticmethod
    def _lookup_pagination_action(
        db: Session, conversation: AssistantConversation, action_id: str
    ) -> dict[str, object] | None:
        from app.models.assistant_conversation import AssistantConversationEntry

        rows = (
            db.query(AssistantConversationEntry)
            .filter_by(
                conversation_id=conversation.id,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
            )
            .order_by(AssistantConversationEntry.id.desc())
            .limit(40)
            .all()
        )
        for row in rows:
            actions = row.command_json.get("pagination_actions")
            if isinstance(actions, dict):
                spec = actions.get(action_id)
                if isinstance(spec, dict):
                    return spec
        return None

    @staticmethod
    def _latest_analysis_context(db: Session, conversation: AssistantConversation) -> AnalysisContextState | None:
        from app.models.assistant_conversation import AssistantConversationEntry
        from app.services.agent.bi.orchestrator import AnalysisContextState

        rows = (
            db.query(AssistantConversationEntry)
            .filter_by(
                conversation_id=conversation.id,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
            )
            .order_by(AssistantConversationEntry.id.desc())
            .limit(40)
            .all()
        )
        for row in rows:
            raw = row.command_json.get("analysis_context")
            if isinstance(raw, dict):
                try:
                    return AnalysisContextState.model_validate(raw)
                except ValidationError:
                    continue
        return None

    @staticmethod
    def _lookup_bi_refinement(
        db: Session, conversation: AssistantConversation, action_id: str
    ) -> tuple[AssistantConversationEntry | None, IssuedRefinementRecord | None]:
        from app.models.assistant_conversation import AssistantConversationEntry
        from app.services.agent.bi.orchestrator import IssuedRefinementRecord

        rows = (
            db.query(AssistantConversationEntry)
            .filter_by(
                conversation_id=conversation.id,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
            )
            .order_by(AssistantConversationEntry.id.desc())
            .limit(40)
            .all()
        )
        for row in rows:
            actions = row.command_json.get("refinement_actions")
            if isinstance(actions, dict) and action_id in actions:
                raw = actions.get(action_id)
                if isinstance(raw, dict):
                    try:
                        return row, IssuedRefinementRecord.model_validate(raw)
                    except ValidationError:
                        return row, None
        return None, None

    @staticmethod
    def _lookup_bi_clarification(
        db: Session, conversation: AssistantConversation, submit_action_id: str
    ) -> tuple[AssistantConversationEntry | None, IssuedClarificationRecord | None]:
        from app.models.assistant_conversation import AssistantConversationEntry

        rows = (
            db.query(AssistantConversationEntry)
            .filter_by(
                conversation_id=conversation.id,
                team_id=conversation.team_id,
                user_id=conversation.user_id,
            )
            .order_by(AssistantConversationEntry.id.desc())
            .limit(40)
            .all()
        )
        for row in rows:
            raw = row.command_json.get("bi_clarification")
            if isinstance(raw, dict) and raw.get("submit_action_id") == submit_action_id:
                return row, _issued_clarification(raw)
        return None, None


def _stored_explicit_action(raw: object) -> TaskKind | None:
    if isinstance(raw, str) and raw in BY_KIND:
        return cast("TaskKind", raw)
    return None


def _message_records(
    row: AssistantConversationEntry,
    backfilled_names: dict[str, str] | None = None,
) -> list[ConversationMessageRecord]:
    """Record chips a sent message carries; rows from before CRM-294 expose their one customer mention."""

    raw_records = row.command_json.get("records")
    raw_names = row.command_json.get("record_names")
    names = raw_names if isinstance(raw_names, dict) else {}
    items: list[tuple[str, str, str | None]] = []
    if isinstance(raw_records, list):
        for raw in raw_records:
            if not isinstance(raw, dict):
                continue
            kind, record_id = raw.get("kind"), raw.get("id")
            if kind not in {"customer", "opportunity", "contract"} or not isinstance(record_id, str):
                continue
            if not record_id.strip():
                continue
            stored = names.get(f"{kind}:{record_id}")
            items.append(
                (str(kind), record_id.strip(), stored.strip() if isinstance(stored, str) and stored.strip() else None)
            )
    if not items:
        legacy_id = row.command_json.get("mentioned_customer_public_id")
        if isinstance(legacy_id, str) and legacy_id.strip():
            raw_name = row.command_json.get("mentioned_customer_name")
            items.append(
                (
                    "customer",
                    legacy_id.strip(),
                    raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else None,
                )
            )
    fallback = backfilled_names or {}
    return [
        ConversationMessageRecord(
            kind=cast("Literal['customer', 'opportunity', 'contract']", kind),
            id=record_id,
            name=name or fallback.get(f"{kind}:{record_id}"),
        )
        for kind, record_id, name in items
    ]


def _mentioned_customer_id(records: list[ConversationRecordRef]) -> str | None:
    """The customer the write intake binds: an `@` pick wins over the same kind carried in from the page."""

    for source in ("mention", "page"):
        for record in records:
            if record.kind == "customer" and record.source == source:
                return record.id
    return None


def _explicit_action_decision(action: TaskKind) -> ConversationDecision:
    intent = capability(action).intent
    return ConversationDecision(
        semantic_plan=AgentSemanticPlan(
            speech_act=intent.speech_act,
            business_object=intent.business_object,
            operation=intent.operation,
            confidence=1.0,
        ),
        task_relation="NEW_TASK",
        route="WORKFLOW",
        boundary="NEW",
        confidence=1.0,
    )


_STAGE_TITLES: dict[str, str] = {
    "route": "理解意图",
    "locate": "定位客户",
    "context": "读取上下文",
    "judge": "业务判断",
    "propose": "生成建议",
    "classify": "活动归类",
    "structure": "结构化整理",
    "quality_gate": "质量校验",
    "write": "写入 CRM",
}


def _collect_stage_step(steps: dict[str, dict[str, object]], data: dict[str, object]) -> None:
    stage = data.get("stage")
    phase = data.get("phase")
    if not isinstance(stage, str) or stage not in _STAGE_TITLES:
        return
    status = "COMPLETED" if phase == "done" else "FAILED" if phase == "failed" else "RUNNING"
    subject = data.get("subject")
    ms = data.get("ms")
    desc_parts: list[str] = []
    if isinstance(subject, str) and subject.strip():
        desc_parts.append(subject.strip())
    if isinstance(ms, int) and ms >= 0:
        desc_parts.append(f"{ms}ms")
    steps[stage] = {
        "key": stage,
        "title": _STAGE_TITLES[stage],
        "status": status,
        "description": " · ".join(desc_parts) if desc_parts else None,
    }


def _draft_customer(task: AssistantTask) -> str | None:
    entity = load_draft(task).entity
    return entity.customer_name if entity is not None else None


def _waiting_hint(
    db: Session, conversation: AssistantConversation, task: AssistantTaskView | None
) -> ConversationWaitingHint | None:
    """The waiting tip above the composer: server copy for the focused task's wait, never a second card.

    Only a confirmation wait counts the owner's other confirmations, so nothing is collected otherwise.
    """

    waiting = task.waiting if task is not None else None
    if task is None or waiting is None:
        return None
    noun = pending_summary.task_noun(task)
    if waiting.type in pending_summary.CONFIRM_WAITING_TYPES:
        count = max(
            1,
            sum(
                1
                for item in pending_summary.collect(db, team_id=conversation.team_id, user_id=conversation.user_id)
                if item.kind == "confirm" and item.conversation_public_id == conversation.public_id
            ),
        )
        text = f"有 {count} 条{noun}等你确认。期间可以继续问只读的问题；要记另一件事会另开一条，这条草稿保留。"
    else:
        text = f"这条{noun}还差一点没填完。可以先回答卡片上的问题，也可以继续问别的；要记另一件事会另开一条。"
    return ConversationWaitingHint(text=text, task_public_id=task.public_id)


def _conversation_summary(
    db: Session, conversation: AssistantConversation, counts: ConversationPendingCounts | None
) -> ConversationSummary:
    """One row of the history list: what the owner named it, what they said first, what still waits there."""

    return ConversationSummary(
        public_id=conversation.public_id,
        title=(conversation.title or "").strip() or "新会话",
        preview=crud.first_user_text(db, conversation)[:60],
        last_active_time=(conversation.last_active_time or conversation.created_time).isoformat(),
        version=conversation.version,
        pending=counts if counts is not None else ConversationPendingCounts(),
    )


def _stored_records(entry: AssistantConversationEntry) -> list[LoopRecordContext]:
    """Records stored with a send, rebuilt as the loop's context; a missing name falls back to the id."""

    return [
        LoopRecordContext(kind=record.kind, id=record.id, name=(record.name or record.id)[:200])
        for record in _message_records(entry)
    ]


def _settle_waiting_step(command: dict[str, object], note: str) -> dict[str, object]:
    """The caliber card was answered: the step that asked for it is settled on the entry that asked."""

    raw = command.get("loop_trace")
    if not isinstance(raw, list):
        return command
    trace: list[object] = [dict(step) if isinstance(step, dict) else step for step in raw]
    settled = False
    for step in trace:
        if isinstance(step, dict) and step.get("status") == "WAITING":
            step.update(status="COMPLETED", description=note)
            settled = True
    if not settled:
        return command
    # The process block is the trace's projection: its waiting step is settled the same way.
    stored_steps = command.get("process_steps")
    process_steps: list[object] = (
        [dict(item) if isinstance(item, dict) else item for item in stored_steps]
        if isinstance(stored_steps, list)
        else []
    )
    for item in process_steps:
        if isinstance(item, dict) and item.get("status") == "WAITING":
            item.update(status="COMPLETED", description=note)
    return {**command, "loop_trace": trace, "process_steps": process_steps}


def _process_summary(steps: list[dict[str, object]]) -> tuple[str, int]:
    """``查了 N 步`` for the process block, with the measured seconds when any step timed itself."""

    elapsed_ms = sum(int(value) for step in steps if isinstance(value := step.get("elapsed_ms"), int))
    if elapsed_ms <= 0:
        return f"查了 {len(steps)} 步", 0
    return f"查了 {len(steps)} 步 · 耗时 {max(0, round(elapsed_ms / 1000, 1))} 秒", elapsed_ms


_PROCESS_TITLE = "查了什么"
_PREFERENCE_CALIBER_TITLE = "按你的偏好取口径"
_PREFERENCE_DEFAULT = "preference_default"


def _settled_clarification(
    record: IssuedClarificationRecord, *, value: str, preference_default: bool = False
) -> dict[str, object]:
    """An issued caliber card as stored once it is settled: never answerable again, marked when no click settled it."""

    payload: dict[str, object] = {
        **record.model_dump(mode="json"),
        "consumed_at": datetime.now(UTC).isoformat(),
        "selected_value": value,
    }
    if preference_default:
        payload[_PREFERENCE_DEFAULT] = True
    return payload


def _issued_clarification(raw: object) -> IssuedClarificationRecord | None:
    """The issued record a stored card carries; the preference mark is history, not part of the contract."""

    from app.services.agent.bi.orchestrator import IssuedClarificationRecord

    if not isinstance(raw, dict):
        return None
    try:
        return IssuedClarificationRecord.model_validate(
            {key: value for key, value in raw.items() if key != _PREFERENCE_DEFAULT}
        )
    except ValidationError:
        return None


def _preference_target(
    result: LoopResult, preferences: LoopUserPreferences
) -> tuple[IssuedClarificationRecord, BIClarificationOption, AmbiguityCandidate] | None:
    """The registered-ambiguity card a saved default meaning already answers, with the registry entry it names.

    A threshold ask carries no ``bi_clarification`` record and is never auto-answered.
    """

    record = _issued_clarification(result.loop_actions.get("bi_clarification"))
    if record is None:
        return None
    value = preferences.default_meanings.get(record.ambiguity_key)
    option = next((item for item in record.options if item.value == value), None)
    candidate = registered_meaning(record.ambiguity_key, value) if value is not None else None
    if option is None or candidate is None:
        return None
    return record, option, candidate


class _BiLead(NamedTuple):
    """Server-authored context ahead of a BI answer: a note, the steps that led here, extra stored fields."""

    text: str
    steps: list[dict[str, object]]
    command: dict[str, object]
