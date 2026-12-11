"""Closed-world contracts for CRM Agent messages, actions, and typed input."""

from __future__ import annotations

from functools import cache
from typing import Annotated, ClassVar, Literal, Self, TypeAlias
from uuid import UUID  # noqa: TC003

from pydantic import ConfigDict, Field, JsonValue, field_validator, model_validator

from app.services.agent.query.schemas import CRMResource, EntityRef, JsonDict, LegacyCompatibleModel
from app.services.agent.ui.markdown import RAW_HTML_PATTERN, contains_raw_html, validate_agent_markdown

AgentUIMessageDisplay: TypeAlias = Literal["MESSAGE", "STATE_UPDATE"]


AgentErrorCode: TypeAlias = Literal[
    "ROUTE_AMBIGUOUS",
    "ENTITY_AMBIGUOUS",
    "QUERY_INVALID",
    "QUERY_UNSUPPORTED",
    "QUERY_EMPTY",
    "PERMISSION_DENIED",
    "QUERY_LIMIT_EXCEEDED",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "CHECKPOINT_UNAVAILABLE",
    "MODEL_OUTPUT_INVALID",
    "RESULT_SET_EXPIRED",
    "ACTION_ALREADY_CONSUMED",
    "ACTION_EXPIRED",
    "ACTION_INVALID",
    "TURN_IN_PROGRESS",
    "IDEMPOTENCY_KEY_REUSED",
    "INTERNAL_ERROR",
    "AI_UNAVAILABLE",
    "QUALITY_NOT_PASSED",
    "CUSTOMER_NOT_FOUND",
    "CRM_WRITE_REJECTED",
    "UNKNOWN_ACTION_NOMINATED",
    "UNKNOWN_COMMIT_RESULT",
    "CONFIGURATION_ERROR",
    "REQUEST_PROTOCOL_ERROR",
    "AUTHENTICATION_ERROR",
    "STATE_CONFLICT",
    "RETRYABLE_DEPENDENCY_FAILURE",
    "STRUCTURING_UNAVAILABLE",
    "QUALITY_GATE_UNAVAILABLE",
]


class AgentUIContractModel(LegacyCompatibleModel):
    """Forbid undeclared protocol fields at every nested boundary."""

    model_config = ConfigDict(extra="forbid", strict=True)


class AgentUIValue(AgentUIContractModel):
    kind: Literal["text", "number", "money", "date", "datetime", "boolean", "status", "link"]
    value: str | int | float | bool | None
    display: str | None = Field(default=None, max_length=10000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)

    @model_validator(mode="after")
    def validate_value_kind(self) -> Self:
        value = self.value
        if self.kind in {"number", "money"} and value is not None:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{self.kind} value must be numeric")
        elif self.kind == "boolean" and value is not None and not isinstance(value, bool):
            raise ValueError("boolean value must be boolean")
        elif self.kind not in {"number", "money", "boolean"} and value is not None and not isinstance(value, str):
            raise ValueError(f"{self.kind} value must be a string")
        if self.currency is not None and self.kind != "money":
            raise ValueError("currency is only valid for money values")
        return self


class AgentUIActionBase(AgentUIContractModel):
    action_id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)


class OpenEntityAction(AgentUIActionBase):
    type: Literal["open_entity"]


class QueryRefinementAction(AgentUIActionBase):
    type: Literal["query_refinement"]


class StartWorkflowAction(AgentUIActionBase):
    type: Literal["start_workflow"]


class SubmitInteractionAction(AgentUIActionBase):
    type: Literal["submit_interaction"]


class RetryAction(AgentUIActionBase):
    type: Literal["retry"]


AgentUIAction: TypeAlias = Annotated[
    OpenEntityAction | QueryRefinementAction | StartWorkflowAction | SubmitInteractionAction | RetryAction,
    Field(discriminator="type"),
]


class AgentUIBlockBase(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)


