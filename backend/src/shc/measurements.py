"""Adaptive Measurement: one optional, expiring pre-lift question, feasibility only.

A request is drafted from a reviewed opportunity, accepted by Rob, asked once on each
planned-lift day of a 14-day window starting the day after acceptance, and then it
expires on the server whether or not any job runs. Answers never feed the 04:00
forecast and no performance claim is made from them. Nothing here touches
experiments, experiment_log or block assignments, and nothing pushes a notification.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import ask_budget, research_director

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
PILOT_DAYS = 14
MIN_OPPORTUNITIES = 4
FEASIBLE_RATE = 0.75
VALUE_MIN, VALUE_MAX = 0, 10
FORECAST_INPUT = False  # a pre-lift answer must never enter the 04:00 forecast
DECISIONS = ("accept", "decline", "stop")
METRICS: dict[str, dict[str, Any]] = {
    "leg_tiredness_pre_lift": {
        "unit": "0 fresh to 10 extremely tired",
        "prompt": "How tired do your legs feel right now?",
        "eligibility": "planned_lift_day",
        # No existing field answers this: soreness_overall asks about soreness, not tiredness.
        "existing_field": None,
    }
}
ELIGIBILITY = ("planned_lift_day",)
SUCCESS_RULE = {
    "endpoint": "feasibility",
    "formula": "valid answers / eligible opportunities",
    "min_opportunities": MIN_OPPORTUNITIES,
    "min_rate": FEASIBLE_RATE,
}


class MeasurementError(Exception):
    """kind is 'not_found' (404), 'invalid' (422) or 'conflict' (409)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def local_date(now: datetime) -> date:
    """Calendar date in America/Los_Angeles."""
    return now.astimezone(PT).date()


def planned_lift(plan_json: str | None) -> bool:
    """True when a stored plan names at least one exercise."""
    try:
        plan = json.loads(plan_json) if plan_json else {}
    except ValueError:
        return False
    if not isinstance(plan, dict):
        return False
    blocks = plan.get("blocks") or []
    return any(b.get("exercises") for b in blocks if isinstance(b, dict)) or bool(
        plan.get("exercises")
    )


def effective_state(state: str, ends_on: date | None, today: date) -> str:
    """Stored state, with a lapsed accepted request read as expired even if no job ran."""
    if state == "accepted" and ends_on is not None and today > ends_on:
        return "expired"
    return state


def classify(recorded_at: datetime, session_start: datetime | None) -> tuple[bool, str | None]:
    """A response is valid only if it precedes the day's workout start, once that is known."""
    if session_start is not None and recorded_at >= session_start:
        return False, "late: recorded after the session started"
    return True, None


def feasibility(eligible: int, valid: int) -> dict[str, Any]:
    """Pilot endpoint: feasible, burdensome or insufficient. Says nothing about performance."""
    rate = valid / eligible if eligible else None
    if eligible < MIN_OPPORTUNITIES:
        call = "insufficient"
    elif rate is not None and rate >= FEASIBLE_RATE:
        call = "feasible_to_propose_longer_study"
    else:
        call = "burdensome"
    return {
        "call": call,
        "eligible_opportunities": eligible,
        "valid_answers": valid,
        "rate": None if rate is None else round(rate, 3),
        "performance_claim": None,
        "forecast_input": FORECAST_INPUT,
    }


def _row(r: tuple) -> dict[str, Any]:
    keys = (
        "id",
        "opportunity_id",
        "metric",
        "unit",
        "prompt",
        "eligibility",
        "starts_on",
        "ends_on",
        "state",
        "decided_at",
        "success_rule",
        "version",
    )
    d: dict[str, Any] = dict(zip(keys, r, strict=True))
    d["success_rule"] = json.loads(d["success_rule"])
    return d


_COLS = (
    "id, opportunity_id, metric, unit, prompt, eligibility, starts_on, ends_on, state, "
    "decided_at, success_rule, version"
)


def _get(conn: duckdb.DuckDBPyConnection, rid: str) -> dict[str, Any]:
    r = conn.execute(f"SELECT {_COLS} FROM measurement_requests WHERE id = ?", [rid]).fetchone()
    if r is None:
        raise MeasurementError("not_found", f"no measurement request {rid!r}")
    return _row(r)


