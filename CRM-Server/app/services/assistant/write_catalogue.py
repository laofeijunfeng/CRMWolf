# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

"""Write nomination capabilities, compiled for the conversation loop.

ADR 0011 §4: the loop model may only name a write capability the server exposes; the server decides
whether the nomination is legal (permission, mode, at least one read) and opens the task itself. This
module is the loop's vocabulary over the capability registry. Who may start a write, which writes are not
opened and the page each of them points at are declared once in ``app.services.write_policy``; the flows
that consume this module import it, never the other way around.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, TypeAlias

from app.services import write_policy
from app.services.assistant.capability_registry import REGISTRY, entity_capability
from app.services.assistant.contracts import EntityKind

# The loop may name the two activity capabilities and every registered entity kind, and nothing else.
WriteCapabilityKey: TypeAlias = Literal["activity", "activity_from_image"] | EntityKind

# The capability the loop names for 「记跟进」 and 「记会议纪要」: one task kind, the kind is decided downstream.
ACTIVITY_KEY: Final = "activity"
# The screenshot is present and the sentence does not say whether it is a record or a profile: keep the
# existing task-level choice instead of forcing one capability.
IMAGE_KEY: Final = "activity_from_image"


@dataclass(frozen=True)
class WriteCapability:
    key: str
    label: str
    description: str
    # The task kind opened for this key; the screenshot key opens the activity task with the intent choice.
    task_kind: str
    needs_choice: bool = False


def _capabilities() -> tuple[WriteCapability, ...]:
    items: list[WriteCapability] = [
        WriteCapability(
            key=ACTIVITY_KEY,
            label="记跟进或会议纪要",
            description="把刚发生的一次客户沟通（跟进、电话、微信、拜访、线上或线下会议）整理成记录，先出确认卡",
            task_kind="customer_activity",
        ),
        WriteCapability(
            key=IMAGE_KEY,
            label="看截图记一条沟通或资料",
            description="带了聊天截图，但这句话没说清是记跟进还是存资料：先开任务，再让用户选",
            task_kind="customer_activity",
            needs_choice=True,
        ),
    ]
    for entry in REGISTRY:
        if entry.kind == "customer_activity":
            continue
        entity = entity_capability(entry.kind)
        items.append(
            WriteCapability(
                key=entry.kind,
                label=entity.title,
                description=entry.description,
                task_kind=entry.kind,
            )
        )
    return tuple(items)


CAPABILITIES: tuple[WriteCapability, ...] = _capabilities()
BY_KEY: dict[str, WriteCapability] = {item.key: item for item in CAPABILITIES}


def write_capabilities(permission_codes: Iterable[str]) -> list[dict[str, object]]:
    """The capabilities this caller's role may start (write policy ``may_start``), with what each records."""

    codes = frozenset(permission_codes)
    return [
        {"key": item.key, "label": item.label, "description": item.description}
        for item in CAPABILITIES
        if write_policy.may_start(item.task_kind, codes)
    ]


def allowed_keys(permission_codes: Iterable[str]) -> frozenset[str]:
    return frozenset(str(item["key"]) for item in write_capabilities(permission_codes))


def capability_for(key: str) -> WriteCapability | None:
    return BY_KEY.get(key)


if TYPE_CHECKING:
    from collections.abc import Iterable


__all__ = [
    "ACTIVITY_KEY",
    "BY_KEY",
    "CAPABILITIES",
    "IMAGE_KEY",
    "WriteCapability",
    "WriteCapabilityKey",
    "allowed_keys",
    "capability_for",
    "write_capabilities",
]
