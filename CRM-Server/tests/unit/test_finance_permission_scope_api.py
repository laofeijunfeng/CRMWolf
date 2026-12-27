"""Finance data follows finance permissions (CRM-230), with one read-only exception (CRM-302).

Contracts, payments and invoices are each gated by their own `{module}:view:*` permission plus data
scope; customer visibility never grants access to them. The exception: an active collaborator of the
contract's customer may read that customer's contracts (detail, by opportunity, by customer, change and
revoke history, contract approval detail) but never write them and never read payments or invoices.
"""

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable
from sqlalchemy.types import BigInteger

from app.api.approvals import router as approvals_router
from app.api.contracts import router as contracts_router
from app.api.customers import router as customers_router
from app.api.invoices import invoice_router
from app.api.payments import router as payments_router
from app.constants.business_types import BusinessType
from app.core import deps
from app.models.approval import (
    Approval,
    ApprovalAction,
    ApprovalFlow,
    ApprovalNode,
    ApprovalParticipant,
    ApprovalParticipantKind,
    ApprovalRecord,
    ApprovalStatus,
)
from app.models.contract import Contract
from app.models.contract_change import ContractChangeRequest
from app.models.contract_revoke import ContractRevokeRequest
from app.models.customer import Contact, Customer, CustomerMember, CustomerProduct
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceRedOffset,
    InvoiceReissueApplication,
    InvoiceTitle,
    InvoiceType,
)
from app.models.license_application import LicenseApplication
from app.models.opportunity import Opportunity, OpportunityProductModule
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentPlanStatus, PaymentRecord
from app.models.role import Role
from app.models.user import User, UserStatus
from app.models.user_role import UserRole

