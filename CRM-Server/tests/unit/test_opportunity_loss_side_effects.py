from types import SimpleNamespace


def test_enqueue_opportunity_loss_side_effects_preserves_business_payload(monkeypatch):
    from app.services import opportunity_loss_side_effect_service as service

    calls = []
    opportunity = SimpleNamespace(
        id=17,
        team_id=3,
        customer_id=29,
        owner_id="41",
        opportunity_name="年度续费项目",
    )
    customer = SimpleNamespace(account_name="北方科技")

    monkeypatch.setattr(service.customer_crud, "get_by_id", lambda *args: customer)
    monkeypatch.setattr(
        service.outbound_notification_job_service,
        "queue_committed",
        lambda db, **kwargs: calls.append(("notify", kwargs)),
    )

    service.enqueue_opportunity_loss_side_effects(
        object(), opportunity, actor_id="41", loss_reason="预算冻结"
    )

    assert calls == [
        (
            "notify",
            {
                "team_id": 3,
                "event_type": service.OutboundNotificationEventType.OPPORTUNITY_LOST,
                "business_type": "OPPORTUNITY",
                "business_id": 17,
                "recipient_user_ids": ["41"],
                "actor_id": "41",
                "payload_json": {
                    "opportunity_name": "年度续费项目",
                    "customer_name": "北方科技",
                    "loss_reason": "预算冻结",
                },
            },
        )
    ]
