"""Release gate for live sales-assistant loop evaluations (CRM-307).

Pure validation over a saved live-eval JSON report and the confirmed thresholds JSON file.
Never calls a model and never replaces the deterministic CI recorded suite.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.services.assistant.loop_eval.summary import REPORT_SCHEMA

if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(frozen=True)
class GateViolation:
    metric: str
    required: float
    actual: float
    failed_cases: tuple[str, ...] = ()


@dataclass(frozen=True)
class GateResult:
    ok: bool
    model: str
    violations: tuple[GateViolation, ...] = ()
    errors: tuple[str, ...] = ()
    baseline_delta: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "model": self.model,
            "errors": list(self.errors),
            "violations": [
                {
                    "metric": v.metric,
                    "required": v.required,
                    "actual": v.actual,
                    "failed_cases": list(v.failed_cases),
                }
                for v in self.violations
            ],
            "baseline_delta": dict(self.baseline_delta),
        }


def check_live_eval_gate(
    report: Mapping[str, object],
    thresholds_file: Mapping[str, object],
    *,
    baseline_report: Mapping[str, object] | None = None,
) -> GateResult:
    """Validate that a live-eval report satisfies confirmed release thresholds."""
    errors: list[str] = []
    schema = report.get("schema")
    if schema != REPORT_SCHEMA:
        errors.append(f"invalid_report_schema:{schema!r}")

    meta = report.get("meta")
    mode = meta.get("mode") if isinstance(meta, dict) else None
    model = str(meta.get("model") or "") if isinstance(meta, dict) else ""
    if mode != "live":
        errors.append(f"report_mode_not_live:{mode!r}")
    if not model.strip():
        errors.append("missing_report_model")

    if thresholds_file.get("_status") != "confirmed" or not isinstance(thresholds_file.get("_baseline"), dict):
        errors.append("thresholds_unconfirmed: run first live baseline and confirm thresholds before gating")

    rates_raw = report.get("rates")
    rates: dict[str, float] = {}
    if isinstance(rates_raw, dict):
        for k, v in rates_raw.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                rates[str(k)] = float(v)
    else:
        errors.append("missing_report_rates")

    thresholds: dict[str, float] = {}
    for key, value in thresholds_file.items():
        if key.startswith("_"):
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1:
            thresholds[key] = float(value)
        else:
            errors.append(f"invalid_threshold:{key}")

    if not thresholds:
        errors.append("empty_thresholds")

    cases_raw = report.get("cases")
    cases = [c for c in cases_raw if isinstance(c, dict)] if isinstance(cases_raw, list) else []

    violations: list[GateViolation] = []
    for metric, required in thresholds.items():
        if metric not in rates:
            errors.append(f"missing_rate_for_metric:{metric}")
            continue
        actual = rates[metric]
        if actual + 1e-9 >= required:
            continue
        failed_cases = _failed_cases_for_metric(cases, metric)
        violations.append(GateViolation(metric=metric, required=required, actual=actual, failed_cases=failed_cases))

    baseline_rates = _baseline_rates(baseline_report, thresholds_file)
    delta: dict[str, float] = {}
    for metric, actual in rates.items():
        if metric in baseline_rates:
            delta[metric] = round(actual - baseline_rates[metric], 4)

    ok = not errors and not violations
    return GateResult(
        ok=ok,
        model=model,
        violations=tuple(violations),
        errors=tuple(errors),
        baseline_delta=delta,
    )


def _baseline_rates(
    baseline_report: Mapping[str, object] | None,
    thresholds_file: Mapping[str, object],
) -> dict[str, float]:
    baseline_section = thresholds_file.get("_baseline")
    source = (
        baseline_report.get("rates")
        if baseline_report is not None
        else (baseline_section.get("rates") if isinstance(baseline_section, dict) else None)
    )
    if not isinstance(source, dict):
        return {}
    return {
        str(k): float(v)
        for k, v in source.items()
        if isinstance(v, (int, float)) and not isinstance(v, bool)
    }


def _failed_cases_for_metric(cases: list[dict[str, object]], metric: str) -> tuple[str, ...]:
    failed: list[str] = []
    for case in cases:
        name = str(case.get("name") or "")
        if not name:
            continue
        if metric == "overall":
            if not case.get("passed"):
                failed.append(name)
        elif metric == "trace_complete":
            judges = case.get("judges")
            verdict = judges.get("trace_complete") if isinstance(judges, dict) else None
            if not (isinstance(verdict, dict) and verdict.get("passed")):
                failed.append(name)
        elif case.get("category") == metric and not case.get("passed"):
            failed.append(name)
    return tuple(failed)


__all__ = ["GateResult", "GateViolation", "check_live_eval_gate"]
