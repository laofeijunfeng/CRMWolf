# ruff: noqa: RUF001
"""Bounded OpenAI-compatible structured calls; business source text stays immutable."""
from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, Any, Literal, TypeVar
from weakref import WeakKeyDictionary

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Sequence
import httpx
from cryptography.fernet import InvalidToken
from pydantic import BaseModel, ValidationError

from app.crud.ai_config import ai_config_crud
from app.services.assistant.events import is_stage_name
from app.services.assistant.failure_contract import (
    AssistantFailureCode,
    attempt_budget_remaining,
    root_failure_retryable,
)

logger = logging.getLogger(__name__)
OutputMode = Literal["json_object", "json_schema"]
ResultT = TypeVar("ResultT", bound=BaseModel)

_DEFAULT_CALL_TIMEOUT_SECONDS = 120
_REAL_ASYNC_CLIENT = httpx.AsyncClient
_HTTP_LIMITS = httpx.Limits(max_connections=64, max_keepalive_connections=32, keepalive_expiry=60.0)
_SHARED_HTTP_CLIENTS: WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = WeakKeyDictionary()
# Model call labels share the SSE StageName vocabulary so log and stream series line up;
# capability probes and draft edits run outside standard intake stages and keep their own labels.
_STAGE_BY_ERROR_PREFIX = {
    "理解这次沟通": "route",
    "活动类型判断": "classify",
    "活动读取": "classify",
    "草稿纠错": "edit",
    "客户名称定位": "locate",
    "会议纪要整理": "structure",
    "跟进整理": "structure",
    "商机排序": "judge",
    "变化判断": "judge",
    "客户活动评分": "quality_gate",
    "动作选择": "judge",
    "商机提名": "propose",
    "销售助手问答提名验证": "capability",
    "销售助手会议流式验证": "capability",
    "销售助手质量流式验证": "capability",
}


def _get_shared_http_client() -> httpx.AsyncClient:
    """Return a per-event-loop pooled httpx.AsyncClient so worker threads never reuse a closed loop."""
    loop = asyncio.get_running_loop()
    client = _SHARED_HTTP_CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = _REAL_ASYNC_CLIENT(limits=_HTTP_LIMITS, trust_env=False)
        _SHARED_HTTP_CLIENTS[loop] = client
    return client


