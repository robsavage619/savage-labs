"""Healthspan Observatory: the existing marker review plus provenance, source-aware trends,
capability goals and honest capability categories.

`health_markers.evaluate` stays authoritative for value, target and status. This module only
adds context around it. It never invents a clinical cutoff, diagnoses, translates a marker
into life expectancy, or scores the whole person: sparse domains stay sparse, and a user's
aspiration lives apart from the clinician target and cannot change a marker's status.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc import health_markers, periods

DEFINITION_VERSION = 1
MAX_LABEL = 120
MAX_HORIZON_YEARS = 60
MIN_TREND_READINGS = health_markers.MIN_READINGS

# Registry markers that package 5 can compare across two windows.
PERIOD_LINKS = {"hrv": "hrv_ms", "sleep_duration": "sleep_hours"}

# Categories show only registered, measured evidence. Nothing is proxied: cognition is not
# read from HRV, hypertrophy from strength, or a standardized HR test from general cardio.
CATEGORIES: dict[str, tuple[str, ...]] = {
    "functional": (),
    "athletic": ("vo2max",),
    "cognitive": (),
    "strength": ("grip",),
}
HR_TEST_PROTOCOL = (
    "Weekly fixed-load heart-rate test: same machine and load, bpm at 5:15, 5:30, 5:45 and 6:00."
)

_METHOD = {
    "labs": "lab draw, averaged per collection date",
    "recovery": "WHOOP recovery, averaged per day",
    "sleep": "main sleep, one value per night",
    "measurements": "device or manual measurement, one value per day",
    "custom": "approved custom measurement, one value per day",
}
_SOURCE_SQL = {
    "recovery": "SELECT date, string_agg(DISTINCT source, '+' ORDER BY source), NULL "
    "FROM recovery WHERE {col} IS NOT NULL GROUP BY date",
    "sleep": "SELECT night_date, string_agg(DISTINCT source, '+' ORDER BY source), NULL "
    "FROM sleep WHERE {col} IS NOT NULL AND NOT COALESCE(is_nap, FALSE) GROUP BY night_date",
}


def _d(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


# Spellings of one unit, not different units. Keys and values are lowercase with no
# spaces. HealthKit reports step counts as the dimensionless "count"; an enzyme's
# international unit is numerically the same as its "unit" (1 IU = 1 U). Anything
# not listed here (mg/dL against U/L, say) stays a real conflict.
_UNIT_ALIASES = {
    "count": "steps",
    "unit/l": "u/l",
    "units/l": "u/l",
    "iu/l": "u/l",
}


def canonical_unit(unit: str) -> str:
    """Lowercase, space-free unit with known spelling variants folded together."""
    u = "".join(unit.lower().split())
    return _UNIT_ALIASES.get(u, u)


def _labels(
    conn: duckdb.DuckDBPyConnection, table: str, metric: str
) -> tuple[dict[date, str], dict[date, set[str]]]:
    """Source label and set of reported units per date, for the marker's own readings."""
    if table == "labs":
        names = [n.lower() for n in metric.split("|")]
        rows = conn.execute(
            "SELECT collected_at::DATE, 'lab', list(DISTINCT lower(unit)) FROM labs "
            f"WHERE lower(name) IN ({', '.join('?' * len(names))}) AND value IS NOT NULL "
            "GROUP BY 1",
            names,
        ).fetchall()
    elif table == "measurements":
        rows = conn.execute(
            "SELECT ts::DATE, string_agg(DISTINCT source, '+' ORDER BY source), "
            "list(DISTINCT lower(unit)) FROM measurements "
            "WHERE metric = ? AND value_num IS NOT NULL GROUP BY 1",
            [metric],
        ).fetchall()
    elif table in _SOURCE_SQL:
        col = metric if table == "recovery" else "sleep_consistency_pct"
        if table == "sleep" and metric == "duration_h":
            col = "ts_in"
        rows = conn.execute(_SOURCE_SQL[table].format(col=col)).fetchall()
    else:
        rows = []
    src = {_d(d): str(s) for d, s, _ in rows}
    units = {_d(d): {u for u in (us or []) if u} for d, _, us in rows}
    return src, units


def segments(readings: list[tuple[date, float, str]]) -> list[dict[str, Any]]:
    """Runs of consecutive readings that share a source; a switch starts a new run."""
    out: list[dict[str, Any]] = []
    for d, v, s in readings:
        if out and out[-1]["source"] == s:
            out[-1]["readings"].append((d, v))
        else:
            out.append({"source": s, "readings": [(d, v)]})
    return out