CUSTOMER = f"cus_{1:032d}"
OPPORTUNITY = f"opp_{1:032d}"


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        UserRole.__table__,
        Customer.__table__,
        CustomerProduct.__table__,
        CustomerMember.__table__,
        Contact.__table__,
        Opportunity.__table__,
        OpportunityProductModule.__table__,
        Contract.__table__,
        ContractChangeRequest.__table__,
        ContractRevokeRequest.__table__,
        LicenseApplication.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        InvoiceTitle.__table__,
        InvoiceApplication.__table__,
        InvoiceReissueApplication.__table__,
        InvoiceRedOffset.__table__,
        ApprovalFlow.__table__,
        ApprovalNode.__table__,
        Approval.__table__,
        ApprovalRecord.__table__,
        ApprovalParticipant.__table__,
    ]
    with engine.begin() as connection:
        for table in tables:
            connection.execute(CreateTable(table))
    session = sessionmaker(bind=engine)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db_session):
    app = FastAPI()
    app.include_router(contracts_router)
    app.include_router(customers_router)
    app.include_router(payments_router)
    app.include_router(invoice_router, prefix="/v1")
    app.include_router(approvals_router)
    app.dependency_overrides[deps.get_db] = lambda: db_session
    app.dependency_overrides[deps.get_current_user_team] = lambda: 1
    app.dependency_overrides[deps.get_current_active_user] = lambda: SimpleNamespace(
        id=1,
        name="销售张",
        status="active",
        email="sales@example.com",
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


def _grant(monkeypatch, *codes: str) -> None:
    from app.crud.permission import permission_crud

    monkeypatch.setattr(
        permission_crud,
        "get_user_permissions",
        lambda *args, **kwargs: [SimpleNamespace(code=code) for code in codes],
    )


def _seed_graph(db_session, *, owner_id: str) -> None:
    """One customer → opportunity → contract → payment plan, all owned by `owner_id`."""
    for user_id in (1, 2):
        db_session.add(User(id=user_id, email=f"user{user_id}@example.com", name=f"用户{user_id}",
                            status=UserStatus.ACTIVE))
    db_session.add(Customer(
        id=1, team_id=1, public_id=CUSTOMER, account_name="客户", city="上海",
        owner_id=owner_id, creator_id=owner_id,
    ))
    db_session.add(Opportunity(
        id=1, public_id=OPPORTUNITY, team_id=1, opportunity_number="OPP-001", opportunity_name="商机",
        customer_id=1, total_amount=Decimal("1000"), user_count=10, unit_price=Decimal("100"),
        license_type="SUBSCRIPTION", purchase_type="NEW", expected_closing_date=date(2026, 12, 31),
        owner_id=owner_id, creator_id=owner_id,
    ))
    db_session.add(Contract(
        id=1, team_id=1, contract_number="CT-001", contract_name="合同", customer_id=1, opportunity_id=1,
        user_count=10, total_amount=Decimal("1000"), license_type="SUBSCRIPTION",
        standard_unit_price=Decimal("100"), signing_contact_id=1, owner_id=owner_id, creator_id=owner_id,
    ))
    db_session.add(PaymentPlan(
        id=1, team_id=1, contract_id=1, plan_number="PP-001", stage_name="首付款",
        planned_amount=Decimal("1000"), due_date=date(2026, 9, 10), status=PaymentPlanStatus.PENDING,
    ))


def _seed_member(
    db_session, *, user_id: str = "1", access_level: str = "VIEW", is_active: bool = True, team_id: int = 1,
) -> CustomerMember:
    member = CustomerMember(
        team_id=team_id, customer_id=1, user_id=user_id, member_role="PRESALES", access_level=access_level,
        created_by="2", is_active=is_active,
    )
    db_session.add(member)
    return member


def _seed_invoice(db_session, *, number: str, applicant_id: str, amount: str = "300.00") -> InvoiceApplication:
    application = InvoiceApplication(
        team_id=1, application_number=number, customer_id=1, contract_id=1, opportunity_id=1,
        payment_plan_id=1, invoice_amount=Decimal(amount), invoice_type=InvoiceType.VAT_NORMAL,
        status=InvoiceApplicationStatus.ISSUED, applicant_id=applicant_id, invoice_title_id=1,
        invoice_title_type="COMPANY", invoice_title_text="测试抬头", invoice_taxpayer_id="TAX-001",
        created_time=datetime(2026, 8, 10, 9, 0, 0), last_modified_time=datetime(2026, 8, 10, 9, 0, 0),
    )
    db_session.add(application)
    db_session.flush()
    return application


def _seed_approval(
    db_session, *, business_type: BusinessType, business_id: int, flow_code: str, approver_id: int,
) -> None:
    """Pending approval of one document, submitted by user 2 and waiting on `approver_id`."""
    flow = ApprovalFlow(team_id=1, flow_name="审批", flow_code=flow_code, business_type=business_type, is_active=1)
    db_session.add(flow)
    db_session.flush()
    node = ApprovalNode(team_id=1, flow_id=flow.id, node_name="财务审批", node_code="FINANCE", node_order=1,
                        approver_roles=[13])
    db_session.add(node)
    db_session.flush()
    approval = Approval(
        business_type=business_type, business_id=business_id, flow_id=flow.id, team_id=1,
        current_node_id=node.id,
        nodes_snapshot=[{"node_id": node.id, "node_name": node.node_name, "node_code": node.node_code,
                         "node_type": node.node_type, "user_ids": [approver_id]}],
        status=ApprovalStatus.PENDING, submitter_id="2", submitter_name="用户2",
        created_time=datetime(2026, 8, 10, 9, 0, 0), updated_time=datetime(2026, 8, 10, 9, 0, 0),
    )
    db_session.add(approval)
    db_session.flush()
    db_session.add(ApprovalParticipant(approval_id=approval.id, node_id=node.id, node_name=node.node_name,
                                       team_id=1, kind=ApprovalParticipantKind.APPROVER, user_id=approver_id))
    db_session.add(ApprovalRecord(approval_id=approval.id, node_id=node.id, approver_id="2",
                                  approver_name="用户2", action=ApprovalAction.SUBMIT, comment=None, team_id=1))


def test_customer_view_all_without_finance_permissions_cannot_read_any_finance_data(
    client, db_session, monkeypatch,
):
    """验收1: customer:view:all alone never exposes 合同/回款/发票, including direct links."""
    _grant(monkeypatch, "customer:view:all", "opportunity:view:all")
    _seed_graph(db_session, owner_id="2")
    invoice = _seed_invoice(db_session, number="INV-OTHER", applicant_id="2")
    _seed_approval(db_session, business_type=BusinessType.INVOICE, business_id=invoice.id,
                   flow_code="INVOICE_FLOW", approver_id=2)
    db_session.commit()

    finance_reads = [
        "/v1/contracts/",
        "/v1/contracts/chart",
        f"/v1/contracts/opportunity/{OPPORTUNITY}",
        f"/v1/contracts/customer/{CUSTOMER}",
        f"/v1/customers/{CUSTOMER}/contracts",
        f"/v1/customers/{CUSTOMER}/payment-plans",
        "/v1/payments/contracts/1/payment-plans",
        "/v1/payments/payment-plans",
        "/v1/payments/payment-plans/badge-counts",
        f"/v1/customers/{CUSTOMER}/invoices",
        f"/v1/customers/{CUSTOMER}/invoice-titles",
        "/v1/invoice-applications",
        f"/v1/invoice-applications?customer_id={CUSTOMER}",
        f"/v1/invoice-applications/{invoice.id}",
        f"/v1/approvals/INVOICE/{invoice.id}/detail",
    ]
    statuses = {path: client.get(path).status_code for path in finance_reads}
    assert statuses == dict.fromkeys(finance_reads, 403)


def test_invoice_view_own_sees_only_own_applications_even_on_a_visible_customer(
    client, db_session, monkeypatch,
):
    """验收2: invoice:view:own is applicant-scoped; customer visibility adds nothing."""
    _grant(monkeypatch, "customer:view:all", "invoice:view:own")
    _seed_graph(db_session, owner_id="2")
    _seed_invoice(db_session, number="INV-MINE", applicant_id="1")
    _seed_invoice(db_session, number="INV-OTHER", applicant_id="2")
    db_session.commit()

    listed = client.get("/v1/invoice-applications", params={"customer_id": CUSTOMER})
    on_customer = client.get(f"/v1/customers/{CUSTOMER}/invoices")

    assert listed.status_code == 200, listed.text
    assert [item["application_number"] for item in listed.json()["items"]] == ["INV-MINE"]
    assert on_customer.status_code == 200, on_customer.text
    assert [item["application_number"] for item in on_customer.json()] == ["INV-MINE"]


def test_contract_view_own_gets_contract_by_opportunity_only_when_owner(client, db_session, monkeypatch):
    _grant(monkeypatch, "opportunity:view:all", "contract:view:own")
    _seed_graph(db_session, owner_id="2")
    db_session.commit()

    others = client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}")
    assert others.status_code == 200, others.text
    assert others.json() is None

    db_session.query(Contract).filter_by(id=1).update({"owner_id": "1"})
    db_session.commit()
    owned = client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}")
    assert owned.status_code == 200, owned.text
    assert owned.json()["contract_number"] == "CT-001"


