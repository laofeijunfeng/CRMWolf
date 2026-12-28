# ruff: noqa: RUF001 -- Chinese UI copy and prompts are under test.
"""Comprehensive backend unit & API tests for CRM-315 dual-channel dashboard & assistant bridge."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.api import dashboards as dashboards_api
from app.core.database import get_db
from app.core.deps import get_current_active_user, get_current_user_team
from app.models import (
    DashboardDailySnapshot,
    DashboardSnapshotRun,
    DashboardStatusTransition,
)
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct, CustomerStatus
from app.models.customer_activity import CustomerActivity
from app.models.dashboard import (
    ChartTemplate,
    Dashboard,
    DashboardShare,
    DashboardUserPin,
    DashboardWidget,
)
from app.models.deal_journey import CustomerDealJourney, CustomerDealJourneyEvent
from app.models.invoice import InvoiceApplication
from app.models.lead import Lead, LeadProduct
from app.models.operation_log import OperationLog
from app.models.opportunity import Opportunity, OpportunityStage, OpportunityStatus
from app.models.payment import PaymentPlan, PaymentRecord
from app.models.permission import Permission
from app.models.procurement import (
    OpportunityStageSnapshot,
    ProcurementMethod,
    ProcurementStageTemplate,
)
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.team import Team, UserTeam
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.permissions.catalog import CATALOG_CODES, SALES, TEAM_OWNER
from app.schemas.dashboard import (
    DashboardFilterCondition,
    DashboardFilterGroup,
    DashboardGlobalFilters,
    DashboardQueryResponse,
    DashboardSeries,
    DashboardSeriesPoint,
    DashboardWidgetConfig,
)
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    CRMAnalyticsResult,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
    ProvenanceMetadata,
    VerifyRoute,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.schemas import AgentUIEnvelope, AgentUIMetadata, ChartBlock
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.contracts import (
    LoopNominationFlat,
    LoopNominationRoot,
    QueryChartCall,
)
from app.services.assistant.loop.tools import LoopToolError, LoopToolExecutor
from app.services.assistant.model_transport import AssistantLLMError
from app.services.dashboard import ai_generator as ai_generator_module
from app.services.dashboard.ai_generator import (
    AIChartDraftOutput,
    generate_dashboard_chart_from_prompt,
    normalize_and_validate_widget_config,
)
from app.services.dashboard.bi_bridge import (
    bi_result_to_dashboard_save,
    dashboard_query_to_chart_block,
)
from app.services.dashboard.query_engine import dashboard_query_engine


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type: object, _compiler: object, **_kwargs: object) -> str:
    return "INTEGER"


class _BridgeEnv:
    def __init__(self, db: Session, app: FastAPI) -> None:
        self.db = db
        self.app = app
        self.client = TestClient(app)
        self.user_id = 1
        self.team_id = 10

    def as_user(self, user_id: int, team_id: int = 10) -> _BridgeEnv:
        self.user_id = user_id
        self.team_id = team_id
        return self


class _FakeTransport:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def ainvoke_structured(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        assert self.responses, "FakeTransport ran out of scripted responses"
        nxt = self.responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


@pytest.fixture()
def bridge_env() -> _BridgeEnv:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    for table in (
        User.__table__,
        Team.__table__,
        UserTeam.__table__,
        Permission.__table__,
        Role.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Product.__table__,
        Customer.__table__,
        CustomerMember.__table__,
        CustomerProduct.__table__,
        Contact.__table__,
        Lead.__table__,
        LeadProduct.__table__,
        OpportunityStage.__table__,
        ProcurementMethod.__table__,
        ProcurementStageTemplate.__table__,
        Opportunity.__table__,
        OpportunityStageSnapshot.__table__,
        CustomerDealJourney.__table__,
        CustomerDealJourneyEvent.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceApplication.__table__,
        CustomerActivity.__table__,
        OperationLog.__table__,
        Dashboard.__table__,
        DashboardWidget.__table__,
        DashboardShare.__table__,
        DashboardUserPin.__table__,
        ChartTemplate.__table__,
        DashboardDailySnapshot.__table__,
        DashboardSnapshotRun.__table__,
        DashboardStatusTransition.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))

    session_cls = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_cls()

    # Users & 2 teams
    db.add_all(
        [
            User(id=1, email="owner@t1.test", name="林知微", status=UserStatus.ACTIVE),
            User(id=2, email="sales_a@t1.test", name="林晓峰", status=UserStatus.ACTIVE),
            User(id=4, email="other@t2.test", name="外团队负责人", status=UserStatus.ACTIVE),
        ]
    )
    db.flush()
    db.add_all(
        [
            Team(id=10, name="华东企业级销售部", code="EAST", owner_id=1),
            Team(id=20, name="华南销售部", code="SOUTH", owner_id=4),
        ]
    )
    db.flush()
    db.add_all(
        [
            UserTeam(user_id=1, team_id=10, current_team=True),
            UserTeam(user_id=2, team_id=10, current_team=True),
            UserTeam(user_id=4, team_id=20, current_team=True),
        ]
    )

    perm_by_code: dict[str, Permission] = {}
    for idx, code in enumerate(sorted(CATALOG_CODES), start=1):
        parts = code.split(":")
        p = Permission(
            id=idx,
            name=code,
            code=code,
            resource=parts[0],
            action=parts[1] if len(parts) > 1 else "view",
            scope=parts[2] if len(parts) > 2 else None,
        )
        perm_by_code[code] = p
        db.add(p)
    db.flush()

    r_owner = Role(id=1, team_id=10, name="团队负责人", template_key=TEAM_OWNER)
    # Sales role intentionally has customer/opportunity/contract :own view, NO invoice view
    r_sales = Role(id=2, team_id=10, name="销售", template_key=SALES)
    r_other = Role(id=3, team_id=20, name="团队负责人", template_key=TEAM_OWNER)
    db.add_all([r_owner, r_sales, r_other])
    db.flush()

    for code, perm in perm_by_code.items():
        db.add(RolePermission(role_id=r_owner.id, permission_id=perm.id))
        db.add(RolePermission(role_id=r_other.id, permission_id=perm.id))
        if code in (
            "customer:view:own",
            "opportunity:view:own",
            "contract:view:own",
            "customer_activity:view:own",
        ):
            db.add(RolePermission(role_id=r_sales.id, permission_id=perm.id))
    db.add_all(
        [
            UserRole(user_id=1, role_id=r_owner.id, team_id=10),
            UserRole(user_id=2, role_id=r_sales.id, team_id=10),
            UserRole(user_id=4, role_id=r_other.id, team_id=20),
        ]
    )

    # Products (Team 10 + Team 20)
    db.add_all(
        [
            Product(id=101, public_id="prd_ent", team_id=10, code="ENT", name="企业版", is_active=True, created_by="1"),
            Product(
                id=102, public_id="prd_cloud", team_id=10, code="CLOUD", name="智算云", is_active=True, created_by="1"
            ),
            Product(
                id=103, public_id="prd_gov", team_id=10, code="GOV", name="数据治理", is_active=True, created_by="1"
            ),
            Product(
                id=199,
                public_id="prd_t2_secret",
                team_id=20,
                code="SECRET",
                name="绝密外团队产品",
                is_active=True,
                created_by="4",
            ),
        ]
    )

    # Customers
    c1 = Customer(
        id=201,
        public_id="cus_hy",
        team_id=10,
        account_name="华宇智算科技有限公司",
        industry="智算",
        city="上海",
        owner_id="2",
        creator_id="1",
        status=CustomerStatus.FOLLOWING.value,
    )
    c2 = Customer(
        id=202,
        public_id="cus_dc",
        team_id=10,
        account_name="鼎策精密制造有限公司",
        industry="制造",
        city="苏州",
        owner_id="1",
        creator_id="1",
        status=CustomerStatus.FOLLOWING.value,
    )
    c_other = Customer(
        id=299,
        public_id="cus_t2",
        team_id=20,
        account_name="外团队客户",
        industry="制造",
        city="深圳",
        owner_id="4",
        creator_id="4",
        status=CustomerStatus.FOLLOWING.value,
    )
    db.add_all([c1, c2, c_other])
    db.flush()

    # Customer-product links & procurement templates
    db.add_all(
        [
            CustomerProduct(team_id=10, customer_id=201, product_id=101),
            CustomerProduct(team_id=10, customer_id=202, product_id=102),
        ]
    )

    m1 = ProcurementMethod(
        id=301, team_id=10, code="PUBLIC_BID", name="公开招标", is_active=1, sort_order=1, created_by="1"
    )
    db.add(m1)
    db.flush()
    db.add_all(
        [
            ProcurementStageTemplate(
                id=401,
                team_id=10,
                procurement_method_id=301,
                template_code="S1",
                stage_name="初期交流",
                win_probability=20,
                sort_order=1,
                is_default_start=1,
                created_by="1",
            ),
            ProcurementStageTemplate(
                id=402,
                team_id=10,
                procurement_method_id=301,
                template_code="S2",
                stage_name="持续推进",
                win_probability=50,
                sort_order=2,
                is_default_start=0,
                created_by="1",
            ),
            ProcurementStageTemplate(
                id=403,
                team_id=10,
                procurement_method_id=301,
                template_code="S3",
                stage_name="即将签约",
                win_probability=80,
                sort_order=3,
                is_default_start=0,
                created_by="1",
            ),
        ]
    )

    # Opportunities (must precede Contract for FK + product split)
    opp1 = Opportunity(
        id=601,
        public_id="opp_1",
        team_id=10,
        opportunity_number="OPP-2026-601",
        opportunity_name="华宇企业版年度商机",
        customer_id=201,
        product_id=101,
        total_amount=Decimal("2500000"),
        user_count=100,
        unit_price=Decimal("25000"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        status=OpportunityStatus.FOLLOWING.value,
        win_probability=80,
        current_win_probability=80,
        current_stage_name="即将签约",
        procurement_method_id=301,
        owner_id="2",
        creator_id="1",
    )
    opp2 = Opportunity(
        id=602,
        public_id="opp_2",
        team_id=10,
        opportunity_number="OPP-2026-602",
        opportunity_name="鼎策智算云商机",
        customer_id=202,
        product_id=102,
        total_amount=Decimal("1800000"),
        user_count=60,
        unit_price=Decimal("30000"),
        license_type="SUBSCRIPTION",
        purchase_type="NEW",
        expected_closing_date=date(2026, 12, 31),
        status=OpportunityStatus.WON.value,
        win_probability=100,
        current_win_probability=100,
        current_stage_name="即将签约",
        procurement_method_id=301,
        owner_id="1",
        creator_id="1",
    )
    opp_t2 = Opportunity(
        id=699,
        public_id="opp_t2",
        team_id=20,
        opportunity_number="OPP-T2-699",
        opportunity_name="外团队商机",
        customer_id=299,
        product_id=199,
        total_amount=Decimal("99000000"),
        user_count=500,
        unit_price=Decimal("198000"),
        license_type="SUBSCRIPTION",
        expected_closing_date=date(2026, 12, 31),
        purchase_type="NEW",
        status=OpportunityStatus.WON.value,
        win_probability=100,
        current_win_probability=100,
        current_stage_name="即将签约",
        owner_id="4",
        creator_id="4",
    )
    db.add_all([opp1, opp2, opp_t2])
    db.flush()

    # Contracts in 2026 H2
    db.add_all(
        [
            Contract(
                id=501,
                team_id=10,
                contract_number="HT-2026-001",
                contract_name="华宇企业版年度合同",
                customer_id=201,
                opportunity_id=601,
                total_amount=Decimal("2500000"),
                user_count=100,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("25000"),
                signing_date=date(2026, 7, 15),
                status=ContractStatus.SIGNED,
                owner_id="2",
                creator_id="1",
            ),
            Contract(
                id=502,
                team_id=10,
                contract_number="HT-2026-002",
                contract_name="鼎策智算云合同",
                customer_id=202,
                opportunity_id=602,
                total_amount=Decimal("1800000"),
                user_count=60,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("30000"),
                signing_date=date(2026, 8, 20),
                status=ContractStatus.EFFECTIVE,
                owner_id="1",
                creator_id="1",
            ),
            Contract(
                id=503,
                team_id=10,
                contract_number="HT-2026-003",
                contract_name="草稿合同",
                customer_id=201,
                opportunity_id=601,
                total_amount=Decimal("9000000"),
                user_count=300,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("30000"),
                signing_date=date(2026, 8, 25),
                status=ContractStatus.DRAFT,
                owner_id="2",
                creator_id="1",
            ),
            Contract(
                id=599,
                team_id=20,
                contract_number="HT-T2-001",
                contract_name="外团队大单",
                customer_id=299,
                opportunity_id=699,
                total_amount=Decimal("99000000"),
                user_count=500,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("198000"),
                signing_date=date(2026, 7, 20),
                status=ContractStatus.SIGNED,
                owner_id="4",
                creator_id="4",
            ),
        ]
    )
    db.add_all(
        [
            OpportunityStageSnapshot(
                team_id=10,
                opportunity_id=601,
                procurement_stage_template_id=401,
                stage_name="初期交流",
                win_probability=20,
                template_sort_order=1,
                template_code="S1",
                snapshot_version=1,
                entered_at=datetime(2026, 11, 1, 9, 0),
                exited_at=datetime(2026, 11, 6, 9, 0),
            ),
            OpportunityStageSnapshot(
                team_id=10,
                opportunity_id=601,
                procurement_stage_template_id=403,
                stage_name="即将签约",
                win_probability=80,
                template_sort_order=3,
                template_code="S3",
                snapshot_version=1,
                entered_at=datetime(2026, 11, 6, 9, 0),
                exited_at=None,
            ),
        ]
    )
    db.add(
        DashboardDailySnapshot(
            team_id=10,
            snapshot_date=date(2026, 12, 27),
            object_key="opportunity",
            record_id=601,
            record_public_id="opp_1",
            record_name="华宇企业版年度商机",
            customer_id=201,
            owner_id="2",
            product_id=101,
            status_key="0",
            status_label="跟进中",
            stage_key="closing_soon",
            stage_label="即将签约",
            primary_amount=Decimal("2500000"),
        )
    )
    db.commit()

    app = FastAPI()
    app.include_router(dashboards_api.router)
    env = _BridgeEnv(db=db, app=app)

    def _override_db():
        yield env.db

    def _override_user():
        return SimpleNamespace(id=env.user_id, name="Test User")

    def _override_team():
        return env.team_id

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_current_active_user] = _override_user
    app.dependency_overrides[get_current_user_team] = _override_team

    try:
        yield env
    finally:
        db.close()


# ------------------------------------------------------------------ Channel 1: AI Generate


@pytest.mark.asyncio
async def test_ai_generate_stacked_contract_chart_matches_engine_and_resolves_products(
    bridge_env: _BridgeEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai_generator_module, "team_model_credentials", lambda _db, _tid: ("https://fake", "k", "m"))
    monkeypatch.setattr(ai_generator_module, "team_output_mode", lambda _db, _tid: "json_object")
    monkeypatch.setattr(ai_generator_module, "team_disable_thinking", lambda _db, _tid: True)

    draft = AIChartDraftOutput(
        status="ok",
        title="月度签约金额（2026 下半年）",
        config=DashboardWidgetConfig(
            object_key="contract",
            analysis_mode="current_distribution",
            metric_op="sum",
            metric_field="total_amount",
            primary_dimension="signing_date",
            time_grain="month",
            secondary_dimension="product_id",
            chart_type="bar",
            stacked=True,
            target_value=4000000,
            target_label="目标",
            filters=DashboardFilterGroup(
                logic="and",
                conditions=[
                    DashboardFilterCondition(field="status", operator="in", value=["已签署", "已生效"]),
                    DashboardFilterCondition(
                        field="signing_date", operator="between", value=["2026-07-01", "2026-12-31"]
                    ),
                    DashboardFilterCondition(field="product_id", operator="in", value=["企业版", "智算云"]),
                ],
            ),
        ),
    )
    fake = _FakeTransport([draft])

    res = await generate_dashboard_chart_from_prompt(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        prompt="按月统计今年下半年企业版和智算云的已签署合同额，按产品堆叠，加一条 400 万目标线",
        transport=fake,  # type: ignore[arg-type]
    )

    assert res.status == "ok"
    assert res.title == "月度签约金额（2026 下半年）"
    assert res.config is not None
    assert res.config.stacked is True
    assert res.config.target_value == 4000000
    # Product names normalized to team public_ids; status Chinese labels normalized to enum codes
    cond_by_field = {c.field: c for c in res.config.filters.conditions}
    assert set(cond_by_field["product_id"].value) == {"prd_ent", "prd_cloud"}  # type: ignore[arg-type]
    assert set(cond_by_field["status"].value) == {"SIGNED", "EFFECTIVE"}  # type: ignore[arg-type]
    assert res.preview is not None
    assert res.preview.status == "ok"
    # Verify exact numerical parity with DashboardQueryEngine (and zero leak from Team 20 or DRAFT contract)
    direct = dashboard_query_engine.execute_query(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        config=res.config,
        global_filters=DashboardGlobalFilters(),
    )
    assert res.preview.total_records == direct.total_records == 2
    assert res.preview.series == direct.series
    # Verify Team 20's secret product never appeared in the LLM prompt payload
    assert fake.calls
    assert "绝密外团队产品" not in fake.calls[0]["user_prompt"]
    assert fake.calls[0]["disable_thinking"] is True
    assert fake.calls[0]["output_mode"] == "json_object"


@pytest.mark.asyncio
async def test_ai_generate_deterministic_ambiguity_precheck_skips_llm(
    bridge_env: _BridgeEnv,
) -> None:
    fake = _FakeTransport([])  # Would fail assertion if LLM were called!
    for prompt in ("看看今年业绩", "按客户看今年业绩"):
        res = await generate_dashboard_chart_from_prompt(
            bridge_env.db,
            team_id=10,
            user_id=1,
            permission_codes=frozenset(CATALOG_CODES),
            prompt=prompt,
            transport=fake,  # type: ignore[arg-type]
        )
        assert res.status == "ambiguous"
        assert res.config is None
        assert res.reason is not None and "业绩" in res.reason
        assert len(res.suggestions) >= 2

    res_health = await generate_dashboard_chart_from_prompt(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        prompt="看客户健康度",
        transport=fake,  # type: ignore[arg-type]
    )
    assert res_health.status == "unsupported"
    assert res_health.config is None
    assert res_health.reason is not None and "健康度" in res_health.reason
    assert fake.calls == []
@pytest.mark.asyncio
async def test_ai_generate_rbac_denial_and_transport_error_handling(
    bridge_env: _BridgeEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ai_generator_module, "team_model_credentials", lambda _db, _tid: ("https://fake", "k", "m"))
    monkeypatch.setattr(ai_generator_module, "team_output_mode", lambda _db, _tid: "json_schema")
    monkeypatch.setattr(ai_generator_module, "team_disable_thinking", lambda _db, _tid: False)

    # Even if LLM hallucinates an invoice config for a sales user without invoice:view, server RBAC blocks it
    hallucinated_invoice = AIChartDraftOutput(
        status="ok",
        title="月度开票金额",
        config=DashboardWidgetConfig(
            object_key="invoice",
            metric_op="count",
            primary_dimension="status",
            chart_type="bar",
        ),
    )
    res_denied = await generate_dashboard_chart_from_prompt(
        bridge_env.db,
        team_id=10,
        user_id=2,
        permission_codes=frozenset({"customer:view:own", "contract:view:own"}),
        prompt="按月看发票金额",
        transport=_FakeTransport([hallucinated_invoice]),  # type: ignore[arg-type]
    )
    assert res_denied.status == "permission_denied"
    assert res_denied.config is None

    # Transport timeout yields structured HTTP-200 status="error" (AD-3)
    timeout_err = AssistantLLMError("timeout", code=AssistantFailureCode.UPSTREAM_TIMEOUT)
    res_err = await generate_dashboard_chart_from_prompt(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        prompt="按月统计今年合同额",
        transport=_FakeTransport([timeout_err]),  # type: ignore[arg-type]
    )
    assert res_err.status == "error"
    assert res_err.reason is not None and "超时" in res_err.reason


def test_normalize_disambiguates_multiple_matching_products_and_resolves_customer_public_id(
    bridge_env: _BridgeEnv,
) -> None:
    # Add a second active product sharing prefix "智算"
    bridge_env.db.add(
        Product(
            id=104,
            public_id="prd_cloud_pro",
            team_id=10,
            code="CLOUDPRO",
            name="智算专业版",
            is_active=True,
            created_by="1",
        )
    )
    bridge_env.db.commit()

    amb = normalize_and_validate_widget_config(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        config=DashboardWidgetConfig(
            object_key="contract",
            metric_op="sum",
            metric_field="total_amount",
            primary_dimension="signing_date",
            time_grain="month",
            chart_type="bar",
            filters=DashboardFilterGroup(
                logic="and",
                conditions=[DashboardFilterCondition(field="product_id", operator="eq", value="智算")],
            ),
        ),
    )
    assert amb.ok is False
    assert amb.status == "ambiguous"
    assert len(amb.suggestions) >= 2

    # Tenant-scoped customer_id public_id resolution inside DashboardQueryEngine
    own_cus_res = dashboard_query_engine.execute_query(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        config=DashboardWidgetConfig(
            object_key="contract",
            metric_op="sum",
            metric_field="total_amount",
            primary_dimension="status",
            chart_type="bar",
            filters=DashboardFilterGroup(
                logic="and",
                conditions=[DashboardFilterCondition(field="customer_id", operator="eq", value="cus_hy")],
            ),
        ),
        global_filters=DashboardGlobalFilters(),
    )
    assert own_cus_res.status == "ok"
    assert own_cus_res.total_records == 2  # ctr_1 + ctr_draft belong to cus_hy in team 10

    # Cross-tenant customer public_id must NEVER resolve to Team 20's customer
    cross_cus_res = dashboard_query_engine.execute_query(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        config=DashboardWidgetConfig(
            object_key="contract",
            metric_op="sum",
            metric_field="total_amount",
            primary_dimension="status",
            chart_type="bar",
            filters=DashboardFilterGroup(
                logic="and",
                conditions=[DashboardFilterCondition(field="customer_id", operator="eq", value="cus_t2")],
            ),
        ),
        global_filters=DashboardGlobalFilters(),
    )
    assert cross_cus_res.total_records == 0


def test_ai_generate_http_route_works_and_does_not_shadow_public_id(
    bridge_env: _BridgeEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resp = bridge_env.client.post("/v1/dashboards/ai-generate", json={"prompt": "看今年业绩"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ambiguous"
    assert body["config"] is None
    assert len(body["suggestions"]) >= 2


# ------------------------------------------------------------------ Channel 2: Loop query_chart + bi_bridge + Save


@pytest.mark.asyncio
async def test_assistant_loop_query_chart_produces_saveable_stacked_chart_and_passes_number_grounding(
    bridge_env: _BridgeEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_module, "team_model_credentials", lambda _db, _tid: ("https://fake", "k", "m"))
    monkeypatch.setattr(runner_module, "team_output_mode", lambda _db, _tid: "json_schema")
    monkeypatch.setattr(runner_module, "team_disable_thinking", lambda _db, _tid: False)

    chart_cfg = DashboardWidgetConfig(
        object_key="contract",
        analysis_mode="current_distribution",
        metric_op="sum",
        metric_field="total_amount",
        primary_dimension="signing_date",
        time_grain="month",
        secondary_dimension="product_id",
        chart_type="bar",
        stacked=True,
        target_value=4000000,
        target_label="目标",
        filters=DashboardFilterGroup(
            logic="and",
            conditions=[
                DashboardFilterCondition(field="status", operator="in", value=["SIGNED", "EFFECTIVE"]),
                DashboardFilterCondition(field="signing_date", operator="between", value=["2026-07-01", "2026-12-31"]),
            ],
        ),
    )
    step1 = LoopNominationFlat(
        action="call_tools",
        calls=[QueryChartCall(tool="query_chart", title="月度签约金额（2026 下半年）", config=chart_cfg)],
    )
    step2 = LoopNominationFlat(
        action="answer",
        text="2026 年下半年共统计已签署/已生效合同 2 份，合计金额 ¥430 万，已超过 ¥400 万目标线。",
    )
    transport = _FakeTransport([LoopNominationRoot(step1), LoopNominationRoot(step2)])
    runner = runner_module.QueryLoopRunner(transport=transport)  # type: ignore[arg-type]

    result = await runner.run(
        db=bridge_env.db,
        team_id=10,
        user_id=1,
        conversation_id=1,
        question="按月统计今年下半年各产品的已签署合同额，按产品堆叠，加一条 400 万目标线",
        permission_codes=frozenset(CATALOG_CODES),
        authorization=None,
        entry_public_id="ent_chart_1",
        enable_draft_tools=False,
    )

    assert result.kind == "answer"
    assert "430" in result.text and "400" in result.text  # Passed number grounding (no fallback text!)
    chart_blocks = [b for b in result.blocks if isinstance(b, ChartBlock)]
    assert len(chart_blocks) == 1
    cb = chart_blocks[0]
    assert cb.chart_type == "bar"
    assert cb.stacked is True
    assert cb.target_value == 4000000
    assert cb.target_display is not None
    assert cb.series[0].role == "primary"
    assert len(cb.series) == 2
    assert cb.series[1].role == "comparison"
    assert cb.series[1].comparison_kind == "segment"
    assert cb.dashboard_save is not None
    assert cb.dashboard_save.saveable is True
    assert cb.dashboard_save.config is not None
    # Multi-turn refinement frame recorded
    assert result.query_frame is not None
    assert result.query_frame["kind"] == "query_chart"

    # Full envelope round-trip serialization (simulates persisted history replay -> zero DB side effects)
    envelope = AgentUIEnvelope(
        schema_version="crm.agent.ui.v1",
        message_id=100,
        turn_id="turn_1",
        role="assistant",
        state="final",
        blocks=result.blocks,
        metadata=AgentUIMetadata(route="QUERY"),
    )
    dumped = envelope.model_dump_json()
    replayed = TypeAdapter(AgentUIEnvelope).validate_json(dumped)
    assert any(isinstance(b, ChartBlock) and b.dashboard_save is not None for b in replayed.blocks)
    assert bridge_env.db.query(DashboardWidget).count() == 0  # Replay never writes widgets


def test_query_chart_tool_enforces_rbac_for_sales_without_invoice_permission(
    bridge_env: _BridgeEnv,
) -> None:
    executor = LoopToolExecutor()
    ctx = AgentToolContext(
        db=bridge_env.db,
        team_id=10,
        user_id="2",
        session_id=1,
        authorization="",
        permission_codes=frozenset({"customer:view:own", "contract:view:own"}),
    )
    call = QueryChartCall(
        tool="query_chart",
        title="发票金额",
        config=DashboardWidgetConfig(
            object_key="invoice",
            metric_op="count",
            primary_dimension="status",
            chart_type="bar",
        ),
    )
    with pytest.raises(LoopToolError) as exc_info:
        executor._query_chart(call, ctx)
    assert exc_info.value.code == "PERMISSION_DENIED"


def test_save_chat_chart_to_personal_board_live_updates_and_preset_is_protected(
    bridge_env: _BridgeEnv,
) -> None:
    # Sales user (user_id=2) lists boards -> gets system presets (all view-only)
    bridge_env.as_user(2, 10)
    list_res = bridge_env.client.get("/v1/dashboards")
    assert list_res.status_code == 200
    presets = [b for b in list_res.json()["items"] if b["is_system_preset"]]
    assert presets
    assert all(b["effective_access"] == "view" for b in presets)

    # Attempt to save widget into system preset must fail with 403
    chart_cfg = DashboardWidgetConfig(
        object_key="contract",
        metric_op="sum",
        metric_field="total_amount",
        primary_dimension="signing_date",
        time_grain="month",
        chart_type="bar",
        filters=DashboardFilterGroup(
            logic="and",
            conditions=[
                DashboardFilterCondition(field="status", operator="in", value=["SIGNED", "EFFECTIVE"]),
                DashboardFilterCondition(field="signing_date", operator="between", value=["2026-07-01", "2026-12-31"]),
            ],
        ),
    )
    preset_save = bridge_env.client.post(
        f"/v1/dashboards/{presets[0]['public_id']}/widgets",
        json={
            "title": "月度签约额",
            "widget_kind": "chart",
            "chart_type": "bar",
            "config": chart_cfg.model_dump(mode="json"),
        },
    )
    assert preset_save.status_code == 403

    # Sales user creates personal board -> defaults to team_access="none"
    create_board = bridge_env.client.post("/v1/dashboards", json={"name": "我的销售看板", "pin": True})
    assert create_board.status_code == 201
    board = create_board.json()
    assert board["team_access"] == "none"
    assert board["effective_access"] == "manage"

    # Save widget into personal board
    save_widget = bridge_env.client.post(
        f"/v1/dashboards/{board['public_id']}/widgets",
        json={
            "title": "我的月度签约额",
            "widget_kind": "chart",
            "chart_type": "bar",
            "config": chart_cfg.model_dump(mode="json"),
        },
    )
    assert save_widget.status_code == 201
    saved_cfg = DashboardWidgetConfig.model_validate(save_widget.json()["config"])

    # Query before adding a new signed contract -> only user 2's ctr_1 (¥2,500,000)
    before = bridge_env.client.post("/v1/dashboards/query", json={"config": saved_cfg.model_dump(mode="json")}).json()
    assert before["total_records"] == 1
    assert before["series"][0]["points"][0]["value"] == 2500000.0

    # Insert a new signed contract for user 2 -> widget immediately reflects live DB state
    bridge_env.db.add(
        Contract(
            id=509,
            team_id=10,
            contract_number="HT-2026-009",
            contract_name="华宇续约合同",
            customer_id=201,
            opportunity_id=601,
            total_amount=Decimal("1000000"),
            user_count=40,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("25000"),
            signing_date=date(2026, 7, 28),
            status=ContractStatus.SIGNED,
            owner_id="2",
            creator_id="2",
        )
    )
    bridge_env.db.commit()

    after = bridge_env.client.post("/v1/dashboards/query", json={"config": saved_cfg.model_dump(mode="json")}).json()
    assert after["total_records"] == 2
    assert after["series"][0]["points"][0]["value"] == 3500000.0


def test_bi_bridge_donut_collapse_line_fallback_and_advanced_modes(
    bridge_env: _BridgeEnv,
) -> None:
    # 1. Donut with 8 buckets collapses into 5 + "其他" with exact Decimal sum
    donut_cfg = DashboardWidgetConfig(
        object_key="customer", metric_op="count", primary_dimension="industry", chart_type="donut"
    )
    pts = [
        DashboardSeriesPoint(
            bucket_key=f"k{i}", bucket_label=f"行业{i}", value=float(100 - i * 10), display=f"{100 - i * 10}"
        )
        for i in range(8)
    ]
    donut_resp = DashboardQueryResponse(
        status="ok",
        object_key="customer",
        object_label="客户",
        chart_type="donut",
        value_format="number",
        metric_label="客户数",
        bucket_keys=[p.bucket_key for p in pts],
        bucket_labels=[p.bucket_label for p in pts],
        series=[DashboardSeries(key="count", label="客户数", points=pts)],
        total_records=520,
    )
    cb_donut = dashboard_query_to_chart_block(
        block_id="b_donut",
        title="客户行业分布",
        config=donut_cfg,
        response=donut_resp,
        today=date(2026, 12, 28),
    )
    assert cb_donut.chart_type == "donut"
    assert cb_donut.categories is not None
    assert len(cb_donut.categories) == 6
    assert cb_donut.categories[-1].label == "其他"
    # Remaining 3 buckets: 50 + 40 + 30 = 120
    assert cb_donut.series[0].values[-1].value == 120.0

    # 2. Line chart with non-temporal categories falls back to bar display while keeping save config
    non_temp_line_cfg = DashboardWidgetConfig(
        object_key="customer", metric_op="count", primary_dimension="industry", chart_type="line"
    )
    non_temp_resp = donut_resp.model_copy(
        update={
            "chart_type": "line",
            "bucket_keys": ["it", "mfg"],
            "bucket_labels": ["IT", "制造"],
            "series": [DashboardSeries(key="count", label="客户数", points=pts[:2])],
        }
    )
    cb_fallback = dashboard_query_to_chart_block(
        block_id="b_fb",
        title="行业对比",
        config=non_temp_line_cfg,
        response=non_temp_resp,
        today=date(2026, 12, 28),
    )
    assert cb_fallback.chart_type == "bar"
    assert cb_fallback.dashboard_save is not None
    assert cb_fallback.dashboard_save.saveable is True

    # 3. Stage duration -> horizontal_bar with bucket_tones & header_badge
    dwell_cfg = DashboardWidgetConfig(
        object_key="opportunity",
        analysis_mode="stage_duration",
        chart_type="horizontal_bar",
        stage_field="board_stage",
        dwell_agg="avg",
    )
    dwell_resp = dashboard_query_engine.execute_query(
        bridge_env.db,
        team_id=10,
        user_id=1,
        permission_codes=frozenset(CATALOG_CODES),
        config=dwell_cfg,
        global_filters=DashboardGlobalFilters(),
        today=date(2026, 12, 28),
    )
    cb_dwell = dashboard_query_to_chart_block(
        block_id="b_dwell",
        title="商机阶段停留卡点",
        config=dwell_cfg,
        response=dwell_resp,
        today=date(2026, 12, 28),
    )
    assert cb_dwell.chart_type == "horizontal_bar"
    assert cb_dwell.bucket_tones is not None
    assert cb_dwell.header_badge is not None
    assert cb_dwell.dashboard_save is not None and cb_dwell.dashboard_save.saveable is True

    # 4. Historical snapshot line > 100 points shifts snapshot_meta indices by -offset
    snap_cfg = DashboardWidgetConfig(
        object_key="customer",
        analysis_mode="historical_snapshot",
        metric_op="count",
        time_grain="week",
        chart_type="line",
    )
    from datetime import timedelta

    snap_pts = [
        DashboardSeriesPoint(
            bucket_key=(date(2024, 1, 1) + timedelta(weeks=i)).isoformat(),
            bucket_label=(date(2024, 1, 1) + timedelta(weeks=i)).isoformat(),
            value=float(10 + i),
            display=str(10 + i),
        )
        for i in range(105)
    ]
    snap_resp = DashboardQueryResponse(
        status="ok",
        object_key="customer",
        object_label="客户",
        chart_type="line",
        value_format="number",
        metric_label="存量客户数",
        bucket_keys=[p.bucket_key for p in snap_pts],
        bucket_labels=[p.bucket_label for p in snap_pts],
        series=[DashboardSeries(key="active", label="存量客户数", points=snap_pts)],
        total_records=105,
        snapshot_start_date="2026-01-11",
        pre_snapshot_count=10,
        current_bucket_index=104,
    )
    cb_snap = dashboard_query_to_chart_block(
        block_id="b_snap",
        title="存量客户趋势",
        config=snap_cfg,
        response=snap_resp,
        today=date(2026, 12, 28),
    )
    assert cb_snap.chart_type == "line"
    assert cb_snap.points is not None and len(cb_snap.points) == 100
    assert cb_snap.snapshot_meta is not None
    assert cb_snap.snapshot_meta.pre_snapshot_count == 5
    assert cb_snap.snapshot_meta.current_bucket_index == 99


def test_legacy_bi_result_to_dashboard_save_distinguishes_saveable_and_unsaveable() -> None:
    prov = ProvenanceMetadata(
        metric_definition="合同签约总额",
        time_window=None,
        scope_label="全团队",
        scope_clipped=False,
        verify_route=VerifyRoute(name="Contracts"),
    )
    saveable_result = CRMAnalyticsResult(
        query_id="q_bi_ok",
        resource="contract",
        status="SUCCESS",
        executed_query=CRMQuerySpec(
            resource="contract",
            projection=["signing_date"],
            metrics=[CRMMetric(key="contract_amount", operator="sum", field="total_amount")],
            time_grain="month",
            time_field="signing_date",
            scope="team",
        ),
        series=[
            AggregateSeries(
                key="contract_amount",
                label="合同签约额",
                metric_key="contract_amount",
                value_format="money",
                role="primary",
                buckets=[AggregateBucket(key="2026-07", label="2026-07", value=Decimal("100"), display="¥100")],
            )
        ],
        provenance=prov,
    )
    spec_ok = bi_result_to_dashboard_save(saveable_result, default_title="月度签约额")
    assert spec_ok.saveable is True
    assert spec_ok.config is not None
    assert spec_ok.config.object_key == "contract"
    assert spec_ok.config.chart_type == "line"

    # Cross-table dotted filter cannot be recomputed by dashboard engine -> saveable=False with reason
    cross_table_result = saveable_result.model_copy(
        update={
            "executed_query": CRMQuerySpec(
                resource="contract",
                projection=["status"],
                metrics=[CRMMetric(key="contract_amount", operator="sum", field="total_amount")],
                group_by=["status"],
                filters=[CRMFilter(field="customer.industry", operator="eq", value="智算")],
                scope="team",
            )
        }
    )
    spec_no = bi_result_to_dashboard_save(cross_table_result, default_title="跨表筛选合同")
    assert spec_no.saveable is False
    assert spec_no.config is None
    assert spec_no.disabled_reason is not None and "跨表" in spec_no.disabled_reason


def test_chart_block_closed_validation_rejects_inconsistent_extensions() -> None:
    with pytest.raises(ValidationError):
        ChartBlock.model_validate(
            {
                "id": "b_bad",
                "type": "chart",
                "chart_type": "bar",
                "title": "非法目标线",
                "series": [
                    {
                        "key": "s1",
                        "label": "金额",
                        "role": "primary",
                        "values": [{"kind": "money", "value": 10, "display": "¥10"}],
                    }
                ],
                "categories": [{"key": "a", "label": "A"}],
                "target_value": 100,
                # Missing target_display must fail closed
                "provenance": {
                    "metric_definition": "合同额",
                    "time_window": {"start": "2026-01-01", "end": "2026-01-31", "grain": "month", "label": "本月"},
                    "scope_label": "全团队",
                    "scope_clipped": False,
                    "verify_route": {"name": "Contracts", "query": {}},
                },
            }
        )