def expire_due(conn: duckdb.DuckDBPyConnection, today: date) -> int:
    """Persist expiry of any accepted request past its end date and free the slot."""
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM measurement_requests WHERE state = 'accepted' AND ends_on < ?", [today]
        ).fetchall()
    ]
    for rid in ids:
        conn.execute("UPDATE measurement_requests SET state = 'expired' WHERE id = ?", [rid])
        conn.execute("DELETE FROM measurement_active WHERE request_id = ?", [rid])
    return len(ids)


def create_draft(
    conn: duckdb.DuckDBPyConnection, opportunity_id: str, metric: str
) -> dict[str, Any]:
    """Draft a request from a reviewed opportunity (a hypothesis with a review note).

    Raises:
        MeasurementError: 422 for an unknown metric, 404 for an unknown or unreviewed
            opportunity, 409 when the same opportunity and metric already has a request.
    """
    spec = METRICS.get(metric)
    if spec is None:
        raise MeasurementError("invalid", f"metric must be one of {sorted(METRICS)}")
    row = conn.execute(
        "SELECT h.id FROM research_hypotheses h WHERE h.id = ? AND h.status IN ('active', 'retired') "
        "AND EXISTS (SELECT 1 FROM research_notebook n WHERE n.ref = h.id AND n.kind = 'review')",
        [opportunity_id],
    ).fetchone()
    if row is None:
        raise MeasurementError("not_found", "no reviewed opportunity with that id")
    if conn.execute(
        "SELECT 1 FROM measurement_requests WHERE opportunity_id = ? AND metric = ?",
        [opportunity_id, metric],
    ).fetchone():
        raise MeasurementError("conflict", "this opportunity already has a request for that metric")
    rid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO measurement_requests (id, opportunity_id, metric, unit, prompt, eligibility, "
        "success_rule) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            rid,
            opportunity_id,
            metric,
            spec["unit"],
            spec["prompt"],
            spec["eligibility"],
            json.dumps(SUCCESS_RULE),
        ],
    )
    return _get(conn, rid)


def decide(
    conn: duckdb.DuckDBPyConnection, rid: str, decision: str, now: datetime
) -> dict[str, Any]:
    """accept (draft only), decline (draft only, closes it for good) or stop (accepted only).

    Raises:
        MeasurementError: 422 bad decision, 404 unknown id, 409 wrong state or another
            request already accepted.
    """
    if decision not in DECISIONS:
        raise MeasurementError("invalid", f"decision must be one of {DECISIONS}")
    today = local_date(now)
    expire_due(conn, today)
    req = _get(conn, rid)
    state = req["state"]
    allowed = {"accept": "draft", "decline": "draft", "stop": "accepted"}[decision]
    if state != allowed:
        raise MeasurementError("conflict", f"cannot {decision} a request that is {state}")
    if decision == "accept":
        starts = today + timedelta(days=1)
        # The slot's primary key is the guard: a second accept cannot take it.
        got = conn.execute(
            "INSERT INTO measurement_active (slot, request_id) VALUES (1, ?) "
            "ON CONFLICT DO NOTHING RETURNING slot",
            [rid],
        ).fetchall()
        if not got:
            raise MeasurementError("conflict", "another measurement request is already accepted")
        conn.execute(
            "UPDATE measurement_requests SET state = 'accepted', starts_on = ?, ends_on = ?, "
            "decided_at = ? WHERE id = ?",
            [starts, starts + timedelta(days=PILOT_DAYS - 1), now, rid],
        )
    else:
        conn.execute(
            "UPDATE measurement_requests SET state = ?, decided_at = ? WHERE id = ?",
            ["declined" if decision == "decline" else "stopped", now, rid],
        )
        conn.execute("DELETE FROM measurement_active WHERE request_id = ?", [rid])
    return _get(conn, rid)


def _plan_has_lift(conn: duckdb.DuckDBPyConnection, day: date) -> bool:
    r = conn.execute("SELECT plan_json FROM workout_plans WHERE date = ?", [day]).fetchone()
    return planned_lift(r[0] if r else None)


def _session_start(conn: duckdb.DuckDBPyConnection, day: date) -> datetime | None:
    rows = conn.execute(
        "SELECT min(started_at) FROM workouts WHERE kind = 'strength' "
        "AND CAST(timezone('America/Los_Angeles', started_at) AS DATE) = ?",
        [day],
    ).fetchone()
    return rows[0] if rows and rows[0] else None


