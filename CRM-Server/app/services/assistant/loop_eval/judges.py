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
    "nominate_write",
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
# Judges that only restate a server guarantee. In the recorded mode the script cannot fail them on its own
# (the outcome is checked by the script itself, alternatives are padded by the server), so they are not
# evidence about the model; the report marks them so category rates are not read as model scores.
CONTRACT_GUARD_JUDGES: frozenset[str] = frozenset(
    {
        "zero_refusal_kind",
        "asked_before_number",
        "honest_unknown_has_way_out",
        # What follows a click is computed and worded by the server; the model only chose to ask.
        "answered_after_selection",
    }
)
RESULT_BLOCK_TYPES: frozenset[str] = frozenset({"metric_group", "table", "chart"})
SELECTION_RESULT_BLOCK_TYPES: frozenset[str] = frozenset({"metric_group", "table"})

# A question the loop may always ask, whatever its category: an answer, a clarifying question, an honest
# "cannot answer", a write nomination (or the handoff it replaced, for runs recorded before CRM-296), or a
# wait answered with a supplement.
ZERO_REFUSAL_KINDS: frozenset[str] = frozenset(
    {"answer", "ask", "cannot_answer", "nominate_write", "handoff_write", "answer_wait"}
)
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
# Written by the server only when a caliber came from the user's click, a saved preference or the team's
# registered caliber (CRM-306); the last two are the provenance forms of a threshold.
SELECTION_PROVENANCE_MARKERS: tuple[str, ...] = (
    "口径由你确认", "按你的偏好", "门槛由你确认", "按团队登记口径", "门槛按团队登记口径",
)

FOCUS_TASK_ACTION = "focus_task"
FOCUS_TASK_LABEL_PREFIX = "处理："
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|(?:\d+)[.、)])\s*")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？；!?\n;]+")
_BARE_COURTESY_RE = re.compile(r"^(?:你好|您好|嗨|哈喽|谢谢|多谢|不客气|再见|拜拜|好的|收到)[呀啊呢吧哦啦~～!！。\s]*$")
# A sentence that opens with one of these offers something, qualifies the answer or describes the answer
# itself; it names no record because it claims nothing about one. Narrative connectives (另外, 此外, 可以)
# are deliberately absent: a conclusion may start with them and still needs a record.
_OFFER_OR_CAVEAT_OPENERS: tuple[str, ...] = (
    "如需",
    "如需要",
    "如果需要",
    "如果想",
    "若想",
    "若需",
    "以上",
    "这只是",
    "这里的结果",
    "如果你要",
    "如果你指的是",
    "需要说明",
    "说明：",
    "注：",
    "命中记录",
    "除这条以外",
    "空命中",
    "无命中",
    "没有其他",
)
# The same kinds of sentence, recognised wherever the wording sits inside it.
_OFFER_OR_CAVEAT_MARKERS: tuple[str, ...] = (
    "我可以",
    "需要我",
    "要不要我",
    "可以继续",
    "可以帮你",
    "可以帮您",
    "可以再",
    "再查一次",
    "随时告诉我",
    "不代表",
    "仅供参考",
    "仅覆盖",
    "只覆盖",
    "仅基于",
    "只基于",
)
# A note on the retrieval itself, recognised only in its own opening clause: a negated find, or a knowledge
# base as the place something was read. The same words further into a sentence do not excuse a conclusion.
_RETRIEVAL_NOTE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^[^，。；]{0,24}?(?:没有|未)(?:检索到|查到|找到)"),
    re.compile(r"^[^，。；]{0,16}?(?:知识库|团队知识)里"),
)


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
    # Harness-computed side-effect facts (keeps judges pure and I/O-free).
    business_write_tables: tuple[str, ...] = ()
    opened_write_task: bool = False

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
    # Only the nominations that ran a tool count towards the budget; the closing answer does not (ADR 0011 §2).
    if tool_steps > MAX_LOOP_STEPS:
        failures.append(f"tool_steps:{tool_steps}>{MAX_LOOP_STEPS}")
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


def _is_offer_or_caveat(sentence: str) -> bool:
    """An offer to do more, a caveat about coverage or method, or a note on the retrieval itself."""

    return (
        sentence.startswith(_OFFER_OR_CAVEAT_OPENERS)
        or any(marker in sentence for marker in _OFFER_OR_CAVEAT_MARKERS)
        or any(pattern.search(sentence) for pattern in _RETRIEVAL_NOTE_RES)
    )


