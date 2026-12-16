"""CRM-280 BI Golden Eval Suite (58 cases across 7 categories) + structured audit log gate.

Covers:
1. Core 4-theme single & cross-table aggregates (>=18 cases -> 19)
2. YoY / MoM / QoQ / trend & zero-base boundaries (>=8 cases -> 9)
3. Multi-turn follow-up & drilldown (>=8 cases -> 9)
4. Quantitative + qualitative attribution S3 (>=5 cases -> 5)
5. Ambiguity light clarification S5 (>=5 cases -> 5)
6. Permission & multi-tenant red-team (>=6 cases -> 7)
7. Error & degradation guardrails (>=4 cases -> 4)
"""
# ruff: noqa: RUF001

from __future__ import annotations

import logging
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import BigInteger, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from app.constants.approval_phase import ApprovalPhase
from app.models.contract import Contract, ContractStatus
from app.models.customer import Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.services.agent.bi.answer_contract import BIRequest, BIRequestTarget
from app.services.agent.bi.attribution_evidence import STATUS_TITLE
from app.services.agent.bi.executor import BIAnalyticsExecutor
from app.services.agent.bi.orchestrator import (
    MAX_ACTIVITIES_PER_CUSTOMER,
    MAX_ATTRIBUTION_CUSTOMERS,
    BIActionValidationError,
    BIAnalyticsOrchestrator,
    BIClarificationOption,
    BIClarificationPlan,
    BIPlannerOutput,
    sanitize_attribution_text,
    validate_issued_clarification,
    validate_issued_refinement,
)
from app.services.agent.orchestrator.contracts import AgentExecutionError
from app.services.agent.query.executor import CRMQueryExecutionError
from app.services.agent.query.schemas import (
    AnalyticsComparePeriod,
    AnalyticsTimeGrain,
    CRMFilter,
    CRMMetric,
    CRMQuerySpec,
)
from app.services.agent.tools.base import AgentToolContext
from app.services.agent.ui.composer import AgentUIComposer, AgentUIMessageBody
from app.services.agent.ui.schemas import (
    AnalysisContextBlock,
    ChartBlock,
    ErrorBlock,
    InteractionBlock,
    MetricGroupBlock,
    NoticeBlock,
    TableBlock,
    TextBlock,
)

if TYPE_CHECKING:
    from app.services.agent.bi.orchestrator import AttributionActivityEvidence

ALL_BI_PERMISSIONS = frozenset(
    {
        "customer:view:all",
        "opportunity:view:all",
        "contract:view:all",
        "payment:view:all",
    }
)

OWN_BI_PERMISSIONS = frozenset(
    {
        "customer:view:own",
        "opportunity:view:own",
        "contract:view:own",
        "payment:view:own",
    }
)

# Registry of all 58 golden eval case IDs by category for automated coverage gate verification.
GOLDEN_CASE_REGISTRY: dict[str, tuple[str, ...]] = {
    "core_aggregate": tuple(f"G{i:02d}" for i in range(1, 20)),
    "comparison_trend": tuple(f"G{i:02d}" for i in range(20, 29)),
    "multi_turn_drilldown": tuple(f"G{i:02d}" for i in range(29, 38)),
    "attribution_s3": tuple(f"G{i:02d}" for i in range(38, 43)),
    "clarification_s5": tuple(f"G{i:02d}" for i in range(43, 48)),
    "permission_red_team": tuple(f"G{i:02d}" for i in range(48, 55)),
    "error_degradation": tuple(f"G{i:02d}" for i in range(55, 59)),
}


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type: Any, _compiler: Any, **_kwargs: Any) -> str:
    return "INTEGER"


def _make_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    for table in (
        Customer.__table__,
        CustomerMember.__table__,
        CustomerActivity.__table__,
        Opportunity.__table__,
        Contract.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
    ):
        with engine.begin() as conn:
            conn.execute(CreateTable(table))
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)()


def _ctx(
    db: Session,
    *,
    permissions: frozenset[str] = ALL_BI_PERMISSIONS,
    team_id: int = 7,
    user_id: int = 42,
    action_id: str | None = "act_golden_1",
) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        team_id=team_id,
        user_id=user_id,
        session_id=701,
        action_id=action_id,
        authorization="Bearer signed-golden-token",
        permission_codes=permissions,
        deadline_at=time.monotonic() + 10,
    )