def source_trend(readings: list[tuple[date, float, str]], today: date) -> dict[str, Any]:
    """Trend of the newest single-source run (existing `_trend`), plus every run listed.

    A source switch breaks the line: runs are never joined or fitted across the switch.
    """
    runs = segments(readings)
    listing = [
        {
            "source": r["source"],
            "first_date": str(r["readings"][0][0]),
            "last_date": str(r["readings"][-1][0]),
            "n": len(r["readings"]),
        }
        for r in runs
    ]
    base: dict[str, Any] = {"segments": listing, "source_switches": max(0, len(runs) - 1)}
    if not runs:
        return base | {"trend": None}
    t = health_markers._trend(runs[-1]["readings"], today)
    keep = ("n", "slope_per_30d", "range_per_30d", "noise_sd", "noise_rho", "note")
    return base | {"trend": {k: v for k, v in t.items() if k in keep}}


def next_retest(last: date | None, retest_days: int, today: date) -> dict[str, Any]:
    if last is None:
        return {"due_on": None, "overdue_days": None, "note": "no observation yet"}
    due = last + timedelta(days=retest_days)
    return {
        "due_on": str(due),
        "overdue_days": max(0, (today - due).days),
        "note": "overdue" if today > due else "on schedule",
    }


def enrich(
    conn: duckdb.DuckDBPyConnection, rec: dict[str, Any], reg: dict[str, Any], today: date
) -> dict[str, Any]:
    """One evaluated marker plus provenance. `rec` fields are never changed."""
    table, metric = reg["source_table"], reg["source_metric"]
    series = health_markers._series(conn, table, metric, today)
    src, units = _labels(conn, table, metric)
    canon = canonical_unit(reg["unit"])
    clean = [
        (d, v) for d, v in series if {canonical_unit(u) for u in units.get(d, set())} <= {canon}
    ]
    clean_dates = {d for d, _ in clean}
    conflicts = sorted(str(d) for d, _ in series if d not in clean_dates)
    readings = [(d, v, src.get(d) or table) for d, v in clean]
    out = source_trend(readings, today)
    last = series[-1][0] if series else None
    link = PERIOD_LINKS.get(rec["marker"])
    return {
        "method": f"{_METHOD.get(table, table)}; unit {reg['unit']}",
        "collection_dates": len(series),
        "first_date": str(series[0][0]) if series else None,
        "last_date": str(last) if last else None,
        "source_trend": out,
        "unit_conflict_dates": conflicts,
        "next_retest": next_retest(last, rec["retest_days"], today),
        "target_provenance": rec["target"]["source"],
        "periods_link": {"metric": link} if link else None,
    }


def validate_goal(
    conn: duckdb.DuckDBPyConnection,
    label: str,
    horizon_year: int,
    marker: str | None,
    desired_value: float | None,
    unit: str | None,
    today: date,
) -> None:
    """Raise ValueError for an invalid goal (the route maps it to 422)."""
    if not 1 <= len(label.strip()) <= MAX_LABEL:
        raise ValueError(f"label must be 1-{MAX_LABEL} characters")
    if not today.year < horizon_year <= today.year + MAX_HORIZON_YEARS:
        raise ValueError("horizon_year must be a future year")
    if marker is None:
        if desired_value is not None or unit is not None:
            raise ValueError("an unmapped aspiration takes text and a year only")
        return
    row = conn.execute("SELECT unit FROM health_markers WHERE marker = ?", [marker]).fetchone()
    if row is None:
        raise ValueError("unknown marker")
    if desired_value is not None and (unit or "").lower() != str(row[0]).lower():
        raise ValueError(f"unit must be {row[0]}")
    if desired_value is None and unit is not None:
        raise ValueError("unit needs a desired_value")


def add_goal(
    conn: duckdb.DuckDBPyConnection,
    label: str,
    horizon_year: int,
    marker: str | None,
    desired_value: float | None,
    unit: str | None,
    today: date,
) -> dict[str, Any]:
    """Validate and insert one goal. No target is ever generated."""
    validate_goal(conn, label, horizon_year, marker, desired_value, unit, today)
    gid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO capability_goals (id, label, horizon_year, marker, desired_value, unit) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [gid, label.strip(), horizon_year, marker, desired_value, unit],
    )
    return {"id": gid, "label": label.strip(), "horizon_year": horizon_year, "marker": marker}


def archive_goal(conn: duckdb.DuckDBPyConnection, goal_id: str) -> str:
    """Archive a goal. Raises LookupError for an unknown id; archiving twice is a no-op."""
    row = conn.execute(
        "SELECT archived_at FROM capability_goals WHERE id = ?", [goal_id]
    ).fetchone()
    if row is None:
        raise LookupError(goal_id)
    if row[0] is None:
        conn.execute("UPDATE capability_goals SET archived_at = now() WHERE id = ?", [goal_id])
    return goal_id


