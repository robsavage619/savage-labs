"""Seven-day schedule decision on top of training availability (P2, shadow mode).

``decide`` is pure: it reads an immutable :class:`Inputs` and returns one schedule object
with a reason on every day. ``build`` gathers those inputs from the database, once per
request. Nothing here writes, pushes to Hevy, changes a phase, relaxes a gate or posts a
plan; the result is a preview the screen can show beside the live engine.

Rules, in the order they apply:

1. Seven local days from D, split at Monday. Each ISO week is reconciled on its own: this
   week's remaining volume is never spent on next week's slots, a missed set never carries
   over, and next week's targets are provisional.
2. Hard exclusions before any ranking: a day Rob marked unavailable, a day already trained,
   today's gates (reused from ``session_design._region_gated``), the 48 h rule between
   sessions that load the same region, and session capacity. Readiness is unknown for the
   future, so future slots are provisional and no gate is inferred for them.
3. Foundational sessions: up to three per week side, confirmed slots first, then slots the
   observed training weekdays make likely. A fourth slot is optional and only offered when
   three leave an owed region short. Unknown days are never invented into slots.
4. A full-body day needs both regions legal that day; otherwise a regional template or rest.
5. Ranking is lexicographic, no point weights: held benchmark anchors kept, then priority
   shortfall, other shortfall, court adjacency, changes to an existing accepted plan,
   rotation order, canonical ids.
"""

from __future__ import annotations

import itertools
import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc.periods import monday_of, pacific_today
from shc.training.session_order import DEFAULT_SESSION_MIN, session_sets

log = logging.getLogger(__name__)

SCHEDULE_VERSION = 2
MIN_USEFUL_MIN = 20
"""Below this a gym window holds no validated session; the day is reported, not filled."""
SHORT_SESSION_MIN = 45
"""Under this the session is a shortened variant, flagged as not yet separately validated."""
FOUNDATIONAL = 3
REGIONS = ("upper", "lower")
_TOUCHES = {"upper": {"upper"}, "lower": {"lower"}, "full": {"upper", "lower"}}
_ROTATION = ("Upper-A", "Lower-A", "Full Body")


@dataclass(frozen=True)
class Inputs:
    """Everything the decision reads, gathered once."""

    today: date
    days: tuple[dict[str, Any], ...]
    owed: dict[date, dict[str, dict[str, int]]]
    observed_weekdays: frozenset[int] = frozenset()
    gates_today: dict[str, Any] = field(default_factory=dict)
    logged_today: bool = False
    last_trained: tuple[date, frozenset[str]] | None = None
    existing_plans: dict[date, str] = field(default_factory=dict)
    held_anchor_days: frozenset[str] = frozenset()
    trial_holds: tuple[tuple[str, str, str], ...] = ()


def _region_gated(region: str, gates: dict[str, Any]) -> bool:
    from shc.training.session_design import _region_gated as gated

    return gated(region, gates)


def _slot(day: dict[str, Any], inp: Inputs) -> dict[str, Any]:
    """Classify one day: usable or not, how sure, how long, and why."""
    d = date.fromisoformat(day["date"])
    gym = day["gym_minutes"]
    base: dict[str, Any] = {"date": d, "usable": False, "kind": None, "minutes": None}
    if d < inp.today:
        return {**base, "reason": "past"}
    if gym == 0:
        return {**base, "reason": "Rob marked this day unavailable"}
    if d == inp.today and inp.logged_today:
        return {**base, "reason": "already trained today"}
    if d == inp.today and inp.gates_today.get("max_intensity") == "rest":
        return {**base, "reason": "today's gate is rest"}
    if gym is not None:
        kind, why = "confirmed", f"Rob confirmed {gym} min"
    elif d == inp.today:
        kind, why = "likely", "today's session was requested and gym time is not set"
    elif d.weekday() in inp.observed_weekdays:
        kind, why = "likely", "gym time unknown; this is a weekday you usually train (tentative)"
    else:
        reason = "gym time unknown and not a usual training weekday: no session assumed"
        return {**base, "reason": reason}
    minutes = gym if gym is not None else None
    if minutes is not None and minutes < MIN_USEFUL_MIN:
        return {**base, "reason": f"{minutes} min is too short for a validated session"}
    return {
        **base,
        "usable": True,
        "kind": kind,
        "minutes": minutes,
        "minutes_source": "given" if gym is not None else "default",
        "reason": why,
    }


