"""Phase 2 auditable archive & prune script for CRM-186 legacy AI Agent retirement.

Default mode is ``--dry-run`` (inspects tables, counts, and checkpoint thread_id
prefix distribution without writing archives or deleting data).

Pass ``--execute`` to:
1. Export DDL (``schema.sql``) and full rows (``<table>.jsonl.gz``) for all 14
   retired tables (excluding ``crm_agent_idempotency_keys`` per ADR 0007 /
   Decision 1A).
2. Export legacy-prefix rows (``customer-profile%``, ``crm_agent%``) from
   ``crm_langgraph_checkpoints``, ``crm_langgraph_checkpoint_blobs``, and
   ``crm_langgraph_checkpoint_writes`` into ``checkpoints_legacy_threads.jsonl.gz``.
3. Write ``manifest.json`` with row counts and SHA256 checksums.
4. Run a strict verification gate (gzip decompression, SHA256 match, and row
   count equality against the database). Aborts before any deletion on mismatch.
5. Batch-delete legacy-prefix checkpoint rows (``DELETE ... LIMIT <batch_size>``
   with sleep throttling) while asserting active prefixes are never matched.
6. Write ``audit-report.json``.

This script NEVER drops tables; table drops belong to a separate Phase 2 Alembic
migration executed only after Phase 1 observation and this archive/prune pass.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
import gzip
import hashlib
import json
from pathlib import Path
import sys
import time
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.engine.url import make_url

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

RETIRED_TABLES: tuple[str, ...] = (
    "crm_agent_sessions",
    "crm_agent_messages",
    "crm_agent_tool_calls",
    "crm_agent_workflow_actions",
    "crm_agent_ui_actions",
    "crm_agent_memory_entries",
    "crm_agent_query_result_sets",
    "crm_agent_async_operations",
    "crm_agent_async_operation_events",
    "crm_agent_turn_executions",
    "crm_agent_checkpoint_migration_journal",
    "crm_customer_intelligence_runs",
    "crm_customer_activity_agent_origins",
    "crm_customer_opportunity_suggestion_jobs",
)

CHECKPOINT_TABLES: tuple[str, ...] = (
    "crm_langgraph_checkpoints",
    "crm_langgraph_checkpoint_blobs",
    "crm_langgraph_checkpoint_writes",
)

LEGACY_THREAD_PREFIXES: tuple[str, ...] = (
    "customer-profile",
    "crm_agent",
)

PROTECTED_ACTIVE_PREFIXES: tuple[str, ...] = (
    "confirmation_delivery",
    "customer_activity_post_commit",
    "customer_initial_enrichment",
)

RETENTION_DAYS = 90
CHUNK_SIZE = 1000


@dataclass(frozen=True)
class ArchivedFileRecord:
    filename: str
    sha256: str
    size_bytes: int
    row_count: int


def _default_archive_dir() -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    return Path(f"/var/backups/crmwolf/crm-186-retirement-{stamp}")


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"__bytes_b64__": base64.b64encode(bytes(value)).decode("ascii")}
    raise TypeError(f"Unsupported type for JSON archive serialization: {type(value)!r}")


def _serialize_row(mapping: Any) -> str:
    return json.dumps(dict(mapping), ensure_ascii=False, default=_json_default)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _verify_gzip_jsonl(path: Path, expected_sha256: str, expected_rows: int) -> None:
    actual_sha256 = _sha256_file(path)
    if actual_sha256 != expected_sha256:
        raise RuntimeError(
            f"SHA256 mismatch for {path.name}: expected {expected_sha256}, got {actual_sha256}"
        )
    row_count = 0
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            json.loads(line)
            row_count += 1
    if row_count != expected_rows:
        raise RuntimeError(
            f"Row count mismatch for {path.name}: expected {expected_rows}, got {row_count}"
        )


def _sanitized_db_identifier(engine: Engine) -> str:
    url = make_url(str(engine.url))
    return f"{url.drivername}://{url.host or 'local'}:{url.port or ''}/{url.database or ''}"


def _list_existing_tables(conn: Connection) -> set[str]:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        rows = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table'")
        ).fetchall()
    else:
        rows = conn.execute(text("SHOW TABLES")).fetchall()
    return {str(row[0]) for row in rows}


def _fetch_create_table_ddl(conn: Connection, table_name: str) -> str:
    dialect = conn.dialect.name
    if dialect == "sqlite":
        row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
            {"name": table_name},
        ).fetchone()
        return f"{row[0]};\n" if row and row[0] else ""
    row = conn.execute(text(f"SHOW CREATE TABLE `{table_name}`")).fetchone()
    return f"{row[1]};\n" if row and len(row) > 1 else ""


def _legacy_thread_where_clause() -> tuple[str, dict[str, str]]:
    clauses: list[str] = []
    params: dict[str, str] = {}
    for idx, prefix in enumerate(LEGACY_THREAD_PREFIXES):
        key = f"prefix_{idx}"
        clauses.append(f"thread_id LIKE :{key}")
        params[key] = f"{prefix}%"
    return "(" + " OR ".join(clauses) + ")", params


def _assert_prefixes_safe() -> None:
    for legacy in LEGACY_THREAD_PREFIXES:
        for active in PROTECTED_ACTIVE_PREFIXES:
            if active.startswith(legacy) or legacy.startswith(active):
                raise RuntimeError(
                    f"Unsafe checkpoint prefix overlap between legacy {legacy!r} and active {active!r}"
                )


def _inspect_checkpoint_prefixes(conn: Connection, table_name: str) -> dict[str, int]:
    where_sql, params = _legacy_thread_where_clause()
    rows = conn.execute(
        text(
            f"SELECT thread_id, COUNT(*) AS cnt FROM `{table_name}` "
            f"WHERE {where_sql} GROUP BY thread_id"
        ),
        params,
    ).fetchall()
    distribution: dict[str, int] = {}
    for thread_id, count in rows:
        tid = str(thread_id or "")
        for protected in PROTECTED_ACTIVE_PREFIXES:
            if tid.startswith(protected):
                raise RuntimeError(
                    f"Refusing to touch protected active thread_id {tid!r} in {table_name}"
                )
        bucket = tid.split(":", 1)[0] if ":" in tid else tid[:32]
        distribution[bucket] = distribution.get(bucket, 0) + int(count)
    return distribution


def _count_table_rows(conn: Connection, table_name: str) -> int:
    return int(conn.execute(text(f"SELECT COUNT(*) FROM `{table_name}`")).scalar_one())


def _count_legacy_checkpoint_rows(conn: Connection, table_name: str) -> int:
    where_sql, params = _legacy_thread_where_clause()
    return int(
        conn.execute(
            text(f"SELECT COUNT(*) FROM `{table_name}` WHERE {where_sql}"),
            params,
        ).scalar_one()
    )


def _export_table_jsonl_gz(
    conn: Connection,
    table_name: str,
    dest_path: Path,
) -> ArchivedFileRecord:
    row_count = 0
    result = conn.execution_options(stream_results=True).execute(
        text(f"SELECT * FROM `{table_name}`")
    )
    with gzip.open(dest_path, "wt", encoding="utf-8") as fh:
        while True:
            batch = result.mappings().fetchmany(CHUNK_SIZE)
            if not batch:
                break
            for row in batch:
                fh.write(_serialize_row(row))
                fh.write("\n")
                row_count += 1
    return ArchivedFileRecord(
        filename=dest_path.name,
        sha256=_sha256_file(dest_path),
        size_bytes=dest_path.stat().st_size,
        row_count=row_count,
    )


def _export_legacy_checkpoints_jsonl_gz(
    conn: Connection,
    existing_checkpoint_tables: list[str],
    dest_path: Path,
) -> tuple[ArchivedFileRecord, dict[str, int]]:
    where_sql, params = _legacy_thread_where_clause()
    per_table_counts: dict[str, int] = {}
    total_rows = 0
    with gzip.open(dest_path, "wt", encoding="utf-8") as fh:
        for table_name in existing_checkpoint_tables:
            table_rows = 0
            result = conn.execution_options(stream_results=True).execute(
                text(f"SELECT * FROM `{table_name}` WHERE {where_sql}"),
                params,
            )
            while True:
                batch = result.mappings().fetchmany(CHUNK_SIZE)
                if not batch:
                    break
                for row in batch:
                    tid = str(row.get("thread_id") or "")
                    for protected in PROTECTED_ACTIVE_PREFIXES:
                        if tid.startswith(protected):
                            raise RuntimeError(
                                f"Aborted export: matched protected thread_id {tid!r} in {table_name}"
                            )
                    payload = {"table": table_name, "row": dict(row)}
                    fh.write(json.dumps(payload, ensure_ascii=False, default=_json_default))
                    fh.write("\n")
                    table_rows += 1
                    total_rows += 1
            per_table_counts[table_name] = table_rows
    record = ArchivedFileRecord(
        filename=dest_path.name,
        sha256=_sha256_file(dest_path),
        size_bytes=dest_path.stat().st_size,
        row_count=total_rows,
    )
    return record, per_table_counts


def _prune_legacy_checkpoints(
    engine: Engine,
    existing_checkpoint_tables: list[str],
    batch_size: int,
    sleep_seconds: float,
) -> dict[str, int]:
    where_sql, params = _legacy_thread_where_clause()
    deleted_counts: dict[str, int] = {}
    for table_name in existing_checkpoint_tables:
        total_deleted = 0
        while True:
            with engine.begin() as conn:
                if conn.dialect.name == "sqlite":
                    res = conn.execute(
                        text(
                            f"DELETE FROM `{table_name}` WHERE rowid IN ("
                            f"SELECT rowid FROM `{table_name}` WHERE {where_sql} LIMIT :batch_size)"
                        ),
                        {**params, "batch_size": batch_size},
                    )
                else:
                    res = conn.execute(
                        text(
                            f"DELETE FROM `{table_name}` WHERE {where_sql} LIMIT :batch_size"
                        ),
                        {**params, "batch_size": batch_size},
                    )
                deleted = int(res.rowcount or 0)
            total_deleted += deleted
            if deleted < batch_size:
                break
            if sleep_seconds > 0:
                time.sleep(sleep_seconds)
        deleted_counts[table_name] = total_deleted
    return deleted_counts


def run(
    engine: Engine,
    *,
    archive_dir: Path,
    batch_size: int,
    sleep_seconds: float,
    execute: bool,
) -> dict[str, Any]:
    _assert_prefixes_safe()
    started_at = datetime.now(timezone.utc).isoformat()
    db_id = _sanitized_db_identifier(engine)

    with engine.connect() as conn:
        existing_tables = _list_existing_tables(conn)
        present_retired = [t for t in RETIRED_TABLES if t in existing_tables]
        missing_retired = [t for t in RETIRED_TABLES if t not in existing_tables]
        present_checkpoints = [t for t in CHECKPOINT_TABLES if t in existing_tables]

        retired_counts = {t: _count_table_rows(conn, t) for t in present_retired}
        checkpoint_legacy_counts = {
            t: _count_legacy_checkpoint_rows(conn, t) for t in present_checkpoints
        }
        checkpoint_prefix_distribution = {
            t: _inspect_checkpoint_prefixes(conn, t) for t in present_checkpoints
        }

    summary: dict[str, Any] = {
        "mode": "execute" if execute else "dry-run",
        "started_at": started_at,
        "database": db_id,
        "archive_dir": str(archive_dir),
        "retention_days": RETENTION_DAYS,
        "batch_size": batch_size,
        "legacy_thread_prefixes": list(LEGACY_THREAD_PREFIXES),
        "protected_active_prefixes": list(PROTECTED_ACTIVE_PREFIXES),
        "retired_tables_present": retired_counts,
        "retired_tables_missing": missing_retired,
        "checkpoint_legacy_rows_before": checkpoint_legacy_counts,
        "checkpoint_legacy_prefix_distribution": checkpoint_prefix_distribution,
    }

    if not execute:
        return summary

    archive_dir.mkdir(parents=True, exist_ok=True)
    file_records: list[ArchivedFileRecord] = []

    with engine.connect() as conn:
        ddl_parts: list[str] = []
        for table_name in present_retired:
            ddl = _fetch_create_table_ddl(conn, table_name)
            if ddl:
                ddl_parts.append(f"-- Table: {table_name}\n{ddl}\n")
        schema_path = archive_dir / "schema.sql"
        schema_path.write_text("\n".join(ddl_parts), encoding="utf-8")
        schema_sha256 = _sha256_file(schema_path)

        for table_name in present_retired:
            rec = _export_table_jsonl_gz(
                conn, table_name, archive_dir / f"{table_name}.jsonl.gz"
            )
            file_records.append(rec)

        cp_path = archive_dir / "checkpoints_legacy_threads.jsonl.gz"
        cp_record, cp_exported_per_table = _export_legacy_checkpoints_jsonl_gz(
            conn, present_checkpoints, cp_path
        )
        file_records.append(cp_record)

    manifest: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "database": db_id,
        "retention_days": RETENTION_DAYS,
        "schema_sql": {
            "filename": "schema.sql",
            "sha256": schema_sha256,
            "size_bytes": (archive_dir / "schema.sql").stat().st_size,
        },
        "retired_tables": {
            t: retired_counts[t] for t in present_retired
        },
        "checkpoint_legacy_rows": cp_exported_per_table,
        "checkpoint_legacy_prefix_distribution": checkpoint_prefix_distribution,
        "files": [
            {
                "filename": rec.filename,
                "sha256": rec.sha256,
                "size_bytes": rec.size_bytes,
                "row_count": rec.row_count,
            }
            for rec in file_records
        ],
    }
    manifest_path = archive_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # Verification gate: verify every archive file against DB counts + SHA256 before any DELETE
    with engine.connect() as conn:
        for table_name in present_retired:
            current_db_count = _count_table_rows(conn, table_name)
            rec = next(r for r in file_records if r.filename == f"{table_name}.jsonl.gz")
            if rec.row_count != current_db_count:
                raise RuntimeError(
                    f"Verification gate failed for {table_name}: archived {rec.row_count} "
                    f"!= current DB {current_db_count}"
                )
            _verify_gzip_jsonl(archive_dir / rec.filename, rec.sha256, current_db_count)

        expected_cp_total = sum(
            _count_legacy_checkpoint_rows(conn, t) for t in present_checkpoints
        )
        if cp_record.row_count != expected_cp_total:
            raise RuntimeError(
                f"Verification gate failed for checkpoints_legacy_threads.jsonl.gz: "
                f"archived {cp_record.row_count} != current DB {expected_cp_total}"
            )
        _verify_gzip_jsonl(archive_dir / cp_record.filename, cp_record.sha256, expected_cp_total)

    deleted_counts = _prune_legacy_checkpoints(
        engine,
        present_checkpoints,
        batch_size=batch_size,
        sleep_seconds=sleep_seconds,
    )

    with engine.connect() as conn:
        checkpoint_legacy_after = {
            t: _count_legacy_checkpoint_rows(conn, t) for t in present_checkpoints
        }

    audit_report = {
        **summary,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "manifest_path": str(manifest_path),
        "manifest_sha256": _sha256_file(manifest_path),
        "checkpoint_legacy_rows_deleted": deleted_counts,
        "checkpoint_legacy_rows_after": checkpoint_legacy_after,
    }
    audit_path = archive_dir / "audit-report.json"
    audit_path.write_text(
        json.dumps(audit_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return audit_report


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="CRM-186 Phase 2 auditable archive and legacy checkpoint prune script."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Inspect retired tables and checkpoint prefix distribution without writing or deleting (default).",
    )
    mode_group.add_argument(
        "--execute",
        action="store_true",
        default=False,
        help="Archive retired tables + legacy checkpoints, verify SHA256/counts, then batch-prune legacy checkpoints.",
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=_default_archive_dir(),
        help="Destination directory for archive files (default: /var/backups/crmwolf/crm-186-retirement-YYYYMMDD).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=1000,
        help="Batch size for DELETE ... LIMIT on checkpoint tables (default: 1000).",
    )
    parser.add_argument(
        "--sleep-seconds",
        type=float,
        default=0.05,
        help="Sleep seconds between checkpoint delete batches (default: 0.05).",
    )
    parser.add_argument(
        "--database-url",
        type=str,
        default=None,
        help="Optional SQLAlchemy database URL override (defaults to app.core.database.engine).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.batch_size <= 0:
        raise SystemExit("--batch-size must be a positive integer")
    if args.sleep_seconds < 0:
        raise SystemExit("--sleep-seconds must be >= 0")

    if args.database_url:
        engine = create_engine(args.database_url)
    else:
        from app.core.database import engine as app_engine

        engine = app_engine

    report = run(
        engine,
        archive_dir=args.archive_dir,
        batch_size=args.batch_size,
        sleep_seconds=args.sleep_seconds,
        execute=bool(args.execute),
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
