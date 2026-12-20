"""所属业务旅程只读引用: 团队范围与空值边界。"""

from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney
from app.schemas.contract import ContractResponse
from app.schemas.invoice import InvoiceApplicationResponse
from app.schemas.payment import PaymentPlanResponse, PaymentRecordDetailResponse
from app.services.deal_journey_ref import resolve_deal_journey_ref


@compiles(BigInteger, "sqlite")
def _bigint_to_sqlite_int(element, compiler, **kwargs):
    return "INTEGER"


def _session():
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_indexes(conn, cursor, statement, parameters, context, executemany):
        return ("SELECT 1", ()) if statement.startswith("CREATE INDEX") else (statement, parameters)

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _customer(db, *, public_id: str, team_id: int, name: str) -> Customer:
    customer = Customer(
        public_id=public_id, team_id=team_id, account_name=name, city="上海", creator_id="1"
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


def _journey(
    db, *, public_id: str, team_id: int, name: str, customer_id: int = 1
) -> CustomerDealJourney:
    journey = CustomerDealJourney(
        team_id=team_id, customer_id=customer_id, name=name, public_id=public_id
    )
    db.add(journey)
    db.commit()
    db.refresh(journey)
    return journey


def test_resolve_deal_journey_ref_returns_public_id_and_name_within_team():
    db = _session()
    customer = _customer(db, public_id="cus_1", team_id=7, name="星衡智能科技有限公司")
    journey = _journey(
        db, public_id="djy_1", team_id=7, name="星衡云平台年度授权采购", customer_id=customer.id
    )

    assert resolve_deal_journey_ref(db, journey.id, team_id=7) == {
        "deal_journey_public_id": "djy_1",
        "deal_journey_name": "星衡云平台年度授权采购",
        "deal_journey_customer_public_id": "cus_1",
        "deal_journey_customer_name": "星衡智能科技有限公司",
    }


def test_resolve_deal_journey_ref_keeps_link_without_customer():
    """旅程的客户行缺失时链接仍可用: 客户两字段为空, 其余照常."""
    db = _session()
    journey = _journey(db, public_id="djy_1", team_id=7, name="孤儿旅程")

    assert resolve_deal_journey_ref(db, journey.id, team_id=7) == {
        "deal_journey_public_id": "djy_1",
        "deal_journey_name": "孤儿旅程",
        "deal_journey_customer_public_id": None,
        "deal_journey_customer_name": None,
    }


def test_resolve_deal_journey_ref_keeps_journey_but_hides_customer_of_another_team():
    """旅程在本团队, 客户行却挂在别的团队: 旅程两字段照常, 客户两字段为空(前端据此不渲染链接)."""
    db = _session()
    customer = _customer(db, public_id="cus_other", team_id=8, name="别家的客户")
    journey = _journey(
        db, public_id="djy_1", team_id=7, name="客户越团队的旅程", customer_id=customer.id
    )

    assert resolve_deal_journey_ref(db, journey.id, team_id=7) == {
        "deal_journey_public_id": "djy_1",
        "deal_journey_name": "客户越团队的旅程",
        "deal_journey_customer_public_id": None,
        "deal_journey_customer_name": None,
    }


def test_resolve_deal_journey_ref_hides_journey_of_another_team():
    db = _session()
    journey = _journey(db, public_id="djy_1", team_id=7, name="别家的旅程")

    assert resolve_deal_journey_ref(db, journey.id, team_id=8) is None


def test_resolve_deal_journey_ref_is_empty_without_a_journey():
    db = _session()

    assert resolve_deal_journey_ref(db, None, team_id=7) is None
    assert resolve_deal_journey_ref(db, 404, team_id=7) is None


def test_detail_response_models_carry_optional_journey_fields():
    contract = ContractResponse.model_validate(
        {
            "id": 1,
            "contract_number": "HT-1",
            "contract_name": "年度授权合同",
            "customer_id": "c_1",
            "opportunity_id": None,
            "deal_journey_public_id": "djy_1",
            "deal_journey_name": "星衡云平台年度授权采购",
            "signing_contact_id": 1,
            "user_count": 100,
            "total_amount": "1120000",
            "license_type": "正式",
            "subscription_years": 1,
            "standard_unit_price": "11200",
            "status": "EXECUTING",
            "owner_id": "1",
            "creator_id": "1",
            "created_time": "2026-01-03T00:00:00",
            "last_modified_time": "2026-01-03T00:00:00",
        }
    )
    assert contract.deal_journey_public_id == "djy_1"
    assert contract.deal_journey_name == "星衡云平台年度授权采购"

    plan = PaymentPlanResponse.model_validate(
        {
            "id": 1,
            "contract_id": 1,
            "stage_name": "首付款",
            "planned_amount": "360000",
            "due_date": "2026-01-31",
            "status": "PENDING",
            "created_time": "2026-01-08T00:00:00",
            "last_modified_time": "2026-01-08T00:00:00",
        }
    )
    assert plan.deal_journey_public_id is None
    assert plan.deal_journey_name is None
    assert "deal_journey_public_id" in InvoiceApplicationResponse.model_fields
    assert "deal_journey_public_id" in PaymentRecordDetailResponse.model_fields
