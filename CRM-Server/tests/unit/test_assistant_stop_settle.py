"""A loop task cancelled after the owner pressed 停止生成 must still settle its entry (CRM-290 TC1104).

The browser aborts the SSE stream right after it asks the server to stop. The server-side task running the
turn is cancelled mid-await; without a settle path the entry stayed ROUTING with ``busy_entry_id`` set and
the conversation's composer was disabled until someone fixed the database by hand.
"""

from __future__ import annotations

import asyncio

import pytest

from app.crud import assistant_conversation as crud
from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.schemas.assistant_conversation import ConversationTextRequest
from app.services.assistant import conversation as conversation_module
from app.services.assistant.conversation import ConversationService
from tests.unit.test_assistant_conversation import _NoopVisionExtractor

# The shared in-memory database fixture (and its permission stub) lives next to the conversation seam tests.
pytest_plugins = ("tests.unit.test_assistant_conversation",)


class CancelledLoop:
    """A loop whose first nomination is cancelled while a stop is pending on the entry."""

    def __init__(self) -> None:
        self.calls = 0

    async def run(self, db, **kwargs):
        self.calls += 1
        conversation_module._LOOP_STOP_REQUESTS.add(kwargs["entry_public_id"])
        raise asyncio.CancelledError()


@pytest.mark.asyncio
async def test_a_cancelled_loop_settles_as_stopped_when_the_owner_asked_to_stop(db):
    service = ConversationService(loop_runner=CancelledLoop(), vision_extractor=_NoopVisionExtractor())
    state = service.open(db, team_id=1, user_id=2)
    request = ConversationTextRequest(
        conversation_id=state.public_id,
        text="这个月回款率为什么降了",
        client_request_id="stop-cancel-0001",
        expected_version=state.version,
    )

    reply = await service.submit_text(db, team_id=1, user_id=2, request=request)

    entry = db.query(AssistantConversationEntry).one()
    assert entry.state == "READY" and entry.reply_text == "已查到的结果保留，未完成部分未出结论。"
    assert entry.command_json["loop_outcome"] == {"kind": "stopped", "reason": None}
    assert entry.command_json["process_steps"][0]["status"] == "CANCELLED"
    conversation = db.query(AssistantConversation).one()
    assert conversation.busy_entry_id is None
    reply_message = reply.conversation.messages[-1]
    assert reply_message.text == "已查到的结果保留，未完成部分未出结论。"
    assert reply_message.ui is not None
    notice = next(block for block in reply_message.ui.blocks if block.type == "notice")
    assert notice.title == "已停止"


@pytest.mark.asyncio
async def test_a_cancelled_loop_without_a_stop_request_is_left_for_lease_recovery(db):
    class ShutdownLoop(CancelledLoop):
        async def run(self, db, **kwargs):
            raise asyncio.CancelledError()

    service = ConversationService(loop_runner=ShutdownLoop(), vision_extractor=_NoopVisionExtractor())
    state = service.open(db, team_id=1, user_id=2)
    request = ConversationTextRequest(
        conversation_id=state.public_id,
        text="这个月回款率为什么降了",
        client_request_id="stop-shutdown-0001",
        expected_version=state.version,
    )

    with pytest.raises(asyncio.CancelledError):
        await service.submit_text(db, team_id=1, user_id=2, request=request)

    # A process shutdown, not an owner stop: the entry stays claimable so the recovery scan re-runs it.
    assert db.query(AssistantConversationEntry).one().state == "ROUTING"
    conversation = db.query(AssistantConversation).one()
    assert crud.owned_entry(db, conversation, _busy_entry_id(db)) is not None


def _busy_entry_id(db):
    return db.query(AssistantConversation).one().busy_entry_id