def test_payment_plan_invoice_aggregates_follow_invoice_scope(client, db_session, monkeypatch):
    _seed_graph(db_session, owner_id="1")
    _seed_invoice(db_session, number="INV-MINE", applicant_id="1", amount="300.00")
    _seed_invoice(db_session, number="INV-OTHER", applicant_id="2", amount="500.00")
    db_session.commit()
    paths = ["/v1/payments/contracts/1/payment-plans", f"/v1/customers/{CUSTOMER}/payment-plans"]

    def aggregates() -> list[tuple]:
        rows = []
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, f"{path}: {response.text}"
            [plan] = response.json()
            rows.append((plan["is_invoiced"], plan["invoice_count"], plan["invoiced_amount"]))
        return rows

    _grant(monkeypatch, "customer:view:all", "contract:view:all", "payment:view:all")
    assert aggregates() == [(None, None, None)] * 2

    _grant(monkeypatch, "customer:view:all", "contract:view:all", "payment:view:all", "invoice:view:own")
    assert aggregates() == [(True, 1, 300.0)] * 2

    _grant(monkeypatch, "customer:view:all", "contract:view:all", "payment:view:all", "invoice:view:all")
    assert aggregates() == [(True, 2, 800.0)] * 2


def test_finance_approval_participant_reads_detail_without_module_permission(client, db_session, monkeypatch):
    _grant(monkeypatch, "customer:view:all")
    _seed_graph(db_session, owner_id="2")
    invoice = _seed_invoice(db_session, number="INV-OTHER", applicant_id="2")
    _seed_approval(db_session, business_type=BusinessType.INVOICE, business_id=invoice.id,
                   flow_code="INVOICE_FLOW", approver_id=1)
    db_session.commit()

    response = client.get(f"/v1/approvals/INVOICE/{invoice.id}/detail")

    assert response.status_code == 200, response.text


