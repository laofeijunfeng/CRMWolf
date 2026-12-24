"""Journey closure status is derived from the same contract scope as the progress bar.

Rule (CRM-311): a journey is COMPLETED when every contract that belongs to it —
same team, linked to the journey, not deleted, not revoked — has been fully paid
(approval passed and confirmed). Its completion time is the last confirmed
payment. Revoked contracts never block completion; trade-party contracts count;
a contract of another customer or team never closes this journey.
"""

from datetime import datetime

import pytest
from sqlalchemy import event

from app.core.database import Base
from app.models.contract import Contract, ContractStatus, PaymentStatus
from app.models.customer import Customer
from app.models.deal_journey import CustomerDealJourney, DealJourneyStatus
from app.models.invoice import InvoiceApplication, InvoiceRedOffset, InvoiceReissueApplication
from app.models.opportunity import Opportunity
from app.models.payment import PaymentRecord
from app.services.deal_journey_progress import load_cumulative_progress_percentages
from app.services.deal_journey_service import deal_journey_service
from tests.unit.test_customer_intelligence_context_service import _seed_customer_context, _session

JOURNEY_ID = 994
CONFIRMED_AT = datetime(2026, 8, 20, 11)


def _add_journey(db, *, status=DealJourneyStatus.ACTIVE, closed_at=None, with_opportunity=True, name="回款完成旅程"):
    journey = CustomerDealJourney(
        id=JOURNEY_ID,
        team_id=2,
        customer_id=101,
        name=name,
        status=status,
        closed_at=closed_at,
        primary_opportunity_id=301 if with_opportunity else None,
    )
    db.add(journey)
    db.flush()
    return journey


def _add_contract(db, *, contract_id, payment_status, status=ContractStatus.SIGNED, team_id=2, customer_id=101,
                  trade_party_customer_id=None, deal_journey_id=JOURNEY_ID):
    contract = Contract(
        id=contract_id,
        team_id=team_id,
        contract_number=f"HT-{contract_id}",
        contract_name=f"合同{contract_id}",
        customer_id=customer_id,
        opportunity_id=301,
        deal_journey_id=deal_journey_id,
        trade_party_customer_id=trade_party_customer_id,
        user_count=1,
        total_amount=1000,
        license_type="SUBSCRIPTION",
        standard_unit_price=1000,
        status=status,
        payment_status=payment_status,
        owner_id="9",
        creator_id="9",
    )
    db.add(contract)
    db.flush()
    return contract


def _fully_paid_seed(db):
    """Contract 401 fully paid, its record 601 confirmed at a known time, both on the journey."""
    contract = db.query(Contract).filter_by(id=401).one()
    contract.deal_journey_id = JOURNEY_ID
    contract.payment_status = PaymentStatus.COMPLETED
    record = db.query(PaymentRecord).filter_by(id=601).one()
    record.deal_journey_id = JOURNEY_ID
    record.confirmed_time = CONFIRMED_AT
    db.flush()
    return contract


def test_revoked_contract_no_longer_blocks_completion_and_completion_time_is_the_last_confirmation():
    engine, db = _session()
    try:
        _seed_customer_context(db)
        journey = _add_journey(db)
        _fully_paid_seed(db)
        _add_contract(db, contract_id=402, status=ContractStatus.REVOKED, payment_status=PaymentStatus.UNPAID)
        db.commit()

        deal_journey_service.refresh_closure_status(db, journey.id)
        db.commit()
        db.refresh(journey)

        assert journey.status == DealJourneyStatus.COMPLETED
        assert journey.closed_at == CONFIRMED_AT

        # Re-deriving an aligned journey writes nothing.
        locks: list[str] = []

        @event.listens_for(db, "do_orm_execute")
        def record_locks(state):
            statement = state.statement
            if getattr(statement, "_for_update_arg", None) is not None:
                locks.append(str(statement))

        again = deal_journey_service.refresh_closure_status(db, journey.id)
        assert again.status == DealJourneyStatus.COMPLETED
        assert again.closed_at == CONFIRMED_AT
        assert not db.is_modified(again)
        assert len(locks) >= 2  # the journey row and its contracts are still read under lock
    finally:
        db.close()
        engine.dispose()


def test_progress_and_closure_status_share_one_contract_scope():
    engine, db = _session()
    try:
        Base.metadata.create_all(
            engine,
            tables=[InvoiceApplication.__table__, InvoiceReissueApplication.__table__, InvoiceRedOffset.__table__],
        )
        _seed_customer_context(db)
        journey = _add_journey(db)
        _fully_paid_seed(db)
        _add_contract(db, contract_id=402, status=ContractStatus.REVOKED, payment_status=PaymentStatus.UNPAID)
        db.commit()

        deal_journey_service.refresh_closure_status(db, journey.id)
        db.commit()
        db.refresh(journey)
        opportunity = db.query(Opportunity).filter_by(id=301).one()
        progress = load_cumulative_progress_percentages(
            db, 2, [journey], primary_opportunity_by_journey={journey.id: opportunity}
        )

        # Both readers see only contract 401: progress counts it as signed + paid
        # (deal 30 at a 60% win rate + 20 + 20), status calls the journey complete.
        assert journey.status == DealJourneyStatus.COMPLETED
        assert progress[journey.id] == 70
    finally:
        db.close()
        engine.dispose()


