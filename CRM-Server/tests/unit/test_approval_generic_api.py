"""Task A6 / M-3\uFF1A通用审批 API 端点单元测试。

覆盖\uFF1A
- POST /v1/approvals/INVOICE/{id}/submit —— 发票提交审批 → 200 + status=PENDING
- POST /v1/approvals/UNKNOWN/1/submit —— 非法 entity_type → 400
- POST /v1/approvals/INVOICE/{id}/approve —— 发票审批通过 → 200 + D3 端点回写
  reviewer_id / review_comment\uFF08不扩适配器签名\uFF0C端点直接补两字段\uFF09
- POST /v1/approvals/INVOICE/{id}/approve 非当前节点角色 → 403
- POST /v1/approvals/bulk-approve —— 逐条独立事务\uFF0C部分成功汇总
- GET  /v1/approvals/INVOICE/{id}/detail —— 返回审批实例
- POST /v1/approvals/INVOICE/{id}/cancel —— 仅提交人可撤回

提交/撤回按业务类型校验自身权限码\uFF08invoice:submit / invoice:withdraw / payment:submit\uFF09\u3002
审批只校验冻结的当前节点审批人\uFF0C提交人是审批人时同样可审批\u3002
"""
from datetime import date, timedelta
from app.utils.time import business_now
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.api import approvals as approvals_api
from app.api.approvals import router as approvals_router
from app.constants.approval_phase import ApprovalPhase
from app.constants.business_types import BusinessType
from app.core import deps
from app.core.database import Base
from app.crud.approval import approval_crud
from app.models.approval import (
    Approval,
    ApprovalFlow,
    ApprovalNode,
    ApprovalParticipant,
    ApprovalParticipantKind,
    ApprovalRecord,
    ApprovalStatus,
)
from app.models.contract import Contract
from app.models.customer import Customer, CustomerMember, CustomerProduct
from app.models.customer_legacy_source_progress import CustomerLegacySourceProgress
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceType,
    InvoiceReissueApplication,
    InvoiceReissueApplicationStatus,
)
from app.models.opportunity import Opportunity
from app.models.outbound_notification_job import (
    OutboundNotificationEventType,
    OutboundNotificationJob,
)
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentRecord
from app.models.permission import Permission
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus
from app.models.user_role import UserRole


# SQLite 把 BigInteger 编译为 INTEGER,确保 BigInteger 主键在 SQLite 上能自增。
# 仅作用于 sqlite 方言,不影响 MySQL 真实引擎。
@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


# ---------- DB fixtures ---------------------------------------------------

@pytest.fixture(scope="function")
def db_session():
    """内存 SQLite\uFF0C仅创建本测试需要的表\uFF08避免触发全模型级联建表\uFF09。

    用 StaticPool 共享同一 in-memory 连接\uFF0C跨线程\uFF08FastAPI 请求与 fixture
    setup 在不同线程\uFF09也能见同样表。否则 :memory: 默认按连接隔离\uFF0CTestClient
    请求里的 db session 会进入空库导致 "no such table"。
    """
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        UserRole.__table__,
        Permission.__table__,
        RolePermission.__table__,
        Customer.__table__, CustomerProduct.__table__,
        CustomerLegacySourceProgress.__table__,
        CustomerMember.__table__,
        Opportunity.__table__,
        Contract.__table__,
        InvoiceApplication.__table__,
        InvoiceReissueApplication.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        ApprovalFlow.__table__,
        Approval.__table__,
        ApprovalNode.__table__,
        ApprovalParticipant.__table__,
        ApprovalRecord.__table__,
        OutboundNotificationJob.__table__,
    ]
    renamed_indexes = []
    for table in tables:
        for index in table.indexes:
            if index.name:
                renamed_indexes.append((index, index.name))
                index.name = f"{table.name}_{index.name}"
    try:
        Base.metadata.create_all(engine, tables=tables)
    finally:
        for index, original_name in renamed_indexes:
            index.name = original_name
    # Keep schema inspection on the session's connection. With StaticPool,
    # inspecting the engine checks out the same DBAPI connection and rolls
    # back an in-flight approval when that inspection connection is closed.
    connection = engine.connect()
    Session = sessionmaker(bind=connection)
    session = Session()
    yield session
    session.close()
    connection.close()
    engine.dispose()


