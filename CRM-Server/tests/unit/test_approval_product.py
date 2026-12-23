"""CRM-303: 审批中心单据所属产品\uff08列表 / 详情 / 导出 / 筛选 / 筛选项\uff09。

覆盖:
- 8 类审批单据的 product_name 解析: 商机自身产品, License 申请快照, 其余沿关联商机取
- 没有产品 / 空快照 / 跨团队数据 -> None
- 统一筛选协议 product_name: in / not_in / is_empty / is_not_empty (值 = 产品 public_id)
- 详情响应与导出行带 product_name, 导出目录含「产品」列
- GET /v1/filter-options/products 只返回当前团队启用中的产品
"""
import json
from datetime import date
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
from app.api.filter_options import router as filter_options_router
from app.constants.business_types import BusinessType
from app.core import deps
from app.core.database import Base
from app.core.list_export.catalogs import APPROVALS_LIST_EXPORT_CATALOG
from app.crud.approval import approval_crud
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
from app.models.contract import Contract, ContractStatus
from app.models.contract_change import ContractChangeRequest
from app.models.contract_revoke import ContractRevokeRequest
from app.models.customer import Customer
from app.models.invoice import (
    InvoiceApplication,
    InvoiceApplicationStatus,
    InvoiceReissueApplication,
    InvoiceType,
)
from app.models.license_application import LicenseApplication
from app.models.opportunity import Opportunity
from app.models.payment import PaymentConfirmationStatus, PaymentPlan, PaymentRecord
from app.models.permission import Permission
from app.models.product import Product
from app.models.role import Role
from app.models.role_permission import RolePermission
from app.models.user import User, UserStatus
from app.models.user_role import UserRole


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture(scope="function")
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    tables = [
        User.__table__,
        Role.__table__,
        Permission.__table__,
        RolePermission.__table__,
        UserRole.__table__,
        Customer.__table__,
        Product.__table__,
        Opportunity.__table__,
        Contract.__table__,
        ContractChangeRequest.__table__,
        ContractRevokeRequest.__table__,
        InvoiceApplication.__table__,
        InvoiceReissueApplication.__table__,
        PaymentPlan.__table__,
        PaymentRecord.__table__,
        LicenseApplication.__table__,
        ApprovalFlow.__table__,
        ApprovalNode.__table__,
        Approval.__table__,
        ApprovalParticipant.__table__,
        ApprovalRecord.__table__,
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
    connection = engine.connect()
    session = sessionmaker(bind=connection)()
    yield session
    session.close()
    connection.close()
    engine.dispose()


@pytest.fixture(scope="function")
def app(db_session):
    app_ = FastAPI()
    app_.include_router(approvals_router)
    app_.include_router(filter_options_router)
    app_.dependency_overrides[deps.get_db] = lambda: db_session
    app_.dependency_overrides[deps.get_current_active_user] = lambda: _current_user_stub()
    app_.dependency_overrides[deps.get_current_user_team] = lambda: 1
    yield app_
    app_.dependency_overrides.clear()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def _current_user_stub():
    class _User:
        id = 1
        name = "审批人"
        status = "active"

    return _User()


class Seeded:
    """One team-1 catalog: Apifox (active), EchoAPI (active), Hifox (inactive); team 2 owns Foobar."""

    def __init__(self):
        self.apifox_public_id = ""
        self.echoapi_public_id = ""
        self.foobar_public_id = ""
        self.ids = {}


def _approval(db, business_type, business_id, node, *, team_id=1):
    approval = Approval(
        business_type=business_type,
        business_id=business_id,
        flow_id=node.flow_id,
        team_id=team_id,
        current_node_id=node.id,
        nodes_snapshot=[{"node_id": node.id, "node_name": node.node_name, "node_code": node.node_code,
                         "node_type": node.node_type, "user_ids": [1]}],
        status=ApprovalStatus.PENDING,
        submitter_id="9",
        submitter_name="申请人",
    )
    db.add(approval)
    db.flush()
    db.add(ApprovalParticipant(
        approval_id=approval.id, node_id=node.id, node_name=node.node_name,
        user_id=1, kind=ApprovalParticipantKind.APPROVER, team_id=team_id,
    ))
    db.add(ApprovalRecord(
        approval_id=approval.id, node_id=node.id, approver_id="9", approver_name="申请人",
        action=ApprovalAction.SUBMIT, team_id=team_id,
    ))
    db.commit()
    return approval


@pytest.fixture
def seeded(db_session):
    db_session.add(User(email="approver@example.com", name="审批人", status=UserStatus.ACTIVE))
    db_session.add(Customer(team_id=1, account_name="测试公司", city="北京", creator_id="1", owner_id="9"))
    products = [
        Product(public_id="prd_apifox", team_id=1, code="APIFOX", name="Apifox", created_by="1", is_active=True),
        Product(public_id="prd_echoapi", team_id=1, code="ECHOAPI", name="EchoAPI", created_by="1", is_active=True),
        Product(public_id="prd_hifox", team_id=1, code="HIFOX", name="Hifox", created_by="1", is_active=False),
        Product(public_id="prd_foobar", team_id=2, code="FOOBAR", name="Foobar", created_by="2", is_active=True),
    ]
    db_session.add_all(products)
    db_session.flush()
    closing = date(2026, 12, 31)
    opportunities = [
        Opportunity(public_id="opp_1", team_id=1, opportunity_number="OPP-1", opportunity_name="商机一",
                    customer_id=1, product_id=products[0].id, total_amount=Decimal("100"), user_count=1,
                    unit_price=Decimal("100"), license_type="SUBSCRIPTION", purchase_type="NEW",
                    expected_closing_date=closing, owner_id="9", creator_id="9"),
        Opportunity(public_id="opp_2", team_id=1, opportunity_number="OPP-2", opportunity_name="商机二",
                    customer_id=1, product_id=None, total_amount=Decimal("100"), user_count=1,
                    unit_price=Decimal("100"), license_type="SUBSCRIPTION", purchase_type="NEW",
                    expected_closing_date=closing, owner_id="9", creator_id="9"),
    ]
    db_session.add_all(opportunities)
    db_session.flush()
    contracts = [
        Contract(team_id=1, contract_number="CT-1", contract_name="合同一", customer_id=1,
                 opportunity_id=opportunities[0].id, user_count=1, total_amount=Decimal("1000"),
                 license_type="SUBSCRIPTION", standard_unit_price=Decimal("1000"),
                 status=ContractStatus.PENDING_REVIEW, owner_id="9", creator_id="9"),
        Contract(team_id=1, contract_number="CT-2", contract_name="合同二", customer_id=1,
                 opportunity_id=opportunities[1].id, user_count=1, total_amount=Decimal("1000"),
                 license_type="SUBSCRIPTION", standard_unit_price=Decimal("1000"),
                 status=ContractStatus.PENDING_REVIEW, owner_id="9", creator_id="9"),
        # 另一团队的合同挂在本团队商机上: 团队过滤必须让它解析不出产品
        Contract(team_id=2, contract_number="CT-3", contract_name="外团队合同", customer_id=1,
                 opportunity_id=opportunities[0].id, user_count=1, total_amount=Decimal("1000"),
                 license_type="SUBSCRIPTION", standard_unit_price=Decimal("1000"),
                 status=ContractStatus.PENDING_REVIEW, owner_id="9", creator_id="9"),
    ]
    db_session.add_all(contracts)
    db_session.flush()
    change = ContractChangeRequest(team_id=1, contract_id=contracts[0].id, creator_id="9",
                                   change_items_json=[{"key": "contract_amount", "old_value": "1000",
                                                       "new_value": "900"}], reason="降价")
    revoke = ContractRevokeRequest(team_id=1, contract_id=contracts[0].id, creator_id="9", reason="撤销",
                                   fulfillment_snapshot_json={})
    db_session.add_all([change, revoke])
    db_session.flush()
    plan = PaymentPlan(team_id=1, contract_id=contracts[0].id, plan_number="PP-1", stage_name="首付款",
                       planned_amount=Decimal("500"), due_date=closing)
    db_session.add(plan)
    db_session.flush()
    record = PaymentRecord(team_id=1, record_number="PAY-1", payment_plan_id=plan.id,
                           actual_amount=Decimal("500"), payment_date=closing, creator_id="9",
                           creator_name="申请人", confirmation_status=PaymentConfirmationStatus.PENDING)
    db_session.add(record)
    db_session.flush()
    invoice = InvoiceApplication(
        team_id=1, application_number="INV-1", customer_id=1, contract_id=contracts[0].id,
        opportunity_id=opportunities[0].id, payment_plan_id=plan.id, invoice_amount=Decimal("500"),
        invoice_type=InvoiceType.VAT_NORMAL, status=InvoiceApplicationStatus.PENDING_REVIEW, applicant_id="9",
        invoice_title_type="COMPANY", invoice_title_text="测试公司", invoice_taxpayer_id="9111",
    )
    db_session.add(invoice)
    db_session.flush()
    reissue = InvoiceReissueApplication(
        team_id=1, application_number="INVR-1", original_invoice_application_id=invoice.id, applicant_id="9",
        reason="抬头写错", invoice_title_type="COMPANY", invoice_title_text="测试公司", invoice_taxpayer_id="9111",
        invoice_amount=Decimal("500"), invoice_type=InvoiceType.VAT_NORMAL,
    )
    license_echo = LicenseApplication(team_id=1, application_number="LIC-1", customer_id=1, license_type="TRIAL",
                                      product_name="EchoAPI", authorized_users=5, applicant_id="9")
    license_blank = LicenseApplication(team_id=1, application_number="LIC-2", customer_id=1, license_type="TRIAL",
                                       product_name="   ", authorized_users=5, applicant_id="9")
    license_foreign = LicenseApplication(team_id=1, application_number="LIC-3", customer_id=1, license_type="TRIAL",
                                         product_name="Foobar", authorized_users=5, applicant_id="9")
    db_session.add_all([reissue, license_echo, license_blank, license_foreign])
    db_session.flush()

    flow = ApprovalFlow(team_id=1, flow_name="通用审批", flow_code="UNIVERSAL", business_type=BusinessType.CONTRACT,
                        is_active=1)
    db_session.add(flow)
    db_session.flush()
    node = ApprovalNode(team_id=1, flow_id=flow.id, node_name="节点一", node_code="N1", node_order=1,
                        approver_users=[{"role_id": 1, "user_id": 1}])
    db_session.add(node)
    db_session.flush()

    seeded = Seeded()
    seeded.apifox_public_id = "prd_apifox"
    seeded.echoapi_public_id = "prd_echoapi"
    seeded.foobar_public_id = "prd_foobar"
    seeded.ids = {
        "CONTRACT_with": _approval(db_session, BusinessType.CONTRACT, contracts[0].id, node).id,
        "CONTRACT_without": _approval(db_session, BusinessType.CONTRACT, contracts[1].id, node).id,
        "CONTRACT_foreign": _approval(db_session, BusinessType.CONTRACT, contracts[2].id, node).id,
        "CONTRACT_CHANGE": _approval(db_session, BusinessType.CONTRACT_CHANGE, change.id, node).id,
        "CONTRACT_REVOKE": _approval(db_session, BusinessType.CONTRACT_REVOKE, revoke.id, node).id,
        "PAYMENT": _approval(db_session, BusinessType.PAYMENT, record.id, node).id,
        "INVOICE": _approval(db_session, BusinessType.INVOICE, invoice.id, node).id,
        "INVOICE_REISSUE": _approval(db_session, BusinessType.INVOICE_REISSUE, reissue.id, node).id,
        "LICENSE_echo": _approval(db_session, BusinessType.LICENSE, license_echo.id, node).id,
        "LICENSE_blank": _approval(db_session, BusinessType.LICENSE, license_blank.id, node).id,
        "OPPORTUNITY_with": _approval(db_session, BusinessType.OPPORTUNITY, opportunities[0].id, node).id,
        "OPPORTUNITY_without": _approval(db_session, BusinessType.OPPORTUNITY, opportunities[1].id, node).id,
    }
    return seeded


def _product_by_key(seeded, items):
    return {key: next(item["product_name"] for item in items if item["id"] == approval_id)
            for key, approval_id in seeded.ids.items()}


def test_list_resolves_product_per_document_type(client, seeded):
    response = client.get("/v1/approvals?tab=pending&page_size=100")
    assert response.status_code == 200, response.text
    products = _product_by_key(seeded, response.json()["items"])

    # 沿关联商机: 合同 / 合同变更 / 合同撤销 / 回款计划->合同 / 发票 / 原发票 / 商机自身
    for key in ("CONTRACT_with", "CONTRACT_CHANGE", "CONTRACT_REVOKE", "PAYMENT", "INVOICE",
                "INVOICE_REISSUE", "OPPORTUNITY_with"):
        assert products[key] == "Apifox", key
    # License 用申请时保存的产品名称快照 (不是现行产品档案)
    assert products["LICENSE_echo"] == "EchoAPI"
    # 没有产品 / 空白快照 -> None
    assert products["CONTRACT_without"] is None
    assert products["OPPORTUNITY_without"] is None
    assert products["LICENSE_blank"] is None
    # 合同属于别的团队: 即使它挂在本团队商机上也不解析
    assert products["CONTRACT_foreign"] is None


def test_product_filter_matches_the_list_values(client, seeded):
    def total(filters):
        response = client.get("/v1/approvals", params={"tab": "pending", "page_size": 100,
                                                       "filters": json.dumps(filters)})
        assert response.status_code == 200, response.text
        body = response.json()
        return body["total"], {item["id"] for item in body["items"]}

    apifox_rows = {seeded.ids[k] for k in ("CONTRACT_with", "CONTRACT_CHANGE", "CONTRACT_REVOKE", "PAYMENT",
                                           "INVOICE", "INVOICE_REISSUE", "OPPORTUNITY_with")}
    total_in, ids_in = total([{"field": "product_name", "op": "in", "value": [seeded.apifox_public_id]}])
    assert (total_in, ids_in) == (7, apifox_rows)

    # License 快照按名称同样命中
    total_echo, ids_echo = total([{"field": "product_name", "op": "in", "value": [seeded.echoapi_public_id]}])
    assert (total_echo, ids_echo) == (1, {seeded.ids["LICENSE_echo"]})

    empty_rows = {seeded.ids[k] for k in ("CONTRACT_without", "OPPORTUNITY_without", "LICENSE_blank",
                                          "CONTRACT_foreign")}
    total_empty, ids_empty = total([{"field": "product_name", "op": "is_empty", "value": None}])
    assert (total_empty, ids_empty) == (4, empty_rows)

    total_not_empty, _ = total([{"field": "product_name", "op": "is_not_empty", "value": None}])
    assert total_not_empty == 8

    # 不属于: 与「类型」筛选同一规则, 不包含没有产品的申请
    total_not_in, ids_not_in = total([{"field": "product_name", "op": "not_in", "value": [seeded.echoapi_public_id]}])
    assert (total_not_in, ids_not_in) == (7, apifox_rows)

    # 别的团队的产品 public_id 解析不到 -> 命中 0 条, 不泄漏
    total_foreign, _ = total([{"field": "product_name", "op": "in", "value": [seeded.foobar_public_id]}])
    assert total_foreign == 0


def test_product_sort_puts_missing_products_last(client, seeded):
    response = client.get("/v1/approvals", params={
        "tab": "pending", "page_size": 100,
        "sorts": json.dumps([{"field": "product_name", "direction": "asc"}]),
    })
    assert response.status_code == 200, response.text
    names = [item["product_name"] for item in response.json()["items"]]
    assert names == sorted(name for name in names if name is not None) + [None] * names.count(None)


def test_detail_and_export_carry_the_list_product(client, seeded, db_session):
    contract_id = seeded.ids["CONTRACT_with"]
    detail = client.get(f"/v1/approvals/CONTRACT/{contract_id}/detail")
    assert detail.status_code == 200, detail.text
    assert detail.json()["product_name"] == "Apifox"

    rows = approval_crud.build_list_items(db_session, [db_session.get(Approval, contract_id)], 1)
    export_row = approvals_api._approval_export_row(rows[0])
    assert export_row["product_name"] == "Apifox"
    assert [field.label for field in APPROVALS_LIST_EXPORT_CATALOG.select(["entity_name", "product_name"])] == [
        "实体", "产品",
    ]


def test_filter_options_list_only_active_team_products(client, db_session, seeded):
    response = client.get("/v1/filter-options/products")
    assert response.status_code == 200, response.text
    assert response.json() == [
        {"value": seeded.apifox_public_id, "label": "Apifox"},
        {"value": seeded.echoapi_public_id, "label": "EchoAPI"},
    ]


def test_processed_and_submitted_tabs_keep_the_product(client, seeded, db_session):
    """已驳回 / 已通过的历史单据同样显示产品: 摘要解析不依赖审批状态。"""
    approval = db_session.get(Approval, seeded.ids["CONTRACT_with"])
    approval.status = ApprovalStatus.REJECTED
    db_session.add(ApprovalRecord(approval_id=approval.id, approver_id="1", approver_name="审批人",
                                  action=ApprovalAction.REJECT, team_id=1))
    db_session.commit()

    processed = client.get("/v1/approvals?tab=processed&page_size=100")
    assert processed.status_code == 200, processed.text
    assert [item["product_name"] for item in processed.json()["items"]] == ["Apifox"]
