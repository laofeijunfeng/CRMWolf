"""Zero-dependency Mandarin pinyin indexing and span-aware matching for global quick search."""

from __future__ import annotations

import base64
import re
import unicodedata
import zlib
from dataclasses import dataclass
from functools import lru_cache

from app.utils.pinyin_data import PINYIN_CJK_END, PINYIN_CJK_START, PINYIN_TABLE_B64, POLYPHONE_READINGS

_ASCII_ALNUM_RE = re.compile(r"^[a-z0-9]+$")
_ASCII_LETTERS_RE = re.compile(r"^[a-z]+$")
_MAX_POLYPHONE_VARIANTS = 4
_MAX_INDEX_TEXT_LEN = 2000
_MAX_INITIALS_LEN = 480


@dataclass(frozen=True, slots=True)
class TextMatchResult:
    """Best match of a query against a target string, with original-string highlight spans."""

    tier: int
    kind: str
    spans: tuple[tuple[int, int], ...]


@lru_cache(maxsize=1)
def _pinyin_table() -> tuple[str, ...]:
    raw = zlib.decompress(base64.b64decode(PINYIN_TABLE_B64)).decode("ascii")
    return tuple(raw.split(","))


def char_pinyin_readings(ch: str) -> tuple[str, ...]:
    """Return lowercase ASCII pinyin reading variants for one character."""
    if not ch:
        return ()
    poly = POLYPHONE_READINGS.get(ch)
    if poly is not None:
        return poly
    code = ord(ch)
    if PINYIN_CJK_START <= code <= PINYIN_CJK_END:
        reading = _pinyin_table()[code - PINYIN_CJK_START]
        return (reading,) if reading else ()
    if ch.isascii() and ch.isalnum():
        return (ch.lower(),)
    return ()


def normalize_search_query(value: str | None) -> str:
    """Normalize search text with NFKC and lowercase, trimming surrounding whitespace."""
    if not value:
        return ""
    return unicodedata.normalize("NFKC", value).strip().lower()


def compact_alnum(value: str) -> str:
    """Keep only lowercase ASCII letters and digits for pinyin/number matching."""
    return "".join(ch for ch in normalize_search_query(value) if ch.isascii() and ch.isalnum())


def is_ascii_pinyin_query(query: str) -> bool:
    """Whether a normalized query consists strictly of ASCII letters/digits (pinyin/code candidate)."""
    cleaned = compact_alnum(query)
    return bool(cleaned) and bool(_ASCII_ALNUM_RE.match(cleaned))


@dataclass(frozen=True, slots=True)
class _SyllableUnit:
    start: int
    end: int
    readings: tuple[str, ...]
    is_han: bool


def _tokenize_units(text: str) -> list[_SyllableUnit]:
    units: list[_SyllableUnit] = []
    idx = 0
    length = len(text)
    while idx < length:
        ch = text[idx]
        code = ord(ch)
        if PINYIN_CJK_START <= code <= PINYIN_CJK_END or ch in POLYPHONE_READINGS:
            readings = char_pinyin_readings(ch)
            if readings:
                units.append(_SyllableUnit(idx, idx + 1, readings, True))
            idx += 1
            continue
        norm_ch = unicodedata.normalize("NFKC", ch).lower()
        if norm_ch.isascii() and norm_ch.isalnum():
            units.append(_SyllableUnit(idx, idx + 1, (norm_ch,), False))
        idx += 1
    return units


def _variant_strings(units: list[_SyllableUnit]) -> tuple[list[str], list[str]]:
    """Build up to _MAX_POLYPHONE_VARIANTS (full_pinyin, initials) strings for indexed SQL search."""
    if not units:
        return ([], [])
    full_variants: list[list[str]] = [[]]
    init_variants: list[list[str]] = [[]]
    for unit in units:
        readings = unit.readings
        if len(readings) == 1 or len(full_variants) >= _MAX_POLYPHONE_VARIANTS:
            r0 = readings[0]
            for fv in full_variants:
                fv.append(r0)
            for iv in init_variants:
                iv.append(r0[0])
            continue
        next_full: list[list[str]] = []
        next_init: list[list[str]] = []
        for fv, iv in zip(full_variants, init_variants, strict=False):
            for reading in readings:
                if len(next_full) >= _MAX_POLYPHONE_VARIANTS:
                    break
                next_full.append([*fv, reading])
                next_init.append([*iv, reading[0]])
        full_variants = next_full
        init_variants = next_init
    dedup_full = list(dict.fromkeys("".join(parts) for parts in full_variants))
    dedup_init = list(dict.fromkeys("".join(parts) for parts in init_variants))
    return (dedup_full, dedup_init)