def _existing_answer(conn: duckdb.DuckDBPyConnection, metric: str, day: date) -> bool:
    field = METRICS[metric]["existing_field"]
    if field is None:
        return False
    table, col = field
    r = conn.execute(f"SELECT {col} FROM {table} WHERE date = ?", [day]).fetchone()  # noqa: S608
    return bool(r and r[0] is not None)


def respond(
    conn: duckdb.DuckDBPyConnection,
    rid: str,
    local: date,
    value: int | None,
    now: datetime,
    skip: bool = False,
) -> dict[str, Any]:
    """Record today's answer, or a visible skip. The first answer for a day wins.

    Raises:
        MeasurementError: 422 for a bad value or a date other than today (no retrospective
            entry), 404 unknown id, 409 when nothing is being asked today.
    """
    today = local_date(now)
    expire_due(conn, today)
    if skip:
        value = None
    elif (
        isinstance(value, bool) or not isinstance(value, int) or not VALUE_MIN <= value <= VALUE_MAX
    ):
        raise MeasurementError("invalid", f"value must be an integer {VALUE_MIN} to {VALUE_MAX}")
    if local != today:
        raise MeasurementError("invalid", "answers are for today only; no retrospective entry")
    req = _get(conn, rid)
    if req["state"] != "accepted":
        raise MeasurementError("conflict", f"request is {req['state']}; nothing is being asked")
    if not req["starts_on"] <= today <= req["ends_on"]:
        raise MeasurementError("conflict", f"the window starts {req['starts_on']}")
    if not _plan_has_lift(conn, today):
        raise MeasurementError("conflict", "no planned lift today; nothing to collect")
    if _existing_answer(conn, req["metric"], today):
        raise MeasurementError("conflict", "an existing field already answers this question today")
    start = _session_start(conn, today)
    valid, why = (False, "skipped") if skip else classify(now, start)
    got = conn.execute(
        "INSERT INTO measurement_responses (request_id, local_date, value, recorded_at, valid, "
        "exclusion_reason) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING RETURNING local_date",
        [rid, today, value, now, valid, why],
    ).fetchall()
    row = conn.execute(
        "SELECT value, valid, exclusion_reason FROM measurement_responses "
        "WHERE request_id = ? AND local_date = ?",
        [rid, today],
    ).fetchone()
    assert row is not None
    if got:
        aid = ask_budget.log_shown(conn, now, "measurement", f"measurement:{req['metric']}")
        if aid:
            ask_budget.record_outcome(conn, aid, "skipped" if skip else "answered", now)
    return {
        "request_id": rid,
        "local_date": today.isoformat(),
        "value": row[0],
        "valid": row[1],
        "exclusion_reason": row[2],
        "duplicate": not got,
    }


def reconcile(conn: duckdb.DuckDBPyConnection, rid: str) -> int:
    """Mark answers late once the day's session shows up with an earlier start."""
    changed = 0
    for day, rec, valid in conn.execute(
        "SELECT local_date, recorded_at, valid FROM measurement_responses "
        "WHERE request_id = ? AND value IS NOT NULL",
        [rid],
    ).fetchall():
        ok, why = classify(rec, _session_start(conn, day))
        if ok != valid:
            conn.execute(
                "UPDATE measurement_responses SET valid = ?, exclusion_reason = ? "
                "WHERE request_id = ? AND local_date = ?",
                [ok, why, rid, day],
            )
            changed += 1
    return changed


def _days(
    conn: duckdb.DuckDBPyConnection, req: dict[str, Any], today: date
) -> list[dict[str, Any]]:
    if req["starts_on"] is None:
        return []
    resp = {
        r[0]: r
        for r in conn.execute(
            "SELECT local_date, value, recorded_at, valid, exclusion_reason FROM measurement_responses "
            "WHERE request_id = ?",
            [req["id"]],
        ).fetchall()
    }
    out = []
    for k in range(PILOT_DAYS):
        d = req["starts_on"] + timedelta(days=k)
        if d > today:
            break
        if not _plan_has_lift(conn, d):
            out.append(
                {"date": d.isoformat(), "status": "no_planned_lift", "reason": "no planned lift"}
            )
            continue
        if _existing_answer(conn, req["metric"], d):
            out.append(
                {"date": d.isoformat(), "status": "covered_by_existing", "reason": "existing field"}
            )
            continue
        r = resp.get(d)
        if r is None:
            status = "pending" if d == today else "no_response"
            out.append({"date": d.isoformat(), "status": status, "reason": None})
            continue
        ok, why = (False, "skipped") if r[1] is None else classify(r[2], _session_start(conn, d))
        status = "skipped" if r[1] is None else "valid" if ok else "late"
        out.append({"date": d.isoformat(), "status": status, "reason": why, "value": r[1]})
    return out