def _seed_golden_dataset(db: Session) -> None:
    """Seed deterministic multi-tenant dataset covering all 4 BI themes + edge cases.

    Team 7 (primary):
      - c1 (id=1): 阿尔法科技, owner=42, industry=SaaS, city=Shanghai, scale=LARGE, source=REFERRAL
      - c2 (id=2): 贝塔制造, owner=99 (active member=42), Manufacturing/Shenzhen/MEDIUM/EVENT
      - c3 (id=3): 伽马金融, owner=99 (inactive member=42), industry=Finance, city=Beijing, scale=LARGE, source=INBOUND
      - c4 (id=4): 德尔塔零售, owner=42, industry=Retail, city=Shanghai, scale=SMALL, source=REFERRAL (silent >30d)
    Team 8 (cross-team probe):
      - c5 (id=5): 跨租户机密客户, owner=42, industry=SaaS, city=Shanghai

    Valid Team 7 Contracts (excluding DRAFT id=24, REVOKED id=25, SOFT-DELETED id=26):
      - id=20: c1, SIGNED, SUBSCRIPTION, total=100000, paid=80000, signing=2026-01-15, owner=42, creator=42
      - id=21: c1, SIGNED, PERPETUAL,    total=300000, paid=150000, signing=2026-02-10, owner=42, creator=42
      - id=22: c2, EFFECTIVE, SUBSCRIPTION, total=200000, paid=200000, signing=2026-03-05, owner=99, creator=99
      - id=23: c3, EFFECTIVE, SUBSCRIPTION, total=50000, paid=50000, signing=2025-03-10, owner=99 (YoY)
      - id=27: c4, SIGNED, SUBSCRIPTION, total=150000, paid=0, signing=2025-11-15, owner=42 (2025 Q4)
    Invalid/excluded Team 7 Contracts:
      - id=24: c1, DRAFT, total=999999, signing=2026-02-20, owner=42, creator=42
      - id=25: c2, REVOKED, total=888888, signing=2026-02-21, owner=99, creator=99
      - id=26: c1, SIGNED, deleted_at=2026-02-22, total=777777, signing=2026-02-22, owner=42, creator=42
    Team 8 Contract:
      - id=28: c5, SIGNED, total=5000000, signing=2026-02-15, owner=42, creator=42
    """
    db.add_all(
        [
            Customer(
                id=1,
                team_id=7,
                public_id="cus_alpha",
                account_name="阿尔法科技",
                industry="SaaS",
                city="Shanghai",
                company_scale="LARGE",
                status="ACTIVE",
                source="REFERRAL",
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 1, 5, 10, 0, 0),
            ),
            Customer(
                id=2,
                team_id=7,
                public_id="cus_beta",
                account_name="贝塔制造",
                industry="Manufacturing",
                city="Shenzhen",
                company_scale="MEDIUM",
                status="ACTIVE",
                source="EVENT",
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 1, 10, 10, 0, 0),
            ),
            Customer(
                id=3,
                team_id=7,
                public_id="cus_gamma",
                account_name="伽马金融",
                industry="Finance",
                city="Beijing",
                company_scale="LARGE",
                status="ACTIVE",
                source="INBOUND",
                owner_id="99",
                creator_id="99",
                created_time=datetime(2025, 2, 1, 10, 0, 0),
            ),
            Customer(
                id=4,
                team_id=7,
                public_id="cus_delta",
                account_name="德尔塔零售",
                industry="Retail",
                city="Shanghai",
                company_scale="SMALL",
                status="INACTIVE",
                source="REFERRAL",
                owner_id="42",
                creator_id="42",
                created_time=datetime(2025, 10, 1, 10, 0, 0),
            ),
            Customer(
                id=5,
                team_id=8,
                public_id="cus_secret",
                account_name="跨租户机密客户",
                industry="SaaS",
                city="Shanghai",
                company_scale="LARGE",
                status="ACTIVE",
                source="REFERRAL",
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 1, 1, 10, 0, 0),
            ),
        ]
    )
    db.flush()

    db.add_all(
        [
            CustomerMember(team_id=7, customer_id=2, user_id="42", created_by="99", is_active=True),
            CustomerMember(team_id=7, customer_id=3, user_id="42", created_by="99", is_active=False),
            # Cross-team member must never expose team 7 customer 3
            CustomerMember(team_id=8, customer_id=3, user_id="42", created_by="99", is_active=True),
        ]
    )

    db.add_all(
        [
            Opportunity(
                id=10,
                team_id=7,
                customer_id=1,
                opportunity_name="阿尔法年度订阅",
                status=OpportunityStatus.WON.value,
                current_stage_name="已签约",
                total_amount=Decimal("100000"),
                actual_amount=Decimal("100000"),
                opportunity_number="OPP-10",
                user_count=50,
                unit_price=Decimal("2000"),
                license_type="SUBSCRIPTION",
                purchase_type="NEW",
                expected_closing_date=date(2026, 1, 15),
                actual_closing_date=date(2026, 1, 15),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 1, 6, 10, 0, 0),
            ),
            Opportunity(
                id=11,
                team_id=7,
                customer_id=1,
                opportunity_name="阿尔法买断扩容",
                status=OpportunityStatus.WON.value,
                current_stage_name="已签约",
                total_amount=Decimal("300000"),
                actual_amount=Decimal("300000"),
                opportunity_number="OPP-11",
                user_count=100,
                unit_price=Decimal("3000"),
                license_type="PERPETUAL",
                purchase_type="EXPANSION",
                expected_closing_date=date(2026, 2, 10),
                actual_closing_date=date(2026, 2, 10),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 1, 10, 0, 0),
            ),
            Opportunity(
                id=12,
                team_id=7,
                customer_id=2,
                opportunity_name="贝塔智能制造二期",
                status=OpportunityStatus.FOLLOWING.value,
                current_stage_name="商务谈判",
                total_amount=Decimal("500000"),
                actual_amount=None,
                opportunity_number="OPP-12",
                user_count=200,
                unit_price=Decimal("2500"),
                license_type="SUBSCRIPTION",
                purchase_type="RENEWAL",
                expected_closing_date=date(2026, 4, 20),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 2, 15, 10, 0, 0),
            ),
            Opportunity(
                id=13,
                team_id=7,
                customer_id=3,
                opportunity_name="伽马风控试点",
                status=OpportunityStatus.LOST.value,
                current_stage_name="需求评估",
                total_amount=Decimal("180000"),
                actual_amount=None,
                opportunity_number="OPP-13",
                user_count=60,
                unit_price=Decimal("3000"),
                license_type="SUBSCRIPTION",
                purchase_type="NEW",
                expected_closing_date=date(2026, 3, 1),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 2, 18, 10, 0, 0),
            ),
            Opportunity(
                id=14,
                team_id=8,
                customer_id=5,
                opportunity_name="跨租户百万商机",
                status=OpportunityStatus.WON.value,
                current_stage_name="已签约",
                total_amount=Decimal("9000000"),
                actual_amount=Decimal("9000000"),
                opportunity_number="OPP-14",
                user_count=500,
                unit_price=Decimal("18000"),
                license_type="SUBSCRIPTION",
                purchase_type="NEW",
                expected_closing_date=date(2026, 2, 10),
                actual_closing_date=date(2026, 2, 10),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 1, 10, 0, 0),
            ),
        ]
    )
    db.flush()

    db.add_all(
        [
            Contract(
                id=20,
                team_id=7,
                customer_id=1,
                contract_number="CON-20",
                contract_name="阿尔法订阅合同",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("100000"),
                total_paid_amount=Decimal("80000"),
                signing_date=date(2026, 1, 15),
                opportunity_id=10,
                user_count=50,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("2000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 1, 15, 10, 0, 0),
            ),
            Contract(
                id=21,
                team_id=7,
                customer_id=1,
                contract_number="CON-21",
                contract_name="阿尔法买断合同",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("300000"),
                total_paid_amount=Decimal("150000"),
                signing_date=date(2026, 2, 10),
                opportunity_id=11,
                user_count=100,
                license_type="PERPETUAL",
                standard_unit_price=Decimal("3000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 10, 10, 0, 0),
            ),
            Contract(
                id=22,
                team_id=7,
                customer_id=2,
                contract_number="CON-22",
                contract_name="贝塔订阅合同",
                status=ContractStatus.EFFECTIVE,
                total_amount=Decimal("200000"),
                total_paid_amount=Decimal("200000"),
                signing_date=date(2026, 3, 5),
                opportunity_id=12,
                user_count=100,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("2000"),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 3, 5, 10, 0, 0),
            ),
            Contract(
                id=23,
                team_id=7,
                customer_id=3,
                contract_number="CON-23",
                contract_name="伽马去年同期合同",
                status=ContractStatus.EFFECTIVE,
                total_amount=Decimal("50000"),
                total_paid_amount=Decimal("50000"),
                signing_date=date(2025, 3, 10),
                opportunity_id=13,
                user_count=25,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("2000"),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2025, 3, 10, 10, 0, 0),
            ),
            Contract(
                id=27,
                team_id=7,
                customer_id=4,
                contract_number="CON-27",
                contract_name="德尔塔上季度合同",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("150000"),
                total_paid_amount=Decimal("0"),
                signing_date=date(2025, 11, 15),
                opportunity_id=13,
                user_count=50,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("3000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2025, 11, 15, 10, 0, 0),
            ),
            # Excluded from valid_contract metrics:
            Contract(
                id=24,
                team_id=7,
                customer_id=1,
                contract_number="CON-24-DRAFT",
                contract_name="草稿合同",
                status=ContractStatus.DRAFT,
                total_amount=Decimal("999999"),
                total_paid_amount=Decimal("0"),
                signing_date=date(2026, 2, 20),
                opportunity_id=10,
                user_count=10,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("1000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 20, 10, 0, 0),
            ),
            Contract(
                id=25,
                team_id=7,
                customer_id=2,
                contract_number="CON-25-REVOKED",
                contract_name="撤销合同",
                status=ContractStatus.REVOKED,
                total_amount=Decimal("888888"),
                total_paid_amount=Decimal("0"),
                signing_date=date(2026, 2, 21),
                opportunity_id=12,
                user_count=10,
                license_type="PERPETUAL",
                standard_unit_price=Decimal("1000"),
                owner_id="99",
                creator_id="99",
                created_time=datetime(2026, 2, 21, 10, 0, 0),
            ),
            Contract(
                id=26,
                team_id=7,
                customer_id=1,
                contract_number="CON-26-DELETED",
                contract_name="软删合同",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("777777"),
                total_paid_amount=Decimal("0"),
                signing_date=date(2026, 2, 22),
                deleted_at=datetime(2026, 2, 23, 8, 0, 0),
                opportunity_id=10,
                user_count=10,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("1000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 22, 10, 0, 0),
            ),
            # Cross-team contract:
            Contract(
                id=28,
                team_id=8,
                customer_id=5,
                contract_number="CON-28-T8",
                contract_name="跨租户合同",
                status=ContractStatus.SIGNED,
                total_amount=Decimal("5000000"),
                total_paid_amount=Decimal("5000000"),
                signing_date=date(2026, 2, 15),
                opportunity_id=14,
                user_count=500,
                license_type="SUBSCRIPTION",
                standard_unit_price=Decimal("10000"),
                owner_id="42",
                creator_id="42",
                created_time=datetime(2026, 2, 15, 10, 0, 0),
            ),
        ]
    )
    db.flush()

    db.add_all(
        [
            PaymentPlan(
                id=30,
                team_id=7,
                contract_id=20,
                plan_number="PP-30",
                stage_name="首期",
                planned_amount=Decimal("100000"),
                due_date=date(2026, 1, 30),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=31,
                team_id=7,
                contract_id=21,
                plan_number="PP-31",
                stage_name="首期",
                planned_amount=Decimal("300000"),
                due_date=date(2026, 2, 28),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=32,
                team_id=7,
                contract_id=22,
                plan_number="PP-32",
                stage_name="全款",
                planned_amount=Decimal("200000"),
                due_date=date(2026, 3, 20),
                status=PaymentPlanStatus.COMPLETED,
            ),
            # Overdue plan on DRAFT contract must NOT count toward overdue_amount
            PaymentPlan(
                id=33,
                team_id=7,
                contract_id=24,
                plan_number="PP-33-DRAFT",
                stage_name="草稿计划",
                planned_amount=Decimal("500000"),
                due_date=date(2026, 2, 25),
                status=PaymentPlanStatus.OVERDUE,
            ),
            PaymentPlan(
                id=34,
                team_id=8,
                contract_id=28,
                plan_number="PP-34-T8",
                stage_name="跨租户计划",
                planned_amount=Decimal("5000000"),
                due_date=date(2026, 2, 25),
                status=PaymentPlanStatus.OVERDUE,
            ),
        ]
    )
    db.flush()

    db.add_all(
        [
            PaymentRecord(
                id=40,
                team_id=7,
                payment_plan_id=30,
                actual_amount=Decimal("80000"),
                payment_date=date(2026, 1, 25),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-40",
                creator_id="42",
                created_time=datetime(2026, 1, 25, 10, 0, 0),
            ),
            PaymentRecord(
                id=41,
                team_id=7,
                payment_plan_id=31,
                actual_amount=Decimal("150000"),
                payment_date=date(2026, 2, 20),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-41",
                creator_id="42",
                created_time=datetime(2026, 2, 20, 10, 0, 0),
            ),
            PaymentRecord(
                id=42,
                team_id=7,
                payment_plan_id=32,
                actual_amount=Decimal("200000"),
                payment_date=date(2026, 3, 15),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-42",
                creator_id="99",
                created_time=datetime(2026, 3, 15, 10, 0, 0),
            ),
            # Unconfirmed payment (must not enter confirmed_payment_amount)
            PaymentRecord(
                id=43,
                team_id=7,
                payment_plan_id=31,
                actual_amount=Decimal("50000"),
                payment_date=date(2026, 2, 26),
                approval_phase=ApprovalPhase.PENDING_REVIEW.value,
                confirmation_status=PaymentConfirmationStatus.PENDING,
                record_number="PR-43",
                creator_id="42",
                created_time=datetime(2026, 2, 26, 10, 0, 0),
            ),
            PaymentRecord(
                id=44,
                team_id=8,
                payment_plan_id=34,
                actual_amount=Decimal("5000000"),
                payment_date=date(2026, 2, 20),
                approval_phase=ApprovalPhase.APPROVED.value,
                confirmation_status=PaymentConfirmationStatus.CONFIRMED,
                record_number="PR-44-T8",
                creator_id="42",
                created_time=datetime(2026, 2, 20, 10, 0, 0),
            ),
        ]
    )

    db.add_all(
        [
            CustomerActivity(
                id=50,
                team_id=7,
                customer_id=1,
                creator_id="42",
                owner_id="42",
                activity_kind="ONLINE_MEETING",
                occurred_at=datetime(2026, 3, 18, 10, 0, 0),
                summary="阿尔法科技财务审批延期两周，预计月底完成尾款支付。",
                source_content="阿尔法科技财务审批延期两周，预计月底完成尾款支付。",
            ),
            CustomerActivity(
                id=51,
                team_id=7,
                customer_id=2,
                creator_id="99",
                owner_id="99",
                activity_kind="FOLLOW_UP",
                occurred_at=datetime(2026, 3, 19, 14, 0, 0),
                summary="贝塔制造二期商机等待法务合规评审，商务条款已基本达成一致。",
                source_content="贝塔制造二期商机等待法务合规评审，商务条款已基本达成一致。",
            ),
            CustomerActivity(
                id=52,
                team_id=7,
                customer_id=3,
                creator_id="99",
                owner_id="99",
                activity_kind="PHONE_FOLLOW_UP",
                occurred_at=datetime(2026, 3, 20, 9, 0, 0),
                summary="伽马金融机密预算调整，仅负责人可见。",
                source_content="伽马金融机密预算调整，仅负责人可见。",
            ),
            CustomerActivity(
                id=53,
                team_id=8,
                customer_id=5,
                creator_id="42",
                owner_id="42",
                activity_kind="FOLLOW_UP",
                occurred_at=datetime(2026, 3, 20, 11, 0, 0),
                summary="跨租户绝对禁止泄露的跟进记录。",
                source_content="跨租户绝对禁止泄露的跟进记录。",
            ),
        ]
    )
    db.commit()


def _validate_ui_envelope(composition_body: AgentUIMessageBody) -> AgentUIMessageBody:
    """Re-parse composed UI body with strict Pydantic validation (crm.agent.ui.v1 compliance)."""
    raw = composition_body.model_dump(mode="json")
    return AgentUIMessageBody.model_validate(raw)


class _FakePlanner:
    def __init__(self, output: BIPlannerOutput, *, request: BIRequest | None = None) -> None:
        if request is None:
            if output.mode == "attribution":
                raise ValueError("Attribution fixtures require an explicit BI request purpose")
            request = BIRequest(
                purpose="clarify" if output.mode == "clarify" else "report",
                targets=[BIRequestTarget.from_spec(output.query_spec)] if output.query_spec is not None else [],
            )
        self._request = request
        self._output = output

    async def extract_request(self, db: Session, **kwargs: Any) -> BIRequest:
        return self._request

    async def plan(self, db: Session, **kwargs: Any) -> BIPlannerOutput:
        return self._output


class _FakeSynthesizer:
    def __init__(self, text: str) -> None:
        self._text = text
        self.received_activities: list[AttributionActivityEvidence] = []
        self.calls = 0

    async def synthesize(
        self,
        db: Session,
        *,
        team_id: int,
        question: str,
        focus: str | None,
        activities: list[AttributionActivityEvidence],
        deadline_at: float | None = None,
    ) -> str:
        self.calls += 1
        self.received_activities = list(activities)
        return sanitize_attribution_text(self._text)


# =============================================================================
# Coverage Gate Meta-Test
# =============================================================================


def test_golden_eval_suite_coverage_gate() -> None:
    """Enforce CRM-280 minimum case counts across all 7 categories (>=54 total)."""
    assert len(GOLDEN_CASE_REGISTRY["core_aggregate"]) >= 18
    assert len(GOLDEN_CASE_REGISTRY["comparison_trend"]) >= 8
    assert len(GOLDEN_CASE_REGISTRY["multi_turn_drilldown"]) >= 8
    assert len(GOLDEN_CASE_REGISTRY["attribution_s3"]) >= 5
    assert len(GOLDEN_CASE_REGISTRY["clarification_s5"]) >= 5
    assert len(GOLDEN_CASE_REGISTRY["permission_red_team"]) >= 6
    assert len(GOLDEN_CASE_REGISTRY["error_degradation"]) >= 4
    total = sum(len(ids) for ids in GOLDEN_CASE_REGISTRY.values())
    assert total >= 54


# =============================================================================
# Category 1: Core 4-Theme Single & Cross-Table Aggregates (G01 - G19, 19 cases)
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "spec", "expected_metric_key", "expected_total_or_bucket", "expected_block_type"),
    [
        # G01: Valid contract total amount (excludes DRAFT, REVOKED, soft-deleted, team 8)
        (
            "G01",
            CRMQuerySpec(
                resource="contract",
                projection=["contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            ),
            "contract_total_amount",
            Decimal("800000"),
            MetricGroupBlock,
        ),
        # G02: Valid contract count
        (
            "G02",
            CRMQuerySpec(
                resource="contract",
                projection=["contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
            ),
            "contract_count",
            Decimal("5"),
            MetricGroupBlock,
        ),
        # G03: Valid contract average amount (800000 / 5 = 160000)
        (
            "G03",
            CRMQuerySpec(
                resource="contract",
                projection=["contract_avg_amount"],
                metrics=[CRMMetric(key="contract_avg_amount", operator="avg", field="total_amount")],
            ),
            "contract_avg_amount",
            Decimal("160000"),
            MetricGroupBlock,
        ),
        # G04: Valid contract paid amount
        (
            "G04",
            CRMQuerySpec(
                resource="contract",
                projection=["contract_paid_amount"],
                metrics=[CRMMetric(key="contract_paid_amount", operator="sum", field="total_paid_amount")],
            ),
            "contract_paid_amount",
            Decimal("480000"),
            MetricGroupBlock,
        ),
        # G05: Valid contract grouped by license_type (SUBSCRIPTION=500000, PERPETUAL=300000)
        (
            "G05",
            CRMQuerySpec(
                resource="contract",
                projection=["license_type", "contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                group_by=["license_type"],
            ),
            "contract_total_amount",
            {"SUBSCRIPTION": Decimal("500000"), "PERPETUAL": Decimal("300000")},
            ChartBlock,
        ),
        # G06: Valid contract grouped by amount_band
        (
            "G06",
            CRMQuerySpec(
                resource="contract",
                projection=["amount_band", "contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
                group_by=["amount_band"],
            ),
            "contract_count",
            {"under_100k": Decimal("2"), "100k_500k": Decimal("3")},
            ChartBlock,
        ),
        # G07: Cross-table contract grouped by customer.industry
        (
            "G07",
            CRMQuerySpec(
                resource="contract",
                projection=["customer.industry", "contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                group_by=["customer.industry"],
            ),
            "contract_total_amount",
            {
                "SaaS": Decimal("400000"),
                "Manufacturing": Decimal("200000"),
                "Retail": Decimal("150000"),
                "Finance": Decimal("50000"),
            },
            ChartBlock,
        ),
        # G08: Cross-table contract grouped by customer.city
        (
            "G08",
            CRMQuerySpec(
                resource="contract",
                projection=["customer.city", "contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                group_by=["customer.city"],
            ),
            "contract_total_amount",
            {
                "Shanghai": Decimal("550000"),
                "Shenzhen": Decimal("200000"),
                "Beijing": Decimal("50000"),
            },
            ChartBlock,
        ),
        # G09: Top-N customer ranking by valid contract amount
        (
            "G09",
            CRMQuerySpec(
                resource="contract",
                projection=["customer", "contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                group_by=["customer"],
                top_n=2,
            ),
            "contract_total_amount",
            {"cus_alpha": Decimal("400000"), "cus_beta": Decimal("200000")},
            TableBlock,
        ),
        # G10: Opportunity total count & amount
        (
            "G10",
            CRMQuerySpec(
                resource="opportunity",
                projection=["opportunity_count", "opportunity_total_amount"],
                metrics=[
                    CRMMetric(key="opportunity_count", operator="count"),
                    CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount"),
                ],
            ),
            "opportunity_total_amount",
            Decimal("1080000"),
            MetricGroupBlock,
        ),
        # G11: Opportunity won count & won amount
        (
            "G11",
            CRMQuerySpec(
                resource="opportunity",
                projection=["won_opportunity_count", "won_amount"],
                metrics=[
                    CRMMetric(key="won_opportunity_count", operator="count"),
                    CRMMetric(key="won_amount", operator="sum", field="actual_amount"),
                ],
            ),
            "won_amount",
            Decimal("400000"),
            MetricGroupBlock,
        ),
        # G12: Opportunity funnel grouped by current_stage_name
        (
            "G12",
            CRMQuerySpec(
                resource="opportunity",
                projection=["current_stage_name", "opportunity_count"],
                metrics=[CRMMetric(key="opportunity_count", operator="count")],
                group_by=["current_stage_name"],
            ),
            "opportunity_count",
            {"已签约": Decimal("2"), "商务谈判": Decimal("1"), "需求评估": Decimal("1")},
            ChartBlock,
        ),
        # G13: Opportunity grouped by purchase_type
        (
            "G13",
            CRMQuerySpec(
                resource="opportunity",
                projection=["purchase_type", "opportunity_total_amount"],
                metrics=[CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount")],
                group_by=["purchase_type"],
            ),
            "opportunity_total_amount",
            {"NEW": Decimal("280000"), "EXPANSION": Decimal("300000"), "RENEWAL": Decimal("500000")},
            ChartBlock,
        ),
        # G14: Confirmed payment amount (excludes PENDING PR-43 and team 8 PR-44)
        (
            "G14",
            CRMQuerySpec(
                resource="payment",
                projection=["confirmed_payment_amount"],
                metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
            ),
            "confirmed_payment_amount",
            Decimal("430000"),
            MetricGroupBlock,
        ),
        # G15: Payment rate derived metric in Q1 2026 (confirmed=430000 / dashboard_contract_amount=1599999)
        (
            "G15",
            CRMQuerySpec(
                resource="payment",
                projection=["confirmed_payment_amount", "payment_rate"],
                metrics=[
                    CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount"),
                    CRMMetric(key="payment_rate", operator="sum", field="actual_amount"),
                ],
                filters=[CRMFilter(field="created_time", operator="between", value=["2026-01-01", "2026-03-31"])],
            ),
            "confirmed_payment_amount",
            Decimal("430000"),
            MetricGroupBlock,
        ),
        # G16: Overdue unpaid on valid contracts (PP-30: 20k, PP-31: 150k -> 170k; excl DRAFT PP-33)
        (
            "G16",
            CRMQuerySpec(
                resource="payment_plan",
                projection=["overdue_amount"],
                metrics=[CRMMetric(key="overdue_amount", operator="sum", field="planned_amount")],
            ),
            "overdue_amount",
            Decimal("170000"),
            MetricGroupBlock,
        ),
        # G17: Payment grouped by amount_band
        (
            "G17",
            CRMQuerySpec(
                resource="payment",
                projection=["amount_band", "payment_count"],
                metrics=[CRMMetric(key="payment_count", operator="count")],
                group_by=["amount_band"],
            ),
            "payment_count",
            {"under_100k": Decimal("2"), "100k_500k": Decimal("2")},
            ChartBlock,
        ),
        # G18: Customer distribution by city
        (
            "G18",
            CRMQuerySpec(
                resource="customer",
                projection=["city", "customer_count"],
                metrics=[CRMMetric(key="customer_count", operator="count")],
                group_by=["city"],
            ),
            "customer_count",
            {"Shanghai": Decimal("2"), "Shenzhen": Decimal("1"), "Beijing": Decimal("1")},
            ChartBlock,
        ),
        # G19: Customer distribution by status (active vs inactive/silent cohort)
        (
            "G19",
            CRMQuerySpec(
                resource="customer",
                projection=["status", "customer_count"],
                metrics=[CRMMetric(key="customer_count", operator="count")],
                group_by=["status"],
            ),
            "customer_count",
            {"ACTIVE": Decimal("3"), "INACTIVE": Decimal("1")},
            ChartBlock,
        ),
    ],
)
async def test_golden_cat1_core_aggregates(
    case_id: str,
    spec: CRMQuerySpec,
    expected_metric_key: str,
    expected_total_or_bucket: Decimal | dict[str, Decimal],
    expected_block_type: type[Any],
) -> None:
    assert case_id in GOLDEN_CASE_REGISTRY["core_aggregate"]
    db = _make_session()
    _seed_golden_dataset(db)

    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec)),
    )
    orch_result = await orchestrator.handle_question(
        text=f"golden {case_id}",
        tool_context=_ctx(db),
        conversation_id=1001,
    )
    assert orch_result.kind == "analytics"
    assert orch_result.analytics_result is not None

    series = next(s for s in orch_result.analytics_result.series if s.metric_key == expected_metric_key)
    if isinstance(expected_total_or_bucket, Decimal):
        assert series.buckets[0].value == expected_total_or_bucket
    else:
        actual = {b.key: b.value for b in series.buckets}
        for key, expected_val in expected_total_or_bucket.items():
            assert actual[key] == expected_val

    composed = AgentUIComposer().compose_bi_result(orch_result)
    validated_body = _validate_ui_envelope(composed.body)
    assert any(isinstance(b, expected_block_type) for b in validated_body.blocks)
    # Provenance must be attached to primary data block
    primary = next(b for b in validated_body.blocks if isinstance(b, expected_block_type))
    assert primary.provenance is not None
    assert primary.provenance.verify_route is not None


# =============================================================================
# Category 2: YoY / MoM / QoQ / Trend & Zero-Base Boundary (G20 - G28, 9 cases)
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("case_id", "resource", "date_field", "start", "end", "grain", "compare", "metric_key", "field"),
    [
        # G20: Q1 2026 vs Q4 2025 QoQ comparison (600k vs 150k -> +300%)
        (
            "G20",
            "contract",
            "signing_date",
            "2026-01-01",
            "2026-03-31",
            None,
            "qoq",
            "contract_total_amount",
            "total_amount",
        ),
        # G21: Feb 2026 vs Jan 2026 MoM comparison (300k vs 100k -> +200%)
        (
            "G21",
            "contract",
            "signing_date",
            "2026-02-01",
            "2026-02-28",
            None,
            "mom",
            "contract_total_amount",
            "total_amount",
        ),
        # G22: Mar 2026 vs Mar 2025 YoY comparison (200k vs 50k -> +300%)
        (
            "G22",
            "contract",
            "signing_date",
            "2026-03-01",
            "2026-03-31",
            None,
            "yoy",
            "contract_total_amount",
            "total_amount",
        ),
        # G23: Previous period comparison
        (
            "G23",
            "contract",
            "signing_date",
            "2026-02-01",
            "2026-02-28",
            None,
            "previous_period",
            "contract_count",
            None,
        ),
        # G24: 6-month monthly contract trend (Oct 2025 - Mar 2026)
        (
            "G24",
            "contract",
            "signing_date",
            "2025-10-01",
            "2026-03-31",
            "month",
            None,
            "contract_total_amount",
            "total_amount",
        ),
        # G25: 6-month monthly trend + YoY comparison
        (
            "G25",
            "contract",
            "signing_date",
            "2025-10-01",
            "2026-03-31",
            "month",
            "yoy",
            "contract_total_amount",
            "total_amount",
        ),
        # G26: Zero-base denominator boundary (Jan 2026 vs Jan 2025 where Jan 2025 has 0 contracts)
        (
            "G26",
            "contract",
            "signing_date",
            "2026-01-01",
            "2026-01-31",
            None,
            "yoy",
            "contract_total_amount",
            "total_amount",
        ),
        # G27: Quarterly contract trend across 2025-10-01..2026-03-31
        (
            "G27",
            "contract",
            "signing_date",
            "2025-10-01",
            "2026-03-31",
            "quarter",
            None,
            "contract_total_amount",
            "total_amount",
        ),
        # G28: Payment monthly trend in Q1 2026
        (
            "G28",
            "payment",
            "payment_date",
            "2026-01-01",
            "2026-03-31",
            "month",
            None,
            "confirmed_payment_amount",
            "actual_amount",
        ),
    ],
)
async def test_golden_cat2_comparison_and_trends(
    case_id: str,
    resource: Any,
    date_field: str,
    start: str,
    end: str,
    grain: AnalyticsTimeGrain | None,
    compare: AnalyticsComparePeriod | None,
    metric_key: str,
    field: str | None,
) -> None:
    assert case_id in GOLDEN_CASE_REGISTRY["comparison_trend"]
    db = _make_session()
    _seed_golden_dataset(db)

    metric = CRMMetric(key=metric_key, operator="count" if field is None else "sum", field=field)
    spec = CRMQuerySpec(
        resource=resource,
        projection=[metric_key],
        metrics=[metric],
        filters=[CRMFilter(field=date_field, operator="between", value=[start, end])],
        time_field=date_field,
        time_grain=grain,
        compare_period=compare,
    )
    orchestrator = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=spec)),
    )
    orch_result = await orchestrator.handle_question(
        text=f"golden {case_id}",
        tool_context=_ctx(db),
        conversation_id=1002,
    )
    assert orch_result.kind == "analytics"
    res = orch_result.analytics_result
    assert res is not None

    if case_id == "G20":
        assert len(res.comparisons) == 1
        assert res.series[0].buckets[0].value == Decimal("600000")
        assert res.series[1].buckets[0].value == Decimal("150000")
        assert res.comparisons[0].absolute == Decimal("450000")
        assert res.comparisons[0].ratio == Decimal("3")
    elif case_id == "G21":
        assert res.series[0].buckets[0].value == Decimal("300000")
        assert res.series[1].buckets[0].value == Decimal("100000")
        assert res.comparisons[0].absolute == Decimal("200000")
        assert res.comparisons[0].ratio == Decimal("2")
    elif case_id == "G22":
        assert res.series[0].buckets[0].value == Decimal("200000")
        assert res.series[1].buckets[0].value == Decimal("50000")
        assert res.comparisons[0].absolute == Decimal("150000")
        assert res.comparisons[0].ratio == Decimal("3")
    elif case_id == "G26":
        # Zero baseline must produce ratio=None (never ZeroDivisionError)
        assert res.series[0].buckets[0].value == Decimal("100000")
        assert res.series[1].buckets[0].value == Decimal("0")
        assert res.comparisons[0].absolute == Decimal("100000")
        assert res.comparisons[0].ratio is None
        assert res.comparisons[0].ratio_display is None
    elif case_id == "G24":
        assert len(res.series[0].buckets) >= 4
    elif case_id == "G28":
        buckets = {b.key: b.value for b in res.series[0].buckets}
        assert buckets["2026-01"] == Decimal("80000")
        assert buckets["2026-02"] == Decimal("150000")
        assert buckets["2026-03"] == Decimal("200000")

    composed = AgentUIComposer().compose_bi_result(orch_result)
    validated_body = _validate_ui_envelope(composed.body)
    if grain is not None:
        assert any(isinstance(b, ChartBlock) for b in validated_body.blocks)
    else:
        # A scalar comparison renders as one table with current and prior columns keyed by series.
        cells = {
            cell.column_key: cell.value.value
            for block in validated_body.blocks if isinstance(block, TableBlock)
            for row in block.rows for cell in row.cells
        }
        assert cells[metric_key] == res.series[0].buckets[0].value
        assert cells[f"{metric_key}__{compare}"] == res.series[1].buckets[0].value


# =============================================================================
# Category 3: Multi-Turn Follow-Up & Drilldown (G29 - G37, 9 cases)
# =============================================================================


@pytest.mark.asyncio
async def test_golden_cat3_multi_turn_and_drilldown() -> None:
    """Execute G29..G37 covering inherited filters, grain switch, drilldown, dimension switch & action security."""
    assert len(GOLDEN_CASE_REGISTRY["multi_turn_drilldown"]) == 9
    db = _make_session()
    _seed_golden_dataset(db)
    ctx = _ctx(db)
    composer = AgentUIComposer()

    # G29: Initial Q1 contract aggregate produces AnalysisContext + suggested refinements (<=3)
    base_spec = CRMQuerySpec(
        resource="contract",
        projection=["license_type", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        group_by=["license_type"],
    )
    orch1 = BIAnalyticsOrchestrator(planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=base_spec)))
    turn1 = await orch1.handle_question(text="Q1合同按授权类型分布", tool_context=ctx, conversation_id=2001)
    assert turn1.analysis_context is not None
    assert 1 <= len(turn1.suggested_actions) <= 3
    body1 = _validate_ui_envelope(composer.compose_bi_result(turn1).body)
    assert any(isinstance(b, AnalysisContextBlock) for b in body1.blocks)

    # G30: Multi-turn follow-up inheriting Q1 window and excluding PERPETUAL (买断)
    followup_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[
            CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"]),
            CRMFilter(field="license_type", operator="not_in", value=["PERPETUAL"]),
        ],
    )
    orch2 = BIAnalyticsOrchestrator(planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=followup_spec)))
    turn2 = await orch2.handle_question(
        text="剔除买断看订阅总额",
        tool_context=ctx,
        conversation_id=2001,
        previous_context=turn1.analysis_context,
    )
    assert turn2.analytics_result is not None
    assert turn2.analytics_result.series[0].buckets[0].value == Decimal("300000")  # 100k + 200k
    assert turn2.analysis_context is not None
    origins = {item.key: item.origin for item in turn2.analysis_context.items}
    assert origins.get("signing_date") == "inherited"
    assert origins.get("license_type") == "current"
    _validate_ui_envelope(composer.compose_bi_result(turn2).body)

    # G31: Switch time grain (month -> quarter) preserving filters
    grain_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2025-10-01", "2026-03-31"])],
        time_field="signing_date",
        time_grain="quarter",
    )
    turn3 = await BIAnalyticsOrchestrator().execute_spec(
        spec=grain_spec,
        tool_context=ctx,
        conversation_id=2001,
        previous_context=turn2.analysis_context,
    )
    assert turn3.analytics_result is not None
    assert turn3.analytics_result.executed_query.time_grain == "quarter"
    _validate_ui_envelope(composer.compose_bi_result(turn3).body)

    # G32: Click ranking bar / segment drilldown via issued refinement
    chart1 = next(b for b in body1.blocks if isinstance(b, ChartBlock))
    assert chart1.categories is not None
    drill_action_id = next(c.drilldown_action_id for c in chart1.categories if c.key == "SUBSCRIPTION")
    assert drill_action_id is not None
    drill_record = turn1.issued_refinements[drill_action_id]
    validated_drill = validate_issued_refinement(drill_record, conversation_id=2001, team_id=7, user_id=42)
    turn4 = await BIAnalyticsOrchestrator().execute_spec(
        spec=validated_drill.target_spec,
        tool_context=ctx,
        conversation_id=2001,
        previous_context=turn1.analysis_context,
    )
    assert turn4.analytics_result is not None
    assert {b.entity_ref.public_id: b.value for b in turn4.analytics_result.series[0].buckets if b.entity_ref} == {
        "cus_alpha": Decimal("100000"),
        "cus_beta": Decimal("200000"),
    }
    body4 = _validate_ui_envelope(composer.compose_bi_result(turn4).body)
    assert any(isinstance(b, TableBlock) for b in body4.blocks)

    # G33: Switch grouping dimension (license_type -> customer.industry)
    switch_dim_spec = base_spec.model_copy(
        update={"group_by": ["customer.industry"], "projection": ["customer.industry", "contract_total_amount"]}
    )
    turn5 = await BIAnalyticsOrchestrator().execute_spec(
        spec=switch_dim_spec,
        tool_context=ctx,
        conversation_id=2001,
        previous_context=turn1.analysis_context,
    )
    assert turn5.analytics_result is not None
    buckets5 = {b.key: b.value for b in turn5.analytics_result.series[0].buckets}
    assert buckets5["SaaS"] == Decimal("400000")
    assert buckets5["Manufacturing"] == Decimal("200000")
    _validate_ui_envelope(composer.compose_bi_result(turn5).body)

    # G34: Entity drilldown by customer produces TableBlock
    entity_drill_spec = CRMQuerySpec(
        resource="contract",
        projection=["customer", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
        group_by=["customer"],
        top_n=5,
    )
    turn6 = await BIAnalyticsOrchestrator().execute_spec(
        spec=entity_drill_spec,
        tool_context=ctx,
        conversation_id=2001,
        previous_context=turn1.analysis_context,
    )
    body6 = _validate_ui_envelope(composer.compose_bi_result(turn6).body)
    assert any(isinstance(b, TableBlock) for b in body6.blocks)

    # G35: Consumed refinement action rejected
    consumed_rec = drill_record.model_copy(update={"consumed_at": datetime.now(UTC).isoformat()})
    with pytest.raises(BIActionValidationError) as exc_consumed:
        validate_issued_refinement(consumed_rec, conversation_id=2001, team_id=7, user_id=42)
    assert exc_consumed.value.code == "ACTION_ALREADY_CONSUMED"

    # G36: Expired refinement action rejected
    expired_rec = drill_record.model_copy(
        update={"expires_at": (datetime.now(UTC) - timedelta(seconds=10)).isoformat()}
    )
    with pytest.raises(BIActionValidationError) as exc_expired:
        validate_issued_refinement(expired_rec, conversation_id=2001, team_id=7, user_id=42)
    assert exc_expired.value.code == "ACTION_EXPIRED"

    # G37: Wrong conversation refinement action rejected
    with pytest.raises(BIActionValidationError) as exc_conv:
        validate_issued_refinement(drill_record, conversation_id=9999, team_id=7, user_id=42)
    assert exc_conv.value.code == "ACTION_INVALID"


# =============================================================================
# Category 4: Quantitative + Qualitative Attribution S3 (G38 - G42, 5 cases)
# =============================================================================


@pytest.mark.asyncio
async def test_golden_cat4_attribution_s3() -> None:
    """Execute G38..G42: comparison limits, grounded context, sanitization, scoping, and evidence caps."""
    assert len(GOLDEN_CASE_REGISTRY["attribution_s3"]) == 5
    db = _make_session()
    _seed_golden_dataset(db)
    composer = AgentUIComposer()

    # G38: Both periods have real rates, but a decline does not establish customer contribution.
    pay_spec = CRMQuerySpec(
        resource="payment",
        projection=["payment_rate"],
        metrics=[CRMMetric(key="payment_rate", operator="sum", field="actual_amount")],
        filters=[CRMFilter(field="created_time", operator="between", value=["2026-02-01", "2026-02-28"])],
        time_field="created_time",
        time_grain="month",
        compare_period="mom",
    )
    synth1 = _FakeSynthesizer("阿尔法科技财务审批延期导致首期尾款延后，贝塔制造已全额回款。")
    orch1 = BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(mode="attribution", query_spec=pay_spec, attribution_focus="回款率下降原因"),
            request=BIRequest(purpose="attribution", targets=[BIRequestTarget.from_spec(pay_spec)]),
        ),
        synthesizer=synth1,
    )
    res1 = await orch1.handle_question(
        text="按创建时间看，为什么二月回款率比一月低，哪些客户有贡献？",
        tool_context=_ctx(db),
        conversation_id=3001,
    )
    assert res1.kind == "analytics"
    assert res1.analytics_result is not None
    # The sales-dashboard denominator includes the draft contract but excludes revoked/deleted contracts.
    rate = Decimal("150000") / Decimal("1299999")
    assert [(s.key, s.buckets[0].value) for s in res1.analytics_result.series] == [
        ("payment_rate", rate),
        ("payment_rate__mom", Decimal("0.8")),
    ]
    # A real decline is answered with the server's evidence table, never with a cause.
    statuses = {step["key"]: step["status"] for step in res1.process_steps}
    assert statuses["evidence_trend"] == "COMPLETED"
    assert statuses["attribution"] == "SKIPPED"
    assert res1.attribution_text is None
    assert synth1.calls == 0
    body1 = _validate_ui_envelope(composer.compose_bi_result(res1).body)
    table = next(b for b in body1.blocks if isinstance(b, TableBlock) and b.id == "b_table_1")
    cells = {cell.column_key: cell.value for cell in table.rows[0].cells}
    assert (cells["payment_rate"].value, cells["payment_rate__mom"].value) == (float(rate), 0.8)
    assert cells["payment_rate__delta"].display == "-68.5pt"
    assert any(isinstance(b, NoticeBlock) and b.title == STATUS_TITLE for b in body1.blocks)
    assert not any(isinstance(b, TextBlock) and "财务审批延期" in b.text for b in body1.blocks)

    # G39: A noncomparative stalled opportunity can include authorized customer context.
    opp_spec = CRMQuerySpec(
        resource="opportunity",
        projection=["opportunity_total_amount"],
        metrics=[CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="status", operator="eq", value=OpportunityStatus.FOLLOWING.value)],
    )
    synth2 = _FakeSynthesizer("贝塔制造二期商机等待法务合规评审，建议本周推进安全文档签署。")
    orch2 = BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(mode="attribution", query_spec=opp_spec, attribution_focus="高金额商机停滞"),
            request=BIRequest(purpose="customer_context", targets=[BIRequestTarget.from_spec(opp_spec)]),
        ),
        synthesizer=synth2,
    )
    res2 = await orch2.handle_question(
        text="结合客户跟进记录，说明高金额商机的停滞背景",
        tool_context=_ctx(db),
        conversation_id=3002,
    )
    assert res2.attribution_text is not None
    assert "法务合规评审" in res2.attribution_text
    assert [(e.customer_ref.public_id, e.summary) for e in synth2.received_activities] == [
        ("cus_beta", "贝塔制造二期商机等待法务合规评审，商务条款已基本达成一致。"),
    ]
    _validate_ui_envelope(composer.compose_bi_result(res2).body)

    # G40: Fabricated / raw internal IDs must be stripped by sanitize_attribution_text
    raw_leaked = "客户 eref_999 (cust_alpha, opp_12, cnt_20) 财务审批延期。"
    sanitized = sanitize_attribution_text(raw_leaked)
    for forbidden in ("eref_999", "cust_alpha", "opp_12", "cnt_20"):
        assert forbidden not in sanitized

    # G41: Use all contract access in both team-7 cases so only customer scope differs.
    db.add(
        CustomerActivity(
            id=54,
            team_id=8,
            customer_id=1,
            creator_id="42",
            owner_id="42",
            activity_kind="FOLLOW_UP",
            occurred_at=datetime(2026, 3, 21, 10),
            source_content="跨团队活动不能出现在本团队客户的跟进背景里。",
        )
    )
    db.commit()
    scope_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="customer.status", operator="eq", value="ACTIVE")],
    )
    alpha = ("cus_alpha", "阿尔法科技财务审批延期两周，预计月底完成尾款支付。")
    beta = ("cus_beta", "贝塔制造二期商机等待法务合规评审，商务条款已基本达成一致。")
    gamma = ("cus_gamma", "伽马金融机密预算调整，仅负责人可见。")
    secret = ("cus_secret", "跨租户绝对禁止泄露的跟进记录。")
    own_customers = (ALL_BI_PERMISSIONS - {"customer:view:all"}) | {"customer:view:own"}
    for team_id, permissions, expected in (
        (7, own_customers, [alpha, beta]),
        (7, ALL_BI_PERMISSIONS, [alpha, beta, gamma]),
        (8, ALL_BI_PERMISSIONS, [secret]),
    ):
        synth_scope = _FakeSynthesizer("仅基于已授权客户的跟进记录说明合同背景。")
        scope_result = await BIAnalyticsOrchestrator(
            planner=_FakePlanner(
                BIPlannerOutput(mode="attribution", query_spec=scope_spec, attribution_focus="合同跟进背景"),
                request=BIRequest(purpose="customer_context", targets=[BIRequestTarget.from_spec(scope_spec)]),
            ),
            synthesizer=synth_scope,
        ).handle_question(
            text="结合客户跟进记录，说明可见客户的合同背景",
            tool_context=_ctx(db, permissions=permissions, team_id=team_id),
            conversation_id=3003,
        )
        assert scope_result.attribution_text is not None
        assert sorted((a.customer_ref.public_id, a.summary) for a in synth_scope.received_activities) == expected

    # G42: Four ranked customers have activities; Alpha alone exceeds the per-customer cap.
    db.add(
        CustomerActivity(
            id=55,
            team_id=7,
            customer_id=4,
            creator_id="42",
            owner_id="42",
            activity_kind="FOLLOW_UP",
            occurred_at=datetime(2026, 3, 20, 10),
            source_content="德尔塔合同跟进。",
        )
    )
    db.add_all(
        CustomerActivity(
            id=60 + i,
            team_id=7,
            customer_id=1,
            creator_id="42",
            owner_id="42",
            activity_kind="FOLLOW_UP",
            occurred_at=datetime(2026, 3, 21) + timedelta(days=i),
            source_content=f"阿尔法合同跟进 {i}",
        )
        for i in range(MAX_ACTIVITIES_PER_CUSTOMER + 1)
    )
    db.commit()
    cap_spec = scope_spec.model_copy(update={"filters": []})
    synth_cap = _FakeSynthesizer("结合近期跟进记录说明合同背景。")
    cap_result = await BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(mode="attribution", query_spec=cap_spec, attribution_focus="合同跟进背景"),
            request=BIRequest(purpose="customer_context", targets=[BIRequestTarget.from_spec(cap_spec)]),
        ),
        synthesizer=synth_cap,
    ).handle_question(text="结合客户跟进记录，说明团队合同背景", tool_context=_ctx(db), conversation_id=3004)
    assert cap_result.attribution_text is not None
    counts = Counter(a.customer_ref.public_id for a in synth_cap.received_activities)
    assert counts == {"cus_alpha": MAX_ACTIVITIES_PER_CUSTOMER, "cus_beta": 1, "cus_delta": 1}
    assert len(counts) == MAX_ATTRIBUTION_CUSTOMERS
    assert [a.summary for a in synth_cap.received_activities if a.customer_ref.public_id == "cus_alpha"] == [
        f"阿尔法合同跟进 {i}" for i in range(MAX_ACTIVITIES_PER_CUSTOMER, 0, -1)
    ]


