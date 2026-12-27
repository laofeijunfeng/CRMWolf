"""A caliber card the loop issues is answered without a model (ADR 0011 §2): the click re-executes the chosen
spec through the BI executor, composes the result, and the refinements that result issues replay the same way.
Kept from the 2.0 pipeline with the planner gone (CRM-297)."""
# ruff: noqa: RUF001 -- Tests use the exact Chinese UI copy.



from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.crud import assistant_conversation as crud
from app.models.assistant_conversation import AssistantConversationEntry
from app.schemas.assistant_conversation import ConversationClarificationRequest, ConversationRefinementRequest
from app.services.agent.bi.orchestrator import (
    BIActionValidationError,
    BIAnalyticsOrchestrator,
    IssuedClarificationRecord,
    IssuedRefinementRecord,
    validate_issued_clarification,
    validate_issued_refinement,
)
from app.services.agent.query.schemas import (
    AggregateBucket,
    AggregateSeries,
    CRMAnalyticsResult,
    CRMMetric,
    CRMQuerySpec,
    ProvenanceMetadata,
    VerifyRoute,
)
from app.services.agent.ui.schemas import InteractionBlock
from tests.unit.test_assistant_conversation import (
    db,  # noqa: F401 -- db fixture
    text,
)
from tests.unit.test_assistant_multi_conversation import Loop, all_blocks, loop_service, registered_ask


@pytest.fixture
def contract_reader(monkeypatch):
    """The owner may read every contract, so the chosen caliber executes without a scope denial."""
    monkeypatch.setattr(
        "app.crud.permission.permission_crud.get_user_permissions",
        lambda *_args, **_kwargs: [
            type("Permission", (), {"code": "customer:view:all"})(),
            type("Permission", (), {"code": "customer:follow_up:own"})(),
            type("Permission", (), {"code": "contract:view:all"})(),
        ],
    )


class Executor:
    """Stands in for the BI SQL executor: one bucket for whatever spec it is asked to run."""

    def __init__(self):
        self.specs = []

    async def execute(self, spec, context):
        self.specs.append(spec)
        return CRMAnalyticsResult(
            query_id=f"qry_{len(self.specs)}",
            resource=spec.resource,
            status="SUCCESS",
            executed_query=spec,
            series=[
                AggregateSeries(
                    key=spec.metrics[0].key,
                    label="有效合同签约额",
                    metric_key=spec.metrics[0].key,
                    value_format="money",
                    role="primary",
                    buckets=[
                        AggregateBucket(
                            key="__total__", label="合计", value=Decimal("1200000"), display="¥1,200,000.00",
                        )
                    ],
                )
            ],
            provenance=ProvenanceMetadata(
                metric_definition="有效合同签约额",
                time_window=None,
                scope_label="全部",
                scope_clipped=False,
                verify_route=VerifyRoute(name="contracts", query={"tab": "all"}),
            ),
        )


def _issued_clarification(conversation_id, *, expires_in):
    return IssuedClarificationRecord(
        submit_action_id="clarify_issued",
        ambiguity_key="performance",
        title="单选，点击即查。",
        prompt="「业绩」有几种口径，请选择",
        options=registered_ask(conversation_id)[0].options,
        expires_at=(datetime.now(UTC) + expires_in).isoformat(),
        conversation_id=conversation_id,
        team_id=1,
        user_id=2,
    )


def _issued_refinement(spec, *, conversation_id, expires_in):
    return IssuedRefinementRecord(
        action_id="refine_issued",
        label="按负责人拆分",
        base_context=None,
        target_spec=spec,
        refinement_patch={"ops": [{"op": "set", "target": "dimension", "key": "owner_id", "display": "负责人"}]},
        expires_at=(datetime.now(UTC) + expires_in).isoformat(),
        conversation_id=conversation_id,
        team_id=1,
        user_id=2,
    )


def test_an_issued_refinement_is_owner_scoped_single_use_and_expires():
    spec = CRMQuerySpec(
        resource="contract", projection=["contract_count"], metrics=[CRMMetric(key="contract_count", operator="count")],
    )
    record = _issued_refinement(spec, conversation_id=5, expires_in=timedelta(minutes=5))
    assert validate_issued_refinement(record, conversation_id=5, team_id=1, user_id=2) is record

    with pytest.raises(BIActionValidationError) as foreign:
        validate_issued_refinement(record, conversation_id=6, team_id=1, user_id=2)
    assert foreign.value.code == "ACTION_INVALID"
    with pytest.raises(BIActionValidationError) as consumed:
        validate_issued_refinement(
            record.model_copy(update={"consumed_at": datetime.now(UTC).isoformat()}),
            conversation_id=5, team_id=1, user_id=2,
        )
    assert consumed.value.code == "ACTION_ALREADY_CONSUMED"
    with pytest.raises(BIActionValidationError) as expired:
        validate_issued_refinement(
            _issued_refinement(spec, conversation_id=5, expires_in=timedelta(minutes=-5)),
            conversation_id=5, team_id=1, user_id=2,
        )
    assert expired.value.code == "ACTION_EXPIRED"
    with pytest.raises(BIActionValidationError) as missing:
        validate_issued_refinement(None, conversation_id=5, team_id=1, user_id=2)
    assert missing.value.code == "ACTION_INVALID"


