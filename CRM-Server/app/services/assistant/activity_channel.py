"""Server acceptance of a model-nominated customer activity channel.

The model names the kind of a logged communication and how sure it is. This module decides whether that
nomination can be frozen, or whether the user must choose: a canonical kind named with enough confidence and
an evidence quote that is in the sentence is accepted; anything else asks. Nothing here reads the sentence.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.services.customer_activity_kinds import CustomerActivityKind, get_activity_kind_meta

if TYPE_CHECKING:
    from app.services.assistant.llm_contracts import KindDecision

# ruff: noqa: RUF001

HIGH_CONFIDENCE = 0.8

FOLLOW_UP_KINDS: tuple[str, ...] = (
    CustomerActivityKind.PHONE_FOLLOW_UP,
    CustomerActivityKind.WECHAT_FOLLOW_UP,
    CustomerActivityKind.EMAIL_FOLLOW_UP,
    CustomerActivityKind.VISIT_FOLLOW_UP,
    CustomerActivityKind.OTHER_FOLLOW_UP,
)
MEETING_KINDS: tuple[str, ...] = (
    CustomerActivityKind.ONLINE_MEETING,
    CustomerActivityKind.OFFLINE_MEETING,
)
CANONICAL_KINDS = frozenset(FOLLOW_UP_KINDS + MEETING_KINDS)


def crosses_activity_family(current: object, kind: str) -> bool:
    """Meeting and follow-up kinds carry different content; switching between them is a re-edit."""

    return current in CANONICAL_KINDS and (current in MEETING_KINDS) != (kind in MEETING_KINDS)

ChannelStatus = Literal["recognized", "required", "family_unclear"]
ChannelSource = Literal["model", "user"]
ActivityFamily = Literal["FOLLOW_UP", "ONLINE_MEETING", "OFFLINE_MEETING", "UNCLEAR"]


@dataclass(frozen=True)
class ChannelResolution:
    """What the server will freeze. A nomination is not itself a command."""

    status: ChannelStatus
    family: ActivityFamily
    kind: str | None
    source: ChannelSource | None
    confidence: float | None
    quote: str | None
    reason: str
    status_label: str
    source_text: str
    options: tuple[str, ...]


@dataclass(frozen=True)
class KindChoice:
    """One concrete activity kind offered when the family is unclear."""

    kind: str
    group: str
    description: str


ACTIVITY_KIND_CHOICES: tuple[KindChoice, ...] = (
    KindChoice(CustomerActivityKind.ONLINE_MEETING, "会议", "远程会议"),
    KindChoice(CustomerActivityKind.OFFLINE_MEETING, "会议", "当面开会"),
    KindChoice(CustomerActivityKind.PHONE_FOLLOW_UP, "跟进", "电话沟通"),
    KindChoice(CustomerActivityKind.WECHAT_FOLLOW_UP, "跟进", "微信 / 企业微信"),
    KindChoice(CustomerActivityKind.EMAIL_FOLLOW_UP, "跟进", "邮件往来"),
    KindChoice(CustomerActivityKind.VISIT_FOLLOW_UP, "跟进", "上门拜访、面谈"),
    KindChoice(CustomerActivityKind.OTHER_FOLLOW_UP, "跟进", "以上都不是"),
)


def kind_label(kind: str) -> str:
    return str(get_activity_kind_meta(kind)["label"])


def kind_choice_candidates() -> list[dict[str, object]]:
    """The single card the Web renders when the activity family is unclear."""

    return [
        {
            "id": choice.kind,
            "label": kind_label(choice.kind),
            "description": choice.description,
            "group": choice.group,
        }
        for choice in ACTIVITY_KIND_CHOICES
    ]


def structuring_kind(activity_kind: str | None) -> str:
    """Map a canonical follow-up onto the follow-up structuring schema."""

    if activity_kind in MEETING_KINDS:
        return activity_kind or "ONLINE_MEETING"
    return "FOLLOW_UP"


def resolve_channel(
    text: str,
    decision: KindDecision | None,
    *,
    model_failed: bool,
) -> ChannelResolution:
    """Accept the model's nomination of the kind, or ask the user to choose."""

    if model_failed or decision is None:
        return _family_unclear("模型结果不可用")
    quote = decision.evidence_quote.strip()
    # An evidence quote that is not in the sentence is no evidence.
    if quote and quote not in (text or ""):
        quote = ""
    if decision.kind == "UNCLEAR":
        return _family_unclear(decision.reason or "活动类型不清楚")
    if decision.kind not in CANONICAL_KINDS:
        return _required(decision, text, "活动类型不在可写范围")
    if len(set(decision.channels)) >= 2:
        return _required(decision, text, "原文同时出现多个渠道", quote=quote)
    confident = decision.confidence >= HIGH_CONFIDENCE and bool(quote)
    if not confident:
        return _required(decision, text, "渠道置信度不足或没有可用引用", quote=quote or None)
    return _recognized(
        decision.kind,
        source="model",
        confidence=decision.confidence,
        quote=quote,
        status_label="已识别",
    )