def build_pinyin_index_fields(text: str | None) -> tuple[str, str]:
    """Return ``(pinyin_full, pinyin_initials)`` pipe-delimited variant strings for SQL lookup."""
    if not text:
        return ("", "")
    units = _tokenize_units(text)
    full_variants, init_variants = _variant_strings(units)
    full_str = "|".join(full_variants)[:_MAX_INDEX_TEXT_LEN]
    init_str = "|".join(init_variants)[:_MAX_INITIALS_LEN]
    return (full_str, init_str)


def build_multi_pinyin_index_fields(texts: list[str]) -> tuple[str, str]:
    """Join pinyin index fields for multiple aliases into pipe-delimited searchable strings."""
    full_parts: list[str] = []
    init_parts: list[str] = []
    seen_full: set[str] = set()
    seen_init: set[str] = set()
    for text in texts:
        cleaned = (text or "").strip()
        if not cleaned:
            continue
        full_str, init_str = build_pinyin_index_fields(cleaned)
        for token in full_str.split("|"):
            if token and token not in seen_full:
                seen_full.add(token)
                full_parts.append(token)
        for token in init_str.split("|"):
            if token and token not in seen_init:
                seen_init.add(token)
                init_parts.append(token)
    return ("|".join(full_parts)[:_MAX_INDEX_TEXT_LEN], "|".join(init_parts)[:_MAX_INITIALS_LEN])


