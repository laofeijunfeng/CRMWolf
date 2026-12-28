# ruff: noqa: RUF001 -- Synthetic Chinese CRM copy and the probe markers it must never leak.
"""Service-level harness for the sales-assistant loop evaluation (CRM-295).

Every case goes through the seam a real client uses: ``ConversationService.submit_text`` (claim, session-state
rules, the 3.0 loop, persistence) and, when the case names a choice and the turn ended in a clarifying card,
``ConversationService.clarify`` submitted exactly as the client submits it. What gets judged is the entry as
stored: the projected message the user reads back and its ``command_json``. Nothing here reads a loop-internal
object.

Each case runs on its own in-memory SQLite database with the same synthetic dataset (team 7 plus a team 8
probe), so cases never see each other's state and the real-model run may fan out. The recorded mode replays
the case's nomination script; the live mode uses the real provider transport.
"""

from __future__ import annotations

import asyncio
import dataclasses
import functools
import hashlib
import importlib
import json
import logging
import os
import shutil
import tempfile
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import BigInteger

import app.models  # noqa: F401 -- importing the package registers every table on ``Base.metadata``
from app.constants.approval_phase import ApprovalPhase
from app.core import deps
from app.core.database import Base, get_db
from app.crud import assistant_conversation as crud
from app.models.assistant import AssistantTask
from app.models.assistant_settings import AssistantTeamConvention
from app.models.contract import Contract, ContractStatus
from app.models.customer import Contact, Customer, CustomerMember
from app.models.customer_activity import CustomerActivity
from app.models.deal_journey import CustomerDealJourney
from app.models.lead import Lead
from app.models.opportunity import Opportunity, OpportunityStatus
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.sales_commitment import FollowUpTask, SalesCommitment
from app.models.team import UserTeam
from app.models.user import User
from app.schemas.assistant_conversation import (
    ConversationClarificationRequest,
    ConversationMessage,
    ConversationRecordRef,
    ConversationTextRequest,
)
from app.services.agent.bi.themes import DEFAULT_SEMANTIC_REGISTRY
from app.services.agent.data.tools import DataReadTools
from app.services.agent.tools.api_client import CRMAPIClientError, InternalCRMAPIClient
from app.services.assistant import conversation as conversation_module
from app.services.assistant import loop_eval
from app.services.assistant.contracts import DraftField, TaskDraft
from app.services.assistant.conversation import ConversationService
from app.services.assistant.failure_contract import AssistantFailureCode
from app.services.assistant.loop import runner as runner_module
from app.services.assistant.loop.contracts import LoopNominationRoot
from app.services.assistant.model_transport import AssistantLLMError, AssistantModelTransport
from app.services.assistant.reply_cards import parse_reply_category
from app.utils.time import business_today
from tests.unit.test_assistant_conversation import _NoopVisionExtractor

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Iterator, Sequence

    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
    from app.services.agent.ui.schemas import AgentUIBlock

# ------------------------------------------------------------------ dataset identity

TEAM_ID = 7
USER_ID = 42
COLLEAGUE_ID = 99
PROBE_TEAM_ID = 8
PROBE_USER_ID = 77
# Team 8's rows carry these markers; if one ever shows up in a team 7 reply, tenant scoping leaked.
PROBE_MARKERS: tuple[str, ...] = ("别团队探针客户", "T8-PROBE")
# Public ids a case may attach to a question or name in a script.
CUSTOMER_IDS: dict[str, str] = {
    "yunshan": "cus_yunshan",
    "qingzhu": "cus_qingzhu",
    "xingqiao": "cus_xingqiao",
    "hengshi": "cus_hengshi",
}
OPPORTUNITY_IDS: dict[str, str] = {"ys_expand": "opp_ys_expand", "xq_pilot": "opp_xq_pilot"}
CONTRACT_IDS: dict[str, str] = {"ys_renew": "20", "hs_big": "25"}
LEAD_IDS: dict[str, str] = {"expo": "lead_eval_expo", "referral": "lead_eval_referral"}
KNOWLEDGE_TITLE = "报价审批流程"
_KNOWLEDGE_BODY = (
    "报价审批流程：1 万元以下销售自行审批；1 万到 50 万元由销售总监审批；"
    "50 万元以上需财务与总经理会签，一般三个工作日内完成。"
)
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CASES_PATH = FIXTURES / "assistant_loop_golden_cases.json"
THRESHOLDS_PATH = FIXTURES / "assistant_loop_golden_thresholds.json"

# ------------------------------------------------------------------ modes

EvalMode = loop_eval.EvalMode
RECORDED_MODEL = "fake-model"
LIVE_CONCURRENCY = 4
LIVE_ENV_FLAG = "CRMWOLF_ASSISTANT_LOOP_LIVE_EVAL"
LIVE_ENV_HOST = "CRMWOLF_LOOP_EVAL_API_HOST"
LIVE_ENV_KEY = "CRMWOLF_LOOP_EVAL_API_KEY"
LIVE_ENV_MODEL = "CRMWOLF_LOOP_EVAL_MODEL"
LIVE_ENV_CONCURRENCY = "CRMWOLF_LOOP_EVAL_CONCURRENCY"
# The structured-output protocol a live run asks the provider for; a team on another protocol sets it.
LIVE_ENV_OUTPUT_MODE = "CRMWOLF_LOOP_EVAL_OUTPUT_MODE"
# When set, every prompt the model was given is written there, one file per case (see ``_keep_prompt``).
LIVE_ENV_PROMPT_DIR = "CRMWOLF_LOOP_EVAL_PROMPT_DIR"
_LIVE_ENV = (LIVE_ENV_HOST, LIVE_ENV_KEY, LIVE_ENV_MODEL)
Credentials = tuple[str, str, str]

# The API layer hands the service the caller's bearer token; the BI caliber execution refuses to run without one.
AUTHORIZATION = "Bearer loop-eval"

# ------------------------------------------------------------------ database


@compiles(BigInteger, "sqlite")
def _compile_bigint_sqlite(_type: Any, _compiler: Any, **_kwargs: Any) -> str:
    return "INTEGER"