def _templates(n: int, owed_regions: set[str]) -> list[tuple[tuple[str, str, str | None], ...]]:
    """Candidate (key, region, focus) lists for ``n`` sessions in a week side."""
    both = owed_regions >= set(REGIONS)
    if n == 1:
        if both:
            return [(("Full Body", "full", None),)]
        r = next(iter(owed_regions), "upper")
        return [((f"{r.capitalize()}-A", r, None),)]
    if n == 2:
        if both:
            return [
                (("Full Body", "full", "upper-led"), ("Full Body", "full", "lower-led")),
                (("Upper-A", "upper", None), ("Lower-A", "lower", None)),
            ]
        r = next(iter(owed_regions), "upper")
        return [((f"{r.capitalize()}-A", r, None), (f"{r.capitalize()}-B", r, None))]
    return [(("Upper-A", "upper", None), ("Lower-A", "lower", None), ("Full Body", "full", None))]


def _legal(
    slot: dict[str, Any], region: str, inp: Inputs, prev: tuple[date, set[str]] | None
) -> str | None:
    """None when the region is legal on this slot, else the hard-exclusion reason."""
    d = slot["date"]
    if d == inp.today and _region_gated(region, inp.gates_today):
        return f"{region} work is gated today"
    if prev is not None and (d - prev[0]).days <= 1 and prev[1] & _TOUCHES[region]:
        shared = " and ".join(sorted(prev[1] & _TOUCHES[region]))
        return f"{shared} was trained {prev[0]}: 48 h between sessions for the same region"
    return None


def _capacity(sessions: list[dict[str, Any]], owed: dict[str, dict[str, int]]) -> dict[str, int]:
    """Credited-set shortfalls after filling owed volume, priority first."""
    short = {"priority": 0, "other": 0}
    room = {r: 0 for r in REGIONS}
    for s in sessions:
        cap = session_sets(s["minutes"])
        if s["region"] == "full":
            for r in REGIONS:
                room[r] += cap // 2
        else:
            room[s["region"]] += cap
    for r in REGIONS:
        o = owed.get(r, {"priority": 0, "other": 0})
        p_left = max(0, o["priority"] - room[r])
        room[r] = max(0, room[r] - o["priority"])
        short["priority"] += p_left
        short["other"] += max(0, o["other"] - room[r])
    return short


def _adjacency(sessions: list[dict[str, Any]], days: dict[date, dict[str, Any]]) -> int:
    """Demanding lower work on a fixed court day or the day before one (a preference only)."""
    n = 0
    for s in sessions:
        if s["region"] not in ("lower", "full"):
            continue
        for d in (s["date"], s["date"] + timedelta(days=1)):
            row = days.get(d)
            if row and row["court_minutes"] and row["court_priority"] == "fixed":
                n += 1
    return n


TRIAL_HOLD_PER_WEEK = 2
"""An active per-session study keeps its outcome lift in place twice a week (selflab)."""


def _covered(sessions: list[dict[str, Any]], region: str) -> int:
    return sum(1 for s in sessions if region in _TOUCHES[s["region"]])


def _protocol_misses(sessions: list[dict[str, Any]], inp: Inputs) -> int:
    """Occurrences an active trial still needs that this side's sessions cannot supply."""
    return sum(
        max(0, min(TRIAL_HOLD_PER_WEEK, len(sessions)) - _covered(sessions, region))
        for _, _, region in inp.trial_holds
    )


def _protocol_alerts(
    sessions: list[dict[str, Any]], usable: int, inp: Inputs, wk: date
) -> list[dict[str, Any]]:
    """Protocol alerts for a trial the schedule cannot serve; the trial is never modified."""
    out = []
    for slug, exercise, region in inp.trial_holds:
        need = TRIAL_HOLD_PER_WEEK
        got = _covered(sessions, region)
        if got < need:
            out.append(
                {
                    "week_start": str(wk),
                    "slug": slug,
                    "exercise": exercise,
                    "needed": need,
                    "scheduled": got,
                    "usable_slots": usable,
                    "message": f"Protocol alert: {slug} needs {exercise} {need}x this week "
                    f"and the schedule has {got}. The trial is unchanged; add a slot or end the study.",
                }
            )
    return out