def test_completed_journey_without_invoice_reads_90_and_with_invoice_100():
    engine, db = _session()
    try:
        Base.metadata.create_all(
            engine,
            tables=[InvoiceApplication.__table__, InvoiceReissueApplication.__table__, InvoiceRedOffset.__table__],
        )
        _seed_customer_context(db)
        opportunity = db.query(Opportunity).filter_by(id=301).one()
        opportunity.status = 1
        journey = _add_journey(db, status=DealJourneyStatus.COMPLETED, closed_at=CONFIRMED_AT)
        _fully_paid_seed(db)
        db.commit()

        def progress():
            return load_cumulative_progress_percentages(
                db, 2, [journey], primary_opportunity_by_journey={journey.id: opportunity}
            )[journey.id]

        assert progress() == 90  # the status column no longer forces 100
        db.add(InvoiceApplication(
            team_id=2, application_number="INV-1", customer_id=101, contract_id=401, opportunity_id=301,
            payment_plan_id=501, deal_journey_id=JOURNEY_ID, invoice_amount=1000, invoice_type="VAT_NORMAL",
            status="ISSUED", applicant_id="9", invoice_title_type="COMPANY", invoice_title_text="越秀金融",
            invoice_taxpayer_id="TAX-1", invoice_file_path="invoices/1.pdf",
        ))
        db.commit()
        assert progress() == 100
    finally:
        db.close()
        engine.dispose()


def test_trade_party_contract_counts_towards_completion():
    engine, db = _session()
    try:
        _seed_customer_context(db)
        db.add(Customer(id=102, team_id=2, account_name="另一家交易主体", city="上海", creator_id="9"))
        journey = _add_journey(db)
        contract = _fully_paid_seed(db)
        contract.trade_party_customer_id = 102
        db.commit()

        deal_journey_service.refresh_closure_status(db, journey.id)
        db.commit()
        db.refresh(journey)

        assert journey.status == DealJourneyStatus.COMPLETED
        assert journey.closed_at == CONFIRMED_AT
    finally:
        db.close()
        engine.dispose()


@pytest.mark.parametrize(
    ("opportunity_status", "expected_status"),
    [(0, DealJourneyStatus.ACTIVE), (1, DealJourneyStatus.WON)],
)
def test_unpaid_installment_keeps_the_journey_open_and_clears_stale_closed_at(opportunity_status, expected_status):
    engine, db = _session()
    try:
        _seed_customer_context(db)
        opportunity = db.query(Opportunity).filter_by(id=301).one()
        opportunity.status = opportunity_status
        journey = _add_journey(db, closed_at=CONFIRMED_AT)
        contract = db.query(Contract).filter_by(id=401).one()
        contract.deal_journey_id = JOURNEY_ID
        contract.payment_status = PaymentStatus.PARTIAL
        db.commit()

        deal_journey_service.refresh_closure_status(db, journey.id)
        db.commit()
        db.refresh(journey)

        assert journey.status == expected_status
        assert journey.closed_at is None
    finally:
        db.close()
        engine.dispose()


def test_closure_refresh_ignores_another_customers_contract_on_same_journey():
    engine, db = _session()
    try:
        _seed_customer_context(db)
        db.add(Customer(id=102, team_id=2, account_name="其他客户", city="广州", creator_id="9"))
        journey = _add_journey(db, name="独立旅程")
        foreign_contract = db.query(Contract).filter_by(id=401).one()
        foreign_contract.customer_id = 102
        foreign_contract.deal_journey_id = journey.id
        foreign_contract.payment_status = PaymentStatus.COMPLETED
        db.commit()

        refreshed = deal_journey_service.refresh_closure_status(db, journey.id)
        assert refreshed.status == DealJourneyStatus.ACTIVE
        assert refreshed.closed_at is None
    finally:
        db.close()
        engine.dispose()


def test_closure_refresh_ignores_another_teams_contract_on_same_journey():
    engine, db = _session()
    try:
        _seed_customer_context(db)
        journey = _add_journey(db)
        _add_contract(db, contract_id=403, team_id=3, payment_status=PaymentStatus.COMPLETED)
        db.commit()

        refreshed = deal_journey_service.refresh_closure_status(db, journey.id)
        assert refreshed.status == DealJourneyStatus.ACTIVE
        assert refreshed.closed_at is None
    finally:
        db.close()
        engine.dispose()
