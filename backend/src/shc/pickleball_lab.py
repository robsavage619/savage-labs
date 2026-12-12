"""Pickleball lab: recorded court exposure, next-day outcomes and the gated competition view.

Descriptive only. Court minutes come from ``cardio_sessions`` (one sum per local date);
outcomes are read on the D+1 calendar date and never substituted from a later reading.
Competition and video features stay blocked until their data contract is met. Read-only.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import research_coverage, shadow

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
MAX_SESSION_MIN = 480
BINS = ("0", "1-59", "60+")
MIN_DAYS_PER_BIN = 20
MIN_WEEKS = 8
MIN_EVENT_DATES = 20
MIN_COMPLETE_CONTEXT = 0.8
OUTCOMES = {"hrv_ms": "hrv", "rhr_bpm": "rhr"}
FORECAST_TARGET = "lnhrv_dev_pct"
FORECAST_WINDOW = 90
# Pre-event context the match table would need; none is inferred from names or later ratings.
CONTEXT_FIELDS = {
    "opponent_pre_rating": ("opponent1_pre_rating", "opponent2_pre_rating"),
    "partner_pre_rating": ("partner_pre_rating",),
    "rating_source_timestamp": ("rating_as_of", "rating_source_ts"),
    "match_order": ("match_order", "match_number"),
    "start_time": ("started_at", "start_time"),
    "end_time": ("ended_at", "end_time"),
}


def _bin(minutes: float) -> str:
    return BINS[0] if minutes <= 0 else BINS[1] if minutes < 60 else BINS[2]


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _med(xs: list[float]) -> float | None:
    return round(median(xs), 2) if xs else None


def _sessions(
    conn: duckdb.DuckDBPyConnection, lo: date, hi: date
) -> tuple[dict[date, float], dict]:
    """Per-date summed minutes and a session ledger; invalid durations are excluded."""
    rows = conn.execute(
        "SELECT date, duration_min FROM cardio_sessions "
        "WHERE lower(modality) LIKE '%pickle%' AND date BETWEEN ? AND ?",
        [lo, hi],
    ).fetchall()
    minutes: dict[date, float] = defaultdict(float)
    sessions: dict[date, int] = defaultdict(int)
    excluded: dict[str, int] = defaultdict(int)
    for d, m in rows:
        if m is None:
            excluded["duration_missing"] += 1
        elif m <= 0:
            excluded["duration_not_positive"] += 1
        elif m > MAX_SESSION_MIN:
            excluded["duration_over_limit"] += 1
        else:
            minutes[d] += float(m)
            sessions[d] += 1
    return dict(minutes), {
        "raw": len(rows),
        "sessions": sum(sessions.values()),
        "excluded_by_reason": dict(excluded),
    }


def _outcomes(conn: duckdb.DuckDBPyConnection, lo: date, hi: date) -> dict[str, dict[date, float]]:
    out: dict[str, dict[date, float]] = {}
    for key, col in OUTCOMES.items():
        rows = conn.execute(
            f"SELECT date, avg({col}) FROM recovery WHERE {col} > 0 "
            "AND date BETWEEN ? AND ? GROUP BY date",
            [lo, hi],
        ).fetchall()
        out[key] = {d: float(v) for d, v in rows}
    return out


def _lift_days(conn: duckdb.DuckDBPyConnection, lo: date, hi: date) -> set[date]:
    try:
        rows = conn.execute(
            "SELECT DISTINCT day_d FROM workout_sets_dedup "
            "WHERE NOT COALESCE(is_warmup, FALSE) AND day_d BETWEEN ? AND ?",
            [lo, hi],
        ).fetchall()
    except duckdb.Error as exc:
        log.warning("lift days unavailable: %s", exc)
        return set()
    return {r[0] for r in rows}


def _any_cardio_days(conn: duckdb.DuckDBPyConnection, lo: date, hi: date) -> set[date]:
    rows = conn.execute(
        "SELECT DISTINCT date FROM cardio_sessions WHERE date BETWEEN ? AND ?", [lo, hi]
    ).fetchall()
    return {r[0] for r in rows}


def _group(days: list[date], out: dict[str, dict[date, float]], lifts: set[date]) -> dict[str, Any]:
    wk: dict[str, int] = defaultdict(int)
    for d in days:
        wk[d.strftime("%a")] += 1
    res: dict[str, Any] = {
        "days": len(days),
        "weekday_mix": dict(wk),
        "prior_day_lifted": sum(1 for d in days if d - timedelta(days=1) in lifts),
    }
    for key, series in out.items():
        vals = [series[d + timedelta(days=1)] for d in days if d + timedelta(days=1) in series]
        res[key] = {
            "n": len(vals),
            "median": _med(vals),
            "missing": len(days) - len(vals),
            "missing_rate": round((len(days) - len(vals)) / len(days), 3) if days else None,
        }
    return res


def _dose(days: list[date], mins: dict[date, float], out: dict[str, dict[date, float]]) -> dict:
    """Median next-day outcome per predeclared bin; suppressed until every bin qualifies."""
    have: dict[str, dict[str, int]] = {}
    keyed: dict[str, list[date]] = {b: [] for b in BINS}
    for d in days:
        if (d + timedelta(days=1)) in out["hrv_ms"]:
            keyed[_bin(mins.get(d, 0.0))].append(d)
    for b, ds in keyed.items():
        have[b] = {"days": len(ds), "weeks": len({_week(d) for d in ds})}
    unmet = {
        b: {"have": h, "need": {"days": MIN_DAYS_PER_BIN, "weeks": MIN_WEEKS}}
        for b, h in have.items()
        if h["days"] < MIN_DAYS_PER_BIN or h["weeks"] < MIN_WEEKS
    }
    if unmet:
        return {
            "status": "suppressed",
            "reason": f"each bin needs {MIN_DAYS_PER_BIN} eligible days across {MIN_WEEKS} weeks",
            "eligible": have,
            "unmet": unmet,
        }
    curve = {
        b: {k: _med([s[d + timedelta(days=1)] for d in keyed[b]]) for k, s in out.items() if s}
        for b in BINS
    }
    return {"status": "descriptive", "eligible": have, "curve": curve}


def _forecast(conn: duckdb.DuckDBPyConnection, today: date) -> dict[str, Any]:
    """Package 1 shadow contest, court arm vs compact arm; read-only."""
    try:
        s = shadow.score(conn, FORECAST_TARGET, FORECAST_WINDOW, today)
    except (duckdb.Error, ValueError) as exc:
        log.warning("shadow comparison unavailable: %s", exc)
        return {"status": "blocked", "reason": "shadow ledger unavailable"}
    d = s["data"]
    return {
        "status": s["status"],
        "reasons": s["reasons"],
        "target": d["target"],
        "window": d["window"],
        "arms": {a: d["arms"][a] for a in ("compact", "court")},
        "court_vs_compact": d["contrasts"]["court_vs_compact_primary"],
        "verdict": d["review"]["verdict"],
        "gates_unmet": d["review"]["gates_unmet"],
        "note": "Incremental predictive value is judged by this contest, not by the table above.",
    }


def _match_columns(conn: duckdb.DuckDBPyConnection) -> set[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'dupr_matches'"
    ).fetchall()
    return {r[0] for r in rows}


def _competition(
    conn: duckdb.DuckDBPyConnection, lo: date, hi: date, hrv: dict[date, float]
) -> dict[str, Any]:
    cols = _match_columns(conn)
    if not cols:
        return {"status": "blocked", "reason": "dupr_matches is not available"}
    rows = conn.execute(
        "SELECT match_id, event_date, won, game1_us, game2_us, game3_us FROM dupr_matches "
        "WHERE event_date BETWEEN ? AND ?",
        [lo, hi],
    ).fetchall()
    uniq = {r[0]: r for r in rows}
    events: dict[date, list[tuple]] = defaultdict(list)
    for r in uniq.values():
        events[r[1]].append(r)
    per_event = []
    for d in sorted(events):
        ms = events[d]
        nxt = hrv.get(d + timedelta(days=1))
        per_event.append(
            {
                "event_date": str(d),
                "matches": len(ms),
                "wins": sum(1 for m in ms if m[2] is True),
                "losses": sum(1 for m in ms if m[2] is False),
                "result_unknown": sum(1 for m in ms if m[2] is None),
                "with_game1": sum(1 for m in ms if m[3] is not None),
                "game2_missing": sum(1 for m in ms if m[4] is None),
                "game3_missing": sum(1 for m in ms if m[5] is None),
                "next_day_hrv_ms": round(nxt, 1) if nxt is not None else None,
            }
        )
    context = {
        f: {"available": any(c in cols for c in cands), "columns_checked": list(cands)}
        for f, cands in CONTEXT_FIELDS.items()
    }
    complete = sum(1 for c in context.values() if c["available"]) / len(context)
    gaps = [f for f, c in context.items() if not c["available"]]
    sizing_ok = len(events) >= MIN_EVENT_DATES and complete >= MIN_COMPLETE_CONTEXT
    return {
        "status": "descriptive" if uniq else "insufficient",
        "unique_matches": len(uniq),
        "independent_event_dates": len(events),
        "unit_note": "the event date is the independent unit for daily physiology",
        "events": per_event,
        "rating_note": "dupr_pre/dupr_post are the player's own rating, not an opponent rating",
        "context_contract": {"fields": context, "complete_share": round(complete, 2)},
        "matchup_model": {
            "status": "blocked" if not sizing_ok else "review_only",
            "need": {"event_dates": MIN_EVENT_DATES, "complete_context": MIN_COMPLETE_CONTEXT},
            "have": {"event_dates": len(events), "complete_context": round(complete, 2)},
            "reason": "missing pre-match context: " + ", ".join(gaps) if gaps else None,
            "opponent_adjusted_badge": None,
        },
        "fatigue": {
            "status": "blocked",
            "reason": "no verified match order within events; no repeated comparable events",
        },
    }


def build(
    conn: duckdb.DuckDBPyConnection, today: date | None = None, days: int = 365
) -> dict[str, Any]:
    """Court workload and competition lab for the last ``days`` local dates.

    Args:
        conn: Read connection.
        today: Pacific date to treat as today; defaults to the current Pacific date.
        days: Window length, same bounds as the coverage endpoint.

    Returns:
        The common analytics envelope; ``data.workload`` and ``data.competition`` are
        separate tabs, ``data.video`` is always blocked.

    Raises:
        ValueError: ``days`` is outside 7-1825.
    """
    if not 7 <= days <= 1825:
        raise ValueError("days must be between 7 and 1825")
    today = today or datetime.now(PT).date()
    lo = today - timedelta(days=days - 1)
    mins, ledger = _sessions(conn, lo, today)
    out = _outcomes(conn, lo, today)
    lifts = _lift_days(conn, lo - timedelta(days=1), today)
    cardio_days = _any_cardio_days(conn, lo, today)
    window = [lo + timedelta(days=i) for i in range(days) if lo + timedelta(days=i) < today]
    court = [d for d in window if d in mins]
    quiet = [d for d in window if d not in mins]
    unknown_feed = [d for d in quiet if d not in cardio_days]
    known_feed = [d for d in quiet if d in cardio_days]
    reasons: list[str] = []
    if not mins:
        reasons.append("no valid recorded pickleball sessions in the window")
    reasons.append("feed coverage unknown: a day with no record is not a rest day")
    coverage = research_coverage.court_coverage(conn)
    comp = _competition(conn, lo, today, out["hrv_ms"])
    return {
        "as_of": str(today),
        "generated_at": datetime.now(PT).isoformat(),
        "status": "descriptive" if mins else "insufficient",
        "reasons": reasons,
        "sources": [
            {
                "key": "cardio_sessions",
                "first_date": coverage["first_date"],
                "last_date": coverage["last_date"],
                "valid_dates": len(mins),
                "unit": "minutes",
                "definition_version": "p6-v1",
            },
            {
                "key": "dupr_matches",
                "first_date": comp["events"][0]["event_date"] if comp.get("events") else None,
                "last_date": comp["events"][-1]["event_date"] if comp.get("events") else None,
                "valid_dates": comp.get("independent_event_dates", 0),
                "unit": "event dates",
                "definition_version": "p6-v1",
            },
        ],
        "counts": {
            "raw": ledger["raw"],
            "eligible": ledger["sessions"],
            "excluded_by_reason": ledger["excluded_by_reason"],
            "missing": {
                "unknown_feed_days": len(unknown_feed),
                "no_next_day_hrv": sum(
                    1 for d in window if d + timedelta(days=1) not in out["hrv_ms"]
                ),
            },
            "independent_units": len(court),
        },
        "data": {
            "window_days": days,
            "window_start": str(lo),
            "workload": {
                "status": "descriptive",
                "court_days": len(court),
                "sessions": ledger["sessions"],
                "total_minutes": sum(mins.values()),
                "feed_coverage": coverage["feed_coverage"],
                "outcome_rule": "D+1 calendar date only; no later reading is substituted",
                "court_days_group": _group(court, out, lifts),
                "no_recorded_group": _group(quiet, out, lifts),
                "no_recorded_split": {
                    "other_cardio_recorded": len(known_feed),
                    "no_feed_record_unknown": len(unknown_feed),
                },
                "dose_curve": _dose(window, mins, out),
                "forecast_comparison": _forecast(conn, today),
            },
            "competition": comp,
            "video": {
                "status": "blocked",
                "reason": (
                    "needs supplied footage, permission to process other players, viewpoint and "
                    "court calibration, labeled rallies and held-out validation; no upload or "
                    "video metrics from wearable data in this release"
                ),
            },
        },
    }