def test_payment_view_own_cannot_list_plans_of_another_owners_contract(client, db_session, monkeypatch):
    _grant(monkeypatch, "contract:view:all", "payment:view:own")
    _seed_graph(db_session, owner_id="2")
    db_session.commit()

    response = client.get("/v1/payments/contracts/1/payment-plans")

    assert response.status_code == 403, response.text


def test_payment_summary_and_plan_invoices_enforce_view_scope(client, db_session, monkeypatch):
    _seed_graph(db_session, owner_id="2")
    _seed_invoice(db_session, number="INV-MINE", applicant_id="1", amount="300.00")
    _seed_invoice(db_session, number="INV-OTHER", applicant_id="2", amount="500.00")
    db_session.commit()

    _grant(monkeypatch, "contract:view:all", "payment:view:own")
    assert client.get("/v1/payments/contracts/1/payment-summary").status_code == 403
    assert client.get("/v1/invoice-applications/payment-plans/1/invoices").status_code == 403

    _grant(monkeypatch, "contract:view:all", "payment:view:all", "invoice:view:own")
    resp = client.get("/v1/invoice-applications/payment-plans/1/invoices")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert [inv["application_number"] for inv in body["invoices"]] == ["INV-MINE"]
    assert body["invoice_count"] == 1
    assert float(body["total_invoiced_amount"]) == 300.0


