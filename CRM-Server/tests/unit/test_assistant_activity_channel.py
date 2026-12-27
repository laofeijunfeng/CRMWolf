"""Server acceptance of a model-nominated activity channel: the model names the kind, the server checks the quote."""
# ruff: noqa: RUF001

from app.services.assistant.activity_channel import HIGH_CONFIDENCE, resolve_channel
from app.services.assistant.llm_contracts import KindDecision

PHONE = "今天电话联系了客户，报价还在内部评估。"


def test_a_kind_named_with_confidence_and_a_quote_in_the_sentence_is_accepted() -> None:
    decision = KindDecision(kind="PHONE_FOLLOW_UP", confidence=HIGH_CONFIDENCE, evidence_quote="电话联系")
    resolved = resolve_channel(PHONE, decision, model_failed=False)
    assert resolved.status == "recognized"
    assert resolved.kind == "PHONE_FOLLOW_UP"
    assert resolved.source == "model"
    assert "电话联系" in resolved.source_text
    assert resolved.family == "FOLLOW_UP"
    assert "ONLINE_MEETING" not in resolved.options


def test_a_kind_named_without_enough_confidence_must_be_chosen() -> None:
    decision = KindDecision(kind="PHONE_FOLLOW_UP", confidence=HIGH_CONFIDENCE - 0.01, evidence_quote="电话联系")
    resolved = resolve_channel(PHONE, decision, model_failed=False)
    assert resolved.status == "required"
    assert resolved.kind is None
    assert resolved.status_label == "未识别 · 需要确认"
    assert resolved.options[0] == "PHONE_FOLLOW_UP"


def test_an_evidence_quote_that_is_not_in_the_sentence_is_no_evidence() -> None:
    decision = KindDecision(kind="WECHAT_FOLLOW_UP", confidence=0.95, evidence_quote="没说过的话")
    resolved = resolve_channel(PHONE, decision, model_failed=False)
    assert resolved.status == "required"
    assert resolved.kind is None
    assert "置信度" in resolved.reason


def test_without_a_usable_model_result_the_user_picks_from_every_kind() -> None:
    resolved = resolve_channel(PHONE, None, model_failed=True)
    assert resolved.status == "family_unclear"
    assert resolved.kind is None and resolved.options == ()


def test_two_channels_or_an_unclear_kind_ask_the_user() -> None:
    mixed = resolve_channel(
        "电话和微信都沟通了",
        KindDecision(kind="PHONE_FOLLOW_UP", confidence=0.95, evidence_quote="电话", channels=["PHONE_FOLLOW_UP", "WECHAT_FOLLOW_UP"]),
        model_failed=False,
    )
    assert mixed.status == "required" and mixed.kind is None and "多个渠道" in mixed.reason
    unclear = resolve_channel(
        "跟客户碰了一下", KindDecision(kind="UNCLEAR", confidence=0.4, reason="分不清是会议还是跟进"), model_failed=False
    )
    assert unclear.status == "family_unclear" and unclear.source_text == "分不清是会议还是跟进"


def test_a_meeting_nomination_stays_on_the_meeting_schema() -> None:
    text = "今天下午开了线上会议，讨论验收标准。"
    resolved = resolve_channel(text, KindDecision(kind="ONLINE_MEETING", confidence=0.9, evidence_quote="线上会议"), model_failed=False)
    assert resolved.status == "recognized" and resolved.family == "ONLINE_MEETING"
    assert resolved.options == ("ONLINE_MEETING", "OFFLINE_MEETING")
    unsure = resolve_channel(
        text, KindDecision(kind="ONLINE_MEETING", confidence=0.5, evidence_quote="开了会"), model_failed=False
    )
    assert unsure.status == "required" and unsure.options == ("ONLINE_MEETING", "OFFLINE_MEETING")


def test_a_follow_up_that_names_no_channel_is_an_ordinary_follow_up_when_the_model_says_so() -> None:
    text = "跟河南双汇聊了二期预算，下周三再对一次口径。"
    resolved = resolve_channel(
        text, KindDecision(kind="OTHER_FOLLOW_UP", confidence=0.8, evidence_quote="下周三再对一次口径"), model_failed=False
    )
    assert resolved.status == "recognized" and resolved.kind == "OTHER_FOLLOW_UP"
