# ruff: noqa: RUF001 -- Chinese user-facing copy uses native punctuation.

"""Write policy: the one declaration of every CRM write's contract (CRM-306).

Every write is one ``WriteRule``: which surface it lives on, how a person confirms it, how a retry is
recognised as the same write, what happens when the outcome is uncertain and, for a write the assistant
may start, whether the loop may nominate it or only points at a page. The capability registry, the loop
catalogue, the loop and conversation nomination checks, entity tasks, proposals and the activity
confirmation all read this module; none of them keeps a private list. Adding a write is one rule here
plus ``tests/unit/test_write_policy.py``.

Role permission codes of assistant writes are any-of and live in ``WRITE_PERMISSIONS``; a single create
code that the capability registry already declares is read through :func:`role_codes` instead of being
repeated. A page write's role permission is the ``require_permission`` on its route, which the permission
catalog guard already covers. The table is a literal dict on purpose: the same guard counts the codes of a
``*_PERMISSIONS`` dict as the backend's check points.

Only the assistant contracts and the business-type constants are imported here. The flows that read
this module import it; it never imports them at load time.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, TypeAlias, get_args

from app.constants.business_types import BusinessType
from app.services.assistant.contracts import ENTITY_KINDS, ProposalKind

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

Surface: TypeAlias = Literal["assistant", "page"]
# ``direct``: the loop may nominate it. ``activity_proposal``: offered only after a written activity.
# ``not_opened``: the assistant only points at ``page``. ``None``: page bookkeeping the loop never names.
Nomination: TypeAlias = Literal["direct", "activity_proposal", "not_opened"]
Confirmation: TypeAlias = Literal[
    "signed_card", "entity_form", "proposal_card", "proposal_form", "page_dialog", "approval",
]
Idempotency: TypeAlias = Literal[
    "submission_fingerprint", "claim_effect", "task_hash", "command_execution", "approval_instance",
    "resource_version", "version_cas", "none",
]
UnknownHandling: TypeAlias = Literal[
    "reconcile_activity", "adjudicate_claim", "poll_operation", "approval_status", "retry_safe",
    "not_applicable",
]
# ``catalogue_and_write``: the role is checked when the capability is listed and again at write time.
# ``write_only``: a customer collaborator may write on membership alone, so the role is checked only with
# the customer right at write time (the catalogue is a pure function of permission codes).
RoleGate: TypeAlias = Literal["catalogue_and_write", "write_only"]
NominationRejection: TypeAlias = Literal[
    "UNKNOWN_CAPABILITY", "ROLE_DENIED", "READ_ONLY_TURN", "READ_BEFORE_WRITE",
]
# Pages a reply may point at; the Web host owns the routes.
PageKey: TypeAlias = Literal[
    "leads", "payments", "contracts", "invoices", "customers", "follow_up_tasks", "opportunities",
]


@dataclass(frozen=True)
class PageTarget:
    """An unopened write: the honest unknown names the page; the copy and the link are the server's."""

    key: str
    message: str
    page: str
    label: str


@dataclass(frozen=True)
class WriteRule:
    key: str
    label: str
    surface: Surface
    confirmation: Confirmation
    idempotency: Idempotency
    unknown: UnknownHandling
    nomination: Nomination | None = None
    role_gate: RoleGate = "write_only"
    page: PageKey | None = None
    # The page is the record's own page (edits and deletes of existing records); the loop names it by object.
    page_by_object: bool = False
    # ``command_execution_service.begin(command_type=...)``: the ledger type of a page command.
    command_type: str | None = None
    # ``BusinessType`` of the approval instance the write goes through.
    approval: str | None = None


# ---------------------------------------------------------------- assistant writes

ACTIVITY_RULE = WriteRule(
    key="customer_activity", label="记跟进或会议纪要", surface="assistant",
    confirmation="signed_card", idempotency="submission_fingerprint", unknown="reconcile_activity",
    nomination="direct", role_gate="write_only",
)
DRAFT_CORRECTION_RULE = WriteRule(
    key="customer_activity_draft_correction", label="修改待确认草稿", surface="assistant",
    confirmation="signed_card", idempotency="version_cas", unknown="not_applicable", nomination="direct",
)
_PROPOSAL_LABELS: dict[str, str] = {
    "follow_up_task_create": "新建跟进任务",
    "opportunity_stage": "推进商机阶段",
    "opportunity_create": "新建商机",
    "opportunity_lose": "商机输单",
}
# The three opportunity proposals claim a durable command first; a follow-up task is recognised by its hash.
_CLAIMED_PROPOSALS: frozenset[str] = frozenset({"opportunity_create", "opportunity_stage", "opportunity_lose"})


