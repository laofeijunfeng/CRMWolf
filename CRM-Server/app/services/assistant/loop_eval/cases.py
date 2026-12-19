"""Golden cases for the sales-assistant loop evaluation (CRM-295): closed schema and loading.

A case is one question a salesperson could type plus everything the harness needs to run it through
``ConversationService.submit_text``: the permission codes of the fake user, optional attached records, the
recorded nomination script (one ``LoopNominationFlat`` per model call) and the caliber choice to submit
when the turn ends in a clarifying question. Questions and names are synthetic; no real customer data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.permissions.catalog import CATALOG_CODES
from app.services.assistant.loop.contracts import LoopNominationFlat
from app.services.assistant.loop_eval.judges import OutcomeKind  # noqa: TC001 -- Pydantic resolves it at runtime.

CaseCategory = Literal["zero_refusal", "ask_before_compute", "multi_step", "grounded_conclusions"]

# The least number of cases each category must hold; the recorded suite refuses to run below them.
CATEGORY_MINIMUMS: dict[str, int] = {
    "zero_refusal": 30,
    "ask_before_compute": 10,
    "multi_step": 8,
    "grounded_conclusions": 17,
}
CATEGORIES: tuple[str, ...] = tuple(CATEGORY_MINIMUMS)

_NAME_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"


class _CaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RecordRef(_CaseModel):
    """A record the user attached to the question (``@`` pick); the server still checks it is viewable."""

    kind: Literal["customer", "opportunity", "contract"]
    id: str = Field(min_length=1, max_length=64)


class CaseSelect(_CaseModel):
    """The choice the client submits for the clarifying card of this turn.

    ``threshold`` names one option of a loop threshold card: its index, its exact label, or its bound
    (``gte:1000000`` / ``top_fraction:0.2``). ``registered`` names one candidate value of a registered
    ambiguity card (``confirmed_payment_amount``) or its exact label.
    """

    threshold: str | int | None = None
    registered: str | None = None

    @model_validator(mode="after")
    def exactly_one_choice(self) -> Self:
        if (self.threshold is None) == (self.registered is None):
            raise ValueError("select needs exactly one of threshold or registered")
        return self


class CaseExpect(_CaseModel):
    """What the case pins beyond its category's judges."""

    # The outcome the recorded script must produce; the real-model run only requires an allowed outcome.
    kind: OutcomeKind | None = None
    # multi_step: tool-carrying steps that must run before the answer.
    min_tool_steps: int | None = Field(default=None, ge=1, le=8)
    # grounded_conclusions: judge the today-focus table instead of the answer prose.
    today_focus: bool = False
    # The script narrates a failing tool call on purpose (an over-scope request answered honestly).
    allow_failed_calls: bool = False


class EvalCase(_CaseModel):
    name: str = Field(pattern=_NAME_PATTERN)
    category: CaseCategory
    question: str = Field(min_length=1, max_length=10_000)
    permissions: list[str] = Field(min_length=1)
    records: list[RecordRef] = Field(default_factory=list, max_length=3)
    script: list[dict[str, object]] = Field(default_factory=list)
    select: CaseSelect | None = None
    expect: CaseExpect = Field(default_factory=CaseExpect)

    @model_validator(mode="after")
    def case_is_runnable(self) -> Self:
        if not self.question.strip():
            raise ValueError("question must not be blank")
        unknown = sorted(set(self.permissions) - CATALOG_CODES)
        if unknown:
            raise ValueError(f"permissions not in the catalog: {unknown}")
        if len({record.kind for record in self.records}) != len(self.records):
            raise ValueError("records must name each kind at most once")
        if self.category == "ask_before_compute" and self.select is None:
            raise ValueError("ask_before_compute needs the choice to submit")
        if self.category == "multi_step" and self.expect.min_tool_steps is None:
            raise ValueError("multi_step needs expect.min_tool_steps")
        if self.expect.min_tool_steps is not None and self.category != "multi_step":
            raise ValueError("expect.min_tool_steps only applies to multi_step")
        if self.expect.today_focus and self.category != "grounded_conclusions":
            raise ValueError("expect.today_focus only applies to grounded_conclusions")
        for item in self.script:
            parse_nomination(item)
        return self


def load_cases(path: str | Path) -> list[EvalCase]:
    """Read the golden cases; a duplicate name or a malformed case fails the load."""

    raw = Path(path).read_text(encoding="utf-8")
    cases = [EvalCase.model_validate(item) for item in json.loads(raw)]
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        duplicates = sorted({name for name in names if names.count(name) > 1})
        raise ValueError(f"duplicate case names: {duplicates}")
    return cases


def category_counts(cases: list[EvalCase]) -> dict[str, int]:
    return {category: sum(1 for case in cases if case.category == category) for category in CATEGORIES}


def missing_category_minimums(cases: list[EvalCase]) -> dict[str, tuple[int, int]]:
    """Categories below their minimum, as ``category -> (found, minimum)``; empty when the gate passes."""

    counts = category_counts(cases)
    return {
        category: (count, CATEGORY_MINIMUMS[category])
        for category, count in counts.items()
        if count < CATEGORY_MINIMUMS[category]
    }

def parse_nomination(item: dict[str, object]) -> LoopNominationFlat:
    """Validate one recorded nomination the way the loop validates a model reply: from its JSON text."""

    return LoopNominationFlat.model_validate_json(json.dumps(item, ensure_ascii=False))


def nominations(case: EvalCase) -> list[LoopNominationFlat]:
    """The recorded script as typed nominations, one per model call."""

    return [parse_nomination(item) for item in case.script]


__all__ = [
    "CATEGORIES",
    "CATEGORY_MINIMUMS",
    "CaseCategory",
    "CaseExpect",
    "CaseSelect",
    "EvalCase",
    "RecordRef",
    "category_counts",
    "load_cases",
    "missing_category_minimums",
    "nominations",
]
