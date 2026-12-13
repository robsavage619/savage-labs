"""Walking and everyday-movement views for Recovery and Body. Descriptive, read-only.

Three reads, each in the common analytics envelope (``as_of``, ``status``,
``reasons``, ``counts``, ``data``):

- ``gait_after_court``: Apple gait measures by Pacific date beside recorded court
  dates. A weekly history of daily medians, then the D-1, D+1 and D+2 values around
  each court date with real counts, flagging lags that land on another court day,
  windows that overlap another court date, and lags that fall on a lifting day.
  These are date overlaps, not matched walking bouts or independent trials.
- ``walking_hr_weekly``: Apple's daily walking heart rate and walking speed as two
  separate weekly series with the number of days that have both. Never a ratio.
- ``movement_daily``: daily step totals beside logged activity minutes. Steps are
  never split into inside versus outside workouts: the store keeps a start time
  only (no end time, no device), and since the Shortcut era only a daily total.

Weekly series carry ``min`` and ``max``: the lowest and highest daily median in that
week (at most seven values), so a weekly median can be read against its own spread. A
week with a single day has min == max == median.

The server computes every count and eligibility; the client only renders them.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any

import duckdb

from shc.pickleball_lab import PT, _lift_days, _sessions

GAIT = (
    "walking_speed_m_s",
    "walking_step_length_m",
    "walking_double_support_pct",
    "walking_asymmetry_pct",
)
UNITS = {
    "walking_speed_m_s": "m/s",
    "walking_step_length_m": "m",
    "walking_double_support_pct": "%",
    "walking_asymmetry_pct": "%",
    "walking_heart_rate_avg": "bpm",
    "step_count": "steps",
}
LAGS = (-1, 1, 2)
OVERLAP_SPAN = 2
MIN_ISOLATED = 10
HISTORICAL_TESTS = ("six_min_walk_test_m", "hr_recovery_1min")
DEFINITION = "pc-walk-v1"
STALE_AFTER_DAYS = 7
# A zero here is a failed read, not a measurement. Asymmetry is excluded: 0% is real.
ZERO_IS_MISSING = frozenset(
    {
        "walking_speed_m_s",
        "walking_step_length_m",
        "walking_double_support_pct",
        "walking_heart_rate_avg",
    }
)
ZERO_REASON = "readings of exactly zero for speed, step length, double support or heart rate are failed reads and are left out"


def _today(today: date | None) -> date:
    return today or datetime.now(PT).date()


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _quartiles(xs: list[float]) -> dict[str, float | int | None]:
    if not xs:
        return {"n": 0, "median": None, "q1": None, "q3": None}
    s = sorted(xs)
    n = len(s)

    def at(p: float) -> float:
        k = (n - 1) * p
        lo = int(k)
        hi = min(lo + 1, n - 1)
        return round(s[lo] + (s[hi] - s[lo]) * (k - lo), 4)

    return {"n": n, "median": at(0.5), "q1": at(0.25), "q3": at(0.75)}


def _daily(
    conn: duckdb.DuckDBPyConnection, metrics: tuple[str, ...], lo: date, hi: date
) -> tuple[dict[str, dict[date, float]], dict[date, str], int]:
    """Median per Pacific date per metric, and each date's recording method.

    A date is ``daily`` when every row came from the Shortcut's one-value-per-day feed,
    ``samples`` when every row is an individual Health sample, ``mixed`` otherwise.
    Zero readings of ``ZERO_IS_MISSING`` metrics are dropped and counted (third value).
    """
    rows = conn.execute(
        "SELECT metric, (ts AT TIME ZONE 'America/Los_Angeles')::DATE AS d, value_num, "
        "COALESCE(external_id, '') LIKE 'shortcut:%' AS daily "
        "FROM measurements WHERE source = 'apple_health' AND value_num IS NOT NULL "
        f"AND metric IN ({', '.join('?' for _ in metrics)}) "
        "AND (ts AT TIME ZONE 'America/Los_Angeles')::DATE BETWEEN ? AND ?",
        [*metrics, lo, hi],
    ).fetchall()
    vals: dict[str, dict[date, list[float]]] = defaultdict(lambda: defaultdict(list))
    kinds: dict[date, set[bool]] = defaultdict(set)
    zeros = 0
    for metric, d, v, daily in rows:
        if v == 0 and metric in ZERO_IS_MISSING:
            zeros += 1
            continue
        vals[metric][d].append(float(v))
        kinds[d].add(bool(daily))
    out = {m: {d: float(median(xs)) for d, xs in vals[m].items()} for m in metrics}
    era = {
        d: ("mixed" if len(k) > 1 else "daily" if True in k else "samples")
        for d, k in kinds.items()
    }
    return out, era, zeros


def _freshness(today: date, newest: date | None) -> dict[str, Any]:
    age = (today - newest).days if newest else None
    return {
        "newest_reading": str(newest) if newest else None,
        "age_days": age,
        "stale_after_days": STALE_AFTER_DAYS,
        "stale": age is None or age > STALE_AFTER_DAYS,
    }


def _envelope(
    today: date,
    status: str,
    reasons: list[str],
    counts: dict,
    data: dict,
    newest: date | None,
) -> dict[str, Any]:
    return {
        "as_of": str(today),
        "generated_at": datetime.now(PT).isoformat(),
        "status": status,
        "reasons": reasons,
        "definition_version": DEFINITION,
        "freshness": _freshness(today, newest),
        "counts": counts,
        "data": data,
    }


def _weeks(lo: date, hi: date) -> list[date]:
    out, w = [], _monday(lo)
    while w <= hi:
        out.append(w)
        w += timedelta(days=7)
    return out


def gait_after_court(
    conn: duckdb.DuckDBPyConnection, today: date | None = None, weeks: int = 52
) -> dict[str, Any]:
    """Gait measures by date with court dates marked, and values around each court date.

    Args:
        conn: Read connection.
        today: Pacific date treated as today; defaults to now in Pacific time.
        weeks: Whole Monday-Sunday weeks in the window, 4-260.

    Returns:
        Envelope with ``data.history`` (one row per week) and ``data.lags`` (per metric,
        per lag: all court dates, the isolated subset, and the overlap counts).

    Raises:
        ValueError: ``weeks`` is out of range.
    """
    if not 4 <= weeks <= 260:
        raise ValueError("weeks must be between 4 and 260")
    today = _today(today)
    hi = today - timedelta(days=1)
    lo = _monday(hi) - timedelta(weeks=weeks - 1)
    court_min, ledger = _sessions(conn, lo - timedelta(days=OVERLAP_SPAN), hi)
    court = set(court_min)
    lifts = _lift_days(conn, lo - timedelta(days=OVERLAP_SPAN), hi)
    gait, era, zeros = _daily(conn, GAIT, lo - timedelta(days=OVERLAP_SPAN), hi)

    history = []
    for w in _weeks(lo, hi):
        days = [w + timedelta(days=i) for i in range(7) if w + timedelta(days=i) <= hi]
        row: dict[str, Any] = {
            "week": str(w),
            "court_dates": [str(d) for d in days if d in court],
            "eras": sorted({era[d] for d in days if d in era}),
        }
        for m in GAIT:
            xs = [gait[m][d] for d in days if d in gait[m]]
            row[m] = {
                "median": round(median(xs), 4) if xs else None,
                "n_days": len(xs),
                "min": round(min(xs), 4) if xs else None,
                "max": round(max(xs), 4) if xs else None,
            }
        history.append(row)

    court_in_window = sorted(d for d in court if lo <= d <= hi)
    lags: dict[str, dict[str, Any]] = {}
    for m in GAIT:
        per: dict[str, Any] = {}
        for lag in LAGS:
            vals, iso_vals = [], []
            missing = on_court = overlapping = on_lift = 0
            for c in court_in_window:
                d = c + timedelta(days=lag)
                if d > hi:
                    continue
                v = gait[m].get(d)
                if v is None:
                    missing += 1
                    continue
                others = [
                    c + timedelta(days=k) for k in range(-OVERLAP_SPAN, OVERLAP_SPAN + 1) if k
                ]
                overlap = any(o in court for o in others)
                on_court += d in court
                overlapping += overlap
                on_lift += d in lifts
                vals.append(v)
                if not overlap:
                    iso_vals.append(v)
            per[f"{lag:+d}"] = {
                "all": _quartiles(vals),
                "isolated": _quartiles(iso_vals),
                "missing": missing,
                "lag_day_is_court": on_court,
                "window_overlaps_other_court": overlapping,
                "lag_day_is_lift": on_lift,
            }
        lags[m] = per

    isolated_n = min(lags[m][k]["isolated"]["n"] for m in GAIT for k in lags[m])
    reasons = [
        "date overlaps only: values are a day's median of Apple gait readings, not matched walking bouts",
        "court dates are not independent: consecutive court days and overlapping windows are counted, not removed",
        "no claim that court time caused any difference; other exposures (lifting, weekday, device) overlap",
    ]
    if set(era.values()) - {"samples"}:
        reasons.append(
            "recording changed: some days hold one Shortcut value per day instead of individual samples"
        )
    if zeros:
        reasons.append(ZERO_REASON)
    lab_ok = isolated_n >= MIN_ISOLATED
    if not lab_ok:
        reasons.append(
            f"fewer than {MIN_ISOLATED} isolated court dates at some lag: not eligible for a Lab question"
        )
    status = "descriptive" if court_in_window and any(gait[m] for m in GAIT) else "insufficient"
    return _envelope(
        today,
        status,
        reasons,
        {
            "court_dates": len(court_in_window),
            "court_sessions_raw": ledger["raw"],
            "court_excluded_by_reason": ledger["excluded_by_reason"],
            "gait_days": len({d for m in GAIT for d in gait[m] if lo <= d <= hi}),
            "isolated_min_n": isolated_n,
            "rows_zero_excluded": zeros,
        },
        {
            "window_start": str(lo),
            "window_end": str(hi),
            "units": {m: UNITS[m] for m in GAIT},
            "history": history,
            "lags": lags,
            "overlap_span_days": OVERLAP_SPAN,
            "lab_eligible": lab_ok,
        },
        max((d for m in GAIT for d in gait[m]), default=None),
    )


def walking_hr_weekly(
    conn: duckdb.DuckDBPyConnection, today: date | None = None, weeks: int = 104
) -> dict[str, Any]:
    """Weekly walking heart rate and walking speed as separate aligned series.

    Args:
        conn: Read connection.
        today: Pacific date treated as today.
        weeks: Whole weeks in the window, 4-520.

    Returns:
        Envelope with ``data.weeks`` (both medians, their day counts and the days that
        have both) and ``data.historical_tests`` (last date and count, kept apart).

    Raises:
        ValueError: ``weeks`` is out of range.
    """
    if not 4 <= weeks <= 520:
        raise ValueError("weeks must be between 4 and 520")
    today = _today(today)
    hi = today - timedelta(days=1)
    lo = _monday(hi) - timedelta(weeks=weeks - 1)
    series, era, zeros = _daily(conn, ("walking_heart_rate_avg", "walking_speed_m_s"), lo, hi)
    hr, sp = series["walking_heart_rate_avg"], series["walking_speed_m_s"]
    rows = []
    for w in _weeks(lo, hi):
        days = [w + timedelta(days=i) for i in range(7) if w + timedelta(days=i) <= hi]
        h = [hr[d] for d in days if d in hr]
        s = [sp[d] for d in days if d in sp]
        rows.append(
            {
                "week": str(w),
                "hr_median": round(median(h), 1) if h else None,
                "hr_min": round(min(h), 1) if h else None,
                "hr_max": round(max(h), 1) if h else None,
                "hr_days": len(h),
                "speed_median": round(median(s), 3) if s else None,
                "speed_min": round(min(s), 3) if s else None,
                "speed_max": round(max(s), 3) if s else None,
                "speed_days": len(s),
                "matched_days": sum(1 for d in days if d in hr and d in sp),
                "eras": sorted({era[d] for d in days if d in era}),
            }
        )
    tests = []
    for metric in HISTORICAL_TESTS:
        row = conn.execute(
            "SELECT count(*), max((ts AT TIME ZONE 'America/Los_Angeles')::DATE) FROM measurements "
            "WHERE source = 'apple_health' AND metric = ? AND value_num IS NOT NULL",
            [metric],
        ).fetchone()
        n, last = row if row else (0, None)
        tests.append({"metric": metric, "n": n, "last_date": str(last) if last else None})
    reasons = [
        "walking heart rate is Apple's daily average while walking; it is not a fixed-workload test",
        "speed is shown on its own axis; heart rate is never divided by speed",
        "standardized tests are historical and are not used in coaching until current coverage is verified",
    ]
    if set(era.values()) - {"samples"}:
        reasons.append(
            "recording changed: some days hold one Shortcut value per day instead of individual samples"
        )
    if zeros:
        reasons.append(ZERO_REASON)
    return _envelope(
        today,
        "descriptive" if hr else "insufficient",
        reasons,
        {
            "hr_days": len(hr),
            "speed_days": len(sp),
            "matched_days": len(set(hr) & set(sp)),
            "rows_zero_excluded": zeros,
        },
        {
            "window_start": str(lo),
            "window_end": str(hi),
            "units": {"hr": "bpm", "speed": UNITS["walking_speed_m_s"]},
            "weeks": rows,
            "historical_tests": tests,
        },
        max(hr, default=None),
    )


def _newest_steps(conn: duckdb.DuckDBPyConnection, today: date) -> date | None:
    row = conn.execute(
        "SELECT max((ts AT TIME ZONE 'America/Los_Angeles')::DATE) FROM measurements "
        "WHERE source = 'apple_health' AND metric = 'step_count' AND value_num IS NOT NULL "
        "AND (ts AT TIME ZONE 'America/Los_Angeles')::DATE < ?",
        [today],
    ).fetchone()
    return row[0] if row else None


def _activity_minutes(conn: duckdb.DuckDBPyConnection, lo: date, hi: date) -> dict[date, float]:
    """Union of every logged workout interval per Pacific start date, overlaps counted once."""
    rows = conn.execute(
        "SELECT started_at, ended_at FROM workouts WHERE started_at IS NOT NULL AND ended_at > started_at "
        "AND (started_at AT TIME ZONE 'America/Los_Angeles')::DATE BETWEEN ? AND ?",
        [lo, hi],
    ).fetchall()
    by_day: dict[date, list[tuple[datetime, datetime]]] = defaultdict(list)
    for s, e in rows:
        # ponytail: a session crossing midnight is credited to its start date; split at midnight if one ever matters.
        by_day[s.astimezone(PT).date()].append((s, e))
    out: dict[date, float] = {}
    for d, spans in by_day.items():
        spans.sort()
        total = 0.0
        cur_s, cur_e = spans[0]
        for s, e in spans[1:]:
            if s > cur_e:
                total += (cur_e - cur_s).total_seconds()
                cur_s, cur_e = s, e
            else:
                cur_e = max(cur_e, e)
        total += (cur_e - cur_s).total_seconds()
        out[d] = round(total / 60, 1)
    return out


def movement_daily(
    conn: duckdb.DuckDBPyConnection, today: date | None = None, weeks: int = 8
) -> dict[str, Any]:
    """Daily steps beside logged activity minutes, with like-weekday medians.

    Args:
        conn: Read connection.
        today: Pacific date treated as today.
        weeks: Complete Monday-Sunday weeks before the current one, 2-52.

    Returns:
        Envelope with ``data.days`` (steps, activity and court minutes, recording
        method), ``data.weekdays`` (medians over complete weeks only) and
        ``data.split_supported`` (always false, with the reason).

    Raises:
        ValueError: ``weeks`` is out of range.
    """
    if not 2 <= weeks <= 52:
        raise ValueError("weeks must be between 2 and 52")
    today = _today(today)
    hi = _monday(today) - timedelta(days=1)
    lo = hi - timedelta(days=7 * weeks - 1)
    rows = conn.execute(
        "SELECT (ts AT TIME ZONE 'America/Los_Angeles')::DATE AS d, sum(value_num), "
        "bool_and(COALESCE(external_id, '') LIKE 'shortcut:%') FROM measurements "
        "WHERE source = 'apple_health' AND metric = 'step_count' AND value_num IS NOT NULL "
        "AND (ts AT TIME ZONE 'America/Los_Angeles')::DATE BETWEEN ? AND ? GROUP BY 1",
        [lo, hi],
    ).fetchall()
    steps = {d: float(v) for d, v, _ in rows}
    daily_only = {d for d, _, daily in rows if daily}
    active = _activity_minutes(conn, lo, hi)
    court, _ = _sessions(conn, lo, hi)
    days = []
    for i in range(7 * weeks):
        d = lo + timedelta(days=i)
        days.append(
            {
                "date": str(d),
                "weekday": d.weekday(),
                "steps": steps.get(d),
                "activity_min": active.get(d, 0.0),
                "court_min": court.get(d, 0.0),
                "recording": None
                if d not in steps
                else "daily_total"
                if d in daily_only
                else "samples",
            }
        )
    complete = [w for w in _weeks(lo, hi) if all(w + timedelta(days=k) in steps for k in range(7))]
    weekdays = []
    for k in range(7):
        ds = [w + timedelta(days=k) for w in complete]
        weekdays.append(
            {
                "weekday": k,
                "steps": _quartiles([steps[d] for d in ds]),
                "activity_min_median": round(median([active.get(d, 0.0) for d in ds]), 1)
                if ds
                else None,
            }
        )
    reasons = [
        "steps are daily totals only: the store keeps no end time or device for step samples, "
        "so steps inside versus outside workouts cannot be separated",
        "not a measure of calories or metabolic adaptation",
    ]
    if daily_only:
        reasons.append("since the Shortcut feed began, Apple sends one total per day")
    missing = sum(1 for x in days if x["steps"] is None)
    if missing:
        reasons.append(f"{missing} day(s) have no step total and are shown as gaps, not zero")
    return _envelope(
        today,
        "descriptive" if steps else "insufficient",
        reasons,
        {
            "days": len(days),
            "days_with_steps": len(steps),
            "missing_days": missing,
            "complete_weeks": len(complete),
        },
        {
            "window_start": str(lo),
            "window_end": str(hi),
            "days": days,
            "weekdays": weekdays,
            "complete_weeks": [str(w) for w in complete],
            "split_supported": False,
        },
        _newest_steps(conn, today),
    )
