"""Unit tests for CRM-272: sent message / action & @ customer chips + entity-only persistence."""
# ruff: noqa: RUF001 -- Tests assert exact Chinese user-facing copy.

from __future__ import annotations

import pytest

from app.models.assistant_conversation import AssistantConversation, AssistantConversationEntry
from app.models.customer import Customer
from app.schemas.assistant_conversation import ConversationTextRequest
from app.services.assistant.conversation import ConversationService
from tests.unit.test_assistant_conversation import Classifier, db, decision  # noqa: F401 -- db fixture


def _make_customer(db, *, team_id: int = 1, public_id: str, name: str, owner_id: str = "2") -> Customer:  # noqa: F811
    customer = Customer(
        team_id=team_id,
        public_id=public_id,
        account_name=name,
        city="上海",
        owner_id=owner_id,
        creator_id=owner_id,
    )
    db.add(customer)
    db.commit()
    db.refresh(customer)
    return customer


@pytest.mark.asyncio
async def test_entity_only_explicit_action_projects_user_message_on_reply_and_read(db):  # noqa: F811
    service = ConversationService(classifier=Classifier(decision()))
    initial = service.open(db, team_id=1, user_id=2)

    reply = await service.submit_text(
        db,
        team_id=1,
        user_id=2,
        request=ConversationTextRequest(
            text="",
            client_request_id="req-entity-only-1",
            expected_version=initial.version,
            explicit_action="contact_create",
        ),
    )

    user_messages = [m for m in reply.conversation.messages if m.role == "user"]
    assert len(user_messages) == 1
    assert user_messages[0].text == ""
    assert user_messages[0].explicit_action == "contact_create"
    assert user_messages[0].mentioned_customer is None

    reloaded = service.read(db, team_id=1, user_id=2)
    reloaded_user = [m for m in reloaded.messages if m.role == "user"]
    assert len(reloaded_user) == 1
    assert reloaded_user[0].explicit_action == "contact_create"
    assert reloaded_user[0].text == ""


@pytest.mark.asyncio
async def test_mentioned_customer_snapshot_survives_rename_delete_and_idempotent_retry(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        ConversationService,
        "_user_permission_codes",
        classmethod(lambda cls, _db, *, team_id, user_id: {"customer:view:own"}),
    )
    customer = _make_customer(db, public_id="cus_snap_1", name="睿狐科技有限公司", owner_id="2")
    service = ConversationService(classifier=Classifier(decision()))
    initial = service.open(db, team_id=1, user_id=2)

    req = ConversationTextRequest(
        text="同步最新报价",
        client_request_id="req-snap-1",
        expected_version=initial.version,
        explicit_action="customer_activity",
        mentioned_customer_public_id=customer.public_id,
    )
    reply = await service.submit_text(db, team_id=1, user_id=2, request=req)

    user_msg = next(m for m in reply.conversation.messages if m.role == "user")
    assert user_msg.explicit_action == "customer_activity"
    assert user_msg.mentioned_customer is not None
    assert user_msg.mentioned_customer.public_id == "cus_snap_1"
    assert user_msg.mentioned_customer.name == "睿狐科技有限公司"

    # Rename customer -> snapshot remains unchanged, and idempotent retry does not conflict.
    customer.account_name = "睿狐科技集团（已改名）"
    db.commit()

    reloaded = service.read(db, team_id=1, user_id=2)
    reloaded_msg = next(m for m in reloaded.messages if m.role == "user")
    assert reloaded_msg.mentioned_customer is not None
    assert reloaded_msg.mentioned_customer.name == "睿狐科技有限公司"

    retry_reply = await service.submit_text(db, team_id=1, user_id=2, request=req)
    retry_msg = next(m for m in retry_reply.conversation.messages if m.role == "user")
    assert retry_msg.mentioned_customer is not None
    assert retry_msg.mentioned_customer.name == "睿狐科技有限公司"

    # Delete customer -> snapshot still preserved.
    db.query(Customer).filter(Customer.id == customer.id).delete()
    db.commit()
    after_delete = service.read(db, team_id=1, user_id=2)
    after_delete_msg = next(m for m in after_delete.messages if m.role == "user")
    assert after_delete_msg.mentioned_customer is not None
    assert after_delete_msg.mentioned_customer.name == "睿狐科技有限公司"


def test_legacy_mention_backfill_checks_permission_and_degrades_without_leaking_name(db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        ConversationService,
        "_user_permission_codes",
        classmethod(lambda cls, _db, *, team_id, user_id: {"customer:view:own"}),
    )
    _make_customer(db, public_id="cus_own_1", name="可见客户有限公司", owner_id="2")
    _make_customer(db, public_id="cus_other_1", name="机密无权客户有限公司", owner_id="99")

    service = ConversationService(classifier=Classifier(decision()))
    service.open(db, team_id=1, user_id=2)
    conv = db.query(AssistantConversation).one()

    for idx, (cid, text_val) in enumerate(
        [
            ("cus_own_1", "跟进可见客户"),
            ("cus_other_1", "跟进无权客户"),
            ("cus_deleted_1", "跟进已删客户"),
        ],
        start=1,
    ):
        db.add(
            AssistantConversationEntry(
                public_id=f"acm_legacy_{idx}",
                conversation_id=conv.id,
                team_id=1,
                user_id=2,
                client_request_id=f"legacy-req-{idx}",
                input_fingerprint=f"fp-{idx}",
                user_text=text_val,
                state="DONE",
                command_json={"operation": "text", "text": text_val, "mentioned_customer_public_id": cid},
            )
        )
    db.commit()

    view = service.read(db, team_id=1, user_id=2)
    by_text = {m.text: m for m in view.messages if m.role == "user"}

    assert by_text["跟进可见客户"].mentioned_customer is not None
    assert by_text["跟进可见客户"].mentioned_customer.name == "可见客户有限公司"

    # Unauthorized customer must degrade to name=None (never leak "机密无权客户有限公司")
    assert by_text["跟进无权客户"].mentioned_customer is not None
    assert by_text["跟进无权客户"].mentioned_customer.public_id == "cus_other_1"
    assert by_text["跟进无权客户"].mentioned_customer.name is None

    # Deleted customer degrades to name=None
    assert by_text["跟进已删客户"].mentioned_customer is not None
    assert by_text["跟进已删客户"].mentioned_customer.public_id == "cus_deleted_1"
    assert by_text["跟进已删客户"].mentioned_customer.name is None


def test_unavailable_messages_fallback_preserves_entity_only_user_chips(db):  # noqa: F811
    service = ConversationService(classifier=Classifier(decision()))
    service.open(db, team_id=1, user_id=2)
    conv = db.query(AssistantConversation).one()
    row = AssistantConversationEntry(
        public_id="acm_unavail_1",
        conversation_id=conv.id,
        team_id=1,
        user_id=2,
        client_request_id="unavail-req-1",
        input_fingerprint="fp-unavail",
        user_text="",
        state="DONE",
        command_json={
            "operation": "text",
            "text": "",
            "explicit_action": "deployment_create",
            "mentioned_customer_public_id": "cus_u_1",
            "mentioned_customer_name": "星河科技",
        },
    )
    db.add(row)
    db.commit()

    msgs = service._unavailable_messages(row)
    assert len(msgs) == 2
    assert msgs[0].role == "user"
    assert msgs[0].explicit_action == "deployment_create"
    assert msgs[0].mentioned_customer is not None
    assert msgs[0].mentioned_customer.name == "星河科技"
    assert msgs[1].id == "acm_unavail_1:unavailable"