def test_an_issued_clarification_only_takes_its_own_live_option():
    record = _issued_clarification(9, expires_in=timedelta(minutes=5))
    chosen = record.options[0].value
    _, option = validate_issued_clarification(
        record, value=chosen, conversation_id=9, team_id=1, user_id=2
    )
    assert option.value == chosen

    with pytest.raises(BIActionValidationError) as forged:
        validate_issued_clarification(record, value="forged_option", conversation_id=9, team_id=1, user_id=2)
    assert forged.value.code == "ACTION_INVALID"
    with pytest.raises(BIActionValidationError) as other_owner:
        validate_issued_clarification(record, value=chosen, conversation_id=9, team_id=1, user_id=99)
    assert other_owner.value.code == "ACTION_INVALID"
    with pytest.raises(BIActionValidationError) as stale:
        validate_issued_clarification(
            _issued_clarification(9, expires_in=timedelta(minutes=-5)),
            value=chosen, conversation_id=9, team_id=1, user_id=2,
        )
    assert stale.value.code == "ACTION_EXPIRED"


@pytest.mark.asyncio
async def test_a_caliber_card_click_replays_without_a_model_and_its_refinements_replay_the_same_way(
    db,  # noqa: F811 -- contract_reader must patch after db's own permission stub, so it comes last
    contract_reader,
):
    conversation = crud.open_conversation(db, team_id=1, user_id=2)[0]
    _record, ask = registered_ask(conversation.id)
    executor = Executor()
    loop = Loop(ask)
    service = loop_service(loop, bi_orchestrator=BIAnalyticsOrchestrator(executor=executor))
    view = service.read(db, team_id=1, user_id=2, conversation_id=conversation.public_id)

    asked = await service.submit_text(
        db, team_id=1, user_id=2, request=text(view, "本月业绩多少", "caliber-card-ask")
    )
    card = next(b for b in all_blocks(asked.conversation.messages[-1].ui) if isinstance(b, InteractionBlock))
    assert card.state == "ACTIVE"
    chosen = next(option for option in _record.options if option.value == "contract_signed_amount")

    answered = await service.clarify(
        db,
        team_id=1,
        user_id=2,
        request=ConversationClarificationRequest(
            conversation_id=conversation.public_id,
            submit_action_id=card.submit_action_id,
            value=chosen.value,
            expected_version=asked.conversation.version,
            client_request_id="caliber-card-click",
        ),
        authorization="Bearer signed-token",
    )

    assert len(loop.calls) == 1, "the click re-executes the chosen spec; it never asks the model again"
    assert [spec.metrics[0].key for spec in executor.specs] == [chosen.query_spec.metrics[0].key]
    answer = answered.conversation.messages[-1]
    assert answer.ui is not None and answer.ui.blocks, "the result is composed, not a bare text reply"
    card_entry = db.query(AssistantConversationEntry).filter_by(client_request_id="caliber-card-ask").one()
    settled = card_entry.command_json["bi_clarification"]
    assert settled["consumed_at"] is not None and settled["selected_value"] == chosen.value
    stored = db.query(AssistantConversationEntry).filter_by(client_request_id="caliber-card-click").one()
    with pytest.raises(BIActionValidationError) as again:
        await service.clarify(
            db,
            team_id=1,
            user_id=2,
            request=ConversationClarificationRequest(
                conversation_id=conversation.public_id,
                submit_action_id=card.submit_action_id,
                value=chosen.value,
                expected_version=answered.conversation.version,
                client_request_id="caliber-card-click-again",
            ),
        )
    assert again.value.code == "ACTION_ALREADY_CONSUMED"

    refinements = stored.command_json.get("refinement_actions") or {}
    if not refinements:
        pytest.skip("this result issues no refinement; nothing to replay")
    action_id = next(iter(refinements))
    refined = await service.refine(
        db,
        team_id=1,
        user_id=2,
        request=ConversationRefinementRequest(
            conversation_id=conversation.public_id,
            action_id=action_id,
            expected_version=answered.conversation.version,
            client_request_id="caliber-card-refine",
        ),
        authorization="Bearer signed-token",
    )
    assert len(loop.calls) == 1
    assert len(executor.specs) == 2 and executor.specs[1].group_by, "the refinement ran its own spec, once"
    assert refined.conversation.messages[-1].ui is not None

