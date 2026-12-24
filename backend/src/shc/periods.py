"""Biological Time Travel: compare two Pacific-Monday windows of one whitelisted metric.

Descriptive and retrospective. Nothing here scores a period as healthier, builds a
composite, or reads a cause into a difference. A week that lacks coverage is a gap,
never a zero, and windows from incompatible sensor eras are shown without a delta.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import mean, median
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import research, research_coverage
from shc.stats import noise_floor

PT = ZoneInfo("America/Los_Angeles")
VALID_WEEKS = (4, 8, 12)
DEFAULT_WEEKS = 8
BEST_WEEKS = 8
MIN_DENSE_DAYS = 5  # valid days a week needs for a daily measure
MIN_SPARSE_OBS = 1  # observations a week needs for a session measure
RANK_MIN_SHARE = 0.75  # share of a window's weeks that must qualify
# Windows are compared by median, which varies this much more than a mean does.
_MEDIAN_SE_FACTOR = math.sqrt(math.pi / 2)
DRIFT_WEEKS = 8
DRIFT_MIN_SCORED_WEEKS = 6
DRIFT_METRIC = "lnhrv_dev_pct"
TOP_N = 3
DEFINITION_VERSION = 1
KG_TO_LB = 2.2046226218
DIRECTIONS = ("higher", "lower")


@dataclass(frozen=True)
class Spec:
    key: str
    label: str
    unit: str
    kind: str  # activity | dense | sparse | weekly
    feature: str | None
    coverage_known: bool = True


SPECS: dict[str, Spec] = {
    s.key: s
    for s in (
        Spec("lifting_days", "Recorded lifting days", "days/wk", "activity", "working_sets"),
        Spec(
            "court_minutes", "Recorded court minutes", "min/wk", "activity", "pickleball_min", False
        ),
        Spec(
            "completion_verified_pct",
            "Verified completion",
            "%",
            "sparse",
            "completion_verified_pct",
        ),
        Spec("sleep_hours", "Main time in bed", "h", "dense", "sleep_hours"),
        Spec("hrv_ms", "HRV", "ms", "dense", "hrv_ms"),
        Spec("weekly_e1rm", "Weekly estimated 1RM", "lb", "weekly", None),
    )
}

_ERA_SQL = {
    "hrv_ms": "SELECT date, string_agg(DISTINCT source, '+' ORDER BY source) FROM recovery "
    "WHERE hrv > 0 GROUP BY date",
    "sleep_hours": "SELECT night_date, string_agg(DISTINCT source, '+' ORDER BY source) FROM sleep "
    "WHERE NOT COALESCE(is_nap, FALSE) GROUP BY night_date",
    "working_sets": "SELECT day_d, string_agg(DISTINCT source, '+' ORDER BY source) "
    "FROM workout_sets_dedup WHERE NOT COALESCE(is_warmup, FALSE) GROUP BY day_d",
}
_SINGLE_ERA = {
    "pickleball_min": "cardio_sessions",
    "completion_verified_pct": "hevy_verified",
    "weekly_e1rm": "weekly_e1rm",
}


def pacific_today(now: datetime | None = None) -> date:
    return (now or datetime.now(PT)).astimezone(PT).date()


def local_date(ts: datetime) -> date:
    """Pacific calendar date of an instant; naive values are taken as UTC."""
    from datetime import UTC

    return (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).astimezone(PT).date()


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def last_complete_monday(today: date) -> date:
    """Start of the newest week that has fully ended before `today`."""
    return monday_of(today) - timedelta(days=7)


def validate(a: date | None, b: date | None, weeks: int, today: date) -> tuple[date, date]:
    """Return (a, b) window starts or raise ValueError (the route maps it to 422)."""
    if weeks not in VALID_WEEKS:
        raise ValueError(f"weeks must be one of {VALID_WEEKS}")
    if (a is None) != (b is None):
        raise ValueError("give both a and b, or neither")
    span = timedelta(days=7 * weeks)
    if a is None or b is None:
        b = last_complete_monday(today) - span + timedelta(days=7)
        a = b - span
    for name, d in (("a", a), ("b", b)):
        if d.weekday() != 0:
            raise ValueError(f"{name} must be a Monday (America/Los_Angeles)")
    if abs((a - b).days) < span.days:
        raise ValueError("windows overlap")
    if max(a, b) + span - timedelta(days=1) >= today:
        raise ValueError("window ends in the future or in an unfinished week")
    return a, b


def mondays(start: date, n: int) -> list[date]:
    return [start + timedelta(days=7 * i) for i in range(n)]


@dataclass
class Loaded:
    """One metric's raw material: daily (or weekly) values, era label per date, stale cutoff."""

    daily: dict[date, float] = field(default_factory=dict)
    weekly: dict[date, float] = field(default_factory=dict)
    era: dict[date, str] = field(default_factory=dict)
    default_era: str = "single"
    stale_after: date | None = None  # weekly rollup: last week start with data

    def bounds(self) -> tuple[date | None, date | None]:
        keys = self.weekly.keys() if self.weekly else self.daily.keys()
        return (min(keys), max(keys)) if keys else (None, None)


