"""Builds decision records from live inputs (P3). Read-only; nothing here writes."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime
from typing import Any

import duckdb

from shc import training_availability as ta
from shc import training_schedule as ts
from shc.periods import pacific_today
from shc.training.decision import build_record, fingerprint, movements_from_plan, next_day_row
from shc.training.session_order import DEFAULT_SESSION_MIN, Movement

log = logging.getLogger(__name__)


def _day_row(week: dict[str, Any], d: date) -> dict[str, Any] | None:
    return next((r for r in week["days"] if r["date"] == d.isoformat()), None)


def _gym(row: dict[str, Any] | None) -> int | None:
    return row["gym_minutes"] if row else None


def _minutes(row: dict[str, Any] | None) -> tuple[int, str]:
    """Unknown gym time is a labeled default budget; an explicit 0 is zero minutes, confirmed."""
    gym = _gym(row)
    if gym is None:
        return DEFAULT_SESSION_MIN, "default_budget"
    return min(int(gym), DEFAULT_SESSION_MIN), "confirmed_availability"


def _scheduled(row: dict[str, Any] | None) -> dict[str, Any] | None:
    """The weekly scheduler's session for this day, with whether it sits next to a fixed court day."""
    sess = (row or {}).get("session")
    if not sess:
        return None
    return {
        "key": sess["session_day"],
        "region": sess["region"],
        "court_adjacent": (row or {}).get("court_priority") == "fixed"
        and sess["region"] in ("lower", "full"),
    }


def _unknowns(row: dict[str, Any] | None) -> list[str]:
    return ["gym_time"] if _gym(row) is None else []


