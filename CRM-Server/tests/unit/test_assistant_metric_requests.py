from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.types import BigInteger

from app.core.database import Base
from app.models.assistant_metric_request import AssistantMetricRequest
from app.services.agent.data.contracts import AggregateQuery
from app.services.assistant.metric_requests import (
    InvalidDecision,
    create_from_action,
    decide,
    list_for_team,
    list_own,
    registered_calibers,
    restore_query,
    retire,
    view,
)

# What the loop stores after a threshold card was answered (``model_dump(mode="json")``): the bound is a string.
_BIG_CONTRACT = {
    "resource": "contract",
    "measures": [],
    "ratios": [{
        "key": "big",
        "label": "大合同占比",
        "numerator": {"key": "big_amount", "operator": "sum", "field": "total_amount"},
        "denominator": {"key": "all_amount", "operator": "sum", "field": "total_amount"},
    }],
    "filters": [],
    "group_by": [],
    "sorts": [],
    "time_field": None,
    "time_grain": None,
    "compare_period": None,
    "top_n": None,
    "scope": "accessible",
    "period": None,
    "threshold": {"field": "total_amount", "gte": "1000000", "top_fraction": None},
}


def _entry(query: dict, *, action_id: str = "metric_req_abc", entry_id: str = "acm_metric_1") -> SimpleNamespace:
    return SimpleNamespace(
        public_id=entry_id,
        conversation_id=7,
        command_json={
            "loop_actions": {
                "metric_request": {"action_id": action_id, "threshold_field": "total_amount", "query": query}
            }
        },
    )


def _submit(
    db: Session, query: dict, *, action_id: str, user_id: int = 2, team_id: int = 1
) -> AssistantMetricRequest:
    return create_from_action(
        db, team_id=team_id, user_id=user_id, entry=_entry(query, action_id=action_id), action_id=action_id
    )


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
    first = _submit(db, _BIG_CONTRACT, action_id="metric_req_abc")
    second = _submit(db, _BIG_CONTRACT, action_id="metric_req_abc")
    assert first.id == second.id
    assert first.status == "PENDING"
    # The caliber is stored as a sentence a person can check, not as the query's Python repr.
    assert view(first).definition_text == "合同 · 大合同占比 · 合同金额 ≥ ¥100万"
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


def test_a_stored_bound_is_a_string_that_only_json_mode_restores(db: Session) -> None:
    row = _submit(db, _BIG_CONTRACT, action_id="metric_req_json")

    assert row.query_json["threshold"]["gte"] == "1000000"
    restored = restore_query(row.query_json)
    assert restored is not None and restored.threshold is not None
    assert restored.threshold.gte == Decimal("1000000")
    # The contract is strict: reading the stored row the naive way refuses it.
    with pytest.raises(ValidationError):
        AggregateQuery.model_validate(row.query_json)


@pytest.mark.parametrize(
    ("broken", "reason"),
    [
        (
            {**_BIG_CONTRACT, "threshold": {**_BIG_CONTRACT["threshold"], "field": "not_a_field"}},
            "没有登记金额或数量字段",
        ),
        (
            {
                **_BIG_CONTRACT,
                "ratios": [{
                    **_BIG_CONTRACT["ratios"][0],
                    "denominator": {"key": "all_amount", "operator": "sum", "field": "not_a_field"},
                }],
            },
            "没有登记可聚合字段",
        ),
        ({key: value for key, value in _BIG_CONTRACT.items() if key != "threshold"}, "没有门槛"),
        ({**_BIG_CONTRACT, "threshold": "1000000"}, "查询约定"),
    ],
)
def test_an_approval_lands_only_on_a_caliber_the_query_plane_can_still_run(db: Session, broken, reason) -> None:
    row = _submit(db, broken, action_id=f"metric_req_{reason}")

    with pytest.raises(ValueError, match=reason):
        decide(db, team_id=1, public_id=row.public_id, admin_user_id=9, approved=True, note="")

    db.refresh(row)
    assert row.status == "PENDING" and row.admin_user_id is None, "a refused approval is not a decision"


def test_a_rejection_never_depends_on_whether_the_caliber_could_run(db: Session) -> None:
    broken = {**_BIG_CONTRACT, "threshold": {**_BIG_CONTRACT["threshold"], "field": "not_a_field"}}
    row = _submit(db, broken, action_id="metric_req_reject")

    rejected = decide(db, team_id=1, public_id=row.public_id, admin_user_id=9, approved=False, note="口径不清")

    assert rejected.status == "REJECTED" and rejected.admin_note == "口径不清"


def test_a_rejection_needs_its_reason(db: Session) -> None:
    row = _submit(db, _BIG_CONTRACT, action_id="metric_req_no_reason")

    # The submitter only ever learns why from the admin's line; an empty one is not a decision.
    with pytest.raises(InvalidDecision) as refused:
        decide(db, team_id=1, public_id=row.public_id, admin_user_id=9, approved=False, note="   ")
    assert refused.value.status_code == 422
    db.refresh(row)
    assert row.status == "PENDING" and row.admin_user_id is None