def week_row(spec: Spec, data: Loaded, start: date) -> dict[str, Any]:
    """One Monday-Sunday week: value, observation count, era, and whether it qualifies."""
    end = start + timedelta(days=6)
    days = [start + timedelta(days=i) for i in range(7)]
    first, last = data.bounds()
    row: dict[str, Any] = {
        "start": str(start),
        "end": str(end),
        "value": None,
        "n": 0,
        "qualified": False,
        "state": "gap",
        "era": None,
    }
    if spec.kind == "weekly":
        if data.stale_after is not None and start > data.stale_after:
            row["state"] = "stale_rollup"
        elif start in data.weekly:
            row.update(value=data.weekly[start], n=1, qualified=True, state="ok")
            row["era"] = data.default_era
        return _round(row)
    vals = [data.daily[d] for d in days if d in data.daily]
    row["n"] = len(vals)
    eras = sorted({data.era.get(d, data.default_era) for d in days if d in data.daily})
    row["era"] = "+".join(eras) if eras else None
    if spec.kind == "activity":
        # Inside the recorded span a quiet week is a real zero; outside it is unknown.
        if first is not None and last is not None and first <= end and start <= last:
            total = sum(vals)
            row.update(value=total, qualified=True, state="ok")
            row["era"] = row["era"] or data.default_era
    elif vals and len(vals) >= (MIN_DENSE_DAYS if spec.kind == "dense" else MIN_SPARSE_OBS):
        row.update(value=median(vals), qualified=True, state="ok")
    elif vals:
        row["state"] = "too_few_days"
    return _round(row)


def _round(row: dict[str, Any]) -> dict[str, Any]:
    if row["value"] is not None:
        row["value"] = round(row["value"], 2)
    return row