async def aclose_shared_http_client() -> None:
    """Close the pooled httpx.AsyncClient bound to the current running event loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _SHARED_HTTP_CLIENTS.clear()
        return
    client = _SHARED_HTTP_CLIENTS.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()


@asynccontextmanager
async def _http_client(timeout: float | httpx.Timeout) -> AsyncIterator[httpx.AsyncClient]:
    """Use the pooled client in production; honor monkeypatched httpx.AsyncClient in tests."""
    if httpx.AsyncClient is _REAL_ASYNC_CLIENT:
        yield _get_shared_http_client()
        return
    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        yield client

def _model_stage(stage: str | None, error_prefix: str) -> str:
    label = stage or _STAGE_BY_ERROR_PREFIX.get(error_prefix, "other")
    return label if label in {"capability", "edit"} or is_stage_name(label) else "other"


def _record_model_call(
    *,
    stage: str,
    duration_ms: int,
    attempt: int,
    result: str,
    disable_thinking: bool = False,
) -> None:
    """One durable record per attempt; P50/P95 are aggregated from logs across workers."""

    fields = {
        "stage": stage,
        "duration_ms": duration_ms,
        "attempt": attempt,
        "result": result,
        "disable_thinking": disable_thinking,
    }
    logger.info(
        "assistant_model_call stage=%(stage)s duration_ms=%(duration_ms)s attempt=%(attempt)s "
        "result=%(result)s disable_thinking=%(disable_thinking)s",
        fields,
        extra={"extra_fields": fields},
    )

class AssistantLLMError(RuntimeError):
    """Public message plus bounded diagnostics, never raw upstream business content."""

    def __init__(self, message: str, *, code: AssistantFailureCode = AssistantFailureCode.INTERNAL_ERROR,
                 cause: BaseException | None = None, provider_status: int | None = None,
                 provider_request_id: str | None = None, provider_error_type: str | None = None,
                 provider_error_param: str | None = None, schema_protocol_rejected: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = root_failure_retryable(code)
        self.cause = cause
        self.provider_status = provider_status
        self.provider_request_id = provider_request_id
        self.provider_error_type = provider_error_type
        self.provider_error_param = provider_error_param
        self.schema_protocol_rejected = schema_protocol_rejected



@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated: bool = False

class AssistantModelTransport:
    """At most two inference calls sharing one timeout and the enclosing turn budget."""

    async def ainvoke_structured(self, *, api_host: str, api_key: str, model: str,
                                 temperature: float, system_prompt: str, user_prompt: str,
                                 response_model: type[ResultT], error_prefix: str,
                                 timeout_seconds: float | None = None, stream: bool = False,
                                 retry_timeouts: bool = False,
                                 output_mode: OutputMode = "json_object", stage: str | None = None,
                                 extra_messages: Sequence[dict[str, str]] | None = None,
                                 disable_thinking: bool = False) -> ResultT:
        started = monotonic()
        turn_remaining = attempt_budget_remaining()
        limit = timeout_seconds
        if limit is None:
            limit = _DEFAULT_CALL_TIMEOUT_SECONDS if turn_remaining is None else turn_remaining
        if turn_remaining is not None:
            limit = min(limit, turn_remaining)
        deadline = started + limit
        model_stage = _model_stage(stage, error_prefix)
        if not api_host or not api_key or not model:
            raise AssistantLLMError(f"{error_prefix}：AI 配置不完整", code=AssistantFailureCode.CONFIGURATION_ERROR)
        if output_mode not in {"json_object", "json_schema"}:
            raise AssistantLLMError(f"{error_prefix}：结构化协议无效", code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR)
        payload = _request_payload(model=model, temperature=temperature, system_prompt=system_prompt,
                                   user_prompt=user_prompt, response_model=response_model,
                                   stream=stream, output_mode=output_mode, extra_messages=extra_messages,
                                   disable_thinking=disable_thinking)
        for attempt in range(1, 3):
            attempt_started = monotonic()
            remaining = deadline - attempt_started
            turn_remaining = attempt_budget_remaining()
            if turn_remaining is not None:
                remaining = min(remaining, turn_remaining)
            if remaining <= 0:
                raise AssistantLLMError(f"{error_prefix}：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
            try:
                outcome = AssistantFailureCode.INTERNAL_ERROR.value
                try:
                    result = await self._invoke_once(api_host=api_host, api_key=api_key, payload=payload,
                                                     response_model=response_model, error_prefix=error_prefix,
                                                     timeout_seconds=remaining, stream=stream)
                    # A synchronous parse or a cancellation-suppressing client can finish after the timer.
                    if monotonic() - attempt_started >= remaining:
                        raise AssistantLLMError(f"{error_prefix}：AI 请求超时",
                                                code=AssistantFailureCode.UPSTREAM_TIMEOUT)
                    outcome = "success"
                    return result
                except AssistantLLMError as exc:
                    outcome = exc.code.value
                    raise
                except asyncio.CancelledError:
                    outcome = "cancelled"
                    raise
                finally:
                    _record_model_call(stage=model_stage, duration_ms=round((monotonic() - attempt_started) * 1000),
                                       attempt=attempt, result=outcome, disable_thinking=disable_thinking)
            except AssistantLLMError as exc:
                logger.warning("assistant_model_failure stage=%s mode=%s stream=%s disable_thinking=%s attempt=%s "
                               "code=%s status=%s request_id=%s provider_type=%s provider_param=%s",
                               model_stage, output_mode, stream, disable_thinking, attempt, exc.code.value,
                               exc.provider_status, exc.provider_request_id, exc.provider_error_type,
                               exc.provider_error_param)
                if attempt == 2:
                    raise
                if (
                    exc.code is AssistantFailureCode.MODEL_OUTPUT_INVALID
                    and _is_bounded_correction(exc)
                    and isinstance(exc.cause, ValidationError)
                ):
                    validation_errors = exc.cause.errors(
                        include_input=False, include_context=True, include_url=False
                    )[:12]
                    errors = []
                    for e in validation_errors:
                        item: dict[str, Any] = {
                            "path": [
                                part if isinstance(part, int) else (_safe_token(part) or "<field>")
                                for part in e["loc"][:12]
                            ],
                            "type": e["type"],
                        }
                        ctx = e.get("ctx")
                        if isinstance(ctx, dict) and isinstance(ctx.get("expected"), str):
                            item["expected"] = ctx["expected"][:240]
                        errors.append(item)
                    payload["messages"].append(
                        {
                            "role": "user",
                            "content": (
                                "上一份 JSON 未通过契约校验："
                                + json.dumps(errors, ensure_ascii=False)
                                + "。请严格按 expected 枚举与系统 schema 从原始业务输入重新生成；"
                                "不要添加未定义字段，不补造事实。"
                            ),
                        }
                    )
                elif retry_timeouts and exc.code is AssistantFailureCode.UPSTREAM_TIMEOUT:
                    continue
                else:
                    raise
        raise AssertionError("unreachable")

    async def _invoke_once(self, *, api_host: str, api_key: str, payload: dict[str, Any],
                           response_model: type[ResultT], error_prefix: str,
                           timeout_seconds: float, stream: bool) -> ResultT:
        try:
            async with asyncio.timeout(timeout_seconds):
                if stream:
                    return await _invoke_stream(api_host=api_host, api_key=api_key, payload=payload,
                                                response_model=response_model, error_prefix=error_prefix,
                                                timeout_seconds=timeout_seconds)
                async with _http_client(timeout_seconds) as client:
                    response = await client.post(
                        f"{api_host.rstrip('/')}/chat/completions",
                        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                        json=payload,
                        timeout=httpx.Timeout(timeout_seconds),
                    )
                failure = _status_failure(response, error_prefix, api_key)
                if failure is not None:
                    raise failure
                return _parse_structured(response, response_model, error_prefix)
        except (httpx.TimeoutException, TimeoutError) as exc:
            raise AssistantLLMError(f"{error_prefix}：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT,
                                    cause=exc) from exc
        except httpx.HTTPError as exc:
            raise AssistantLLMError(f"{error_prefix}：AI 请求失败", code=AssistantFailureCode.UPSTREAM_UNAVAILABLE,
                                    cause=exc) from exc

    async def ainvoke_structured_with_usage(
        self,
        *,
        api_host: str,
        api_key: str,
        model: str,
        temperature: float,
        system_prompt: str,
        user_prompt: str,
        response_model: type[ResultT],
        error_prefix: str,
        timeout_seconds: float | None = None,
        output_mode: OutputMode = "json_object",
        stage: str | None = None,
        disable_thinking: bool = False,
    ) -> tuple[ResultT, TokenUsage]:
        started = monotonic()
        limit = timeout_seconds if timeout_seconds is not None else _DEFAULT_CALL_TIMEOUT_SECONDS
        deadline = started + limit
        model_stage = _model_stage(stage, error_prefix)
        if not api_host or not api_key or not model:
            raise AssistantLLMError(f"{error_prefix}：AI 配置不完整", code=AssistantFailureCode.CONFIGURATION_ERROR)
        if output_mode not in {"json_object", "json_schema"}:
            raise AssistantLLMError(f"{error_prefix}：结构化协议无效", code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR)
        payload = _request_payload(
            model=model,
            temperature=temperature,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_model=response_model,
            stream=False,
            output_mode=output_mode,
            disable_thinking=disable_thinking,
        )
        for attempt in range(1, 3):
            attempt_started = monotonic()
            remaining = deadline - attempt_started
            if remaining <= 0:
                raise AssistantLLMError(f"{error_prefix}：AI 请求超时", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
            outcome = AssistantFailureCode.INTERNAL_ERROR.value
            try:
                try:
                    async with asyncio.timeout(remaining):
                        async with httpx.AsyncClient(timeout=remaining, trust_env=False) as client:
                            response = await client.post(
                                f"{api_host.rstrip('/')}/chat/completions",
                                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                                json=payload,
                            )
                    failure = _status_failure(response, error_prefix, api_key)
                    if failure is not None:
                        raise failure
                    parsed, usage = _parse_structured_with_usage(
                        response,
                        response_model,
                        error_prefix,
                        prompt_text=f"{system_prompt}\n{user_prompt}",
                    )
                    if monotonic() - attempt_started >= remaining:
                        raise AssistantLLMError(
                            f"{error_prefix}：AI 请求超时",
                            code=AssistantFailureCode.UPSTREAM_TIMEOUT,
                        )
                    outcome = "success"
                    return parsed, usage
                except (httpx.TimeoutException, TimeoutError) as exc:
                    outcome = AssistantFailureCode.UPSTREAM_TIMEOUT.value
                    raise AssistantLLMError(
                        f"{error_prefix}：AI 请求超时",
                        code=AssistantFailureCode.UPSTREAM_TIMEOUT,
                        cause=exc,
                    ) from exc
                except httpx.HTTPError as exc:
                    outcome = AssistantFailureCode.UPSTREAM_UNAVAILABLE.value
                    raise AssistantLLMError(
                        f"{error_prefix}：AI 请求失败",
                        code=AssistantFailureCode.UPSTREAM_UNAVAILABLE,
                        cause=exc,
                    ) from exc
                except AssistantLLMError as exc:
                    outcome = exc.code.value
                    raise
                finally:
                    _record_model_call(
                        stage=model_stage,
                        duration_ms=round((monotonic() - attempt_started) * 1000),
                        attempt=attempt,
                        result=outcome,
                        disable_thinking=disable_thinking,
                    )
            except AssistantLLMError as exc:
                if attempt == 2:
                    raise
                if (
                    exc.code is AssistantFailureCode.MODEL_OUTPUT_INVALID
                    and _is_bounded_correction(exc)
                    and isinstance(exc.cause, ValidationError)
                ):
                    validation_errors = exc.cause.errors(
                        include_input=False, include_context=False, include_url=False
                    )[:12]
                    errors = [
                        {
                            "path": [
                                part if isinstance(part, int) else (_safe_token(part) or "<field>")
                                for part in e["loc"][:12]
                            ],
                            "type": e["type"],
                        }
                        for e in validation_errors
                    ]
                    payload["messages"].append(
                        {
                            "role": "user",
                            "content": "上一份 JSON 未通过契约校验："
                            + json.dumps(errors, ensure_ascii=False)
                            + "。请按系统 schema 从原始业务输入重新生成；遵守字段类型与枚举，不补造事实。",
                        }
                    )
                else:
                    raise
        raise AssertionError("unreachable")


def _safe_token(value: object) -> str | None:
    if isinstance(value, str) and len(value) <= 160 and all(
        c.isascii() and (c.isalnum() or c in "_-.[]") for c in value
    ):
        return value
    return None


def _safe_metadata(value: object, secret: str) -> str | None:
    # Providers may echo credentials in error fields; any 8-char run of the key disqualifies the value.
    token = _safe_token(value)
    if token is None or not secret:
        return token
    window = min(8, len(secret))
    if any(secret[i:i + window] in token for i in range(len(secret) - window + 1)):
        return None
    return token


def _status_failure(response: httpx.Response, error_prefix: str, api_key: str) -> AssistantLLMError | None:
    status = response.status_code
    if status < 400:
        return None
    try:
        body = response.json()
    except ValueError:
        body = {}
    error = body.get("error", {}) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        error = {}
    message = error.get("message", "")
    text = message.lower() if isinstance(message, str) else ""
    param = _safe_metadata(error.get("param"), api_key)
    # Only explicit unsupported protocol errors permit capability-time fallback.
    schema_rejected = status in {400, 422} and (param or "").startswith("response_format") and (
        "json_schema" in text or "strict" in text
    ) and any(term in text for term in ("not supported", "unsupported", "does not support"))
    if status == 408:
        code, label = AssistantFailureCode.UPSTREAM_TIMEOUT, "AI 请求超时"
    elif status == 429 or status >= 500:
        code, label = AssistantFailureCode.UPSTREAM_UNAVAILABLE, "AI 服务暂不可用"
    elif status in {401, 403}:
        code, label = AssistantFailureCode.AUTHENTICATION_ERROR, "AI 鉴权或权限失败"
    elif status in {400, 422}:
        code, label = AssistantFailureCode.REQUEST_PROTOCOL_ERROR, "AI 请求协议不兼容"
    else:
        code, label = AssistantFailureCode.CONFIGURATION_ERROR, "AI 配置无效"
    return AssistantLLMError(f"{error_prefix}：{label}", code=code, provider_status=status,
        provider_request_id=_safe_metadata(
            response.headers.get("x-request-id") or response.headers.get("request-id"), api_key,
        ),
        provider_error_type=_safe_metadata(error.get("type"), api_key), provider_error_param=param,
        schema_protocol_rejected=schema_rejected)


def _unwrap_json_fence(content: str) -> str:
    """Remove one exact outer JSON fence; leave all other validation to Pydantic."""
    candidate = content.strip()
    if not candidate.startswith("```") or not candidate.endswith("\n```"):
        return content
    opening_end = candidate.find("\n")
    if candidate[:opening_end] not in {"```", "```json", "```\r", "```json\r"}:
        return content
    return candidate[opening_end + 1:-4]


def _is_bounded_correction(error: AssistantLLMError) -> bool:
    if not isinstance(error.cause, ValidationError):
        return False
    return all(item.get("type") not in {"json_invalid", "json_type"} for item in error.cause.errors())


def _validate_content(content: object, response_model: type[ResultT], error_prefix: str) -> ResultT:
    # ``provider_error_type`` names the kind of invalid output (never its content), so a failure can be
    # attributed to an empty reply, a cut-off reply or a specific schema violation instead of "the model".
    if not isinstance(content, str) or not content.strip():
        raise AssistantLLMError(f"{error_prefix}：结构化输出无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID,
                                provider_error_type="empty_content")
    try:
        return response_model.model_validate_json(_unwrap_json_fence(content))
    except ValidationError as exc:
        # Only the error kinds travel (``_safe_token`` admits letters, digits and ``_- .[]``), never the values.
        kinds = "-".join(sorted({str(item.get("type")) for item in exc.errors()}))
        raise AssistantLLMError(f"{error_prefix}：结构化输出无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID,
                                cause=exc, provider_error_type=_safe_metadata(f"schema.{kinds}", "")) from exc

def _parse_structured(response: httpx.Response, response_model: type[ResultT], error_prefix: str) -> ResultT:
    try:
        choice = response.json()["choices"][0]
        finish_reason = choice.get("finish_reason")
        if finish_reason not in {None, "stop"} or choice["message"].get("refusal"):
            kind = "refusal" if choice["message"].get("refusal") else f"finish_reason.{finish_reason}"
            raise AssistantLLMError(f"{error_prefix}：结构化输出无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID,
                                    cause=ValueError("incomplete or refused response"),
                                    provider_error_type=_safe_metadata(kind, ""))
        content = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise AssistantLLMError(f"{error_prefix}：结构化输出无效", code=AssistantFailureCode.MODEL_OUTPUT_INVALID,
                                cause=exc) from exc
    return _validate_content(content, response_model, error_prefix)


def _parse_structured_with_usage(
    response: httpx.Response,
    response_model: type[ResultT],
    error_prefix: str,
    *,
    prompt_text: str,
) -> tuple[ResultT, TokenUsage]:
    try:
        body = response.json()
        choice = body["choices"][0]
        if choice.get("finish_reason") not in {None, "stop"} or choice["message"].get("refusal"):
            raise ValueError("incomplete or refused response")
        content = choice["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise AssistantLLMError(
            f"{error_prefix}：结构化输出无效",
            code=AssistantFailureCode.MODEL_OUTPUT_INVALID,
            cause=exc,
        ) from exc
    parsed = _validate_content(content, response_model, error_prefix)
    raw_usage = body.get("usage") if isinstance(body, dict) else None
    if isinstance(raw_usage, dict):
        prompt_tokens = int(raw_usage.get("prompt_tokens") or 0)
        completion_tokens = int(raw_usage.get("completion_tokens") or 0)
        total_tokens = int(raw_usage.get("total_tokens") or (prompt_tokens + completion_tokens))
        if prompt_tokens > 0 or completion_tokens > 0 or total_tokens > 0:
            return parsed, TokenUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                estimated=False,
            )
    est_prompt = max(1, len(prompt_text) // 2)
    est_completion = max(1, len(str(content or "")) // 2)
    return parsed, TokenUsage(
        prompt_tokens=est_prompt,
        completion_tokens=est_completion,
        total_tokens=est_prompt + est_completion,
        estimated=True,
    )


def team_model_credentials(db: Any, team_id: int) -> tuple[str, str, str]:  # noqa: ANN401
    """Resolve team-scoped credentials without falling back to another team."""
    config = ai_config_crud.get_config(db, team_id)
    if config is None:
        raise AssistantLLMError("AI 配置未设置", code=AssistantFailureCode.CONFIGURATION_ERROR)
    try:
        api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise AssistantLLMError("AI 配置无效", code=AssistantFailureCode.CONFIGURATION_ERROR, cause=exc) from exc
    host, model_name = config.api_host, config.model_name
    if not (
        isinstance(api_key, str) and api_key
        and isinstance(host, str) and host
        and isinstance(model_name, str) and model_name
    ):
        raise AssistantLLMError("AI 配置不完整", code=AssistantFailureCode.CONFIGURATION_ERROR)
    return host, api_key, model_name


def team_output_mode(db: Any, team_id: int) -> OutputMode:  # noqa: ANN401
    """Always use json_object so upgraded legacy json_schema rows never break open-map contracts."""
    del db, team_id
    return "json_object"


def team_disable_thinking(db: Any, team_id: int) -> bool:  # noqa: ANN401
    """Return True only when env allows it and this team's current credentials passed disable_thinking verification."""
    from app.core.config import get_settings
    from app.models.ai_config import AIConfig

    if not (get_settings().ASSISTANT_MODEL_REASONING_EFFORT or "").strip():
        return False
    config = ai_config_crud.get_config(db, team_id)
    if config is None or getattr(config, "thinking_policy", "compatible") != "disable_thinking":
        return False
    if not getattr(config, "assistant_verified_at", None) or not getattr(
        config, "assistant_verified_fingerprint", None
    ):
        return False
    try:
        api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
    except (InvalidToken, ValueError, TypeError):
        return False
    if not isinstance(api_key, str) or not api_key:
        return False
    expected = AIConfig.capability_fingerprint(
        config.api_host, api_key, config.model_name, "json_object", "disable_thinking",
    )
    return config.assistant_verified_fingerprint == expected