def _rank(
    sessions: list[dict[str, Any]],
    owed: dict[str, dict[str, int]],
    inp: Inputs,
    days: dict[date, dict[str, Any]],
) -> tuple[Any, ...]:
    keys = {s["key"] for s in sessions}
    short = _capacity(sessions, owed)
    changes = sum(1 for s in sessions if inp.existing_plans.get(s["date"], s["key"]) != s["key"])
    order = [s["key"] for s in sorted(sessions, key=lambda s: s["date"]) if s["key"] in _ROTATION]
    pos = [_ROTATION.index(k) for k in order]
    return (
        _protocol_misses(sessions, inp),
        len(inp.held_anchor_days - keys) if len(sessions) >= len(inp.held_anchor_days) else 0,
        short["priority"],
        short["other"],
        _adjacency(sessions, days),
        changes,
        sum(1 for a, b in itertools.pairwise(pos) if b < a),
        tuple((str(s["date"]), s["key"], s["focus"] or "") for s in sessions),
    )


def _side(
    slots: list[dict[str, Any]],
    owed: dict[str, dict[str, int]],
    inp: Inputs,
    days: dict[date, dict[str, Any]],
    *,
    confirmed_only: bool,
) -> dict[str, Any]:
    """Best foundational schedule for one ISO-week side, plus any optional slot."""
    usable = [s for s in slots if s["usable"] and (s["kind"] == "confirmed" or not confirmed_only)]
    owed_regions = {
        r
        for r in REGIONS
        if owed.get(r, {}).get("priority", 0) + owed.get(r, {}).get("other", 0) > 0
    }
    if not usable:
        return {"sessions": [], "optional": None, "rank": None, "why": "no usable slot"}
    if not owed_regions:
        return {"sessions": [], "optional": None, "rank": None, "why": "week target already met"}
    # Confirmed slots first: take every confirmed one before a likely one fills the count.
    pool = sorted(usable, key=lambda s: (s["kind"] != "confirmed", s["date"]))
    best: tuple[Any, ...] | None = None
    best_sessions: list[dict[str, Any]] = []
    # Fewer sessions beat none: step down when the spacing rule rejects every layout at ``n``.
    for n in range(min(FOUNDATIONAL, len(usable)), 0, -1):
        for combo in itertools.combinations(sorted(pool, key=lambda s: s["date"]), n):
            if sum(s["kind"] == "confirmed" for s in combo) < min(
                n, sum(s["kind"] == "confirmed" for s in usable)
            ):
                continue
            for tmpl in _templates(n, owed_regions):
                for perm in set(itertools.permutations(tmpl)):
                    sessions: list[dict[str, Any]] = []
                    prev: tuple[date, set[str]] | None = (
                        (inp.last_trained[0], set(inp.last_trained[1]))
                        if inp.last_trained
                        else None
                    )
                    ok = True
                    for slot, (key, region, focus) in zip(combo, perm, strict=True):
                        if _legal(slot, region, inp, prev) is not None:
                            ok = False
                            break
                        sessions.append({**slot, "key": key, "region": region, "focus": focus})
                        prev = (slot["date"], set(_TOUCHES[region]))
                    if not ok:
                        continue
                    rank = _rank(sessions, owed, inp, days)
                    if best is None or rank < best:
                        best, best_sessions = rank, sessions
        if best is not None:
            break
    if best is None:
        return {"sessions": [], "optional": None, "rank": None, "why": "no legal assignment"}
    optional = None
    if _capacity(best_sessions, owed)["priority"] + _capacity(best_sessions, owed)["other"] > 0:
        taken = {s["date"] for s in best_sessions}
        for slot in sorted(usable, key=lambda s: s["date"]):
            if slot["date"] in taken:
                continue
            region = max(REGIONS, key=lambda r: sum(owed.get(r, {}).values()))
            ordered = sorted([*best_sessions], key=lambda s: s["date"])
            before = [s for s in ordered if s["date"] < slot["date"]]
            prev = (before[-1]["date"], set(_TOUCHES[before[-1]["region"]])) if before else None
            after = [s for s in ordered if s["date"] > slot["date"]]
            clash = any(
                (s["date"] - slot["date"]).days <= 1 and _TOUCHES[s["region"]] & _TOUCHES[region]
                for s in after
            )
            if _legal(slot, region, inp, prev) is None and not clash:
                optional = {
                    **slot,
                    "key": f"{region.capitalize()}-B",
                    "region": region,
                    "focus": None,
                }
                break
    return {"sessions": best_sessions, "optional": optional, "rank": best, "why": "ok"}


