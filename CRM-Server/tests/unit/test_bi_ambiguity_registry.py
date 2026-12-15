# ruff: noqa: RUF001
"""Registered ambiguous terms produce the same server-authored options for every model (CRM-286)."""

from __future__ import annotations

import time
from datetime import date

import pytest

from app.services.agent.bi.ambiguity_registry import AMBIGUITY_REGISTRY, ambiguity_catalog
from app.services.agent.bi.relative_period import BIPeriod
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY as registry
from app.services.agent.query.policy import QueryPolicyValidator
from app.services.agent.tools.base import AgentToolContext


def _ctx(permissions: frozenset[str]) -> AgentToolContext:
    return AgentToolContext(
        db=None,  # type: ignore[arg-type]
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer t",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 10,
    )


def test_performance_offers_the_three_registered_definitions_with_design_copy():
    entry = AMBIGUITY_REGISTRY["performance"]
    assert entry.prompt == "「业绩」有 3 种统计口径，请选择"
    assert [(c.label, c.definition) for c in entry.candidates] == [
        ("有效合同签约额", "按签署日期统计，自动剔除草稿、撤销与软删合同"),
        ("已确认回款额", "按到账日期统计已确认的回款"),
        ("赢单商机金额", "按赢单日期统计已赢单的商机金额"),
    ]
    assert [c.time_field for c in entry.candidates] == ["signing_date", "payment_date", "actual_closing_date"]


def test_candidates_bind_the_same_period_to_their_own_business_date():
    period = BIPeriod(unit="month")
    candidates = AMBIGUITY_REGISTRY["performance"].candidates
    specs = [c.to_spec(registry, period=period, today=date(2026, 12, 15)) for c in candidates]
    windows = [tuple(f.value) for spec in specs for f in spec.filters]
    assert windows == [("2026-12-01", "2026-12-15")] * 3
    assert [spec.resource for spec in specs] == ["contract", "payment", "opportunity"]
    assert [spec.metrics[0].key for spec in specs] == [
        "contract_total_amount", "confirmed_payment_amount", "won_amount",
    ]
    assert all(spec.group_by == [] and spec.scope == "accessible" for spec in specs)


def test_every_performance_candidate_is_executable_for_a_full_permission_viewer():
    ctx = _ctx(frozenset({"customer:view:all", "contract:view:all", "opportunity:view:all", "payment:view:all"}))
    for candidate in AMBIGUITY_REGISTRY["performance"].candidates:
        spec = candidate.to_spec(registry, period=BIPeriod(unit="quarter"), today=date(2026, 12, 15))
        QueryPolicyValidator(registry=registry).validate(spec, ctx)


def test_health_has_no_executable_candidate_and_three_registered_follow_ups():
    entry = AMBIGUITY_REGISTRY["health"]
    assert entry.candidates == ()
    assert entry.prompt is None
    assert [c.label for c in entry.follow_ups] == ["客户状态分布", "已确认回款额", "赢单金额"]
    ctx = _ctx(frozenset({"customer:view:all", "opportunity:view:all", "payment:view:all"}))
    for candidate in entry.follow_ups:
        spec = candidate.to_spec(registry, period=BIPeriod(unit="quarter"), today=date(2026, 12, 15))
        QueryPolicyValidator(registry=registry).validate(spec, ctx)
    snapshot = AMBIGUITY_REGISTRY["health"].follow_ups[0].to_spec(registry, period=BIPeriod(unit="quarter"))
    assert snapshot.filters == [] and snapshot.group_by == ["status"]


def test_catalog_exposes_wording_not_query_internals():
    catalog = ambiguity_catalog()
    assert [item["key"] for item in catalog] == ["performance", "health"]
    performance = catalog[0]
    assert performance["term"] == "业绩"
    assert performance["answerable"] is True
    assert performance["candidates"][0] == {
        "label": "有效合同签约额", "definition": "按签署日期统计，自动剔除草稿、撤销与软删合同",
    }
    assert catalog[1]["answerable"] is False
    assert "metric_keys" not in str(catalog)


@pytest.mark.parametrize("key", ["performance", "health"])
def test_option_values_are_unique_inside_an_entry(key):
    entry = AMBIGUITY_REGISTRY[key]
    assert len({c.value for c in entry.candidates}) == len(entry.candidates)
    assert len({c.value for c in entry.follow_ups}) == len(entry.follow_ups)
