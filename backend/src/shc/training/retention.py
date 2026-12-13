"""Cut-phase retention views, shadow only (P2): trailing exposure, progression holds, aerobic room.

Nothing here changes a prescription. ``trailing_exposure`` makes distributed volume visible
(three sets on each of three days is real exposure even though no single day reached the
meaningful-dose threshold), ``cut_progression_shadow`` reports which automatic set additions a
Performance Cut would hold back, and ``aerobic_proposal`` proposes easy low-impact slots around
the court calendar. The existing recovery clock, floors and ceilings are untouched.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from typing import Any

import duckdb

from shc.metrics import MEANINGFUL_DOSE_SETS
from shc.training.execution import exposure_vector

log = logging.getLogger(__name__)

TRAILING_SHORT_DAYS = 3
TRAILING_LONG_DAYS = 7
EASY_AEROBIC_MIN = 30
"""Default length of one proposed easy aerobic slot; a named default, not a prescription."""
LOW_COURT_WEEK_MIN = 120
"""A week with fewer recorded court minutes than this counts as low-court (engineering default)."""
PERF_FLAT_OR_BETTER = 3
"""``perf_score`` 3 is flat, 4-5 improving; 1-2 regressing is never held back."""


def trailing_exposure(conn: duckdb.DuckDBPyConnection, today: date) -> dict[str, dict[str, Any]]:
    """Per-muscle 72 h and 7 d exposure with the last meaningful dose, ending on ``today``.

    ``distributed`` is True when a muscle's 7-day physical sets reach the meaningful-dose
    threshold but no single day did, so the existing per-day recovery clock never fired.
    """
    per_day: dict[date, dict[str, dict[str, Any]]] = {}
    for i in range(TRAILING_LONG_DAYS):
        d = today - timedelta(days=i)
        per_day[d] = exposure_vector(conn, d)
    muscles = sorted({m for v in per_day.values() for m in v})
    out: dict[str, dict[str, Any]] = {}
    for m in muscles:
        rows = {d: v[m] for d, v in per_day.items() if m in v}
        short = [r for d, r in rows.items() if (today - d).days < TRAILING_SHORT_DAYS]
        sets7 = sum(r["physical_sets"] for r in rows.values())
        efforts = [r["effort"] for r in rows.values() if r["effort"] is not None]
        meaningful = [d for d, r in rows.items() if r["physical_sets"] >= MEANINGFUL_DOSE_SETS]
        out[m] = {
            "sets_72h": sum(r["physical_sets"] for r in short),
            "credit_72h": round(sum(r["primary_credit"] + r["secondary_credit"] for r in short), 2),
            "sets_7d": sets7,
            "credit_7d": round(
                sum(r["primary_credit"] + r["secondary_credit"] for r in rows.values()), 2
            ),
            "days_touched_7d": len(rows),
            "effort_7d": round(sum(efforts) / len(efforts), 2) if efforts else None,
            "last_meaningful_dose": str(max(meaningful)) if meaningful else None,
            "distributed": sets7 >= MEANINGFUL_DOSE_SETS and not meaningful,
        }
    return out


def cut_progression_shadow(
    phase: str,
    muscles: list[Any],
    perfs: dict[str, int | None],
    targets: dict[str, Any],
    experiment_muscles: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Which automatic set additions a Performance Cut would hold, and why.

    A set addition is held only when every one of these is true: the phase is ``cut``, the
    action is ``add``, the muscle is not an emphasis muscle, no direct work is owed, last week
    already delivered its maintenance volume, performance is flat or improving, and no active
    experiment targets it. Unknown performance is reported as unknown, never as flat. Build
    mode returns no holds. Floors, ceilings and deloads are not touched.
    """
    holds: list[dict[str, Any]] = []
    unknown: list[str] = []
    if phase != "cut":
        return {"phase": phase, "shadow": True, "holds": holds, "unknown_performance": unknown}
    for m in muscles:
        if m.action != "add" or m.emphasis or m.direct_owed or m.muscle in experiment_muscles:
            continue
        perf = perfs.get(m.muscle)
        if perf is None:
            unknown.append(m.muscle)
            continue
        mv = getattr(targets.get(m.muscle), "mv", None)
        if mv is None or m.baseline_sets < mv or perf < PERF_FLAT_OR_BETTER:
            continue
        holds.append(
            {
                "muscle": m.muscle,
                "from_target": m.target_sets,
                "would_hold_at": max(round(m.baseline_sets), mv),
                "reason": "maintenance volume was delivered and performance is not falling",
            }
        )
    return {"phase": phase, "shadow": True, "holds": holds, "unknown_performance": unknown}


def aerobic_proposal(
    week: list[dict[str, Any]], recorded_court_min: int | None, structured_min: int | None
) -> dict[str, Any]:
    """Proposed easy low-impact aerobic slots from the availability rows, never a mandate.

    Two flexible slots in a low-court week, on days with no fixed court commitment and with
    gym time confirmed or unknown-but-not-unavailable; an optional third only when four or more
    such days exist. A busy court week proposes none and lists what could be dropped. Missing
    court coverage is unknown, never low.
    """
    fixed = [d for d in week if d["court_priority"] == "fixed" and d["court_minutes"]]
    court_planned = sum(d["court_minutes"] or 0 for d in week)
    free = [
        d
        for d in week
        if d["gym_minutes"] != 0
        and not d["court_minutes"]
        and not d["is_past"]
        and d["gym_state"] != "unavailable"
    ]
    unknown_court_days = sum(1 for d in week if d["court_minutes"] is None and not d["is_past"])
    base: dict[str, Any] = {
        "shadow": True,
        "court_days_unknown": unknown_court_days,
        "slot_minutes": EASY_AEROBIC_MIN,
        "planned_court_min": court_planned,
        "recorded_court_min": recorded_court_min,
        "structured_aerobic_min": structured_min,
        "intensity_note": "easy, conversational; no fixed heart-rate zones are inferred",
    }
    if court_planned >= LOW_COURT_WEEK_MIN or fixed:
        return {
            **base,
            "kind": "busy_court_week",
            "slots": [],
            "can_drop": ["optional aerobic slots", "core and optional lift work"],
            "reason": "a fixed court commitment protects its surrounding schedule",
        }
    picks = [d["date"] for d in free[:2]]
    optional = [free[3]["date"]] if len(free) >= 4 else []
    return {
        **base,
        "kind": "low_court_week",
        "slots": [{"date": d, "optional": False} for d in picks]
        + [{"date": d, "optional": True} for d in optional],
        "reason": "low court load this week leaves room for two easy slots",
    }