def test_an_approved_caliber_can_be_retired_with_a_reason_and_stops_answering(db: Session) -> None:
    row = _submit(db, _BIG_CONTRACT, action_id="metric_req_retire")
    decide(db, team_id=1, public_id=row.public_id, admin_user_id=9, approved=True, note="")
    in_effect = registered_calibers(db, team_id=1)
    assert [item.public_id for item in in_effect] == [row.public_id]
    assert in_effect[0].definition == "合同 · 大合同占比 · 合同金额 ≥ ¥100万"
    assert in_effect[0].query.threshold is not None and in_effect[0].query.threshold.gte == Decimal("1000000")
    assert registered_calibers(db, team_id=2) == []

    with pytest.raises(InvalidDecision, match="停用理由"):
        retire(db, team_id=1, public_id=row.public_id, admin_user_id=9, note="")
    retired = retire(db, team_id=1, public_id=row.public_id, admin_user_id=9, note="门槛定错了")
    assert retired.status == "RETIRED" and retired.admin_note == "门槛定错了"
    assert registered_calibers(db, team_id=1) == []
    # Retiring a caliber that is no longer in effect is a conflict with what the admin is looking at, not a
    # malformed decision: the page rereads the list on 409 and the reason stays readable.
    with pytest.raises(ValueError, match="已不在生效中") as conflict:
        retire(db, team_id=1, public_id=row.public_id, admin_user_id=9, note="再来一次")
    assert getattr(conflict.value, "status_code", 409) == 409
    # Only an approved caliber can be retired: a pending one is decided, not retired.
    pending = _submit(db, _BIG_CONTRACT, action_id="metric_req_pending_retire")
    with pytest.raises(ValueError, match="已不在生效中"):
        retire(db, team_id=1, public_id=pending.public_id, admin_user_id=9, note="还没通过")

    # A retired caliber no longer blocks the same one from being registered again.
    again = _submit(db, _BIG_CONTRACT, action_id="metric_req_again", user_id=3)
    decided = decide(db, team_id=1, public_id=again.public_id, admin_user_id=9, approved=True, note="")
    assert decided.status == "APPROVED"


def test_calibers_the_registries_no_longer_support_are_not_applied(db: Session) -> None:
    # Approved before a field was retired from the registry: it stays on record for the admin, not for the assistant.
    row = _submit(db, {**_BIG_CONTRACT, "threshold": {"field": "not_a_field", "gte": "1000000", "top_fraction": None}},
                  action_id="metric_req_stale")
    row.status = "APPROVED"
    db.commit()

    assert registered_calibers(db, team_id=1) == []
    assert [item.public_id for item in list_for_team(db, team_id=1, status="APPROVED")] == [row.public_id]



def _retired_rule() -> dict:
    numerator = {**_BIG_CONTRACT["ratios"][0]["numerator"], "rule": "retired_rule"}
    return {**_BIG_CONTRACT, "ratios": [{**_BIG_CONTRACT["ratios"][0], "numerator": numerator}]}


def test_a_caliber_whose_rule_was_retired_neither_answers_nor_fails_the_question(db: Session) -> None:
    # A rule can leave the registry after the approval: the caliber is left out, and the threshold card is back.
    row = _submit(db, _retired_rule(), action_id="metric_req_retired_rule")
    row.status = "APPROVED"
    db.commit()

    assert registered_calibers(db, team_id=1) == []


def test_approving_a_caliber_whose_rule_was_retired_is_refused_with_the_reason(db: Session) -> None:
    row = _submit(db, _retired_rule(), action_id="metric_req_retired_rule")

    with pytest.raises(InvalidDecision, match="口径规则已不再登记"):
        decide(db, team_id=1, public_id=row.public_id, admin_user_id=9, approved=True, note="")

    db.refresh(row)
    assert row.status == "PENDING"

def test_the_same_caliber_is_not_put_in_effect_twice(db: Session) -> None:
    first = _submit(db, _BIG_CONTRACT, action_id="metric_req_first")
    decide(db, team_id=1, public_id=first.public_id, admin_user_id=9, approved=True, note="")
    same_again = _submit(db, _BIG_CONTRACT, action_id="metric_req_second", user_id=3)
    # Another object or another bound on the same field is a different caliber, not a duplicate.
    _submit(db, {**_BIG_CONTRACT, "threshold": {"field": "total_amount", "gte": "500000", "top_fraction": None}},
            action_id="metric_req_other")

    with pytest.raises(ValueError, match="已有"):
        decide(db, team_id=1, public_id=same_again.public_id, admin_user_id=9, approved=True, note="")

    db.refresh(same_again)
    assert same_again.status == "PENDING"
    assert [row.status for row in list_for_team(db, team_id=1, status="APPROVED")] == ["APPROVED"]


def test_rows_written_before_the_readable_definition_are_shown_as_a_sentence(db: Session) -> None:
    row = _submit(db, _BIG_CONTRACT, action_id="metric_req_legacy")
    row.definition_text = str(row.query_json)  # what CRM-293 stored
    db.commit()

    assert row.definition_text.startswith("{")
    assert view(row).definition_text == "合同 · 大合同占比 · 合同金额 ≥ ¥100万"


def test_a_member_sees_only_their_own_requests_of_their_own_team(db: Session) -> None:
    mine = _submit(db, _BIG_CONTRACT, action_id="metric_req_mine", user_id=2, team_id=1)
    _submit(db, _BIG_CONTRACT, action_id="metric_req_colleague", user_id=3, team_id=1)
    _submit(db, _BIG_CONTRACT, action_id="metric_req_other_team", user_id=2, team_id=2)

    own = list_own(db, team_id=1, user_id=2)

    assert [item.public_id for item in own] == [mine.public_id]