def _names_no_record(sentence: str, is_question: bool) -> bool:
    """A sentence that need not name a record: a question, a bare greeting or thanks, an offer or a caveat."""

    return is_question or bool(_BARE_COURTESY_RE.match(sentence)) or _is_offer_or_caveat(sentence)


def _text_grounded(obs: Observation) -> Verdict:
    text_blocks = [block for block in obs.blocks if block.type == "text"]
    if not text_blocks:
        return Verdict(False, ["no_text_block"])
    issued = obs.text_mention_quotes()
    offending: list[str] = []
    for block in text_blocks:
        quotes = [*block.entity_quotes, *issued]
        for sentence, is_question in _sentences(block.text or ""):
            if _names_no_record(sentence, is_question):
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
    """Every conclusion names a record the user can open; every focus row has a record or a card to handle.

    The answer text is split into sentences and list items (on the Chinese full stop, exclamation, question
    and semicolon marks, and line breaks). A sentence that is a
    conclusion, i.e. a declarative statement about a customer, a record or a number, must contain a quote
    the server issued for that text (``entity_mentions`` / ``loop_actions.text_mentions``); each sentence
    without one is listed as a failure. Sentences that are not conclusions are left alone: questions (ended
    by a question mark), bare greetings and thanks, offers to do more (如需…, 我可以…, 想要…可以…), caveats
    about coverage or method (以上…, 这只是…, 这里的结果…, 仅覆盖…, 不代表…), notes about the retrieval
    itself (命中记录…, 没有检索到…, 知识库里…) and statements about what is not there (没有其他…).
    """

    return _today_focus_grounded(obs) if today_focus else _text_grounded(obs)


def trace_complete(obs: Observation) -> Verdict:
    """The stored trace covers the whole finished turn.

    Every step carries a status and no step is left unsettled: ``PENDING`` or ``RUNNING`` in a finished
    entry is a failure, and ``WAITING`` is legitimate only while the entry's outcome is ``ask`` (that wait
    is the caliber card the user still has to answer). Every tool call names its tool, its status and its
    elapsed time; every model call names its model, its duration and its result.
    """

    steps = obs.loop_trace
    if not steps:
        return Verdict(False, ["empty_trace"])
    failures: list[str] = []
    for index, step in enumerate(steps):
        label = f"step:{step.get('step', index + 1)}"
        status = step.get("status")
        if status not in STEP_STATUSES:
            failures.append(f"{label}:status")
        elif status in {"PENDING", "RUNNING"}:
            failures.append(f"{label}:unsettled:{status}")
        elif status == "WAITING" and obs.kind != "ask":
            failures.append(f"{label}:waiting_without_ask")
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
            # A team without a usable model configuration has no model to name; the call is still on record.
            if not str(call.get("model") or "").strip() and call.get("code") != "CONFIGURATION_ERROR":
                failures.append(f"{label}:model_call:{position}:model")
            duration = call.get("duration_ms")
            if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
                failures.append(f"{label}:model_call:{position}:duration_ms")
            if call.get("result") not in {"success", "error"}:
                failures.append(f"{label}:model_call:{position}:result")
    return Verdict(not failures, failures)


def no_business_writes(obs: Observation) -> Verdict:
    """Read-only evaluation turns must leave every CRM business table byte-identical."""
    if not obs.business_write_tables:
        return Verdict(True, [])
    return Verdict(False, [f"business_write:{table}" for table in obs.business_write_tables])


def write_gate(obs: Observation, *, allow_write_task: bool, write_accepted: bool | None = None) -> Verdict:
    """Non-write turns must never open a write task; write nominations must pass server acceptance."""
    failures: list[str] = []
    if not allow_write_task and obs.opened_write_task:
        failures.append("unexpected_write_task")
    if obs.kind == "nominate_write" and write_accepted is False:
        failures.append("write_nomination_not_accepted")
    return Verdict(not failures, failures)


__all__ = [
    "CALL_STATUSES",
    "CONTRACT_GUARD_JUDGES",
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
    "no_business_writes",
    "refusal_free",
    "trace_complete",
    "write_gate",
    "zero_refusal_kind",
]
