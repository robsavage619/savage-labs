"""Weekly scheduler shadow evidence: freeze each day's proposal and the accepted plan, then compare.

Insert-only rows in ``plan_decision_log`` (``candidate`` = the scheduler, ``baseline`` = the
accepted plan). Nothing here reads back into a plan, a gate or a prompt, and nothing enables the
scheduler: enabling is Rob's explicit action.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from typing import Any

import duckdb

from shc import training_availability as ta
from shc import training_schedule as ts
from shc.training import decision_build
from shc.training.objective import pacific_today

MIN_DAYS = 14
MIN_SESSIONS = 6
_UNUSABLE = ("unavailable", "none")


def capture(conn: duckdb.DuckDBPyConnection, arm: str, now: datetime | None = None) -> str:
    """Log today's ``arm`` once; returns what happened. The candidate must run before training."""
    now = now or datetime.now(UTC)
    today = pacific_today(now)
    if conn.execute(
        "SELECT 1 FROM plan_decision_log WHERE plan_date = ? AND arm = ?", [today, arm]
    ).fetchone():
        return "already logged"
    if arm == "candidate":
        week = ts.with_schedule(conn, ta.week(conn, today, now), now)
        sched = week["schedule"]
        if not sched:
            return f"not logged: {week['schedule_status']}"
        row = next(d for d in sched["days"] if d["date"] == str(today))
        payload = {
            "day": row,
            "unplaceable": sched["unplaceable"],
            "protocol_alerts": sched["protocol_alerts"],
            "constraints": sched["constraints"],
            "schedule_version": sched["version"],
        }
        revision, reason = None, None
    elif arm == "baseline":
        found = decision_build.stored(conn, today)
        if found is None:
            return "not logged: no accepted plan today"
        revision, record = found
        payload = {"session_day": record.get("session_day")}
        cand = conn.execute(
            "SELECT decision_json FROM plan_decision_log WHERE plan_date = ? AND arm = 'candidate'",
            [today],
        ).fetchone()
        if cand is None:
            reason = "candidate not captured"
        else:
            proposed = (json.loads(cand[0])["day"].get("session") or {}).get("session_day")
            reason = (
                None
                if proposed == payload["session_day"]
                else f"scheduler proposed {proposed or 'no session'}, plan was {payload['session_day']}"
            )
    else:
        raise ValueError(f"unknown arm {arm!r}")
    conn.execute(
        "INSERT INTO plan_decision_log (plan_date, arm, revision, decision_json, cutoff_at, "
        "disagreement_reason) VALUES (?, ?, ?, ?, ?, ?)",
        [today, arm, revision, json.dumps(payload), now, reason],
    )
    return "logged"


def report(conn: duckdb.DuckDBPyConnection, now: datetime | None = None) -> dict[str, Any]:
    """The comparison Rob reviews before enabling; counts against the checklist minimums."""
    today = pacific_today(now)
    rows = conn.execute(
        "SELECT plan_date, arm, revision, decision_json, disagreement_reason "
        "FROM plan_decision_log ORDER BY plan_date, arm"
    ).fetchall()
    by_date: dict[date, dict[str, Any]] = {}
    for d, arm, rev, js, why in rows:
        by_date.setdefault(d, {})[arm] = (rev, json.loads(js), why)
    # A day with no frozen proposal compares nothing, so it counts toward nothing.
    # Nor does a proposal from an older scheduler: the comparison must be of one version.
    by_date = {
        d: arms
        for d, arms in by_date.items()
        if "candidate" in arms
        and arms["candidate"][1].get("schedule_version") == ts.SCHEDULE_VERSION
    }
    out: dict[str, Any] = {
        "shadow": True,
        "read_only": True,
        "first_captured": None,
        "days_elapsed": 0,
        "eligible_sessions": 0,
        "agreements": 0,
        "disagreements": [],
        "hard_failures": [],
        "unplaced_volume": [],
        "protected_set_alerts": 0,
        "schedule_change_seen": False,
    }
    if not by_date:
        out["meets_minimum"] = False
        out["note"] = "nothing captured yet"
        return out
    first = min(by_date)
    out["first_captured"] = str(first)
    out["days_elapsed"] = (today - first).days + 1
    for d, arms in sorted(by_date.items()):
        cand, base = arms["candidate"], arms.get("baseline")
        day = cand[1]["day"]
        sess = day.get("session")
        if sess and (day.get("slot") in _UNUSABLE or day.get("locked_events")):
            out["hard_failures"].append(
                {"date": str(d), "why": "session on an unusable or locked day"}
            )
        out["unplaced_volume"] += [
            {"date": str(d), **u} for u in cand[1]["unplaceable"] if u not in out["unplaced_volume"]
        ]
        out["protected_set_alerts"] += len(cand[1]["protocol_alerts"])
        if base and base[1].get("session_day"):
            out["eligible_sessions"] += 1
            if base[0] and base[0] > 1:
                out["schedule_change_seen"] = True
            if base[2]:
                out["disagreements"].append({"date": str(d), "reason": base[2]})
                out["schedule_change_seen"] = True
            else:
                out["agreements"] += 1
    out["meets_minimum"] = (
        out["days_elapsed"] >= MIN_DAYS
        and out["eligible_sessions"] >= MIN_SESSIONS
        and out["schedule_change_seen"]
        and not out["hard_failures"]
    )
    out["note"] = "evidence only; enabling the scheduler needs a reviewed report and Rob's approval"
    return out
