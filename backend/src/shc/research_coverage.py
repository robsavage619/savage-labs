"""Audit denominators for the Lab: which logged sessions count, and why the rest don't.

One shared eligible-session rule set (milestone 0). `session_quality` stays as-is for
its existing consumers; `completion_verified_pct` is the stricter series for new
comparisons only. A day with no recorded session is unknown, never a failed session.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

LOCAL_TZ = "America/Los_Angeles"

# Evaluation order: a day failing several rules is counted once, under the first.
REASONS = (
    "no_session",
    "orphan_plan",
    "wrong_day",
    "non_hevy_copy",
    "empty_session",
    "completion_out_of_range",
    "plan_edited_after_start",
    "duplicate_link",
    "exercise_unverified",
    "exercise_mismatch",
)

_SQL = f"""
SELECT a.date, a.plan_date, a.workout_id, a.completion_pct,
       w.source, (w.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE, w.started_at,
       p.date, p.created_at, p.plan_json,
       count(*) OVER (PARTITION BY a.workout_id)
FROM plan_adherence a
LEFT JOIN workouts w ON w.id = a.workout_id
LEFT JOIN workout_plans p ON p.date = a.plan_date
ORDER BY a.date
"""


def _aliases(conn: duckdb.DuckDBPyConnection) -> dict[str, str]:
    try:
        rows = conn.execute("SELECT canonical_name, logged_name FROM exercise_alias").fetchall()
    except duckdb.CatalogException:
        return {}
    return {str(lg).lower(): str(cn).lower() for cn, lg in rows}


def _planned_names(plan_json: str | None, alias: dict[str, str]) -> set[str] | None:
    """Canonical planned exercise names, or None when the plan can't be read."""
    try:
        plan = json.loads(plan_json or "")
        names = {
            str(ex.get("name", "")).lower()
            for block in plan.get("blocks", [])
            for ex in block.get("exercises", [])
        }
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None
    names.discard("")
    return {alias.get(n, n) for n in names} or None


def _performed(conn: duckdb.DuckDBPyConnection, alias: dict[str, str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for wid, name in conn.execute(
        "SELECT DISTINCT workout_id, lower(exercise) FROM workout_sets "
        "WHERE NOT is_warmup AND reps > 0"
    ).fetchall():
        out.setdefault(wid, set()).add(alias.get(str(name), str(name)))
    return out


def audit_sessions(conn: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Classify every plan_adherence row as eligible or excluded under one rule set.

    Returns {"raw", "eligible": {date: completion_pct}, "excluded_by_reason", "rows"}.
    """
    alias = _aliases(conn)
    performed = _performed(conn, alias)
    eligible: dict[date, float] = {}
    excluded: Counter[str] = Counter()
    rows = conn.execute(_SQL).fetchall()
    for d, pdate, wid, pct, src, local_d, started, p_d, p_created, p_json, uses in rows:
        planned = _planned_names(p_json, alias) if p_d is not None else None
        done = performed.get(wid, set()) if wid else set()
        checks: tuple[tuple[str, bool], ...] = (
            ("no_session", wid is None or src is None),
            ("orphan_plan", p_d is None),
            ("wrong_day", pdate != d or local_d != d),
            ("non_hevy_copy", src != "hevy"),
            ("empty_session", not done),
            ("completion_out_of_range", pct is None or not 0 <= pct <= 100),
            ("plan_edited_after_start", _after(p_created, started)),
            ("duplicate_link", uses > 1),
            ("exercise_unverified", planned is None),
            ("exercise_mismatch", planned is not None and not (planned & done)),
        )
        failed = next((r for r, bad in checks if bad), None)
        if failed:
            excluded[failed] += 1
        else:
            eligible[d] = float(pct)
    return {
        "raw": len(rows),
        "eligible": eligible,
        "excluded_by_reason": {r: excluded.get(r, 0) for r in REASONS},
    }


def _after(created: datetime | None, started: datetime | None) -> bool:
    return created is None or started is None or created >= started


def completion_verified_series(conn: duckdb.DuckDBPyConnection) -> dict[date, float]:
    """`completion_verified_pct`: plan completion on verified-eligible session days only."""
    return audit_sessions(conn)["eligible"]


def _source(
    conn: duckdb.DuckDBPyConnection, key: str, col: str, table: str, unit: str, lo: date, hi: date
) -> dict[str, Any]:
    row = conn.execute(
        f"SELECT min({col}), max({col}) FILTER (WHERE {col} <= ?), "
        f"count(DISTINCT {col}) FILTER (WHERE {col} BETWEEN ? AND ?) FROM {table}",
        [hi, lo, hi],
    ).fetchone()
    first, last, valid = row if row else (None, None, 0)
    return {
        "key": key,
        "first_date": str(first) if first else None,
        "last_date": str(last) if last else None,
        "valid_dates": valid,
        "unit": unit,
        "definition_version": 1,
    }


def coverage(conn: duckdb.DuckDBPyConnection, days: int, today: date | None = None) -> dict:
    """Coverage envelope for the last `days` complete local dates ending today."""
    today = today or datetime.now().astimezone().date()
    lo = today - timedelta(days=days - 1)
    audit = audit_sessions(conn)
    in_window = {d: v for d, v in audit["eligible"].items() if lo <= d <= today}
    sources = [
        _source(conn, "recovery", "date", "recovery", "dates", lo, today),
        _source(conn, "sleep", "night_date", "sleep", "night_dates", lo, today),
        _source(conn, "plan_adherence", "date", "plan_adherence", "dates", lo, today),
        _source(conn, "cardio_sessions", "date", "cardio_sessions", "dates", lo, today),
    ]
    eligible = len(audit["eligible"])
    reasons = [] if eligible else ["no eligible sessions: completion_verified_pct unavailable"]
    return {
        "as_of": str(today),
        "generated_at": datetime.now().astimezone().isoformat(),
        "status": "descriptive" if eligible else "insufficient",
        "reasons": reasons,
        "sources": sources,
        "counts": {
            "raw": audit["raw"],
            "eligible": eligible,
            "excluded_by_reason": audit["excluded_by_reason"],
            "missing": {s["key"]: days - s["valid_dates"] for s in sources},
            "independent_units": len(in_window),
        },
        "data": {
            "window_days": days,
            "window_start": str(lo),
            "reconciliation": {
                "adherence_rows": audit["raw"],
                "eligible": eligible,
                "excluded": audit["raw"] - eligible,
            },
            "completion_verified_in_window": len(in_window),
        },
    }
