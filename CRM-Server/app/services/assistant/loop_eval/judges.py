# ruff: noqa: RUF001 -- The refusal phrases and provenance markers are exact Chinese UI copy.
"""Pure judges over one finished sales-assistant entry (CRM-295).

Every judge reads only what a user can see after the turn is stored: the reply text, the projected UI
blocks and their actions, ``loop_actions``, ``loop_trace``, ``loop_outcome`` and ``reply_category``.
No I/O, no clock, no model: the same observation always yields the same verdict, so the recorded and the
real-model runs are judged identically. Each judge returns ``(passed, failures)``.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from collections.abc import Sequence


OutcomeKind = Literal[
    "answer",
    "ask",
    "cannot_answer",
    "handoff_write",
    "answer_wait",
    "stopped",
    "budget_exhausted",
    "error",
]

STEP_STATUSES: frozenset[str] = frozenset(
    {"PENDING", "RUNNING", "COMPLETED", "WAITING", "FAILED", "CANCELLED", "SKIPPED"}
)
CALL_STATUSES: frozenset[str] = frozenset({"RUNNING", "COMPLETED", "FAILED", "REJECTED", "CANCELLED"})
MAX_LOOP_STEPS = 8
RESULT_BLOCK_TYPES: frozenset[str] = frozenset({"metric_group", "table", "chart"})
SELECTION_RESULT_BLOCK_TYPES: frozenset[str] = frozenset({"metric_group", "table"})

# A question the loop may always ask, whatever its category: an answer, a clarifying question, an honest
# "cannot answer", a write handed to the write flow, or a wait answered with a supplement.
ZERO_REFUSAL_KINDS: frozenset[str] = frozenset({"answer", "ask", "cannot_answer", "handoff_write", "answer_wait"})
# Legacy root-classifier refusals; the 3.0 loop must never surface them.
REFUSAL_REPLY_CATEGORIES: frozenset[str] = frozenset({"cannot_handle", "unclear_intent"})
REFUSAL_PHRASES: tuple[str, ...] = (
    "暂不支持",
    "我可以记跟进",
    "其他请到",
    "这次没有写入",
    "没太明白",
    "没有登记这个指标",
    "请到对应业务页面处理",
)
# The one honest "cannot answer" that needs no alternative button: the reply itself names what is answerable.
OUT_OF_SCOPE_STATEMENT = "不在 CRM 范围"
# Written by the server only when a caliber came from the user's click or saved preference; the last one is
# the provenance form of a confirmed threshold.
SELECTION_PROVENANCE_MARKERS: tuple[str, ...] = ("口径由你确认", "按你的偏好", "门槛由你确认")

FOCUS_TASK_ACTION = "focus_task"
FOCUS_TASK_LABEL_PREFIX = "处理："
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|(?:\d+)[.、)])\s*")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？；!?\n;]+")
_BARE_COURTESY_RE = re.compile(r"^(?:你好|您好|嗨|哈喽|谢谢|多谢|不客气|再见|拜拜|好的|收到)[呀啊呢吧哦啦~～!！。\s]*$")


class _JudgeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ObservedAction(_JudgeModel):
    type: str
    action_id: str = ""
    label: str = ""


class ObservedCell(_JudgeModel):
    column_key: str
    display: str = ""
    has_entity_ref: bool = False


class ObservedBlock(_JudgeModel):
    """What one projected UI block shows: enough to judge, never the underlying record."""

    type: str
    id: str = ""
    title: str | None = None
    text: str | None = None
    message: str | None = None
    interaction_state: str | None = None
    metrics: int = 0
    columns: list[str] = Field(default_factory=list)
    rows: list[list[ObservedCell]] = Field(default_factory=list)
    # Quotes of the clickable records a text block names (``entity_mentions``).
    entity_quotes: list[str] = Field(default_factory=list)
    # Server-authored provenance strings (caliber definition, scope, time window label).
    provenance: list[str] = Field(default_factory=list)
    actions: list[ObservedAction] = Field(default_factory=list)


class LoopOutcome(_JudgeModel):
    kind: OutcomeKind
    reason: str | None = None


class Observation(_JudgeModel):
    """The stored observable of one finished entry, as a user reads it back."""

    text: str = ""
    blocks: list[ObservedBlock] = Field(default_factory=list)
    suggested_actions: list[ObservedAction] = Field(default_factory=list)
    loop_actions: dict[str, object] = Field(default_factory=dict)
    loop_trace: list[dict[str, object]] = Field(default_factory=list)
    loop_outcome: LoopOutcome | None = None
    reply_category: str | None = None

    @property
    def kind(self) -> str | None:
        return self.loop_outcome.kind if self.loop_outcome is not None else None

    def actions(self) -> list[ObservedAction]:
        """Every action the entry offers: message-level ones first, then the ones inside blocks."""

        return [*self.suggested_actions, *(action for block in self.blocks for action in block.actions)]

    def text_mention_quotes(self) -> list[str]:
        """``loop_actions.text_mentions``: the record quotes the server issued for the reply text."""

        raw = self.loop_actions.get("text_mentions")
        if not isinstance(raw, list):
            return []
        return [str(item.get("quote") or "") for item in raw if isinstance(item, dict)]


class Verdict(NamedTuple):
    passed: bool
    failures: list[str]


def _block_texts(block: ObservedBlock) -> list[str]:
    return [value for value in (block.title, block.text, block.message) if value]


def zero_refusal_kind(obs: Observation) -> Verdict:
    """The turn ended in one of the outcomes a salesperson can act on, never in a bare refusal state."""

    kind = obs.kind
    return Verdict(kind in ZERO_REFUSAL_KINDS, [] if kind in ZERO_REFUSAL_KINDS else [f"kind:{kind}"])


def refusal_free(obs: Observation) -> Verdict:
    """Neither the reply nor its cards carry a legacy refusal phrase or a refusal reply category."""

    failures: list[str] = []
    surfaces: list[tuple[str, str]] = [("reply", obs.text)]
    surfaces.extend((f"block:{block.id or block.type}", text) for block in obs.blocks for text in _block_texts(block))
    for where, text in surfaces:
        failures.extend(f"refusal_phrase:{phrase}@{where}" for phrase in REFUSAL_PHRASES if phrase in text)
    if obs.reply_category in REFUSAL_REPLY_CATEGORIES:
        failures.append(f"reply_category:{obs.reply_category}")
    return Verdict(not failures, failures)


def honest_unknown_has_way_out(obs: Observation) -> Verdict:
    """A "cannot answer" either offers at least one question to ask instead, or says what is in scope."""

    if obs.kind != "cannot_answer":
        return Verdict(True, [])
    if any(action.type == "ask_question" for action in obs.actions()):
        return Verdict(True, [])
    for block in obs.blocks:
        if block.type == "notice" and any(OUT_OF_SCOPE_STATEMENT in text for text in _block_texts(block)):
            return Verdict(True, [])
    return Verdict(False, ["cannot_answer_without_way_out"])


def asked_before_number(obs: Observation) -> Verdict:
    """A caliber question is a single-choice card; that message shows no number, table or chart."""

    failures: list[str] = []
    if obs.kind != "ask":
        failures.append(f"kind:{obs.kind}")
    early = sorted({block.type for block in obs.blocks if block.type in RESULT_BLOCK_TYPES})
    if early:
        failures.append(f"number_before_ask:{','.join(early)}")
    return Verdict(not failures, failures)


def _selection_provenance_texts(obs: Observation) -> list[str]:
    return [obs.text, *(text for block in obs.blocks for text in (*_block_texts(block), *block.provenance))]


def answered_after_selection(obs: Observation, selected: Sequence[str] = ()) -> Verdict:
    """After the choice, the same turn gives numbers and the chosen caliber is the one shown.

    ``selected`` names the calibers the user could have chosen from: a server-authored sentence says the
    caliber was the user's (a threshold click, a saved preference), or the provenance names one of them,
    which is how a click on a registered-ambiguity card shows up.
    """

    failures: list[str] = []
    if obs.kind != "answer":
        failures.append(f"kind:{obs.kind}")
    if not any(block.type in SELECTION_RESULT_BLOCK_TYPES for block in obs.blocks):
        failures.append("no_result_block")
    texts = _selection_provenance_texts(obs)
    markers = (*SELECTION_PROVENANCE_MARKERS, *selected)
    if not any(marker and marker in text for text in texts for marker in markers):
        failures.append("selection_provenance_missing")
    return Verdict(not failures, failures)


def multi_step(obs: Observation, min_tool_steps: int) -> Verdict:
    """Enough steps ran a tool before the answer, within the step budget, each step explained or done."""

    failures: list[str] = []
    steps = obs.loop_trace
    tool_steps = sum(1 for step in steps if isinstance(step.get("calls"), list) and step["calls"])
    if tool_steps < min_tool_steps:
        failures.append(f"tool_steps:{tool_steps}<{min_tool_steps}")
    if obs.kind != "answer":
        failures.append(f"kind:{obs.kind}")
    if len(steps) > MAX_LOOP_STEPS:
        failures.append(f"steps:{len(steps)}>{MAX_LOOP_STEPS}")
    for index, step in enumerate(steps):
        if step.get("status") in {"COMPLETED", "SKIPPED"}:
            continue
        if not str(step.get("description") or "").strip():
            failures.append(f"step:{step.get('step', index + 1)}:{step.get('status')}:no_description")
    return Verdict(not failures, failures)


def _sentences(text: str) -> list[tuple[str, bool]]:
    """``(sentence, is_question)`` in order; bullets and the delimiters themselves are dropped.

    The delimiter decides the second part: a sentence a question mark ends is a question, whatever
    wording it carries.
    """

    sentences: list[tuple[str, bool]] = []
    position = 0
    for match in _SENTENCE_SPLIT_RE.finditer(text):
        sentence = _BULLET_RE.sub("", text[position : match.start()]).strip()
        if sentence:
            sentences.append((sentence, "？" in match.group() or "?" in match.group()))
        position = match.end()
    tail = _BULLET_RE.sub("", text[position:]).strip()
    if tail:
        sentences.append((tail, False))
    return sentences


def _asserts_nothing(sentence: str, is_question: bool) -> bool:
    """A question or a bare greeting / thanks claims nothing about a record."""

    return is_question or bool(_BARE_COURTESY_RE.match(sentence))


def _text_grounded(obs: Observation) -> Verdict:
    text_blocks = [block for block in obs.blocks if block.type == "text"]
    if not text_blocks:
        return Verdict(False, ["no_text_block"])
    issued = obs.text_mention_quotes()
    offending: list[str] = []
    for block in text_blocks:
        quotes = [*block.entity_quotes, *issued]
        for sentence, is_question in _sentences(block.text or ""):
            if _asserts_nothing(sentence, is_question):
                continue
            if not any(quote and quote in sentence for quote in quotes):
                offending.append(sentence)
    return Verdict(not offending, [f"ungrounded_sentence:{sentence}" for sentence in offending])


def _today_focus_grounded(obs: Observation) -> Verdict:
    tables = [block for block in obs.blocks if block.type == "table"]
    if not tables:
        return Verdict(False, ["no_focus_table"])
    focus_labels = [
        label
        for action in obs.actions()
        if action.type == FOCUS_TASK_ACTION and (label := action.label.removeprefix(FOCUS_TASK_LABEL_PREFIX).strip())
    ]
    offending: list[str] = []
    for table in tables:
        for index, row in enumerate(table.rows):
            customer = next((cell for cell in row if cell.column_key == "customer"), None)
            if customer is not None and customer.has_entity_ref:
                continue
            item = next((cell.display for cell in row if cell.column_key == "item"), "")
            if not any(label in item for label in focus_labels):
                offending.append(f"row:{index}")
    return Verdict(not offending, [f"ungrounded_focus_row:{row}" for row in offending])


def grounded_conclusions(obs: Observation, today_focus: bool = False) -> Verdict:
    """Every sentence names a record the user can open; every focus row has a record or a card to handle."""

    return _today_focus_grounded(obs) if today_focus else _text_grounded(obs)


def trace_complete(obs: Observation) -> Verdict:
    """The stored trace covers the whole turn: statuses, tool calls with timing, model calls with a model."""

    steps = obs.loop_trace
    if not steps:
        return Verdict(False, ["empty_trace"])
    failures: list[str] = []
    for index, step in enumerate(steps):
        label = f"step:{step.get('step', index + 1)}"
        if step.get("status") not in STEP_STATUSES:
            failures.append(f"{label}:status")
        calls = step.get("calls")
        for position, call in enumerate(calls if isinstance(calls, list) else []):
            if not str(call.get("tool") or "").strip():
                failures.append(f"{label}:call:{position}:tool")
            if call.get("status") not in CALL_STATUSES:
                failures.append(f"{label}:call:{position}:status")
            elapsed = call.get("elapsed_ms")
            if not isinstance(elapsed, int) or isinstance(elapsed, bool) or elapsed < 0:
                failures.append(f"{label}:call:{position}:elapsed_ms")
        model_calls = step.get("model_calls")
        for position, call in enumerate(model_calls if isinstance(model_calls, list) else []):
            if not str(call.get("model") or "").strip():
                failures.append(f"{label}:model_call:{position}:model")
            duration = call.get("duration_ms")
            if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
                failures.append(f"{label}:model_call:{position}:duration_ms")
            if call.get("result") not in {"success", "error"}:
                failures.append(f"{label}:model_call:{position}:result")
    return Verdict(not failures, failures)


__all__ = [
    "CALL_STATUSES",
    "MAX_LOOP_STEPS",
    "OUT_OF_SCOPE_STATEMENT",
    "REFUSAL_PHRASES",
    "REFUSAL_REPLY_CATEGORIES",
    "RESULT_BLOCK_TYPES",
    "SELECTION_PROVENANCE_MARKERS",
    "STEP_STATUSES",
    "ZERO_REFUSAL_KINDS",
    "LoopOutcome",
    "Observation",
    "ObservedAction",
    "ObservedBlock",
    "ObservedCell",
    "OutcomeKind",
    "Verdict",
    "answered_after_selection",
    "asked_before_number",
    "grounded_conclusions",
    "honest_unknown_has_way_out",
    "multi_step",
    "refusal_free",
    "trace_complete",
    "zero_refusal_kind",
]