def test_customer_collaborator_without_contract_permission_reads_contracts_read_only(
    client, db_session, monkeypatch,
):
    """验收 3: a presales collaborator (no contract permission at all) reads the customer's contracts."""
    _grant(monkeypatch, "opportunity:view:all")
    _seed_graph(db_session, owner_id="2")
    _seed_member(db_session)
    stored_fulfillment = {
        "payment_record_count": 3, "invoice_count": 2, "license_count": 1, "pending_payment_plan_count": 4,
    }
    db_session.add(ContractRevokeRequest(
        team_id=1, contract_id=1, creator_id="2", reason="取消采购", approval_phase="approved",
        fulfillment_snapshot_json=stored_fulfillment,
        created_time=datetime(2026, 9, 2), updated_time=datetime(2026, 9, 2),
    ))
    db_session.add(ContractRevokeRequest(
        team_id=1, contract_id=1, creator_id="2", reason="再次取消", approval_phase="pending_review",
        pending_guard="pending", fulfillment_snapshot_json=stored_fulfillment,
        created_time=datetime(2026, 9, 3), updated_time=datetime(2026, 9, 3),
    ))
    db_session.commit()

    by_opportunity = client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}")
    assert by_opportunity.status_code == 200, by_opportunity.text
    assert by_opportunity.json()["contract_number"] == "CT-001"

    detail = client.get("/v1/contracts/1")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["contract_number"] == "CT-001"
    assert body["owner_id"] == "2"
    assert body["financial_snapshot"] is None
    assert body["can_request_change"] is False
    assert body["can_request_revoke"] is False

    assert [item["contract_number"] for item in client.get("/v1/contracts/customer/" + CUSTOMER).json()] == ["CT-001"]
    assert [item["contract_number"] for item in client.get(f"/v1/customers/{CUSTOMER}/contracts").json()] == ["CT-001"]
    for path in ("/v1/contracts/1/changes", "/v1/contracts/1/revokes",
                 "/v1/contracts/1/changes/pending", "/v1/contracts/1/revokes/pending"):
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
    # 撤销记录里的履约快照与合同详情顶层字段同一条口径: 回款、发票笔数置零, 其他笔数照旧
    zeroed_fulfillment = {
        "payment_record_count": 0, "invoice_count": 0, "license_count": 1, "pending_change_count": 0,
        "pending_revoke_count": 0, "pending_payment_plan_count": 0,
    }
    listed_revokes = client.get("/v1/contracts/1/revokes").json()
    assert [item["fulfillment_snapshot"] for item in listed_revokes] == [zeroed_fulfillment, zeroed_fulfillment]
    assert [item["fulfillment_snapshot"] for item in body["revoke_history"]] == [zeroed_fulfillment, zeroed_fulfillment]
    assert body["pending_revoke"]["fulfillment_snapshot"] == zeroed_fulfillment
    assert client.get("/v1/contracts/1/revokes/pending").json()["fulfillment_snapshot"] == zeroed_fulfillment
    assert body["revoke_fulfillment_snapshot"] is None

    # 角色能看全部回款: 回款笔数回来, 发票笔数仍置零
    _grant(monkeypatch, "opportunity:view:all", "payment:view:all")
    payment_only = client.get("/v1/contracts/1").json()
    assert payment_only["revoke_history"][0]["fulfillment_snapshot"] == {
        **zeroed_fulfillment, "payment_record_count": 3, "pending_payment_plan_count": 4,
    }
    assert payment_only["pending_revoke"]["fulfillment_snapshot"]["invoice_count"] == 0

    # 只能看全部发票: 发票笔数回来, 回款笔数置零
    _grant(monkeypatch, "opportunity:view:all", "invoice:view:all")
    invoice_only = client.get("/v1/contracts/1").json()
    assert invoice_only["revoke_history"][0]["fulfillment_snapshot"] == {
        **zeroed_fulfillment, "invoice_count": 2,
    }
    _grant(monkeypatch, "opportunity:view:all")
    # 附件接口放行到业务校验：没上传附件是 404，不是 403
    assert client.get("/v1/contracts/1/file").status_code == 404

    # 写入口与回款/发票不放开
    assert client.put("/v1/contracts/1", json={"contract_name": "改名"}).status_code == 403
    assert client.delete("/v1/contracts/1").status_code == 403
    assert client.post("/v1/approvals/contracts/1/submit", json={}).status_code == 403
    assert client.post("/v1/approvals/CONTRACT/1/submit", json={}).status_code == 403
    assert client.post("/v1/approvals/contracts/1/cancel", json={}).status_code == 403
    change = client.post("/v1/contracts/1/changes", data={"change_payload": '{"new_amount": "900", "reason": "降价"}'})
    assert change.status_code == 400, change.text
    assert "创建人" in change.json()["detail"]
    revoke = client.post("/v1/contracts/1/revokes", data={"revoke_payload": '{"reason": "取消采购"}'})
    assert revoke.status_code == 400, revoke.text
    assert client.get("/v1/payments/contracts/1/payment-plans").status_code == 403
    assert client.get("/v1/payments/contracts/1/payment-summary").status_code == 403
    assert client.get(f"/v1/customers/{CUSTOMER}/payment-plans").status_code == 403


def test_customer_collaborator_with_view_own_reads_other_owners_contract_but_cannot_write(
    client, db_session, monkeypatch,
):
    """验收 1/2/6: sales with `contract:view:own` sees the owner's contract read-only; payments stay owner-scoped."""
    _grant(monkeypatch, "contract:view:own", "contract:edit:own", "contract:delete:own", "payment:view:own")
    _seed_graph(db_session, owner_id="2")
    _seed_member(db_session, access_level="EDIT")
    db_session.commit()

    assert client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}").json()["contract_number"] == "CT-001"
    assert client.get("/v1/contracts/1").status_code == 200
    assert client.put("/v1/contracts/1", json={"contract_name": "改名"}).status_code == 403
    assert client.delete("/v1/contracts/1").status_code == 403
    assert client.get("/v1/payments/contracts/1/payment-plans").status_code == 403
    assert client.get("/v1/payments/contracts/1/payment-summary").status_code == 403

    # 回款按回款权限本身放行（角色有「查看所有回款」就能看），与协作成员身份无关
    _grant(monkeypatch, "contract:view:own", "payment:view:all")
    assert client.get("/v1/payments/contracts/1/payment-plans").status_code == 200