class TextBlock(AgentUIBlockBase):
    type: Literal["text"]
    format: Literal["plain", "markdown"]
    text: str = Field(
        max_length=10000,
        json_schema_extra={"not": {"pattern": RAW_HTML_PATTERN}},
    )

    @model_validator(mode="after")
    def validate_text_format(self) -> Self:
        if self.format == "markdown":
            validate_agent_markdown(self.text)
        elif contains_raw_html(self.text):
            raise ValueError("text blocks must not contain raw HTML")
        return self


class EntityField(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    value: AgentUIValue


class EntityListItem(AgentUIContractModel):
    entity_ref: EntityRef


class EntityListBlock(AgentUIBlockBase):
    type: Literal["entity_list"]
    entity_type: CRMResource
    items: list[EntityListItem] = Field(default_factory=list, max_length=100)
    total: int = Field(ge=0)
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_entity_references(self) -> Self:
        for item in self.items:
            entity_ref = item.entity_ref
            if entity_ref.resource != self.entity_type:
                raise ValueError("entity resource must match entity_type")
            if entity_ref.result_set_id != self.result_set_id:
                raise ValueError("entity result_set_id must match list result_set_id")
        return self


class EntityCardSection(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    title: str | None = Field(default=None, max_length=200)
    fields: list[EntityField] = Field(default_factory=list, max_length=12)


class EntityCardBlock(AgentUIBlockBase):
    type: Literal["entity_card"]
    entity_type: CRMResource
    ref_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    sections: list[EntityCardSection] = Field(default_factory=list, max_length=8)
    actions: list[AgentUIAction] = Field(default_factory=list, max_length=5)


class TableColumn(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    align: Literal["left", "center", "right"] = "left"


class TableCell(AgentUIContractModel):
    column_key: str = Field(min_length=1, max_length=128)
    value: AgentUIValue


class TableRow(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)
    cells: list[TableCell] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def require_unique_column_keys(self) -> Self:
        column_keys = [cell.column_key for cell in self.cells]
        if len(column_keys) != len(set(column_keys)):
            raise ValueError("table row column_key values must be unique")
        return self


class TableBlock(AgentUIBlockBase):
    type: Literal["table"]
    columns: list[TableColumn] = Field(min_length=1, max_length=20)
    rows: list[TableRow] = Field(default_factory=list, max_length=100)
    caption: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def validate_table_shape(self) -> Self:
        column_keys = [column.key for column in self.columns]
        if len(column_keys) != len(set(column_keys)):
            raise ValueError("table column keys must be unique")
        allowed_keys = set(column_keys)
        for row in self.rows:
            if any(cell.column_key not in allowed_keys for cell in row.cells):
                raise ValueError("table row references an unknown column_key")
        return self


class TimelineItem(AgentUIContractModel):
    id: str = Field(min_length=1, max_length=128)
    occurred_at: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=10000)
    actor: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=128)


class TimelineBlock(AgentUIBlockBase):
    type: Literal["timeline"]
    items: list[TimelineItem] = Field(default_factory=list, max_length=100)


ProcessItemStatus: TypeAlias = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "WAITING",
    "FAILED",
    "CANCELLED",
    "SKIPPED",
]