@pytest.fixture(autouse=True)
def _noop_outbound_notification_kick(monkeypatch):
    """TestClient 有事件循环\uFF0C不能让 worker 真的去打飞书。"""
    monkeypatch.setattr(
        "app.services.outbound_notification_job_service.OutboundNotificationJobService.kick",
        lambda self, request: None,
    )


@pytest.fixture(scope="function")
def app(db_session):
    """构造只挂 approvals router 的最小 FastAPI app\uFF0C依赖全部覆盖到 db_session。"""
    app_ = FastAPI()
    app_.include_router(approvals_router)

    app_.dependency_overrides[deps.get_db] = lambda: db_session
    app_.dependency_overrides[deps.get_current_active_user] = lambda: _current_user_stub()
    app_.dependency_overrides[deps.get_current_user_team] = lambda: 1
    yield app_
    app_.dependency_overrides.clear()


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture
def current_user_rec(db_session):
    """真实写入一条 ACTIVE 用户\uFF0C供 approve 端点的 current_user.id\uFF08int\uFF09使用。"""
    u = User(
        email="finance@example.com",
        name="财务张",
        status=UserStatus.ACTIVE,
    )
    db_session.add(u)
    db_session.commit()
    return u


def _current_user_stub():
    """轻量 user stub —— 端点只用 .id / .name / .status。"""
    class _U:
        id = 1
        name = "财务张"
        status = "active"
    return _U()


# ---------- 种子 fixtures --------------------------------------------------

@pytest.fixture
def seed_invoice_flow_with_finance_node(db_session, seed_finance_role_and_link):
    """INVOICE 类型审批流程 + 1 个 FINANCE 节点。"""
    flow = ApprovalFlow(
        team_id=1,
        flow_name="发票审批",
        flow_code="INVOICE_FLOW",
        business_type=BusinessType.INVOICE,
        is_active=1,
    )
    db_session.add(flow)
    db_session.flush()
    node = ApprovalNode(
        team_id=1,
        flow_id=flow.id,
        node_name="财务审批",
        node_code="FINANCE",
        node_order=1,
        approver_roles=[13],
    )
    db_session.add(node)
    db_session.commit()
    return flow, node


@pytest.fixture
def seed_finance_role_and_link(db_session, current_user_rec):
    """创建 FINANCE 角色并把 current_user 关联到 team_id=1\uFF0C授予发票提交/撤回权限。"""
    role = Role(id=13, team_id=1, name="财务", template_key="finance")
    db_session.add(role)
    db_session.flush()
    db_session.add(UserRole(user_id=current_user_rec.id, role_id=role.id, team_id=1))
    db_session.commit()
    _grant_perm_code(db_session, role, "invoice:submit", resource="invoice", action="submit", scope=None)
    _grant_perm_code(db_session, role, "invoice:withdraw", resource="invoice", action="withdraw", scope=None)
    return role


def _grant_perm_code(db, role, code, *, resource="x", action="approve", scope="own"):
    """给角色授予一个权限码\uFF08建 Permission + RolePermission 行\uFF09。

    permission_crud.get_user_permissions 通过 UserRole -> RolePermission -> Permission
    联表取用户权限码\uFF0C所以必须同时建 Permission 行与 RolePermission 关联。
    """
    perm = Permission(name=code, code=code, resource=resource, action=action, scope=scope)
    db.add(perm)
    db.flush()
    db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.commit()
    return perm


@pytest.fixture
def seed_customer(db_session):
    """发票所属客户\uFF1A负责人是提交人\uFF0C无关用户默认不可见。"""
    customer = Customer(
        team_id=1,
        account_name="测试公司",
        city="北京",
        creator_id="1",
        owner_id="1",
    )
    db_session.add(customer)
    db_session.commit()
    return customer


@pytest.fixture
def seed_invoice_draft(db_session, current_user_rec, seed_customer):
    """一条 DRAFT 发票申请\uFF0Capplicant=当前用户。"""
    inv = InvoiceApplication(
        team_id=1,
        application_number="INV-2026-001",
        customer_id=seed_customer.id,
        contract_id=1,
        opportunity_id=1,
        payment_plan_id=1,
        invoice_amount=Decimal("5000"),
        invoice_type=InvoiceType.VAT_NORMAL,
        status=InvoiceApplicationStatus.DRAFT,
        applicant_id=str(current_user_rec.id),
        invoice_title_type="COMPANY",
        invoice_title_text="测试公司",
        invoice_taxpayer_id="91110000XXXXXXX",
    )
    db_session.add(inv)
    db_session.commit()
    return inv