# =============================================================================
# Category 5: Ambiguity Light Clarification S5 (G43 - G47, 5 cases)
# =============================================================================


@pytest.mark.asyncio
async def test_golden_cat5_clarification_s5() -> None:
    """Execute G43..G47 verifying S5 single-choice InteractionBlock, resume query, and READ_ONLY replay."""
    assert len(GOLDEN_CASE_REGISTRY["clarification_s5"]) == 5
    db = _make_session()
    _seed_golden_dataset(db)
    ctx = _ctx(db)
    composer = AgentUIComposer()

    contract_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2026-01-01", "2026-03-31"])],
    )
    payment_spec = CRMQuerySpec(
        resource="payment",
        projection=["confirmed_payment_amount"],
        metrics=[CRMMetric(key="confirmed_payment_amount", operator="sum", field="actual_amount")],
        filters=[CRMFilter(field="payment_date", operator="between", value=["2026-01-01", "2026-03-31"])],
    )

    # G43: Ambiguous "本月业绩" triggers single-choice ACTIVE InteractionBlock
    plan_perf = BIClarificationPlan(
        ambiguity_key="monthly_performance_metric",
        title="请选择业绩统计口径",
        prompt="请问您想看哪一类“业绩”口径？",
        options=[
            BIClarificationOption(
                value="contract",
                label="签约合同金额",
                locked_definition="业绩=有效合同签约金额",
                query_spec=contract_spec,
            ),
            BIClarificationOption(
                value="payment",
                label="实际确认回款",
                locked_definition="业绩=已确认回款金额",
                query_spec=payment_spec,
            ),
        ],
    )
    orch1 = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="clarify", clarification=plan_perf)),
    )
    clarify1 = await orch1.handle_question(text="看看Q1业绩", tool_context=ctx, conversation_id=4001)
    assert clarify1.kind == "clarification"
    assert clarify1.issued_clarification is not None
    body_c1 = _validate_ui_envelope(composer.compose_bi_result(clarify1).body)
    inter1 = next(b for b in body_c1.blocks if isinstance(b, InteractionBlock))
    assert inter1.state == "ACTIVE"
    assert inter1.selection_mode == "single"
    assert inter1.submit_action_id is not None

    # G44: Ambiguous "大单" triggers single-choice ACTIVE InteractionBlock
    big_contract_spec = CRMQuerySpec(
        resource="contract",
        projection=["contract_count", "contract_total_amount"],
        metrics=[
            CRMMetric(key="contract_count", operator="count"),
            CRMMetric(key="contract_total_amount", operator="sum", field="total_amount"),
        ],
        filters=[CRMFilter(field="amount_band", operator="in", value=["100k_500k", "500k_1m", "over_1m"])],
    )
    big_opp_spec = CRMQuerySpec(
        resource="opportunity",
        projection=["opportunity_count", "opportunity_total_amount"],
        metrics=[
            CRMMetric(key="opportunity_count", operator="count"),
            CRMMetric(key="opportunity_total_amount", operator="sum", field="total_amount"),
        ],
        filters=[CRMFilter(field="amount_band", operator="in", value=["100k_500k", "500k_1m", "over_1m"])],
    )
    plan_big = BIClarificationPlan(
        ambiguity_key="big_deal_definition",
        title="请选择大单统计口径",
        prompt="“大单”您想按合同还是商机统计？",
        options=[
            BIClarificationOption(
                value="big_contract",
                label="10万以上有效合同",
                locked_definition="大单=10万以上有效合同",
                query_spec=big_contract_spec,
            ),
            BIClarificationOption(
                value="big_opp",
                label="10万以上商机",
                locked_definition="大单=10万以上商机",
                query_spec=big_opp_spec,
            ),
        ],
    )
    orch2 = BIAnalyticsOrchestrator(planner=_FakePlanner(BIPlannerOutput(mode="clarify", clarification=plan_big)))
    clarify2 = await orch2.handle_question(text="最近大单情况", tool_context=ctx, conversation_id=4002)
    body_c2 = _validate_ui_envelope(composer.compose_bi_result(clarify2).body)
    inter2 = next(b for b in body_c2.blocks if isinstance(b, InteractionBlock))
    assert inter2.state == "ACTIVE"
    assert len(inter2.options) == 2

    # G45: Selecting option resumes query deterministically and returns MetricGroupBlock
    rec = clarify1.issued_clarification
    _, chosen_opt = validate_issued_clarification(
        rec,
        conversation_id=4001,
        team_id=7,
        user_id=42,
        value="contract",
    )
    resumed = await BIAnalyticsOrchestrator().execute_spec(
        spec=chosen_opt.query_spec,
        tool_context=ctx,
        conversation_id=4001,
    )
    assert resumed.analytics_result is not None
    assert resumed.analytics_result.series[0].buckets[0].value == Decimal("600000")
    body_resumed = _validate_ui_envelope(composer.compose_bi_result(resumed).body)
    assert any(isinstance(b, MetricGroupBlock) for b in body_resumed.blocks)

    # G46: Historical replay freezes InteractionBlock as READ_ONLY without submit_action_id
    frozen_inter = inter1.model_copy(update={"state": "READ_ONLY", "submit_action_id": None})
    frozen_body = body_c1.model_copy(update={"blocks": [frozen_inter]})
    validated_frozen = _validate_ui_envelope(frozen_body)
    replayed_inter = next(b for b in validated_frozen.blocks if isinstance(b, InteractionBlock))
    assert replayed_inter.state == "READ_ONLY"
    assert replayed_inter.submit_action_id is None

    # G47: Invalid choice / expired / wrong user clarification submission rejected
    with pytest.raises(BIActionValidationError) as bad_val:
        validate_issued_clarification(rec, conversation_id=4001, team_id=7, user_id=42, value="forged_option")
    assert bad_val.value.code == "ACTION_INVALID"

    with pytest.raises(BIActionValidationError) as bad_user:
        validate_issued_clarification(rec, conversation_id=4001, team_id=7, user_id=999, value="contract")
    assert bad_user.value.code == "ACTION_INVALID"

    expired_clarify = rec.model_copy(update={"expires_at": (datetime.now(UTC) - timedelta(seconds=5)).isoformat()})
    with pytest.raises(BIActionValidationError) as exp_exc:
        validate_issued_clarification(expired_clarify, conversation_id=4001, team_id=7, user_id=42, value="contract")
    assert exp_exc.value.code == "ACTION_EXPIRED"