class ProcessItem(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    title: str = Field(min_length=1, max_length=200)
    status: ProcessItemStatus
    description: str | None = Field(default=None, max_length=2_000)


class ProcessBlock(AgentUIBlockBase):
    """Compact execution-process projection; distinct from business timelines."""

    type: Literal["process"]
    title: str = Field(min_length=1, max_length=200)
    items: list[ProcessItem] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def require_unique_item_keys(self) -> Self:
        keys = [item.key for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("process item keys must be unique")
        return self


class AgentUIMetric(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    value: AgentUIValue
    change: AgentUIValue | None = None


class MetricGroupBlock(AgentUIBlockBase):
    type: Literal["metric_group"]
    metrics: list[AgentUIMetric] = Field(min_length=1, max_length=12)


class NoticeBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"code": None}

    type: Literal["notice"]
    tone: Literal["info", "success", "warning"]
    title: str | None = Field(default=None, max_length=200)
    text: str = Field(min_length=1, max_length=10000)
    code: Literal["PROPOSAL_UNAVAILABLE"] | None = None


class ErrorBlock(AgentUIBlockBase):
    type: Literal["error"]
    code: AgentErrorCode
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)
    retryable: bool
    trace_id: str | None = Field(default=None, min_length=1, max_length=128)


class InteractionOption(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"depends_on_value": None}

    value: str = Field(min_length=1, max_length=500)
    label: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    group: str | None = Field(default=None, max_length=40)
    disabled: bool = False
    depends_on_value: str | None = Field(default=None, min_length=1, max_length=500)


class InteractionField(AgentUIContractModel):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "source_label": None,
        "depends_on_key": None,
        "error_message": None,
        "suggestions": [],
        "read_only": False,
        "group": None,
    }
    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=200)
    field_type: Literal["text", "textarea", "number", "date", "datetime", "select", "multi_select", "boolean"]
    required: bool = False
    placeholder: str | None = Field(default=None, max_length=200)
    default_value: JsonValue = None
    min_length: int | None = Field(default=None, ge=0, le=10000)
    max_length: int | None = Field(default=None, ge=1, le=10000)
    minimum: float | None = None
    maximum: float | None = None
    options: list[InteractionOption] = Field(default_factory=list, max_length=50)
    # Provenance tag for a prefilled value, e.g. "来自原文"; display-only.
    source_label: str | None = Field(default=None, max_length=40)
    depends_on_key: str | None = Field(default=None, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    error_message: str | None = Field(default=None, min_length=1, max_length=500)
    # Server-offered one-tap values for a text field (e.g. 生产环境 / 测试环境); tapping only fills the field.
    suggestions: list[str] = Field(default_factory=list, max_length=8)
    read_only: bool = False
    # Title of the fold an optional field renders under; folding is display-only, its value is still submitted.
    group: str | None = Field(default=None, min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_field_constraints(self) -> Self:
        if self.min_length is not None and self.max_length is not None and self.min_length > self.max_length:
            raise ValueError("min_length cannot exceed max_length")
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum cannot exceed maximum")
        if self.field_type in {"select", "multi_select"} and not self.options:
            raise ValueError("select fields require options")
        if self.field_type not in {"select", "multi_select"} and self.options:
            raise ValueError("options are only valid for select fields")
        if self.depends_on_key is not None and self.field_type not in {"select", "multi_select"}:
            raise ValueError("depends_on_key is only valid for select fields")
        if self.depends_on_key is None and any(option.depends_on_value is not None for option in self.options):
            raise ValueError("dependent options require depends_on_key")
        if len({option.value for option in self.options}) != len(self.options):
            raise ValueError("interaction field option values must be unique")
        if self.field_type in {"text", "textarea"} and (self.min_length is None or self.max_length is None):
            raise ValueError("text fields require min_length and max_length")
        if self.field_type == "number" and (self.minimum is None or self.maximum is None):
            raise ValueError("number fields require minimum and maximum")
        return self


class InteractionConfirmationFact(AgentUIContractModel):
    key: str = Field(min_length=1, max_length=128, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=10_000)
    group: Literal["write", "activity_kind", "context", "score"] = "write"
    status_label: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=1000)
    options: list[InteractionOption] = Field(default_factory=list, max_length=10)


class OpenFollowUpDispositionCardItem(AgentUIContractModel):
    item_id: str = Field(min_length=1, max_length=32)
    title: str = Field(min_length=1, max_length=255)
    owner_line: str | None = Field(default=None, max_length=300)
    related: bool = False
    evidence_quote: str | None = Field(default=None, max_length=255)
    evidence_reason: str | None = Field(default=None, max_length=500)
    state: Literal["current", "waiting", "complete", "hold", "skip", "failed", "unknown"]
    result_title: str | None = Field(default=None, max_length=80)
    result_message: str | None = Field(default=None, max_length=500)


# Secondary commands are closed: one per surface, never a second primary action.
_CONFIRMATION_SECONDARY_ACTION = "request_edit"
_DISPOSITION_SECONDARY_ACTION = "suppress_week"
_CANCEL_REASON_VALUES = frozenset({"wrong_customer", "wrong_content", "should_not_record", "other"})
_CANCELLABLE_FORM_ACTIONS = frozenset({"create_opportunity_proposal", "edit_confirmation"})


@cache
def _cancellable_form_actions() -> frozenset[str]:
    """Fixed form actions plus every direct-create entity form the Capability Registry declares."""
    # Imported lazily: the registry pulls in the assistant forms, which build on these UI schemas.
    from app.services.assistant.capability_registry import ENTITIES

    return _CANCELLABLE_FORM_ACTIONS | {entry.business_action for entry in ENTITIES.values()}


class InteractionBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {
        "secondary_action": None,
        "cancel_reasons": [],
        "disposition_visible_count": None,
        "subject": None,
        "form_revision": None,
        "gate_stage": None,
    }

    type: Literal["interaction"]
    interaction_id: str = Field(min_length=1, max_length=128)
    interaction_type: Literal["choice", "form", "confirmation", "text_input"]
    business_action: str | None = Field(default=None, min_length=1, max_length=128)
    allow_cancel: bool = False
    presentation: Literal["COMPACT_TASK_COMPLETION", "OPEN_FOLLOW_UP_DISPOSITION"] | None = None
    disposition_items: list[OpenFollowUpDispositionCardItem] = Field(default_factory=list, max_length=100)
    state: Literal["ACTIVE", "SUBMITTED", "EXPIRED", "CANCELLED", "READ_ONLY"]
    prompt: str = Field(min_length=1, max_length=10000)
    # The customer an entity form saves into, rendered as the customer line under the title.
    subject: EntityRef | None = None
    hint: str | None = Field(default=None, max_length=400)
    fields: list[InteractionField] = Field(default_factory=list, max_length=20)
    facts: list[InteractionConfirmationFact] = Field(default_factory=list, max_length=20)
    options: list[InteractionOption] = Field(default_factory=list, max_length=100)
    selection_mode: Literal["single", "multiple"] | None = None
    min_selections: int | None = Field(default=None, ge=0, le=100)
    max_selections: int | None = Field(default=None, ge=1, le=100)
    allow_blank: bool | None = None
    submit_on_select: bool = False
    submit_label: str = Field(default="提交", min_length=1, max_length=200)
    submit_action_id: str | None = Field(min_length=1, max_length=128)
    submitted_values: dict[str, JsonValue] | None = None
    secondary_action: InteractionOption | None = None
    cancel_reasons: list[InteractionOption] = Field(default_factory=list, max_length=4)
    # How many disposition rows start expanded; the rest stay behind one summary row.
    disposition_visible_count: int | None = Field(default=None, ge=1, le=100)
    # Active activity confirmation only: echoed by revise_confirmation_metadata to edit metadata in place.
    form_revision: int | None = Field(default=None, ge=0)
    # collect_field only: which of the dual gates (s05) asked; the client badges the two differently.
    gate_stage: Literal["quality", "next_action"] | None = None

    @model_validator(mode="after")
    def validate_interaction_shape(self) -> Self:
        if self.gate_stage is not None and self.business_action != "collect_field":
            raise ValueError("gate_stage is only valid on collect_field")
        if self.state == "ACTIVE" and self.submit_action_id is None:
            raise ValueError("active interaction requires submit_action_id")
        if self.state != "ACTIVE" and self.submit_action_id is not None:
            raise ValueError("non-active interaction cannot expose submit_action_id")
        if self.allow_cancel and not (
            (self.business_action == "provide_follow_up_content" and self.interaction_type in {"text_input", "form"})
            or (self.business_action in _cancellable_form_actions() and self.interaction_type == "form")
        ):
            raise ValueError("cancellation is only available for follow-up content input and assistant forms")
        if len({option.value for option in self.options}) != len(self.options):
            raise ValueError("interaction option values must be unique")
        if (
            self.min_selections is not None
            and self.max_selections is not None
            and self.min_selections > self.max_selections
        ):
            raise ValueError("min_selections cannot exceed max_selections")
        if self.presentation == "COMPACT_TASK_COMPLETION" and (
            self.interaction_type != "choice"
            or self.selection_mode != "single"
            or self.min_selections != 1
            or self.max_selections != 1
            or not self.submit_on_select
            or len(self.options) != 1
            or self.disposition_items
        ):
            raise ValueError("compact task completion requires one submit-on-select choice")
        if self.presentation == "OPEN_FOLLOW_UP_DISPOSITION":
            # Previously persisted cards may still describe the old three-way
            # decision, but may never expose it as an active interaction.
            archived_legacy = (
                self.state != "ACTIVE"
                and self.selection_mode == "single"
                and self.min_selections == self.max_selections == 1
                and len(self.options) <= 50
            )
            batch = (
                self.selection_mode == "multiple"
                and self.min_selections == 0
                and self.max_selections == len(self.options)
                and [option.value for option in self.options] == [item.item_id for item in self.disposition_items]
            )
            if (
                self.interaction_type != "choice"
                or not (batch or archived_legacy)
                or self.submit_on_select
                or not self.disposition_items
            ):
                raise ValueError("open follow-up disposition requires one optional checkbox per frozen task")
        else:
            if self.disposition_items or self.disposition_visible_count is not None:
                raise ValueError("disposition items and link require the open follow-up presentation")
            if len(self.options) > 50 or (self.max_selections is not None and self.max_selections > 50):
                raise ValueError("generic interactions support at most 50 options")

        if self.interaction_type == "choice":
            if (
                self.fields
                or not self.options
                or self.selection_mode is None
                or self.min_selections is None
                or self.max_selections is None
                or self.allow_blank is not None
            ):
                raise ValueError("choice interaction requires options, selection_mode, and selection bounds only")
            if self.max_selections > len(self.options):
                raise ValueError("max_selections cannot exceed option count")
            if self.selection_mode == "single" and self.max_selections != 1:
                raise ValueError("single choice requires max_selections=1")
        elif self.interaction_type == "form":
            if (
                not self.fields
                or self.options
                or self.selection_mode is not None
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is not None
            ):
                raise ValueError("form interaction requires fields and no top-level choice constraints")
        elif self.interaction_type == "confirmation":
            option_values = {option.value for option in self.options}
            if (
                self.fields
                or len(self.options) != 2
                or self.selection_mode != "single"
                or option_values != {"confirm", "cancel"}
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is not None
            ):
                raise ValueError("confirmation requires exactly one confirm and one cancel option")
        elif self.interaction_type == "text_input":
            valid_text_field = len(self.fields) == 1 and self.fields[0].field_type in {"text", "textarea"}
            field = self.fields[0] if valid_text_field else None
            if (
                not valid_text_field
                or field is None
                or field.min_length is None
                or field.max_length is None
                or self.options
                or self.selection_mode is not None
                or self.min_selections is not None
                or self.max_selections is not None
                or self.allow_blank is None
            ):
                raise ValueError("text_input requires one bounded text field and allow_blank")
            if not self.allow_blank and field.min_length == 0:
                raise ValueError("non-blank text_input requires min_length greater than zero")
        if self.submit_on_select:
            if self.interaction_type == "choice":
                valid_submit_shape = (
                    self.selection_mode == "single"
                    and self.min_selections == 1
                    and self.max_selections == 1
                )
            elif self.interaction_type == "confirmation":
                # A confirmation is intrinsically a single binary decision; it
                # does not need the generic choice selection bounds.
                valid_submit_shape = self.selection_mode == "single"
            else:
                valid_submit_shape = False
            if not valid_submit_shape:
                raise ValueError("submit_on_select requires an exact single-choice interaction")
        if self.facts and self.interaction_type != "confirmation":
            raise ValueError("facts are only valid for confirmation interactions")
        if self.secondary_action is not None:
            expected = (
                _CONFIRMATION_SECONDARY_ACTION
                if self.interaction_type == "confirmation"
                else _DISPOSITION_SECONDARY_ACTION
                if self.presentation == "OPEN_FOLLOW_UP_DISPOSITION"
                else None
            )
            if self.state != "ACTIVE" or self.secondary_action.value != expected:
                raise ValueError("secondary_action is limited to confirmation edit and disposition weekly suppression")
        if self.cancel_reasons:
            values = [reason.value for reason in self.cancel_reasons]
            if (
                self.interaction_type != "confirmation"
                or self.state != "ACTIVE"
                or len(set(values)) != len(values)
                or not set(values) <= _CANCEL_REASON_VALUES
            ):
                raise ValueError("cancel_reasons are unique closed reasons on an active confirmation")
        return self


class ActionResultBlock(AgentUIBlockBase):
    _omit_unused_extensions: ClassVar[dict[str, object]] = {"subject": None, "hint": None}

    type: Literal["action_result"]
    action_id: str = Field(min_length=1, max_length=128)
    status: Literal["SUCCESS", "FAILED", "CANCELLED"]
    title: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)
    entity_ref: EntityRef | None = None
    # The owning customer; its name on the customer line links to the customer page.
    subject: EntityRef | None = None
    # A short follow-up note folded into the result instead of a second display block.
    hint: str | None = Field(default=None, min_length=1, max_length=400)