def summarize(weeks: list[dict[str, Any]]) -> dict[str, Any]:
    """Window-level value (median of qualifying weeks), coverage, era and raw counts."""
    ok = [w for w in weeks if w["qualified"]]
    eras = sorted({w["era"] for w in ok if w["era"]})
    share = len(ok) / len(weeks) if weeks else 0.0
    return {
        "start": weeks[0]["start"],
        "end": weeks[-1]["end"],
        "value": round(median(w["value"] for w in ok), 2) if ok else None,
        "weeks": weeks,
        "raw": {
            "qualified_weeks": len(ok),
            "weeks": len(weeks),
            "observations": sum(w["n"] for w in weeks),
            "total": round(sum(w["value"] for w in ok), 2) if ok else None,
        },
        "coverage_pct": round(100 * share),
        "eras": eras,
        "rankable": share >= RANK_MIN_SHARE and len(eras) == 1,
    }


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Difference b - a, only when both windows rank in one comparable era."""
    out: dict[str, Any] = {
        "absolute": None,
        "relative_pct": None,
        "noise": None,
        "reason": None,
    }
    if not (a["rankable"] and b["rankable"]):
        out["reason"] = (
            f"each window needs >= {round(RANK_MIN_SHARE * 100)}% of weeks qualifying "
            "in a single source era"
        )
        return out
    if a["eras"] != b["eras"]:
        out["reason"] = (
            f"incompatible source eras ({a['eras'][0]} vs {b['eras'][0]}): shown side by side"
        )
        return out
    delta = b["value"] - a["value"]
    out["absolute"] = round(delta, 2)
    if a["value"] > 0:
        out["relative_pct"] = round(100 * delta / a["value"], 1)
    base = [w["value"] for w in a["weeks"] if w["qualified"]]
    band = noise_floor.change_band(base, b["raw"]["qualified_weeks"])
    if band is None:
        out["noise"] = {
            "band": None,
            "reason": "baseline window has too few weeks for a noise band",
        }
    else:
        band *= _MEDIAN_SE_FACTOR
        out["noise"] = {
            "band": round(band, 2),
            "within_noise": abs(delta) < band,
            "basis": "95% range for the difference between two medians of weekly values",
        }
    return out


def best_period(rows: list[dict[str, Any]], direction: str, spec: Spec) -> dict[str, Any]:
    """Rank every complete eight-week window within one era by median weekly value."""
    base: dict[str, Any] = {
        "label": "retrospective selection: the winner of a search, not a prediction",
        "direction": direction,
        "window_weeks": BEST_WEEKS,
        "windows_searched": 0,
        "eligible": 0,
        "skipped": {"incompatible_era": 0, "insufficient_coverage": 0},
        "top": [],
        "reason": None,
    }
    if not spec.coverage_known:
        base["reason"] = "feed coverage is unknown: a missing day is not rest, so no ranking"
        return base
    cands: list[dict[str, Any]] = []
    for i in range(len(rows) - BEST_WEEKS + 1):
        ws = rows[i : i + BEST_WEEKS]
        base["windows_searched"] += 1
        ok = [w for w in ws if w["qualified"]]
        eras = {w["era"] for w in ok}
        if len(eras) > 1:
            base["skipped"]["incompatible_era"] += 1
        elif len(ok) / BEST_WEEKS < RANK_MIN_SHARE:
            base["skipped"]["insufficient_coverage"] += 1
        else:
            cands.append(
                {
                    "start": ws[0]["start"],
                    "end": ws[-1]["end"],
                    "value": round(median(w["value"] for w in ok), 2),
                    "qualified_weeks": len(ok),
                    "era": next(iter(eras)),
                }
            )
    sign = -1 if direction == "higher" else 1
    cands.sort(key=lambda c: (sign * c["value"], -date.fromisoformat(c["end"]).toordinal()))
    base["eligible"] = len(cands)
    base["top"] = cands[:TOP_N]
    if not cands:
        base["reason"] = "no complete window had enough qualifying weeks in one era"
    return base


def drift_watch(errors: dict[date, float], eras: dict[date, str], today: date) -> dict[str, Any]:
    """Weekly mean absolute forecast error, last 8 complete weeks vs the 8 before."""
    end = last_complete_monday(today)
    recent = mondays(end - timedelta(days=7 * (DRIFT_WEEKS - 1)), DRIFT_WEEKS)
    prior = mondays(recent[0] - timedelta(days=7 * DRIFT_WEEKS), DRIFT_WEEKS)

    def weekly(starts: list[date]) -> list[float]:
        out = []
        for s in starts:
            e = [errors[d] for d in (s + timedelta(days=i) for i in range(7)) if d in errors]
            if e:
                out.append(mean(e))
        return out

    r, p = weekly(recent), weekly(prior)
    span = {d for d in eras if prior[0] <= d <= recent[-1] + timedelta(days=6)}
    labels = sorted({eras[d] for d in span})
    out: dict[str, Any] = {
        "metric": DRIFT_METRIC,
        "recent_scored_weeks": len(r),
        "prior_scored_weeks": len(p),
        "recent_mae": None,
        "prior_mae": None,
        "change": None,
        "source_eras": labels,
        "source_changed": len(labels) > 1,
        "note": "descriptive; check source changes before any biological explanation",
    }
    if len(r) >= DRIFT_MIN_SCORED_WEEKS and len(p) >= DRIFT_MIN_SCORED_WEEKS:
        out.update(
            recent_mae=round(mean(r), 3),
            prior_mae=round(mean(p), 3),
            change=round(mean(r) - mean(p), 3),
        )
    else:
        out["reason"] = f"needs >= {DRIFT_MIN_SCORED_WEEKS} scored weeks in each span"
    return out


def _era_map(conn: duckdb.DuckDBPyConnection, feature: str) -> dict[date, str]:
    sql = _ERA_SQL.get(feature)
    if not sql:
        return {}
    return {_d(d): str(v) for d, v in conn.execute(sql).fetchall() if d is not None}


def _d(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _canonical(conn: duckdb.DuckDBPyConnection, name: str) -> str:
    return research_coverage._aliases(conn).get(name.lower(), name.lower())


def load(conn: duckdb.DuckDBPyConnection, spec: Spec, exercise: str | None, today: date) -> Loaded:
    """Read one metric through the existing deduplicated series; future dates dropped."""
    if spec.kind == "weekly":
        if not exercise:
            raise ValueError("weekly_e1rm needs an exercise")
        canon = _canonical(conn, exercise)
        alias = research_coverage._aliases(conn)
        weekly: dict[date, float] = {}
        for ex, ws, kg in conn.execute(
            "SELECT exercise, week_start, e1rm_kg FROM exercise_weekly_e1rm WHERE e1rm_kg > 0"
        ).fetchall():
            if alias.get(str(ex).lower(), str(ex).lower()) == canon:
                w = _d(ws)
                weekly[w] = max(weekly.get(w, 0.0), kg * KG_TO_LB)  # one value per week
        if not weekly:
            raise ValueError(f"no weekly e1RM rows for {exercise!r}")
        fresh = research_coverage.e1rm_freshness(conn)
        through = fresh["rollup_through_week"]
        return Loaded(
            weekly={w: v for w, v in weekly.items() if w <= today},
            default_era=_SINGLE_ERA["weekly_e1rm"],
            stale_after=date.fromisoformat(through) if fresh["stale"] and through else None,
        )
    assert spec.feature is not None
    raw = research.series(conn, spec.feature)
    if spec.key == "lifting_days":
        raw = {d: 1.0 for d, v in raw.items() if v > 0}
    daily = {d: v for d, v in raw.items() if d <= today}
    return Loaded(
        daily=daily,
        era=_era_map(conn, spec.feature),
        default_era=_SINGLE_ERA.get(spec.feature, "single"),
    )


def _forecast_errors(conn: duckdb.DuckDBPyConnection, today: date) -> dict[date, float]:
    rows = conn.execute(
        "SELECT target_date, abs(predicted - actual) FROM research_forecasts "
        "WHERE metric = ? AND actual IS NOT NULL AND target_date <= ?",
        [DRIFT_METRIC, today],
    ).fetchall()
    return {_d(d): float(e) for d, e in rows}


def build(
    conn: duckdb.DuckDBPyConnection,
    metric: str,
    a: date | None,
    b: date | None,
    weeks: int,
    today: date,
    exercise: str | None = None,
    direction: str = "higher",
) -> dict[str, Any]:
    """Envelope for GET /research/periods. ValueError means invalid input (422)."""
    spec = SPECS.get(metric)
    if spec is None:
        raise ValueError(f"metric must be one of {sorted(SPECS)}")
    if direction not in DIRECTIONS:
        raise ValueError(f"direction must be one of {DIRECTIONS}")
    a, b = validate(a, b, weeks, today)
    data = load(conn, spec, exercise, today)
    first, last = data.bounds()
    last_start = last_complete_monday(today)
    origin = monday_of(first) if first else last_start
    all_rows = [
        week_row(spec, data, s)
        for s in mondays(origin, max(0, (last_start - origin).days // 7 + 1))
    ]
    by_start = {r["start"]: r for r in all_rows}

    def window(start: date) -> dict[str, Any]:
        rows = [by_start.get(str(s)) or week_row(spec, data, s) for s in mondays(start, weeks)]
        return summarize(rows)

    wa, wb = window(a), window(b)
    cmp = compare(wa, wb)
    reasons: list[str] = []
    if not spec.coverage_known:
        reasons.append("court feed coverage unknown: 'none recorded' is not 'rest'")
    stale = None
    if data.stale_after is not None:
        stale = {
            "last_usable_date": str(data.stale_after + timedelta(days=6)),
            "note": "weekly rollup is behind; later weeks are excluded, not zero",
        }
        reasons.append(f"weekly e1RM rollup usable through {stale['last_usable_date']}")
    if cmp["reason"]:
        reasons.append(f"no delta: {cmp['reason']}")
    ready = wa["rankable"] and wb["rankable"] and cmp["absolute"] is not None
    status = "stale" if stale and not ready else "ready" if ready else "descriptive"
    if wa["value"] is None and wb["value"] is None:
        status = "insufficient"
    both = wa["weeks"] + wb["weeks"]
    obs = sum(w["n"] for w in both)
    ok = [w for w in both if w["qualified"]]
    excluded: dict[str, int] = {}
    for w in both:
        if not w["qualified"]:
            excluded[w["state"]] = excluded.get(w["state"], 0) + 1
    return {
        "as_of": str(today),
        "generated_at": datetime.now(PT).isoformat(),
        "status": status,
        "reasons": reasons,
        "sources": [
            {
                "key": spec.key,
                "first_date": str(first) if first else None,
                "last_date": str(last) if last else None,
                "valid_dates": len(data.weekly or data.daily),
                "unit": spec.unit,
                "definition_version": DEFINITION_VERSION,
            }
        ],
        "counts": {
            "raw": obs,
            "eligible": sum(w["n"] for w in ok),
            "excluded_by_reason": excluded,
            "missing": {"weeks": len(both) - len(ok)},
            "independent_units": len(ok),
        },
        "data": {
            "metric": spec.key,
            "label": spec.label,
            "unit": spec.unit,
            "exercise": exercise,
            "weeks": weeks,
            "a": wa,
            "b": wb,
            "delta": cmp,
            "stale_rollup": stale,
            "best_period": best_period(all_rows, direction, spec),
            "drift_watch": drift_watch(
                _forecast_errors(conn, today), _era_map(conn, "hrv_ms"), today
            ),
        },
    }