@pytest.fixture
def seed_invoice_draft_other_submitter(db_session, seed_customer):
    """一条 DRAFT 发票申请\uFF0Capplicant=他人\uFF08非 current_user\uFF09—— 用于非自审用例。

    applicant_id 用数字字符串\uFF08"9999"\uFF09以兼容通知层 int(submitter_id) 转换\uFF1B
    与 current_user.id\uFF08=1\uFF09不同即可触发"非自审"路径。
    """
    inv = InvoiceApplication(
        team_id=1,
        application_number="INV-2026-OTHER",
        customer_id=seed_customer.id,
        contract_id=1,
        opportunity_id=1,
        payment_plan_id=1,
        invoice_amount=Decimal("5000"),
        invoice_type=InvoiceType.VAT_NORMAL,
        status=InvoiceApplicationStatus.DRAFT,
        applicant_id="9999",
        invoice_title_type="COMPANY",
        invoice_title_text="测试公司",
        invoice_taxpayer_id="91110000XXXXXXX",
    )
    db_session.add(inv)
    db_session.commit()
    return inv


# ---------- PAYMENT fixtures(M-3) ---------------------------------------

@pytest.fixture
def seed_payment_flow_with_director_node(db_session):
    """PAYMENT 类型审批流程 + 1 个 SALES_DIRECTOR 节点。"""
    flow = ApprovalFlow(
        team_id=1,
        flow_name="回款审批",
        flow_code="PAYMENT_FLOW",
        business_type=BusinessType.PAYMENT,
        is_active=1,
    )
    db_session.add(flow)
    db_session.flush()
    node = ApprovalNode(
        team_id=1,
        flow_id=flow.id,
        node_name="销售总监审批",
        node_code="SALES_DIRECTOR",
        node_order=1,
        approver_roles=[11],
    )
    db_session.add(node)
    db_session.commit()
    return flow, node


@pytest.fixture
def seed_sales_director_role_and_link(db_session, current_user_rec):
    """创建 SALES_DIRECTOR 角色并把 current_user 关联到 team_id=1\uFF0C仅授予 payment:submit\u3002"""
    role = Role(id=11, team_id=1, name="销售总监", template_key="sales_director")
    db_session.add(role)
    db_session.flush()
    db_session.add(UserRole(user_id=current_user_rec.id, role_id=role.id, team_id=1))
    db_session.commit()
    _grant_perm_code(db_session, role, "payment:submit", resource="payment", action="submit", scope=None)
    return role


@pytest.fixture
def seed_payment_plan(db_session, seed_customer):
    """Payment approval uses a real customer -> opportunity -> contract -> plan chain."""
    opportunity = Opportunity(
        team_id=1,
        opportunity_number="OPP-PAYMENT",
        opportunity_name="Payment approval opportunity",
        customer_id=seed_customer.id,
        total_amount=Decimal("5000"),
        user_count=1,
        unit_price=Decimal("5000"),
        license_type="PERPETUAL",
        purchase_type="NEW",
        expected_closing_date=date(2026, 7, 1),
        owner_id="1",
        creator_id="1",
    )
    db_session.add(opportunity)
    db_session.flush()
    contract = Contract(
        team_id=1,
        contract_number="CON-PAYMENT",
        contract_name="Payment approval contract",
        customer_id=seed_customer.id,
        opportunity_id=opportunity.id,
        user_count=1,
        total_amount=Decimal("5000"),
        license_type="PERPETUAL",
        standard_unit_price=Decimal("5000"),
        owner_id="1",
        creator_id="1",
    )
    db_session.add(contract)
    db_session.flush()
    plan = PaymentPlan(
        id=1,
        team_id=1,
        contract_id=contract.id,
        plan_number="PLAN-PAYMENT",
        stage_name="Full payment",
        planned_amount=Decimal("5000"),
        due_date=date(2026, 7, 1),
    )
    db_session.add(plan)
    db_session.commit()
    return plan


