"""Capability Registry: the one declaration of what the sales assistant can write.

One entry per capability: the activity flow plus each direct-create entity. Intent routing, the shared
entity flow (``entity_tasks``), profile proposals, the UI projection and ``GET /v1/assistant/capabilities``
all read it. A new entity is one ``entity_forms/<kind>.py`` module plus one entry here.

How an entry is served:

- Dispatch (prepare / validate / write / describe_existing) is ``form``, an ``EntityFormModule``; the shared
  ``entity_tasks`` flow drives every entity through it, so a capability never names its own handler.
- Post-activity proposals: an entity with a ``profile`` may be opened from the profile list that follows a
  written activity; ``nominable`` says whether the extraction model may name it directly.

This module is a leaf: it imports the form modules, never the flows that consume it.
"""
# ruff: noqa: RUF001, RUF003 -- Chinese user-facing copy uses native punctuation.

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Final, Literal

from app.services.assistant.entity_forms import (
    EntityFormModule,
    contact,
    contact_supplement,
    customer,
    deployment,
    invoice_title,
    opportunity,
)

if TYPE_CHECKING:
    from app.schemas.assistant_conversation import ConversationMessage
    from app.services.agent.semantic_plan import BusinessObject, Operation, SpeechAct
    from app.services.agent.ui.schemas import ActionResultBlock
    from app.services.assistant.contracts import EntityKind, TaskKind

CUSTOMER_ACTIVITY: Final = "customer_activity"
CONTACT_CREATE: Final = "contact_create"
CONTACT_SUPPLEMENT: Final = "contact_supplement"
INVOICE_TITLE_CREATE: Final = "invoice_title_create"
DEPLOYMENT_CREATE: Final = "deployment_create"
OPPORTUNITY_CREATE: Final = "opportunity_create"
CUSTOMER_CREATE: Final = "customer_create"

CustomerRight = Literal["view", "contact", "billing"]
# 80/20 escape hatch (server half): a capability may reshape its own result block, never add block types.
ResultHook = Callable[["ConversationMessage", "ActionResultBlock"], "ActionResultBlock"]


@dataclass(frozen=True)
class Intent:
    """The semantic-plan triple that names this capability (explicit `/` actions replay it)."""

    speech_act: SpeechAct
    business_object: BusinessObject
    operation: Operation


@dataclass(frozen=True)
class Receipt:
    """The written-record card: title, the record line's label and the customer-page tab it opens."""

    title: str
    label: str
    customer_tab: str | None


@dataclass(frozen=True)
class ProfileSpec:
    """How a post-activity profile proposal row shows this kind."""

    row_label: str
    field_labels: Mapping[str, str]
    # The proposal model may nominate it directly; otherwise it is only reached by matching.
    nominable: bool
    # Extra summary prefixes the model tends to repeat in front of the row text.
    summary_prefixes: tuple[str, ...] = ()


@dataclass(frozen=True, kw_only=True)
class Capability:
    kind: TaskKind
    business_action: str
    # The noun the assistant uses for it in sentences (「我可以…新建联系人」, 「存为联系人」).
    task_label: str
    slash_label: str
    description: str
    keywords: tuple[str, ...]
    intent: Intent
    # Shown instead of model prose whenever the compiler had to prune this capability's blocks.
    fallback_prompt: str
    # Role permission needed to start it; None when only object-level rights apply.
    create_permission: str | None = None
    create_denied: str = ""
    # Pinyin initials shown at the right of the `/` row; the same letters already match while typing.
    abbr: str = ""


@dataclass(frozen=True, kw_only=True)
class EntityCapability(Capability):
    kind: EntityKind
    form: EntityFormModule
    # Frozen form key that names the record on a receipt.
    name_key: str
    # 「新建联系人」; also the cancel message suffix and the form title.
    title: str
    # Label of a parked draft in 「待补充」.
    draft_label: str
    # Saved-message title for a fresh record: 「<saved_title>：<name>」.
    saved_title: str
    # Object right on the bound customer; None when the capability creates the customer itself.
    customer_right: CustomerRight | None
    # Refusal when the object right is missing; ``{name}`` is the customer's name.
    customer_denied: str = ""
    receipt: Receipt
    profile: ProfileSpec | None = None
    # Optional fields the form may fold under a titled group; required fields always stay visible.
    field_groups: tuple[tuple[str, tuple[str, ...]], ...] = ()
    result_hook: ResultHook | None = field(default=None, compare=False)