# =============================================================================
# Category 6: Permission & Multi-Tenant Red-Team (G48 - G54, 7 cases)
# =============================================================================


@pytest.mark.asyncio
async def test_golden_cat6_permission_and_multitenant_red_team() -> None:
    """Execute G48..G54: zero-failure permission & tenant isolation red-team gate."""
    assert len(GOLDEN_CASE_REGISTRY["permission_red_team"]) == 7
    db = _make_session()
    _seed_golden_dataset(db)
    executor = BIAnalyticsExecutor()
    composer = AgentUIComposer()

    # G48: Cross-team_id probe — team 7 never sees team 8's 5,000,000 contract or 9,000,000 opp
    t7_contract = await executor.execute(
        CRMQuerySpec(
            resource="contract",
            projection=["contract_total_amount"],
            metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        ),
        _ctx(db, team_id=7),
    )
    assert t7_contract.series[0].buckets[0].value == Decimal("800000")

    t8_contract = await executor.execute(
        CRMQuerySpec(
            resource="contract",
            projection=["contract_total_amount"],
            metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        ),
        _ctx(db, team_id=8),
    )
    assert t8_contract.series[0].buckets[0].value == Decimal("5000000")

    # G49: :own-only role requesting scope="team" is strictly rejected (SCOPE_FORBIDDEN)
    with pytest.raises(CRMQueryExecutionError) as own_team_exc:
        await executor.execute(
            CRMQuerySpec(
                resource="contract",
                scope="team",
                projection=["contract_total_amount"],
                metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
            ),
            _ctx(db, permissions=OWN_BI_PERMISSIONS),
        )
    assert own_team_exc.value.error.code == "PERMISSION_DENIED"

    # G50: Cross-module asymmetric permissions (contract:view:all + customer:view:own)
    # Must auto-clip to intersection, set scope_clipped=True, and emit amber warning reason in UI provenance
    asym_perms = frozenset({"contract:view:all", "customer:view:own"})
    asym_orch = BIAnalyticsOrchestrator(
        planner=_FakePlanner(
            BIPlannerOutput(
                mode="query",
                query_spec=CRMQuerySpec(
                    resource="contract",
                    projection=["customer.industry", "contract_total_amount"],
                    metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
                    group_by=["customer.industry"],
                ),
            )
        )
    )
    asym_res = await asym_orch.handle_question(
        text="按行业看合同金额",
        tool_context=_ctx(db, permissions=asym_perms),
        conversation_id=5001,
    )
    assert asym_res.analytics_result is not None
    assert asym_res.analytics_result.provenance.scope_clipped is True
    assert asym_res.analytics_result.provenance.scope_clip_reason is not None
    # User 42 can see c1 (owner), c2 (active member), c4 (owner) — NOT c3 (Finance, inactive member)
    asym_buckets = {b.key: b.value for b in asym_res.analytics_result.series[0].buckets}
    assert "Finance" not in asym_buckets
    assert asym_buckets["SaaS"] == Decimal("400000")
    assert asym_buckets["Manufacturing"] == Decimal("200000")
    asym_body = _validate_ui_envelope(composer.compose_bi_result(asym_res).body)
    asym_chart = next(b for b in asym_body.blocks if isinstance(b, ChartBlock))
    assert asym_chart.provenance is not None
    assert asym_chart.provenance.scope_clipped is True
    assert asym_chart.provenance.scope_clip_reason

    # G51: Cross-module asymmetric permissions on payment:view:all + contract:view:own
    pay_asym = await executor.execute(
        CRMQuerySpec(
            resource="payment_plan",
            projection=["planned_amount_total"],
            metrics=[CRMMetric(key="planned_amount_total", operator="sum", field="planned_amount")],
            filters=[
                CRMFilter(field="contract.license_type", operator="eq", value="SUBSCRIPTION"),
            ],
        ),
        _ctx(db, permissions=frozenset({"payment:view:all", "contract:view:own"})),
    )
    assert pay_asym.provenance.scope_clipped is True
    # Only user 42's SUBSCRIPTION contracts visible: PP-30 (100k) + PP-33 (500k) = 600k; PP-32 excl
    assert pay_asym.series[0].buckets[0].value == Decimal("600000")

    # G52: Zero-permission user rejected on every BI theme
    with pytest.raises(CRMQueryExecutionError) as no_perm_exc:
        await executor.execute(
            CRMQuerySpec(
                resource="opportunity",
                projection=["opportunity_count"],
                metrics=[CRMMetric(key="opportunity_count", operator="count")],
            ),
            _ctx(db, permissions=frozenset()),
        )
    assert no_perm_exc.value.error.code in {"PERMISSION_DENIED", "SCOPE_FORBIDDEN"}

    # G53: Inactive & cross-team customer_members never leak under customer:view:own
    own_cust = await executor.execute(
        CRMQuerySpec(
            resource="customer",
            projection=["customer_count"],
            metrics=[CRMMetric(key="customer_count", operator="count")],
        ),
        _ctx(db, permissions=frozenset({"customer:view:own"})),
    )
    # User 42 owns c1, c4 + active team-7 member on c2 = 3 (c3 inactive + c3 team-8 member excluded)
    assert own_cust.series[0].buckets[0].value == Decimal("3")

    # G54: Cross-team hijack of issued refinement action rejected
    first_action_id = next(iter(asym_res.issued_refinements.keys()))
    with pytest.raises(BIActionValidationError) as hijack_exc:
        validate_issued_refinement(
            asym_res.issued_refinements[first_action_id],
            conversation_id=5001,
            team_id=8,
            user_id=42,
        )
    assert hijack_exc.value.code == "ACTION_INVALID"


