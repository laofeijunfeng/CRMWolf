"""Threshold candidates for a clarification card: what「大合同」could mean (CRM-292, decision Q5=A)."""

from __future__ import annotations

from decimal import Decimal

from app.services.agent.bi.themes import DATA_SEMANTIC_REGISTRY
from app.services.agent.data.contracts import (
    ThresholdCandidate,
    ThresholdCandidatesQuery,
    ThresholdCandidatesResult,
    ThresholdSpec,
)
from app.services.agent.data.measures import _reject, amount_label
from app.services.agent.query.executor import CRMQueryExecutionError

_AMOUNT_BOUNDS = (Decimal(1_000_000), Decimal(500_000))
_COUNT_BOUNDS = (Decimal(10), Decimal(5))
TOP_FRACTION = Decimal("0.2")


def suggest_thresholds(query: ThresholdCandidatesQuery) -> ThresholdCandidatesResult:
    theme = DATA_SEMANTIC_REGISTRY.get(query.resource)
    field = theme.field(query.field) if theme is not None else None
    if field is None or not field.aggregable:
        raise _reject("QUERY_INVALID", f"{query.resource} 没有登记可设门槛的金额或数量字段 {query.field}")
    if field.kind == "amount":
        noun = "金额"
        bounds = _AMOUNT_BOUNDS
    else:
        noun = field.label
        bounds = _COUNT_BOUNDS
    candidates = [
        ThresholdCandidate(
            label=f"≥{amount_label(bound)}" if field.kind == "amount" else f"≥{bound:g}",
            description=f"只统计{field.label}不低于 {bound:g} 的记录",
            threshold=ThresholdSpec(field=field.key, gte=bound),
        )
        for bound in bounds
    ]
    percent = int(TOP_FRACTION * 100)
    candidates.append(
        ThresholdCandidate(
            label=f"{noun}前 {percent}%",
            description=f"按{field.label}从高到低取前 {percent}%",
            threshold=ThresholdSpec(field=field.key, top_fraction=TOP_FRACTION),
        )
    )
    return ThresholdCandidatesResult(
        resource=query.resource, field=field.key, field_label=field.label, candidates=candidates
    )


__all__ = ["CRMQueryExecutionError", "suggest_thresholds"]
