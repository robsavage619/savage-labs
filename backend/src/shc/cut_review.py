"""Cut review: three short rows (strength, conditioning, weight and waist) for a Performance Cut.

Read-only and descriptive. Windows are matched calendar weeks, every row carries its own
denominator, missing is unknown and never zero, and nothing here names a fat or muscle change.
A lift is only called changed when its own week-to-week noise band can resolve the difference.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import periods, research
from shc.stats.noise_floor import swc
from shc.training.load_mechanics import effective_reps_sql, per_hand_sql
from shc.training.objective import CONFIGURED_NON_COURT_CARDIO_MIN_WK
from shc.training.session_notes import unflagged_sql

log = logging.getLogger(__name__)

LOCAL_TZ = "America/Los_Angeles"
PT = ZoneInfo(LOCAL_TZ)
DEFINITION_VERSION = 1
RECENT_WEEKS = 4
BASELINE_WEEKS = 12
MIN_RECENT_WEEKS = 2
MAX_LIFTS = 40
MIN_WEIGHINS_PER_WEEK = 3
MIN_COVERED_WEEKS = 3
MIN_WAIST_READINGS = 3
MIN_WAIST_SPAN_DAYS = 14
MIN_DECIDED_LIFTS = 3
LB_PER_KG = 2.20462
CM_PER_IN = 2.54
LOW_IMPACT = frozenset({"walking", "cycling", "rowing", "swimming", "elliptical", "stairmaster"})
EXCLUDED_AEROBIC = frozenset({"meditation", "yoga", "mindfulness", "pickleball", "padel"})
REVIEW_FACTORS = "effort, order, equipment, court load, sleep, adherence and weight trend"
NOT_A_DIAGNOSIS = "This is a review prompt, never a diagnosis or an automatic load change."


def _windows(today: date) -> dict[str, Any]:
    end = periods.last_complete_monday(today)
    recent = periods.mondays(end - timedelta(days=7 * (RECENT_WEEKS - 1)), RECENT_WEEKS)
    base_start = recent[0] - timedelta(days=7 * BASELINE_WEEKS)
    baseline = periods.mondays(base_start, BASELINE_WEEKS)
    return {"recent": recent, "baseline": baseline}


def _span(weeks: list[date]) -> dict[str, str]:
    return {
        "from": str(weeks[0]),
        "to": str(weeks[-1] + timedelta(days=6)),
        "weeks": str(len(weeks)),
    }


# ── Strength ────────────────────────────────────────────────────────────────


def _bucket_sql() -> str:
    return (
        "CASE WHEN s.exercise_index IS NULL THEN 'unknown' WHEN s.exercise_index <= 1 THEN 'early' "
        "WHEN s.exercise_index <= 3 THEN 'middle' ELSE 'late' END"
    )


def _set_rows(conn: duckdb.DuckDBPyConnection, since: date) -> list[tuple[Any, ...]]:
    """Best RIR-adjusted e1RM (kg) per exercise, position bucket and day, flagged sets excluded."""
    day = f"(d.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE"
    load = per_hand_sql("d.weight_kg", "d.exercise", day)
    eff = effective_reps_sql("d.reps", "d.rpe")
    sql = f"""
        SELECT d.exercise, {_bucket_sql()} AS bucket, {day} AS day, max({load} * (1 + {eff} / 30.0))
        FROM workout_sets_dedup d JOIN workout_sets s ON s.id = d.id
        WHERE NOT d.is_warmup AND d.source = 'hevy' AND d.reps > 0 AND d.weight_kg > 0
          AND {day} >= ? {{flag}}
        GROUP BY 1, 2, 3
    """
    try:
        return conn.execute(sql.format(flag=f"AND {unflagged_sql('d')}"), [since]).fetchall()
    except duckdb.CatalogException:
        log.warning("session note flags unavailable; flagged sets not excluded")
        return conn.execute(sql.format(flag=""), [since]).fetchall()


def _lift(name: str, rows: list[tuple[Any, ...]], win: dict[str, Any]) -> dict[str, Any]:
    base: dict[str, Any] = {"exercise": name, "verdict": "unknown", "reason": None}
    recent_set = set(win["recent"])
    by: dict[str, dict[date, float]] = {}
    days: dict[str, int] = {}
    unknown_pos = 0
    for _, bucket, d, e1 in rows:
        w = periods.monday_of(d)
        if bucket == "unknown":
            unknown_pos += w in recent_set
            continue
        cur = by.setdefault(bucket, {})
        cur[w] = max(cur.get(w, 0.0), e1 * LB_PER_KG)
        days[bucket] = days.get(bucket, 0) + (w in recent_set)
    if not any(days.values()):
        return base | {
            "reason": "exercise position unknown in the recent window"
            if unknown_pos
            else "not trained in the recent window"
        }
    modal = max(days, key=lambda b: (days[b], b))
    rec = [(w, by[modal][w]) for w in win["recent"] if w in by[modal]]
    bas = [by[modal][w] for w in win["baseline"] if w in by[modal]]
    base |= {"position": modal, "recent_weeks": len(rec), "baseline_weeks": len(bas)}
    if sum(1 for b, n in days.items() if n and b != modal):
        base["note"] = "also trained from another position; those weeks are not mixed in"
    if len(rec) < MIN_RECENT_WEEKS:
        return base | {"reason": f"trained in {len(rec)} of {RECENT_WEEKS} recent weeks"}
    band = swc(bas)
    if band is None:
        return base | {
            "reason": f"{len(bas)} baseline week{'s' if len(bas) != 1 else ''}: no noise band, so no verdict"
        }
    mean = sum(v for _, v in rec) / len(rec)
    # Half an SD, not `change_band`: an early warning for strength loss is allowed
    # to fire on less evidence than a claim that something changed.
    baseline = sum(bas) / len(bas)
    delta = mean - baseline
    last2 = [x for _, x in rec[-2:]]
    below = all(x < baseline - band for x in last2)
    return base | {
        "verdict": "held" if abs(delta) < band else "higher" if delta > 0 else "lower",
        "recent_lbs": round(mean, 1),
        "baseline_lbs": round(baseline, 1),
        "delta_lbs": round(delta, 1),
        "noise_band_lbs": round(band, 1),
        "review": bool(below),
        "series": [{"week": str(w), "lbs": round(x, 1)} for w, x in rec],
    }


def _strength(conn: duckdb.DuckDBPyConnection, win: dict[str, Any]) -> dict[str, Any]:
    rows = _set_rows(conn, win["baseline"][0])
    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for r in rows:
        grouped.setdefault(r[0], []).append(r)
    lo = win["recent"][0]
    names = sorted(n for n, rs in grouped.items() if any(r[2] >= lo for r in rs))[:MAX_LIFTS]
    lifts = [_lift(n, grouped[n], win) for n in names]
    counts = {
        k: sum(1 for x in lifts if x["verdict"] == k)
        for k in ("held", "higher", "lower", "unknown")
    }
    review = [x["exercise"] for x in lifts if x.get("review")]
    lifts.sort(key=lambda x: (x["verdict"] == "unknown", x["exercise"]))
    return {
        "windows": {"recent": _span(win["recent"]), "baseline": _span(win["baseline"])},
        "denominator": len(lifts),
        "held": counts["held"],
        "changed": counts["higher"] + counts["lower"],
        "changed_higher": counts["higher"],
        "changed_lower": counts["lower"],
        "unknown": counts["unknown"],
        "review": review,
        "review_text": f"Two comparable weeks below the noise band: review {REVIEW_FACTORS}. {NOT_A_DIAGNOSIS}"
        if review
        else None,
        "lifts": lifts,
        "method": (
            "Weekly best estimated 1RM per lift in lb, from the existing RIR-adjusted set formula, per-hand "
            f"convention and note-flag exclusions. The {RECENT_WEEKS} most recent complete weeks are compared "
            f"with the {BASELINE_WEEKS} before them, using only the position (opener, middle, late) the lift is "
            "usually done from, against the lift's own noise band (half the baseline standard deviation). "
            "A lift with too few weeks or no noise band is unknown, never declining. Relative strength is not shown."
        ),
    }


# ── Conditioning ────────────────────────────────────────────────────────────


def _conditioning(conn: duckdb.DuckDBPyConnection, win: dict[str, Any]) -> dict[str, Any]:
    weeks = win["recent"]
    lo, hi = weeks[0], weeks[-1] + timedelta(days=6)
    rows = conn.execute(
        "SELECT DISTINCT date, lower(modality), duration_min FROM cardio_sessions "
        "WHERE date BETWEEN ? AND ? AND duration_min > 0",
        [lo, hi],
    ).fetchall()
    per: dict[date, dict[str, int]] = {
        w: {"court": 0, "structured": 0, "unidentified": 0} for w in weeks
    }
    for d, mod, mins in rows:
        w = periods.monday_of(d)
        if w not in per:
            continue
        m = mod or ""
        if "pickle" in m:
            per[w]["court"] += mins
        elif m in LOW_IMPACT:
            per[w]["structured"] += mins
        elif m in EXCLUDED_AEROBIC:
            continue
        else:
            per[w]["unidentified"] += mins
    structured_known = any(v["structured"] for v in per.values())
    unidentified = sum(v["unidentified"] for v in per.values())
    return {
        "windows": {"recent": _span(weeks)},
        "denominator": len(weeks),
        "weeks": [{"week": str(w), **v} for w, v in per.items()],
        "court_minutes": sum(v["court"] for v in per.values()),
        "court_weeks_recorded": sum(1 for v in per.values() if v["court"]),
        "structured_aerobic_minutes": sum(v["structured"] for v in per.values())
        if structured_known
        else None,
        "structured_status": "recorded"
        if structured_known
        else "none identified: unknown, not zero",
        "unidentified_minutes": unidentified,
        "court_coverage": "unknown: no feed-coverage record, so no entry is 'none recorded', not rest",
        "configured_reference_min_wk": CONFIGURED_NON_COURT_CARDIO_MIN_WK,
        "configured_reference_note": "configured reference pending Rob's choice, not a prescription",
        "link": "/recovery#aerobic-base",
        "method": (
            "Court minutes are recorded pickleball sessions. Structured low-impact aerobic minutes are "
            f"{', '.join(sorted(LOW_IMPACT))} only; meditation, yoga and unidentified activities are never "
            "counted as aerobic work, and match minutes are not converted into aerobic minutes. "
            "Duplicate entries are collapsed."
        ),
    }


# ── Weight and waist ────────────────────────────────────────────────────────


def _weight(conn: duckdb.DuckDBPyConnection, win: dict[str, Any], today: date) -> dict[str, Any]:
    daily = {d: v for d, v in research.series(conn, "body_mass_lb").items() if d <= today}
    weeks = win["recent"]
    rows = []
    for w in weeks:
        vals = [daily[w + timedelta(days=i)] for i in range(7) if (w + timedelta(days=i)) in daily]
        rows.append(
            {
                "week": str(w),
                "weighins": len(vals),
                "mean_lbs": round(sum(vals) / len(vals), 1) if vals else None,
                "covered": len(vals) >= MIN_WEIGHINS_PER_WEEK,
            }
        )
    covered = [r for r in rows if r["covered"]]
    trail = [daily[d] for d in sorted(daily) if today - timedelta(days=6) <= d <= today]
    out: dict[str, Any] = {
        "windows": {"recent": _span(weeks)},
        "denominator": len(weeks),
        "weeks": rows,
        "covered_weeks": len(covered),
        "seven_day_average": {
            "lbs": round(sum(trail) / len(trail), 1) if trail else None,
            "weighins": len(trail),
            "through": str(max((d for d in daily), default=today)) if daily else None,
            "as_of": str(today),
        },
        "trend": None,
        "trend_status": f"needs {MIN_COVERED_WEEKS} weeks with {MIN_WEIGHINS_PER_WEEK}+ weigh-ins; has {len(covered)}",
    }
    if len(covered) >= MIN_COVERED_WEEKS:
        first, last = covered[0], covered[-1]
        change = last["mean_lbs"] - first["mean_lbs"]
        window_vals = [
            v for d, v in daily.items() if weeks[0] <= d <= weeks[-1] + timedelta(days=6)
        ]
        band = swc(window_vals)
        resolved = None if band is None else abs(change) > band
        out["trend"] = {
            "from_week": first["week"],
            "to_week": last["week"],
            "change_lbs": round(change, 1),
            "noise_band_lbs": None if band is None else round(band, 1),
            "direction": "unknown"
            if resolved is None
            else ("steady" if not resolved else "lower" if change < 0 else "higher"),
        }
        out["trend_status"] = "28-day trend from weekly means of covered weeks"
    return out


def _waist(conn: duckdb.DuckDBPyConnection, today: date) -> dict[str, Any]:
    rows = conn.execute(
        f"SELECT (ts AT TIME ZONE '{LOCAL_TZ}')::DATE, value_num, source FROM measurements "
        "WHERE metric = 'waist_circumference_cm' AND value_num > 0 ORDER BY ts"
    ).fetchall()
    tape = [(d, v / CM_PER_IN) for d, v, s in rows if s == "manual" and d <= today]
    other = sum(1 for _, _, s in rows if s != "manual")
    out: dict[str, Any] = {
        "readings": [{"date": str(d), "inches": round(v, 1)} for d, v in tape[-6:]],
        "consistent_count": len(tape),
        "excluded_other_source": other,
        "trend": None,
        "status": f"needs {MIN_WAIST_READINGS} tape readings at least {MIN_WAIST_SPAN_DAYS} days apart; has {len(tape)}",
    }
    if len(tape) >= MIN_WAIST_READINGS and (tape[-1][0] - tape[0][0]).days >= MIN_WAIST_SPAN_DAYS:
        out["trend"] = {
            "from": str(tape[0][0]),
            "to": str(tape[-1][0]),
            "change_in": round(tape[-1][1] - tape[0][1], 1),
        }
        out["status"] = "same-method tape readings only"
    return out


# ── Decision ────────────────────────────────────────────────────────────────

NEED_MORE = "Need more observations"


def decide(
    strength: dict[str, Any], weight: dict[str, Any], waist: dict[str, Any]
) -> dict[str, Any]:
    """One decision line from the three rows, or 'Need more observations'."""
    decided = strength["held"] + strength["changed"]
    trend = weight["trend"]
    if strength["review"]:
        return {
            "kind": "review",
            "text": f"Review before changing anything: {', '.join(strength['review'])}. Check {REVIEW_FACTORS}. {NOT_A_DIAGNOSIS}",
        }
    if decided < MIN_DECIDED_LIFTS or trend is None or trend["direction"] == "unknown":
        return {"kind": "need_more", "text": NEED_MORE}
    waist_note = "" if waist["trend"] else " Waist is not yet verifiable from consistent readings."
    if strength["changed_lower"] == 0 and trend["direction"] == "lower":
        return {
            "kind": "hold",
            "text": f"Strength held on {strength['held']} of {decided} comparable lifts while weight trended lower. Stay the course.{waist_note}",
        }
    if strength["changed_lower"] == 0:
        weight_phrase = (
            "weight is steady within day-to-day variation"
            if trend["direction"] == "steady"
            else "weight trended higher, beyond day-to-day variation"
        )
        return {
            "kind": "hold",
            "text": f"Strength held and {weight_phrase}. No change is indicated on this evidence.{waist_note}",
        }
    return {"kind": "need_more", "text": NEED_MORE}


def build(conn: duckdb.DuckDBPyConnection, today: date | None = None) -> dict[str, Any]:
    """The cut-review envelope. Rows are computed only in a Performance Cut.

    Args:
        conn: Read connection.
        today: Pacific date; defaults to now.

    Returns:
        The common analytics envelope; ``data.phase`` says whether the section applies.
    """
    from shc.training.autoregulation import current_objective

    now = datetime.now(PT)
    today = today or now.date()
    obj = current_objective(conn)
    env: dict[str, Any] = {
        "as_of": str(today),
        "generated_at": now.isoformat(),
        "status": "descriptive",
        "reasons": [],
        "sources": [],
        "counts": {
            "raw": 0,
            "eligible": 0,
            "excluded_by_reason": {},
            "missing": {},
            "independent_units": 0,
        },
    }
    if obj["phase"] != "cut":
        env["reasons"] = ["The cut review applies only in a Performance Cut."]
        env["data"] = {"phase": obj["phase"], "label": obj["label"], "visible": False}
        return env
    win = _windows(today)
    strength = _strength(conn, win)
    weight = _weight(conn, win, today)
    waist = _waist(conn, today)
    cond = _conditioning(conn, win)
    decision = decide(strength, weight, waist)
    env["status"] = "insufficient" if decision["kind"] == "need_more" else "descriptive"
    env["sources"] = [
        {
            "key": k,
            "first_date": str(win["recent"][0]),
            "last_date": str(win["recent"][-1] + timedelta(days=6)),
            "valid_dates": v,
            "unit": u,
            "definition_version": DEFINITION_VERSION,
        }
        for k, v, u in (
            ("exercise_weekly_e1rm", strength["denominator"] - strength["unknown"], "lifts"),
            ("cardio_sessions", cond["court_weeks_recorded"], "weeks with court"),
            ("body_mass_lb", weight["covered_weeks"], "covered weeks"),
        )
    ]
    env["counts"] = {
        "raw": strength["denominator"],
        "eligible": strength["held"] + strength["changed"],
        "excluded_by_reason": {"unknown": strength["unknown"]},
        "missing": {"weight_weeks": weight["denominator"] - weight["covered_weeks"]},
        "independent_units": strength["denominator"],
    }
    env["data"] = {
        "phase": "cut",
        "label": obj["label"],
        "visible": True,
        "success": "Stable performance during a verified downward weight and waist trend counts as success. "
        "Strength alone does not show that muscle was kept.",
        "strength": strength,
        "conditioning": cond,
        "weight": weight,
        "waist": waist,
        "decision": decision,
        "claims": "performance retention and weight evidence, reported separately; no fat or muscle change is named",
    }
    return env
