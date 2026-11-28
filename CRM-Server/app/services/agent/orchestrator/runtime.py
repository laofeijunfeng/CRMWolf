"""Production assembly for the read-only CRM Query Agent runtime."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.services.agent.orchestrator.query_executor import CRMQueryAgentExecutor
from app.services.agent.query import (
    CRMQueryAgent,
    CRMReadToolRegistry,
    DefaultCRMQueryExecutor,
    DefaultCustomerContextReader,
)
from app.services.agent.query.executor import FollowUpTaskDetailAPIAdapter
from app.services.agent.query.semantic_intent import LLMQuerySemanticIntentResolver
from app.services.agent.tools.api_client import InternalCRMAPIClient


@lru_cache(maxsize=1)
def get_query_semantic_intent_resolver() -> LLMQuerySemanticIntentResolver:
    return LLMQuerySemanticIntentResolver(timeout_seconds=get_settings().AGENT_QUERY_SEMANTIC_TIMEOUT)


@lru_cache(maxsize=1)
def _internal_crm_api_client() -> InternalCRMAPIClient:
    return InternalCRMAPIClient()


@lru_cache(maxsize=1)
def get_crm_query_spec_executor() -> DefaultCRMQueryExecutor:
    """Deterministic, policy-validated QuerySpec executor (no model call)."""

    return DefaultCRMQueryExecutor(api_client=_internal_crm_api_client())


@lru_cache(maxsize=1)
def get_crm_query_agent_executor() -> CRMQueryAgentExecutor:
    """The one read-only CRM Query Agent seam shared by every channel."""

    query_agent = CRMQueryAgent(
        CRMReadToolRegistry(
            executor=get_crm_query_spec_executor(),
            customer_context_reader=DefaultCustomerContextReader(),
            follow_up_task_detail_reader=FollowUpTaskDetailAPIAdapter(_internal_crm_api_client()),
        )
    )
    return CRMQueryAgentExecutor(
        query_agent=query_agent,
        semantic_intent_resolver=get_query_semantic_intent_resolver(),
    )