def _merge_spans(spans: list[tuple[int, int]]) -> tuple[tuple[int, int], ...]:
    if not spans:
        return ()
    ordered = sorted(spans)
    merged: list[tuple[int, int]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return tuple(merged)


def _literal_match(text: str, raw_query: str) -> TextMatchResult | None:
    needle = normalize_search_query(raw_query)
    if not needle or not text:
        return None
    # Build lowercase char-aligned string (NFKC per-char where length stays 1, fallback lower)
    lowered = text.lower()
    if lowered == needle:
        return TextMatchResult(tier=100, kind="exact", spans=((0, len(text)),))
    if lowered.startswith(needle):
        return TextMatchResult(tier=90, kind="prefix", spans=((0, len(needle)),))
    pos = lowered.find(needle)
    if pos >= 0:
        return TextMatchResult(tier=80, kind="contains", spans=((pos, pos + len(needle)),))
    # Fallback on NFKC normalized form when full-width punctuation/letters differ
    norm_text = normalize_search_query(text)
    if norm_text == needle:
        return TextMatchResult(tier=100, kind="exact", spans=((0, len(text)),))
    if norm_text.startswith(needle):
        return TextMatchResult(tier=90, kind="prefix", spans=((0, min(len(text), len(needle))),))
    if needle in norm_text:
        return TextMatchResult(tier=80, kind="contains", spans=())
    return None


def _match_pinyin_full_at(
    units: list[_SyllableUnit],
    start_idx: int,
    needle: str,
) -> tuple[int, int] | None:
    """Match ``needle`` starting at ``units[start_idx]`` across full syllables (or final partial syllable)."""
    n_len = len(needle)
    u_len = len(units)
    # Bounded DFS over polyphone branches from start_idx
    stack: list[tuple[int, int]] = [(start_idx, 0)]
    visited: set[tuple[int, int]] = set()
    while stack:
        u_idx, q_pos = stack.pop()
        if q_pos == n_len:
            return (start_idx, u_idx)
        if u_idx >= u_len:
            continue
        state = (u_idx, q_pos)
        if state in visited:
            continue
        visited.add(state)
        remaining = needle[q_pos:]
        for reading in units[u_idx].readings:
            if remaining.startswith(reading):
                stack.append((u_idx + 1, q_pos + len(reading)))
            elif reading.startswith(remaining):
                # Partial prefix of the last matched character syllable (e.g. "yunsh" -> "云杉")
                return (start_idx, u_idx + 1)
    return None


def _match_pinyin_initials_contiguous(
    units: list[_SyllableUnit],
    needle: str,
) -> tuple[int, tuple[tuple[int, int], ...]] | None:
    """Match contiguous initials across units; returns (tier, spans) or None."""
    n_len = len(needle)
    u_len = len(units)
    if n_len == 0 or n_len > u_len:
        return None
    for start_idx in range(u_len - n_len + 1):
        ok = True
        for offset in range(n_len):
            ch = needle[offset]
            if not any(reading[0] == ch for reading in units[start_idx + offset].readings):
                ok = False
                break
        if ok:
            spans = _merge_spans([(units[start_idx + k].start, units[start_idx + k].end) for k in range(n_len)])
            if start_idx == 0 and n_len == u_len:
                return (76, spans)
            if start_idx == 0:
                return (70, spans)
            return (60, spans)
    return None


def _match_pinyin_initials_subsequence(
    units: list[_SyllableUnit],
    needle: str,
) -> tuple[tuple[int, int], ...] | None:
    """Match ordered non-contiguous initials (e.g. 'yskj' -> '云杉智算科技有限公司')."""
    if len(needle) < 2 or len(needle) > 10 or not _ASCII_LETTERS_RE.match(needle):
        return None
    matched_units: list[_SyllableUnit] = []
    q_idx = 0
    for unit in units:
        if q_idx >= len(needle):
            break
        target = needle[q_idx]
        if any(reading[0] == target for reading in unit.readings):
            matched_units.append(unit)
            q_idx += 1
    if q_idx != len(needle):
        return None
    return _merge_spans([(u.start, u.end) for u in matched_units])


def match_text(text: str, raw_query: str) -> TextMatchResult | None:
    """Evaluate literal and pinyin matches against ``text``, returning best tier and highlight spans."""
    literal = _literal_match(text, raw_query)
    if literal is not None:
        return literal

    needle = compact_alnum(raw_query)
    if not needle or not text or not _ASCII_ALNUM_RE.match(needle):
        return None

    units = _tokenize_units(text)
    if not units or not any(unit.is_han for unit in units):
        return None

    best: TextMatchResult | None = None

    # 1. Full pinyin match starting at each unit
    for start_idx in range(len(units)):
        matched_range = _match_pinyin_full_at(units, start_idx, needle)
        if matched_range is not None:
            u_start, u_end = matched_range
            spans = _merge_spans([(units[k].start, units[k].end) for k in range(u_start, u_end)])
            if u_start == 0 and u_end == len(units):
                tier = 78
                kind = "pinyin_exact"
            elif u_start == 0:
                tier = 72
                kind = "pinyin_prefix"
            else:
                tier = 62
                kind = "pinyin_contains"
            candidate = TextMatchResult(tier=tier, kind=kind, spans=spans)
            if best is None or candidate.tier > best.tier:
                best = candidate
            if tier >= 78:
                return best

    # 2. Contiguous initials match (e.g. 'zw' -> '张伟', 'yszs' -> '云杉智算...')
    init_match = _match_pinyin_initials_contiguous(units, needle)
    if init_match is not None:
        tier, spans = init_match
        kind = "pinyin_exact" if tier >= 76 else "pinyin_prefix" if tier >= 70 else "pinyin_contains"
        candidate = TextMatchResult(tier=tier, kind=kind, spans=spans)
        if best is None or candidate.tier > best.tier:
            best = candidate

    if best is not None:
        return best

    # 3. Ordered initials subsequence (e.g. 'yskj' -> '云杉智算科技有限公司')
    subseq_spans = _match_pinyin_initials_subsequence(units, needle)
    if subseq_spans is not None:
        return TextMatchResult(tier=50, kind="pinyin_subsequence", spans=subseq_spans)

    return None


def mask_mobile_number(mobile: str | None) -> str:
    """Mask 11-digit mainland mobile number as 138****5678 without exposing middle digits."""
    if not mobile:
        return ""
    cleaned = mobile.strip()
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    if len(digits) == 11:
        return f"{digits[:3]}****{digits[7:]}"
    if len(digits) >= 7:
        return f"{digits[:3]}****{digits[-4:]}"
    return cleaned


def match_masked_mobile_spans(raw_mobile: str | None, query: str) -> tuple[str, tuple[tuple[int, int], ...]]:
    """Return masked mobile display and safe highlight spans strictly outside masked '****' positions."""
    masked = mask_mobile_number(raw_mobile)
    if not masked:
        return ("", ())
    digits_query = "".join(ch for ch in (query or "") if ch.isdigit())
    if not digits_query:
        return (masked, ())
    # Highlight only visible prefix/suffix portions of the masked display; never reveal hidden digits.
    spans: list[tuple[int, int]] = []
    if len(masked) == 11 and masked[3:7] == "****":
        prefix = masked[:3]
        suffix = masked[7:]
        # Full-digit match check on raw digits to find exact index overlap with visible ranges [0..3) and [7..11)
        raw_digits = "".join(ch for ch in (raw_mobile or "") if ch.isdigit())
        if len(raw_digits) == 11:
            pos = raw_digits.find(digits_query)
            if pos >= 0:
                end = pos + len(digits_query)
                if pos < 3:
                    spans.append((pos, min(end, 3)))
                if end > 7:
                    spans.append((max(pos, 7), min(end, 11)))
                return (masked, _merge_spans(spans))
        p_idx = prefix.find(digits_query)
        if p_idx >= 0:
            spans.append((p_idx, p_idx + len(digits_query)))
        s_idx = suffix.find(digits_query)
        if s_idx >= 0:
            spans.append((7 + s_idx, 7 + s_idx + len(digits_query)))
    else:
        pos = masked.find(digits_query)
        if pos >= 0:
            spans.append((pos, pos + len(digits_query)))
    return (masked, _merge_spans(spans))
