"""Closed, neutral conversation contracts; never import the legacy graph runtime."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.assistant import AssistantTaskView, SubmitInputRequest  # noqa: TC001 -- Pydantic runtime models.
from app.services.agent.semantic_plan import AgentSemanticPlan  # noqa: TC001 -- Pydantic runtime model.
from app.services.agent.ui.schemas import AgentUIEnvelope, TurnUIPlan  # noqa: TC001 -- Pydantic runtime models.
from app.services.assistant.contracts import (
    ENTITY_KINDS,
    AcceptedProposalReceipt,
    EntityCreateReceipt,
    TaskKind,
)
from app.services.assistant.reply_cards import ReplyCategory  # noqa: TC001 -- Pydantic runtime model.


class ConversationModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CorrectedParticipants(ConversationModel):
    internal: list[str]
    customer: list[str]


class ActivityCorrection(ConversationModel):
    # The model may name any field it heard; the server decides which ones can change here.
    field: str = Field(min_length=1, max_length=64)
    new_value: str | CorrectedParticipants | None
    quote: str = Field(min_length=1, max_length=2000)


class ConversationDecision(ConversationModel):
    semantic_plan: AgentSemanticPlan
    task_relation: Literal["NEW_TASK", "CONTINUE_TASK", "SWITCH_TASK"]
    route: Literal["QUERY", "WORKFLOW", "CLARIFY"]
    boundary: Literal["NEW", "CONTINUE", "AMBIGUOUS"]
    target_task_public_id: str | None = Field(default=None, max_length=64)
    resume_only: bool = False
    field_answer: bool = False
    confidence: float = Field(ge=0, le=1)
    correction: ActivityCorrection | None = None


class ConversationAttachmentRef(ConversationModel):
    file_url: str = Field(min_length=1, max_length=2048)
    file_name: str = Field(min_length=1, max_length=255)
    mime_type: Literal["image/png", "image/jpeg", "image/webp"]
    size_bytes: int = Field(ge=1, le=10_485_760)


class AssistantAttachmentUploadResponse(ConversationAttachmentRef):
    """Server-issued reference to an uploaded image; sent back verbatim in ConversationTextRequest.attachments."""


class ConversationMessageAttachment(ConversationAttachmentRef):
    """History view of a stored ref; `expired` is server-computed and never accepted from clients."""

    expired: bool


class ConversationRecordRef(ConversationModel):
    """A record the user pointed the assistant at: by `@` or carried in from the page they came from."""

    kind: Literal["customer", "opportunity", "contract"]
    id: str = Field(min_length=1, max_length=64)
    source: Literal["mention", "page"]


class ConversationTextRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    text: str = Field(default="", max_length=100_000)
    client_request_id: str = Field(min_length=8, max_length=128)
    expected_version: int = Field(ge=0)
    # At most one record per kind; a manual mention always outranks the page-carried context.
    records: list[ConversationRecordRef] = Field(default_factory=list, max_length=3)
    attachments: list[ConversationAttachmentRef] = Field(default_factory=list, max_length=3)
    explicit_action: TaskKind | None = None

    @model_validator(mode="after")
    def _records_unique_per_kind(self) -> ConversationTextRequest:
        kinds = [record.kind for record in self.records]
        if len(kinds) != len(set(kinds)):
            raise ValueError("records must name each kind at most once")
        return self

    @model_validator(mode="after")
    def _require_text_or_attachments(self) -> ConversationTextRequest:
        if not self.text.strip() and not self.attachments and self.explicit_action not in ENTITY_KINDS:
            raise ValueError("text or attachments is required")
        return self


class ConversationPaginationRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    action_id: str = Field(min_length=1, max_length=128)
    expected_version: int = Field(ge=0)
    client_request_id: str = Field(min_length=8, max_length=128)


class ConversationRefinementRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    action_id: str = Field(min_length=1, max_length=128)
    expected_version: int = Field(ge=0)
    client_request_id: str = Field(min_length=8, max_length=128)


class ConversationClarificationRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    submit_action_id: str = Field(min_length=1, max_length=128)
    value: str = Field(min_length=1, max_length=64)
    expected_version: int = Field(ge=0)
    client_request_id: str = Field(min_length=8, max_length=128)


class ConversationChoiceRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    entry_id: str = Field(min_length=1, max_length=64)
    choice: Literal["CONTINUE", "NEW", "CANCEL"]
    client_request_id: str = Field(min_length=8, max_length=128)
    expected_version: int = Field(ge=0)


class ConversationCommandRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    task_public_id: str = Field(min_length=1, max_length=64)
    input: SubmitInputRequest
    expected_version: int = Field(ge=0)


class ConversationFocusRequest(ConversationModel):
    """Open one of the owner's waiting tasks (a parked 「待补充」 draft or a pending card) as the live card."""

    conversation_id: str = Field(min_length=1, max_length=64)
    task_public_id: str = Field(min_length=1, max_length=64)
    expected_version: int = Field(ge=0)


class ConversationEntryRetryRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    expected_version: int = Field(ge=0)


class ConversationKindRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    task_public_id: str = Field(min_length=1, max_length=64)
    kind: Literal["FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"]
    task_version: int = Field(ge=0)
    expected_version: int = Field(ge=0)
    client_request_id: str = Field(min_length=8, max_length=128)


class ConversationReanswerRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    entry_id: str = Field(min_length=1, max_length=64)
    mode: Literal["again", "detailed", "brief"]
    expected_version: int = Field(ge=0)
    client_request_id: str = Field(min_length=8, max_length=128)


class ConversationResumeRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)


class ConversationStopRequest(ConversationModel):
    conversation_id: str = Field(min_length=1, max_length=64)


class ConversationRenameRequest(ConversationModel):
    title: str = Field(min_length=1, max_length=80)
    expected_version: int = Field(ge=0)


class ConversationStopResponse(ConversationModel):
    stopped: bool


class ConversationBoundary(ConversationModel):
    entry_id: str
    prompt: str
    kind: Literal["task_boundary", "wait_assignment"] | None = None


class ConversationDispositionProjection(ConversationModel):
    task_public_id: str = Field(min_length=1)
    batch_id: str = Field(min_length=1)
    item_ids: list[Annotated[str, Field(min_length=1)]] = Field(default_factory=list, max_length=100)
    card_role: Literal["NONE", "CURRENT", "FINAL"] = "NONE"
    version: int = Field(default=0, ge=0)


class ConversationProjection(ConversationModel):
    visibility: Literal["VISIBLE", "FALLBACK_RECEIPT", "COVERED"] = "VISIBLE"
    covered_by: str | None = Field(default=None, min_length=1)
    activity_public_id: str | None = Field(default=None, min_length=1)
    disposition: ConversationDispositionProjection | None = None


class ConversationLink(ConversationModel):
    """A server-signed in-app page a reply points at; the Web host owns the actual route."""

    page: Literal["leads", "payments", "invoices", "contracts", "customers", "follow_up_tasks"]
    label: str = Field(min_length=1, max_length=40)
    customer_public_id: str | None = Field(default=None, min_length=1, max_length=64)


class ConversationMessageRecord(ConversationModel):
    """Sent record chip snapshot (name is None when the record can no longer be resolved)."""

    kind: Literal["customer", "opportunity", "contract"]
    id: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)