def _entity_rules() -> tuple[WriteRule, ...]:
    # Entity kinds are named only in the capability registry, the contracts and the form modules
    # (test_entity_kind_literals_live_only_in_the_registry_forms_and_contracts); every kind shares one contract.
    # The one kind that is also a proposal kind is created together with its review submission.
    proposal_kinds = frozenset(get_args(ProposalKind))
    return tuple(
        WriteRule(
            key=kind, label="", surface="assistant",
            confirmation="entity_form", idempotency="claim_effect", unknown="adjudicate_claim",
            nomination="direct", role_gate="catalogue_and_write",
            approval=BusinessType.OPPORTUNITY if kind in proposal_kinds else None,
        )
        for kind in sorted(ENTITY_KINDS)
    )


def _proposal_rules() -> tuple[WriteRule, ...]:
    return tuple(
        WriteRule(
            key=f"proposal:{kind}", label=_PROPOSAL_LABELS[kind], surface="assistant",
            confirmation="proposal_form" if kind == "opportunity_create" else "proposal_card",
            idempotency="claim_effect" if kind in _CLAIMED_PROPOSALS else "task_hash",
            unknown="adjudicate_claim" if kind in _CLAIMED_PROPOSALS else "retry_safe",
            nomination="activity_proposal", role_gate="write_only",
            approval=BusinessType.OPPORTUNITY if kind == "opportunity_create" else None,
        )
        for kind in get_args(ProposalKind)
    )


# ---------------------------------------------------------------------- page writes

_APPROVAL_RULES: tuple[tuple[str, str, PageKey, str], ...] = (
    ("page:opportunity_create", "新建商机", "opportunities", BusinessType.OPPORTUNITY),
    ("contract_create", "新建合同", "contracts", BusinessType.CONTRACT),
    ("contract_create_from_opportunity", "从商机生成合同", "contracts", BusinessType.CONTRACT),
    ("contract_change", "合同变更", "contracts", BusinessType.CONTRACT_CHANGE),
    ("contract_revoke", "合同撤销", "contracts", BusinessType.CONTRACT_REVOKE),
    ("invoice_application_create", "申请开票", "invoices", BusinessType.INVOICE),
    ("invoice_reissue_create", "发票重开", "invoices", BusinessType.INVOICE_REISSUE),
    ("payment_record_submit_approval", "回款提交审批", "payments", BusinessType.PAYMENT),
    ("license_application_submit", "License 申请提交", "customers", BusinessType.LICENSE),
)
_COMMAND_RULES: tuple[tuple[str, str, PageKey | None], ...] = (
    ("LEAD_CONVERT_TO_CUSTOMER", "线索转客户", "leads"),
    ("CUSTOMER_RETURN_TO_POOL", "客户退回公海", "customers"),
    ("CUSTOMER_CLAIM", "客户领取", "customers"),
    ("CUSTOMER_ASSIGN", "移交客户", "customers"),
    ("FOLLOW_UP_TASK_TRANSITION", "跟进任务状态流转", "follow_up_tasks"),
    ("PAYMENT_RECORD_CREATE", "登记回款", "payments"),
    ("CUSTOMER_CREATE", "新建客户", None),
    ("LEAD_CREATE", "新建线索", "leads"),
    ("PAYMENT_PLAN_CREATE", "新建回款计划", "payments"),
)
_PAGE_CREATE_RULES: tuple[tuple[str, str, PageKey | None], ...] = (
    ("customer_activity_form", "页面记跟进", None),
)


