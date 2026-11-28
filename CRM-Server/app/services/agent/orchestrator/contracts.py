"""Stable contracts at the read-only CRM Query Orchestrator seam."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.services.agent.principal import AgentPrincipal  # noqa: TC001
from app.services.agent.query import (  # noqa: TC001
    CRMQueryAgentModelConfig,
    CRMQueryAgentResult,
    CRMQuerySpec,
    EntityRef,
)
from app.services.agent.query.semantic_intent import CRMQuerySemanticIntent  # noqa: TC001
from app.services.agent.semantic_plan import AgentSemanticPlan

# Backwards-compatible name for callers of the orchestrator contract module.
RootSemanticPlan = AgentSemanticPlan


class OrchestratorContractModel(BaseModel):
    """Closed-world base for orchestrator contracts."""

    model_config = ConfigDict(extra="forbid", strict=True)


class RootDecisionModelConfig(OrchestratorContractModel):
    api_host: str = Field(min_length=1, max_length=2048)
    api_key: str = Field(min_length=1, max_length=4096)
    model: str = Field(min_length=1, max_length=256)
    temperature: float = Field(default=0.0, ge=0, le=2)
    enable_thinking: bool | None = None
    max_tokens: int | None = Field(default=None, ge=1)


class ResultSetContext(OrchestratorContractModel):
    result_set_id: str = Field(min_length=1, max_length=128)
    ordered_entity_refs: list[EntityRef] = Field(default_factory=list, max_length=100)


class QueryExecutionInput(OrchestratorContractModel):
    """Server-authorized query input, optionally carrying semantic preflight."""

    text: str = Field(min_length=1, max_length=20_000)
    principal: AgentPrincipal
    selected_entity: EntityRef | None = None
    previous_query: CRMQuerySpec | None = None
    result_set: ResultSetContext | None = None
    semantic_intent: CRMQuerySemanticIntent | None = None


class AgentExecutionError(OrchestratorContractModel):
    code: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=2000)
    retryable: bool = False


@dataclass(frozen=True)
class RootRuntimeContext:
    """Run-scoped dependencies required by read-only query execution."""

    db: object | None = None
    authorization: str | None = None
    metadata: dict[str, object] = field(default_factory=dict)
    deadline_at: float | None = None
    permission_codes: frozenset[str] = frozenset()
    root_model_config: RootDecisionModelConfig | None = None
    query_model_config: CRMQueryAgentModelConfig | None = None
    semantic_intent_cache: dict[str, CRMQuerySemanticIntent] = field(default_factory=dict)
    semantic_intent_failures: set[str] = field(default_factory=set)
    semantic_plan_cache: dict[str, AgentSemanticPlan] = field(default_factory=dict)
    semantic_plan_failures: set[str] = field(default_factory=set)


class SemanticIntentResolver(Protocol):
    async def resolve(
        self,
        text: str,
        *,
        model_config: CRMQueryAgentModelConfig,
        runtime: RootRuntimeContext,
    ) -> CRMQuerySemanticIntent: ...


class QueryExecutor(Protocol):
    async def execute(
        self,
        request: QueryExecutionInput,
        *,
        runtime: RootRuntimeContext,
    ) -> CRMQueryAgentResult: ...
