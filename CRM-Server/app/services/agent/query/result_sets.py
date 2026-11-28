"""Result-set signing helpers for CRM query results."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.utils.public_id import generate_public_id

if TYPE_CHECKING:
    from app.services.agent.query.schemas import CRMQueryResult


def sign_query_results(results: list[CRMQueryResult]) -> list[CRMQueryResult]:
    """Stamp each completed result and its entity refs with one public result-set id."""

    signed: list[CRMQueryResult] = []
    for result in results:
        if result.executed_query is None:
            raise RuntimeError("completed CRM query result requires an executed query")
        result_set_id = result.result_set_id or generate_public_id("rs")
        signed.append(
            result.model_copy(
                update={
                    "result_set_id": result_set_id,
                    "entity_refs": [
                        ref.model_copy(update={"result_set_id": result_set_id}) for ref in result.entity_refs
                    ],
                }
            )
        )
    return signed
