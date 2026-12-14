#!/usr/bin/env python
"""Drop execution_features rows the alias fix no longer produces, then rebuild.

Before 0c8b8c7, a lift logged under its alias was stored as `omitted` (planned name)
plus `unplanned` (alias name). `process` only upserts, so those rows linger and inflate
`execution_history.unplanned_movements`. This deletes rows that a fresh computation no
longer yields, keeps explicit `deliberately_skipped` marks, then runs `process`.

Dry run by default. The table is derived from Hevy rows and plan revisions, so a
mistake is recoverable by re-running `process`. DuckDB allows one writer: stop the API
job on the host before `--apply`, restart it after.

    backend/.venv/bin/python backend/scripts/rebuild_execution_features.py \
        --start 2026-01-01 --end 2026-12-15 [--apply]
"""

from __future__ import annotations

import argparse
from datetime import date

import duckdb

from shc.db.schema import init_db
from shc.training.execution import match_plans
from shc.training.execution_features import PROCESSING_VERSION, _rows_for_date, process


def stale_rows(
    conn: duckdb.DuckDBPyConnection, start: date, end: date
) -> list[tuple[date, int, str, str]]:
    """(plan_date, revision, movement, state) rows a fresh computation would not write."""
    out: list[tuple[date, int, str, str]] = []
    for d, m in match_plans(conn, start, end).items():
        rev, _, rows = _rows_for_date(conn, d, m)
        if not rows:
            continue
        fresh = {r["movement"] for r in rows}
        have = conn.execute(
            "SELECT movement, state FROM execution_features WHERE plan_date = ? "
            "AND revision = ? AND processing_version = ? AND state <> 'deliberately_skipped'",
            [d, rev, PROCESSING_VERSION],
        ).fetchall()
        out += [(d, rev, mv, st) for mv, st in have if mv not in fresh]
    return out


def rebuild(conn: duckdb.DuckDBPyConnection, start: date, end: date, apply: bool) -> dict[str, int]:
    """Report stale rows; with ``apply`` delete them and re-run ``process``."""
    stale = stale_rows(conn, start, end)
    if apply:
        for d, rev, mv, _ in stale:
            conn.execute(
                "DELETE FROM execution_features WHERE plan_date = ? AND revision = ? "
                "AND movement = ? AND processing_version = ?",
                [d, rev, mv, PROCESSING_VERSION],
            )
        process(conn, start, end)
    return {"stale": len(stale), "applied": int(apply)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", type=date.fromisoformat, required=True)
    ap.add_argument("--end", type=date.fromisoformat, required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    from shc.db.schema import get_write_conn

    init_db()
    conn = get_write_conn()
    for d, rev, mv, st in stale_rows(conn, a.start, a.end):
        print(f"stale {d} r{rev} {st:<10} {mv}")
    print(rebuild(conn, a.start, a.end, a.apply))


if __name__ == "__main__":
    main()