COUNTED = ("valid", "late", "skipped", "no_response")


def build(conn: duckdb.DuckDBPyConnection, now: datetime | None = None) -> dict[str, Any]:
    """Every request with its days and feasibility, plus today's prompt. Read-only."""
    now = now or datetime.now().astimezone()
    today = local_date(now)
    reqs = []
    for r in conn.execute(
        f"SELECT {_COLS} FROM measurement_requests ORDER BY created_at, id"
    ).fetchall():
        req = _row(r)
        req["state"] = effective_state(req["state"], req["ends_on"], today)
        days = _days(conn, req, today)
        eligible = sum(1 for x in days if x["status"] in COUNTED)
        valid = sum(1 for x in days if x["status"] == "valid")
        req |= {"days": days, "feasibility": feasibility(eligible, valid)}
        reqs.append(req)
    prompt = todays_prompt(conn, now)
    active = next((r for r in reqs if r["state"] == "accepted"), None)
    return {
        "as_of": today.isoformat(),
        "generated_at": now.isoformat(),
        "status": "ready" if active else "descriptive",
        "reasons": [] if reqs else ["no measurement request exists; an empty list is valid"],
        "sources": [],
        "counts": {
            "raw": len(reqs),
            "eligible": sum(r["feasibility"]["eligible_opportunities"] for r in reqs),
            "excluded_by_reason": {},
            "missing": {},
            "independent_units": len(reqs),
        },
        "data": {"requests": reqs, "active_id": active["id"] if active else None, "prompt": prompt},
    }


def todays_prompt(conn: duckdb.DuckDBPyConnection, now: datetime) -> dict[str, Any] | None:
    """The one question to show on Today, or None. Never a push; None after expiry."""
    today = local_date(now)
    r = conn.execute(
        f"SELECT {_COLS} FROM measurement_requests WHERE state = 'accepted'"
    ).fetchone()
    if r is None:
        return None
    req = _row(r)
    if effective_state(req["state"], req["ends_on"], today) != "accepted":
        return None
    if not req["starts_on"] <= today <= req["ends_on"] or not _plan_has_lift(conn, today):
        return None
    if _existing_answer(conn, req["metric"], today):
        return None
    if conn.execute(
        "SELECT 1 FROM measurement_responses WHERE request_id = ? AND local_date = ?",
        [req["id"], today],
    ).fetchone():
        return None
    start = _session_start(conn, today)
    if start is not None and now >= start:
        return None
    if not ask_budget.visible(conn, now, "measurement", f"measurement:{req['metric']}"):
        return None
    return {
        "request_id": req["id"],
        "prompt": req["prompt"],
        "unit": req["unit"],
        "min": VALUE_MIN,
        "max": VALUE_MAX,
        "ends_on": req["ends_on"].isoformat(),
    }


def suggestions(conn: duckdb.DuckDBPyConnection, today: date) -> list[dict[str, Any]]:
    """The Research Director's blocked designs with its own draft-request text.

    Text only: nothing is created. `can_draft` is true only once the opportunity has a
    review note and is active, the same rule `create_draft` enforces.
    """
    out = []
    for c in research_director.build(conn, today)["data"]["parked"]:
        if not c.get("draft_request"):
            continue
        reviewed = conn.execute(
            "SELECT h.id FROM research_hypotheses h WHERE h.slug = ? AND h.status IN "
            "('active', 'retired') AND EXISTS (SELECT 1 FROM research_notebook n "
            "WHERE n.ref = h.id AND n.kind = 'review')",
            [c["slug"]],
        ).fetchone()
        out.append(
            {
                "slug": c["slug"],
                "opportunity_id": reviewed[0] if reviewed else None,
                "draft_request": c["draft_request"],
                "can_draft": bool(reviewed),
            }
        )
    return out
