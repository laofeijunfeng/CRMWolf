"""Typed neutral LLM contracts for activity kind and canonical structuring."""

# ruff: noqa: RUF001

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.services.customer_activity_ai.schemas import ActivityContent  # noqa: TC001

ActivityKind = Literal["FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"]
CanonicalActivityKind = Literal[
    "PHONE_FOLLOW_UP",
    "WECHAT_FOLLOW_UP",
    "EMAIL_FOLLOW_UP",
    "VISIT_FOLLOW_UP",
    "OTHER_FOLLOW_UP",
    "ONLINE_MEETING",
    "OFFLINE_MEETING",
]


NoiseKind = Literal["SPEAKER_TIMESTAMP", "CHANNEL_MENTION"]


class ModelNoiseSpan(BaseModel):
    """One quoted span the model calls recording noise. The server verifies it before use."""

    model_config = ConfigDict(extra="forbid")

    kind: NoiseKind
    raw_text: str = Field(min_length=1, max_length=40)
    quote_start: int | None = Field(default=None, ge=0, description="服务端自动定位，填 null")
    quote_end: int | None = Field(default=None, ge=0, description="服务端自动定位，填 null")


class KindDecision(BaseModel):
    """Model nomination of one activity channel. The server decides whether it can be frozen."""

    model_config = ConfigDict(extra="forbid")

    kind: CanonicalActivityKind | ActivityKind | Literal["UNCLEAR"] = "UNCLEAR"
    reason: str = Field(default="", max_length=200)
    confidence: float = Field(default=0, ge=0, le=1)
    evidence_quote: str = Field(default="", max_length=200)
    channels: list[CanonicalActivityKind] = Field(default_factory=list, max_length=7)
    noise_spans: list[ModelNoiseSpan] = Field(default_factory=list, max_length=50)


TimeRole = Literal["CUSTOMER_COMMITMENT", "SALES_FOLLOW_UP", "COMMUNICATION_TIME"]


class ModelDraftAction(BaseModel):
    """One action the model read in the communication, bound to a quote. Its due date is typed: ISO, or empty."""

    model_config = ConfigDict(extra="forbid")

    action_ref: str = Field(min_length=1, max_length=64)
    owner_role: Literal["CUSTOMER", "SALES", "INTERNAL", "OTHER"]
    owner_text: str = Field(default="", max_length=80)
    action_text: str = Field(min_length=1, max_length=500)
    action_status: Literal["PLANNED", "COMPLETED", "COMMITTED", "UNKNOWN"]
    due: str = Field(default="", max_length=32, description="这个动作的日期，ISO 日期或日期时间；没有日期留空")
    evidence_quote: str = Field(min_length=1, max_length=500)
    quote_start: int | None = Field(default=None, ge=0, description="服务端自动定位，填 null")
    quote_end: int | None = Field(default=None, ge=0, description="服务端自动定位，填 null")


class StructuredActivity(BaseModel):
    """Unified activity structuring output mapped into the task draft."""

    model_config = ConfigDict(extra="forbid")

    customer_name: str = Field(default="", max_length=500, description="客户名称文本，仅作查找线索")
    meeting_subject: str = Field(default="", max_length=500, description="会议或活动主题，普通跟进无明确主题可留空")
    brief_summary: str = Field(
        default="",
        description="一句话摘要：30-50 个汉字的一句纯文本，只写原文事实，不加 Markdown、不加主观评价",
    )
    content: str = Field(default="", max_length=20000, description="留空，统一填写在 content_json.content 中")
    participants: str = Field(default="", max_length=2000, description="我方与客户方参与人员摘要，无则留空")
    next_action: str = Field(default="", max_length=4000, description="留空，统一填写在 content_json.next_action 中")
    next_follow_time_text: str = Field(
        default="", max_length=200, description="留空，统一填写在 content_json.next_follow_time_text 中"
    )
    actions: list[ModelDraftAction] = Field(default_factory=list)
    content_json: ActivityContent | None = None


class StructureDraftResult(BaseModel):
    """Normalized structuring result consumed by the coordinator."""

    model_config = ConfigDict(extra="forbid")

    kind_confirmed: ActivityKind
    content: str
    customer_name: str = ""
    next_action: str = ""
    next_follow_time_text: str = ""
    meeting_subject: str = ""
    brief_summary: str = ""
    participants: str = ""
    content_json: dict[str, Any] | None = None
    actions: list[ModelDraftAction] = Field(default_factory=list)
    structuring_model: str = ""


