"""Read-only, end-to-end capability verification of the team's assistant model."""
# ruff: noqa: RUF001
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, cast

from cryptography.fernet import InvalidToken
from pydantic import ValidationError

from app.core.config import get_settings
from app.crud.ai_config import ai_config_crud
from app.models.ai_config import AIConfig
from app.schemas.ai_config import (
    AssistantCapabilityResponse,
    AssistantVerificationCode,
    AssistantVerificationStage,
    StructuredOutputMode,
    ThinkingPolicy,
)
from app.services.assistant.failure_contract import AssistantFailureCode, root_failure_presentation
from app.services.assistant.llm import (
    READ_ACTIVITY_SYSTEM_PROMPT,
    STRUCTURE_ACTIVITY_PROMPT,
    _require_complete_content,
    reading_user_prompt,
)
from app.services.assistant.llm_contracts import ActivityReading, StructuredActivity
from app.services.assistant.loop.contracts import (
    CallToolsNomination,
    LoopNominationRoot,
    UpsertActivityDraftCall,
    nomination_from_flat,
)
from app.services.assistant.loop.prompt import SYSTEM_PROMPT as LOOP_SYSTEM_PROMPT
from app.services.assistant.loop.prompt import build_user_prompt
from app.services.assistant.model_transport import AssistantLLMError, AssistantModelTransport
from app.services.assistant.quality_gate import AssistantQualityResponse, quality_system_prompt
from app.utils.time import business_now

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

CAPABILITY_SAMPLE = (
    "与示例客户开线上会议，客户王经理与我方李经理参加，讨论产品评估。"
    "客户王经理承诺11月完成评估，我方李经理下下周三发送方案。"
)
# The role the nomination probe runs as: enough to record a follow-up, nothing it could not start.
_PROBE_PERMISSIONS = frozenset({"customer:view:all", "customer:follow_up:own"})
_CAPABILITY_TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class _ConfigSnapshot:
    api_host: str
    api_key: str = field(repr=False)
    api_key_encrypted: str = field(repr=False)
    model: str


@dataclass(frozen=True)
class _ProbeSuccess:
    output_mode: StructuredOutputMode
    thinking_policy: ThinkingPolicy
    tested_fingerprint: str = field(repr=False)
    probed_disable_thinking: bool = False


def assistant_verification_is_current(config: AIConfig, api_key: str) -> bool:
    policy: ThinkingPolicy = (
        "disable_thinking" if getattr(config, "thinking_policy", "compatible") == "disable_thinking" else "compatible"
    )
    fingerprint = AIConfig.capability_fingerprint(
        config.api_host, api_key, config.model_name, "json_object", policy,
    )
    return bool(config.assistant_verified_at and config.assistant_verified_fingerprint == fingerprint)


