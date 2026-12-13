"""Behavioral tests for the BI aggregate branch of the CRM query policy."""

from unittest.mock import Mock

import pytest

from app.services.agent.query import CRMFilter, CRMMetric, CRMQuerySpec, CRMSort
from app.services.agent.query.policy import QueryPolicyError, QueryPolicyValidator
from app.services.agent.tools.base import AgentToolContext

_OPPORTUNITY_AND_CUSTOMER = frozenset({"opportunity:view:own", "customer:view:own"})
_WON_AMOUNT = CRMMetric(key="won_amount", operator="sum", field="actual_amount")
_FIRST_HALF = CRMFilter(field="actual_closing_date", operator="between", value=["2026-01-01", "2026-06-30"])


def _context(permission_codes: frozenset[str] = _OPPORTUNITY_AND_CUSTOMER) -> AgentToolContext:
    return AgentToolContext(
        db=Mock(),
        team_id=7,
        user_id=42,
        session_id=11,
        authorization="Bearer signed-token",
        permission_codes=permission_codes,
    )


def _won_by_industry(**overrides: object) -> CRMQuerySpec:
    fields: dict[str, object] = {
        "resource": "opportunity",
        "projection": ["customer.industry", "actual_closing_date", "won_amount"],
        "metrics": [_WON_AMOUNT],
        "group_by": ["customer.industry"],
        "filters": [_FIRST_HALF],
        "time_grain": "month",
        "time_field": "actual_closing_date",
        "sorts": [CRMSort(field="won_amount", direction="desc")],
        "top_n": 5,
        "page_size": 50,
    }
    fields.update(overrides)
    return CRMQuerySpec.model_validate(fields)


def _rejection(spec: CRMQuerySpec, context: AgentToolContext | None = None) -> tuple[str, str | None]:
    with pytest.raises(QueryPolicyError) as raised:
        QueryPolicyValidator().validate(spec, context or _context())
    return raised.value.error.code, raised.value.error.field


def test_policy_accepts_a_registered_cross_theme_monthly_trend() -> None:
    spec = _won_by_industry()

    assert QueryPolicyValidator().validate(spec, _context()) == spec


def test_three_hop_path_requires_permission_on_every_joined_theme() -> None:
    spec = CRMQuerySpec(
        resource="payment",
        projection=["customer.industry", "payment_amount_total"],
        metrics=[CRMMetric(key="payment_amount_total", operator="sum", field="actual_amount")],
        group_by=["customer.industry"],
    )
    every_hop = frozenset({"payment:view:own", "contract:view:all", "customer:view:own"})

    assert QueryPolicyValidator().validate(spec, _context(every_hop)) == spec
    assert _rejection(spec, _context(every_hop - {"contract:view:all"}))[0] == "PERMISSION_DENIED"


@pytest.mark.parametrize("missing", ["opportunity:view:own", "customer:view:own"])
def test_aggregate_without_theme_or_hop_permission_is_denied(missing: str) -> None:
    assert _rejection(_won_by_industry(), _context(_OPPORTUNITY_AND_CUSTOMER - {missing}))[0] == "PERMISSION_DENIED"


