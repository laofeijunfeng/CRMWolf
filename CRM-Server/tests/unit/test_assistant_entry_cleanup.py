"""What the 3.0 entry does with work the 2.0 classifier left behind (CRM-297): nothing of it executes, the
owner sees the product's existing failure words, and the conversation is never left busy."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese user-facing copy.


from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

from app.crud import assistant_conversation as crud
from app.models.assistant import AssistantTask
from app.models.assistant_conversation import AssistantConversationEntry
from app.schemas.assistant_conversation import ConversationChoiceRequest
from app.services.assistant.conversation import ConversationService
from app.utils.time import business_now
from tests.unit.test_assistant_conversation import (
    cid,
    db,  # noqa: F401 -- db fixture
    owner_conversation,
    text,
)


class InterruptedLoop:
    async def run(self, session, **kwargs):
        raise asyncio.CancelledError


def _park_between_windows(entry, conversation):
    """The process died after the entry was stored: its lease ran out and nothing is in flight."""
    entry.state = "ROUTED"
    conversation.lease_expires_at = business_now() - timedelta(seconds=1)
    return entry


async def test_a_sentence_the_2_0_classifier_decided_is_not_executed_on_resume(db):  # noqa: F811
    service = ConversationService(loop_runner=InterruptedLoop())
    state = service.open(db, team_id=1, user_id=2)
    with pytest.raises(asyncio.CancelledError):
        await service.submit_text(db, team_id=1, user_id=2, request=text(state, "刚和睿狐科技通了电话"))
    conversation = owner_conversation(db)
    entry = _park_between_windows(db.query(AssistantConversationEntry).one(), conversation)
    # What the 2.0 classifier stored: a boundary decision naming the draft to continue.
    entry.decision_json = {
        "semantic_plan": {
            "speech_act": "PROVIDE_SUPPLEMENT", "business_object": "CUSTOMER_ACTIVITY", "operation": "CREATE",
        },
        "task_relation": "CONTINUE_TASK", "route": "WORKFLOW", "boundary": "CONTINUE", "confidence": 0.95,
    }
    db.commit()

    resumed = await ConversationService(loop_runner=InterruptedLoop()).resume(
        db, team_id=1, user_id=2, conversation_id=cid(db)
    )

    message = resumed.conversation.messages[-1]
    assert message.error_code == "INTERNAL_ERROR"
    assert message.retryable is False, "nobody can resume work the old entry alone knew how to do"
    assert db.query(AssistantTask).count() == 0
    db.refresh(entry)
    assert entry.state == "READY" and entry.error_code == "INTERNAL_ERROR"
    assert resumed.conversation.has_pending_request is False, "the conversation is free for the next sentence"
    assert "按旧版本处理时中断" not in message.text, "the internal reason stays in the server log"


async def test_a_boundary_card_the_2_0_classifier_issued_only_still_cancels(db):  # noqa: F811
    service = ConversationService()
    state = service.open(db, team_id=1, user_id=2)
    conversation = owner_conversation(db)
    entry, execute, lease_version = crud.claim(
        db,
        conversation,
        key="legacy-boundary-0001",
        payload={"operation": "text", "text": "这句是接着刚才，还是另记一件？"},
        text="把时间改成下午三点",
        expected_version=state.version,
    )
    assert execute
    entry.reply_text = "这句是接着刚才，还是另记一件？"
    entry.state = "CHOICE"
    crud.save(db, conversation, entry, finish=True, pending_choice=entry.public_id, lease_version=lease_version)
    assert conversation.pending_choice_id == entry.public_id

    for choice in ("CONTINUE", "NEW"):
        with pytest.raises(crud.ConversationConflict) as refused:
            await service.choose(
                db,
                team_id=1,
                user_id=2,
                request=ConversationChoiceRequest(
                    conversation_id=cid(db),
                    entry_id=entry.public_id,
                    choice=choice,
                    expected_version=owner_conversation(db).version,
                    client_request_id=f"legacy-boundary-{choice}",
                ),
            )
        assert str(refused.value) == "这个选择已过期，请同步最新会话。"
    assert db.query(AssistantTask).count() == 0

    cancelled = await service.choose(
        db,
        team_id=1,
        user_id=2,
        request=ConversationChoiceRequest(
            conversation_id=cid(db),
            entry_id=entry.public_id,
            choice="CANCEL",
            expected_version=owner_conversation(db).version,
            client_request_id="legacy-boundary-CANCEL",
        ),
    )
    assert cancelled.conversation.pending_choice is None
    assert cancelled.conversation.messages[-1].text == "当前这件已停下，之前的对话仍保留。"