def list_goals(
    conn: duckdb.DuckDBPyConnection, by_marker: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Active goals with the marker's current value for reference. Never alters a status."""
    try:
        rows = conn.execute(
            "SELECT id, label, horizon_year, marker, desired_value, unit, created_at "
            "FROM capability_goals WHERE archived_at IS NULL ORDER BY horizon_year, created_at"
        ).fetchall()
    except duckdb.CatalogException:
        return []
    out = []
    for gid, label, year, marker, want, unit, created in rows:
        cur = by_marker.get(marker) if marker else None
        out.append(
            {
                "id": gid,
                "label": label,
                "horizon_year": year,
                "marker": marker,
                "desired_value": want,
                "unit": unit,
                "created_at": created.isoformat() if created else None,
                "current_value": cur["value"] if cur else None,
                "current_date": cur["date"] if cur else None,
                "kind": "personal aspiration; not a clinical target",
            }
        )
    return out


def _hr_test(conn: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    try:
        n, last = conn.execute("SELECT count(*), max(date) FROM hr_test").fetchone() or (0, None)
    except duckdb.CatalogException:
        n, last = 0, None
    return {
        "key": "hr_test",
        "label": "Fixed-load heart-rate test",
        "protocol": HR_TEST_PROTOCOL,
        "tests": n,
        "last_date": str(last) if last else None,
        "measured": n > 0,
    }


def categories(
    conn: duckdb.DuckDBPyConnection, by_marker: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Capability categories: linked, valid observations, or an explicit 'not measured'."""
    out: dict[str, dict[str, Any]] = {}
    for cat, keys in CATEGORIES.items():
        items: list[dict[str, Any]] = [
            {
                "key": k,
                "label": by_marker[k]["label"],
                "value": by_marker[k]["value"],
                "unit": by_marker[k]["unit"],
                "date": by_marker[k]["date"],
                "status": by_marker[k]["status"],
            }
            for k in keys
            if k in by_marker and by_marker[k]["value"] is not None
        ]
        tests: list[dict[str, Any]] = [_hr_test(conn)] if cat == "athletic" else []
        measured = bool(items) or any(t["measured"] for t in tests)
        out[cat] = {
            "measured": measured,
            "markers": items,
            "tests": tests,
            "note": None if measured else "not measured",
        }
    return out


def build(conn: duckdb.DuckDBPyConnection, today: date | None = None) -> dict[str, Any]:
    """Common-envelope review. Read-only; `evaluate` output is embedded unchanged."""
    today = today or periods.pacific_today()
    evaluated = health_markers.evaluate(conn, today)
    regs: dict[str, dict[str, Any]] = {
        r[0]: {"source_table": r[1], "source_metric": r[2], "unit": r[3]}
        for r in conn.execute(
            "SELECT marker, source_table, source_metric, unit FROM health_markers"
        ).fetchall()
    }
    markers = [{**rec, **enrich(conn, rec, regs[rec["marker"]], today)} for rec in evaluated]
    by_marker = {m["marker"]: m for m in markers}
    seen = [m for m in markers if m["value"] is not None]
    stale = [m["marker"] for m in markers if m["status"] == "stale"]
    no_target = sum(1 for m in markers if m["target"]["source"] == "no target set")
    reasons = []
    if not seen:
        reasons.append("no marker has an observation")
    if stale:
        reasons.append(f"{len(stale)} marker(s) are stale: retest before reading a trend")
    if any(m["unit_conflict_dates"] for m in markers):
        reasons.append("some readings were left out of trends because their unit differs")
    first = min((m["first_date"] for m in seen), default=None)
    last = max((m["last_date"] for m in seen), default=None)
    return {
        "as_of": str(today),
        "generated_at": datetime.now(periods.PT).isoformat(),
        "status": "insufficient"
        if not seen
        else "stale"
        if len(stale) == len(seen)
        else "descriptive",
        "reasons": reasons,
        "sources": [
            {
                "key": "health_markers",
                "first_date": first,
                "last_date": last,
                "valid_dates": sum(m["collection_dates"] for m in markers),
                "unit": "dates",
                "definition_version": DEFINITION_VERSION,
            }
        ],
        "counts": {
            "raw": len(markers),
            "eligible": len(seen),
            "excluded_by_reason": {
                "no_data": len(markers) - len(seen),
                "unit_conflict": sum(1 for m in markers if m["unit_conflict_dates"]),
            },
            "missing": {"no_target": no_target, "stale": len(stale)},
            "independent_units": sum(m["collection_dates"] for m in markers),
        },
        "data": {
            "markers": markers,
            "categories": categories(conn, by_marker),
            "goals": list_goals(conn, by_marker),
            "note": "Reference ranges are published, not clinical targets for you. "
            "No marker is combined into a score or translated into life expectancy.",
        },
    }
