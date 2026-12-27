# ruff: noqa: RUF001 -- The sentence delimiters and caveat openers are exact Chinese copy.
"""What makes a reply sentence grounded: it names a record the server issued for this turn.

The loop and the evaluation judge share this module so they cannot disagree: the loop sends an answer
back to the model while the turn is still open, the judge decides the same thing on the stored entry.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

# The server's own stand-in for an answer whose numbers it could not check: it claims nothing about a record.
NUMBER_FALLBACK_TEXT = "已整理下方数据，具体数字请以结果卡为准。"
NUMBER_WARNING_TITLE = "请以结果卡为准"
# The title of the server's notice that a search came back empty: an honest empty, so no conclusion to ground.
EMPTY_RESULT_TITLE = "没查到数据"
_BULLET_RE = re.compile(r"^\s*(?:[-*•·]|(?:\d+)[.、)])\s*")
_SENTENCE_SPLIT_RE = re.compile(r"[。！？；!?\n;]+")
# A fragment with no letter, digit or CJK character (a stray quote left by a line break) claims nothing.
_WORD_RE = re.compile(r"[\w\u4e00-\u9fff]")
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
    "建议",
    "命中记录",
    "除这条以外",
    "除这条外",
    "空命中",
    "无命中",
    "没有其他",
)
# The same kinds of sentence, recognised wherever the wording sits inside it.
_OFFER_OR_CAVEAT_MARKERS: tuple[str, ...] = (
    "如需",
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
    # What the query cannot express, which source prevails and what was left out qualify the answer rather
    # than claim about a record.
    "现有查询",
    "为准",
    "被略去",
    "被省略",
    "被裁剪",
    "未展示",
    "没有展示",
    "未包含",
    "不能据此判断",
    "CRM 之外",
    "供你判断",
    "按原文",
)
# A note on the retrieval itself: a negated find (e.g. 没检索到 / 检索不到 / 查不到) or a knowledge
# base as the place something was read. Only explicit retrieval-absence phrasings qualify.
_RETRIEVAL_NOTE_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^[^，。；]{0,24}?(?:没有|没|未)[^，。；]{0,8}?(?:检索到|查到|找到|命中)"),
    re.compile(r"(?:现有记录|CRM|跟进|会议纪要|记录)[^。；]{0,16}?(?:检索不到|查不到|找不到|未检索到|未查到|没有查到|没查到)"),
    # A statement that opens by naming the team knowledge is about that document, not about a CRM record.
    re.compile(r"^[^，。；]{0,16}?(?:知识库|团队知识)"),
)


def split_sentences(text: str) -> list[tuple[str, bool]]:
    """``(sentence, is_question)`` in order; bullets and the delimiters themselves are dropped.

    The delimiter decides the second part: a sentence a question mark ends is a question, whatever
    wording it carries.
    """

    sentences: list[tuple[str, bool]] = []
    position = 0
    for match in _SENTENCE_SPLIT_RE.finditer(text):
        sentence = _BULLET_RE.sub("", text[position : match.start()]).strip()
        if sentence and _WORD_RE.search(sentence):
            sentences.append((sentence, "？" in match.group() or "?" in match.group()))
        position = match.end()
    tail = _BULLET_RE.sub("", text[position:]).strip()
    if tail and _WORD_RE.search(tail):
        sentences.append((tail, False))
    return sentences


def _is_offer_or_caveat(sentence: str) -> bool:
    """An offer to do more, a caveat about coverage or method, or a note on the retrieval itself."""

    return (
        sentence.startswith(_OFFER_OR_CAVEAT_OPENERS)
        or any(marker in sentence for marker in _OFFER_OR_CAVEAT_MARKERS)
        or any(pattern.search(sentence) for pattern in _RETRIEVAL_NOTE_RES)
    )


def names_no_record(sentence: str, is_question: bool) -> bool:
    """A sentence that need not name a record: a question, a bare greeting or thanks, an offer or a caveat."""

    return is_question or bool(_BARE_COURTESY_RE.match(sentence)) or _is_offer_or_caveat(sentence)


def ungrounded_sentences(text: str, quotes: Sequence[str]) -> list[str]:
    """Conclusion sentences of ``text`` that contain none of the record ``quotes``.

    Questions, greetings, offers and caveats are left alone; every other sentence is a conclusion and
    has to name a record the server issued (ADR 0013 §7: 每条结论有来源).
    """

    offending: list[str] = []
    for sentence, is_question in split_sentences(text):
        if names_no_record(sentence, is_question):
            continue
        if not any(quote and quote in sentence for quote in quotes):
            offending.append(sentence)
    return offending


__all__ = [
    "EMPTY_RESULT_TITLE",
    "NUMBER_FALLBACK_TEXT",
    "NUMBER_WARNING_TITLE",
    "names_no_record",
    "split_sentences",
    "ungrounded_sentences",
]