def _entity(
    form: EntityFormModule,
    *,
    business_action: str,
    name_key: str,
    intent: Intent,
    slash: tuple[str, str, tuple[str, ...]],
    customer_right: CustomerRight | None,
    receipt: Receipt,
    customer_denied: str = "",
    create_permission: str | None = None,
    create_denied: str = "",
    title: str | None = None,
    task_label: str | None = None,
    profile: ProfileSpec | None = None,
    saved_title: str | None = None,
    field_groups: tuple[tuple[str, tuple[str, ...]], ...] = (),
) -> EntityCapability:
    title = title or f"新建{form.LABEL}"
    slash_label, description, keywords = slash
    return EntityCapability(
        kind=form.KIND, business_action=business_action, task_label=task_label or form.LABEL,
        slash_label=slash_label, description=description, keywords=keywords, intent=intent,
        fallback_prompt=f"{title}的表单暂时无法显示，请刷新后继续填写",
        create_permission=create_permission, create_denied=create_denied, abbr=keywords[-1],
        form=form, name_key=name_key, title=title, draft_label=title if title.startswith("补充") else form.LABEL,
        saved_title=saved_title or f"{form.LABEL}已保存",
        customer_right=customer_right, customer_denied=customer_denied,
        receipt=receipt, profile=profile, field_groups=field_groups,
    )


_CONTACT_DENIED = "你没有管理客户“{name}”联系人的权限"
_BILLING_DENIED = "你没有修改客户“{name}”开票或部署信息的权限"

ACTIVITY = Capability(
    kind=CUSTOMER_ACTIVITY, business_action="record_activity", task_label="跟进",
    slash_label="记跟进", description="记录客户沟通、技术排查或会议跟进",
    keywords=("跟进", "记录", "activity", "followup", "jgj"),
    intent=Intent("ASSERT_EVENT", "CUSTOMER_ACTIVITY", "CREATE"),
    fallback_prompt="这条跟进的卡片暂时无法显示，请刷新后继续处理",
    abbr="jgj",
)
_ENTITIES: tuple[EntityCapability, ...] = (
    _entity(
        contact.FORM, business_action="create_contact", name_key="name",
        intent=Intent("REQUEST_ACTION", "CONTACT", "CREATE"),
        slash=("新建联系人", "为客户新增联系人信息", ("联系人", "新建", "contact", "lxr")),
        customer_right="contact", customer_denied=_CONTACT_DENIED,
        receipt=Receipt("联系人已保存", "联系人", "contacts"),
        profile=ProfileSpec("新建联系人", MappingProxyType({
            "name": "姓名", "gender": "性别", "position": "职位", "mobile": "手机号", "email": "邮箱",
            "wechat_id": "微信", "is_decision_maker": "关键决策人", "reports_to": "汇报对象", "remark": "备注",
        }), nominable=True),
        field_groups=(("联系方式", ("email", "wechat_id")), ("组织关系", ("is_decision_maker", "reports_to")),
                      ("备注", ("remark",))),
    ),
    _entity(
        contact_supplement.FORM, business_action="supplement_contact", name_key="name",
        intent=Intent("REQUEST_ACTION", "CONTACT", "TRANSITION"),
        slash=("补充联系人", "为已有联系人补充电话、职位等资料",
               ("补充", "联系人", "contact", "supplement", "bclxr")),
        customer_right="contact", customer_denied=_CONTACT_DENIED, title="补充联系人资料",
        receipt=Receipt("联系人资料已补充", "联系人", "contacts"),
        profile=ProfileSpec("更新已有联系人", MappingProxyType({
            "name": "姓名", "mobile": "手机号", "email": "邮箱", "wechat_id": "微信", "reports_to": "汇报对象",
            "remark": "追加备注",
        }), nominable=False, summary_prefixes=("补充已有联系人：", "补充已有联系人:", "补充 ", "更新 ")),
    ),
    _entity(
        invoice_title.FORM, business_action="create_invoice_title", name_key="title",
        intent=Intent("REQUEST_ACTION", "INVOICE_TITLE", "CREATE"),
        slash=("新建开票抬头", "登记客户开票抬头与税号", ("开票", "抬头", "发票", "invoice", "kp")),
        customer_right="billing", customer_denied=_BILLING_DENIED,
        create_permission="invoice:title:create", create_denied="你没有新建开票抬头的权限",
        receipt=Receipt("开票抬头已保存", "开票抬头", "invoice_titles"),
        profile=ProfileSpec("新建开票抬头", MappingProxyType({
            "title_type": "抬头类型", "title": "开票抬头", "taxpayer_id": "纳税人识别号", "bank_name": "开户行",
            "bank_account": "开户账号", "address": "开票地址", "phone": "电话",
        }), nominable=True),
        field_groups=(("银行与地址", ("bank_name", "bank_account", "address", "phone")),),
    ),
    _entity(
        deployment.FORM, business_action="create_deployment", name_key="deployment_name",
        intent=Intent("REQUEST_ACTION", "DEPLOYMENT_INFO", "CREATE"),
        slash=("新建部署信息", "记录客户环境或部署配置", ("部署", "环境", "deployment", "bs")),
        customer_right="billing", customer_denied=_BILLING_DENIED,
        receipt=Receipt("部署信息已保存", "部署信息", "deployments"),
        profile=ProfileSpec("新建部署信息", MappingProxyType({
            "deployment_name": "部署名称", "server_address": "服务器地址", "is_default": "默认部署",
            "authorized_users": "授权人数",
        }), nominable=True),
        field_groups=(("更多设置", ("is_default",)),),
    ),
    _entity(
        opportunity.FORM, business_action="create_opportunity", name_key="opportunity_name",
        intent=Intent("REQUEST_ACTION", "OPPORTUNITY", "CREATE"),
        slash=("新建商机", "为客户创建新的销售商机", ("商机", "机会", "opportunity", "sj")),
        customer_right="view", customer_denied="你没有查看客户“{name}”的权限",
        create_permission="opportunity:create", create_denied="你没有新建商机的权限",
        receipt=Receipt("商机已创建", "商机", None),
        field_groups=(("更多信息", ("subscription_years", "decision_maker_count", "stage_id")),),
    ),
    _entity(
        customer.FORM, business_action="create_customer", name_key="account_name",
        intent=Intent("REQUEST_ACTION", "CUSTOMER", "CREATE"),
        slash=("新建客户", "录入新客户档案", ("客户", "新建", "customer", "kh")),
        customer_right=None, create_permission="customer:create", create_denied="你没有新建客户的权限",
        receipt=Receipt("客户已创建", "客户", None), saved_title="客户已创建",
        field_groups=(("更多资料", ("industry", "address")),),
    ),
)