def _page_rules() -> tuple[WriteRule, ...]:
    approvals = tuple(
        WriteRule(
            key=key, label=label, surface="page", confirmation="approval", idempotency="approval_instance",
            unknown="approval_status", nomination="not_opened", page=page, approval=approval,
        )
        for key, label, page, approval in _APPROVAL_RULES
    )
    commands = tuple(
        WriteRule(
            key=command_type, label=label, surface="page", confirmation="page_dialog",
            idempotency="command_execution", unknown="poll_operation",
            nomination="not_opened" if page is not None else None, page=page, command_type=command_type,
        )
        for command_type, label, page in _COMMAND_RULES
    )
    # Every record the assistant creates directly has a page form of its own; its rule is ``page:<kind>``.
    # A page form that records a command is that command's rule (the ledger names it ``<KIND>`` in capitals)
    # and one that goes through an approval is the approval rule, so neither is repeated here.
    recorded = {command_type for command_type, _label, _page in _COMMAND_RULES}
    approved = {key for key, _label, _page, _approval in _APPROVAL_RULES}
    creates = tuple(
        WriteRule(
            key=f"page:{kind}", label="", surface="page", confirmation="page_dialog", idempotency="none",
            unknown="not_applicable",
        )
        for kind in sorted(ENTITY_KINDS)
        if kind.upper() not in recorded and f"page:{kind}" not in approved
    ) + tuple(
        WriteRule(
            key=key, label=label, surface="page", confirmation="page_dialog", idempotency="none",
            unknown="not_applicable", nomination="not_opened" if page is not None else None, page=page,
        )
        for key, label, page in _PAGE_CREATE_RULES
    )
    return (
        *commands, *approvals, *creates,
        WriteRule(
            key="customer_profile_and_members", label="客户资料、负责人与成员设置", surface="page",
            confirmation="page_dialog", idempotency="resource_version", unknown="not_applicable",
            nomination="not_opened", page="customers",
        ),
        WriteRule(
            key="opportunity_edit_and_stage", label="修改或推进商机", surface="page",
            confirmation="page_dialog", idempotency="resource_version", unknown="not_applicable",
            nomination="not_opened", page="opportunities",
        ),
        WriteRule(
            key="page_record_mutation", label="按资源 ID 修改或删除已有记录", surface="page",
            confirmation="page_dialog", idempotency="resource_version", unknown="not_applicable",
            nomination="not_opened", page_by_object=True,
        ),
    )


RULES: tuple[WriteRule, ...] = (
    ACTIVITY_RULE, DRAFT_CORRECTION_RULE, *_entity_rules(), *_proposal_rules(), *_page_rules(),
)
BY_KEY: dict[str, WriteRule] = {rule.key: rule for rule in RULES}

# Unopened writes: the honest unknown names the page and says what cannot be done here (ADR 0011 §1).
PAGE_TARGETS: tuple[PageTarget, ...] = (
    PageTarget("leads", "新建线索请到线索管理", "leads", "线索管理"),
    PageTarget("payments", "登记回款请到回款管理", "payments", "回款管理"),
    PageTarget("contracts", "新建合同请到合同管理", "contracts", "合同管理"),
    PageTarget("invoices", "申请开票请到发票管理", "invoices", "发票管理"),
    PageTarget("customers", "客户资料和成员设置请到客户管理", "customers", "客户管理"),
    PageTarget("follow_up_tasks", "跟进任务请到客户追踪处理", "follow_up_tasks", "客户追踪"),
    PageTarget("opportunities", "修改或推进商机请到商机管理", "opportunities", "商机管理"),
)
PAGE_BY_KEY: dict[str, PageTarget] = {item.key: item for item in PAGE_TARGETS}

# Role permission codes of assistant writes, any one of which passes the role level. ``customer_activity``
# keeps the (own, all) order of ``core.deps.CUSTOMER_RIGHT_PERMISSIONS``. An empty tuple: no role code,
# the write is decided by ownership or membership alone. Losing an opportunity needs its own code plus the
# edit codes of a stage change (own-level editing needs ownership).
WRITE_PERMISSIONS: dict[str, tuple[str, ...]] = {
    "customer_activity": ("customer:follow_up:own", "customer:follow_up:all"),
    "proposal:follow_up_task_create": (),
    "proposal:opportunity_stage": ("opportunity:edit:own", "opportunity:edit:all"),
    "proposal:opportunity_create": ("opportunity:create",),
    "proposal:opportunity_lose": ("opportunity:lose",),
}

# ---------------------------------------------------------------------- refusals

