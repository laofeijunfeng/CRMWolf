"""Opt-in real-model evaluation of the 3.0 sales-assistant loop (CRM-295).

The same 65 cases as the recorded suite, driven by the real provider transport instead of a recorded script.
It measures how often the model itself meets the contract and is run by hand before a release or to take a
baseline; its thresholds are proposals until the first baseline is confirmed:

    CRMWOLF_ASSISTANT_LOOP_LIVE_EVAL=1 CRMWOLF_LOOP_EVAL_API_HOST=... CRMWOLF_LOOP_EVAL_API_KEY=... \\
        CRMWOLF_LOOP_EVAL_MODEL=... pytest tests/unit/test_assistant_loop_live_eval.py -q -s --no-cov

The report is written to ``CRMWOLF_LOOP_EVAL_REPORT`` (default ``/tmp/assistant-loop-live-eval.json``) and is
the artifact a release attaches. ``CRMWOLF_LOOP_EVAL_CONCURRENCY`` sets how many cases run at once
(default 4); every failing case is classified so provider latency, invalid model output, transport trouble
and model behaviour can be told apart.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from app.services.assistant import loop_eval
from tests.unit import assistant_loop_eval_harness as harness
from tests.unit.assistant_loop_eval_harness import CASES_PATH, LIVE_ENV_FLAG, THRESHOLDS_PATH

pytestmark = pytest.mark.skipif(
    os.getenv(LIVE_ENV_FLAG) != "1",
    reason=f"live model evaluation is opt-in: set {LIVE_ENV_FLAG}=1 with {harness.LIVE_ENV_HOST}, "
    f"{harness.LIVE_ENV_KEY} and {harness.LIVE_ENV_MODEL}",
)

REPORT_PATH = Path(os.getenv("CRMWOLF_LOOP_EVAL_REPORT", "/tmp/assistant-loop-live-eval.json"))


def test_live_model_meets_the_release_thresholds() -> None:
    thresholds = loop_eval.load_thresholds(THRESHOLDS_PATH)
    summary = asyncio.run(
        harness.run_cases(loop_eval.load_cases(CASES_PATH), mode="live", extra_meta={"report": str(REPORT_PATH)})
    )
    violations = loop_eval.evaluate_thresholds(summary, thresholds)
    report = loop_eval.to_report(summary, thresholds)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nmodel {summary.meta.model} · {summary.meta.duration_seconds}s · report {REPORT_PATH}")
    print("\n".join(harness.format_rates(summary)))
    print("\n".join(harness.format_failure_breakdown(summary)))
    assert not violations, "\n".join(
        f"{violation.metric} {violation.actual:.1%} < {violation.required:.1%}: {', '.join(violation.failing)}"
        for violation in violations
    )