def decide(inp: Inputs) -> dict[str, Any]:
    """Pure seven-day schedule for ``inp``; deterministic for identical inputs."""
    days = {date.fromisoformat(d["date"]): d for d in inp.days}
    slots = [_slot(d, inp) for d in inp.days]
    sides: dict[date, list[dict[str, Any]]] = {}
    for s in slots:
        sides.setdefault(monday_of(s["date"]), []).append(s)
    picked: dict[date, dict[str, Any]] = {}
    alternatives: list[dict[str, Any]] = []
    constraints: list[str] = []
    protocol_alerts: list[dict[str, Any]] = []
    for wk, wslots in sorted(sides.items()):
        owed = inp.owed.get(wk, {})
        full = _side(wslots, owed, inp, days, confirmed_only=False)
        conf = _side(wslots, owed, inp, days, confirmed_only=True)
        picked[wk] = full
        protocol_alerts += _protocol_alerts(
            full["sessions"], sum(1 for s in wslots if s["usable"]), inp, wk
        )
        sig = lambda r: [(str(s["date"]), s["key"], s["focus"]) for s in r["sessions"]]  # noqa: E731
        if sig(full) != sig(conf):
            alternatives.append(
                {
                    "week_start": str(wk),
                    "label": "if only confirmed slots hold",
                    "sessions": [
                        {"date": str(d), "session_day": k, "focus": f} for d, k, f in sig(conf)
                    ],
                }
            )
        if not full["sessions"]:
            constraints.append(f"week of {wk}: {full['why']}")
    out_days = []
    for d in inp.days:
        dt = date.fromisoformat(d["date"])
        slot = next(s for s in slots if s["date"] == dt)
        wk = monday_of(dt)
        sess = next((s for s in picked[wk]["sessions"] if s["date"] == dt), None)
        opt = picked[wk]["optional"]
        is_opt = bool(opt and opt["date"] == dt)
        sess = sess or (opt if is_opt else None)
        reasons = [slot["reason"]]
        row: dict[str, Any] = {
            "date": d["date"],
            "weekday": d["weekday"],
            "week_starts": d["week_starts"],
            "availability": d["status"],
            "slot": slot["kind"]
            if slot["usable"]
            else ("unavailable" if d["gym_minutes"] == 0 else "none"),
            "court_minutes": d["court_minutes"],
            "court_priority": d["court_priority"],
            "locked_events": d["locked_events"],
            "session": None,
            "provisional": dt != inp.today or slot["kind"] != "confirmed",
        }
        if sess:
            minutes = sess["minutes"]
            short = minutes is not None and minutes < SHORT_SESSION_MIN
            row["session"] = {
                "session_day": sess["key"],
                "region": sess["region"],
                "focus": sess["focus"],
                "optional": is_opt,
                "minutes": minutes if minutes is not None else DEFAULT_SESSION_MIN,
                "minutes_source": sess["minutes_source"],
                "set_capacity": session_sets(minutes),
                "variant": "shortened" if short else "standard",
                "variant_validated": not short,
            }
            reasons.append(
                "optional extra slot: the foundational sessions leave an owed region short"
                if is_opt
                else f"{sess['key']}: best feasible coverage for this week's remaining volume"
            )
            if row["court_priority"] == "fixed" and sess["region"] in ("lower", "full"):
                reasons.append("lower work sits on or before a fixed court day (preference only)")
            if short:
                reasons.append("short window: shortened variant, not yet separately validated")
        elif slot["usable"]:
            left = _capacity(picked[wk]["sessions"], inp.owed.get(wk, {}))
            if left["priority"] + left["other"] == 0:
                reasons.append("slot kept free: this week's volume is covered without it")
            elif picked[wk]["sessions"]:
                reasons.append("slot kept free: the placed sessions leave sets owed this week")
            else:
                reasons.append(f"no session placed, sets still owed: {picked[wk]['why']}")
        row["reasons"] = reasons
        out_days.append(row)
    unplaceable: list[dict[str, Any]] = []
    for wk, res in picked.items():
        owed = inp.owed.get(wk, {})
        if not res["sessions"]:
            for r in REGIONS:
                tot = sum(owed.get(r, {}).values())
                if tot > 0:
                    unplaceable.append({"week_start": str(wk), "region": r, "owed_sets": tot})
            continue
        short = _capacity(res["sessions"], owed)
        if short["priority"] + short["other"] > 0:
            unplaceable.append({"week_start": str(wk), "shortfall_sets": short})
    return {
        "version": SCHEDULE_VERSION,
        "shadow": True,
        "days": out_days,
        "alternatives": alternatives,
        "unplaceable": unplaceable,
        "constraints": constraints,
        "protocol_alerts": protocol_alerts,
        "recovery_option": "rest or Active Recovery; no workout is fabricated for a day with no legal slot",
        "targets_provisional_after": str(monday_of(inp.today) + timedelta(days=7)),
    }


