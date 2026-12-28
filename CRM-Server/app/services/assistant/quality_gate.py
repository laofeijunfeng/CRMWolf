"""Canonical follow-up and meeting quality gate before activity confirmation."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

from app.services.assistant.failure_contract import attempt_budget_remaining
from app.services.assistant.model_transport import (
    AssistantLLMError,
    AssistantModelTransport,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)
from app.services.customer_activity_ai.rules import get_activity_evaluation_rubric
from app.services.customer_activity_ai.schemas import (
    ActivityContent,
    ActivityEvaluationResult,
    PrincipleScore,
    normalize_legacy_activity_content,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# ruff: noqa: RUF001

# Below the bar the gate only asks about facts; next action is the separate gate after it (s05).
CONTENT_GAP_QUESTION = "这次沟通里客户明确反馈了什么？请用一两句话补充事实。"
_QUALITY_GATE_CALL_TIMEOUT_SECONDS = 35.0
_QUALITY_GATE_RETRY_MIN_REMAINING_SECONDS = 15.0


class AssistantActivityScore(ActivityEvaluationResult):
    """Require the actual model score rather than accepting the domain default of zero."""

    score: int = Field(..., ge=0, le=100)
    reason: str = Field(..., min_length=1)
    principle_scores: dict[str, PrincipleScore] = Field(..., min_length=1)


class NamedPrincipleScore(PrincipleScore):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1)


class AssistantQualityResponse(BaseModel):
    """Closed wire shape; named dimensions normalize to the existing public score map."""
    model_config = ConfigDict(extra="forbid")
    score: int = Field(ge=0, le=100)
    reason: str = Field(min_length=1)
    principle_scores: list[NamedPrincipleScore] = Field(min_length=1)
    supplement_question: str | None

    def to_activity_score(self) -> AssistantActivityScore:
        if len({item.name for item in self.principle_scores}) != len(self.principle_scores):
            raise ValueError("duplicate quality dimension")
        return AssistantActivityScore.model_validate({
            **self.model_dump(exclude={"principle_scores"}),
            "principle_scores": {item.name: item.model_dump(exclude={"name"}) for item in self.principle_scores},
        })


def quality_system_prompt(kind: str) -> str:
    rubric = get_activity_evaluation_rubric("meeting" if kind != "FOLLOW_UP" else "follow_up")
    extra = (
        "技术支持、排障或售后答疑类跟进，只要记录了具体问题、技术排查/解决进展与待客户验证或后续动作，"
        "即属于有效推进，不得因缺少商务/采购阶段信息而扣分。"
        if kind == "FOLLOW_UP"
        else ""
    )
    return (
        f"你是 CRM 客户活动质检员。按{rubric.title}评分。\n"
        f"{rubric.principles}\n重点：{rubric.emphasis}\n"
        f"{extra}"
        "只根据用户原文与最终稿事实评分，不得编造。score 为 0-100 整数；"
        "principle_scores 数组逐维列出 name、score、max_score、comment；低分只提一个最重要的补充问题；"
        "补充问题只问沟通事实，不问下一步行动（下一步由后续独立环节追问）。"
    )

@dataclass(frozen=True)
class QualityGateOutcome:
    passed: bool
    score: int
    reason: str
    gap_field: str | None
    question: str | None
    detail: dict[str, Any] | None = None


class QualityGate:
    """Score a typed activity against its own canonical rubric; failures are technical."""

    def __init__(self, evaluator: object | None = None) -> None:
        self.evaluator = evaluator or AssistantModelTransport()

    async def evaluate(
        self,
        db: Session,
        *,
        team_id: int,
        user_text: str,
        content: str,
        next_action: str,
        kind: str = "FOLLOW_UP",
        content_json: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> QualityGateOutcome:
        if kind not in {"FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING"}:
            raise AssistantLLMError("未知活动类型")
        if content_json is None:
            payload = ActivityContent(
                content=content,
                next_action=next_action,
                next_follow_time_text="",
                next_action_absence_reason="",
            )
        else:
            try:
                payload = ActivityContent.model_validate(normalize_legacy_activity_content(content_json))
            except ValueError as exc:
                raise AssistantLLMError("活动正文结构无效") from exc
        host, key, name = team_model_credentials(db, team_id)
        output_mode = team_output_mode(db, team_id)
        disable_thinking = team_disable_thinking(db, team_id)
        remaining = attempt_budget_remaining()
        base_timeout = _QUALITY_GATE_CALL_TIMEOUT_SECONDS if timeout_seconds is None else timeout_seconds
        call_timeout = base_timeout if remaining is None else min(base_timeout, remaining)
        retry_timeouts = remaining is None or remaining >= _QUALITY_GATE_RETRY_MIN_REMAINING_SECONDS
        try:
            result = await self.evaluator.ainvoke_structured(
                api_host=host,
                api_key=key,
                model=name,
                output_mode=output_mode,
                disable_thinking=disable_thinking,
                temperature=0.0,
                system_prompt=quality_system_prompt(kind),
                user_prompt=json.dumps(
                    {
                        "activity_kind": kind,
                        "source_content": user_text,
                        "content_json": payload.model_dump(mode="json"),
                        "next_action": next_action,
                    },
                    ensure_ascii=False,
                ),
                response_model=AssistantQualityResponse,
                error_prefix="客户活动评分",
                timeout_seconds=call_timeout,
                stage="quality_gate",
                stream=True,
                retry_timeouts=retry_timeouts,
            )
            if result is None:
                raise AssistantLLMError("客户活动评分：结构化输出不可用")
            validated = (
                result
                if isinstance(result, AssistantQualityResponse)
                else AssistantQualityResponse.model_validate(result)
            )
            score_result = validated.to_activity_score()
        except AssistantLLMError:
            raise
        except (RuntimeError, TimeoutError, ValueError, TypeError) as exc:
            raise AssistantLLMError("客户活动评分：结构化输出无效") from exc
        detail = {
            **score_result.model_dump(mode="json"),
            "model_name": name,
            "structured_output": output_mode,
        }
        if score_result.is_valid:
            return QualityGateOutcome(True, score_result.score, score_result.reason, None, None, detail)
        return QualityGateOutcome(
            False,
            score_result.score,
            score_result.reason,
            "content",
            score_result.supplement_question or CONTENT_GAP_QUESTION,
            detail,
        )


class StubQualityGate:
    """Deterministic gate for tests and smoke runs."""

    def __init__(self, outcome: QualityGateOutcome) -> None:
        self.outcome = outcome

    async def evaluate(
        self,
        db: Session,
        *,
        team_id: int,
        user_text: str,
        content: str,
        next_action: str,
        kind: str = "FOLLOW_UP",
        content_json: dict[str, Any] | None = None,
        timeout_seconds: float | None = None,
    ) -> QualityGateOutcome:
        del db, team_id, user_text, content, next_action, kind, content_json, timeout_seconds
        return self.outcome
