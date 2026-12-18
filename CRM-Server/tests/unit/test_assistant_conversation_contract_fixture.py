"""Conversation HTTP contract fixture shared with the Web client's zod schemas.

The Web client parses this fixture with its strict schemas
(CRM-Client/src/schemas/__tests__/assistant-contracts.test.ts).
A backend field missing from the fixture fails here; once added, the client test fails until the schema syncs.
"""

import json
from pathlib import Path
from typing import Annotated, get_args, get_origin

import pytest
from pydantic import BaseModel

from app.schemas.assistant_conversation import (
    ConversationListResponse,
    ConversationReply,
    ConversationRequestStatus,
    ConversationTextRequest,
    ConversationView,
    PendingSummary,
)
from app.services.agent.ui.schemas import AgentUIEnvelope
from app.services.assistant.contracts import TaskWaiting

_EXAMPLES_PATH = Path(__file__).parents[1] / "fixtures" / "assistant_contracts" / "conversation_examples.json"
_ROOTS: dict[str, type[BaseModel]] = {
    "conversation_view": ConversationView,
    "conversation_reply": ConversationReply,
    "conversation_request_status": ConversationRequestStatus,
    "conversation_text_request": ConversationTextRequest,
    "conversation_list": ConversationListResponse,
    "pending_summary": PendingSummary,
}
# Guarded by tests/fixtures/agent_contracts instead.
_OPAQUE: frozenset[type[BaseModel]] = frozenset({AgentUIEnvelope})
# Dropped by a field serializer (AssistantTaskView.serialize_waiting), so never on the wire.
_UNSERIALIZED: frozenset[tuple[type[BaseModel], str]] = frozenset({(TaskWaiting, "temporal_target")})


def _examples() -> dict[str, object]:
    return json.loads(_EXAMPLES_PATH.read_text(encoding="utf-8"))


def _models_in(annotation: object) -> set[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return {annotation}
    origin = get_origin(annotation)
    if origin is None:
        return set()
    args = get_args(annotation)[:1] if origin is Annotated else get_args(annotation)
    return set().union(*(_models_in(arg) for arg in args)) if args else set()


def _wire_fields(root: type[BaseModel]) -> dict[type[BaseModel], set[str]]:
    seen: dict[type[BaseModel], set[str]] = {}
    pending = [root]
    while pending:
        model = pending.pop()
        if model in seen or model in _OPAQUE:
            continue
        seen[model] = set()
        for name, field in model.model_fields.items():
            if field.exclude or (model, name) in _UNSERIALIZED:
                continue
            seen[model].add(name)
            pending.extend(_models_in(field.annotation))
    return seen


def _present_fields(value: object, found: dict[type[BaseModel], set[str]]) -> None:
    if isinstance(value, BaseModel):
        if type(value) in _OPAQUE:
            return
        found.setdefault(type(value), set()).update(value.model_fields_set)
        for name in value.model_fields_set:
            _present_fields(getattr(value, name), found)
    elif isinstance(value, list | tuple):
        for item in value:
            _present_fields(item, found)
    elif isinstance(value, dict):
        for item in value.values():
            _present_fields(item, found)


@pytest.mark.parametrize("key", list(_ROOTS))
def test_example_round_trips_exactly_through_backend_model(key: str) -> None:
    example = _examples()[key]

    parsed = _ROOTS[key].model_validate_json(json.dumps(example))

    assert parsed.model_dump(mode="json") == example


def test_fixture_carries_every_serialized_backend_field() -> None:
    examples = _examples()
    expected: dict[type[BaseModel], set[str]] = {}
    found: dict[type[BaseModel], set[str]] = {}
    for key, model in _ROOTS.items():
        for cls, names in _wire_fields(model).items():
            expected.setdefault(cls, set()).update(names)
        _present_fields(model.model_validate_json(json.dumps(examples[key])), found)

    missing = {
        cls.__qualname__: sorted(names - found.get(cls, set()))
        for cls, names in expected.items()
        if names - found.get(cls, set())
    }

    assert missing == {}, f"add these fields to {_EXAMPLES_PATH.name} and sync the Web zod schemas: {missing}"