class PaginationBlock(AgentUIBlockBase):
    type: Literal["pagination"]
    result_set_id: str = Field(min_length=1, max_length=128)
    range_start: int = Field(ge=1)
    range_end: int = Field(ge=1)
    total: int | None = Field(default=None, ge=0)
    previous_action_id: str | None = Field(default=None, min_length=1, max_length=128)
    next_action_id: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_range(self) -> Self:
        if self.range_end < self.range_start:
            raise ValueError("range_end cannot be less than range_start")
        if self.total is not None and self.range_end > self.total:
            raise ValueError("range_end cannot exceed total")
        return self


CompositePart: TypeAlias = Annotated[
    TextBlock
    | EntityListBlock
    | EntityCardBlock
    | TableBlock
    | TimelineBlock
    | MetricGroupBlock
    | NoticeBlock
    | ErrorBlock
    | ActionResultBlock
    | PaginationBlock,
    Field(discriminator="type"),
]


class CompositeBlock(AgentUIBlockBase):
    """One display slot holding several read-only parts; never interaction or process."""

    type: Literal["composite"]
    blocks: list[CompositePart] = Field(min_length=2, max_length=28)


AgentUIBlock: TypeAlias = Annotated[
    TextBlock
    | EntityListBlock
    | EntityCardBlock
    | TableBlock
    | TimelineBlock
    | ProcessBlock
    | MetricGroupBlock
    | NoticeBlock
    | ErrorBlock
    | InteractionBlock
    | ActionResultBlock
    | PaginationBlock
    | CompositeBlock,
    Field(discriminator="type"),
]