@pytest.fixture
def seed_payment_record_self(db_session, current_user_rec, seed_payment_plan):
    """一条 PENDING 回款登记\uFF0Ccreator=当前用户\uFF08自审场景\uFF09。"""
    pr = PaymentRecord(
        team_id=1,
        record_number="PAY-2026-SELF",
        payment_plan_id=seed_payment_plan.id,
        actual_amount=Decimal("5000"),
        payment_date=date(2026, 7, 1),
        creator_id=str(current_user_rec.id),
        creator_name="财务张",
        confirmation_status=PaymentConfirmationStatus.PENDING,
    )
    db_session.add(pr)
    db_session.commit()
    return pr


@pytest.fixture
def seed_payment_record_other(db_session, seed_payment_plan):
    """一条 PENDING 回款登记\uFF0Ccreator=他人\uFF08非自审场景\uFF09。"""
    pr = PaymentRecord(
        team_id=1,
        record_number="PAY-2026-OTHER",
        payment_plan_id=seed_payment_plan.id,
        actual_amount=Decimal("5000"),
        payment_date=date(2026, 7, 1),
        creator_id="other_user",
        creator_name="他人",
        confirmation_status=PaymentConfirmationStatus.PENDING,
    )
    db_session.add(pr)
    db_session.commit()
    return pr


# ---------- Step 1: submit invoice approval + invalid entity_type ----------

def test_submit_invoice_approval(client, seed_invoice_draft, seed_invoice_flow_with_finance_node):
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "PENDING"
    assert "approval_id" in body
    assert seed_invoice_draft.approval_phase == ApprovalPhase.PENDING_REVIEW


def test_invalid_entity_type_rejected(client):
    r = client.post("/v1/approvals/UNKNOWN/1/submit", json={"comment": ""})
    assert r.status_code in (400, 422)


# ---------- approve: D3 端点回写 reviewer_id / review_comment --------------

