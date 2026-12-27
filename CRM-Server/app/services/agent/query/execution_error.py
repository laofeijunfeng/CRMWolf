# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.
"""User-safe classification of a failed read-only query for the UI protocol."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.services.agent.query.executor import CRMQueryExecutionError

_QUERY_ERROR_MESSAGES = {
    "QUERY_INVALID": "我还没看懂你要查什么，请补充客户、时间或内容。",
    "QUERY_UNSUPPORTED": "这次查询走错了执行通道，没有返回数据。",
    "QUERY_EMPTY": "没有找到符合条件的数据。",
    "PERMISSION_DENIED": "没有权限查看相关数据。",
    # Producers of this code refuse (too wide a time span, too many buckets, too large a page); none truncate.
    "QUERY_LIMIT_EXCEEDED": "查询超出系统上限，没有返回数据，请缩小时间范围或条件后再试。",
    "UPSTREAM_TIMEOUT": "查询响应超时了，请再试一次。",
    "UPSTREAM_UNAVAILABLE": "查询暂时没有回应，请稍后再试。",
    "INTERNAL_ERROR": "查询暂时没完成，请稍后再试。",
}


class QueryExecutionConfigurationError(RuntimeError):
    """A run-scoped dependency the page re-run needs is absent (the caller's own credential)."""


class AgentExecutionError(BaseModel):
    """A query failure as the UI may show it: a closed code and server-authored copy, never a provider body."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    retryable: bool = False


def query_execution_error(exc: Exception) -> AgentExecutionError:
    """Map one query failure to the user-safe error every channel shows.

    ``QUERY_EXECUTION_FAILED`` marks an unexpected exception; callers log it.
    """

    if isinstance(exc, QueryExecutionConfigurationError):
        return AgentExecutionError(
            code="QUERY_EXECUTION_NOT_CONFIGURED",
            message="查询服务配置不完整，无法执行本次请求。",
            retryable=False,
        )
    if isinstance(exc, CRMQueryExecutionError):
        return AgentExecutionError(
            code=exc.error.code,
            message=_QUERY_ERROR_MESSAGES.get(exc.error.code, "查询服务暂时不可用，请稍后重试。"),
            retryable=exc.error.retryable,
        )
    return AgentExecutionError(
        code="QUERY_EXECUTION_FAILED",
        message="查询暂时没完成，请稍后再试。",
        retryable=True,
    )