_NOT_IN_CATALOGUE = "不能提名写入能力「{key}」：不在当前账号可用的写入能力目录里（可用：{available}）。这次提名被驳回。"
_READ_ONLY_TURN = "这一轮只开放只读回答，不能提名写入；这次提名被驳回。"
_READ_BEFORE_WRITE = "先查再写要先完成至少一次成功的只读查询，才能在同一个回答里提名写入；这次提名被驳回。"
_NOT_A_WRITE = "这句话我没有识别成可以在这里记录的写入；可以换个说法，或到对应业务页面处理。"
_ROLE_DENIED = "你没有{label}的权限；这次没有开任务，也没有写入。需要的话请联系管理员开通。"
# The one refusal known to have written nothing: the check runs before the write and the content stays.
ACTIVITY_PERMISSION_REFUSED_MESSAGE = (
    "保存前复核时发现你现在没有这家客户的写跟进权限，所以没有写入。整理好的内容还在；权限恢复后可以回到确认卡。"
)


@dataclass(frozen=True)
class NominationVerdict:
    """``code`` is ``None`` when the nomination is accepted."""

    code: NominationRejection | None
    # What the trace step records (the model's observation and「这一轮的记录」).
    reason: str
    # What the person is told when the nomination is not accepted at all.
    user_message: str


def page_targets() -> list[dict[str, str]]:
    """What the model may name as `cannot_answer.page`; the copy and the link are the server's."""

    return [{"key": item.key, "label": item.label} for item in PAGE_TARGETS]


def role_codes(key: str) -> tuple[str, ...]:
    """Role codes that may pass the role level for this write; empty when ownership or membership decides."""

    declared = WRITE_PERMISSIONS.get(key)
    if declared is not None:
        return declared
    if key in ENTITY_KINDS:
        from app.services.assistant.capability_registry import BY_KIND

        create_permission = BY_KIND[key].create_permission
        return (create_permission,) if create_permission else ()
    return ()


def may_start(key: str, permission_codes: Collection[str]) -> bool:
    """Whether the role may start the write; object rights are checked again at write time.

    Takes a collection, not an iterable: the caller asks once per capability and a one-shot iterable would
    answer differently for each of them.
    """

    rule = BY_KEY.get(key)
    if rule is None or rule.role_gate == "write_only":
        return True
    codes = role_codes(key)
    return not codes or not set(codes).isdisjoint(permission_codes)


def is_claimed(key: str) -> bool:
    """Whether the write records a durable command claim before it touches the CRM.

    A kind the policy no longer lists (a proposal retired before this table existed) claims nothing.
    """

    rule = BY_KEY.get(key)
    return rule is not None and rule.idempotency == "claim_effect"


def claimed_proposal_fields() -> frozenset[str]:
    """The waiting fields of the proposals that claim first; any other proposal never fences a task."""

    return frozenset(key for key, rule in BY_KEY.items() if key.startswith("proposal:") and is_claimed(key))


def adjudge_nomination(
    key: str, permission_codes: Iterable[str], *, allow_write: bool, require_read: bool, has_read: bool,
) -> NominationVerdict:
    """Server adjudication of one write nomination, in the order the loop has always applied it."""

    from app.services.assistant.write_catalogue import allowed_keys, capability_for

    codes = frozenset(permission_codes)
    capability = capability_for(key)
    if capability is None:
        return NominationVerdict(
            "UNKNOWN_CAPABILITY",
            _NOT_IN_CATALOGUE.format(key=key, available="、".join(sorted(allowed_keys(codes)))),
            _NOT_A_WRITE,
        )
    if key not in allowed_keys(codes):
        return NominationVerdict(
            "ROLE_DENIED",
            _NOT_IN_CATALOGUE.format(key=key, available="、".join(sorted(allowed_keys(codes)))),
            _ROLE_DENIED.format(label=capability.label),
        )
    if not allow_write:
        return NominationVerdict("READ_ONLY_TURN", _READ_ONLY_TURN, _NOT_A_WRITE)
    if require_read and not has_read:
        return NominationVerdict("READ_BEFORE_WRITE", _READ_BEFORE_WRITE, _NOT_A_WRITE)
    return NominationVerdict(None, "", "")


__all__ = [
    "ACTIVITY_PERMISSION_REFUSED_MESSAGE",
    "ACTIVITY_RULE",
    "BY_KEY",
    "DRAFT_CORRECTION_RULE",
    "PAGE_BY_KEY",
    "PAGE_TARGETS",
    "RULES",
    "WRITE_PERMISSIONS",
    "NominationRejection",
    "NominationVerdict",
    "PageKey",
    "PageTarget",
    "WriteRule",
    "adjudge_nomination",
    "claimed_proposal_fields",
    "is_claimed",
    "may_start",
    "page_targets",
    "role_codes",
]
