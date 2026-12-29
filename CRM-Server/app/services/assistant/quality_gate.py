"""Lightweight factual-sufficiency gate before activity confirmation (CRM-332 retired 0-100 scoring)."""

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
from app.services.customer_activity_ai.schemas import (
    ActivityContent,
    normalize_legacy_activity_content,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# ruff: noqa: RUF001

# Below the bar the gate only asks about facts; next action is the separate gate after it (s05).
CONTENT_GAP_QUESTION = "这次沟通里客户明确反馈了什么？请用一两句话补充事实。"
_QUALITY_GATE_CALL_TIMEOUT_SECONDS = 35.0
_QUALITY_GATE_RETRY_MIN_REMAINING_SECONDS = 15.0


class AssistantQualityResponse(BaseModel):
    """Closed wire shape for lightweight factual sufficiency (no 0-100 scoring)."""

    model_config = ConfigDict(extra="forbid")
    sufficient: bool
    reason: str = Field(min_length=1)
    supplement_question: str | None = None


def quality_system_prompt(kind: str) -> str:
    kind_label = "会议纪要" if kind != "FOLLOW_UP" else "客户跟进"
    return (
        f"你是 CRM {kind_label}事实完整性核对助手。系统已彻底取消 0-100 评分与 60 分门槛。\n"
        "判断原则（极其宽松，尽量放行）：\n"
        "1. 只要用户原文或整理稿包含任何具体业务事实（例如客户反馈、需求/痛点、报价/合同/交付进展、"
        "技术排障与验证进展、关键结论或待办动作之一），无论字数多少，都必须判定 sufficient=true。\n"
        "2. 仅当输入几乎完全是无实质信息的空话（例如“聊了，挺好”“沟通了一下”“跟进了”）且看不出任何具体事实时，"
        "才判定 sufficient=false，并用温和的一句话给出 supplement_question，请销售补充关键事实。\n"
        "3. 禁止打分，禁止以缺少下一步行动或商务阶段为由拦截；supplement_question 只问沟通事实，不问下一步行动。\n"
        "返回 JSON 字段：sufficient (bool), reason (简短说明), supplement_question (sufficient=true 时为 null)。"
    )


@dataclass(frozen=True)
class QualityGateOutcome:
    passed: bool
    score: int | None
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
                error_prefix="客户活动事实核对",
                timeout_seconds=call_timeout,
                stage="quality_gate",
                stream=True,
                retry_timeouts=retry_timeouts,
            )
            if result is None:
                raise AssistantLLMError("客户活动事实核对：结构化输出不可用")
            validated = (
                result
                if isinstance(result, AssistantQualityResponse)
                else AssistantQualityResponse.model_validate(result)
            )
        except AssistantLLMError:
            raise
        except (RuntimeError, TimeoutError, ValueError, TypeError) as exc:
            raise AssistantLLMError("客户活动事实核对：结构化输出无效") from exc
        detail = {
            "sufficient": validated.sufficient,
            "reason": validated.reason,
            "supplement_question": validated.supplement_question,
            "model_name": name,
            "structured_output": output_mode,
        }
        if validated.sufficient:
            return QualityGateOutcome(True, None, validated.reason, None, None, detail)
        return QualityGateOutcome(
            False,
            None,
            validated.reason,
            "content",
            validated.supplement_question or CONTENT_GAP_QUESTION,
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