def test_inactive_customer_member_loses_contract_read_access(client, db_session, monkeypatch):
    """验收 5: deactivating the membership restores the previous rule immediately."""
    _seed_graph(db_session, owner_id="2")
    _seed_member(db_session, is_active=False)
    db_session.commit()

    _grant(monkeypatch, "opportunity:view:all")
    assert client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}").status_code == 403
    assert client.get("/v1/contracts/1").status_code == 403
    assert client.get("/v1/contracts/customer/" + CUSTOMER).status_code == 403

    _grant(monkeypatch, "opportunity:view:all", "contract:view:own")
    assert client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}").json() is None
    assert client.get("/v1/contracts/1").status_code == 403


def test_membership_in_another_team_or_customer_does_not_grant_contract_read(client, db_session, monkeypatch):
    _seed_graph(db_session, owner_id="2")
    _seed_member(db_session, team_id=2)
    db_session.add(Customer(id=2, team_id=1, public_id=f"cus_{2:032d}", account_name="别的客户", city="上海",
                            owner_id="2", creator_id="2"))
    other_customer_member = CustomerMember(
        team_id=1, customer_id=2, user_id="1", member_role="PRESALES", access_level="EDIT", created_by="2",
    )
    db_session.add(other_customer_member)
    db_session.commit()

    _grant(monkeypatch, "opportunity:view:all")
    assert client.get("/v1/contracts/1").status_code == 403
    assert client.get(f"/v1/contracts/opportunity/{OPPORTUNITY}").status_code == 403


