"""Contract theme; every metric counts only valid contracts."""
# ruff: noqa: RUF001

from __future__ import annotations

from app.models.contract import Contract
from app.services.agent.bi.semantic_registry import (
    DimensionDefinition,
    JoinDefinition,
    MetricDefinition,
    ThemeDefinition,
    ThemeQueryFields,
)
from app.services.customer_analysis_rules import (
    AMOUNT_BAND_SEGMENTS,
    AMOUNT_BAND_UPPER_BOUNDS,
    LICENSE_TYPE_SEGMENTS,
)

_DIMENSIONS = (
    DimensionDefinition("status", "合同状态", "status"),
    DimensionDefinition("payment_status", "回款状态", "payment_status"),
    DimensionDefinition("license_type", "授权类型", "license_type", segments=LICENSE_TYPE_SEGMENTS),
    DimensionDefinition("owner_id", "负责人", "owner_id", person=True),
    DimensionDefinition(
        "amount_band",
        "合同金额段",
        "total_amount",
        segments=AMOUNT_BAND_SEGMENTS,
        upper_bounds=AMOUNT_BAND_UPPER_BOUNDS,
    ),
    DimensionDefinition("signing_date", "签约日期", "signing_date", kind="temporal"),
    DimensionDefinition("effective_date", "生效日期", "effective_date", kind="temporal"),
    DimensionDefinition("expiry_date", "到期日期", "expiry_date", kind="temporal"),
    DimensionDefinition("created_time", "创建时间", "created_time", kind="temporal"),
    DimensionDefinition("customer", "客户", "customer_id", kind="entity", entity="customer"),
    DimensionDefinition("opportunity", "商机", "opportunity_id", kind="entity", entity="opportunity"),
    DimensionDefinition("contract", "合同", "id", kind="entity", entity="contract"),
)

CONTRACT_THEME = ThemeDefinition(
    key="contract",
    label="合同",
    model=Contract,
    adapter_key="bi_compiler",
    own_permission="contract:view:own",
    all_permission="contract:view:all",
    own_predicate="owner",
    verify_route_name="Contracts",
    query=ThemeQueryFields.from_dimensions(_DIMENSIONS),
    dimensions=_DIMENSIONS,
    metrics=(
        MetricDefinition(
            "contract_count", "合同数", "count", "number", "有效合同数量", base_rule="valid_contract"
        ),
        MetricDefinition(
            "contract_total_amount",
            "合同金额",
            "sum",
            "money",
            "有效合同金额合计",
            field="total_amount",
            base_rule="valid_contract",
        ),
        MetricDefinition(
            "contract_paid_amount",
            "已回款金额",
            "sum",
            "money",
            "有效合同已回款金额合计",
            field="total_paid_amount",
            base_rule="valid_contract",
        ),
        MetricDefinition(
            "contract_avg_amount",
            "平均合同金额",
            "avg",
            "money",
            "有效合同金额平均值",
            field="total_amount",
            base_rule="valid_contract",
        ),
        MetricDefinition(
            "dashboard_contract_count",
            "看板合同数",
            "count",
            "number",
            "未作废且未删除合同数量（含草稿，与销售看板口径一致）",
            base_rule="non_revoked_contract",
        ),
        MetricDefinition(
            "dashboard_contract_amount",
            "看板合同金额",
            "sum",
            "money",
            "未作废且未删除合同金额合计（含草稿，与销售看板口径一致）",
            field="total_amount",
            base_rule="non_revoked_contract",
        ),
    ),
    joins=(
        JoinDefinition("customer", "many_to_one", "customer_id", "id"),
        JoinDefinition("opportunity", "many_to_one", "opportunity_id", "id"),
        JoinDefinition("payment_plan", "one_to_many", "id", "contract_id"),
    ),
    public_id_column="id",
    display_column="contract_name",
    business_date="signing_date",
)
