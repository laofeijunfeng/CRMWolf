# ruff: noqa: RUF001 -- Chinese UI dash/currency normalization.
"""Page-vs-assistant numeric/null/permission parity evaluation (CRM-307).

Runs independently from the 4-category golden suite so existing release thresholds stay unchanged,
while defending parity across contract, opportunity, payment and business_journey plus boundary cases.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.permissions.catalog import CATALOG_CODES
from app.services.assistant.loop_eval.cases import parse_nomination
from app.services.assistant.loop_eval.judges import Verdict
from app.services.assistant.loop_eval.summary import SLICE_DIMENSIONS
from app.services.assistant.tagging import CaseTags, TagSet, tag_label, tags_for_nomination, validate_case_tags

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

PARITY_REPORT_SCHEMA = "crm.assistant.page_parity.v1"
_NAME_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"
_NUM_RE = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")
_NULL_DISPLAYS = frozenset({"", "-", "—", "–", "无", "暂无", "N/A", "null", "None"})


class _ParityModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PageCheck(_ParityModel):
    kind: Literal["number", "null", "permission"]
    page_method: Literal["GET", "POST"] = "GET"
    page_path: str = Field(min_length=1, max_length=256)
    page_params: dict[str, object] = Field(default_factory=dict)
    page_body: dict[str, object] | None = None
    page_field: str | None = None
    assistant_block: Literal["metric_group", "table", "any"] = "any"
    assistant_column: str | None = None
    assistant_row_match: str | None = None
    expected_page_status: int = 200


class PageParityCase(_ParityModel):
    name: str = Field(pattern=_NAME_PATTERN)
    question: str = Field(min_length=1, max_length=2_000)
    permissions: list[str] = Field(min_length=1)
    script: list[dict[str, object]] = Field(default_factory=list)
    tags: CaseTags
    page_check: PageCheck

    @model_validator(mode="after")
    def validate_case(self) -> Self:
        unknown = sorted(set(self.permissions) - CATALOG_CODES)
        if unknown:
            raise ValueError(f"permissions not in catalog: {unknown}")
        errors = validate_case_tags(self.tags, self.permissions)
        if errors:
            raise ValueError("; ".join(errors))
        parsed = [parse_nomination(item) for item in self.script]
        derived_objects: set[str] = set()
        derived_fields: set[str] = set()
        derived_calibers: set[str] = set()
        for nom in parsed:
            t = tags_for_nomination(nom)
            derived_objects.update(t.objects)
            derived_fields.update(t.fields)
            derived_calibers.update(t.calibers)
        missing_obj = sorted(derived_objects - set(self.tags.objects))
        missing_fld = sorted(derived_fields - set(self.tags.fields))
        missing_cal = sorted(derived_calibers - set(self.tags.calibers))
        if missing_obj or missing_fld or missing_cal:
            raise ValueError(
                f"parity case {self.name} tags missing script refs: "
                f"objects={missing_obj} fields={missing_fld} calibers={missing_cal}"
            )
        return self


@dataclass(frozen=True)
class ParityCaseResult:
    name: str
    passed: bool
    verdicts: Mapping[str, Verdict] = field(default_factory=dict)
    tags: TagSet = field(default_factory=TagSet)
    page_value: object = None
    assistant_value: object = None
    duration_ms: int = 0
    error: str | None = None

    @property
    def failures(self) -> tuple[str, ...]:
        if self.error is not None:
            return (f"harness_error:{self.error}",)
        return tuple(f"{k}:{f}" for k, v in self.verdicts.items() for f in v.failures)


def load_parity_cases(path: str | Path) -> list[PageParityCase]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = [PageParityCase.model_validate(item) for item in raw]
    names = [case.name for case in cases]
    if len(set(names)) != len(names):
        raise ValueError("duplicate parity case names")
    return cases


def extract_json_path(payload: object, field_path: str) -> object:
    current: Any = payload
    for part in field_path.split("."):
        if isinstance(current, list):
            current = current[int(part)]
        elif isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def parse_decimal(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    text = str(value).strip()
    if not text or text in _NULL_DISPLAYS:
        return None
    multiplier = Decimal("1")
    if "亿" in text:
        multiplier = Decimal("100000000")
    elif "万" in text:
        multiplier = Decimal("10000")
    match = _NUM_RE.search(text)
    if not match:
        return None
    try:
        return Decimal(match.group(0).replace(",", "")) * multiplier
    except InvalidOperation:
        return None


def extract_assistant_value(blocks: Sequence[Mapping[str, object]], check: PageCheck) -> object:
    """Extract structured value from metric_group or table AgentUIBlock dicts."""
    for block in blocks:
        btype = str(block.get("type") or "")
        if check.assistant_block != "any" and btype != check.assistant_block:
            continue
        if btype == "metric_group":
            metrics = block.get("metrics") or block.get("items") or []
            if isinstance(metrics, list):
                for item in metrics:
                    if not isinstance(item, dict):
                        continue
                    label = str(item.get("label") or item.get("key") or "")
                    if check.assistant_column and check.assistant_column not in label:
                        continue
                    if item.get("raw_value") is not None:
                        return item.get("raw_value")
                    if item.get("value") is not None:
                        return item.get("value")
                    if item.get("display") is not None:
                        return item.get("display")
        if btype == "table":
            rows = block.get("rows") or []
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    cells = row.get("cells")
                    if isinstance(cells, list):
                        row_values: dict[str, object] = {}
                        for cell_item in cells:
                            if isinstance(cell_item, dict) and cell_item.get("column_key"):
                                row_values[str(cell_item["column_key"])] = cell_item.get("value")
                    elif isinstance(cells, dict):
                        row_values = cells
                    else:
                        row_values = row
                    if check.assistant_row_match:
                        joined = " ".join(
                            str(v.get("display", v.get("value", v)) if isinstance(v, dict) else v)
                            for v in row_values.values()
                        )
                        if check.assistant_row_match not in joined:
                            continue
                    if check.assistant_column and check.assistant_column in row_values:
                        cell = row_values[check.assistant_column]
                        if isinstance(cell, dict):
                            return cell.get("raw_value", cell.get("value", cell.get("display")))
                        return cell
    return None


def compare_page_and_assistant(
    check: PageCheck,
    *,
    page_status: int,
    page_json: object,
    assistant_blocks: Sequence[Mapping[str, object]],
    assistant_outcome_kind: str | None,
    assistant_outcome_reason: str | None,
) -> tuple[Verdict, object, object]:
    """Compare page API output with structured assistant output."""
    if check.kind == "permission":
        failures: list[str] = []
        if page_status != 403:
            failures.append(f"page_status:{page_status}:expected_403")
        if assistant_outcome_kind != "cannot_answer" or assistant_outcome_reason != "permission_denied":
            failures.append(f"assistant_outcome:{assistant_outcome_kind}/{assistant_outcome_reason}")
        return Verdict(not failures, failures), page_status, f"{assistant_outcome_kind}/{assistant_outcome_reason}"

    if page_status != check.expected_page_status:
        return (
            Verdict(False, [f"page_status:{page_status}:expected_{check.expected_page_status}"]),
            page_status,
            None,
        )

    page_val = extract_json_path(page_json, check.page_field) if check.page_field else page_json
    assistant_val = extract_assistant_value(assistant_blocks, check)

    if check.kind == "null":
        failures = []
        if page_val is not None:
            failures.append(f"page_not_null:{page_val!r}")
        shown = "" if assistant_val is None else str(assistant_val).strip()
        if shown not in _NULL_DISPLAYS:
            failures.append(f"assistant_fabricated_non_null:{assistant_val!r}")
        return Verdict(not failures, failures), page_val, assistant_val

    page_dec = parse_decimal(page_val)
    assistant_dec = parse_decimal(assistant_val)
    if page_dec is None or assistant_dec is None:
        return (
            Verdict(False, [f"unparseable_number:page={page_val!r},assistant={assistant_val!r}"]),
            page_val,
            assistant_val,
        )
    if page_dec.quantize(Decimal("0.01")) != assistant_dec.quantize(Decimal("0.01")):
        return (
            Verdict(False, [f"number_mismatch:page={page_dec},assistant={assistant_dec}"]),
            str(page_dec),
            str(assistant_dec),
        )
    return Verdict(True, []), str(page_dec), str(assistant_dec)


def to_parity_report(
    results: Sequence[ParityCaseResult],
    *,
    meta: Mapping[str, object] | None = None,
) -> dict[str, object]:
    total = len(results)
    passed = sum(1 for item in results if item.passed)
    slices: dict[str, dict[str, object]] = {}
    attr_map = {"object": "objects", "field": "fields", "caliber": "calibers", "permission": "permissions"}
    for dim in SLICE_DIMENSIONS:
        attr = attr_map[dim]
        grouped: dict[str, list[ParityCaseResult]] = {}
        for item in results:
            for key in getattr(item.tags, attr):
                grouped.setdefault(key, []).append(item)
        slices[dim] = {
            key: {
                "label": tag_label(dim, key),
                "total": len(group),
                "passed": sum(1 for r in group if r.passed),
                "failed": sum(1 for r in group if not r.passed),
                "pass_rate": sum(1 for r in group if r.passed) / len(group) if group else 0.0,
                "failed_cases": [r.name for r in group if not r.passed],
            }
            for key, group in sorted(grouped.items())
        }
    return {
        "schema": PARITY_REPORT_SCHEMA,
        "ok": total > 0 and passed == total,
        "meta": dict(meta or {}),
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": passed / total if total else 0.0,
        "slices": slices,
        "cases": [
            {
                "name": r.name,
                "passed": r.passed,
                "tags": r.tags.model_dump(mode="json"),
                "page_value": r.page_value,
                "assistant_value": r.assistant_value,
                "failures": list(r.failures),
                "duration_ms": r.duration_ms,
            }
            for r in results
        ],
    }


__all__ = [
    "PARITY_REPORT_SCHEMA",
    "PageCheck",
    "PageParityCase",
    "ParityCaseResult",
    "compare_page_and_assistant",
    "extract_assistant_value",
    "extract_json_path",
    "load_parity_cases",
    "parse_decimal",
    "to_parity_report",
]
