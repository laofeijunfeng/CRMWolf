#!/usr/bin/env python3
"""Generate post-migration report for CRM-227 / CRM-233 role & approval migration.

Usage:
    python scripts/role_migration_report.py
    python scripts/role_migration_report.py --format json
    python scripts/role_migration_report.py --format markdown --out /tmp/role-migration-report.md
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import engine
from app.services.role_migration_report import (
    build_role_migration_report,
    format_role_migration_report_json,
    format_role_migration_report_markdown,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Inspect post-migration roles (Q2 invoice visibility) and approval nodes (CRM-233)."
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="Output format (default: markdown).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output file path. Prints to stdout when omitted.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    with engine.connect() as connection:
        report = build_role_migration_report(connection)

    rendered = (
        format_role_migration_report_json(report)
        if args.format == "json"
        else format_role_migration_report_markdown(report)
    )
    if args.out is not None:
        args.out.write_text(rendered, encoding="utf-8")
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
