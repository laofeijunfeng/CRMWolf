"""Capability Registry: the single declaration every assistant write surface reads."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from app.services.assistant.capability_registry import ENTITIES, REGISTRY, compile_capabilities
from app.services.assistant.contracts import ENTITY_KINDS
from app.services.assistant.entity_forms import FieldSpec, opportunity

APP = Path(__file__).resolve().parents[2] / "app"


def test_registry_declares_exactly_the_contract_entity_kinds_once():
    kinds = [entry.kind for entry in REGISTRY]
    assert len(kinds) == len(set(kinds))
    assert set(ENTITIES) == ENTITY_KINDS
    assert set(kinds) == {*ENTITY_KINDS, "customer_activity"}
    assert len({entry.business_action for entry in REGISTRY}) == len(REGISTRY)


def _required_keys(kind: str) -> set[str]:
    if kind == "opportunity_create":
        return {spec.key for spec in opportunity._specs() if spec.required}
    module = type(ENTITIES[kind].form).__module__
    return {
        value.key for value in vars(__import__(module, fromlist=["_"])).values()
        if isinstance(value, FieldSpec) and value.required
    }


@pytest.mark.parametrize("kind", sorted(ENTITY_KINDS))
def test_field_groups_fold_only_optional_form_fields_once(kind):
    entry = ENTITIES[kind]
    grouped = [key for _, keys in entry.field_groups for key in keys]
    assert len(grouped) == len(set(grouped)), "a field sits in one group only"
    assert set(grouped) <= entry.form.FIELD_KEYS
    assert not set(grouped) & _required_keys(kind), "required fields always stay visible"
    assert all(title and keys for title, keys in entry.field_groups)


def _kinds(codes: set[str]) -> list[object]:
    return [action["kind"] for action in compile_capabilities(codes).actions]


def test_compiled_actions_follow_role_permissions_in_registry_order():
    always = ["customer_activity", "contact_create", "contact_supplement", "deployment_create"]
    assert _kinds(set()) == always
    assert _kinds({"invoice:title:create"}) == [*always[:3], "invoice_title_create", always[3]]
    assert _kinds({"opportunity:create"}) == [*always, "opportunity_create"]
    assert _kinds({"customer:create"}) == [*always, "customer_create"]
    assert _kinds({"invoice:title:create", "opportunity:create", "customer:create"}) == [e.kind for e in REGISTRY]


def test_fingerprint_changes_only_when_the_visible_action_list_does():
    base = compile_capabilities(["opportunity:create", "customer:view:own"])
    assert compile_capabilities(iter(["customer:view:own", "opportunity:create"])).fingerprint == base.fingerprint
    assert compile_capabilities(["opportunity:create", "report:view"]).fingerprint == base.fingerprint
    assert compile_capabilities([]).fingerprint != base.fingerprint
    assert compile_capabilities(["opportunity:create", "customer:create"]).fingerprint != base.fingerprint


# ``opportunity_create`` is also a ProposalKind (the post-activity opportunity proposal), so its literal
# legitimately appears in the proposal flow and is not policed here.
_REGISTRY_ONLY_KINDS = ENTITY_KINDS - {"opportunity_create"}
_ALLOWED = {APP / "services/assistant/capability_registry.py", APP / "services/assistant/contracts.py"}


def test_entity_kind_literals_live_only_in_the_registry_forms_and_contracts():
    offenders = [
        f"{path.relative_to(APP)}:{node.lineno} {node.value}"
        for path in sorted(APP.rglob("*.py"))
        if path not in _ALLOWED and "entity_forms" not in path.parts and "automation" not in path.parts
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.Constant) and node.value in _REGISTRY_ONLY_KINDS
    ]
    assert offenders == [], "name entity kinds through capability_registry constants"


def test_every_registered_entity_form_can_be_cancelled():
    from app.services.agent.ui.schemas import _cancellable_form_actions

    expected = {entry.business_action for entry in ENTITIES.values()}
    expected |= {"create_opportunity_proposal", "edit_confirmation"}
    assert expected <= _cancellable_form_actions()
