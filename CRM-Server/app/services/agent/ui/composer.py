"""Project typed CRM Query results into the CRM Agent UI protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

from pydantic import Field

if TYPE_CHECKING:
    from app.services.agent.orchestrator.contracts import AgentExecutionError
    from app.services.agent.query.agent import CRMQueryAgentResult
    from app.services.agent.query.registry import CustomerContextResult
    from app.services.agent.query.schemas import CRMQueryResult, EntityRef

from app.services.agent.ui.markdown import (
    normalize_agent_markdown_for_ui,
    project_agent_markdown_to_plain_text,
)
from app.services.agent.ui.schemas import (
    AgentErrorCode,
    AgentUIAction,
    AgentUIBlock,
    AgentUIContractModel,
    AgentUIMetadata,
    EntityListBlock,
    EntityListItem,
    ErrorBlock,
    TextBlock,
)
from app.services.assistant.failure_contract import root_failure_code, root_failure_presentation

AgentUIRoute = Literal["QUERY", "WORKFLOW", "CLARIFY"]
_UI_ERROR_CODE_BY_INTERNAL_CODE = {
    "ROOT_DECISION_MODEL_TIMEOUT": "UPSTREAM_TIMEOUT",
    "ROOT_DECISION_MODEL_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "ROOT_DECISION_INVALID_OUTPUT": "MODEL_OUTPUT_INVALID",
    "ROOT_CONTEXT_UNAVAILABLE": "CHECKPOINT_UNAVAILABLE",
    "WORKFLOW_CHECKPOINT_UNAVAILABLE": "CHECKPOINT_UNAVAILABLE",
    "INTERACTION_RESOLUTION_UNAVAILABLE": "ACTION_INVALID",
    "QUERY_SEMANTIC_INTENT_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "QUERY_IDENTITY_UNAVAILABLE": "UPSTREAM_UNAVAILABLE",
    "QUERY_EXECUTION_FAILED": "UPSTREAM_UNAVAILABLE",
    "WORKFLOW_EXECUTION_FAILED": "UPSTREAM_UNAVAILABLE",
}

_QUERY_FAILURE_TITLE = "查询没完成"

_ALLOWED_ERROR_CODES = {
    "ROUTE_AMBIGUOUS",
    "ENTITY_AMBIGUOUS",
    "QUERY_INVALID",
    "QUERY_UNSUPPORTED",
    "QUERY_EMPTY",
    "PERMISSION_DENIED",
    "QUERY_LIMIT_EXCEEDED",
    "UPSTREAM_TIMEOUT",
    "UPSTREAM_UNAVAILABLE",
    "CHECKPOINT_UNAVAILABLE",
    "MODEL_OUTPUT_INVALID",
    "RESULT_SET_EXPIRED",
    "ACTION_ALREADY_CONSUMED",
    "ACTION_EXPIRED",
    "ACTION_INVALID",
    "TURN_IN_PROGRESS",
    "IDEMPOTENCY_KEY_REUSED",
    "INTERNAL_ERROR",
    "AI_UNAVAILABLE",
    "QUALITY_NOT_PASSED",
    "CUSTOMER_NOT_FOUND",
    "CRM_WRITE_REJECTED",
    "UNKNOWN_ACTION_NOMINATED",
    "UNKNOWN_COMMIT_RESULT",
    "CONFIGURATION_ERROR",
    "REQUEST_PROTOCOL_ERROR",
    "AUTHENTICATION_ERROR",
    "STATE_CONFLICT",
    "RETRYABLE_DEPENDENCY_FAILURE",
    "STRUCTURING_UNAVAILABLE",
    "QUALITY_GATE_UNAVAILABLE",
}


class AgentUIMessageBody(AgentUIContractModel):
    """Validated UI payload composed for a query response."""

    state: Literal["final"] = "final"
    blocks: list[AgentUIBlock] = Field(default_factory=list)
    suggested_actions: list[AgentUIAction] = Field(default_factory=list)
    metadata: AgentUIMetadata


@dataclass(frozen=True)
class AgentUIComposition:
    """Pure-text projection and validated UI body for a query response."""

    content: str
    body: AgentUIMessageBody


class AgentUIComposer:
    """Project typed CRM Query results into Agent UI blocks."""

    def compose_query_result(self, query_result: CRMQueryAgentResult) -> AgentUIComposition:
        response = query_result.response
        text = response.answer or response.clarification_question
        if text is None:
            raise ValueError("Query result has no user-visible response")

        query_projection = self._query_block(query_result.query_results)
        if query_projection is not None:
            return self._query_list_composition(text, query_projection)
        context_projection = self._authoritative_entity_block(
            query_result.authoritative_entity_refs
        ) or self._customer_context_block(query_result.customer_context_results)
        if context_projection is None:
            return self._composition(text=text, route="QUERY")
        return self._composition(
            text=text,
            route="QUERY",
            blocks=(context_projection,),
            result_set_id=context_projection.result_set_id,
        )

    def compose_query_text(self, text: str) -> AgentUIComposition:
        """Answer a query turn with server-decided text and no engine result."""

        return self._composition(text=text, route="QUERY")

    def compose_query_page(self, result: CRMQueryResult, *, text: str) -> AgentUIComposition:
        """Project one deterministic re-run page of an already-answered query."""

        block = self._query_block([result])
        if block is None:
            return self._composition(text=text, route="QUERY")
        return self._query_list_composition(text, block)

    def compose_query_failure(self, error: AgentExecutionError) -> AgentUIComposition:
        return self._error_composition(
            text=error.message,
            route="QUERY",
            block=self._error_block(
                code=error.code,
                title=_QUERY_FAILURE_TITLE,
                message=error.message,
                retryable=error.retryable,
            ),
        )

    def _query_list_composition(self, text: str, block: EntityListBlock) -> AgentUIComposition:
        if block.entity_type == "customer":
            text = f"共找到 {block.total} 家公司。"
        return self._composition(
            text=text,
            route="QUERY",
            blocks=(block,),
            result_set_id=block.result_set_id,
        )

    @staticmethod
    def _error_composition(
        *,
        text: str,
        route: AgentUIRoute | None,
        block: ErrorBlock,
        blocks: tuple[AgentUIBlock, ...] = (),
    ) -> AgentUIComposition:
        if block.code in {"REQUEST_PROTOCOL_ERROR", "AUTHENTICATION_ERROR"}:
            text = block.message
        projected_content = project_agent_markdown_to_plain_text(text)
        return AgentUIComposition(
            content=projected_content,
            body=AgentUIMessageBody(
                state="final",
                blocks=[*blocks, block],
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route=route,
                    accessibility_label=projected_content,
                ),
            ),
        )

    @staticmethod
    def _composition(
        *,
        text: str,
        route: AgentUIRoute | None,
        leading_blocks: tuple[AgentUIBlock, ...] = (),
        blocks: tuple[AgentUIBlock, ...] = (),
        result_set_id: str | None = None,
        include_text_block: bool = True,
    ) -> AgentUIComposition:
        projected_content = project_agent_markdown_to_plain_text(text)
        safe_text, text_format = normalize_agent_markdown_for_ui(text)
        text_blocks: tuple[AgentUIBlock, ...] = ()
        if include_text_block:
            text_blocks = (
                TextBlock(
                    id="b_text_1",
                    type="text",
                    format=text_format,
                    text=safe_text,
                ),
            )
        return AgentUIComposition(
            content=projected_content,
            body=AgentUIMessageBody(
                state="final",
                blocks=[*leading_blocks, *text_blocks, *blocks],
                suggested_actions=[],
                metadata=AgentUIMetadata(
                    route=route,
                    result_set_id=result_set_id,
                    accessibility_label=projected_content,
                ),
            ),
        )

    def _query_block(
        self,
        query_results: list[CRMQueryResult],
    ) -> EntityListBlock | None:
        result = next((item for item in query_results if item.rows or item.status == "EMPTY"), None)
        if result is None:
            return None

        if not result.entity_refs:
            return None
        if len(result.entity_refs) != len(result.rows):
            raise ValueError("Query entity list rows require authoritative entity references")

        items = [EntityListItem(entity_ref=ref) for ref in result.entity_refs]
        return EntityListBlock(
            id="b_entity_list_1",
            type="entity_list",
            entity_type=result.resource,
            items=items,
            total=result.total if result.total is not None else len(items),
            result_set_id=result.result_set_id,
        )

    @staticmethod
    def _authoritative_entity_block(
        refs: list[EntityRef],
    ) -> EntityListBlock | None:
        if not refs:
            return None
        resources = {ref.resource for ref in refs}
        if len(resources) != 1:
            return None
        unique_refs = []
        seen: set[tuple[str, str]] = set()
        for ref in refs:
            key = (ref.resource, ref.public_id)
            if key not in seen:
                seen.add(key)
                unique_refs.append(ref)
        result_set_id = unique_refs[0].result_set_id
        if any(ref.result_set_id != result_set_id for ref in unique_refs):
            result_set_id = None
            unique_refs = [
                ref.model_copy(update={"result_set_id": None}) for ref in unique_refs
            ]
        return EntityListBlock(
            id="b_entity_list_1",
            type="entity_list",
            entity_type=unique_refs[0].resource,
            items=[EntityListItem(entity_ref=ref) for ref in unique_refs],
            total=len(unique_refs),
            result_set_id=result_set_id,
        )

    @classmethod
    def _customer_context_block(
        cls,
        context_results: list[CustomerContextResult],
    ) -> EntityListBlock | None:
        """Expose customer-context targets as clickable entity references."""

        return cls._authoritative_entity_block(
            [result.customer_ref for result in context_results]
        )

    @staticmethod
    def _error_block(
        *,
        code: str,
        title: str,
        message: str,
        retryable: bool,
    ) -> ErrorBlock:
        normalized_code = _UI_ERROR_CODE_BY_INTERNAL_CODE.get(code, code)
        normalized = cast(
            "AgentErrorCode",
            normalized_code if normalized_code in _ALLOWED_ERROR_CODES else "INTERNAL_ERROR",
        )
        if normalized in {"REQUEST_PROTOCOL_ERROR", "AUTHENTICATION_ERROR"}:
            presentation = root_failure_presentation(root_failure_code(normalized))
            title = presentation.title
            message = presentation.message
            retryable = False
        return ErrorBlock(
            id="b_error_1",
            type="error",
            code=normalized,
            title=title,
            message=message,
            retryable=retryable,
        )
