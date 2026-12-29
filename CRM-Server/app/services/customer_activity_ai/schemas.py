"""Structured output schemas for customer activity AI workflows."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, TypedDict

from pydantic import BaseModel, Field, field_validator, model_validator


class ActivityParticipants(BaseModel):
    internal: list[str] = Field(default_factory=list)
    customer: list[str] = Field(default_factory=list)


class ActivityActionItem(BaseModel):
    owner: str = ""
    action: str = ""
    due_date: str | None = None
    item_id: str | None = Field(None, description="行动项稳定 ID，由服务端生成，模型不可指定")


class ActivityContent(BaseModel):
    content: str = Field(
        ...,
        description="必填：完整整理后的结构化 Markdown 活动正文，必须覆盖原文所有事实点（简短 1-2 句写自然句；2-4 个要点用 - **标签**：说明 列表；较长、多议题或会议纪要用 ### 小标题按业务语义分节；风险写入 > [!WARNING] 提示块；禁止原始 HTML 标签），不要摘要化、压缩或删除关键事实。",
    )
    participants: ActivityParticipants = Field(
        default_factory=ActivityParticipants,
        description="参会或参与沟通人员（我方 internal、客户方 customer），无则各自空数组。",
    )
    action_items: list[ActivityActionItem] = Field(
        default_factory=list,
        description="明确带负责人或事项的行动项列表，无则空数组。",
    )
    risks: list[str] = Field(default_factory=list, description="原文提到的风险、阻碍、异议或不确定性。")
    next_action: str = Field("", description="下一步动作，忠于原文，不要编造。")
    next_follow_time_text: str = Field("", description="原文中的下次跟进时间表达。")
    next_action_absence_reason: str = Field("", description="明确暂无下一步行动的用户原话原因，不是行动。")


class ActivityStructuringResult(BaseModel):
    title: str | None = Field(default=None, description="简短活动或会议主题标题。")
    summary: str = Field(
        ...,
        description="必填：面向 CRM 列表展示的结构化 Markdown 正文（简短 1-2 句写自然句；2-4 个要点用 - **标签**：说明 列表；较长、多议题或会议纪要用 ### 小标题分节；风险写入 > [!WARNING] 提示块；保留原文手写 Markdown；禁止输出原始 HTML 标签）。",
    )
    brief_summary: str = Field(
        "",
        description="一句话摘要：30-50 个汉字的一句纯文本，只写原文事实（谁、什么进展或结论），不加 Markdown、不加主观评价、不编造。",
    )
    next_action: str | None = Field(default=None, description="明确的下一步行动，忠于原文，无则 null。")
    content_json: ActivityContent = Field(
        ...,
        description="必填：完整的活动结构化字段对象，必须填写 content 及原文包含的 participants、action_items、risks、next_action、next_follow_time_text、next_action_absence_reason，禁止省略或整体置空。",
    )


def normalize_legacy_activity_content(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Normalize legacy meeting/follow-up draft payloads into the unified ActivityContent shape."""

    out: dict[str, Any] = dict(raw) if isinstance(raw, Mapping) else {}
    if not str(out.get("content") or "").strip():
        key_minutes = out.get("key_minutes")
        if isinstance(key_minutes, list):
            joined = "\n".join(str(item).strip() for item in key_minutes if str(item or "").strip())
            out["content"] = joined
        elif isinstance(key_minutes, str) and key_minutes.strip():
            out["content"] = key_minutes.strip()
        else:
            out.setdefault("content", "")
    if not str(out.get("next_action") or "").strip():
        legacy_next = out.get("next_step_summary")
        if isinstance(legacy_next, str) and legacy_next.strip():
            out["next_action"] = legacy_next.strip()
    return out

class PrincipleScore(BaseModel):
    score: int = Field(0, ge=0)
    max_score: int = Field(0, ge=0)
    comment: str = ""


class ActivityEvaluationResult(BaseModel):
    score: int = Field(0, ge=0, le=100)
    is_valid: bool = False
    reason: str = ""
    principle_scores: dict[str, PrincipleScore] = Field(default_factory=dict)
    supplement_question: str | None = None

    @model_validator(mode="after")
    def enforce_validity_threshold(self) -> ActivityEvaluationResult:
        self.is_valid = self.score >= 60
        return self

    @field_validator("reason")
    @classmethod
    def trim_reason(cls, value: str) -> str:
        value = (value or "").strip()
        return value[:120] or "缺少可接力的关键信息或明确下一步动作。"


class CustomerActivityAIFinalResult(BaseModel):
    """Pure-computation output consumed by the atomic activity write seam."""

    title: str | None = None
    content_json: dict[str, Any] = Field(default_factory=dict)
    summary: str | None = None
    brief_summary: str | None = None
    next_action: str | None = None
    next_action_source: str | None = None
    next_follow_time: datetime | None = None
    next_follow_time_source: str | None = None
    effectiveness_score: int | None = Field(default=None, ge=0, le=100)
    effectiveness_is_valid: bool | None = None
    effectiveness_reason: str | None = None
    effectiveness_detail: dict[str, Any] | None = None


class CustomerActivityAIState(TypedDict, total=False):
    activity_id: int
    team_id: int
    run_id: str
    expected_activity_revision: int | None
    original_context: dict[str, Any]
    context: dict[str, Any]
    structure_result: dict[str, Any]
    evaluation_result: dict[str, Any]
    events: list[dict[str, Any]]
