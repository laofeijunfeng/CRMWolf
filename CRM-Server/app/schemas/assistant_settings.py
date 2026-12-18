"""Request and view models for the assistant settings routes (CRM-294)."""

from __future__ import annotations

from datetime import datetime  # noqa: TC003 -- Pydantic resolves annotations at runtime.
from typing import Literal, Self, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ConventionKind: TypeAlias = Literal["guidance", "knowledge"]
ConventionStatus: TypeAlias = Literal["draft", "published", "disabled"]
FeedbackSharing: TypeAlias = Literal["always", "ask", "never"]
FeedbackRating: TypeAlias = Literal["useful", "not_useful"]


class _SettingsModel(BaseModel):
    """Closed model: an unknown field is rejected at the boundary."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("title", "body", "content", "role_text", "answer_style_text", mode="before", check_fields=False)
    @classmethod
    def _strip_surrounding_whitespace(cls, value: object) -> object:
        # Surrounding whitespace never counts toward a length limit, so blank text is rejected.
        return value.strip() if isinstance(value, str) else value


class PreferenceMeaningInput(_SettingsModel):
    ambiguity_key: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=64)


class AssistantPreferenceUpdate(_SettingsModel):
    """A PUT carries the whole preference; whatever it leaves out is cleared."""

    role_text: str = Field(default="", max_length=500)
    answer_style_text: str = Field(default="", max_length=500)
    default_meanings: list[PreferenceMeaningInput] = Field(default_factory=list, max_length=10)
    feedback_sharing: FeedbackSharing = "ask"

    @model_validator(mode="after")
    def one_meaning_per_term(self) -> Self:
        keys = [item.ambiguity_key for item in self.default_meanings]
        if len(set(keys)) != len(keys):
            raise ValueError("同一个说法只能选一个默认含义")
        return self


class PreferenceMeaningView(_SettingsModel):
    ambiguity_key: str
    value: str
    term: str
    label: str


class AssistantPreferenceView(_SettingsModel):
    role_text: str
    answer_style_text: str
    default_meanings: list[PreferenceMeaningView]
    feedback_sharing: FeedbackSharing
    updated_at: str | None


class AmbiguityCandidateView(_SettingsModel):
    value: str
    label: str
    definition: str


class AmbiguityTermView(_SettingsModel):
    key: str
    term: str
    candidates: list[AmbiguityCandidateView]


class ConventionCreateRequest(_SettingsModel):
    kind: ConventionKind
    title: str = Field(min_length=1, max_length=100)
    body: str = Field(min_length=1, max_length=100_000)


class ConventionUpdateRequest(_SettingsModel):
    title: str | None = Field(default=None, min_length=1, max_length=100)
    body: str | None = Field(default=None, min_length=1, max_length=100_000)
    expected_version: int = Field(ge=0)

    @model_validator(mode="after")
    def names_a_change(self) -> Self:
        if self.title is None and self.body is None:
            raise ValueError("至少修改标题或正文")
        return self


class ConventionPublishRequest(_SettingsModel):
    expected_version: int = Field(ge=0)


class ConventionEnabledRequest(_SettingsModel):
    enabled: bool
    expected_version: int = Field(ge=0)


class ConventionDeleteRequest(_SettingsModel):
    expected_version: int = Field(ge=0)


class ConventionView(_SettingsModel):
    public_id: str
    kind: ConventionKind
    title: str
    # What the reader may see: the published body, or the draft for a convention manager.
    body: str
    # Unpublished edits; only a convention manager is told that a draft differs from the published body.
    draft_body: str | None
    status: ConventionStatus
    enabled: bool
    version: int
    published_at: datetime | None
    last_modified_time: datetime


class SavedQuestionWrite(_SettingsModel):
    title: str = Field(min_length=1, max_length=60)
    content: str = Field(min_length=1, max_length=2000)


class SavedQuestionCreateRequest(SavedQuestionWrite):
    client_request_id: str = Field(min_length=8, max_length=128)


class SavedQuestionView(_SettingsModel):
    public_id: str
    title: str
    content: str
    last_modified_time: datetime


class FeedbackRequest(_SettingsModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    rating: FeedbackRating
    share_consent: bool = False


class FeedbackResponse(_SettingsModel):
    rating: FeedbackRating
    shared: bool