def _strict_json_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Adapt typed object schemas to strict provider syntax, never erase open-map semantics."""
    result: dict[str, Any] = {}
    for key, value in schema.items():
        if key in {"default", "title"}:
            continue
        if key in {"properties", "$defs"}:
            result[key] = {name: _strict_json_schema(child) for name, child in value.items()}
        elif isinstance(value, dict):
            result[key] = _strict_json_schema(value)
        elif isinstance(value, list):
            result[key] = [_strict_json_schema(v) if isinstance(v, dict) else v for v in value]
        else:
            result[key] = value
    if result.get("type") == "object":
        properties = result.get("properties")
        if not isinstance(properties, dict) or result.get("additionalProperties", False) is not False:
            # The contract itself cannot travel as a strict schema on any provider, so this is a protocol
            # rejection like any other: capability verification may fall back to the JSON object protocol.
            raise AssistantLLMError("此输出契约含开放对象，无法使用严格 schema 协议",
                                    code=AssistantFailureCode.REQUEST_PROTOCOL_ERROR, schema_protocol_rejected=True)
        result["additionalProperties"] = False
        result["required"] = list(properties)
    return result


def _request_payload(*, model: str, temperature: float, system_prompt: str, user_prompt: str,
                     response_model: type[BaseModel], stream: bool,
                     output_mode: OutputMode = "json_object",
                     extra_messages: Sequence[dict[str, str]] | None = None,
                     disable_thinking: bool = False) -> dict[str, Any]:
    schema = response_model.model_json_schema()
    system_content = (
        system_prompt
        if output_mode == "json_schema"
        else system_prompt + "\n仅输出符合 JSON schema 的 JSON 对象：" + json.dumps(schema, ensure_ascii=False)
    )
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system_content},
        {"role": "user", "content": user_prompt},
    ]
    if extra_messages:
        messages.extend({"role": str(item["role"]), "content": str(item["content"])} for item in extra_messages)
    if output_mode != "json_schema":
        messages.append({"role": "user", "content": "请只返回符合系统 schema 的 JSON 对象。"})
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "stream": stream,
        "response_format": {"type": "json_schema", "json_schema": {
            "name": response_model.__name__, "strict": True, "schema": _strict_json_schema(schema),
        }} if output_mode == "json_schema" else {"type": "json_object"},
    }
    # Only inject reasoning_effort when explicitly enabled for a team whose verified model accepts it.
    if disable_thinking:
        from app.core.config import get_settings

        reasoning_effort = (get_settings().ASSISTANT_MODEL_REASONING_EFFORT or "").strip()
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
    return payload


async def _invoke_stream(*, api_host: str, api_key: str, payload: dict[str, Any],
                         response_model: type[ResultT], error_prefix: str, timeout_seconds: float) -> ResultT:
    from app.core.config import get_settings
    from app.services.ai_http_client import ai_httpx_streaming_timeout

    def cap(configured: float | None) -> float:
        return timeout_seconds if configured is None else min(configured, timeout_seconds)

    phase_timeouts = ai_httpx_streaming_timeout(read=get_settings().AGENT_STRUCTURED_STREAM_CHUNK_TIMEOUT)
    streaming_timeout = httpx.Timeout(
        connect=cap(phase_timeouts.connect), write=cap(phase_timeouts.write),
        read=cap(phase_timeouts.read), pool=cap(phase_timeouts.pool),
    )
    chunks: list[str] = []
    finished = False
    async with _http_client(streaming_timeout) as client, client.stream(
        "POST", f"{api_host.rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=streaming_timeout,
    ) as response:
        if response.status_code >= 400:
            await response.aread()
            failure = _status_failure(response, error_prefix, api_key)
            assert failure is not None
            raise failure
        if response.headers.get("content-type", "").startswith("application/json"):
            await response.aread()
            return _parse_structured(response, response_model, error_prefix)
        async for line in response.aiter_lines():
            if line.strip() == "data: [DONE]":
                finished = True
                continue
            event = _stream_event(line)
            if event is None:
                continue
            if event.get("error"):
                raise AssistantLLMError(f"{error_prefix}：流式响应失败",
                                        code=AssistantFailureCode.UPSTREAM_UNAVAILABLE)
            choices = event.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                choice = choices[0]
                delta = choice.get("delta", choice.get("message", {}))
                finish_reason = choice.get("finish_reason")
                refused = isinstance(delta, dict) and delta.get("refusal")
                if finish_reason not in {None, "stop"} or refused:
                    raise AssistantLLMError(f"{error_prefix}：流式结果不完整或被拒绝",
                                            code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
                if finish_reason == "stop":
                    finished = True
            piece = _stream_piece(line)
            if piece:
                chunks.append(piece)
        if not finished:
            raise AssistantLLMError(f"{error_prefix}：流式结果未正常结束",
                                    code=AssistantFailureCode.MODEL_OUTPUT_INVALID)
    return _validate_content("".join(chunks), response_model, error_prefix)


def _stream_event(line: str) -> dict[str, Any] | None:
    raw = line.strip()
    if not raw.startswith("data:") or raw[5:].strip() in {"", "[DONE]"}:
        return None
    try:
        data = json.loads(raw[5:].strip())
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _stream_piece(line: str) -> str:
    event = _stream_event(line)
    if event is None:
        return ""
    choices = event.get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        return ""
    choice = choices[0]
    for key in ("delta", "message"):
        part = choice.get(key)
        if isinstance(part, dict):
            content = part.get("content")
            if isinstance(content, str):
                return content
    return ""
