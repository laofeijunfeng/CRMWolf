"""Pass-rate summary and release thresholds for the sales-assistant loop evaluation (CRM-295).

One run produces one ``EvalSummary``: per-case verdicts, the pass rate of each category, the overall
rate, and how often the trace itself was complete. Thresholds come from a JSON file and are only
evaluated here, never inside a judge, so the recorded suite and the real-model run share one summary.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from app.services.assistant.loop_eval.cases import CATEGORIES, CATEGORY_MINIMUMS
from app.services.assistant.loop_eval.judges import CONTRACT_GUARD_JUDGES, Verdict
from app.services.assistant.tagging import TagSet, registered_objects, tag_label

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


# The one judge every case runs; its threshold is the measurable form of "trace coverage is 100%".
TRACE_JUDGE = "trace_complete"
EvalMode = Literal["recorded", "live"]
JUDGE_METRICS: frozenset[str] = frozenset({TRACE_JUDGE})
REPORT_SCHEMA = "crm.assistant.loop_eval.v1"
SLICE_DIMENSIONS: tuple[str, ...] = ("object", "field", "caliber", "permission")
_DIMENSION_ATTR: dict[str, str] = {
    "object": "objects",
    "field": "fields",
    "caliber": "calibers",
    "permission": "permissions",
}


@dataclass(frozen=True)
class CaseResult:
    name: str
    category: str
    passed: bool
    # Judge name -> verdict, in the order the judges ran.
    judges: Mapping[str, Verdict] = field(default_factory=dict)
    duration_ms: int = 0
    # The harness itself failed before the judges could run; such a case never passes.
    error: str | None = None
    # Diagnostic lines the harness kept while the case ran (provider failures, transport errors, causes).
    notes: tuple[str, ...] = ()
    # Why the case failed; ``None`` when it passed. See the harness's ``classify_failure``.
    failure_class: str | None = None
    tags: TagSet = field(default_factory=TagSet)

    @property
    def failures(self) -> tuple[str, ...]:
        if self.error is not None:
            return (f"harness_error:{self.error}",)
        return tuple(f"{judge}:{failure}" for judge, verdict in self.judges.items() for failure in verdict.failures)


@dataclass(frozen=True)
class RunMeta:
    """How the run was produced; the report keeps all of it so two baselines can be compared."""

    mode: EvalMode
    model: str
    temperature: float | None
    started_at: str
    finished_at: str
    duration_seconds: float
    # Anything else worth keeping next to the numbers (credential source, git revision, ...).
    extra: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class EvalSummary:
    meta: RunMeta
    results: tuple[CaseResult, ...]

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def failed(self) -> int:
        return self.total - self.passed

    @property
    def ok(self) -> bool:
        return self.failed == 0 and self.total > 0

    def category_results(self, category: str) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.results if result.category == category)

    def category_rate(self, category: str) -> float:
        results = self.category_results(category)
        if not results:
            return 0.0
        return sum(1 for result in results if result.passed) / len(results)

    def judge_rate(self, judge: str) -> float:
        """The share of cases that passed ``judge``; a case where it never ran counts as not passed."""

        if not self.results:
            return 0.0
        passed = sum(1 for result in self.results if result.judges.get(judge, Verdict(False, ["not_run"])).passed)
        return passed / len(self.results)

    def rate(self, metric: str) -> float:
        if metric in CATEGORY_MINIMUMS:
            return self.category_rate(metric)
        if metric in JUDGE_METRICS:
            return self.judge_rate(metric)
        if metric == "overall":
            return self.passed / self.total if self.total else 0.0
        raise ValueError(f"unknown metric: {metric}")

    def rates(self) -> dict[str, float]:
        return {
            "overall": self.rate("overall"),
            TRACE_JUDGE: self.judge_rate(TRACE_JUDGE),
            **{category: self.category_rate(category) for category in CATEGORIES},
        }

    def failing(self) -> tuple[CaseResult, ...]:
        return tuple(result for result in self.results if not result.passed)

    def failure_classes(self) -> dict[str, int]:
        """How many cases failed for each reason; a run that passes everything reports nothing."""

        counts: dict[str, int] = {}
        for result in self.failing():
            key = result.failure_class or "unclassified"
            counts[key] = counts.get(key, 0) + 1
        return counts

    def slice_results(self, dimension: str, key: str) -> tuple[CaseResult, ...]:
        attr = _DIMENSION_ATTR.get(dimension)
        if attr is None:
            raise ValueError(f"unknown slice dimension: {dimension}")
        return tuple(result for result in self.results if key in getattr(result.tags, attr))

    def slices(self, dimension: str) -> dict[str, dict[str, object]]:
        attr = _DIMENSION_ATTR.get(dimension)
        if attr is None:
            raise ValueError(f"unknown slice dimension: {dimension}")
        grouped: dict[str, list[CaseResult]] = {}
        for result in self.results:
            for key in getattr(result.tags, attr):
                grouped.setdefault(key, []).append(result)
        report: dict[str, dict[str, object]] = {}
        for key in sorted(grouped):
            items = grouped[key]
            passed = sum(1 for item in items if item.passed)
            failed_items = [item for item in items if not item.passed]
            classes: dict[str, int] = {}
            for item in failed_items:
                cls = item.failure_class or "unclassified"
                classes[cls] = classes.get(cls, 0) + 1
            report[key] = {
                "label": tag_label(dimension, key),
                "total": len(items),
                "passed": passed,
                "failed": len(failed_items),
                "pass_rate": passed / len(items) if items else 0.0,
                "failure_classes": classes,
                "failed_cases": [item.name for item in failed_items],
            }
        return report

    def uncovered_objects(self) -> list[str]:
        covered = {obj for result in self.results for obj in result.tags.objects}
        return sorted(registered_objects() - covered)


@dataclass(frozen=True)
class ThresholdViolation:
    metric: str
    required: float
    actual: float
    # The cases that kept the metric below its threshold.
    failing: tuple[str, ...]


def summarize(results: Sequence[CaseResult], meta: RunMeta) -> EvalSummary:
    return EvalSummary(meta=meta, results=tuple(results))


def load_thresholds(path: str | Path) -> dict[str, float]:
    """Read ``{metric: minimum rate}``; keys starting with ``_`` are notes and are dropped."""

    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("thresholds must be a JSON object")
    thresholds: dict[str, float] = {}
    for key, value in raw.items():
        if key.startswith("_"):
            continue
        if not isinstance(value, int | float) or isinstance(value, bool) or not 0 <= value <= 1:
            raise ValueError(f"threshold {key} must be a number between 0 and 1")
        thresholds[key] = float(value)
    return thresholds


def evaluate_thresholds(summary: EvalSummary, thresholds: Mapping[str, float]) -> list[ThresholdViolation]:
    """Every threshold the run falls below, in file order; an empty list means the run may ship."""

    violations: list[ThresholdViolation] = []
    for metric, required in thresholds.items():
        actual = summary.rate(metric)
        if actual + 1e-9 >= required:
            continue
        if metric in CATEGORY_MINIMUMS:
            failing = tuple(result.name for result in summary.category_results(metric) if not result.passed)
        elif metric == "overall":
            failing = tuple(result.name for result in summary.failing())
        else:
            failing = tuple(
                result.name for result in summary.results if not result.judges.get(metric, Verdict(False, [])).passed
            )
        violations.append(ThresholdViolation(metric, float(required), actual, failing))
    return violations


def to_report(
    summary: EvalSummary,
    thresholds: Mapping[str, float] | None = None,
    meta: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """The JSON-able artifact a release attaches: how it ran, the rates, the thresholds, every failure."""

    limits = dict(thresholds or {})
    violations = evaluate_thresholds(summary, limits)
    meta_payload: dict[str, object] = {
        "mode": summary.meta.mode,
        "model": summary.meta.model,
        "temperature": summary.meta.temperature,
        "started_at": summary.meta.started_at,
        "finished_at": summary.meta.finished_at,
        "duration_seconds": summary.meta.duration_seconds,
        "cases": {
            "total": summary.total,
            "by_category": {category: len(summary.category_results(category)) for category in CATEGORIES},
        },
        **dict(summary.meta.extra),
        **dict(meta or {}),
    }
    return {
        "schema": REPORT_SCHEMA,
        "ok": summary.ok and not violations,
        "meta": meta_payload,
        "rates": summary.rates(),
        "thresholds": limits,
        # Judges that only restate a server guarantee; their verdicts are not evidence about the model.
        "contract_guard_judges": sorted(CONTRACT_GUARD_JUDGES),
        "failure_classes": summary.failure_classes(),
        "slices": {
            **{dimension: summary.slices(dimension) for dimension in SLICE_DIMENSIONS},
            "uncovered_objects": summary.uncovered_objects(),
        },
        "violations": [
            {
                "metric": violation.metric,
                "required": violation.required,
                "actual": violation.actual,
                "failed_cases": list(violation.failing),
            }
            for violation in violations
        ],
        "cases": [
            {
                "name": result.name,
                "category": result.category,
                "passed": result.passed,
                "tags": result.tags.model_dump(mode="json"),
                "judges": {
                    judge: {"passed": verdict.passed, "contract_guard": judge in CONTRACT_GUARD_JUDGES}
                    for judge, verdict in result.judges.items()
                },
                "failures": list(result.failures),
                "duration_ms": result.duration_ms,
                **({"error": result.error} if result.error is not None else {}),
                **({"failure_class": result.failure_class} if not result.passed else {}),
                **({"notes": list(result.notes)} if not result.passed and result.notes else {}),
            }
            for result in summary.results
        ],
    }


__all__ = [
    "JUDGE_METRICS",
    "REPORT_SCHEMA",
    "SLICE_DIMENSIONS",
    "TRACE_JUDGE",
    "CaseResult",
    "EvalMode",
    "EvalSummary",
    "RunMeta",
    "ThresholdViolation",
    "evaluate_thresholds",
    "load_thresholds",
    "summarize",
    "to_report",
]
