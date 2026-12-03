"""Finance data follows finance permissions (CRM-230).

Contracts, payments and invoices are each gated by their own `{module}:view:*` permission plus data
scope; customer visibility never grants access to them.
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
from app.models.payment import PaymentPlan, PaymentPlanStatus, PaymentRecord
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


def _seed_invoice_approval(db_session, application: InvoiceApplication, *, approver_id: int) -> None:
    """Pending invoice approval submitted by user 2 and waiting on `approver_id`."""
    flow = ApprovalFlow(team_id=1, flow_name="发票审批", flow_code="INVOICE_FLOW",
                        business_type=BusinessType.INVOICE, is_active=1)
    db_session.add(flow)
    db_session.flush()
    node = ApprovalNode(team_id=1, flow_id=flow.id, node_name="财务审批", node_code="FINANCE", node_order=1,
                        approver_roles=[13])
    db_session.add(node)
    db_session.flush()
    approval = Approval(
        business_type=BusinessType.INVOICE, business_id=application.id, flow_id=flow.id, team_id=1,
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
    _seed_invoice_approval(db_session, invoice, approver_id=2)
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
    _seed_invoice_approval(db_session, invoice, approver_id=1)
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