class AssistantModelCapabilities:
    def __init__(self, transport: AssistantModelTransport | None = None) -> None:
        self.transport = transport or AssistantModelTransport()

    async def verify(self, db: Session, *, team_id: int) -> AssistantCapabilityResponse:
        config = ai_config_crud.get_config(db, team_id)
        if config is None:
            return self._failure("CONFIGURATION", AssistantFailureCode.CONFIGURATION_ERROR)
        # Snapshot before releasing the DB transaction: no live ORM state may change what was tested.
        try:
            api_key = AIConfig.decrypt_api_key(config.api_key_encrypted)
            if not config.api_host or not api_key or not config.model_name:
                raise ValueError("incomplete ai config")
            snapshot = _ConfigSnapshot(
                api_host=config.api_host,
                api_key=api_key,
                api_key_encrypted=config.api_key_encrypted,
                model=config.model_name,
            )
        except (InvalidToken, ValueError, TypeError):
            ai_config_crud.mark_assistant_unverified(
                db,
                team_id=team_id,
                expected_api_host=config.api_host,
                expected_api_key_encrypted=config.api_key_encrypted,
                expected_model_name=config.model_name,
            )
            return self._failure("CONFIGURATION", AssistantFailureCode.CONFIGURATION_ERROR)
        # A failed recheck must never leave an old successful readiness claim or disable_thinking flag behind.
        cleared = ai_config_crud.mark_assistant_unverified(
            db,
            team_id=team_id,
            expected_api_host=snapshot.api_host,
            expected_api_key_encrypted=snapshot.api_key_encrypted,
            expected_model_name=snapshot.model,
        )
        if not cleared:
            return self._config_changed()
        stage: AssistantVerificationStage = "LOOP_NOMINATION"
        deadline = monotonic() + _CAPABILITY_TIMEOUT_SECONDS
        output_mode: StructuredOutputMode = "json_object"
        env_reasoning_effort = (get_settings().ASSISTANT_MODEL_REASONING_EFFORT or "").strip()
        probed_disable_thinking = bool(env_reasoning_effort)
        thinking_policy: ThinkingPolicy = "disable_thinking" if probed_disable_thinking else "compatible"
        try:
            async with asyncio.timeout(_CAPABILITY_TIMEOUT_SECONDS):
                while True:
                    disable_thinking = thinking_policy == "disable_thinking"
                    try:
                        stage = "LOOP_NOMINATION"
                        await self._verify_nomination(snapshot, output_mode, disable_thinking, deadline)
                        stage = "MEETING_STREAM"
                        await self._verify_reading(snapshot, output_mode, disable_thinking, deadline)
                        meeting = await self._verify_meeting(snapshot, output_mode, disable_thinking, deadline)
                        stage = "QUALITY_STREAM"
                        await self._verify_quality(snapshot, output_mode, disable_thinking, deadline, meeting)
                        break
                    except AssistantLLMError as exc:
                        # Q2=A: When probing disable_thinking, HTTP 400/422 protocol/parameter rejection
                        # triggers a full clean rerun in compatible mode. Auth errors (401/403), timeouts,
                        # 5xx, invalid outputs, and compatible-mode 400/422 always fail closed.
                        if (
                            thinking_policy == "disable_thinking"
                            and exc.code is AssistantFailureCode.REQUEST_PROTOCOL_ERROR
                        ):
                            thinking_policy = "compatible"
                            continue
                        raise
            probe = _ProbeSuccess(
                output_mode=output_mode,
                thinking_policy=thinking_policy,
                tested_fingerprint=AIConfig.capability_fingerprint(
                    snapshot.api_host, snapshot.api_key, snapshot.model, output_mode, thinking_policy,
                ),
                probed_disable_thinking=probed_disable_thinking,
            )
        except AssistantLLMError as exc:
            return self._failure(stage, exc.code, output_mode)
        except TimeoutError:
            return self._failure(stage, AssistantFailureCode.UPSTREAM_TIMEOUT, output_mode)
        except (ValidationError, ValueError, TypeError):
            return self._failure(stage, AssistantFailureCode.MODEL_OUTPUT_INVALID, output_mode)
        except Exception:
            return self._failure(stage, AssistantFailureCode.INTERNAL_ERROR, output_mode)
        verified_at = business_now()
        saved = ai_config_crud.mark_assistant_verified(
            db,
            team_id=team_id,
            expected_api_host=snapshot.api_host,
            expected_api_key_encrypted=snapshot.api_key_encrypted,
            expected_model_name=snapshot.model,
            tested_fingerprint=probe.tested_fingerprint,
            output_mode=probe.output_mode,
            thinking_policy=probe.thinking_policy,
            verified_at=verified_at,
        )
        if not saved:
            return self._config_changed(output_mode=output_mode)
        if probe.thinking_policy == "disable_thinking":
            message = (
                "销售助手能力验证通过：问答提名、时间读取、完整会议流式整理与质量评估均已通过；"
                "探测到当前模型支持关闭深度思考，已自动开启提速。本次验证未写入 CRM。"
            )
        elif probe.probed_disable_thinking:
            message = (
                "销售助手能力验证通过：问答提名、时间读取、完整会议流式整理与质量评估均已通过；"
                "当前模型不支持关闭深度思考，已自动保持兼容模式。本次验证未写入 CRM。"
            )
        else:
            message = (
                "销售助手能力验证通过：问答提名、时间读取、完整会议流式整理与质量评估均已通过；"
                "已自动保持兼容模式。本次验证未写入 CRM。"
            )
        return AssistantCapabilityResponse(
            success=True,
            stage="COMPLETE",
            message=message,
            output_mode=probe.output_mode,
            thinking_policy=probe.thinking_policy,
            verified_at=verified_at,
        )

    async def _verify_nomination(
        self, snapshot: _ConfigSnapshot, mode: StructuredOutputMode, disable_thinking: bool, deadline: float
    ) -> None:
        """The sample records one communication, so the 3.5 single loop must invoke upsert_activity_draft."""

        root = await self.transport.ainvoke_structured(
            api_host=snapshot.api_host, api_key=snapshot.api_key, model=snapshot.model,
            temperature=0.0, system_prompt=LOOP_SYSTEM_PROMPT,
            user_prompt=build_user_prompt(
                question=CAPABILITY_SAMPLE,
                permission_codes=_PROBE_PERMISSIONS,
                observations=[],
                mode="answer",
                include_draft_tools=True,
            ),
            response_model=LoopNominationRoot, error_prefix="销售助手问答提名验证",
            timeout_seconds=min(150, max(0.001, deadline - monotonic())),
            stream=False, retry_timeouts=False, output_mode=mode, disable_thinking=disable_thinking,
        )
        nomination = nomination_from_flat(LoopNominationRoot.model_validate(root).root)
        if not (
            isinstance(nomination, CallToolsNomination)
            and any(isinstance(call, UpsertActivityDraftCall) for call in nomination.calls)
        ):
            raise AssistantLLMError("问答提名未通过样例校验", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
    async def _verify_reading(
        self, snapshot: _ConfigSnapshot, mode: StructuredOutputMode, disable_thinking: bool, deadline: float
    ) -> None:
        """The model must read the sample's three times with their calendar fields; the server only computes."""

        result = await self.transport.ainvoke_structured(
            api_host=snapshot.api_host, api_key=snapshot.api_key, model=snapshot.model,
            temperature=0.0, system_prompt=READ_ACTIVITY_SYSTEM_PROMPT,
            user_prompt=reading_user_prompt(CAPABILITY_SAMPLE), response_model=ActivityReading,
            error_prefix="销售助手时间读取验证", timeout_seconds=min(60, max(0.001, deadline - monotonic())),
            stream=False, retry_timeouts=False, output_mode=mode, disable_thinking=disable_thinking,
        )
        reading = ActivityReading.model_validate(result)
        follow, promises = reading.next_follow_time, reading.customer_commitment_time
        follow_raw = follow.raw_text.strip()
        follow_ok = (
            bool(follow_raw)
            and follow_raw in CAPABILITY_SAMPLE
            and "下下周三" in follow_raw
            and follow.week_offset == 2
            and follow.weekday == 3
        )
        promise_ok = any(
            (raw := item.raw_text.strip())
            and raw in CAPABILITY_SAMPLE
            and "11月" in raw
            and item.month == 11
            and item.day is None
            for item in promises
        )
        if not (follow_ok and promise_ok):
            raise AssistantLLMError("时间读取未通过样例校验", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)

    async def _verify_meeting(
        self, snapshot: _ConfigSnapshot, mode: StructuredOutputMode, disable_thinking: bool, deadline: float,
    ) -> StructuredActivity:
        result = await self.transport.ainvoke_structured(
            api_host=snapshot.api_host, api_key=snapshot.api_key, model=snapshot.model,
            temperature=0.0, system_prompt=STRUCTURE_ACTIVITY_PROMPT, user_prompt=CAPABILITY_SAMPLE,
            response_model=StructuredActivity, error_prefix="销售助手会议流式验证",
            timeout_seconds=min(120, max(0.001, deadline - monotonic())),
            stream=True, retry_timeouts=False, output_mode=mode, disable_thinking=disable_thinking,
        )
        result = StructuredActivity.model_validate(result)
        try:
            _require_complete_content(result.content_json)
        except (AssistantLLMError, ValueError, TypeError) as exc:
            raise AssistantLLMError("会议结构无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID) from exc
        body = (result.content_json.content if result.content_json else result.content).strip()
        if not body:
            raise AssistantLLMError("会议缺少正文", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
        from app.services.assistant.temporal_evidence import bind_action_quotes

        bind_action_quotes(CAPABILITY_SAMPLE, result.actions)
        return result

    async def _verify_quality(
        self,
        snapshot: _ConfigSnapshot,
        mode: StructuredOutputMode,
        disable_thinking: bool,
        deadline: float,
        meeting: StructuredActivity,
    ) -> None:
        if meeting.content_json is None:
            raise AssistantLLMError("会议缺少完整正文", code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
        result = await self.transport.ainvoke_structured(
            api_host=snapshot.api_host, api_key=snapshot.api_key, model=snapshot.model,
            temperature=0.0, system_prompt=quality_system_prompt("ONLINE_MEETING"),
            user_prompt=json.dumps({
                "activity_kind": "ONLINE_MEETING", "source_content": CAPABILITY_SAMPLE,
                "content_json": meeting.content_json.model_dump(mode="json"),
                "next_action": meeting.content_json.next_action or meeting.next_action,
            }, ensure_ascii=False),
            response_model=AssistantQualityResponse, error_prefix="销售助手质量流式验证",
            timeout_seconds=min(120, max(0.001, deadline - monotonic())),
            stream=True, retry_timeouts=False, output_mode=mode, disable_thinking=disable_thinking,
        )
        # Validates lightweight factual-sufficiency schema used by production quality gate (CRM-332).
        AssistantQualityResponse.model_validate(result)

    @staticmethod
    def _config_changed(output_mode: StructuredOutputMode = "json_object") -> AssistantCapabilityResponse:
        return AssistantCapabilityResponse(
            success=False,
            stage="SAVE_VERIFICATION",
            code="CONFIGURATION_CHANGED",
            message="验证期间配置已变化，未保存验证结果，请针对当前配置重新验证。",
            output_mode=output_mode,
            thinking_policy=None,
        )

    @staticmethod
    def _failure(
        stage: AssistantVerificationStage,
        code: AssistantFailureCode,
        mode: StructuredOutputMode | None = None,
    ) -> AssistantCapabilityResponse:
        # Only stable, pre-approved copy crosses the API boundary, never provider bodies.
        return AssistantCapabilityResponse(
            success=False, stage=stage, code=cast("AssistantVerificationCode", code.value),
            message=root_failure_presentation(code, can_manage_ai_config=True).message,
            output_mode=mode,
            thinking_policy=None,
        )


assistant_model_capabilities = AssistantModelCapabilities()