def test_approve_invoice_writes_reviewer_via_endpoint(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
    seed_finance_role_and_link, current_user_rec,
):
    # 先提交
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    approval_id = r.json()["approval_id"]

    # 取提交后的 updated_time 做乐观锁
    ap = db_session.query(Approval).filter(Approval.id == approval_id).one()
    updated_time = ap.updated_time

    # 审批通过 —— 端点回写 reviewer_id / review_comment
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/approve",
        json={
            "action": "APPROVE",
            "comment": "同意开票",
            "updated_time": updated_time.isoformat() if updated_time else None,
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "APPROVED"

    # 验证 D3 端点回写:发票 reviewer_id / review_comment 已写
    db_session.expire_all()
    inv = db_session.query(InvoiceApplication).filter(
        InvoiceApplication.id == seed_invoice_draft.id
    ).one()
    assert inv.reviewer_id == str(current_user_rec.id)
    assert inv.review_comment == "同意开票"


def test_approve_rejects_non_participant(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
    seed_finance_role_and_link,
):
    """拥有财务角色，但未被选为审批人时仍返回 403。"""
    other_finance = User(email="other-finance@example.com", name="另一财务")
    db_session.add(other_finance)
    db_session.flush()
    db_session.add(UserRole(user_id=other_finance.id, role_id=seed_finance_role_and_link.id, team_id=1))
    _, node = seed_invoice_flow_with_finance_node
    node.approver_roles = []
    node.approver_users = [{"role_id": seed_finance_role_and_link.id, "user_id": other_finance.id}]
    db_session.commit()

    response = client.post(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit", json={"comment": "请审批"})
    assert response.status_code == 200, response.text
    approval = db_session.get(Approval, response.json()["approval_id"])

    response = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/approve",
        json={"action": "APPROVE", "comment": "同意", "updated_time": approval.updated_time.isoformat()},
    )
    assert response.status_code == 403, response.text


# ---------- cancel: 仅提交人可撤回 ----------------------------------------

def test_cancel_by_submitter(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    # submitter = current_user(applicant_id = current_user.id)
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text

    r = client.post(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/cancel")
    assert r.status_code == 200, r.text
    assert "撤回" in r.json()["message"]


# ---------- detail ---------------------------------------------------------

def test_detail_returns_approval(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node, monkeypatch,
):
    monkeypatch.setattr(approval_crud, "_batch_entity_summaries", lambda db, approvals, team_id: {})
    monkeypatch.setattr(approvals_api, "_build_approval_entity_detail", lambda approval, db, **kwargs: {})

    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    approval_id = r.json()["approval_id"]

    r = client.get(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/detail")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["id"] == approval_id
    assert body["status"] == "PENDING"


def test_issued_invoice_detail_serializes_issue_timestamp(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    response = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert response.status_code == 200, response.text
    issued_time = business_now().replace(microsecond=0)
    seed_invoice_draft.issued_time = issued_time
    db_session.commit()

    response = client.get(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/detail")

    assert response.status_code == 200, response.text
    assert response.json()["issued_time"] == issued_time.isoformat()


@pytest.fixture
def seed_invoice_reissue_approval(
    db_session, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    original = seed_invoice_draft
    original.invoice_bank_name = "原开户银行"
    original.invoice_bank_account = "0000123400"
    original.invoice_address = " 原开票地址 "
    original.invoice_phone = None
    original.status = InvoiceApplicationStatus.ISSUED
    flow, node = seed_invoice_flow_with_finance_node
    flow.business_type = BusinessType.INVOICE_REISSUE
    reissue = InvoiceReissueApplication(
        team_id=1,
        application_number="INVR-2026-002",
        original_invoice_application_id=original.id,
        applicant_id=original.applicant_id,
        reason="再次更正开票信息",
        status=InvoiceReissueApplicationStatus.PENDING_REVIEW,
        invoice_type=InvoiceType.VAT_SPECIAL,
        invoice_title_type="PERSONAL",
        invoice_title_text="当前重开抬头",
        invoice_taxpayer_id="CURRENT-TAX-ID",
        invoice_address="当前地址",
        invoice_phone="010-00000000",
        invoice_bank_name="当前开户银行",
        invoice_bank_account="0000987600",
        invoice_amount=Decimal("4321.09"),
    )
    db_session.add(reissue)
    db_session.flush()
    approval = Approval(
        team_id=1,
        business_type=BusinessType.INVOICE_REISSUE,
        business_id=reissue.id,
        flow_id=flow.id,
        current_node_id=node.id,
        nodes_snapshot=[{
            "node_id": node.id,
            "node_name": node.node_name,
            "node_code": node.node_code,
            "node_type": node.node_type,
            "user_ids": [1],
        }],
        submitter_id=original.applicant_id,
        status=ApprovalStatus.PENDING,
    )
    db_session.add(approval)
    db_session.flush()
    db_session.add(ApprovalParticipant(
        approval_id=approval.id, node_id=node.id, node_name=node.node_name,
        user_id=1, kind=ApprovalParticipantKind.APPROVER, team_id=1,
    ))
    db_session.commit()
    return reissue


def test_reissue_detail_compares_initial_invoice_not_previous_reissue(
    db_session, client, seed_invoice_draft, seed_invoice_reissue_approval,
):
    original = seed_invoice_draft
    current = seed_invoice_reissue_approval
    db_session.add(InvoiceReissueApplication(
        team_id=1,
        application_number="INVR-2026-001",
        original_invoice_application_id=original.id,
        applicant_id=original.applicant_id,
        reason="首次更正开票信息",
        status=InvoiceReissueApplicationStatus.COMPLETED,
        invoice_type=InvoiceType.VAT_SPECIAL,
        invoice_title_type="PERSONAL",
        invoice_title_text="上次重开抬头",
        invoice_taxpayer_id="PREVIOUS-TAX-ID",
        invoice_amount=Decimal("4500.50"),
        new_invoice_file_path="invoices/previous.pdf",
        completed_time=business_now() - timedelta(days=1),
        created_time=business_now() - timedelta(days=2),
    ))
    db_session.commit()

    response = client.get(f"/v1/approvals/INVOICE_REISSUE/{current.id}/detail")

    assert response.status_code == 200, response.text
    body = response.json()
    detail = body["entity_detail"]
    assert body["application_number"] == current.application_number
    assert body["entity_name"] == "当前重开抬头"
    assert body["entity_amount"] == 4321.09
    assert detail["invoice_title_type"] == "PERSONAL"
    assert detail["invoice_amount"] == 4321.09
    assert detail["reason"] == "再次更正开票信息"
    assert detail["original_invoice_application_number"] == original.application_number
    assert detail["original_invoice"] == {
        "invoice_type": InvoiceType.VAT_NORMAL,
        "invoice_title_type": "COMPANY",
        "invoice_title_text": "测试公司",
        "invoice_taxpayer_id": "91110000XXXXXXX",
        "invoice_address": " 原开票地址 ",
        "invoice_phone": None,
        "invoice_bank_name": "原开户银行",
        "invoice_bank_account": "0000123400",
        "invoice_amount": 5000.0,
    }


@pytest.mark.parametrize("original_state", ["other_team", "missing"])
def test_reissue_detail_hides_unavailable_original_without_losing_current_billing(
    db_session, client, seed_invoice_draft, seed_invoice_reissue_approval, original_state,
):
    reissue = seed_invoice_reissue_approval
    if original_state == "other_team":
        seed_invoice_draft.team_id = 2
    else:
        reissue.original_invoice_application_id = 999999
    db_session.commit()

    response = client.get(f"/v1/approvals/INVOICE_REISSUE/{reissue.id}/detail")

    assert response.status_code == 200, response.text
    body = response.json()
    detail = body["entity_detail"]
    assert detail["original_invoice"] is None
    assert detail["original_invoice_application_number"] is None
    assert body["customer_info"] is None
    assert detail["invoice_title_text"] == "当前重开抬头"
    assert detail["invoice_amount"] == 4321.09
    assert detail["reason"] == "再次更正开票信息"
    assert body["application_number"] == "INVR-2026-002"


def test_entity_detail_exposes_subject_drilldown_ids(db_session, seed_payment_record_self):
    """审批详情需返回主体下钻所需的关联合同/商机标识，前端据此打开只读主体详情。"""
    plan = db_session.get(PaymentPlan, seed_payment_record_self.payment_plan_id)
    contract = db_session.get(Contract, plan.contract_id)
    opportunity = db_session.get(Opportunity, contract.opportunity_id)

    payment_detail = approvals_api._build_approval_entity_detail_unsafe(
        Approval(team_id=1, business_type=BusinessType.PAYMENT, business_id=seed_payment_record_self.id),
        db_session,
    )
    assert payment_detail["contract_id"] == contract.id
    assert payment_detail["opportunity_public_id"] == opportunity.public_id

    contract_detail = approvals_api._build_approval_entity_detail_unsafe(
        Approval(team_id=1, business_type=BusinessType.CONTRACT, business_id=contract.id),
        db_session,
    )
    assert contract_detail["opportunity_public_id"] == opportunity.public_id

    opportunity_detail = approvals_api._build_approval_entity_detail_unsafe(
        Approval(team_id=1, business_type=BusinessType.OPPORTUNITY, business_id=opportunity.id),
        db_session,
    )
    assert opportunity_detail["opportunity_public_id"] == opportunity.public_id
    assert opportunity_detail["opportunity_number"] == "OPP-PAYMENT"
    assert opportunity_detail["product_name"] is None



def test_detail_forbidden_for_unrelated_user(
    app, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text

    class OtherUser:
        id = 2
        name = "无关用户"
        status = "active"

    # 无关用户没有 customer:view:all / 客户成员身份 / 客户负责人身份
    app.dependency_overrides[deps.get_current_active_user] = lambda: OtherUser()

    r = client.get(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/detail")
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "您没有权限查看该审批详情"


def test_file_returns_invoice_attachment_for_submitter(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node, tmp_path, monkeypatch,
):
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text

    file_path = tmp_path / "invoice.pdf"
    file_path.write_bytes(b"%PDF-1.4\ncrm wolf invoice\n")
    seed_invoice_draft.invoice_file_path = "invoices/1/1/invoice.pdf"
    seed_invoice_draft.invoice_number = "FP-2026-001"
    db_session.commit()
    monkeypatch.setattr(
        approvals_api.file_storage_service,
        "get_full_path",
        lambda relative_path: str(file_path),
    )

    r = client.get(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/file")

    assert r.status_code == 200, r.text
    assert r.content == b"%PDF-1.4\ncrm wolf invoice\n"
    assert r.headers["content-type"] == "application/pdf"
    assert "inline" in r.headers["content-disposition"]
    assert "FP-2026-001.pdf" in r.headers["content-disposition"]


def test_file_forbidden_for_unrelated_user(
    app, client, seed_invoice_draft, seed_invoice_flow_with_finance_node, tmp_path, monkeypatch,
):
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text

    file_path = tmp_path / "invoice.pdf"
    file_path.write_bytes(b"%PDF-1.4\ncrm wolf invoice\n")
    seed_invoice_draft.invoice_file_path = "invoices/1/1/invoice.pdf"
    monkeypatch.setattr(
        approvals_api.file_storage_service,
        "get_full_path",
        lambda relative_path: str(file_path),
    )

    class OtherUser:
        id = 2
        name = "无关用户"
        status = "active"

    # 无关用户没有 customer:view:all / 客户成员身份 / 客户负责人身份
    app.dependency_overrides[deps.get_current_active_user] = lambda: OtherUser()

    r = client.get(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/file")

    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "您没有权限查看该审批详情"


def test_detail_not_found(client):
    r = client.get("/v1/approvals/INVOICE/999999/detail")
    assert r.status_code == 404, r.text


# ---------- remind: 提交人手动催办当前节点审批人 ---------------------------

def test_remind_pending_approval_by_submitter_sends_notification(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
    seed_finance_role_and_link, current_user_rec,
):
    """提交人可对自己提交的待审批单据催办当前节点审批人。"""
    flow, node = seed_invoice_flow_with_finance_node
    approval = Approval(
        team_id=1,
        business_type=BusinessType.INVOICE,
        business_id=seed_invoice_draft.id,
        flow_id=flow.id,
        current_node_id=node.id,
        nodes_snapshot=[{
            "node_id": node.id,
            "node_name": node.node_name,
            "node_code": node.node_code,
            "node_type": node.node_type,
            "user_ids": [current_user_rec.id],
        }],
        status=ApprovalStatus.PENDING,
        submitter_id=str(current_user_rec.id),
        submitter_name=current_user_rec.name,
    )
    db_session.add(approval)
    db_session.flush()
    db_session.add(ApprovalParticipant(
        approval_id=approval.id, node_id=node.id, node_name=node.node_name,
        user_id=current_user_rec.id, kind=ApprovalParticipantKind.APPROVER, team_id=1,
    ))
    db_session.commit()

    r = client.post(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/remind")

    assert r.status_code == 200, r.text
    assert r.json()["message"] == "已发送催办通知"
    jobs = db_session.query(OutboundNotificationJob).all()
    assert len(jobs) == 1
    assert jobs[0].event_type == OutboundNotificationEventType.APPROVAL_REMINDER
    assert jobs[0].recipient_user_ids == [current_user_rec.id]


# ---------- E6 bulk-approve: 逐条独立事务 + 部分成功汇总 -------------------

def test_bulk_approve_partial_success(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
    seed_finance_role_and_link, current_user_rec,
):
    """逐条独立事务\uFF1A一条成功 + 一条不存在汇总失败。"""
    # 第 1 条:提交一份发票
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    ap = db_session.query(Approval).filter(
        Approval.business_id == seed_invoice_draft.id,
        Approval.business_type == BusinessType.INVOICE,
    ).one()
    updated_time = ap.updated_time

    # 第 2 条 ID 不存在 —— 应计入 failed
    r = client.post(
        "/v1/approvals/bulk-approve",
        json={
            "entity_type": "INVOICE",
            "ids": [seed_invoice_draft.id, 888888],
            "action": "APPROVE",
            "comment": "批量通过",
            "updated_times": {
                str(seed_invoice_draft.id): updated_time.isoformat() if updated_time else "",
            },
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success_count"] == 1
    assert len(body["failed"]) == 1
    assert body["failed"][0]["id"] == 888888


def test_bulk_approve_invalid_entity_type(client):
    r = client.post(
        "/v1/approvals/bulk-approve",
        json={"entity_type": "UNKNOWN", "ids": [1], "action": "APPROVE", "comment": ""},
    )
    assert r.status_code == 400


def test_bulk_approve_optimistic_lock_conflict(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
    seed_finance_role_and_link, current_user_rec,
):
    """E6 乐观锁冲突\uFF1A审批已被他人处理 → failed reason='已被他人处理'。

    构造一条 INVOICE 审批\uFF0C先由"他人"直接 approve\uFF08updated_time 变化、status=APPROVED\uFF09\uFF0C
    再用旧的 updated_time 调 bulk-approve → approval_crud.approve 检测 updated_time 不匹配\uFF0C
    raise ValueError("审批已被其他用户处理") → bulk 端点映射 reason="已被他人处理"。
    """
    from app.crud.approval import approval_crud
    from app.models.approval import ApprovalAction as _AA
    from app.schemas.approval import ApprovalActionRequest as _AAR

    # 1. 提交发票审批
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    ap = db_session.query(Approval).filter(
        Approval.business_id == seed_invoice_draft.id,
        Approval.business_type == BusinessType.INVOICE,
    ).one()
    original_updated_time = ap.updated_time

    # 2. 模拟"他人先审了":直接 approve(status=APPROVED)
    req_other = _AAR(
        action=_AA.APPROVE, comment="他人先审了",
        updated_time=original_updated_time,
    )
    approval_crud.approve(
        db_session, ap, req_other,
        approver_id="1", approver_name="他人",
    )
    db_session.refresh(ap)
    assert ap.status == ApprovalStatus.APPROVED

    # SQLite 秒级精度下 onupdate 可能不产生新时间戳；显式推进时间戳，
    # 保证 bulk-approve 传入的旧值与当前值不匹配。
    ap.updated_time = original_updated_time + timedelta(seconds=1)
    db_session.commit()
    db_session.refresh(ap)
    assert ap.updated_time != original_updated_time

    # 3. bulk-approve 仍用旧的 updated_time → 乐观锁冲突 → reason="已被他人处理"
    r = client.post(
        "/v1/approvals/bulk-approve",
        json={
            "entity_type": "INVOICE",
            "ids": [seed_invoice_draft.id],
            "action": "APPROVE",
            "comment": "批量通过",
            "updated_times": {
                str(seed_invoice_draft.id): (
                    original_updated_time.isoformat()
                    if original_updated_time else ""
                ),
            },
        },
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["success_count"] == 0
    assert len(body["failed"]) == 1
    assert body["failed"][0]["id"] == seed_invoice_draft.id
    assert body["failed"][0]["reason"] == "已被他人处理"


# ---------- 提交/撤回权限 + 提交人即审批人 ------------------------------------

def _revoke_perm_code(db, code):
    perm = db.query(Permission).filter(Permission.code == code).one()
    db.query(RolePermission).filter(RolePermission.permission_id == perm.id).delete()
    db.commit()


def test_submit_invoice_without_submit_perm_403(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    _revoke_perm_code(db_session, "invoice:submit")
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "缺少权限: invoice:submit"


def test_cancel_invoice_without_withdraw_perm_403(
    db_session, client, seed_invoice_draft, seed_invoice_flow_with_finance_node,
):
    r = client.post(
        f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    _revoke_perm_code(db_session, "invoice:withdraw")

    r = client.post(f"/v1/approvals/INVOICE/{seed_invoice_draft.id}/cancel")
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "缺少权限: invoice:withdraw"


def test_submit_payment_without_submit_perm_403(
    db_session, client, seed_payment_record_self,
    seed_payment_flow_with_director_node, seed_sales_director_role_and_link,
):
    _revoke_perm_code(db_session, "payment:submit")
    r = client.post(
        f"/v1/approvals/PAYMENT/{seed_payment_record_self.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "缺少权限: payment:submit"


def test_submitter_who_is_current_approver_can_approve_payment(
    db_session, client, seed_payment_record_self,
    seed_payment_flow_with_director_node, seed_sales_director_role_and_link,
):
    """审批只看冻结的审批人: 提交人恰好是当前节点审批人时无需额外权限。"""
    r = client.post(
        f"/v1/approvals/PAYMENT/{seed_payment_record_self.id}/submit",
        json={"comment": "请审批"},
    )
    assert r.status_code == 200, r.text
    ap = db_session.query(Approval).filter(
        Approval.business_id == seed_payment_record_self.id,
        Approval.business_type == BusinessType.PAYMENT,
    ).one()

    r = client.post(
        f"/v1/approvals/PAYMENT/{seed_payment_record_self.id}/approve",
        json={
            "action": "APPROVE",
            "comment": "确认入账",
            "updated_time": ap.updated_time.isoformat() if ap.updated_time else None,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