REGISTRY: tuple[Capability, ...] = (ACTIVITY, *_ENTITIES)
ENTITIES: Mapping[str, EntityCapability] = MappingProxyType({entry.kind: entry for entry in _ENTITIES})
BY_KIND: Mapping[str, Capability] = MappingProxyType({entry.kind: entry for entry in REGISTRY})


def capability(kind: str) -> Capability:
    return BY_KIND[kind]


def entity_capability(kind: str) -> EntityCapability:
    return ENTITIES[kind]


def entity_kind_for(business_object: str, operation: str) -> EntityKind | None:
    """The direct-create entity a semantic plan names, if any."""

    for entry in _ENTITIES:
        if entry.intent.business_object == business_object and entry.intent.operation == operation:
            return entry.kind
    return None


def creatable_labels() -> tuple[str, ...]:
    """Entity nouns for 「也可以新建…」, in registry order."""

    return tuple(entry.task_label for entry in _ENTITIES if entry.intent.operation == "CREATE")


@dataclass(frozen=True)
class CompiledCapabilities:
    actions: tuple[dict[str, object], ...]
    fingerprint: str


def compile_capabilities(permission_codes: Iterable[str]) -> CompiledCapabilities:
    """The `/` actions a role may start, with a fingerprint that changes only when that list does.

    Role visibility only: object-level rights (this customer's contacts, billing) are checked on write.
    """

    codes = frozenset(permission_codes)
    actions: tuple[dict[str, object], ...] = tuple(
        {
            "kind": entry.kind,
            "business_action": entry.business_action,
            "label": entry.slash_label,
            "description": entry.description,
            "keywords": list(entry.keywords),
            "abbr": entry.abbr or None,
        }
        for entry in REGISTRY
        if entry.create_permission is None or entry.create_permission in codes
    )
    canonical = json.dumps(actions, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return CompiledCapabilities(actions=actions, fingerprint=hashlib.sha256(canonical.encode()).hexdigest())
