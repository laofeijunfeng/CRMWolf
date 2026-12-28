"""Proposal ordering planner for post-commit CRM proposals.

Natural-language gap-asking nomination was retired in Sales Assistant 3.5 (handled natively by the single Agent loop).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.services.assistant.llm import (
    PROPOSAL_ORDER_SYSTEM_PROMPT,
    proposal_order_user_prompt,
)
from app.services.assistant.model_transport import (
    AssistantModelTransport,
    team_disable_thinking,
    team_model_credentials,
    team_output_mode,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

PLANNER_TIMEOUT_SECONDS = 20.0


class ProposalOrder(BaseModel):
    """Closed wire shape of the model's order: every candidate's index, each exactly once."""

    model_config = ConfigDict(extra="forbid")

    order: list[str] = Field(min_length=1)


@dataclass(frozen=True)
class ProposalBrief:
    """One follow-up CRM proposal candidate shown to the ordering model."""

    index: str
    kind: str
    label: str
    target: str


class NextStepPlanner(Protocol):
    """Orders post-commit CRM proposals; production implementation is async and may fail."""

    async def order_proposals(
        self, db: Session, *, team_id: int, candidates: Sequence[ProposalBrief], source: str
    ) -> list[str] | None: ...


class RealNextStepPlanner:
    def __init__(self, evaluator: AssistantModelTransport | None = None) -> None:
        self.evaluator = evaluator or AssistantModelTransport()

    async def order_proposals(
        self, db: Session, *, team_id: int, candidates: Sequence[ProposalBrief], source: str
    ) -> list[str] | None:
        host, key, name = team_model_credentials(db, team_id)
        result = await self.evaluator.ainvoke_structured(
            api_host=host,
            api_key=key,
            model=name,
            output_mode=team_output_mode(db, team_id),
            disable_thinking=team_disable_thinking(db, team_id),
            temperature=0.0,
            system_prompt=PROPOSAL_ORDER_SYSTEM_PROMPT,
            user_prompt=proposal_order_user_prompt(candidates=candidates, source=source),
            response_model=ProposalOrder,
            error_prefix="后续提议排序",
            timeout_seconds=PLANNER_TIMEOUT_SECONDS,
            stage="proposal_order",
            stream=True,
            retry_timeouts=True,
        )
        if result is None:
            return None
        return ProposalOrder.model_validate(result).order
