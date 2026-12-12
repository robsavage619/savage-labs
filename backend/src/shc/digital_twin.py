"""Digital Twin: arithmetic comparison of 1-12 week schedules, descriptive analogues, and a
locked forecast tier.

Tier A is time accounting (reusing the Package 11 validators). Tier B only describes
complete past weeks. Tier C is blocked: no scenario-dependent physiological number is
produced, no recursive prediction, no effect, gain or injury estimate. Today's DailyState is
never projected into a future week, so readiness for any future day is unknown. Nothing is
written, sent to Hevy, or fed to the planner, experiments or notifications.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from statistics import median, quantiles
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
from pydantic import BaseModel, Field

from shc import periods, schedules, shadow

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
MAX_HORIZON = 12
MAX_ALTERNATIVES = 2
MIN_ANALOGUE_WEEKS = 8
HISTORY_WEEKS = 104
DEFINITION_VERSION = 1
KINDS = tuple(schedules._KIND_AXIS)


class TwinInputError(ValueError):
    """The request is ambiguous or changes a locked commitment; the route maps it to 422."""


class WeekIn(BaseModel):
    available_minutes: list[int] = Field(min_length=7, max_length=7)
    locked_minutes: list[int] = Field(min_length=7, max_length=7)
    optional_slots: list[schedules.SlotIn] = Field(
        default_factory=list, max_length=schedules.MAX_SLOTS
    )
    selected_slot_ids: list[str] = Field(default_factory=list, max_length=schedules.MAX_SLOTS)


class OverrideIn(BaseModel):
    week: int = Field(ge=1, le=MAX_HORIZON)
    replacement: WeekIn


class ArmIn(BaseModel):
    label: str = Field(min_length=1, max_length=60)
    week: WeekIn
    overrides: list[OverrideIn] = Field(default_factory=list, max_length=MAX_HORIZON)


class TwinPreviewIn(BaseModel):
    week_start: date
    horizon_weeks: int = Field(ge=1, le=MAX_HORIZON)
    baseline: ArmIn
    alternatives: list[ArmIn] = Field(default_factory=list, max_length=MAX_ALTERNATIVES)


def _arm_weeks(arm: ArmIn, horizon: int) -> list[WeekIn]:
    """One WeekIn per horizon week: the repeated week, with explicit replacements applied."""
    weeks = [arm.week] * horizon
    seen: set[int] = set()
    for o in arm.overrides:
        if o.week > horizon:
            raise TwinInputError(f"{arm.label}: override week {o.week} is beyond the horizon")
        if o.week in seen:
            raise TwinInputError(f"{arm.label}: ambiguous, week {o.week} is overridden twice")
        seen.add(o.week)
        weeks[o.week - 1] = o.replacement
    return weeks


def _check_week(w: WeekIn, label: str, idx: int, start: date) -> schedules.SchedulePreviewIn:
    """Reuse the Package 11 validation for one week; its errors name the day and deficit."""
    req = schedules.SchedulePreviewIn(
        week_start=start,
        available_minutes=w.available_minutes,
        locked_minutes=w.locked_minutes,
        optional_slots=w.optional_slots,
    )
    try:
        schedules._validate(req)
    except schedules.ScheduleInputError as exc:
        raise TwinInputError(f"{label} week {idx}: {exc}") from exc
    ids = {s.id for s in w.optional_slots}
    unknown = [i for i in w.selected_slot_ids if i not in ids]
    if unknown or len(set(w.selected_slot_ids)) != len(w.selected_slot_ids):
        raise TwinInputError(f"{label} week {idx}: selected slots unknown or repeated: {unknown}")
    return req


def _week_totals(w: WeekIn) -> dict[str, Any]:
    chosen = [s for s in w.optional_slots if s.id in set(w.selected_slot_ids)]
    residual = [a - k for a, k in zip(w.available_minutes, w.locked_minutes, strict=True)]
    per_day = [0] * 7
    for s in chosen:
        per_day[s.day] += s.minutes
    deficits = [
        {
            "day": d,
            "needed": per_day[d],
            "residual": residual[d],
            "deficit": per_day[d] - residual[d],
        }
        for d in range(7)
        if per_day[d] > residual[d]
    ]
    selected = sum(per_day)
    by_kind = dict.fromkeys(KINDS, 0)
    for s in chosen:
        by_kind[s.kind] += s.minutes
    return {
        "feasible": not deficits,
        "committed_minutes": sum(w.locked_minutes),
        "residual_minutes": sum(residual),
        "selected_minutes": selected,
        "free_minutes": sum(residual) - selected,
        # Aggregate shortfall: what the week would need beyond its whole residual budget.
        "shortfall_minutes": max(0, selected - sum(residual)),
        "binding_days": deficits,
        "minutes_by_kind": by_kind,
        "sessions": len(chosen),
        "lift_days": sorted({s.day for s in chosen if s.kind == "lift"}),
        "court_days": sorted({s.day for s in chosen if s.kind == "court"}),
        "court_minutes": by_kind["court"],
    }


def _pairs(a_lift: list[int], a_court: list[int], b_lift: list[int], b_court: list[int]) -> int:
    """Court/lift adjacent-day pairs inside a week, plus the Sunday to Monday join."""
    n = sum(1 for c in a_court for lf in a_lift if abs(c - lf) == 1)
    return n + (6 in a_court and 0 in b_lift) + (6 in a_lift and 0 in b_court)


def evaluate_arm(arm: ArmIn, horizon: int, start: date) -> dict[str, Any]:
    """Weekly totals and horizon sums. One unavailable week withholds every total."""
    weeks = _arm_weeks(arm, horizon)
    rows = []
    for i, w in enumerate(weeks, start=1):
        _check_week(w, arm.label, i, start + timedelta(days=7 * (i - 1)))
        rows.append(
            {"week": i, "start": str(start + timedelta(days=7 * (i - 1)))} | _week_totals(w)
        )
    bad = [r for r in rows if not r["feasible"]]
    out: dict[str, Any] = {
        "label": arm.label,
        "weeks": rows,
        "unavailable_weeks": [r["week"] for r in bad],
        "totals": None,
        "shortfall_per_week": sorted(
            {r["shortfall_minutes"] for r in bad if r["shortfall_minutes"]}
        ),
        "reason": None,
    }
    if bad:
        first = bad[0]
        out["reason"] = (
            f"week {first['week']} does not fit its budget (binding day "
            f"{first['binding_days'][0]['day']}, deficit {first['binding_days'][0]['deficit']} min); "
            f"{len(bad)} of {len(rows)} weeks unavailable, so no complete total is shown"
        )
        return out
    adjacency = sum(
        _pairs(a["lift_days"], a["court_days"], b["lift_days"], b["court_days"])
        for a, b in zip(rows, rows[1:] + [{"lift_days": [], "court_days": []}], strict=True)
    )
    out["totals"] = {
        "committed_minutes": sum(r["committed_minutes"] for r in rows),
        "selected_minutes": sum(r["selected_minutes"] for r in rows),
        "free_minutes": sum(r["free_minutes"] for r in rows),
        "sessions": sum(r["sessions"] for r in rows),
        "lift_days": sum(len(r["lift_days"]) for r in rows),
        "court_minutes": sum(r["court_minutes"] for r in rows),
        "adjacent_court_lift_pairs": adjacency,
        "minutes_by_kind": {k: sum(r["minutes_by_kind"][k] for r in rows) for k in KINDS},
    }
    return out


def _locked_equal(base: ArmIn, alt: ArmIn, horizon: int) -> None:
    for i, (b, a) in enumerate(
        zip(_arm_weeks(base, horizon), _arm_weeks(alt, horizon), strict=True), 1
    ):
        if b.locked_minutes != a.locked_minutes:
            raise TwinInputError(f"{alt.label} changes locked commitments in week {i}")


def delta(base: dict[str, Any], alt: dict[str, Any]) -> dict[str, Any] | None:
    """Alternative minus baseline for every total; None unless both arms are complete."""
    if base["totals"] is None or alt["totals"] is None:
        return None
    out: dict[str, Any] = {
        k: alt["totals"][k] - base["totals"][k]
        for k in ("committed_minutes", "selected_minutes", "free_minutes", "sessions", "lift_days",
                  "court_minutes", "adjacent_court_lift_pairs")
    }  # fmt: skip
    out["minutes_by_kind"] = {
        k: alt["totals"]["minutes_by_kind"][k] - base["totals"]["minutes_by_kind"][k] for k in KINDS
    }
    return out


def _history(conn: duckdb.DuckDBPyConnection, today: date) -> list[dict[str, Any]]:
    """Complete past weeks: lifting days, verified completion and valid-morning HRV."""
    end = periods.last_complete_monday(today)
    starts = periods.mondays(end - timedelta(days=7 * (HISTORY_WEEKS - 1)), HISTORY_WEEKS)
    specs = {k: periods.SPECS[k] for k in ("lifting_days", "completion_verified_pct", "hrv_ms")}
    data = {k: periods.load(conn, s, None, today) for k, s in specs.items()}
    out = []
    for s in starts:
        rows = {k: periods.week_row(specs[k], data[k], s) for k in specs}
        out.append(
            {
                "start": s,
                "lift_days": rows["lifting_days"]["value"],
                "lift_ok": rows["lifting_days"]["qualified"],
                "era": rows["hrv_ms"]["era"],
                "completion": rows["completion_verified_pct"]["value"],
                "hrv": rows["hrv_ms"]["value"],
            }
        )
    return out


def _spread(vals: list[float]) -> dict[str, Any]:
    q = quantiles(vals, n=4, method="inclusive") if len(vals) >= 2 else [vals[0]] * 3
    return {"median": round(median(vals), 2), "q1": round(q[0], 2), "q3": round(q[2], 2)}


def analogues(history: list[dict[str, Any]], lift_days: int) -> dict[str, Any]:
    """Descriptive summary of past weeks with the same logged lifting-day count.

    Court minutes are not matched: the activity feed has no verified day-level coverage.
    The spread shown is the range of past weeks, never a prediction interval.
    """
    usable = [h for h in history if h["lift_ok"] and h["era"]]
    observed = sorted({int(h["lift_days"]) for h in usable})
    base: dict[str, Any] = {
        "lift_days": lift_days,
        "matched_on": ["logged lifting days"],
        "not_matched": [
            "court minutes (feed coverage unverified)",
            "sleep opportunity",
            "travel",
            "schedule intent: past activity was logged, the plan is intended",
        ],
        "weeks": 0,
        "date_range": None,
        "outcomes": {},
        "reason": None,
    }
    if not observed or not observed[0] <= lift_days <= observed[-1]:
        return base | {"reason": f"{lift_days} lifting days is outside the observed support"}
    era = usable[-1]["era"]  # the current measurement era
    match = [h for h in usable if int(h["lift_days"]) == lift_days and h["era"] == era]
    base["weeks"] = len(match)
    if match:
        base["date_range"] = [str(match[0]["start"]), str(match[-1]["start"])]
    base["era"] = era
    for key, label in (("completion", "verified completion"), ("hrv", "valid morning HRV")):
        vals = [h[key] for h in match if h[key] is not None]
        if len(vals) < MIN_ANALOGUE_WEEKS:
            base["outcomes"][key] = {
                "label": label,
                "weeks": len(vals),
                "summary": None,
                "reason": f"needs >= {MIN_ANALOGUE_WEEKS} separate eligible weeks, has {len(vals)}",
            }
        else:
            base["outcomes"][key] = {
                "label": label,
                "weeks": len(vals),
                "summary": _spread(vals) | {"note": "spread of past weeks, not a prediction"},
                "reason": None,
            }
    return base


TIER_C_REQUIREMENTS = (
    "a prospectively validated model of this exact outcome at this horizon",
    "inputs available at decision time",
    "two disjoint predeclared reviews beating simple baselines, with uncertainty",
    "an untouched calibration sample with documented interval coverage",
    "a signed-off minimum material improvement",
    "for a causal 'what if I change X': a supported intervention design, adherence, "
    "carryover review and independent replication",
)


def _history_source(hist: list[dict[str, Any]]) -> dict[str, Any]:
    """Source entry for the Tier B weeks; zero valid dates when no history was read."""
    ok = [h["start"] for h in hist if h["lift_ok"]]
    return {
        "key": "history_weeks",
        "first_date": str(min(ok)) if ok else None,
        "last_date": str(max(ok)) if ok else None,
        "valid_dates": len(ok),
        "unit": "weeks",
        "definition_version": DEFINITION_VERSION,
    }


def tier_c(conn: duckdb.DuckDBPyConnection | None, today: date) -> dict[str, Any]:
    """Always blocked. The Shadow Coach ledger is shown only as why the gate stays shut."""
    ledger: dict[str, Any] = {"available": False}
    if conn is not None:
        try:
            s = shadow.score(conn, "completion_verified_pct", 90, today)
            ledger = {
                "available": True,
                "status": s.get("status"),
                "coverage": {
                    "issued": s["counts"]["raw"],
                    "paired": s["counts"]["eligible"],
                },
                "horizon": "next morning only, not a multi-week scenario",
            }
        except (duckdb.Error, ValueError, KeyError) as exc:
            log.warning("shadow ledger unavailable: %s", exc)
    return {
        "status": "blocked",
        "forecast": None,
        "effect": None,
        "reasons": [
            "no scenario-dependent forecast has passed review at this horizon",
            "a morning forecast does not qualify a multi-week model",
        ],
        "missing_requirements": list(TIER_C_REQUIREMENTS),
        "shadow_ledger": ledger,
    }


ASSUMPTIONS = (
    "Each arm repeats its week unless an explicit per-week replacement is given.",
    "Minutes are a discretionary budget; clock-time collisions are not checked.",
    "Locked commitments are identical across arms.",
    "Future sessions are provisional and must pass day-of validation.",
    "Nothing is estimated for muscle, injury, recovery or sleep actually achieved.",
)


def build(
    request: TwinPreviewIn | dict[str, Any],
    conn: duckdb.DuckDBPyConnection | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Compare a baseline with up to two alternatives over 1-12 weeks. Read-only.

    Raises:
        TwinInputError: Week is not a Monday, an override is ambiguous, a week or selection
            is invalid, or an alternative changes locked commitments.
    """
    req = request if isinstance(request, TwinPreviewIn) else TwinPreviewIn.model_validate(request)
    today = today or periods.pacific_today()
    if req.week_start.weekday() != 0:
        raise TwinInputError(f"week_start {req.week_start} is not a Monday")
    labels = [req.baseline.label, *(a.label for a in req.alternatives)]
    if len(set(labels)) != len(labels):
        raise TwinInputError("arm labels must be unique")
    for alt in req.alternatives:
        _locked_equal(req.baseline, alt, req.horizon_weeks)
    base = evaluate_arm(req.baseline, req.horizon_weeks, req.week_start)
    alts = [evaluate_arm(a, req.horizon_weeks, req.week_start) for a in req.alternatives]
    for a in alts:
        a["delta_vs_baseline"] = delta(base, a)

    hist = _history(conn, today) if conn is not None else []
    for arm in [base, *alts]:
        sigs = sorted({len(r["lift_days"]) for r in arm["weeks"]})
        arm["analogues"] = [analogues(hist, n) for n in sigs] if hist else []
        arm["readiness"] = {
            "status": "unknown",
            "note": "future readiness cannot be known; today's state is not projected forward",
        }

    reasons = [r for r in (base["reason"], *(a["reason"] for a in alts)) if r]
    status = "insufficient" if base["totals"] is None else "descriptive"
    now = datetime.now(PT)
    return {
        "as_of": str(today),
        "generated_at": now.isoformat(),
        "status": status,
        "reasons": reasons,
        "sources": [
            _history_source(hist),
            {
                "key": "request",
                "first_date": str(req.week_start),
                "last_date": str(req.week_start + timedelta(days=7 * req.horizon_weeks - 1)),
                "valid_dates": 7 * req.horizon_weeks,
                "unit": "minutes",
                "definition_version": DEFINITION_VERSION,
            },
        ],
        "counts": {
            "raw": req.horizon_weeks * (1 + len(alts)),
            "eligible": sum(len(a["weeks"]) - len(a["unavailable_weeks"]) for a in [base, *alts]),
            "excluded_by_reason": {
                "week_over_budget": sum(len(a["unavailable_weeks"]) for a in [base, *alts])
            },
            "missing": {"history_weeks": 0 if hist else HISTORY_WEEKS},
            "independent_units": req.horizon_weeks,
        },
        "data": {
            "horizon_weeks": req.horizon_weeks,
            "week_start": str(req.week_start),
            "assumptions": list(ASSUMPTIONS),
            "baseline": base,
            "alternatives": alts,
            "tier_c": tier_c(conn, today),
            "findings_used": [],
            "claims": "time accounting and descriptive history only; nothing is a prediction",
        },
    }
