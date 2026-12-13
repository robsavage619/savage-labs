"""One shared question budget for Rob: one optional ask a day across every flow.

The coach-question and adaptive-measurement flows each decide *what* to ask. This
module decides *whether* anything may be shown today, so neither can stack a second
prompt on the first. It records asks, answers and "do not ask again", and holds the
collection-pilot object (what changes, effort, endpoint, stop date). It never writes
to the flows' own tables and never sends a notification.
"""

from __future__ import annotations

import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

log = logging.getLogger(__name__)
PT = ZoneInfo("America/Los_Angeles")
COOLDOWN_DAYS = 7
PILOT_DEFAULT_DAYS = 14
OUTCOMES = ("answered", "skipped", "dismissed")

# subject_key vocabulary. The key names WHAT is asked, never when, so "do not ask
# again" on it survives reloads and applies on every later day. Free-form movement
# keys are lower-case and carry no clinical value; the UI must treat a key as opaque.
#   rpe_missing            logged sets carry no RPE (habit question)
#   measurement:<metric>   an adaptive measurement request, e.g. measurement:waist
#   waist-tape             the weekly-review waist question
#   <coach question key>   coach_questions.subject_key, e.g. "hack squat"
SUBJECT_KEYS = ("rpe_missing", "waist-tape")
SUBJECT_PREFIXES = ("measurement:",)


class Refused(Exception):
    """A rule blocked the action; ``args[0]`` is the visible reason."""


def local_date(now: datetime) -> date:
    return now.astimezone(PT).date()


def can_ask(
    conn: duckdb.DuckDBPyConnection,
    now: datetime,
    kind: str,
    subject_key: str,
    *,
    mandatory: bool = False,
    during_set: bool = False,
    trial_logging_due: bool = False,
) -> dict[str, Any]:
    """Whether one more question may be shown now, with the reason when not.

    A mandatory safety check skips the daily cap, the cooldown and the opt-out, but
    never interrupts a set. An approved trial's own logging comes before any other ask.
    """
    if during_set:
        return {"allowed": False, "reason": "never prompt during a set"}
    if mandatory:
        return {"allowed": True, "reason": "mandatory safety check"}
    if trial_logging_due:
        return {"allowed": False, "reason": "the approved trial's logging comes first"}
    if conn.execute("SELECT 1 FROM ask_optout WHERE subject_key = ?", [subject_key]).fetchone():
        return {"allowed": False, "reason": "you asked not to be asked this again"}
    today = local_date(now)
    if conn.execute(
        "SELECT 1 FROM ask_log WHERE asked_on = ? AND NOT mandatory", [today]
    ).fetchone():
        return {"allowed": False, "reason": "one optional question a day is already used"}
    last = conn.execute(
        "SELECT asked_at FROM ask_log WHERE subject_key = ? AND outcome IS NULL "
        "ORDER BY asked_at DESC LIMIT 1",
        [subject_key],
    ).fetchone()
    if last and now < last[0] + timedelta(days=COOLDOWN_DAYS):
        return {
            "allowed": False,
            "reason": f"unanswered; wait {COOLDOWN_DAYS} days before asking again",
        }
    return {"allowed": True, "reason": "ok"}


def record_ask(
    conn: duckdb.DuckDBPyConnection,
    now: datetime,
    kind: str,
    subject_key: str,
    *,
    mandatory: bool = False,
    during_set: bool = False,
    trial_logging_due: bool = False,
) -> str:
    """Log that a question was shown. Raises ``Refused`` when the budget says no."""
    verdict = can_ask(
        conn, now, kind, subject_key, mandatory=mandatory, during_set=during_set,
        trial_logging_due=trial_logging_due,
    )  # fmt: skip
    if not verdict["allowed"]:
        raise Refused(verdict["reason"])
    aid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO ask_log (id, kind, subject_key, asked_on, asked_at, mandatory) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [aid, kind, subject_key, local_date(now), now, mandatory],
    )
    return aid


def record_outcome(
    conn: duckdb.DuckDBPyConnection,
    ask_id: str,
    outcome: str,
    now: datetime,
    *,
    do_not_ask_again: bool = False,
) -> None:
    """Close an ask as answered, skipped or dismissed; optionally never ask it again."""
    if outcome not in OUTCOMES:
        raise Refused(f"outcome must be one of {', '.join(OUTCOMES)}")
    row = conn.execute("SELECT subject_key FROM ask_log WHERE id = ?", [ask_id]).fetchone()
    if row is None:
        raise Refused("unknown ask")
    conn.execute(
        "UPDATE ask_log SET outcome = ?, outcome_at = ? WHERE id = ? AND outcome IS NULL",
        [outcome, now, ask_id],
    )
    if do_not_ask_again:
        conn.execute(
            "INSERT INTO ask_optout (subject_key) VALUES (?) ON CONFLICT DO NOTHING", [row[0]]
        )


def visible(conn: duckdb.DuckDBPyConnection, now: datetime, kind: str, subject_key: str) -> bool:
    """Read-only gate for a prompt that is re-rendered: true when it may be on screen.

    A prompt already logged today for this subject stays visible (re-reads must not
    hide it); otherwise the budget decides. Never writes.
    """
    if conn.execute(
        "SELECT 1 FROM ask_log WHERE asked_on = ? AND subject_key = ? AND outcome IS NULL",
        [local_date(now), subject_key],
    ).fetchone():
        return True
    return bool(can_ask(conn, now, kind, subject_key)["allowed"])