@pytest.mark.parametrize(
    ("overrides", "code", "field"),
    [
        pytest.param(
            {"metrics": [CRMMetric(key="won_amount", operator="avg", field="actual_amount")]},
            "QUERY_INVALID",
            None,
            id="metric-operator-differs-from-registry",
        ),
        pytest.param(
            {"metrics": [CRMMetric(key="won_amount", operator="sum", field="total_amount")]},
            "QUERY_INVALID",
            None,
            id="metric-field-differs-from-registry",
        ),
        pytest.param(
            {"metrics": [CRMMetric(key="contract_count", operator="count")], "projection": ["customer.industry"]},
            "QUERY_INVALID",
            None,
            id="metric-from-another-theme",
        ),
        pytest.param({"metrics": [_WON_AMOUNT, _WON_AMOUNT]}, "QUERY_INVALID", None, id="duplicate-metric"),
        pytest.param(
            {"group_by": ["status", "owner_id", "customer.industry"]},
            "QUERY_LIMIT_EXCEEDED",
            None,
            id="more-than-two-dimensions",
        ),
        pytest.param(
            {"group_by": ["customer.account_name"], "projection": ["customer.account_name", "won_amount"]},
            "QUERY_INVALID",
            "customer.account_name",
            id="undeclared-target-dimension",
        ),
        pytest.param(
            {"group_by": ["customer.owner.name"], "projection": ["won_amount"]},
            "QUERY_UNSUPPORTED",
            "customer.owner.name",
            id="path-outside-join-whitelist",
        ),
        pytest.param(
            {"projection": ["customer.industry", "won_amount", "status"]},
            "QUERY_INVALID",
            "status",
            id="projection-outside-groups-and-metrics",
        ),
        pytest.param({"time_field": None}, "QUERY_INVALID", "time_field", id="grain-without-time-field"),
        pytest.param(
            {"time_field": "status", "filters": [CRMFilter(field="status", operator="eq", value="won")]},
            "QUERY_INVALID",
            "status",
            id="time-field-not-temporal",
        ),
        pytest.param({"filters": []}, "QUERY_INVALID", "actual_closing_date", id="open-time-range"),
        pytest.param(
            {"time_grain": None, "projection": ["customer.industry", "won_amount"]},
            "QUERY_INVALID",
            "time_field",
            id="time-field-without-grain",
        ),
        pytest.param({"group_by": [], "projection": ["won_amount"]}, "QUERY_INVALID", "top_n", id="top-n-without-groups"),
        pytest.param(
            {"sorts": [CRMSort(field="status", direction="asc")]},
            "QUERY_INVALID",
            "status",
            id="sort-outside-groups-and-metrics",
        ),
        pytest.param({"cursor": "cursor_2"}, "QUERY_INVALID", None, id="aggregate-cursor"),
        pytest.param({"page_size": 51}, "QUERY_LIMIT_EXCEEDED", None, id="page-size"),
        pytest.param(
            {"filters": [_FIRST_HALF, CRMFilter(field="amount_band", operator="in", value=["huge"])]},
            "QUERY_INVALID",
            "amount_band",
            id="unknown-bucket-segment",
        ),
    ],
)
def test_policy_rejects_aggregates_outside_the_semantic_contract(
    overrides: dict[str, object], code: str, field: str | None
) -> None:
    rejected_code, rejected_field = _rejection(_won_by_industry(**overrides))

    assert rejected_code == code
    if field is not None:
        assert rejected_field == field


@pytest.mark.parametrize(
    ("grain", "end", "accepted"),
    [("month", "2027-11-30", True), ("month", "2028-01-15", False), ("week", "2027-01-15", False)],
)
def test_aggregate_time_range_limit_depends_on_grain(grain: str, end: str, accepted: bool) -> None:
    spec = _won_by_industry(
        time_grain=grain,
        filters=[
            CRMFilter(field="actual_closing_date", operator="gte", value="2026-01-01"),
            CRMFilter(field="actual_closing_date", operator="lte", value=end),
        ],
    )

    if accepted:
        assert QueryPolicyValidator().validate(spec, _context()) == spec
    else:
        assert _rejection(spec) == ("QUERY_LIMIT_EXCEEDED", "actual_closing_date")


@pytest.mark.parametrize(
    "overrides",
    [{"time_field": "created_time"}, {"chart_hint": "bar"}],
)
def test_detail_query_rejects_analytics_only_fields(overrides: dict[str, object]) -> None:
    spec = CRMQuerySpec.model_validate({"resource": "customer", "projection": ["public_id"], **overrides})

    assert _rejection(spec)[0] == "QUERY_INVALID"


def test_dotted_detail_query_is_still_unsupported_relation_traversal() -> None:
    spec = CRMQuerySpec(resource="opportunity", projection=["customer.industry"])

    assert _rejection(spec) == ("QUERY_UNSUPPORTED", "customer.industry")