class TurnUIPlan(AgentUIContractModel):
    """Optional model-proposed display plan; each raw block is validated on projection."""

    capability: str | None = Field(default=None, min_length=1, max_length=64)
    blocks: list[dict[str, JsonValue]] = Field(default_factory=list, max_length=30)


class AgentUIMetadata(AgentUIContractModel):
    display: AgentUIMessageDisplay = "MESSAGE"
    route: Literal["QUERY", "WORKFLOW", "CLARIFY", "CHITCHAT"] | None = None
    result_set_id: str | None = Field(default=None, min_length=1, max_length=128)
    accessibility_label: str | None = Field(default=None, max_length=10000)


class AgentUIEnvelope(AgentUIContractModel):
    schema_version: Literal["crm.agent.ui.v1"]
    message_id: int = Field(gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    role: Literal["user", "assistant", "system"]
    state: Literal["streaming", "final", "failed"]
    blocks: list[AgentUIBlock] = Field(max_length=30)
    suggested_actions: list[AgentUIAction] = Field(default_factory=list, max_length=10)
    metadata: AgentUIMetadata

    @model_validator(mode="after")
    def require_unique_ids(self) -> Self:
        block_ids = [block.id for block in self.blocks]
        block_ids.extend(part.id for block in self.blocks if isinstance(block, CompositeBlock) for part in block.blocks)
        if len(block_ids) != len(set(block_ids)):
            raise ValueError("block ids must be unique within an envelope")
        action_ids = [action.action_id for action in self.suggested_actions]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("suggested action ids must be unique within an envelope")
        return self


class AppendTextOperation(AgentUIContractModel):
    op: Literal["append_text"]
    block_id: str = Field(min_length=1, max_length=128)
    delta: str = Field(min_length=1, max_length=10000)


class UpsertBlockOperation(AgentUIContractModel):
    """Replace one temporary block projection with its latest typed snapshot."""

    op: Literal["upsert_block"]
    block: AgentUIBlock


AgentUIStreamOperation: TypeAlias = Annotated[
    AppendTextOperation | UpsertBlockOperation,
    Field(discriminator="op"),
]


class AgentUIDeltaStreamEvent(AgentUIContractModel):
    event: Literal["agent_ui"]
    phase: Literal["delta"]
    message_id: int | None = Field(default=None, gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1)
    operations: list[AgentUIStreamOperation] = Field(min_length=1, max_length=100)


class AgentUIFinalStreamEvent(AgentUIContractModel):
    event: Literal["agent_ui"]
    phase: Literal["final"]
    message_id: int = Field(gt=0)
    turn_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1)
    message: AgentUIEnvelope

    @model_validator(mode="after")
    def validate_authoritative_message(self) -> Self:
        if self.message.state != "final":
            raise ValueError("final stream message must have final state")
        if self.message.message_id != self.message_id or self.message.turn_id != self.turn_id:
            raise ValueError("final stream identity must match message envelope")
        return self