def _trial_lifts(conn: duckdb.DuckDBPyConnection) -> list[tuple[str, str]]:
    """(slug, outcome lift) of active per-session studies, whose lift must stay in place."""
    from shc.selflab import _outcome_exercise

    out = []
    for slug, metric in conn.execute(
        "SELECT slug, outcome_metric FROM experiments "
        "WHERE status = 'active' AND design = 'randomized_per_session'"
    ).fetchall():
        ex = _outcome_exercise(metric)
        if ex:
            out.append((str(slug), ex))
    return out


def _region_of(muscles: set[str]) -> str | None:
    from shc.metrics import MUSCLE_TO_GROUP

    groups = {MUSCLE_TO_GROUP.get(m) for m in muscles}
    if "legs" in groups:
        return "lower"
    return "upper" if groups & {"push", "pull"} else None


def _owed(rx: Any) -> dict[str, dict[str, int]]:
    from shc.metrics import MUSCLE_TO_GROUP

    out = {r: {"priority": 0, "other": 0} for r in REGIONS}
    for m in rx.muscles:
        group = MUSCLE_TO_GROUP.get(m.muscle)
        region = "lower" if group == "legs" else "upper" if group in ("push", "pull") else None
        rem = max(m.target_sets - round(m.current_sets), m.direct_owed)
        if region is None or rem <= 0:
            continue
        pri = min(rem, max(m.direct_owed, rem if m.emphasis else 0))
        out[region]["priority"] += pri
        out[region]["other"] += rem - pri
    return out


def build(
    conn: duckdb.DuckDBPyConnection, week: dict[str, Any], now: datetime | None = None
) -> dict[str, Any]:
    """Gather inputs for ``week`` (a ``training_availability.week`` result) and decide."""
    from shc.ai.workout_planner import _workout_logged_today
    from shc.metrics import compute_daily_state
    from shc.training.autoregulation import observed_split, weekly_prescription
    from shc.training.mesocycle import active_mesocycle
    from shc.training.session_design import _last_logged, executed_days

    today = pacific_today(now)
    dates = [date.fromisoformat(d["date"]) for d in week["days"]]
    owed: dict[date, dict[str, dict[str, int]]] = {}
    for wk in sorted({monday_of(d) for d in dates}):
        planning = max(today, wk) if wk >= monday_of(today) else today
        owed[wk] = _owed(weekly_prescription(conn, planning_date=planning))
    names = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}
    observed = frozenset(names[s["weekday"]] for s in observed_split(conn, today))
    gates = compute_daily_state(conn).get("gates", {})
    meso = active_mesocycle(conn, today)
    held = frozenset(
        day
        for d, day, name, _ in executed_days(conn, today)
        if name and (meso is None or d >= meso.started_on)
    )
    plans = {
        r[0]: str(json.loads(r[1]).get("session_day") or "")
        for r in conn.execute(
            "SELECT date, plan_json FROM workout_plans WHERE date >= ? AND date <= ?",
            [today, dates[-1]],
        ).fetchall()
    }
    holds = []
    try:
        for slug, exercise in _trial_lifts(conn):
            prim = conn.execute(
                "SELECT muscle FROM exercise_muscle WHERE exercise_name = ? AND role = 'primary'",
                [exercise],
            ).fetchall()
            region = _region_of({r[0] for r in prim})
            if region:
                holds.append((slug, exercise, region))
    except duckdb.Error as exc:
        log.debug("trial holds unavailable: %s", exc)
    return decide(
        Inputs(
            today=today,
            days=tuple(week["days"]),
            owed=owed,
            observed_weekdays=observed,
            gates_today=gates,
            logged_today=_workout_logged_today(conn, today),
            last_trained=_last_logged(conn, today),
            existing_plans={d: k for d, k in plans.items() if k},
            held_anchor_days=held,
            trial_holds=tuple(sorted(holds)),
        )
    )


def with_schedule(
    conn: duckdb.DuckDBPyConnection, week: dict[str, Any], now: datetime | None = None
) -> dict[str, Any]:
    """Fill ``week['schedule']``; a failure is reported in ``schedule_status``, never hidden."""
    try:
        week["schedule"] = build(conn, week, now)
        week["schedule_status"] = "shadow"
    except Exception as exc:  # noqa: BLE001 - the availability rows must still be returned
        log.exception("schedule decision failed")
        week["schedule"] = None
        week["schedule_status"] = f"error: {type(exc).__name__}: {exc}"
    return week
