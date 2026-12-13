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
from shc.training.session_order import DEFAULT_SESSION_MIN

log = logging.getLogger(__name__)


def _day_row(week: dict[str, Any], d: date) -> dict[str, Any] | None:
    return next((r for r in week["days"] if r["date"] == d.isoformat()), None)


def _minutes(row: dict[str, Any] | None) -> tuple[int, str]:
    gym = row["gym_minutes"] if row else None
    if gym:
        return min(int(gym), DEFAULT_SESSION_MIN), "confirmed_availability"
    return DEFAULT_SESSION_MIN, "default_budget"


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
    status = "rest" if intensity == "rest" else "eligible" if movements else "unavailable"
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
        unknowns=["gym_time"] if row and row["gym_minutes"] is None else [],
        plan_status=status,
        state_fp=fingerprint({k: gates.get(k) for k in sorted(gates) if k != "reasons"}),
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
    is listed; days that already match are only counted. Proposals carry no exercises, so no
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
        if not s:
            continue
        day = date.fromisoformat(d["date"])
        accepted = existing.get(day, "")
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
                    minutes=s["minutes"],
                    minutes_source=s["minutes_source"],
                    gates={},
                    as_of=week["as_of"],
                    next_day=next_day_row(week, day),
                    unknowns=[] if by_date[d["date"]]["gym_minutes"] is not None else ["gym_time"],
                    schedule_fp=fingerprint(by_date[d["date"]]),
                ),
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
        unknowns=["gym_time"] if row and row["gym_minutes"] is None else [],
        plan_status="eligible" if sched else "unavailable",
        state_fp=fingerprint({k: gates.get(k) for k in sorted(gates) if k != "reasons"}),
        schedule_fp=fingerprint(row),
    )
