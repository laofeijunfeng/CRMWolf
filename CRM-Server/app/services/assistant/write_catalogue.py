# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

"""Write nomination capabilities and page targets, compiled for the conversation loop.

ADR 0011 §4: the loop model may only name a write capability the server exposes; the server decides
whether the nomination is legal (permission, mode, at least one read) and opens the task itself. This
module is the single declaration of that vocabulary. It imports the capability registry only; the flows
that consume it import it, never the other way around.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, TypeAlias

from app.services.assistant.capability_registry import REGISTRY, capability, entity_capability
from app.services.assistant.contracts import EntityKind

# The loop may name the two activity capabilities and every registered entity kind, and nothing else.
WriteCapabilityKey: TypeAlias = Literal["activity", "activity_from_image"] | EntityKind
PageKey = Literal["leads", "payments", "contracts", "invoices", "customers", "follow_up_tasks"]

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
    # Role permission needed to start it; None when only object-level rights apply.
    create_permission: str | None
    create_denied: str = ""
    needs_choice: bool = False

@dataclass(frozen=True)
class PageTarget:
    key: str
    message: str
    page: str
    label: str


def _capabilities() -> tuple[WriteCapability, ...]:
    activity = capability("customer_activity")
    items: list[WriteCapability] = [
        WriteCapability(
            key=ACTIVITY_KEY,
            label="记跟进或会议纪要",
            description="记录客户沟通、拜访、会议纪要或计划中的跟进拜访（如“下周三拜访某客户”），包括电话、微信、拜访、线上或线下会议，先出确认卡；带了截图但这句话已说清是记跟进或纪要的，也用这个",
            task_kind="customer_activity",
            create_permission=activity.create_permission,
            create_denied=activity.create_denied,
        ),
        WriteCapability(
            key=IMAGE_KEY,
            label="看截图记一条沟通或资料",
            description="带了聊天截图，但这句话没说清是记跟进还是存资料：先开任务，再让用户选",
            task_kind="customer_activity",
            create_permission=activity.create_permission,
            create_denied=activity.create_denied,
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
                create_permission=entry.create_permission,
                create_denied=entry.create_denied,
            )
        )
    return tuple(items)


CAPABILITIES: tuple[WriteCapability, ...] = _capabilities()
BY_KEY: dict[str, WriteCapability] = {item.key: item for item in CAPABILITIES}


def write_capabilities(permission_codes: Iterable[str]) -> list[dict[str, object]]:
    """The capabilities this caller's role may start: keys, labels and what each one records."""

    codes = frozenset(permission_codes)
    return [
        {"key": item.key, "label": item.label, "description": item.description}
        for item in CAPABILITIES
        if item.create_permission is None or item.create_permission in codes
    ]


def denied_write_capabilities(permission_codes: Iterable[str]) -> list[dict[str, str]]:
    """Writable capabilities this caller's role lacks create permission for, with server-owned reasons."""

    codes = frozenset(permission_codes)
    return [
        {
            "key": item.key,
            "label": item.label,
            "reason": item.create_denied or f"你没有{item.label}的权限",
        }
        for item in CAPABILITIES
        if item.create_permission is not None and item.create_permission not in codes
    ]


def allowed_keys(permission_codes: Iterable[str]) -> frozenset[str]:
    return frozenset(str(item["key"]) for item in write_capabilities(permission_codes))


def capability_for(key: str) -> WriteCapability | None:
    return BY_KEY.get(key)


# Unopened writes: the honest unknown names the page and says what cannot be done here (ADR 0011 §1).
PAGE_TARGETS: tuple[PageTarget, ...] = (
    PageTarget("leads", "新建线索请到线索管理", "leads", "线索管理"),
    PageTarget("payments", "登记回款请到回款管理", "payments", "回款管理"),
    PageTarget("contracts", "新建合同请到合同管理", "contracts", "合同管理"),
    PageTarget("invoices", "申请开票请到发票管理", "invoices", "发票管理"),
    PageTarget("customers", "客户资料和成员设置请到客户管理", "customers", "客户管理"),
    PageTarget("follow_up_tasks", "跟进任务请到客户追踪处理", "follow_up_tasks", "客户追踪"),
)
PAGE_BY_KEY: dict[str, PageTarget] = {item.key: item for item in PAGE_TARGETS}


def page_targets() -> list[dict[str, str]]:
    """What the model may name as `cannot_answer.page`; the copy and the link are the server's."""

    return [{"key": item.key, "label": item.label} for item in PAGE_TARGETS]


if TYPE_CHECKING:
    from collections.abc import Iterable


__all__ = [
    "ACTIVITY_KEY",
    "BY_KEY",
    "CAPABILITIES",
    "IMAGE_KEY",
    "PAGE_BY_KEY",
    "PAGE_TARGETS",
    "PageKey",
    "PageTarget",
    "WriteCapability",
    "WriteCapabilityKey",
    "allowed_keys",
    "capability_for",
    "denied_write_capabilities",
    "page_targets",
    "write_capabilities",
]