class TimeSlotReading(BaseModel):
    """One time of a logged communication as the model read it: the quoted phrase and its calendar parts.

    The model copies the phrase and fills the parts the phrase states; it never computes a date. The server
    checks that the phrase is in the sentence and owns the calendar.
    """

    model_config = ConfigDict(extra="forbid")

    raw_text: str = Field(default="", max_length=80, description="原话里的连续片段，照抄；留空表示原话没有这类时间")
    action_text: str = Field(
        default="", max_length=200, description="这个时间对应的是哪件事，照原话；沟通时间不需要填"
    )
    owner_text: str = Field(
        default="", max_length=40, description="客户承诺里是谁答应的，照原话（如「左总」「对方」）；其余不填"
    )
    year: int | None = Field(default=None, ge=2000, le=2100)
    year_offset: int | None = Field(default=None, ge=-1, le=2)
    month: int | None = Field(default=None, ge=1, le=12)
    month_offset: int | None = Field(default=None, ge=-12, le=12)
    day: int | None = Field(default=None, ge=1, le=31)
    week_offset: int | None = Field(default=None, ge=-4, le=4)
    weekday: int | None = Field(default=None, ge=1, le=7, description="周一 1 到周日 7")
    day_offset: int | None = Field(default=None, ge=-366, le=366)
    segment: Literal["EARLY", "MID", "LATE"] | None = None
    clock: str | None = Field(
        default=None, max_length=16, description="24 小时制 HH:MM；只说了上午、下午这类时段时留空"
    )
    vague: bool = Field(default=False, description="落不到具体某一天（下周、月底前、过阵子）时为 true，其余字段留空")


class ActivityReading(BaseModel):
    """What one logged communication is and when its three times are, read once by the model.

    The kind fields are the former kind decision. The three times replace the nine temporal roles: when the
    communication happened, when the salesperson acts next (the earliest of several), and what the customer
    promised (each promise separately).
    """

    model_config = ConfigDict(extra="forbid")

    kind: CanonicalActivityKind | ActivityKind | Literal["UNCLEAR"] = "UNCLEAR"
    reason: str = Field(default="", max_length=200)
    confidence: float = Field(default=0, ge=0, le=1)
    evidence_quote: str = Field(default="", max_length=200)
    channels: list[CanonicalActivityKind] = Field(default_factory=list, max_length=7)
    noise_spans: list[ModelNoiseSpan] = Field(default_factory=list, max_length=50)
    communication_time: TimeSlotReading = Field(default_factory=TimeSlotReading)
    next_follow_time: TimeSlotReading = Field(default_factory=TimeSlotReading)
    customer_commitment_time: list[TimeSlotReading] = Field(default_factory=list, max_length=3)
    # Only when the sentence answers a time question: the owner says that date is not fixed or not known.
    undated: bool = False

    def decision(self) -> KindDecision:
        """The kind part of the reading, in the shape the channel and noise steps already read."""

        return KindDecision(
            kind=self.kind,
            reason=self.reason,
            confidence=self.confidence,
            evidence_quote=self.evidence_quote,
            channels=list(self.channels),
            noise_spans=list(self.noise_spans),
        )


class CustomerMention(BaseModel):
    """Customer and optional contact name copied from the utterance. Empty means absent."""

    model_config = ConfigDict(extra="forbid")

    customer_name: str = Field(default="", max_length=500)
    contact_name: str = Field(default="", max_length=100)


class DraftCorrectionItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: Literal[
        "communication_time",
        "activity_kind",
        "contact_name",
        "summary",
        "next_action",
        "next_follow_time",
    ]
    value: str = Field(min_length=1, max_length=500)
    quote: str = Field(min_length=1, max_length=200)


class DraftCorrectionExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edits: list[DraftCorrectionItem] = Field(default_factory=list, max_length=6)
    unsupported_fields: list[str] = Field(default_factory=list, max_length=4)

class OpportunityRankItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)


class OpportunityRank(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ranked: list[OpportunityRankItem] = Field(default_factory=list, max_length=5)


class CurrentComparisonQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segment_id: str = Field(min_length=1, max_length=100)
    quote_start: int = Field(ge=0)
    quote_end: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=500)


class HistoricalComparisonQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=16)
    quote_start: int = Field(ge=0)
    quote_end: int = Field(ge=0)
    quote: str = Field(min_length=1, max_length=120)


class ComparisonCandidate(BaseModel):
    """A nomination tied to an existing action, never a free-form conclusion."""

    model_config = ConfigDict(extra="forbid")

    subject: str = Field(min_length=2, max_length=80)
    action_id: str = Field(min_length=1, max_length=100)
    increment: Literal["NEW_CUSTOMER_CONFIRMATION", "DATE_CHANGED", "NONE"]
    current: CurrentComparisonQuote
    previous: HistoricalComparisonQuote
    previous_date: str | None = Field(default=None, max_length=80)
    current_date: str | None = Field(default=None, max_length=80)


class ChangeJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: Literal["CUSTOMER_COMMITMENT", "SALES_ACTION", "RESCHEDULE", "NO_CHANGE", "INSUFFICIENT_EVIDENCE"]
    candidate: ComparisonCandidate | None = None