class ConversationMessage(ConversationModel):
    id: str
    role: Literal["user", "assistant"]
    text: str
    at: str
    task: AssistantTaskView | None = None
    boundary: ConversationBoundary | None = None
    outcome: (
        Literal["activity_written", "failure", "follow_up_disposition", "task_completed", "proposal_unavailable"] | None
    ) = None
    ui: AgentUIEnvelope | None = None
    links: list[ConversationLink] = Field(default_factory=list, max_length=4)
    attachments: list[ConversationMessageAttachment] = Field(default_factory=list, max_length=3)
    projection: ConversationProjection | None = None
    explicit_action: TaskKind | None = None
    records: list[ConversationMessageRecord] = Field(default_factory=list, max_length=3)
    # A card's answer stands for the question the card asked: editing it to ask again edits this question,
    # not the option the owner picked. Only a user message that was a card choice carries it.
    reask_text: str | None = Field(default=None, min_length=1, max_length=100_000)
    # This answer nominated the write task in `task`; that task's first card is part of this same message.
    merged_write_card: bool = False
    proposal_receipt: AcceptedProposalReceipt | None = Field(default=None, exclude=True)
    entity_receipt: EntityCreateReceipt | None = Field(default=None, exclude=True)
    # Read-model inputs. The Web UI uses ui.blocks, not these fields.
    error_code: str | None = Field(default=None, exclude=True)
    retryable: bool | None = Field(default=None, exclude=True)
    query_ui: dict[str, object] | None = Field(default=None, exclude=True)
    ui_plan: TurnUIPlan | None = Field(default=None, exclude=True)
    process_steps: list[dict[str, object]] = Field(default_factory=list, exclude=True)
    process_title: str | None = Field(default=None, exclude=True)
    process_summary: str | None = Field(default=None, exclude=True)
    process_elapsed_ms: int | None = Field(default=None, exclude=True)
    loop_actions: dict[str, object] | None = Field(default=None, exclude=True)
    reply_category: ReplyCategory | None = Field(default=None, exclude=True)
    # A permission change refused this write before anything was written; its card may be signed again.
    write_refused: bool = Field(default=False, exclude=True)
    # …and the task still qualifies right now, so 「回到确认卡」 is a command, not history.
    write_reopenable: bool = Field(default=False, exclude=True)
    # How the card on this message was answered on this page: "confirm" or "reject" (None while it waits).
    card_outcome: str | None = Field(default=None, exclude=True)


class ConversationWaitingHint(ConversationModel):
    """Server-projected waiting tip above the composer; the text is copy, the id is the card to scroll to."""

    text: str = Field(min_length=1, max_length=500)
    task_public_id: str = Field(min_length=1, max_length=64)


class ConversationPendingCounts(ConversationModel):
    confirm: int = Field(default=0, ge=0)
    supplement: int = Field(default=0, ge=0)
    reconcile: int = Field(default=0, ge=0)


class ConversationSummary(ConversationModel):
    public_id: str
    title: str
    preview: str = ""
    last_active_time: str
    version: int
    pending: ConversationPendingCounts


class ConversationListResponse(ConversationModel):
    items: list[ConversationSummary]
    next_cursor: str | None = None


class PendingSummaryItem(ConversationModel):
    kind: Literal["confirm", "supplement", "reconcile"]
    label: str
    conversation_public_id: str
    task_public_id: str


class PendingSummary(ConversationModel):
    """Everything that still waits for this owner, across all of their conversations."""

    total: int = Field(ge=0)
    confirm: int = Field(default=0, ge=0)
    supplement: int = Field(default=0, ge=0)
    reconcile: int = Field(default=0, ge=0)
    items: list[PendingSummaryItem]


class ConversationView(ConversationModel):
    public_id: str
    version: int
    title: str | None = None
    focused_task: AssistantTaskView | None
    pending_choice: ConversationBoundary | None
    waiting_hint: ConversationWaitingHint | None = None
    has_pending_request: bool = False
    messages: list[ConversationMessage]
    older_cursor: int | None = None


class ConversationRequestStatus(ConversationModel):
    """Read-only answer to "did this client request land?" after a lost response.

    none: the server never stored it. running: it is still being handled.
    not_saved: it stalled before producing a result; resending the same request resumes it.
    saved: it produced its result, which ``conversation`` already shows.
    """

    state: Literal["none", "running", "not_saved", "saved"]
    conversation: ConversationView


class PreparedSubmission(ConversationModel):
    task_public_id: str
    turn_id: str
    input: SubmitInputRequest


class ConversationReply(ConversationModel):
    conversation: ConversationView
    submission: PreparedSubmission | None = None
