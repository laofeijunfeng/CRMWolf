from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant_metric_request import AssistantMetricRequest
from app.services.assistant.metric_requests import create_from_action, decide, list_for_team


@compiles(BigInteger, "sqlite")
def _sqlite_bigint(element, compiler, **kw):
    return "INTEGER"


@pytest.fixture
def db() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[AssistantMetricRequest.__table__])
    with Session(bind=engine) as session:
        yield session
    engine.dispose()


def test_metric_request_is_idempotent_and_admin_can_decide(db: Session) -> None:
    entry = SimpleNamespace(
        public_id="acm_metric_1",
        conversation_id=7,
        command_json={
            "loop_actions": {
                "metric_request": {
                    "action_id": "metric_req_abc",
                    "threshold_field": "total_amount",
                    "query": {
                        "resource": "contract",
                        "ratios": [{"key": "big", "label": "大合同占比"}],
                        "threshold": {"field": "total_amount", "gte": "1000000"},
                    },
                }
            }
        },
    )
    first = create_from_action(
        db, team_id=1, user_id=2, entry=entry, action_id="metric_req_abc"
    )
    second = create_from_action(
        db, team_id=1, user_id=2, entry=entry, action_id="metric_req_abc"
    )
    assert first.id == second.id
    assert first.status == "PENDING"
    assert list_for_team(db, team_id=1)[0].status == "PENDING"
    approved = decide(
        db, team_id=1, public_id=first.public_id, admin_user_id=9, approved=True, note="团队确认"
    )
    assert approved.status == "APPROVED"
    assert approved.admin_note == "团队确认"
    with pytest.raises(ValueError):
        decide(
            db, team_id=1, public_id=first.public_id, admin_user_id=9, approved=False, note=""
        )