def test_contract_approval_detail_is_readable_by_customer_collaborator_without_finance_figures(
    client, db_session, monkeypatch,
):
    """合同 / 合同变更 / 合同撤销的审批进度对协作成员只读开放, 但不带出回款、发票数字; 回款、发票审批不开放."""
    _seed_graph(db_session, owner_id="2")
    _seed_member(db_session)
    change = ContractChangeRequest(
        team_id=1, contract_id=1, creator_id="2",
        change_items_json=[{"key": "contract_amount", "old_value": "1000.00", "new_value": "900.00"}],
        reason="降价",
        approval_phase="pending_review", created_time=datetime(2026, 9, 1), updated_time=datetime(2026, 9, 1),
    )
    revoke = ContractRevokeRequest(
        team_id=1, contract_id=1, creator_id="2", reason="取消采购", approval_phase="pending_review",
        fulfillment_snapshot_json={"payment_record_count": 1, "invoice_count": 1, "pending_payment_plan_count": 1},
        created_time=datetime(2026, 9, 2), updated_time=datetime(2026, 9, 2),
    )
    record = PaymentRecord(
        id=1, team_id=1, payment_plan_id=1, record_number="PR-001", actual_amount=Decimal("100"),
        payment_date=date(2026, 9, 20), created_time=datetime(2026, 9, 20), approval_phase="approved",
        confirmation_status=PaymentConfirmationStatus.CONFIRMED, creator_id="2",
    )
    invoice = _seed_invoice(db_session, number="INV-OTHER", applicant_id="2")
    db_session.add_all([change, revoke, record])
    db_session.flush()
    for business_type, business_id, flow_code in (
        (BusinessType.CONTRACT, 1, "CONTRACT_FLOW"),
        (BusinessType.CONTRACT_CHANGE, change.id, "CHANGE_FLOW"),
        (BusinessType.CONTRACT_REVOKE, revoke.id, "REVOKE_FLOW"),
        (BusinessType.PAYMENT, record.id, "PAYMENT_FLOW"),
        (BusinessType.INVOICE, invoice.id, "INVOICE_FLOW"),
    ):
        _seed_approval(db_session, business_type=business_type, business_id=business_id,
                       flow_code=flow_code, approver_id=2)
    db_session.commit()

    _grant(monkeypatch, "opportunity:view:all")
    paths = {
        BusinessType.CONTRACT: "/v1/approvals/CONTRACT/1/detail",
        BusinessType.CONTRACT_CHANGE: f"/v1/approvals/CONTRACT_CHANGE/{change.id}/detail",
        BusinessType.CONTRACT_REVOKE: f"/v1/approvals/CONTRACT_REVOKE/{revoke.id}/detail",
    }
    entity_details = {}
    for business_type, path in paths.items():
        response = client.get(path)
        assert response.status_code == 200, response.text
        entity_details[business_type] = response.json()["entity_detail"]
    assert entity_details[BusinessType.CONTRACT]["contract_number"] == "CT-001"
    assert entity_details[BusinessType.CONTRACT]["payment_status"] is None
    assert entity_details[BusinessType.CONTRACT_CHANGE]["financial_snapshot"] is None
    assert entity_details[BusinessType.CONTRACT_REVOKE]["fulfillment_snapshot"] is None

    # 回款、发票审批不随协作成员身份开放
    assert client.get(f"/v1/approvals/PAYMENT/{record.id}/detail").status_code == 403
    assert client.get(f"/v1/approvals/INVOICE/{invoice.id}/detail").status_code == 403

    # 「查看自己的回款 / 发票」不够: 协作成员不是合同负责人, 数字照旧不给
    _grant(monkeypatch, "opportunity:view:all", "payment:view:own", "invoice:view:own")
    change_detail = client.get(paths[BusinessType.CONTRACT_CHANGE]).json()["entity_detail"]
    assert change_detail["financial_snapshot"] is None

    # 角色本身能看全部回款: 回款数字回来, 发票数字仍按发票权限置零
    _grant(monkeypatch, "opportunity:view:all", "payment:view:all")
    change_detail = client.get(paths[BusinessType.CONTRACT_CHANGE]).json()["entity_detail"]
    assert change_detail["financial_snapshot"] == {
        "paid_amount": "100.00", "invoiced_amount": "0.00", "planned_amount": "1000.00", "floor_amount": "1000.00",
    }
    revoke_detail = client.get(paths[BusinessType.CONTRACT_REVOKE]).json()["entity_detail"]
    assert revoke_detail["fulfillment_snapshot"] == {
        "payment_record_count": 1, "invoice_count": 0, "pending_payment_plan_count": 1,
    }
    contract_detail = client.get("/v1/contracts/1").json()
    assert contract_detail["revoke_fulfillment_snapshot"]["invoice_count"] == 0
    assert contract_detail["revoke_fulfillment_snapshot"]["payment_record_count"] == 1
    assert client.get(paths[BusinessType.CONTRACT]).json()["entity_detail"]["payment_status"] is not None

    # 只能看全部发票: 发票数字回来, 回款数字置零
    _grant(monkeypatch, "opportunity:view:all", "invoice:view:all")
    change_detail = client.get(paths[BusinessType.CONTRACT_CHANGE]).json()["entity_detail"]
    assert change_detail["financial_snapshot"] == {
        "paid_amount": "0.00", "invoiced_amount": "300.00", "planned_amount": "0.00", "floor_amount": "300.00",
    }
    revoke_detail = client.get(paths[BusinessType.CONTRACT_REVOKE]).json()["entity_detail"]
    assert revoke_detail["fulfillment_snapshot"] == {
        "payment_record_count": 0, "invoice_count": 1, "pending_payment_plan_count": 0,
    }
    contract_detail = client.get("/v1/contracts/1").json()
    assert contract_detail["revoke_fulfillment_snapshot"]["invoice_count"] == 1
    assert contract_detail["revoke_fulfillment_snapshot"]["payment_record_count"] == 0
    assert contract_detail["revoke_fulfillment_snapshot"]["pending_payment_plan_count"] == 0
    assert client.get(paths[BusinessType.CONTRACT]).json()["entity_detail"]["payment_status"] is None

    # 停用成员后立刻回到 403
    _grant(monkeypatch, "opportunity:view:all")
    db_session.query(CustomerMember).update({"is_active": False})
    db_session.commit()
    assert client.get(paths[BusinessType.CONTRACT]).status_code == 403