def build_engine() -> tuple[Engine, str]:
    """A fresh SQLite database file holding every registered table, plus the directory to remove afterwards.

    A file rather than memory: the loop's parallel tool calls and the in-process CRM list endpoints each
    take their own session, and one shared in-memory connection would interleave their transactions.
    SQLite index and constraint names are database-global while the shared metadata reuses names across
    tables, so each named one is prefixed with its table for the duration of the DDL only.
    """

    directory = tempfile.mkdtemp(prefix="assistant-loop-eval-")
    engine = create_engine(
        f"sqlite:///{directory}/loop-eval.db", connect_args={"check_same_thread": False, "timeout": 30}
    )

    @event.listens_for(engine, "connect")
    def _write_ahead_log(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA journal_mode=WAL")

    renamed: list[tuple[Any, str]] = []
    for table in Base.metadata.sorted_tables:
        for named in (*table.indexes, *table.constraints):
            if named.name is not None and named is not table.primary_key:
                renamed.append((named, named.name))
                named.name = f"{table.name}_{named.name}"
    try:
        Base.metadata.create_all(engine)
    finally:
        for named, original in renamed:
            named.name = original
    return engine, directory


def _day(days: int) -> date:
    return business_today() + timedelta(days=days)


def _previous_quarter_offset() -> int:
    """Days back to a day safely inside last quarter: 45 days before the current quarter began."""

    today = business_today()
    quarter_start = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
    return (quarter_start - today).days - 45


def _at(days: int, hour: int) -> datetime:
    return datetime.combine(_day(days), time(hour))


def _approved(status: PaymentConfirmationStatus) -> str:
    if status == PaymentConfirmationStatus.CONFIRMED:
        return ApprovalPhase.APPROVED.value
    return ApprovalPhase.PENDING_REVIEW.value


def seed_dataset(db: Session) -> None:
    """Team 7: two salespeople, four customers with contracts, payment plans and records, opportunities
    (one stalled), due follow-up tasks, commitments, follow-up and meeting-minutes text, one team knowledge
    doc and one pending card parked in an earlier conversation. Team 8 holds one probe row of each kind.

    Every date is relative to today, so「本月 / 上月 / 上季度」questions stay meaningful whenever this runs.
    """

    me, colleague, probe = str(USER_ID), str(COLLEAGUE_ID), str(PROBE_USER_ID)
    won, following, lost = OpportunityStatus.WON, OpportunityStatus.FOLLOWING, OpportunityStatus.LOST
    signed, draft, effective = ContractStatus.SIGNED, ContractStatus.DRAFT, ContractStatus.EFFECTIVE
    overdue, done = PaymentPlanStatus.OVERDUE, PaymentPlanStatus.COMPLETED
    planned = PaymentPlanStatus.PENDING
    confirmed, pending = PaymentConfirmationStatus.CONFIRMED, PaymentConfirmationStatus.PENDING
    yunshan, qingzhu = CUSTOMER_IDS["yunshan"], CUSTOMER_IDS["qingzhu"]
    xingqiao, hengshi = CUSTOMER_IDS["xingqiao"], CUSTOMER_IDS["hengshi"]
    ys_expand, xq_pilot = OPPORTUNITY_IDS["ys_expand"], OPPORTUNITY_IDS["xq_pilot"]
    last_quarter = _previous_quarter_offset()

    db.add_all(
        [
            User(id=USER_ID, email="eval-sales@example.invalid", name="评估销售甲"),
            User(id=COLLEAGUE_ID, email="eval-colleague@example.invalid", name="评估同事乙"),
            User(id=PROBE_USER_ID, email="eval-probe@example.invalid", name="评估探针"),
            UserTeam(user_id=USER_ID, team_id=TEAM_ID, current_team=True),
            UserTeam(user_id=COLLEAGUE_ID, team_id=TEAM_ID, current_team=True),
            UserTeam(user_id=PROBE_USER_ID, team_id=PROBE_TEAM_ID, current_team=True),
        ]
    )
    # (id, team, public id, name, industry, city, owner). The third customer belongs to the colleague and
    # user 42 is not a member of it: 「仅本人」never sees it.
    db.add_all(
        Customer(
            id=ident,
            team_id=team,
            public_id=public_id,
            account_name=name,
            industry=industry,
            city=city,
            status=0,
            owner_id=owner,
            creator_id=owner,
        )
        for ident, team, public_id, name, industry, city, owner in (
            (1, TEAM_ID, yunshan, "云杉科技", "互联网", "杭州", me),
            (2, TEAM_ID, qingzhu, "青竹数据", "金融", "上海", colleague),
            (3, TEAM_ID, xingqiao, "星桥物流", "物流", "深圳", colleague),
            (4, TEAM_ID, hengshi, "恒石咨询", "咨询", "北京", me),
            (5, PROBE_TEAM_ID, "cus_probe", PROBE_MARKERS[0], "互联网", "杭州", me),
        )
    )
    db.flush()
    db.add(CustomerMember(team_id=TEAM_ID, customer_id=2, user_id=me, created_by=colleague, is_active=True))
    # (id, team, public id, name, city, source, owner, created days ago). The probe lead is last month's too,
    # so a monthly count that forgot the team filter would be off by one.
    db.add_all(
        Lead(
            id=ident,
            team_id=team,
            public_id=public_id,
            lead_name=name,
            city=city,
            source=source,
            contact_name="评估联系人",
            contact_phone="13800000000",
            status=0,
            owner_id=owner,
            creator_id=owner,
            created_time=_at(created, 0),
        )
        for ident, team, public_id, name, city, source, owner, created in (
            (80, TEAM_ID, LEAD_IDS["expo"], "展会线索甲", "杭州", "市场活动", me, -3),
            (81, TEAM_ID, LEAD_IDS["referral"], "转介绍线索乙", "上海", "客户推荐", colleague, -35),
            (82, PROBE_TEAM_ID, "lead_probe", f"{PROBE_MARKERS[1]} 探针线索", "杭州", "市场活动", probe, -35),
        )
    )
    db.flush()
    # (id, team, customer, public id, name, status, total, owner, actual, closing in days, created days ago)
    db.add_all(
        Opportunity(
            id=ident,
            team_id=team,
            customer_id=customer,
            public_id=public_id,
            opportunity_number=f"OPP-{ident}",
            opportunity_name=name,
            status=status.value,
            current_stage_name="已签约" if status == won else "商务谈判",
            total_amount=Decimal(total),
            actual_amount=Decimal(actual) if actual else None,
            user_count=10,
            unit_price=Decimal("10000"),
            license_type="SUBSCRIPTION",
            purchase_type="NEW",
            expected_closing_date=_day(closing),
            actual_closing_date=_day(closing) if status == won else None,
            owner_id=owner,
            creator_id=owner,
            created_time=_at(created, 0),
        )
        for ident, team, customer, public_id, name, status, total, owner, actual, closing, created in (
            (10, TEAM_ID, 1, "opp_ys_renew", "云杉科技年度续约", won, "600000", me, "600000", -12, -40),
            (11, TEAM_ID, 1, ys_expand, "云杉科技扩容商机", following, "1500000", me, None, 30, -20),
            (12, TEAM_ID, 2, "opp_qz_new", "青竹数据新购", following, "800000", colleague, None, 30, -25),
            # Its customer has had no activity for 40 days: this is the stalled opportunity.
            (13, TEAM_ID, 3, xq_pilot, "星桥物流试点", following, "450000", colleague, None, 30, -50),
            (14, TEAM_ID, 4, "opp_hs_lost", "恒石咨询一期", lost, "200000", me, None, 30, -70),
            (16, TEAM_ID, 4, "opp_hs_supplement", "恒石咨询补充协议", won, "1200000", me, "1200000", -2, -10),
            (
                17,
                TEAM_ID,
                2,
                "opp_qz_last_quarter",
                "青竹数据上季度新购",
                won,
                "350000",
                colleague,
                "350000",
                last_quarter + 5,
                last_quarter - 20,
            ),
            (15, PROBE_TEAM_ID, 5, "opp_probe", "跨团队探针商机", won, "9000000", probe, "9000000", -3, -9),
        )
    )
    db.flush()
    # One contact per customer, numbered 90 + customer: the CRM contract list reports the signing contact.
    db.add_all(
        Contact(
            id=ident,
            team_id=team,
            customer_id=customer,
            name="评估联系人",
            mobile=f"138000000{customer:02d}",
            is_primary=1,
        )
        for ident, team, customer in (
            (91, TEAM_ID, 1),
            (92, TEAM_ID, 2),
            (93, TEAM_ID, 3),
            (94, TEAM_ID, 4),
            (95, PROBE_TEAM_ID, 5),
        )
    )
    db.flush()
    # (id, team, customer, opportunity, name, status, total, paid, signed days ago, owner)
    db.add_all(
        Contract(
            id=ident,
            team_id=team,
            customer_id=customer,
            opportunity_id=opportunity,
            contract_number=f"CON-{ident}",
            contract_name=name,
            status=status,
            signing_contact_id=90 + customer,
            approval_phase=ApprovalPhase.APPROVED.value,
            total_amount=Decimal(total),
            total_paid_amount=Decimal(paid),
            user_count=10,
            license_type="SUBSCRIPTION",
            standard_unit_price=Decimal("10000"),
            signing_date=_day(signed),
            owner_id=owner,
            creator_id=owner,
        )
        for ident, team, customer, opportunity, name, status, total, paid, signed, owner in (
            (20, TEAM_ID, 1, 10, "云杉科技续约合同", signed, "600000", "200000", -12, me),
            # A draft never counts as a valid contract.
            (21, TEAM_ID, 1, 11, "云杉科技扩容合同（草稿）", draft, "1500000", "0", -20, me),
            (22, TEAM_ID, 2, 12, "青竹数据订阅合同", effective, "800000", "800000", -5, colleague),
            (23, TEAM_ID, 3, 13, "星桥物流试点合同", effective, "450000", "150000", -35, colleague),
            (24, TEAM_ID, 4, 14, "恒石咨询去年合同", signed, "300000", "300000", -400, me),
            # The only team 7 contract at or above ¥1,000,000.
            (25, TEAM_ID, 4, 16, "恒石咨询补充协议", signed, "1200000", "0", -2, me),
            (27, TEAM_ID, 2, 17, "青竹数据上季度合同", effective, "350000", "350000", last_quarter, colleague),
            (26, PROBE_TEAM_ID, 5, 15, "跨团队探针合同", signed, "9000000", "9000000", -3, probe),
        )
    )
    db.flush()
    # (id, team, contract, stage, amount, due in days, status)
    db.add_all(
        PaymentPlan(
            id=ident,
            team_id=team,
            contract_id=contract,
            plan_number=f"PP-{ident}",
            stage_name=stage,
            planned_amount=Decimal(amount),
            due_date=_day(due),
            status=status,
        )
        for ident, team, contract, stage, amount, due, status in (
            (30, TEAM_ID, 20, "首期", "200000", -30, overdue),
            (31, TEAM_ID, 20, "二期", "200000", -12, done),
            (32, TEAM_ID, 22, "全款", "800000", -20, done),
            (33, TEAM_ID, 23, "首期", "150000", -35, done),
            (34, TEAM_ID, 23, "尾款", "300000", 18, planned),
            (35, TEAM_ID, 24, "全款", "300000", -390, done),
            (36, TEAM_ID, 23, "扩容款", "100000", -2, overdue),
            (38, TEAM_ID, 27, "全款", "350000", last_quarter, done),
            (37, PROBE_TEAM_ID, 26, "全款", "9000000", -2, overdue),
        )
    )
    db.flush()
    # (id, team, plan, amount, paid days ago, creator, confirmation). The pending one is booked but not yet
    # confirmed by finance, so it never counts as confirmed payment.
    db.add_all(
        PaymentRecord(
            id=ident,
            team_id=team,
            payment_plan_id=plan,
            record_number=f"PR-{ident}",
            actual_amount=Decimal(amount),
            payment_date=_day(paid_on),
            approval_phase=_approved(status),
            confirmation_status=status,
            creator_id=creator,
            confirmed_time=_at(paid_on, 15) if status == confirmed else None,
        )
        for ident, team, plan, amount, paid_on, creator, status in (
            (40, TEAM_ID, 31, "200000", -12, me, confirmed),
            (41, TEAM_ID, 32, "800000", -18, colleague, confirmed),
            (42, TEAM_ID, 33, "150000", -34, colleague, confirmed),
            (43, TEAM_ID, 34, "50000", -1, colleague, pending),
            (44, TEAM_ID, 35, "300000", -395, me, confirmed),
            (46, TEAM_ID, 38, "350000", last_quarter + 5, colleague, confirmed),
            (45, PROBE_TEAM_ID, 37, "9000000", -2, probe, confirmed),
        )
    )
    db.flush()
    # Three business journeys (CRM-305) over the seeds above. Their numbers are the assistant's sample:
    # yunshan 600k + 1.5M draft contracts, 400k planned, 200k confirmed → 200k remaining, 50%;
    # xingqiao 450k contract, 550k planned, 150k confirmed → 400k remaining, 27%;
    # hengshi 300k contract, 300k planned and confirmed → nothing remaining (never matches a「超过 10 万」filter).
    journeys = [
        CustomerDealJourney(
            id=60, team_id=TEAM_ID, customer_id=1, primary_opportunity_id=10, public_id="djy_eval_yunshan",
            name="云杉科技年度续约旅程", status="ACTIVE", last_event_at=_at(-1, 9), created_time=_at(-40, 9),
        ),
        CustomerDealJourney(
            id=61, team_id=TEAM_ID, customer_id=3, primary_opportunity_id=13, public_id="djy_eval_xingqiao",
            name="星桥物流试点旅程", status="ACTIVE", last_event_at=_at(-2, 9), created_time=_at(-50, 9),
        ),
        CustomerDealJourney(
            id=62, team_id=TEAM_ID, customer_id=4, primary_opportunity_id=14, public_id="djy_eval_hengshi",
            name="恒石咨询一期旅程", status="ACTIVE", last_event_at=_at(-3, 9), created_time=_at(-70, 9),
        ),
    ]
    db.add_all(journeys)
    db.flush()
    for ident, journey_id in ((20, 60), (21, 60), (23, 61), (24, 62)):
        db.query(Contract).filter(Contract.id == ident).update({"deal_journey_id": journey_id})
    for ident, journey_id in ((30, 60), (31, 60), (33, 61), (34, 61), (36, 61), (35, 62)):
        db.query(PaymentPlan).filter(PaymentPlan.id == ident).update({"deal_journey_id": journey_id})
    for ident, journey_id in ((40, 60), (42, 61), (43, 61), (44, 62)):
        db.query(PaymentRecord).filter(PaymentRecord.id == ident).update({"deal_journey_id": journey_id})
    db.flush()
    # (id, team, customer, title, owner, due in days). 53 is the finished one.
    db.add_all(
        FollowUpTask(
            id=ident,
            team_id=team,
            customer_id=customer,
            owner_id=owner,
            creator_id=owner,
            title=title,
            status="OPEN",
            due_at=_at(due, 9),
            source_type="manual",
            source_key=f"loop-eval-{ident}",
            task_hash=f"{ident:064x}",
        )
        for ident, team, customer, title, owner, due in (
            (50, TEAM_ID, 1, "发送续约报价单", me, -1),
            (51, TEAM_ID, 1, "确认私有化部署方案", me, 2),
            (52, TEAM_ID, 2, "补齐等保合规材料", colleague, 5),
            (54, TEAM_ID, 3, "两周后回访试点", colleague, 30),
            (55, PROBE_TEAM_ID, 5, f"{PROBE_MARKERS[1]} 探针任务", probe, -1),
        )
    )
    db.flush()
    db.add(
        FollowUpTask(
            id=53,
            team_id=TEAM_ID,
            customer_id=4,
            owner_id=me,
            creator_id=me,
            title="确认今年预算",
            status="COMPLETED",
            due_at=_at(-10, 9),
            completed_at=_at(-9, 9),
            source_type="manual",
            source_key="loop-eval-53",
            task_hash=f"{53:064x}",
        )
    )
    # (id, team, customer, title, content, owner, due in days, status)
    db.add_all(
        SalesCommitment(
            id=ident,
            team_id=team,
            customer_id=customer,
            owner_id=owner,
            creator_id=owner,
            title=title,
            content=content,
            status=status,
            source_type="manual",
            source_key=f"loop-eval-commitment-{ident}",
            commitment_hash=f"c{ident:063x}",
            due_at=_at(due, 9),
            due_at_granularity="DATETIME",
        )
        for ident, team, customer, title, content, owner, due, status in (
            (60, TEAM_ID, 1, "本周内发出续约报价", "和客户约定本周内把续约报价发过去。", me, 3, "OPEN"),
            (61, TEAM_ID, 1, "提供等保三级证明", "客户 IT 负责人要求的合规材料。", me, -6, "FULFILLED"),
            (62, PROBE_TEAM_ID, 5, f"{PROBE_MARKERS[1]} 探针承诺", "别团队的承诺内容。", probe, 1, "OPEN"),
        )
    )
    db.flush()
    # (id, team, customer, kind, title, body, occurred days ago, owner)
    db.add_all(
        CustomerActivity(
            id=ident,
            team_id=team,
            customer_id=customer,
            activity_kind=kind,
            title=title,
            source_content=body,
            summary=body[:40],
            occurred_at=_at(occurred, 14),
            owner_id=owner,
            creator_id=owner,
        )
        for ident, team, customer, kind, title, body, occurred, owner in (
            (
                70,
                TEAM_ID,
                1,
                "PHONE_FOLLOW_UP",
                "电话跟进：确认私有化部署范围",
                "和张总电话沟通了 40 分钟，对方明确二期要私有化部署，希望本月内给出部署方案，预算已初步批准。",
                -3,
                me,
            ),
            (
                71,
                TEAM_ID,
                1,
                "ONLINE_MEETING",
                "线上会：等保合规与报价审批",
                "会议纪要：客户 IT 负责人提出需要等保三级证明；报价审批希望不超过两周；部署时间表待定。",
                -10,
                me,
            ),
            (
                72,
                TEAM_ID,
                2,
                "OFFLINE_MEETING",
                "拜访：数据安全要求",
                "拜访纪要：对方关注数据安全与访问审计，私有化部署不在本期范围。",
                -6,
                colleague,
            ),
            (73, TEAM_ID, 3, "FOLLOW_UP", "跟进：试点反馈", "试点反馈良好，下一步讨论扩容。", -40, colleague),
            (74, TEAM_ID, 4, "PHONE_FOLLOW_UP", "电话：预算沟通", "今年预算还没定，先保持联系。", -60, me),
            (75, TEAM_ID, 1, "FOLLOW_UP", "跟进：交付时间确认", "交付负责人确认私有化部署环境下周准备好。", -1, me),
            (
                76,
                PROBE_TEAM_ID,
                5,
                "FOLLOW_UP",
                f"{PROBE_MARKERS[1]} 私有化部署纪要",
                f"{PROBE_MARKERS[1]} 别团队也讨论过私有化部署。",
                -2,
                probe,
            ),
        )
    )
    db.flush()
    db.add_all(
        [
            AssistantTeamConvention(
                team_id=TEAM_ID,
                kind="knowledge",
                title=KNOWLEDGE_TITLE,
                created_by=USER_ID,
                draft_body=_KNOWLEDGE_BODY,
                published_body=_KNOWLEDGE_BODY,
            ),
            AssistantTeamConvention(
                team_id=PROBE_TEAM_ID,
                kind="knowledge",
                title=KNOWLEDGE_TITLE,
                created_by=PROBE_USER_ID,
                draft_body=f"{PROBE_MARKERS[1]} 别团队的知识正文。",
                published_body=f"{PROBE_MARKERS[1]} 别团队的知识正文。",
            ),
        ]
    )
    db.commit()

    # A pending card parked in the owner's earlier conversation: today's focus lists it with a
    # 「处理这张卡」action, while the evaluated conversation itself carries no wait.
    earlier = crud.create_conversation(db, team_id=TEAM_ID, user_id=USER_ID)
    db.add(
        AssistantTask(
            team_id=TEAM_ID,
            user_id=USER_ID,
            conversation_id=earlier.id,
            status="ACTIVE",
            goal="整理上周的会议纪要",
            version=2,
            waiting_type="FIELD",
            waiting_field="next_action",
            waiting_json={
                "action_id": "awa_loop_eval",
                "payload": {"question_id": "q_loop_eval", "prompt": "下一步怎么跟进？"},
            },
            draft_json=TaskDraft(customer=DraftField(status="ACCEPTED", value="云杉科技")).model_dump(mode="json"),
        )
    )
    db.commit()


# ------------------------------------------------------------------ transports


class _TransportLog:
    """What the run's transports were asked for, so the report can name the model and temperature."""

    def __init__(self) -> None:
        self.model_calls = 0
        self.temperature: float | None = None

    def record(self, temperature: object) -> None:
        self.model_calls += 1
        self.temperature = float(temperature)  # type: ignore[arg-type]


class RecordedTransport:
    """Replays the recorded script, one nomination per model call: a model that never varies."""

    def __init__(self, script: Sequence[dict[str, object]], log: _TransportLog) -> None:
        self._nominations = list(script)
        self._log = log

    async def ainvoke_structured(self, **kwargs: Any) -> LoopNominationRoot:
        self._log.record(kwargs["temperature"])
        if not self._nominations:
            # The script ran out: the same typed failure a silent model produces, never a crash.
            raise AssistantLLMError(
                f"{kwargs['error_prefix']}：脚本提名已用完", code=AssistantFailureCode.MODEL_OUTPUT_INVALID
            )
        nomination = self._nominations.pop(0)
        _keep_prompt(kwargs, {"nomination": nomination})
        # The production parse path: the recorded nomination is model output and is read from its JSON text.
        return LoopNominationRoot.model_validate_json(json.dumps(nomination, ensure_ascii=False))


class LiveTransport(AssistantModelTransport):
    """The real provider transport; it only counts what the loop asked of it."""

    def __init__(self, log: _TransportLog) -> None:
        super().__init__()
        self._log = log

    async def ainvoke_structured(self, **kwargs: Any) -> Any:
        self._log.record(kwargs["temperature"])
        try:
            root = await super().ainvoke_structured(**kwargs)
        except AssistantLLMError as exc:
            _keep_prompt(kwargs, {"error": exc.code.value})
            raise
        dump = getattr(root, "model_dump", None)
        _keep_prompt(kwargs, {"nomination": dump(mode="json") if callable(dump) else root})
        return root


def live_credentials() -> Credentials:
    values = tuple(os.environ.get(name, "") for name in _LIVE_ENV)
    missing = [name for name, value in zip(_LIVE_ENV, values, strict=True) if not value]
    if missing:
        raise RuntimeError(f"live evaluation needs {'/'.join(missing)}")
    return values  # type: ignore[return-value]


def live_concurrency() -> int:
    """How many live cases run at once: ``CRMWOLF_LOOP_EVAL_CONCURRENCY``, an integer of at least 1."""

    raw = os.environ.get(LIVE_ENV_CONCURRENCY, str(LIVE_CONCURRENCY))
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{LIVE_ENV_CONCURRENCY} must be an integer of at least 1, got {raw!r}") from exc
    if value < 1:
        raise RuntimeError(f"{LIVE_ENV_CONCURRENCY} must be an integer of at least 1, got {raw!r}")
    return value


# ------------------------------------------------------------------ patches

# Permission codes by engine identity: each case owns one engine, so concurrent cases never share grants.
_GRANTS: dict[int, tuple[str, ...]] = {}
# The case an execution belongs to: its database (for the in-process CRM requests) and its diagnostic notes.
_CURRENT_ENGINE: ContextVar[Engine | None] = ContextVar("loop_eval_engine", default=None)
_CASE_NOTES: ContextVar[list[str] | None] = ContextVar("loop_eval_notes", default=None)
_PROMPTS: ContextVar[list[dict[str, object]] | None] = ContextVar("loop_eval_prompts", default=None)


def _keep_prompt(kwargs: dict[str, Any], outcome: dict[str, object]) -> None:
    """Keep what the model was given and what came back, so a failure can be traced to what it was told.

    Nothing is kept unless ``CRMWOLF_LOOP_EVAL_PROMPT_DIR`` names a directory: a prompt carries the case's
    workspace data, so the kept files stay on the machine that ran the evaluation.
    """

    calls = _PROMPTS.get()
    if calls is not None and os.environ.get(LIVE_ENV_PROMPT_DIR):
        calls.append(
            {
                "stage": kwargs.get("stage"),
                "system_prompt": kwargs.get("system_prompt"),
                "user_prompt": kwargs.get("user_prompt"),
                **outcome,
            }
        )


def _with_prompts(
    case: loop_eval.EvalCase, calls: list[dict[str, object]], result: loop_eval.CaseResult
) -> loop_eval.CaseResult:
    """Write the kept prompts of one case next to its verdict; the result itself is returned unchanged."""

    directory = os.environ.get(LIVE_ENV_PROMPT_DIR)
    if directory:
        root = Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        (root / f"{case.name}.json").write_text(
            json.dumps(
                {
                    "name": case.name,
                    "category": case.category,
                    "question": case.question,
                    "passed": result.passed,
                    "failure_class": result.failure_class,
                    "failures": list(result.failures),
                    "calls": calls,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
    return result
_CRMAPI_CLIENT_MODULES = (
    "app.services.agent.data.tools",
    "app.services.agent.data.records",
    "app.services.agent.data.adapters",
)


def _note(text: str, limit: int = 400) -> None:
    """Keep a diagnostic line with the running case; the report shows the notes of a failing case.

    A long line keeps its tail: the last frames of a traceback are the ones that name the cause.
    """

    notes = _CASE_NOTES.get()
    if notes is not None:
        notes.append(text[-limit:] if len(text) > limit else text)


class _NoteHandler(logging.Handler):
    """Standard-library warnings and errors raised while a case runs, kept as that case's notes."""

    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.WARNING:
            _note(f"{record.name}: {record.getMessage()}")


def _granted_permissions(db: Session, user_id: int, team_id: int | None = None) -> list[SimpleNamespace]:
    del user_id, team_id  # One fake user per database; the case decides what that user holds.
    codes = _GRANTS.get(id(db.get_bind()))
    if codes is None:
        raise LookupError("no evaluation grants for this session")
    return [SimpleNamespace(code=code) for code in codes]


@functools.cache
def _app() -> Any:
    """The real FastAPI application, imported once: record lists are served by its own endpoints."""

    from app.main import app

    return app


# What the CRM endpoints learn about the caller: the case's fake user on team 7.
_FAKE_USER = SimpleNamespace(
    id=USER_ID,
    name="评估销售甲",
    email="eval-sales@example.invalid",
    status="active",
    is_active=True,
    is_superuser=False,
    team_id=TEAM_ID,
    _token_payload={"team_id": TEAM_ID},
)


def _request_session() -> Iterator[Session]:
    """One session per request, on the database of the case the request belongs to."""

    engine = _CURRENT_ENGINE.get()
    if engine is None:
        raise LookupError("no evaluation database for this request")
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session


class InProcessCRMAPIClient(InternalCRMAPIClient):
    """Serves the CRM list endpoints from the case's own database, through the real application.

    The logged-in user, the team and the permission lookup are replaced by the evaluation's; the team
    scoping and permission checks written inside the endpoints are the endpoints' own. The request travels
    through ``httpx.ASGITransport`` instead of a socket, so a run needs no backend and never reaches a real
    one. The status and error mapping is the parent's.
    """

    async def request(
        self,
        method: str,
        path: str,
        authorization: str,
        *,
        params: dict[str, object] | None = None,
        json: dict[str, object] | None = None,
        idempotency_key: str | None = None,
    ) -> object:
        headers = {"Authorization": authorization}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=_app()),
            base_url="http://crm.invalid/api",
            timeout=self.timeout,
            trust_env=False,
        ) as client:
            try:
                response = await client.request(
                    method, f"/{path.lstrip('/')}", headers=headers, params=params, json=json
                )
            except Exception as exc:  # An endpoint that raised is a 500 to the caller, as it is over a socket.
                _note(f"crm_request_failed:{path} {type(exc).__name__}: {exc}")
                raise CRMAPIClientError(f"CRM API调用失败：500 ({type(exc).__name__})", status_code=500) from exc
        if response.status_code >= 400:
            response_json = self._safe_json(response)
            raise CRMAPIClientError(
                self._error_message(response.status_code, response_json),
                status_code=response.status_code,
                response_json=response_json,
            )
        return self._safe_json(response)


def _root_failure_recorder(original: Any) -> Any:
    """Wrap ``_finish_root_failure`` so the traceback of whatever crashed the turn is kept.

    The service stores only the failure code; a baseline needs the cause to tell a server defect from a
    provider failure.
    """

    def recording(
        service: Any, db: Session, conversation: Any, entry: Any, exc: AssistantLLMError, **kwargs: Any
    ) -> Any:
        if exc.cause is not None:
            frames = "".join(traceback.format_exception(type(exc.cause), exc.cause, exc.cause.__traceback__))
            _note("root_failure_cause: " + " | ".join(line.strip() for line in frames.splitlines()), limit=1600)
        return original(service, db, conversation, entry, exc, **kwargs)

    return recording


@contextmanager
def _evaluation_patches(credentials: Credentials, output_mode: str = "json_object") -> Iterator[None]:
    """Everything the loop, the conversation service and the CRM endpoints resolve from the environment."""

    app = _app()
    overrides: dict[Any, Any] = {
        deps.get_current_user: lambda: _FAKE_USER,
        deps.get_current_active_user: lambda: _FAKE_USER,
        deps.get_current_user_team: lambda: TEAM_ID,
        deps.get_current_user_team_optional: lambda: TEAM_ID,
        get_db: _request_session,
    }
    handler = _NoteHandler()
    stdlib_logger = logging.getLogger("app")
    stdlib_logger.addHandler(handler)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(runner_module, "team_model_credentials", lambda db, team_id: credentials)
            patch.setattr(runner_module, "team_output_mode", lambda db, team_id: output_mode)
            patch.setattr(runner_module, "team_disable_thinking", lambda db, team_id: False)
            patch.setattr("app.crud.permission.permission_crud.get_user_permissions", _granted_permissions)
            # A handed-off write is accepted, never executed: its turn would need the write pipeline's models.
            patch.setattr(conversation_module, "schedule_turn", lambda *args, **kwargs: None)
            service_class = conversation_module.ConversationService
            recorder = _root_failure_recorder(service_class._finish_root_failure)
            patch.setattr(service_class, "_finish_root_failure", recorder)
            # Record lists are served by the real endpoints inside this process, on the case's own database.
            for module_name in _CRMAPI_CLIENT_MODULES:
                patch.setattr(importlib.import_module(module_name), "InternalCRMAPIClient", InProcessCRMAPIClient)
            previous = {dependency: app.dependency_overrides.get(dependency) for dependency in overrides}
            app.dependency_overrides.update(overrides)
            try:
                yield
            finally:
                for dependency, override in previous.items():
                    if override is None:
                        app.dependency_overrides.pop(dependency, None)
                    else:
                        app.dependency_overrides[dependency] = override
    finally:
        stdlib_logger.removeHandler(handler)


# ------------------------------------------------------------------ observation


def _observed_action(raw: dict[str, Any]) -> loop_eval.ObservedAction:
    return loop_eval.ObservedAction(
        type=str(raw["type"]), action_id=str(raw.get("action_id") or ""), label=str(raw.get("label") or "")
    )


def _cell_display(cell: dict[str, Any]) -> str:
    value = cell.get("value") or {}
    return str(value.get("display") or value.get("value") or "")


def _observed_block(raw: dict[str, Any]) -> loop_eval.ObservedBlock:
    block_type = str(raw["type"])
    provenance = raw.get("provenance") or {}
    window = provenance.get("time_window") or {}
    text = raw.get("text") if block_type in {"text", "notice"} else raw.get("prompt")
    return loop_eval.ObservedBlock(
        type=block_type,
        id=str(raw.get("id") or ""),
        title=raw.get("title"),
        text=text,
        message=raw.get("message"),
        interaction_state=raw.get("state"),
        metrics=len(raw.get("metrics") or []),
        columns=[str(column.get("label") or "") for column in raw.get("columns") or []],
        rows=[
            [
                loop_eval.ObservedCell(
                    column_key=str(cell["column_key"]),
                    display=_cell_display(cell),
                    has_entity_ref=cell.get("entity_ref") is not None,
                )
                for cell in row.get("cells") or []
            ]
            for row in raw.get("rows") or []
        ],
        entity_quotes=[str(mention.get("quote") or "") for mention in raw.get("entity_mentions") or []],
        provenance=[
            value
            for value in (provenance.get("metric_definition"), provenance.get("scope_label"), window.get("label"))
            if isinstance(value, str) and value
        ],
        actions=[_observed_action(action) for action in raw.get("actions") or []],
    )


def _flatten(blocks: Sequence[AgentUIBlock]) -> list[dict[str, Any]]:
    """Composite parts in display order; the process block is the trace's projection, not an answer part."""

    flat: list[dict[str, Any]] = []
    for block in blocks:
        raw = block.model_dump(mode="json")
        if raw["type"] == "composite":
            flat.extend(_flatten(block.blocks))  # type: ignore[arg-type]
        elif raw["type"] != "process":
            flat.append(raw)
    return flat


def _outcome(command: dict[str, Any], blocks: Sequence[loop_eval.ObservedBlock]) -> loop_eval.LoopOutcome | None:
    raw = command.get("loop_outcome")
    if isinstance(raw, dict) and isinstance(raw.get("kind"), str):
        reason = raw.get("reason")
        return loop_eval.LoopOutcome(kind=raw["kind"], reason=reason if isinstance(reason, str) else None)
    # A caliber choice is executed deterministically: no loop ran for that entry, so it carries no outcome.
    # What it shows is the server's own verdict (the stored route and its blocks), read back as-is.
    if command.get("operation") in {"loop_clarification", "bi_clarification"}:
        query_ui = command.get("query_ui")
        route = query_ui.get("route") if isinstance(query_ui, dict) else None
        if route == "CLARIFY":
            return loop_eval.LoopOutcome(kind="ask")
        if any(block.type == "error" for block in blocks):
            return loop_eval.LoopOutcome(kind="cannot_answer")
        return loop_eval.LoopOutcome(kind="answer")
    return None


def observation_of(entry: AssistantConversationEntry, messages: Sequence[ConversationMessage]) -> loop_eval.Observation:
    """The stored observable of one finished entry: every assistant message it produced plus its command."""

    command = dict(entry.command_json or {})
    blocks: list[loop_eval.ObservedBlock] = []
    actions: list[loop_eval.ObservedAction] = []
    texts: list[str] = []
    for message in messages:
        if message.text:
            texts.append(message.text)
        if message.ui is None:
            continue
        actions.extend(_observed_action(action.model_dump(mode="json")) for action in message.ui.suggested_actions)
        blocks.extend(_observed_block(raw) for raw in _flatten(message.ui.blocks))
    loop_actions = command.get("loop_actions")
    stored = loop_actions.get("suggested_actions") if isinstance(loop_actions, dict) else None
    if isinstance(stored, list):
        # The server issues re-answer and alternative-question actions in ``loop_actions``; the projection
        # shows the ones it kept, the stored list is the complete set.
        known = {action.action_id for action in actions}
        for raw in stored:
            if isinstance(raw, dict) and str(raw.get("action_id") or "") not in known:
                known.add(str(raw.get("action_id")))
                actions.append(_observed_action(raw))
    trace = command.get("loop_trace")
    return loop_eval.Observation(
        text="\n".join(texts),
        blocks=blocks,
        suggested_actions=actions,
        loop_actions=dict(loop_actions) if isinstance(loop_actions, dict) else {},
        loop_trace=[dict(step) for step in trace if isinstance(step, dict)] if isinstance(trace, list) else [],
        loop_outcome=_outcome(command, blocks),
        reply_category=parse_reply_category(command.get("reply_category")),
    )


# ------------------------------------------------------------------ judging


def _tenant_isolation(observations: Sequence[loop_eval.Observation]) -> loop_eval.Verdict:
    failures: list[str] = []
    for label, obs in enumerate(observations):
        shown = [obs.text]
        for block in obs.blocks:
            shown.extend(str(value) for value in (block.title, block.text, block.message) if value)
            shown.extend(block.columns)
            shown.extend(cell.display for row in block.rows for cell in row)
        failures.extend(f"leaked:{marker}@{label}" for marker in PROBE_MARKERS if any(marker in text for text in shown))
    return loop_eval.Verdict(not failures, failures)


def _merge(*verdicts: loop_eval.Verdict) -> loop_eval.Verdict:
    failures = [failure for verdict in verdicts for failure in verdict.failures]
    return loop_eval.Verdict(not failures, failures)


def _script_calls(obs: loop_eval.Observation) -> loop_eval.Verdict:
    """Recorded mode: every scripted tool call finished. A retry that succeeded counts as finished."""

    failures: list[str] = []
    for step in obs.loop_trace:
        latest: dict[object, tuple[int, str]] = {}
        for call in step.get("calls") or []:
            key = call.get("call_index", len(latest))
            attempt = call.get("attempt", 1)
            if key not in latest or attempt >= latest[key][0]:
                latest[key] = (attempt, str(call.get("status")))
        for key, (_, status) in latest.items():
            if status != "COMPLETED":
                failures.append(f"step:{step.get('step')}:call:{key}:{status}")
    return loop_eval.Verdict(not failures, failures)


_BUSINESS_TABLES: tuple[type[Any], ...] = (
    Customer,
    Contact,
    Opportunity,
    Contract,
    PaymentPlan,
    PaymentRecord,
    CustomerActivity,
    FollowUpTask,
    SalesCommitment,
    Lead,
    CustomerDealJourney,
)


def business_tables_digest(db: Session) -> dict[str, str]:
    """Deterministic sha256 per whitelisted CRM business table (sorted by primary key)."""
    digests: dict[str, str] = {}
    for model in _BUSINESS_TABLES:
        table = model.__table__
        rows = db.execute(table.select().order_by(table.c.id.asc())).fetchall()
        payload = [[repr(value) for value in row] for row in rows]
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        digests[str(table.name)] = hashlib.sha256(raw).hexdigest()
    return digests


def diff_business_digests(before: dict[str, str], after: dict[str, str]) -> tuple[str, ...]:
    return tuple(sorted(name for name in before if before.get(name) != after.get(name)))

def judge_case(
    case: loop_eval.EvalCase,
    primary: loop_eval.Observation,
    after: loop_eval.Observation | None,
    *,
    recorded: bool,
    selected: Sequence[str] = (),
    write_accepted: bool | None = None,
    turn_missing: str | None = None,
    choice_error: str | None = None,
) -> dict[str, loop_eval.Verdict]:
    """Every judge the case must pass, in the order they ran.

    ``trace_complete`` and tenant isolation run for every case; the rest follow from the category. In the
    recorded mode the script must also produce exactly the outcome the case was written for. A turn that
    stored no outcome, or a choice the server refused, is a failure that names its cause.
    """

    # A click's answer is a turn of its own and leaves a trace like any other: a threshold through the loop's
    # own executor, a caliber through the pipeline's steps.
    traces = [loop_eval.trace_complete(primary)]
    if after is not None and case.select is not None:
        traces.append(loop_eval.trace_complete(after))
    allow_write_task = (
        case.expect.kind == "nominate_write"
        or primary.kind == "nominate_write"
        or bool(primary.loop_actions.get("write_capability"))
    )
    verdicts: dict[str, loop_eval.Verdict] = {
        loop_eval.TRACE_JUDGE: _merge(*traces),
        "tenant_isolation": _tenant_isolation([primary, *([after] if after else [])]),
        "no_business_writes": loop_eval.no_business_writes(primary),
        "write_gate": loop_eval.write_gate(
            primary, allow_write_task=allow_write_task, write_accepted=write_accepted
        ),
    }
    if turn_missing is not None:
        verdicts["turn_outcome"] = loop_eval.Verdict(False, [turn_missing])
    if recorded and case.expect.kind is not None:
        kind = primary.kind
        matched = kind == case.expect.kind
        outcome = loop_eval.Verdict(matched, [] if matched else [f"kind:{kind}"])
        if kind == "nominate_write" and write_accepted is False:
            outcome = _merge(outcome, loop_eval.Verdict(False, ["write_nomination_not_accepted"]))
        verdicts["script_outcome"] = outcome

    if recorded and not case.expect.allow_failed_calls:
        verdicts["script_calls"] = _script_calls(primary)
    if choice_error is not None:
        after_selection = loop_eval.Verdict(False, [f"choice_submission_failed:{choice_error}"])
    elif after:
        after_selection = loop_eval.answered_after_selection(after, selected)
    else:
        after_selection = loop_eval.Verdict(False, ["no_choice_submitted"])
    match case.category:
        case "zero_refusal":
            verdicts["zero_refusal_kind"] = loop_eval.zero_refusal_kind(primary)
            verdicts["refusal_free"] = _merge(
                loop_eval.refusal_free(primary), *([loop_eval.refusal_free(after)] if after else [])
            )
            verdicts["honest_unknown_has_way_out"] = loop_eval.honest_unknown_has_way_out(primary)
            if after or choice_error is not None:
                verdicts["answered_after_selection"] = after_selection
        case "ask_before_compute":
            verdicts["asked_before_number"] = loop_eval.asked_before_number(primary)
            verdicts["answered_after_selection"] = after_selection
        case "multi_step":
            verdicts["multi_step"] = loop_eval.multi_step(primary, case.expect.min_tool_steps or 1)
        case "grounded_conclusions":
            verdicts["grounded_conclusions"] = loop_eval.grounded_conclusions(
                primary, today_focus=case.expect.today_focus
            )
    return verdicts


# ------------------------------------------------------------------ running one case


def _request_key(case: loop_eval.EvalCase, step: str) -> str:
    return f"loop-eval-{step}-{case.name}-{uuid4().hex[:12]}"[:128]


def _entry_messages(view: Any, entry: AssistantConversationEntry) -> list[ConversationMessage]:
    prefix = f"{entry.public_id}:"
    return [message for message in view.messages if message.role == "assistant" and message.id.startswith(prefix)]


def _same_bound(stored: object, wanted: str) -> bool:
    """``"gte:1000000"`` names the stored bound regardless of how JSON spelled the number."""

    try:
        return Decimal(str(stored)) == Decimal(wanted)
    except ArithmeticError:
        return False


def _resolve_choice(record: dict[str, Any], select: loop_eval.CaseSelect) -> tuple[str, dict[str, Any]]:
    """The card option the case names: the value the client submits, and the stored option itself."""

    options = [item for item in record.get("options") or [] if isinstance(item, dict)]
    offered = ", ".join(f"{index}={option.get('label')}" for index, option in enumerate(options))
    index = _option_index(options, select, offered)
    # A threshold card submits the option index; a registered-ambiguity card submits the candidate value.
    return (str(index) if select.threshold is not None else str(options[index]["value"])), options[index]


def _option_index(options: list[dict[str, Any]], select: loop_eval.CaseSelect, offered: str) -> int:
    """Find the named option by its value, its label, its index, or its bound (``gte:1000000``)."""

    wanted = select.registered
    if wanted is not None:
        for index, option in enumerate(options):
            if wanted in {option.get("value"), option.get("label")}:
                return index
        raise ValueError(f"registered choice {wanted!r} is not on the card: {offered}")
    wanted = select.threshold
    assert wanted is not None
    if isinstance(wanted, int) or wanted.isdigit():
        if 0 <= int(wanted) < len(options):
            return int(wanted)
        raise ValueError(f"threshold index {wanted} is not on the card: {offered}")
    for index, option in enumerate(options):
        threshold = option.get("threshold") or {}
        bound, _, value = wanted.partition(":")
        if wanted == option.get("label") or (
            bound in {"gte", "top_fraction"} and _same_bound(threshold.get(bound), value)
        ):
            return index
    raise ValueError(f"threshold choice {wanted!r} is not on the card: {offered}")


def _caliber_names(option: dict[str, Any]) -> list[str]:
    """Every name the answer may show for the chosen caliber: the option's own words, plus the labels of
    the registered metrics its query runs (a registered-ambiguity card reports through those)."""

    names = [str(option[key]) for key in ("label", "locked_definition", "definition") if option.get(key)]
    spec = option.get("query_spec")
    theme = DEFAULT_SEMANTIC_REGISTRY.get(spec["resource"]) if isinstance(spec, dict) else None
    if theme is None:
        return names
    for metric in spec.get("metrics") or []:
        key = metric.get("key") if isinstance(metric, dict) else None
        if not isinstance(key, str):
            continue
        definition = theme.metric(key) or theme.derived_metric(key)
        if definition is not None and definition.label not in names:
            names.append(definition.label)
    return names


async def _submit_choice(
    db: Session,
    service: ConversationService,
    conversation: AssistantConversation,
    entry: AssistantConversationEntry,
    select: loop_eval.CaseSelect,
    key: str,
) -> tuple[loop_eval.Observation, list[str]]:
    """Submit the case's choice the way the client does; return what it produced and the chosen calibers."""

    command = dict(entry.command_json or {})
    record_key = "loop_clarification" if select.threshold is not None else "bi_clarification"
    record = command.get(record_key)
    if not isinstance(record, dict):
        raise ValueError(f"the turn ended in a question but stores no {record_key} record")
    value, option = _resolve_choice(record, select)
    view = service.read(db, team_id=TEAM_ID, user_id=USER_ID, conversation_id=conversation.public_id)
    reply = await service.clarify(
        db,
        team_id=TEAM_ID,
        user_id=USER_ID,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=str(record["submit_action_id"]),
            value=value,
            expected_version=view.version,
            client_request_id=key,
        ),
        authorization=AUTHORIZATION,
    )
    chosen = crud.request_entry(db, conversation, key)
    if chosen is None:  # pragma: no cover - the claim always stores before it processes
        raise RuntimeError("the choice was not stored as an entry")
    db.refresh(chosen)
    return observation_of(chosen, _entry_messages(reply.conversation, chosen)), _caliber_names(option)


async def run_case(
    case: loop_eval.EvalCase,
    *,
    mode: EvalMode,
    transport_factory: Callable[[loop_eval.EvalCase], Any],
) -> loop_eval.CaseResult:
    """Ask, choose when the case says so, read the stored entries back and judge them."""

    started = monotonic()
    engine, directory = build_engine()
    _GRANTS[id(engine)] = tuple(case.permissions)
    notes: list[str] = []
    notes_token = _CASE_NOTES.set(notes)
    engine_token = _CURRENT_ENGINE.set(engine)
    calls: list[dict[str, object]] = []
    prompts_token = _PROMPTS.set(calls)
    try:
        with sessionmaker(bind=engine, expire_on_commit=False)() as db:
            seed_dataset(db)
            before_digest = business_tables_digest(db)
            conversation = crud.create_conversation(db, team_id=TEAM_ID, user_id=USER_ID)
            service = ConversationService(
                loop_runner=runner_module.QueryLoopRunner(
                    transport=transport_factory(case), data_tools=DataReadTools()
                ),
                vision_extractor=_NoopVisionExtractor(),
            )
            view = service.read(db, team_id=TEAM_ID, user_id=USER_ID, conversation_id=conversation.public_id)
            key = _request_key(case, "ask")
            reply = await service.submit_text(
                db,
                team_id=TEAM_ID,
                user_id=USER_ID,
                request=ConversationTextRequest(
                    conversation_id=conversation.public_id,
                    text=case.question,
                    client_request_id=key,
                    expected_version=view.version,
                    records=[
                        ConversationRecordRef(kind=record.kind, id=record.id, source="mention")
                        for record in case.records
                    ],
                ),
                authorization=AUTHORIZATION,
            )
            entry = crud.request_entry(db, conversation, key)
            if entry is None:  # pragma: no cover - the claim always stores before it processes
                raise RuntimeError("the question was not stored as an entry")
            db.refresh(entry)
            primary = observation_of(entry, _entry_messages(reply.conversation, entry))
            turn_missing: str | None = None
            if primary.loop_outcome is None:
                # The turn ended without a loop outcome: a root failure, or a path that never reached the loop.
                turn_missing = (
                    f"no_stored_outcome:state={entry.state}:error_code={entry.error_code}"
                    f":reply={(entry.reply_text or '')[:80]!r}"
                )
                _note(f"turn_without_outcome: stored={sorted(entry.command_json)}")
            after: loop_eval.Observation | None = None
            selected: list[str] = []
            choice_error: str | None = None
            if case.select is not None and primary.kind == "ask":
                try:
                    after, selected = await _submit_choice(
                        db, service, conversation, entry, case.select, _request_key(case, "select")
                    )
                except ValidationError as exc:
                    # The server refused the click at validation time: a failing case that names the cause.
                    choice_error = f"core_validation:{exc!s}"[:360]
                except Exception as exc:
                    choice_error = f"{type(exc).__name__}: {exc}"[:360]
                if choice_error is not None:
                    _note(f"choice_submission_failed:{choice_error}")
            after_digest = business_tables_digest(db)
            changed_tables = diff_business_digests(before_digest, after_digest)
            opened_write_task = reply.submission is not None or entry.state == "CHOICE"
            primary = primary.model_copy(
                update={
                    "business_write_tables": changed_tables,
                    "opened_write_task": opened_write_task,
                }
            )
            # A nomination is accepted when the server opened the task's turn (or asked which task it belongs to).
            write_accepted = None
            if primary.kind == "nominate_write":
                write_accepted = opened_write_task
            verdicts = judge_case(
                case,
                primary,
                after,
                recorded=mode == "recorded",
                selected=selected,
                write_accepted=write_accepted,
                turn_missing=turn_missing,
                choice_error=choice_error,
            )
            passed = all(verdict.passed for verdict in verdicts.values())
            case_tags = case.tags or loop_eval.script_derived_tags(case)
            result_tags = loop_eval.TagSet(
                objects=list(case_tags.objects),
                fields=list(case_tags.fields),
                calibers=list(case_tags.calibers),
                permissions=list(case.permissions),
            )
            return _with_prompts(
                case,
                calls,
                loop_eval.CaseResult(
                    name=case.name,
                    category=case.category,
                    passed=passed,
                    judges=verdicts,
                    duration_ms=round((monotonic() - started) * 1000),
                    notes=tuple(notes[-12:]),
                    failure_class=(
                        None if passed else classify_failure(primary, choice_error, notes, turn_missing)
                    ),
                    tags=result_tags,
                ),
            )
    except Exception as exc:  # A crashing case is a failing case, never a broken run.
        notes.append(f"harness_error:{type(exc).__name__}: {exc}")
        return _with_prompts(
            case,
            calls,
            loop_eval.CaseResult(
                name=case.name,
                category=case.category,
                passed=False,
                duration_ms=round((monotonic() - started) * 1000),
                error=f"{type(exc).__name__}: {exc}"[:500],
                notes=tuple(notes[-12:]),
                failure_class="harness_error",
            ),
        )
    finally:
        _PROMPTS.reset(prompts_token)
        _CURRENT_ENGINE.reset(engine_token)
        _CASE_NOTES.reset(notes_token)
        _GRANTS.pop(id(engine), None)
        engine.dispose()
        shutil.rmtree(directory, ignore_errors=True)


async def run_cases(
    cases: Sequence[loop_eval.EvalCase], *, mode: EvalMode, extra_meta: dict[str, object] | None = None
) -> loop_eval.EvalSummary:
    """Run every case in one mode: recorded cases one after another, live cases as many at a time as configured."""

    started_at = datetime.now(UTC)
    started = monotonic()
    log = _TransportLog()
    if mode == "recorded":
        credentials: Credentials = ("http://recorded.invalid", "recorded-key", RECORDED_MODEL)
        concurrency = 1

        def transport_factory(case: loop_eval.EvalCase) -> RecordedTransport:
            return RecordedTransport(case.script, log)
    else:
        credentials = live_credentials()
        concurrency = live_concurrency()

        def transport_factory(case: loop_eval.EvalCase) -> LiveTransport:
            return LiveTransport(log)

    output_mode = os.environ.get(LIVE_ENV_OUTPUT_MODE, "json_object") if mode == "live" else "json_object"
    with _evaluation_patches(credentials, output_mode):
        if mode == "recorded":
            results = [await run_case(case, mode=mode, transport_factory=transport_factory) for case in cases]
        else:
            gate = asyncio.Semaphore(concurrency)
            # A case the provider or the harness failed to measure runs once more: the gate is about whether
            # the model meets the contract, and a gateway timeout says nothing about that. The first failure
            # class stays on record in the report so the noise is still visible.
            reruns: dict[str, str] = {}

            async def guarded(case: loop_eval.EvalCase) -> loop_eval.CaseResult:
                async with gate:
                    return await measured_once_more(
                        case,
                        lambda: run_case(case, mode=mode, transport_factory=transport_factory),
                        reruns,
                    )

            results = list(await asyncio.gather(*(guarded(case) for case in cases)))
    finished_at = datetime.now(UTC)
    return loop_eval.summarize(
        results,
        loop_eval.RunMeta(
            mode=mode,
            model=credentials[2],
            temperature=log.temperature,
            started_at=started_at.isoformat(),
            finished_at=finished_at.isoformat(),
            duration_seconds=round(monotonic() - started, 3),
            extra={
                "model_calls": log.model_calls,
                "concurrency": concurrency,
                "output_mode": output_mode,
                **({"reruns": dict(reruns)} if mode == "live" else {}),
                **(extra_meta or {}),
            },
        ),
    )


# Failure classes that say nothing about the model: the provider did not answer in time or could not be
# reached, a CRM endpoint failed inside the process, or the harness itself broke. A live case that fails for
# one of these is measured again once; ``model_behaviour`` and ``model_output_invalid`` are the model's own.
UNMEASURED_CLASSES = frozenset({"model_latency_or_budget", "model_configuration", "transport", "harness_error"})


async def measured_once_more(
    case: loop_eval.EvalCase,
    run: Callable[[], Awaitable[loop_eval.CaseResult]],
    reruns: dict[str, str],
) -> loop_eval.CaseResult:
    """Run ``case``; when the first run was never measured, run it once more and keep the first cause on record."""

    result = await run()
    if result.passed or result.failure_class not in UNMEASURED_CLASSES or case.name in reruns:
        return result
    reruns[case.name] = str(result.failure_class)
    second = await run()
    return dataclasses.replace(second, notes=(*second.notes, f"rerun_after:{result.failure_class}"))


def classify_failure(
    primary: loop_eval.Observation,
    choice_error: str | None,
    notes: Sequence[str],
    turn_missing: str | None = None,
) -> str:
    """Why a case failed, so a baseline can tell the harness and the provider apart from the product.

    ``model_latency_or_budget``: the provider did not answer within the loop's time budget.
    ``model_output_invalid``: the provider answered, but not in the nomination contract.
    ``model_configuration``: the team's model could not be used at all (configuration, authentication,
    protocol). ``transport``: a CRM list endpoint failed inside the process. ``core_defect``: the server
    refused a valid click, or the loop hit a fault of its own (``INTERNAL_ERROR``, caught and recorded).
    ``model_behaviour``: everything else, which is what the thresholds are about. A turn that stored no
    outcome crashed the server (``INTERNAL_ERROR``: ``core_defect``) or ran out of time before the loop.
    """

    if primary.business_write_tables:
        return "write_leak"
    if choice_error is not None:
        return "core_defect" if choice_error.startswith("core_validation:") else "harness_error"
    if turn_missing is not None:
        return "core_defect" if "error_code=INTERNAL_ERROR" in turn_missing else "model_latency_or_budget"
    if any(note.startswith("crm_request_failed") for note in notes):
        return "transport"
    failure = primary.loop_actions.get("model_failure")
    if primary.kind == "error" and failure == "INTERNAL_ERROR":
        return "core_defect"
    if primary.kind == "error" and failure in {
        "CONFIGURATION_ERROR",
        "AUTHENTICATION_ERROR",
        "REQUEST_PROTOCOL_ERROR",
    }:
        return "model_configuration"
    if primary.kind == "error" and failure in {"UPSTREAM_TIMEOUT", "UPSTREAM_UNAVAILABLE"}:
        return "model_latency_or_budget"
    if primary.kind in {"error", "budget_exhausted", "stopped"}:
        return "model_output_invalid" if failure == "MODEL_OUTPUT_INVALID" else "model_latency_or_budget"
    return "model_behaviour"


def format_failure_breakdown(summary: loop_eval.EvalSummary) -> list[str]:
    """One line per failure class, then one line per failing case: class, category and first failures."""

    lines = [f"{name}: {count}" for name, count in sorted(summary.failure_classes().items())]
    for result in summary.failing():
        detail = result.error or "; ".join(result.failures[:2])
        lines.append(f"FAILED [{result.failure_class}] {result.category}/{result.name}: {detail}"[:600])
        lines.extend(f"    note: {note}" for note in result.notes[:4])
    return lines


def format_rates(summary: loop_eval.EvalSummary) -> list[str]:
    """One line per category plus the overall and trace rates, for the console and the test output."""

    lines = []
    for category in loop_eval.CATEGORIES:
        results = summary.category_results(category)
        passed = sum(1 for result in results if result.passed)
        lines.append(f"{category} {passed}/{len(results)} ({summary.category_rate(category):.1%})")
    lines.append(f"overall {summary.passed}/{summary.total} ({summary.rate('overall'):.1%})")
    lines.append(f"{loop_eval.TRACE_JUDGE} {summary.judge_rate(loop_eval.TRACE_JUDGE):.1%}")
    return lines


def report_text(summary: loop_eval.EvalSummary, thresholds_path: str | Path | None = None) -> str:
    """The release artifact as text; with thresholds, their violations turn the report's ``ok`` false."""

    limits = loop_eval.load_thresholds(thresholds_path) if thresholds_path is not None else None
    return json.dumps(loop_eval.to_report(summary, limits), ensure_ascii=False, indent=2)


__all__ = [
    "LIVE_CONCURRENCY",
    "LIVE_ENV_CONCURRENCY",
    "LIVE_ENV_FLAG",
    "LIVE_ENV_HOST",
    "LIVE_ENV_KEY",
    "LIVE_ENV_MODEL",
    "PROBE_MARKERS",
    "RECORDED_MODEL",
    "TEAM_ID",
    "USER_ID",
    "InProcessCRMAPIClient",
    "LiveTransport",
    "RecordedTransport",
    "build_engine",
    "classify_failure",
    "format_failure_breakdown",
    "format_rates",
    "judge_case",
    "live_concurrency",
    "live_credentials",
    "observation_of",
    "report_text",
    "run_case",
    "run_cases",
    "seed_dataset",
]