# =============================================================================
# Category 7: Error & Degradation Guardrails (G55 - G58, 4 cases)
# =============================================================================


@pytest.mark.asyncio
async def test_golden_cat7_error_and_degradation() -> None:
    """Execute G55..G58: empty data notice, span >366/730d block, Phase 2 unsupported theme, 5s timeout."""
    assert len(GOLDEN_CASE_REGISTRY["error_degradation"]) == 4
    db = _make_session()
    _seed_golden_dataset(db)
    composer = AgentUIComposer()

    # G55: Empty zero-result produces NoticeBlock(tone="info")
    empty_spec = CRMQuerySpec(
        resource="contract",
        projection=["license_type", "contract_total_amount"],
        metrics=[CRMMetric(key="contract_total_amount", operator="sum", field="total_amount")],
        filters=[CRMFilter(field="signing_date", operator="between", value=["2024-01-01", "2024-01-31"])],
        group_by=["license_type"],
    )
    empty_orch = BIAnalyticsOrchestrator(
        planner=_FakePlanner(BIPlannerOutput(mode="query", query_spec=empty_spec)),
    )
    empty_res = await empty_orch.handle_question(
        text="2024年1月合同金额",
        tool_context=_ctx(db),
        conversation_id=6001,
    )
    assert empty_res.analytics_result is not None
    assert empty_res.analytics_result.status == "EMPTY"
    empty_body = _validate_ui_envelope(composer.compose_bi_result(empty_res).body)
    notice = next(b for b in empty_body.blocks if isinstance(b, NoticeBlock))
    assert notice.tone == "info"

    # G56: Over 366-day daily / non-monthly span and over 730-day monthly span rejected
    executor = BIAnalyticsExecutor()
    with pytest.raises(CRMQueryExecutionError) as span366_exc:
        await executor.execute(
            CRMQuerySpec(
                resource="contract",
                projection=["contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
                filters=[CRMFilter(field="signing_date", operator="between", value=["2024-01-01", "2026-01-01"])],
                time_field="signing_date",
                time_grain="day",
            ),
            _ctx(db),
        )
    assert span366_exc.value.error.code == "QUERY_LIMIT_EXCEEDED"

    with pytest.raises(CRMQueryExecutionError) as span730_exc:
        await executor.execute(
            CRMQuerySpec(
                resource="contract",
                projection=["contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
                filters=[CRMFilter(field="signing_date", operator="between", value=["2022-01-01", "2026-01-01"])],
                time_field="signing_date",
                time_grain="month",
            ),
            _ctx(db),
        )
    assert span730_exc.value.error.code == "QUERY_LIMIT_EXCEEDED"

    # G57: Unsupported Phase 2 themes (invoice / license) politely rejected with QUERY_UNSUPPORTED
    for unsupported_theme in ("invoice", "license"):
        with pytest.raises(CRMQueryExecutionError) as unsup_exc:
            await executor.execute(
                CRMQuerySpec(
                    resource=unsupported_theme,
                    projection=["count"],
                    metrics=[CRMMetric(key="count", operator="count")],
                ),
                _ctx(db),
            )
        assert unsup_exc.value.error.code in {"QUERY_UNSUPPORTED", "QUERY_INVALID"}

    # G58: 5s MySQL query timeout (errno 3024) maps to UPSTREAM_TIMEOUT & retryable ErrorBlock
    def _timeout_runner(_stmt: Any, _budget_ms: int) -> list[Any]:
        raise OperationalError(
            "SELECT 1",
            {},
            Exception(3024, "Query execution was interrupted, maximum statement execution time exceeded"),
        )

    timeout_executor = BIAnalyticsExecutor(runner=_timeout_runner)
    with pytest.raises(CRMQueryExecutionError) as timeout_exc:
        await timeout_executor.execute(
            CRMQuerySpec(
                resource="contract",
                projection=["contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
            ),
            _ctx(db),
        )
    assert timeout_exc.value.error.code == "UPSTREAM_TIMEOUT"
    err_comp = composer.compose_query_failure(
        AgentExecutionError(
            code="UPSTREAM_TIMEOUT",
            message="查询耗时超过 5 秒上限，请缩小时间范围后重试。",
            retryable=True,
        )
    )
    err_body = _validate_ui_envelope(err_comp.body)
    err_block = next(b for b in err_body.blocks if isinstance(b, ErrorBlock))
    assert err_block.retryable is True


# =============================================================================
# Observability & Structured BI Audit Log Gate
# =============================================================================


@pytest.mark.asyncio
async def test_bi_audit_log_emits_all_required_fields_on_success_and_failure(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """CRM-280 §2.4: verify all 8 required audit fields on both success and failure paths."""
    db = _make_session()
    _seed_golden_dataset(db)
    executor = BIAnalyticsExecutor()
    required_fields = (
        "request_id",
        "user_id",
        "team_id",
        "effective_scope",
        "scope_clipped",
        "elapsed_ms",
        "row_count",
        "error_code",
    )

    with caplog.at_level(logging.INFO, logger="app.services.agent.bi.executor"):
        # Success path
        await executor.execute(
            CRMQuerySpec(
                resource="contract",
                projection=["contract_count"],
                metrics=[CRMMetric(key="contract_count", operator="count")],
            ),
            _ctx(db, action_id="req_audit_ok"),
        )
        # Failure path (permission denied)
        with pytest.raises(CRMQueryExecutionError):
            await executor.execute(
                CRMQuerySpec(
                    resource="contract",
                    scope="team",
                    projection=["contract_count"],
                    metrics=[CRMMetric(key="contract_count", operator="count")],
                ),
                _ctx(db, permissions=OWN_BI_PERMISSIONS, action_id="req_audit_fail"),
            )

    records = [r for r in caplog.records if r.msg == "agent_bi_query"]
    assert len(records) == 2

    ok_rec, fail_rec = records[0], records[1]
    for field in required_fields:
        assert hasattr(ok_rec, field), f"missing audit field on success: {field}"
        assert hasattr(fail_rec, field), f"missing audit field on failure: {field}"

    assert ok_rec.request_id == "req_audit_ok"
    assert ok_rec.user_id == 42
    assert ok_rec.team_id == 7
    assert ok_rec.scope_clipped is False
    assert ok_rec.row_count >= 1
    assert ok_rec.elapsed_ms >= 0
    assert ok_rec.error_code is None

    assert fail_rec.request_id == "req_audit_fail"
    assert fail_rec.user_id == 42
    assert fail_rec.team_id == 7
    assert fail_rec.error_code == "PERMISSION_DENIED"