def current_ask(conn: duckdb.DuckDBPyConnection, now: datetime) -> dict[str, Any] | None:
    """Today's open optional ask (shown, no outcome yet), or None. Read-only.

    ``ask_id`` is the ``ask_log`` id and is stable until an outcome is recorded.
    """
    row = conn.execute(
        "SELECT id, kind, subject_key, asked_at FROM ask_log "
        "WHERE asked_on = ? AND NOT mandatory AND outcome IS NULL ORDER BY asked_at DESC LIMIT 1",
        [local_date(now)],
    ).fetchone()
    if row is None:
        return None
    return {"ask_id": row[0], "kind": row[1], "subject_key": row[2], "asked_at": row[3].isoformat()}


def opted_out(conn: duckdb.DuckDBPyConnection) -> list[str]:
    """Subject keys Rob asked never to be asked again, sorted. Read-only."""
    return [r[0] for r in conn.execute("SELECT subject_key FROM ask_optout ORDER BY 1").fetchall()]


def log_shown(
    conn: duckdb.DuckDBPyConnection, now: datetime, kind: str, subject_key: str
) -> str | None:
    """Best-effort record that Rob was asked; returns the ask id, or None when refused.

    A refusal is logged, not raised: the ask already happened on screen and must not
    break the write that triggered this call.
    """
    try:
        return record_ask(conn, now, kind, subject_key)
    except Refused as exc:
        log.warning("ask not recorded (%s): %s", subject_key, exc)
        return None


def propose_pilot(
    conn: duckdb.DuckDBPyConnection,
    *,
    what_changes: str,
    effort: str,
    endpoint: str,
    starts_on: date,
    stops_on: date | None = None,
    notify_opt_in: bool = False,
) -> dict[str, Any]:
    """Draft a collection pilot. All four statements and a stop date are required."""
    for label, text in (("what changes", what_changes), ("effort", effort), ("endpoint", endpoint)):
        if not text or not text.strip():
            raise Refused(f"a pilot must state {label}")
    stops_on = stops_on or starts_on + timedelta(days=PILOT_DEFAULT_DAYS)
    if stops_on <= starts_on:
        raise Refused("the stop date must come after the start date")
    pid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO collection_pilots (id, what_changes, effort, endpoint, starts_on, stops_on, "
        "notify_opt_in) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            pid,
            what_changes.strip(),
            effort.strip(),
            endpoint.strip(),
            starts_on,
            stops_on,
            notify_opt_in,
        ],
    )
    return pilot(conn, pid)


def pilot(conn: duckdb.DuckDBPyConnection, pid: str) -> dict[str, Any]:
    r = conn.execute(
        "SELECT id, what_changes, effort, endpoint, starts_on, stops_on, notify_opt_in, state, "
        "eligible_days, valid_days FROM collection_pilots WHERE id = ?",
        [pid],
    ).fetchone()
    if r is None:
        raise Refused("unknown pilot")
    return {
        "id": r[0], "what_changes": r[1], "effort": r[2], "endpoint": r[3],
        "starts_on": r[4].isoformat(), "stops_on": r[5].isoformat(),
        "notify_opt_in": bool(r[6]), "state": r[7],
        "feasibility": feasibility(int(r[8]), int(r[9])),
    }  # fmt: skip


def accept_pilot(conn: duckdb.DuckDBPyConnection, pid: str) -> dict[str, Any]:
    """Make a drafted pilot the one active pilot. A second one is refused."""
    p = pilot(conn, pid)
    if p["state"] != "proposed":
        raise Refused(f"pilot is {p['state']}, not proposed")
    try:
        conn.execute("INSERT INTO collection_pilot_active (slot, pilot_id) VALUES (1, ?)", [pid])
    except duckdb.ConstraintException as exc:
        raise Refused("another pilot is already active") from exc
    conn.execute("UPDATE collection_pilots SET state = 'active' WHERE id = ?", [pid])
    return pilot(conn, pid)


def stop_pilot(conn: duckdb.DuckDBPyConnection, pid: str, state: str = "stopped") -> None:
    conn.execute("DELETE FROM collection_pilot_active WHERE pilot_id = ?", [pid])
    conn.execute(
        "UPDATE collection_pilots SET state = ? WHERE id = ? AND state IN ('proposed', 'active')",
        [state, pid],
    )


def expire_pilots(conn: duckdb.DuckDBPyConnection, today: date) -> int:
    ids = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM collection_pilots WHERE state = 'active' AND stops_on < ?", [today]
        ).fetchall()
    ]
    for pid in ids:
        stop_pilot(conn, pid, "expired")
    return len(ids)


def record_pilot_day(conn: duckdb.DuckDBPyConnection, pid: str, *, valid: bool) -> None:
    conn.execute(
        "UPDATE collection_pilots SET eligible_days = eligible_days + 1, "
        "valid_days = valid_days + ? WHERE id = ?",
        [1 if valid else 0, pid],
    )


def feasibility(eligible: int, valid: int) -> dict[str, Any]:
    """Completion feasibility, kept apart from any scientific finding (which is never set here)."""
    return {
        "eligible_days": eligible,
        "valid_days": valid,
        "completion": round(valid / eligible, 2) if eligible else None,
        "scientific_finding": None,
        "note": "how often the prompt could be answered, not what it shows",
    }