def engine_rules(
    conn: duckdb.DuckDBPyConnection, plan_date: date, movements: list[Movement]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Weekly-volume and menu rule codes for the muscles and lifts in the session.

    A lift that is not on its muscle's menu gets no code. A failed prescription is not
    hidden: it comes back as the ``engine_rules`` unknown.
    """
    from shc.api.routers.training import shared_prescription

    try:
        rx = shared_prescription(conn, planning_date=plan_date)
    except Exception as exc:  # noqa: BLE001 — a record must still build without the codes
        log.warning("engine rule codes unavailable: %s", exc)
        return [], [], ["engine_rules"]
    muscles = {m.primary for m in movements if m.primary}
    volume = [
        {
            "muscle": p.muscle,
            "rule": p.rule,
            "modifiers": list(p.modifiers),
            "landmarks": p.landmark_source,
            "scored": p.scored_weeks > 0,
        }
        for p in rx.muscles
        if p.muscle in muscles and p.rule
    ]
    selection = []
    for m in movements:
        for pick in rx.exercise_science.get(m.primary, []):
            if pick["exercise"] == m.name and pick.get("rule"):
                selection.append({"exercise": m.name, "rule": pick["rule"]})
    return volume, selection, []


def for_plan(
    conn: duckdb.DuckDBPyConnection,
    plan_date: date,
    plan: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    """The decision record for a plan that is about to be accepted."""
    from shc.training.autoregulation import load_training_phase_state
    from shc.training.mesocycle import active_mesocycle
    from shc.training.session_design import scheduled_session

    week = ta.week(conn, plan_date)
    row = _day_row(week, plan_date)
    minutes, source = _minutes(row)
    gates = state.get("gates", {})
    movements = movements_from_plan(conn, plan)
    prior = stored(conn, plan_date)
    meso = active_mesocycle(conn, plan_date)
    sched = scheduled_session(conn, gates, plan_date, meso.started_on if meso else None)
    benchmark = sched.anchor if sched else None
    intensity = (plan.get("recommendation") or {}).get("intensity")
    status = (
        "unavailable"
        if minutes == 0
        else "rest"
        if intensity == "rest"
        else "eligible"
        if movements
        else "unavailable"
    )
    volume, selection, missing = engine_rules(conn, plan_date, movements)
    return build_record(
        plan_date=plan_date,
        phase=load_training_phase_state(conn)["phase"],
        session_day=plan.get("session_day"),
        minutes=minutes,
        minutes_source=source,
        gates=gates,
        as_of=pacific_today().isoformat(),
        next_day=next_day_row(week, plan_date),
        movements=movements,
        benchmark=benchmark,
        trials=[slug for slug, _ in ts._trial_lifts(conn)],
        volume_rules=volume,
        selection_rules=selection,
        meso=(
            {
                "planned_weeks": meso.planned_weeks,
                "week": meso.week_number,
                "deload": meso.is_deload_week,
            }
            if meso
            else None
        ),
        scheduled=_scheduled(row),
        unknowns=_unknowns(row) + missing,
        plan_status=status,
        state_fp=fingerprint(
            {k: gates.get(k) for k in sorted(gates) if k not in ("reasons", "caps")}
        ),
        schedule_fp=fingerprint(row),
        previous=prior[1] if prior else None,
        revision=prior[0] + 1 if prior else 1,
    )


def stored(
    conn: duckdb.DuckDBPyConnection, plan_date: date, revision: int | None = None
) -> tuple[int, dict[str, Any]] | None:
    """(revision, decision) accepted for ``plan_date``; the latest unless ``revision`` is given."""
    sql = "SELECT revision, decision_json FROM plan_revisions WHERE plan_date = ?"
    args: list[Any] = [plan_date]
    if revision is not None:
        sql += " AND revision = ?"
        args.append(revision)
    row = conn.execute(sql + " ORDER BY revision DESC LIMIT 1", args).fetchone()
    if not row or not row[1]:
        return None
    return int(row[0]), json.loads(row[1])


def preview(
    conn: duckdb.DuckDBPyConnection, start: date | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """Proposed sessions that differ from what is accepted, labeled as a proposal.

    A day with no accepted plan, or whose accepted ``session_day`` differs from the schedule's,
    is listed; days that already match are only counted. An accepted plan whose day now has no
    session (e.g. gym time set to 0) is listed as a removal (``proposed`` None); nothing is written. Proposals carry no exercises, so no
    workout is invented for a day the planner has not built.
    """
    from shc.training.autoregulation import load_training_phase_state

    week = ts.with_schedule(conn, ta.week(conn, start, now), now)
    out: dict[str, Any] = {
        "proposal": True,
        "shadow": True,
        "read_only": True,
        "schedule_status": week["schedule_status"],
        "changed": [],
        "unchanged": 0,
    }
    sched = week["schedule"]
    if not sched:
        return out
    phase = load_training_phase_state(conn)["phase"]
    existing = {
        r[0]: str(json.loads(r[1]).get("session_day") or "")
        for r in conn.execute(
            "SELECT date, plan_json FROM workout_plans WHERE date >= ?", [week["start"]]
        ).fetchall()
    }
    by_date = {r["date"]: r for r in week["days"]}
    for d in sched["days"]:
        s = d["session"]
        day = date.fromisoformat(d["date"])
        accepted = existing.get(day, "")
        if not s:
            if accepted and d["date"] >= week["as_of"]:
                out["changed"].append(
                    {
                        "date": d["date"],
                        "was": accepted,
                        "proposed": None,
                        "removal": True,
                        "reasons": d["reasons"],
                        "provisional": d["provisional"],
                    }
                )
            continue
        if accepted == s["session_day"]:
            out["unchanged"] += 1
            continue
        out["changed"].append(
            {
                "date": d["date"],
                "was": accepted or None,
                "proposed": build_record(
                    plan_date=day,
                    phase=phase,
                    session_day=s["session_day"],
                    minutes=_minutes(by_date[d["date"]])[0],
                    minutes_source=_minutes(by_date[d["date"]])[1],
                    gates={},
                    as_of=week["as_of"],
                    next_day=next_day_row(week, day),
                    scheduled=_scheduled(by_date[d["date"]]),
                    unknowns=_unknowns(by_date[d["date"]]),
                    schedule_fp=fingerprint(by_date[d["date"]]),
                ),
                "removal": False,
                "reasons": d["reasons"],
                "provisional": d["provisional"],
            }
        )
    return out


def preplan(
    conn: duckdb.DuckDBPyConnection, plan_date: date, state: dict[str, Any]
) -> dict[str, Any]:
    """The decision as known BEFORE a plan exists: session day, window and gates, no exercises."""
    from shc.training.autoregulation import load_training_phase_state
    from shc.training.mesocycle import active_mesocycle
    from shc.training.session_design import scheduled_session

    week = ta.week(conn, plan_date)
    row = _day_row(week, plan_date)
    minutes, source = _minutes(row)
    gates = state.get("gates", {})
    meso = active_mesocycle(conn, plan_date)
    sched = scheduled_session(conn, gates, plan_date, meso.started_on if meso else None)
    return build_record(
        plan_date=plan_date,
        phase=load_training_phase_state(conn)["phase"],
        session_day=sched.day if sched else None,
        minutes=minutes,
        minutes_source=source,
        gates=gates,
        as_of=pacific_today().isoformat(),
        next_day=next_day_row(week, plan_date),
        benchmark=sched.anchor if sched else None,
        trials=[slug for slug, _ in ts._trial_lifts(conn)],
        scheduled=_scheduled(row),
        unknowns=_unknowns(row),
        plan_status="eligible" if sched and minutes > 0 else "unavailable",
        state_fp=fingerprint(
            {k: gates.get(k) for k in sorted(gates) if k not in ("reasons", "caps")}
        ),
        schedule_fp=fingerprint(row),
    )
