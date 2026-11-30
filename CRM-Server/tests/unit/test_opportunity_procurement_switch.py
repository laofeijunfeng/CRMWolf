"""CRM-192: changing an opportunity's procurement method moves it onto the new method's start stage."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import BigInteger, create_engine, event
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker

from app.core.database import Base
from app.crud.opportunity import opportunity_crud
from app.models.customer import Customer
from app.models.opportunity import Opportunity
from app.models.procurement import OpportunityStageSnapshot, ProcurementMethod, ProcurementStageTemplate
from app.schemas.opportunity import OpportunityUpdate

REVISION = Path(__file__).resolve().parents[2] / "migrations/versions/174_realign_opportunity_procurement_stage.py"


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kwargs):
    return "INTEGER"


def _stage(stage_id, method_id, name, probability, sort_order, *, default=0, team_id=7):
    return ProcurementStageTemplate(
        id=stage_id, team_id=team_id, procurement_method_id=method_id, template_code=f"s{stage_id}",
        stage_name=name, win_probability=probability, sort_order=sort_order, is_default_start=default,
        created_by="owner",
    )


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'procurement-switch.db'}")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def skip_duplicate_indexes(conn, cursor, statement, parameters, context, executemany):
        if statement.startswith("CREATE INDEX"):
            return "SELECT 1", ()
        return statement, parameters

    Base.metadata.create_all(engine, tables=[
        Customer.__table__, Opportunity.__table__, ProcurementMethod.__table__,
        ProcurementStageTemplate.__table__, OpportunityStageSnapshot.__table__,
    ])
    session = sessionmaker(bind=engine)()
    session.add_all([
        Customer(id=1, public_id="cus-1", team_id=7, account_name="客户", city="北京", creator_id="owner"),
        ProcurementMethod(id=1, team_id=7, code="single", name="单一来源", sort_order=1, created_by="owner"),
        ProcurementMethod(id=2, team_id=7, code="standard", name="标准采购", sort_order=2, created_by="owner"),
        ProcurementMethod(id=3, team_id=7, code="nodefault", name="无默认", sort_order=3, created_by="owner"),
        ProcurementMethod(id=4, team_id=7, code="off", name="停用", sort_order=4, is_active=0, created_by="owner"),
        ProcurementMethod(id=5, team_id=7, code="empty", name="无阶段", sort_order=5, created_by="owner"),
        ProcurementMethod(id=6, team_id=8, code="foreign", name="外团队", sort_order=1, created_by="other"),
        _stage(11, 1, "初步接触", 10, 1, default=1),
        _stage(12, 1, "商务谈判", 60, 2),
        _stage(20, 2, "线索", 5, 1),
        _stage(21, 2, "需求确认", 10, 2, default=1),
        _stage(22, 2, "方案交流", 20, 3),
        _stage(31, 3, "立项", 15, 2),
        _stage(30, 3, "调研", 8, 1),
        _stage(41, 4, "停用阶段", 10, 1, default=1),
        _stage(61, 6, "外团队阶段", 10, 1, default=1, team_id=8),
        # Another team's template for method 2 must never be picked for team 7.
        _stage(29, 2, "外团队起始", 1, 0, default=1, team_id=8),
    ])
    session.commit()
    session.close()
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db(engine, monkeypatch):
    from app.services.deal_journey_service import deal_journey_service

    journey_events: list[str] = []
    monkeypatch.setattr(
        deal_journey_service, "record_opportunity_stage_changed",
        lambda db, opportunity, snapshot, actor_id=None: journey_events.append(snapshot.stage_name),
    )
    session = sessionmaker(bind=engine)()
    session.info["journey_events"] = journey_events
    try:
        yield session
    finally:
        session.close()


def _opportunity_on(db, *, opp_id=3, method_id=1, stage_id=12, status=0, team_id=7):
    stage = db.get(ProcurementStageTemplate, stage_id)
    opportunity = Opportunity(
        id=opp_id, public_id=f"opp-{opp_id}", team_id=team_id, customer_id=1, status=status,
        opportunity_number=f"OPP-{opp_id}", opportunity_name=f"商机{opp_id}", total_amount=100, user_count=1,
        unit_price=100, license_type="PERPETUAL", purchase_type="NEW", expected_closing_date=date(2026, 12, 31),
        owner_id="owner", creator_id="owner", procurement_method_id=method_id, win_probability=stage.win_probability,
    )
    db.add(opportunity)
    db.flush()
    snapshot = OpportunityStageSnapshot(
        team_id=team_id, opportunity_id=opp_id, procurement_stage_template_id=stage.id,
        stage_name=stage.stage_name, win_probability=stage.win_probability,
        template_sort_order=stage.sort_order, template_code=stage.template_code, snapshot_version=stage.version,
    )
    db.add(snapshot)
    db.flush()
    opportunity.current_stage_snapshot_id = snapshot.id
    opportunity.current_stage_name = stage.stage_name
    opportunity.current_win_probability = stage.win_probability
    db.commit()
    return opportunity


def _current_template_id(db, opportunity):
    return db.get(OpportunityStageSnapshot, opportunity.current_stage_snapshot_id).procurement_stage_template_id


def test_method_change_enters_default_start_stage_keeps_history_and_can_advance(db, monkeypatch):
    opportunity = _opportunity_on(db)
    old_snapshot_id = opportunity.current_stage_snapshot_id
    version = opportunity.version

    opportunity_crud.update(db, opportunity, OpportunityUpdate(procurement_method_id=2), operator_id="9")

    db.expire_all()
    opportunity = db.get(Opportunity, 3)
    assert opportunity.procurement_method_id == 2
    assert _current_template_id(db, opportunity) == 21
    assert (opportunity.current_stage_name, opportunity.current_win_probability, opportunity.win_probability) == (
        "需求确认", 10, 10,
    )
    assert db.get(OpportunityStageSnapshot, old_snapshot_id).exited_at is not None
    assert db.query(OpportunityStageSnapshot).filter_by(opportunity_id=3).count() == 2
    assert opportunity.version == version + 1
    assert db.info["journey_events"] == ["需求确认"]

    from app.crud.user import user_crud
    from app.services.operation_log_service import operation_log_service

    monkeypatch.setattr(user_crud, "get_by_id", lambda db, user_id: None)
    monkeypatch.setattr(operation_log_service, "log", lambda *args, **kwargs: None)
    opportunity_crud.move_to_stage(db, 3, 22, "9")
    db.expire_all()
    assert _current_template_id(db, db.get(Opportunity, 3)) == 22
    assert db.get(Opportunity, 3).win_probability == 20


def test_method_without_default_start_falls_back_to_first_stage(db):
    opportunity = _opportunity_on(db)

    opportunity_crud.update(db, opportunity, OpportunityUpdate(procurement_method_id=3), operator_id="9")

    db.expire_all()
    assert _current_template_id(db, db.get(Opportunity, 3)) == 30


def test_edit_without_method_change_keeps_stage(db):
    opportunity = _opportunity_on(db)
    snapshot_id = opportunity.current_stage_snapshot_id

    opportunity_crud.update(
        db, opportunity, OpportunityUpdate(procurement_method_id=1, opportunity_name="改名"), operator_id="9",
    )

    db.expire_all()
    opportunity = db.get(Opportunity, 3)
    assert opportunity.opportunity_name == "改名"
    assert opportunity.current_stage_snapshot_id == snapshot_id
    assert (opportunity.current_stage_name, opportunity.win_probability) == ("商务谈判", 60)
    assert db.get(OpportunityStageSnapshot, snapshot_id).exited_at is None
    assert db.info["journey_events"] == []


@pytest.mark.parametrize(("method_id", "status", "message"), [
    (4, 0, "所选采购方式已停用，无法切换"),
    (5, 0, "所选采购方式未配置阶段，无法切换"),
    (6, 0, "采购方式不存在"),
    (2, 1, "只有跟进中的商机可以修改采购方式"),
])
def test_rejected_switch_leaves_method_and_stage_unchanged(db, method_id, status, message):
    opportunity = _opportunity_on(db, status=status)
    snapshot_id = opportunity.current_stage_snapshot_id

    with pytest.raises(ValueError, match=message):
        opportunity_crud.update(
            db, opportunity, OpportunityUpdate(procurement_method_id=method_id, opportunity_name="改名"),
            operator_id="9",
        )
    db.rollback()

    opportunity = db.get(Opportunity, 3)
    assert (opportunity.procurement_method_id, opportunity.current_stage_snapshot_id) == (1, snapshot_id)
    assert opportunity.opportunity_name == "商机3"
    assert db.query(OpportunityStageSnapshot).filter_by(opportunity_id=3).count() == 1


def _upgrade(engine):
    spec = importlib.util.spec_from_file_location("migration_174", REVISION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.begin() as connection:

        class _Op:
            @staticmethod
            def get_bind():
                return connection

        module.op = _Op()
        module.upgrade()


def _stuck(db, opp_id, *, method_id, stage_id, status=0):
    """Recreate the pre-CRM-192 state: method changed while the snapshot stayed on the old stage."""
    opportunity = _opportunity_on(db, opp_id=opp_id, stage_id=stage_id, status=status)
    opportunity.procurement_method_id = method_id
    db.commit()
    return opportunity


def test_migration_realigns_only_stuck_in_progress_opportunities_and_is_idempotent(engine, db):
    _stuck(db, 3, method_id=2, stage_id=12)
    _stuck(db, 4, method_id=2, stage_id=12, status=1)
    _stuck(db, 5, method_id=5, stage_id=12)
    _stuck(db, 6, method_id=3, stage_id=11)
    _opportunity_on(db, opp_id=7, method_id=1, stage_id=12)
    stuck_snapshot = db.get(Opportunity, 3).current_stage_snapshot_id

    _upgrade(engine)

    db.expire_all()
    realigned = db.get(Opportunity, 3)
    assert _current_template_id(db, realigned) == 21
    assert (realigned.current_stage_name, realigned.current_win_probability, realigned.win_probability) == (
        "需求确认", 10, 10,
    )
    assert realigned.current_stage_entered_at is not None
    assert realigned.version == 2
    assert db.get(OpportunityStageSnapshot, stuck_snapshot).exited_at is not None
    assert _current_template_id(db, db.get(Opportunity, 6)) == 30
    assert _current_template_id(db, db.get(Opportunity, 4)) == 12
    assert _current_template_id(db, db.get(Opportunity, 5)) == 12
    assert _current_template_id(db, db.get(Opportunity, 7)) == 12
    snapshots = db.query(OpportunityStageSnapshot).count()

    _upgrade(engine)

    db.expire_all()
    assert db.query(OpportunityStageSnapshot).count() == snapshots
    assert db.get(Opportunity, 3).version == 2
