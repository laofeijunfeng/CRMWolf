# ruff: noqa: RUF001
"""Registered ambiguous business terms and the queries the server offers for them (CRM-286).

The model only nominates which registered term a question uses (``ambiguities``); the options,
their definitions and the exact queries come from here, so every model shows the same card.
Entries with no executable candidates (``health``) are answered as "not answered" and their
``follow_ups`` become the one-tap follow-up entries under that item.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

from app.services.agent.bi.relative_period import BIPeriod, period_filters, resolve_period
from app.services.agent.query.schemas import CRMMetric, CRMQuerySpec, CRMResource

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import date

    from app.services.agent.bi.semantic_registry import SemanticRegistry


@dataclass(frozen=True)
class AmbiguityCandidate:
    """One server-authored query behind a card option or a follow-up entry."""

    value: str
    label: str
    definition: str
    resource: CRMResource
    metric_keys: tuple[str, ...]
    # None is a snapshot: no period is bound and the whole history is counted.
    time_field: str | None
    locked_definition: str
    group_by: tuple[str, ...] = ()

    def to_spec(
        self,
        registry: SemanticRegistry,
        *,
        period: BIPeriod | None = None,
        today: date | None = None,
        scope: Literal["accessible", "mine", "team"] = "accessible",
        group_by: tuple[str, ...] = (),
    ) -> CRMQuerySpec:
        """Bind the candidate to this turn's period and scope; the caller validates the result."""

        theme = registry.get(self.resource)
        metrics = []
        for key in dict.fromkeys(self.metric_keys):
            definition = theme.metric(key) if theme is not None else None
            if definition is None and theme is not None:
                derived = theme.derived_metric(key)
                numerator = theme.metric(derived.numerator) if derived is not None else None
                if numerator is not None:
                    definition = numerator
            metrics.append(
                CRMMetric(
                    key=key,
                    operator=definition.operator if definition else "count",
                    field=definition.field if definition else None,
                )
            )
        groups = list(dict.fromkeys((*self.group_by, *group_by)))
        filters = []
        if period is not None and self.time_field is not None:
            start, end = resolve_period(period, today=today)
            filters = period_filters(self.time_field, start, end)
        return CRMQuerySpec(
            resource=self.resource,
            metrics=metrics,
            filters=filters,
            group_by=groups,
            scope=scope,
            projection=[*groups, *(metric.key for metric in metrics)],
        )


@dataclass(frozen=True)
class AmbiguityEntry:
    key: str
    term: str
    candidates: tuple[AmbiguityCandidate, ...]
    follow_ups: tuple[AmbiguityCandidate, ...] = ()

    @property
    def prompt(self) -> str | None:
        if not self.candidates:
            return None
        return f"「{self.term}」有 {len(self.candidates)} 种统计口径，请选择"

    def catalog(self) -> dict[str, object]:
        """What both model calls see: keys, terms and candidate wording, never query internals."""

        return {
            "key": self.key,
            "term": self.term,
            "candidates": [{"label": c.label, "definition": c.definition} for c in self.candidates],
            "answerable": bool(self.candidates),
        }


AMBIGUITY_REGISTRY: Mapping[str, AmbiguityEntry] = MappingProxyType(
    {
        "performance": AmbiguityEntry(
            key="performance",
            term="业绩",
            candidates=(
                AmbiguityCandidate(
                    value="contract_signed_amount",
                    label="有效合同签约额",
                    definition="按签署日期统计，自动剔除草稿、撤销与软删合同",
                    resource="contract",
                    metric_keys=("contract_total_amount",),
                    time_field="signing_date",
                    locked_definition="有效合同签约额",
                ),
                AmbiguityCandidate(
                    value="confirmed_payment_amount",
                    label="已确认回款额",
                    definition="按到账日期统计已确认的回款",
                    resource="payment",
                    metric_keys=("confirmed_payment_amount",),
                    time_field="payment_date",
                    locked_definition="已确认回款额",
                ),
                AmbiguityCandidate(
                    value="won_opportunity_amount",
                    label="赢单商机金额",
                    definition="按赢单日期统计已赢单的商机金额",
                    resource="opportunity",
                    metric_keys=("won_amount",),
                    time_field="actual_closing_date",
                    locked_definition="赢单商机金额",
                ),
            ),
        ),
        "health": AmbiguityEntry(
            key="health",
            term="健康度",
            # No registered health metric exists; the concept is answered as not answered (Q3-A).
            candidates=(),
            follow_ups=(
                AmbiguityCandidate(
                    value="customer_status_distribution",
                    label="客户状态分布",
                    definition="按客户状态统计当前可见客户的数量",
                    resource="customer",
                    metric_keys=("customer_count",),
                    time_field=None,
                    locked_definition="客户状态分布",
                    group_by=("status",),
                ),
                AmbiguityCandidate(
                    value="confirmed_payment_amount",
                    label="已确认回款额",
                    definition="按到账日期统计已确认的回款",
                    resource="payment",
                    metric_keys=("confirmed_payment_amount",),
                    time_field="payment_date",
                    locked_definition="已确认回款额",
                ),
                AmbiguityCandidate(
                    value="won_amount",
                    label="赢单金额",
                    definition="按赢单日期统计已赢单商机的实际成交金额",
                    resource="opportunity",
                    metric_keys=("won_amount",),
                    time_field="actual_closing_date",
                    locked_definition="赢单金额",
                ),
            ),
        ),
    }
)


def ambiguity_catalog() -> list[dict[str, object]]:
    return [entry.catalog() for entry in AMBIGUITY_REGISTRY.values()]
