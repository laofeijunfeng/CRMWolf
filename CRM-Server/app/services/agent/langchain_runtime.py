"""Shared LangChain runtime helpers for CRM AI Agent."""
from __future__ import annotations

from typing import Literal, TypeVar
from typing import TYPE_CHECKING

from pydantic import BaseModel, ValidationError

from app.services.ai_http_client import managed_ai_http_clients
if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.services.agent.orchestrator.contracts import RootDecisionModelConfig
    from app.services.agent.query.agent import CRMQueryAgentModelConfig


try:
    from langchain.agents import create_agent
except Exception:  # pragma: no cover - optional production dependency
    create_agent = None  # type: ignore[assignment]

try:
    from langchain.agents.structured_output import ProviderStrategy, ToolStrategy
except Exception:  # pragma: no cover - optional production dependency
    ProviderStrategy = None  # type: ignore[assignment]
    ToolStrategy = None  # type: ignore[assignment]

try:
    from langchain_openai import ChatOpenAI
except Exception:  # pragma: no cover - optional production dependency
    ChatOpenAI = None  # type: ignore[assignment]


StructuredResultT = TypeVar("StructuredResultT", bound=BaseModel)
StructuredOutputStrategy = Literal["auto", "provider", "tool"]


class AgentLangChainStructuredOutputError(Exception):
    """Raised when LangChain structured output cannot be called or validated."""


class AgentLangChainRuntime:
    """Small harness around LangChain structured-output agent calls."""

    def __init__(self, agent_factory=None, chat_model_factory=None) -> None:
        self.agent_factory = create_agent if agent_factory is None else agent_factory
        self.chat_model_factory = ChatOpenAI if chat_model_factory is None else chat_model_factory

    async def ainvoke_structured(
        self,
        *,
        api_host: str,
        api_key: str,
        model: str,
        temperature: float,
        enable_thinking: bool | None = None,
        system_prompt: str,
        user_prompt: str,
        response_model: type[StructuredResultT],
        structured_output_strategy: StructuredOutputStrategy = "auto",
        middleware: list[object] | None = None,
        tools: list[object] | None = None,
        error_prefix: str,
    ) -> StructuredResultT | None:
        if self.agent_factory is None or self.chat_model_factory is None:
            return None

        try:
            model_kwargs: dict[str, object] = {
                "model": model,
                "api_key": api_key,
                "base_url": api_host,
                "temperature": temperature,
                "max_retries": 0,
            }
            if enable_thinking is not None:
                model_kwargs["extra_body"] = {"enable_thinking": enable_thinking}
            use_managed_transport = self.chat_model_factory is ChatOpenAI
            async with managed_ai_http_clients(enabled=use_managed_transport) as transport_kwargs:
                chat_model = self.chat_model_factory(
                    **model_kwargs,
                    **transport_kwargs,
                )
                agent = self.agent_factory(
                    model=chat_model,
                    tools=tools or [],
                    system_prompt=system_prompt,
                    response_format=self._response_format(response_model, structured_output_strategy),
                    middleware=middleware or [],
                )
                response = await agent.ainvoke({"messages": [{"role": "user", "content": user_prompt}]})
        except Exception as exc:
            raise RuntimeError(
                f"{error_prefix} 调用失败\uff1a{exc.__class__.__name__}: {_safe_error_message(exc)}"
            ) from exc

        structured_response = response.get("structured_response") if isinstance(response, dict) else None
        if isinstance(structured_response, response_model):
            return structured_response
        if structured_response is not None:
            try:
                return response_model.model_validate(structured_response)
            except ValidationError as exc:
                raise AgentLangChainStructuredOutputError(f"{error_prefix} 结果无效\uff1a{exc!s}") from exc
        raise AgentLangChainStructuredOutputError(f"{error_prefix} 未返回结构化结果。")

    @staticmethod
    def _response_format(
        response_model: type[StructuredResultT],
        strategy: StructuredOutputStrategy,
    ) -> object:
        if strategy == "provider":
            if ProviderStrategy is None:
                return response_model
            return ProviderStrategy(response_model)
        if strategy == "tool":
            if ToolStrategy is None:
                return response_model
            return ToolStrategy(response_model)
        return response_model


def agent_model_enable_thinking(model_name: str) -> bool | None:
    """Return explicit transport options required by known model families."""

    normalized = model_name.strip().lower()
    if normalized.startswith("qwen3") or normalized.startswith("grok"):
        return False
    return None


def _safe_error_message(exc: BaseException, limit: int = 240) -> str:
    message = str(exc).strip()
    if not message:
        return "-"
    if len(message) <= limit:
        return message
    return f"{message[:limit]}..."


agent_langchain_runtime = AgentLangChainRuntime()


def load_agent_model_configs(
    db: Session,
    *,
    team_id: int,
) -> tuple[RootDecisionModelConfig, CRMQueryAgentModelConfig]:
    from fastapi import HTTPException

    from app.crud.ai_config import ai_config_crud
    from app.services.agent.orchestrator.contracts import RootDecisionModelConfig
    from app.services.agent.query.agent import CRMQueryAgentModelConfig

    config = ai_config_crud.get_config(db, team_id)
    api_key = ai_config_crud.get_decrypted_api_key(db, team_id)
    if config is None or not isinstance(api_key, str) or not api_key.strip():
        raise HTTPException(
            status_code=503,
            detail="AI 模型配置不可用。请先完成团队 AI 配置。",
        )
    api_host = getattr(config, "api_host", None)
    model_name = getattr(config, "model_name", None)
    temperature = getattr(config, "temperature", None)
    if not isinstance(api_host, str) or not api_host.strip():
        raise HTTPException(status_code=503, detail="AI 模型地址配置无效。")
    if not isinstance(model_name, str) or not model_name.strip():
        raise HTTPException(status_code=503, detail="AI 模型名称配置无效。")
    if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
        raise HTTPException(status_code=503, detail="AI 模型温度配置无效。")
    enable_thinking = agent_model_enable_thinking(model_name)
    raw_max_tokens = getattr(config, "max_tokens", None)
    max_tokens = (
        raw_max_tokens
        if isinstance(raw_max_tokens, int) and not isinstance(raw_max_tokens, bool) and raw_max_tokens > 0
        else None
    )
    return (
        RootDecisionModelConfig(
            api_host=api_host,
            api_key=api_key,
            model=model_name,
            temperature=0,
            enable_thinking=enable_thinking,
            max_tokens=max_tokens,
        ),
        CRMQueryAgentModelConfig(
            api_host=api_host,
            api_key=api_key,
            model=model_name,
            temperature=float(temperature),
            enable_thinking=enable_thinking,
            max_tokens=max_tokens,
        ),
    )
