"""Unit tests for live-eval release gate logic and CLI script (CRM-307)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from app.services.assistant.loop_eval.gate import check_live_eval_gate
from app.services.assistant.loop_eval.summary import REPORT_SCHEMA
from scripts.check_assistant_loop_live_eval_gate import main as gate_cli_main

if TYPE_CHECKING:
    from pathlib import Path


def _sample_report(*, mode: str = "live", model: str = "gpt-5-5", zero_refusal: float = 1.0) -> dict[str, object]:
    return {
        "schema": REPORT_SCHEMA,
        "ok": zero_refusal >= 0.9,
        "meta": {"mode": mode, "model": model},
        "rates": {
            "overall": 0.96,
            "trace_complete": 1.0,
            "zero_refusal": zero_refusal,
            "ask_before_compute": 0.95,
            "multi_step": 0.9,
            "grounded_conclusions": 1.0,
        },
        "cases": [
            {
                "name": "zr_example_fail",
                "category": "zero_refusal",
                "passed": zero_refusal >= 1.0,
                "judges": {"trace_complete": {"passed": True}},
            }
        ],
    }


def _confirmed_thresholds() -> dict[str, object]:
    return {
        "_status": "confirmed",
        "_confirmed_at": "2026-12-25T10:00:00+00:00",
        "_baseline": {
            "model": "gpt-5-5",
            "measured_at": "2026-12-25T10:00:00+00:00",
            "rates": {
                "overall": 0.95,
                "trace_complete": 1.0,
                "zero_refusal": 0.95,
                "ask_before_compute": 0.9,
                "multi_step": 0.85,
                "grounded_conclusions": 0.95,
            },
        },
        "zero_refusal": 0.95,
        "ask_before_compute": 0.9,
        "multi_step": 0.8,
        "grounded_conclusions": 0.95,
        "trace_complete": 1.0,
    }


def test_gate_rejects_unconfirmed_thresholds() -> None:
    thresholds = {
        "_note": "proposal only",
        "zero_refusal": 1.0,
        "trace_complete": 1.0,
    }
    result = check_live_eval_gate(_sample_report(), thresholds)
    assert result.ok is False
    assert any("thresholds_unconfirmed" in err for err in result.errors)


def test_gate_rejects_recorded_mode_and_lists_violations() -> None:
    recorded = check_live_eval_gate(_sample_report(mode="recorded"), _confirmed_thresholds())
    assert recorded.ok is False
    assert any("report_mode_not_live" in err for err in recorded.errors)

    failing = check_live_eval_gate(_sample_report(zero_refusal=0.8), _confirmed_thresholds())
    assert failing.ok is False
    assert len(failing.violations) == 1
    assert failing.violations[0].metric == "zero_refusal"
    assert failing.violations[0].failed_cases == ("zr_example_fail",)


def test_gate_passes_and_computes_baseline_delta_and_cli_exit_code(tmp_path: Path) -> None:
    report_path = tmp_path / "report.json"
    thresholds_path = tmp_path / "thresholds.json"
    report_path.write_text(json.dumps(_sample_report()), encoding="utf-8")
    thresholds_path.write_text(json.dumps(_confirmed_thresholds()), encoding="utf-8")

    result = check_live_eval_gate(_sample_report(), _confirmed_thresholds())
    assert result.ok is True
    assert result.model == "gpt-5-5"
    assert result.baseline_delta["zero_refusal"] == 0.05

    assert gate_cli_main(["--report", str(report_path), "--thresholds", str(thresholds_path)]) == 0

    report_path.write_text(json.dumps(_sample_report(zero_refusal=0.5)), encoding="utf-8")
    assert gate_cli_main(["--report", str(report_path), "--thresholds", str(thresholds_path)]) == 1
