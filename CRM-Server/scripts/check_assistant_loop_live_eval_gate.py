#!/usr/bin/env python3
"""Release gate CLI for live sales-assistant loop evaluation reports (CRM-307).

Usage:
    python -m scripts.check_assistant_loop_live_eval_gate --report /path/to/report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.services.assistant.loop_eval.gate import check_live_eval_gate

_DEFAULT_THRESHOLDS = (
    Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "assistant_loop_golden_thresholds.json"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a live assistant loop eval report against confirmed gates.")
    parser.add_argument("--report", required=True, type=Path, help="Path to the live eval JSON report.")
    parser.add_argument(
        "--thresholds",
        type=Path,
        default=_DEFAULT_THRESHOLDS,
        help="Path to the confirmed thresholds JSON file.",
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=None,
        help="Optional earlier live eval report JSON to compute per-metric deltas against.",
    )
    args = parser.parse_args(argv)

    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        thresholds = json.loads(args.thresholds.read_text(encoding="utf-8"))
        baseline = json.loads(args.baseline.read_text(encoding="utf-8")) if args.baseline else None
    except (OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"ok": False, "errors": [f"read_error:{exc}"]}, ensure_ascii=False, indent=2))
        return 1

    result = check_live_eval_gate(report, thresholds, baseline_report=baseline)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