class AgentTransportErrorEvent(AgentUIContractModel):
    event: Literal["transport_error"]
    code: AgentErrorCode
    message: str = Field(min_length=1, max_length=10000)
    retryable: bool
    session_id: int | None = Field(default=None, gt=0)
    status_code: int | None = Field(default=None, ge=400, le=599)


AgentUIStreamEvent: TypeAlias = Annotated[
    AgentUIDeltaStreamEvent | AgentUIFinalStreamEvent,
    Field(discriminator="phase"),
]


class TextAgentInput(AgentUIContractModel):
    type: Literal["text"]
    text: str = Field(min_length=1, max_length=10000)

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("text cannot be blank")
        return value


class InteractionSubmissionInput(AgentUIContractModel):
    type: Literal["interaction_submission"]
    action_id: str = Field(min_length=1, max_length=128)
    values: JsonDict


class EntityActionInput(AgentUIContractModel):
    type: Literal["entity_action"]
    action_id: str = Field(min_length=1, max_length=128)


AgentChatInput: TypeAlias = Annotated[
    TextAgentInput | InteractionSubmissionInput | EntityActionInput,
    Field(discriminator="type"),
]


class AgentChatRequest(AgentUIContractModel):
    session_id: int | None = Field(default=None, gt=0)
    session_key: str | None = Field(default=None, min_length=1, max_length=64)
    client_request_id: UUID = Field(strict=False)
    input: AgentChatInput
