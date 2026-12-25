# ruff: noqa: RUF001, RUF002 -- Chinese copy and docstrings use native punctuation.
"""写入门禁只有一份声明：能力目录、提名驳回、实体任务、商机提案、活动确认与页面命令都引用同一份（CRM-306）。

新增一个写入能力，必须同时在策略里有恰好一条规则、权限码在目录里、未开放写入有页面可指、页面命令类型与接口一致；
任何一处各写一套都会在这里失败。
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import get_args

from app.constants.business_types import BusinessType
from app.permissions.catalog import CATALOG_CODES
from app.services.assistant.capability_registry import BY_KIND
from app.services.assistant.contracts import ProposalKind
from app.services.assistant.loop.contracts import LoopTraceStep
from app.services.write_policy import (
    BY_KEY,
    PAGE_BY_KEY,
    RULES,
    WRITE_PERMISSIONS,
    adjudge_nomination,
    claimed_proposal_fields,
    is_claimed,
    may_start,
    role_codes,
)

APP = Path(__file__).resolve().parents[2] / "app"
_APPROVAL_TYPES = {
    BusinessType.CONTRACT, BusinessType.PAYMENT, BusinessType.INVOICE, BusinessType.INVOICE_REISSUE,
    BusinessType.LICENSE, BusinessType.OPPORTUNITY, BusinessType.CONTRACT_CHANGE, BusinessType.CONTRACT_REVOKE,
}


def test_each_assistant_capability_and_each_proposal_has_exactly_one_rule() -> None:
    keys = [rule.key for rule in RULES]
    # A later rule with the same key would silently replace an earlier one in the lookup table.
    assert len(keys) == len(set(keys)) == len(BY_KEY), "a write is declared once and no key shadows another"
    assistant = {rule.key for rule in RULES if rule.surface == "assistant" and rule.nomination == "direct"}
    assert {*BY_KIND} <= assistant, "every capability the registry lists is a rule the loop may nominate"
    assert all(BY_KEY[kind].surface == "assistant" for kind in BY_KIND), "a page rule never shadows a capability"
    assert {f"proposal:{kind}" for kind in get_args(ProposalKind)} == {
        key for key in BY_KEY if key.startswith("proposal:")
    }
    assert all(BY_KEY[key].nomination == "activity_proposal" for key in BY_KEY if key.startswith("proposal:"))


def _command_types_used_by_the_api() -> set[str]:
    """Every ``command_type=...`` the API passes to the page command ledger, found by AST like the permission guard."""

    found: set[str] = set()
    for path in sorted((APP / "api").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            found.update(
                keyword.value.value
                for keyword in node.keywords
                if keyword.arg == "command_type" and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            )
    return found


def test_page_command_types_used_by_the_api_are_exactly_the_declared_ones() -> None:
    declared = {rule.key for rule in RULES if rule.command_type is not None}
    assert _command_types_used_by_the_api() == declared
    for key in declared:
        rule = BY_KEY[key]
        assert (rule.surface, rule.idempotency, rule.unknown) == ("page", "command_execution", "poll_operation")


def test_role_codes_of_assistant_writes_are_declared_permissions() -> None:
    declared = {code for codes in WRITE_PERMISSIONS.values() for code in codes}
    assert declared <= CATALOG_CODES
    # The registry's single create code is read through the policy, never repeated in the table.
    for kind, capability in BY_KIND.items():
        if capability.create_permission is not None:
            assert role_codes(kind) == (capability.create_permission,)
            assert capability.create_permission in CATALOG_CODES


def test_every_unopened_write_names_a_page_a_reply_can_point_at() -> None:
    unopened = [rule for rule in RULES if rule.nomination == "not_opened"]
    assert unopened
    for rule in unopened:
        assert rule.page is not None or rule.page_by_object, rule.key
        if rule.page is not None:
            assert rule.page in PAGE_BY_KEY
    assert {rule.page for rule in unopened if rule.page is not None} == set(PAGE_BY_KEY), (
        "a page target without an unopened write is copy nobody can reach"
    )


def test_approval_backed_writes_cover_every_business_type() -> None:
    approved = [rule for rule in RULES if rule.approval is not None]
    assert {rule.approval for rule in approved} == _APPROVAL_TYPES
    page_approvals = [rule for rule in approved if rule.surface == "page"]
    assert all(rule.confirmation == "approval" for rule in page_approvals)


def test_claims_cover_the_opportunity_writes_and_every_directly_created_record() -> None:
    assert claimed_proposal_fields() == {
        "proposal:opportunity_create", "proposal:opportunity_stage", "proposal:opportunity_lose",
    }
    assert not is_claimed("proposal:follow_up_task_create"), "a follow-up task is recognised by its source hash"
    # A proposal kind retired before this table existed still loads; it simply claims nothing.
    assert not is_claimed("proposal:customer_fact")
    assert all(is_claimed(kind) for kind in BY_KIND if kind != "customer_activity")
    assert not is_claimed("customer_activity"), "an activity is recognised by its submission id"


def test_a_collaborator_only_role_still_sees_what_membership_can_write() -> None:
    # The catalogue is a pure function of permission codes; membership is checked with the customer at write time.
    assert may_start("customer_activity", set()) and may_start("contact_create", set())
    assert not may_start("opportunity_create", set())
    assert may_start("opportunity_create", {"opportunity:create"})


def test_one_adjudication_decides_every_nomination_in_a_fixed_order() -> None:
    own_view = frozenset({"customer:view:own"})

    unknown = adjudge_nomination(
        "not_a_capability", own_view, allow_write=True, require_read=False, has_read=False
    )
    assert unknown.code == "UNKNOWN_CAPABILITY" and "不在当前账号可用的写入能力目录里" in unknown.reason

    denied = adjudge_nomination(
        "opportunity_create", own_view, allow_write=True, require_read=False, has_read=False
    )
    assert denied.code == "ROLE_DENIED"
    # The person learns which capability, that nothing was written, and who to ask.
    assert "新建商机" in denied.user_message and "没有开任务，也没有写入" in denied.user_message
    assert "请联系管理员开通" in denied.user_message

    read_only = adjudge_nomination("activity", own_view, allow_write=False, require_read=False, has_read=False)
    assert read_only.code == "READ_ONLY_TURN"
    assert read_only.reason == "这一轮只开放只读回答，不能提名写入；这次提名被驳回。"

    unread = adjudge_nomination("activity", own_view, allow_write=True, require_read=True, has_read=False)
    assert unread.code == "READ_BEFORE_WRITE" and "先查再写" in unread.reason

    # The order is the contract: when two rules are broken at once, the earlier one names the reason.
    assert adjudge_nomination(
        "opportunity_create", own_view, allow_write=False, require_read=True, has_read=False
    ).code == "ROLE_DENIED"
    assert adjudge_nomination(
        "not_a_capability", own_view, allow_write=False, require_read=True, has_read=False
    ).code == "UNKNOWN_CAPABILITY"
    assert adjudge_nomination(
        "activity", own_view, allow_write=False, require_read=True, has_read=False
    ).code == "READ_ONLY_TURN"

    accepted = adjudge_nomination("activity", own_view, allow_write=True, require_read=True, has_read=True)
    assert accepted.code is None and accepted.reason == ""


def test_the_rejection_code_is_recorded_and_older_records_still_parse() -> None:
    older = {"step": 1, "title": "整理回答", "status": "FAILED", "rejected": True, "elapsed_ms": 3}
    assert LoopTraceStep.model_validate(older).rejection_code is None
    rejected = LoopTraceStep(step=2, title="提名写入", status="FAILED", rejected=True, rejection_code="ROLE_DENIED")
    assert LoopTraceStep.model_validate(rejected.model_dump(mode="json")).rejection_code == "ROLE_DENIED"
