"""Contract tests for the deterministic CRM query seam."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from app.services.agent.query import (
    AggregateBucket,
    AggregateSeries,
    AnalyticsTimeWindow,
    CRMAnalyticsResult,
    CRMFilter,
    CRMMetric,
    CRMQueryResult,
    CRMQuerySpec,
    CRMSort,
    EntityRef,
    GroundedFact,
    ProvenanceMetadata,
    QueryError,
    QueryWarning,
    VerifyRoute,
)

def test_query_contract_rejects_unknown_fields_and_invalid_limits() -> None:
    with pytest.raises(ValidationError):
        CRMQuerySpec.model_validate(
            {
                "resource": "customer",
                "projection": ["public_id"],
                "page_size": 101,
                "raw_sql": "select * from customers",
            }
        )


def test_query_contract_defaults_to_the_full_per_tool_row_budget() -> None:
    query = CRMQuerySpec(
        resource="customer",
        projection=["public_id", "account_name"],
    )

    assert query.page_size == 50


def test_query_result_keeps_deterministic_rows_facts_warnings_and_errors_typed() -> None:
    entity_ref = EntityRef(
        ref_id="eref_01J1",
        resource="customer",
        public_id="cus_01J1",
        display_name="示例科技有限公司",
        result_set_id="rs_01JEXAMPLE",
    )
    result = CRMQueryResult(
        query_id="qry_01JEXAMPLE",
        result_set_id="rs_01JEXAMPLE",
        resource="customer",
        status="PARTIAL",
        rows=[{"public_id": "cus_01J1", "account_name": "示例科技有限公司", "city": "上海"}],
        entity_refs=[entity_ref],
        total=18,
        next_cursor="cursor_2",
        applied_filters=[CRMFilter(field="city", operator="eq", value="上海")],
        applied_sorts=[CRMSort(field="last_modified_time", direction="desc")],
        facts=[
            GroundedFact(
                fact_id="fact_total",
                label="客户总数",
                value=18,
                source="CRM_API",
            )
        ],
        warnings=[
            QueryWarning(
                code="RESULT_TRUNCATED",
                message="当前仅返回前 10 条结果。",
                resource="customer",
            )
        ],
    )
    error = QueryError(
        code="QUERY_INVALID",
        message="字段不支持筛选。",
        retryable=False,
        field="unknown_field",
    )
    metric = CRMMetric(key="customer_count", operator="count")

    assert result.rows[0]["city"] == "上海"
    assert result.warnings[0].code == "RESULT_TRUNCATED"
    assert error.code == "QUERY_INVALID"
    assert metric.field is None
    assert UUID("6fa2e0e8-86d4-4d6c-a1b0-6490b2bf12be").version == 4


def test_non_count_metric_requires_a_field() -> None:
    with pytest.raises(ValidationError):
        CRMMetric(key="total_amount", operator="sum")


def test_query_contracts_do_not_coerce_transport_scalars() -> None:
    with pytest.raises(ValidationError):
        CRMQuerySpec.model_validate(
            {
                "resource": "customer",
                "projection": ["public_id"],
                "page_size": "20",
            }
        )



def test_detail_query_wire_payload_omits_unused_analytics_extensions() -> None:
    query = CRMQuerySpec(resource="customer", projection=["public_id"])

    payload = query.model_dump(mode="json")

    assert not {"time_grain", "time_field", "compare_period", "top_n", "chart_hint"} & payload.keys()


@pytest.mark.parametrize("top_n", [0, 51])
def test_analytics_top_n_is_bounded(top_n: int) -> None:
    with pytest.raises(ValidationError):
        CRMQuerySpec(resource="opportunity", projection=["status"], top_n=top_n)


def test_aggregate_bucket_never_invents_a_display_for_a_missing_value() -> None:
    assert AggregateBucket(key="none", label="无数据", value=None, display=None).display is None
    with pytest.raises(ValidationError):
        AggregateBucket(key="none", label="无数据", value=None, display="-")
    with pytest.raises(ValidationError):
        AggregateBucket(key="won", label="赢单", value=Decimal(1), display=None)


@pytest.mark.parametrize(
    ("grain", "end", "valid"),
    [
        ("month", date(2027, 12, 31), True),
        ("month", date(2028, 1, 2), False),
        ("day", date(2027, 1, 1), True),
        ("day", date(2027, 1, 3), False),
    ],
)
def test_analytics_time_window_span_depends_on_grain(grain: str, end: date, valid: bool) -> None:
    def build() -> AnalyticsTimeWindow:
        return AnalyticsTimeWindow(start=date(2026, 1, 1), end=end, grain=grain, label="统计期间")  # type: ignore[arg-type]

    if valid:
        assert build().end == end
    else:
        with pytest.raises(ValidationError):
            build()


def _provenance(*, clipped: bool, reason: str | None) -> ProvenanceMetadata:
    return ProvenanceMetadata(
        metric_definition="有效合同金额合计",
        time_window=AnalyticsTimeWindow(start=date(2026, 1, 1), end=date(2026, 6, 30), grain="month", label="上半年"),
        scope_label="我负责的合同",
        scope_clipped=clipped,
        scope_clip_reason=reason,
        verify_route=VerifyRoute(name="Contracts", query={"status": "active"}),
    )


def test_provenance_requires_a_clip_reason_exactly_when_scope_was_clipped() -> None:
    assert _provenance(clipped=True, reason="仅统计你有权查看的客户").scope_clip_reason
    assert _provenance(clipped=False, reason=None).scope_clip_reason is None
    for clipped, reason in ((True, None), (False, "多余说明")):
        with pytest.raises(ValidationError):
            _provenance(clipped=clipped, reason=reason)


def _series(key: str, bucket_keys: list[str], **kwargs: object) -> AggregateSeries:
    return AggregateSeries(
        key=key,
        label=key,
        metric_key="contract_total_amount",
        value_format="money",
        buckets=[AggregateBucket(key=item, label=item, value=Decimal(1), display="¥1.00") for item in bucket_keys],
        **kwargs,  # type: ignore[arg-type]
    )


def test_analytics_result_series_share_one_ordered_bucket_axis() -> None:
    query = CRMQuerySpec(resource="contract", projection=["contract_total_amount"])
    comparison = {"role": "comparison", "comparison_kind": "previous_period"}

    def build(other: list[str]) -> CRMAnalyticsResult:
        return CRMAnalyticsResult(
            query_id="qry_1",
            resource="contract",
            status="SUCCESS",
            executed_query=query,
            series=[_series("current", ["a", "b"], role="primary"), _series("previous", other, **comparison)],
            provenance=_provenance(clipped=False, reason=None),
        )

    assert len(build(["a", "b"]).series) == 2
    with pytest.raises(ValidationError):
        build(["b", "a"])


def test_comparison_series_must_name_its_comparison_kind() -> None:
    with pytest.raises(ValidationError):
        _series("previous", ["a"], role="comparison")
    with pytest.raises(ValidationError):
        _series("current", ["a"], role="primary", comparison_kind="segment")