def _nominated_channels(decision: KindDecision) -> list[str]:
    values: list[str] = []
    if decision.kind in CANONICAL_KINDS:
        values.append(decision.kind)
    for kind in decision.channels:
        if kind in CANONICAL_KINDS and kind not in values:
            values.append(kind)
    return values


def _meeting_family(decision: KindDecision) -> bool:
    """Whether the model leaned towards a meeting, which narrows the choices the user is offered."""

    return decision.kind in MEETING_KINDS or any(kind in MEETING_KINDS for kind in decision.channels)


def _recognized(
    kind: str,
    *,
    source: ChannelSource,
    confidence: float | None,
    quote: str | None,
    status_label: str,
) -> ChannelResolution:
    family: ActivityFamily = kind if kind in MEETING_KINDS else "FOLLOW_UP"
    origin = "AI" if source == "model" else "你选择"
    source_text = f"{origin} · 从“{quote}”中识别" if quote else f"{origin} · 从原文中识别"
    return ChannelResolution(
        status="recognized",
        family=family,
        kind=kind,
        source=source,
        confidence=confidence,
        quote=quote,
        reason="",
        status_label=status_label,
        source_text=source_text,
        options=MEETING_KINDS if kind in MEETING_KINDS else FOLLOW_UP_KINDS,
    )


def _required(
    decision: KindDecision, text: str, reason: str, *, quote: str | None = None
) -> ChannelResolution:
    del text
    meeting = _meeting_family(decision)
    options = MEETING_KINDS if meeting else FOLLOW_UP_KINDS
    family: ActivityFamily = "ONLINE_MEETING" if meeting else "FOLLOW_UP"
    if decision.kind == "OFFLINE_MEETING":
        family = "OFFLINE_MEETING"
    detail = reason if not quote else f"{reason}：{quote}"
    return ChannelResolution(
        status="required",
        family=family,
        kind=None,
        source=None,
        confidence=None,
        quote=quote,
        reason=reason,
        status_label="未识别 · 需要确认",
        source_text=detail,
        options=options,
    )


def _family_unclear(reason: str) -> ChannelResolution:
    return ChannelResolution(
        status="family_unclear",
        family="UNCLEAR",
        kind=None,
        source=None,
        confidence=None,
        quote=None,
        reason=reason,
        status_label="未识别 · 需要确认",
        source_text=reason,
        options=(),
    )


def apply_channel_resolution(draft: object, resolution: ChannelResolution) -> object:
    """Copy a follow-up or meeting resolution onto the task draft."""

    origin = kind_label(resolution.kind) if resolution.kind is not None else None
    return draft.model_copy(
        update={
            "channel_status": None if resolution.status == "family_unclear" else resolution.status,
            "channel_kind": resolution.kind,
            "channel_source": resolution.source,
            "channel_quote": resolution.quote,
            "channel_reason": resolution.reason or None,
            "channel_confidence": resolution.confidence,
            "channel_status_label": resolution.status_label,
            "channel_source_text": resolution.source_text,
            "channel_options": list(resolution.options),
            "channel_origin_label": origin,
        }
    )


def selected_kind(kind: str) -> ChannelResolution:
    """A concrete kind the user picked on the type card; same-family edits stay open."""

    if kind not in CANONICAL_KINDS:
        raise ValueError("unknown activity kind")
    label = kind_label(kind)
    family: ActivityFamily = kind if kind in MEETING_KINDS else "FOLLOW_UP"
    options = MEETING_KINDS if kind in MEETING_KINDS else FOLLOW_UP_KINDS
    return ChannelResolution(
        status="recognized",
        family=family,
        kind=kind,
        source="user",
        confidence=None,
        quote=None,
        reason="",
        status_label="已选择",
        source_text=f"你选择：{label}",
        options=options,
    )
