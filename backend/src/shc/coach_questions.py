"""Coach questions: persistence, state machine and answer validation. No triggers live here.

A question is a request to one Lab specialist. Every change is a transition checked against
the table below and against the caller's expected version, and is written once as a keyed
event (replays are idempotent) and as a typed lab-notebook note. An answer's references are
resolved by the backend; the agent's own numbers are kept as reported, never as verified facts.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc import ask_budget, research
from shc.periods import local_date, pacific_today

SPECIALISTS = ("hypertrophy", "recovery", "conditioning", "metabolic")
KINDS = (
    "fact",
    "preference_needed",
    "descriptive",
    "governed_result",
    "collection_proposal",
    "inconclusive",
    "blocked",
)
KIND_STATE = {
    "fact": "answered",
    "descriptive": "answered",
    "governed_result": "answered",
    "preference_needed": "needs_data",
    "collection_proposal": "needs_data",
    "inconclusive": "inconclusive",
    "blocked": "blocked",
}
NEEDS_SOURCES = ("fact", "descriptive", "governed_result", "collection_proposal")
NEEDS_MISSING = ("preference_needed", "blocked")
TERMINAL = frozenset(
    {"applied_to_explanation", "closed", "approved", "declined", "expired", "superseded"}
)
_RETIRE = {"expired", "superseded"}
TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"assigned"} | _RETIRE),
    "assigned": frozenset({"answered", "needs_data", "inconclusive", "blocked"} | _RETIRE),
    "needs_data": frozenset({"queued"} | _RETIRE),
    "inconclusive": frozenset({"queued"} | _RETIRE),
    "blocked": frozenset({"queued"} | _RETIRE),
    "answered": frozenset({"applied_to_explanation", "proposed_change", "closed"} | _RETIRE),
    "proposed_change": frozenset({"approved", "declined"} | _RETIRE),
}
ADVISORY_EXPIRY_DAYS = 28
MAX_REVIEW_DAYS = 90
MAX_SOURCES = 20
MAX_TEXT = 200
UNITS = frozenset(
    {
        "lb",
        "kg",
        "min",
        "min/wk",
        "%",
        "sets",
        "reps",
        "bpm",
        "ms",
        "h",
        "in",
        "cm",
        "days",
        "count",
    }
)
AUTHOR = "coach-queue"


class NotFound(Exception):
    """No such question or proposal (HTTP 404)."""


class Conflict(Exception):
    """Stale version, competing claim or illegal transition (HTTP 409)."""

    def __init__(self, message: str, current: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.current = current


def fingerprint(phase: str, movement: str, outcome: str, comparator: str, horizon: str) -> str:
    """Canonical identity of a question: the five parts, trimmed and lowercased."""
    parts = [p.strip().lower() for p in (phase, movement, outcome, comparator, horizon)]
    if not all(parts):
        raise ValueError("phase, movement, outcome, comparator and horizon are all required")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:24]


def _j(s: str | None, default: Any = None) -> Any:
    return json.loads(s) if s else default


_COLS = (
    "id, decision_key, subject_key, owner, question, phase, movement, outcome, comparator, horizon, "
    "fingerprint, state, priority, created_at, updated_at, next_review_at, expires_at, source_revision, "
    "evidence_refs, candidate_actions, answer_kind, answer_refs, missing_inputs, version"
)


def _row(r: tuple[Any, ...]) -> dict[str, Any]:
    d: dict[str, Any] = dict(zip(_COLS.split(", "), r, strict=True))
    for k in ("created_at", "updated_at", "next_review_at", "expires_at"):
        d[k] = d[k].isoformat() if d[k] else None
    for k in ("evidence_refs", "candidate_actions", "missing_inputs"):
        d[k] = _j(d[k], [])
    d["answer_refs"] = _j(d["answer_refs"])
    d["open"] = d["state"] not in TERMINAL
    return d


def _fetch(conn: duckdb.DuckDBPyConnection, qid: str) -> dict[str, Any]:
    r = conn.execute(f"SELECT {_COLS} FROM coach_questions WHERE id = ?", [qid]).fetchone()
    if r is None:
        raise NotFound(f"no coach question {qid}")
    return _row(r)


def get(conn: duckdb.DuckDBPyConnection, qid: str) -> dict[str, Any]:
    """One question with its answer and its event history, oldest first."""
    q = _fetch(conn, qid)
    q["events"] = [
        {
            "at": a.isoformat(),
            "event": e,
            "from": f,
            "to": t,
            "version": v,
            "actor": who,
            "reason": why,
        }
        for a, e, f, t, v, who, why in conn.execute(
            "SELECT occurred_at, event, from_state, to_state, version, actor, reason "
            "FROM coach_question_events WHERE question_id = ? ORDER BY occurred_at, version",
            [qid],
        ).fetchall()
    ]
    q["proposal"] = _proposal_for(conn, qid)
    return q


def _proposal_for(conn: duckdb.DuckDBPyConnection, qid: str) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT id, current_json, proposed_json, scope, reason, expires_at, state, version "
        "FROM coach_proposals WHERE question_id = ? ORDER BY created_at DESC LIMIT 1",
        [qid],
    ).fetchone()
    if r is None:
        return None
    return {
        "id": r[0],
        "current": _j(r[1]),
        "proposed": _j(r[2]),
        "scope": r[3],
        "reason": r[4],
        "expires_at": r[5].isoformat(),
        "state": r[6],
        "version": r[7],
    }


def list_questions(
    conn: duckdb.DuckDBPyConnection, owner: str | None = None, state: str | None = None
) -> dict[str, Any]:
    """Questions newest first, optionally one owner and one state; a bad filter is a ValueError."""
    if owner is not None and owner not in SPECIALISTS:
        raise ValueError(f"owner must be one of {', '.join(SPECIALISTS)}")
    if state is not None and state not in TRANSITIONS and state not in TERMINAL:
        raise ValueError(f"unknown state {state!r}")
    sql = f"SELECT {_COLS} FROM coach_questions WHERE TRUE"
    args: list[Any] = []
    if owner:
        sql += " AND owner = ?"
        args.append(owner)
    if state:
        sql += " AND state = ?"
        args.append(state)
    rows = [_row(r) for r in conn.execute(sql + " ORDER BY created_at DESC, id", args).fetchall()]
    for r in rows:
        r["proposal"] = _proposal_for(conn, r["id"]) if r["state"] == "proposed_change" else None
    return {"questions": rows, "count": len(rows)}


def _event(
    conn: duckdb.DuckDBPyConnection,
    q: dict[str, Any],
    event: str,
    to: str,
    version: int,
    actor: str,
    key: str,
    reason: str | None,
) -> None:
    nid = research.note(
        conn,
        AUTHOR,
        "note",
        f"Coach question {q['id'][:8]}: {q['state'] if event != 'created' else 'new'} to {to}",
        reason or "",
        ref=q["id"],
        data={
            "type": "coach_question_event",
            "event": event,
            "event_key": key,
            "question_id": q["id"],
            "fingerprint": q["fingerprint"],
            "owner": q["owner"],
            "from": None if event == "created" else q["state"],
            "to": to,
            "version": version,
        },
    )
    conn.execute(
        "INSERT INTO coach_question_events (event_key, question_id, event, from_state, to_state, "
        "version, actor, reason, note_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            key,
            q["id"],
            event,
            None if event == "created" else q["state"],
            to,
            version,
            actor,
            reason,
            nid,
        ],
    )


def _seen(conn: duckdb.DuckDBPyConnection, key: str) -> bool:
    return (
        conn.execute("SELECT 1 FROM coach_question_events WHERE event_key = ?", [key]).fetchone()
        is not None
    )


def _move(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    to: str,
    expected_version: int,
    actor: str,
    event: str,
    key: str | None,
    reason: str | None = None,
    now: datetime | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Check version and transition, update the row, record the event. Replays are no-ops."""
    key = key or f"{qid}:{event}:{expected_version}"
    q = _fetch(conn, qid)
    if _seen(conn, key):
        return q | {"idempotent": True}
    if q["version"] != expected_version:
        raise Conflict(f"stale version: expected {expected_version}, current {q['version']}", q)
    if to not in TRANSITIONS.get(q["state"], frozenset()):
        raise Conflict(f"cannot go from {q['state']} to {to}", q)
    sets = {"state": to, "version": q["version"] + 1, **fields}
    cols = ", ".join(f"{c} = ?" for c in sets) + ", updated_at = ?"
    conn.execute(
        f"UPDATE coach_questions SET {cols} WHERE id = ?",
        [*sets.values(), now or datetime.now().astimezone(), qid],
    )
    _event(conn, q, event, to, q["version"] + 1, actor, key, reason)
    return _fetch(conn, qid)


def create(
    conn: duckdb.DuckDBPyConnection,
    *,
    decision_key: str,
    subject_key: str,
    owner: str,
    question: str,
    phase: str,
    movement: str,
    outcome: str,
    comparator: str,
    horizon: str,
    candidate_actions: list[dict[str, str]],
    priority: int = 50,
    source_revision: str | None = None,
    evidence_refs: list[str] | None = None,
    next_review_at: datetime | None = None,
    expires_at: datetime | None = None,
) -> tuple[dict[str, Any], bool]:
    """Queue a question, or return the open one with the same fingerprint (created=False).

    Raises:
        ValueError: Bad owner, empty text, fewer than two distinct candidate actions, or an
            evidence reference that does not resolve.
    """
    if owner not in SPECIALISTS:
        raise ValueError(f"owner must be one of {', '.join(SPECIALISTS)}")
    if not question.strip() or not decision_key.strip() or not subject_key.strip():
        raise ValueError("question, decision_key and subject_key are required")
    keys = {a.get("key") for a in candidate_actions if a.get("key") and a.get("label")}
    if len(keys) < 2:
        raise ValueError("record the decision and at least two candidate actions that would differ")
    if not 0 <= priority <= 100:
        raise ValueError("priority must be between 0 and 100")
    refs = evidence_refs or []
    _resolve(conn, refs)
    fp = fingerprint(phase, movement, outcome, comparator, horizon)
    ph = ",".join("?" * len(TERMINAL))
    open_ = conn.execute(
        f"SELECT id FROM coach_questions WHERE fingerprint = ? AND state NOT IN ({ph})",
        [fp, *sorted(TERMINAL)],
    ).fetchone()
    if open_:
        return _fetch(conn, open_[0]), False
    qid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO coach_questions (id, decision_key, subject_key, owner, question, phase, movement, "
        "outcome, comparator, horizon, fingerprint, priority, next_review_at, expires_at, source_revision, "
        "evidence_refs, candidate_actions) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            qid, decision_key.strip(), subject_key.strip(), owner, question.strip(), phase.strip().lower(),
            movement.strip().lower(), outcome.strip().lower(), comparator.strip().lower(),
            horizon.strip().lower(), fp, priority, next_review_at, expires_at, source_revision,
            json.dumps(refs), json.dumps(candidate_actions),
        ],
    )  # fmt: skip
    q = _fetch(conn, qid)
    _event(conn, q, "created", "queued", 1, AUTHOR, f"{qid}:created", None)
    return _fetch(conn, qid), True


# ── Reference resolution ────────────────────────────────────────────────────

_RESOLVERS: dict[str, tuple[str, str]] = {
    "workout": ("SELECT started_at FROM workouts WHERE id = ?", "ts"),
    "cardio": ("SELECT date FROM cardio_sessions WHERE id = ?", "date"),
    "notebook": ("SELECT written_at FROM research_notebook WHERE id = ?", "ts"),
    "question": ("SELECT created_at FROM coach_questions WHERE id = ?", "ts"),
}


def _resolve(conn: duckdb.DuckDBPyConnection, refs: list[str]) -> dict[str, Any]:
    """Resolve ``kind:id`` references to real rows; raise ValueError naming the first bad one."""
    if len(refs) > MAX_SOURCES:
        raise ValueError(f"at most {MAX_SOURCES} source references")
    dates: list[date] = []
    for ref in refs:
        kind, _, rid = str(ref).partition(":")
        if kind == "plan":
            d, _, rev = rid.partition(":")
            try:
                pd, rv = date.fromisoformat(d), int(rev)
            except ValueError as exc:
                raise ValueError(
                    f"bad plan reference {ref!r}; use plan:YYYY-MM-DD:revision"
                ) from exc
            row = conn.execute(
                "SELECT plan_date FROM plan_revisions WHERE plan_date = ? AND revision = ?",
                [pd, rv],
            ).fetchone()
            hit = row[0] if row else None
        elif kind in _RESOLVERS and rid:
            row = conn.execute(_RESOLVERS[kind][0], [rid]).fetchone()
            hit = row[0] if row else None
            if isinstance(hit, datetime):
                hit = local_date(hit)
        else:
            raise ValueError(f"unknown reference kind in {ref!r}")
        if hit is None:
            raise ValueError(f"reference {ref!r} does not resolve to a stored record")
        dates.append(hit)
    return {
        "resolved": len(refs),
        "refs": list(refs),
        "span": {"from": str(min(dates)), "to": str(max(dates))} if dates else None,
    }


# ── Transitions ─────────────────────────────────────────────────────────────


def claim(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    owner: str,
    expected_version: int,
    event_key: str | None = None,
) -> dict[str, Any]:
    """queued to assigned. Only the owning specialist may claim; a second claim is a conflict."""
    q = _fetch(conn, qid)
    if owner != q["owner"]:
        raise ValueError(f"this question belongs to {q['owner']}, not {owner}")
    return _move(conn, qid, "assigned", expected_version, owner, "claim", event_key)


def _clean_reply(
    conn: duckdb.DuckDBPyConnection, q: dict[str, Any], r: dict[str, Any], today: date
) -> dict[str, Any]:
    kind = r.get("kind")
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    src = r.get("source_ids") or []
    if not isinstance(src, list) or not all(isinstance(s, str) for s in src):
        raise ValueError("source_ids must be a list of 'kind:id' strings")
    if kind in NEEDS_SOURCES and not src:
        raise ValueError(f"a {kind} answer needs at least one source reference")
    verified = _resolve(conn, src)
    miss = r.get("missing_fields") or []
    if not isinstance(miss, list) or not all(
        isinstance(m, str) and 0 < len(m) <= MAX_TEXT for m in miss
    ):
        raise ValueError("missing_fields must be a list of short strings")
    if kind in NEEDS_MISSING and not miss:
        raise ValueError(f"a {kind} answer must name the missing fields")
    n = r.get("eligible_n")
    if n is not None and (isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 1_000_000):
        raise ValueError("eligible_n must be a non-negative whole number")
    exc = r.get("exclusions") or {}
    if not isinstance(exc, dict) or not all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0
        for k, v in exc.items()
    ):
        raise ValueError("exclusions must map a reason to a non-negative count")
    est = r.get("estimate")
    if est is not None:
        v, unit, iv = est.get("value"), est.get("unit"), est.get("interval")
        if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
            raise ValueError("estimate.value must be a finite number")
        if unit not in UNITS:
            raise ValueError(f"estimate.unit must be one of {', '.join(sorted(UNITS))}")
        if iv is not None and not (
            isinstance(iv, list)
            and len(iv) == 2
            and all(isinstance(x, int | float) and math.isfinite(x) for x in iv)
            and iv[0] <= v <= iv[1]
        ):
            raise ValueError("estimate.interval must be [low, high] containing the value")
    vd = r.get("valid_dates")
    if vd is not None:
        try:
            lo, hi = date.fromisoformat(vd["from"]), date.fromisoformat(vd["to"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("valid_dates must be {from, to} as YYYY-MM-DD") from exc
        if lo > hi or hi > today:
            raise ValueError("valid_dates must run forward and not end in the future")
    lim = r.get("limitations") or []
    if (
        not isinstance(lim, list)
        or len(lim) > 10
        or not all(isinstance(x, str) and len(x) <= MAX_TEXT for x in lim)
    ):
        raise ValueError("limitations must be at most 10 short strings")
    allowed = {a["key"] for a in q["candidate_actions"]} | {"none"}
    act = r.get("allowable_action", "none")
    if act not in allowed:
        raise ValueError(
            "allowable_action must be one of the question's candidate actions or 'none'"
        )
    rv = r.get("review_date")
    review = None
    if rv is not None:
        try:
            review = date.fromisoformat(rv)
        except (TypeError, ValueError) as exc:
            raise ValueError("review_date must be YYYY-MM-DD") from exc
        if not today < review <= today + timedelta(days=MAX_REVIEW_DAYS):
            raise ValueError(f"review_date must be within the next {MAX_REVIEW_DAYS} days")
    return {
        "kind": kind,
        "verified": verified,
        "reported": {"eligible_n": n, "exclusions": exc, "estimate": est, "valid_dates": vd},
        "unverified_text": {"limitations": lim},
        "missing_fields": miss,
        "allowable_action": act,
        "review_date": str(review) if review else None,
    }


def answer(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    reply: dict[str, Any],
    owner: str,
    event_key: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """assigned to answered, needs_data, inconclusive or blocked, from a validated reply.

    A reply whose content fails validation is rejected once, visibly: the question moves to
    ``blocked`` with the reason and ``{"ok": False, "reason": ...}`` comes back, so the
    specialist cannot loop on it. A reply for the wrong question, version or state raises.

    Raises:
        NotFound: Unknown question. Conflict: wrong state or stale version.
        ValueError: The caller is not the owner or the reply names another question.
    """
    now = now or datetime.now().astimezone()
    q = _fetch(conn, qid)
    if owner != q["owner"]:
        raise ValueError(f"this question belongs to {q['owner']}, not {owner}")
    if reply.get("question_id") != qid:
        raise ValueError("reply.question_id does not match this question")
    version = reply.get("version")
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError("reply.version is required")
    key = event_key or f"{qid}:answer:{version}"
    if _seen(conn, key):
        return {"ok": True, "idempotent": True, "question": q}
    if q["version"] != version:
        raise Conflict(f"stale version: expected {version}, current {q['version']}", q)
    if q["state"] != "assigned":
        raise Conflict(f"cannot answer a question that is {q['state']}", q)
    try:
        clean = _clean_reply(conn, q, reply, pacific_today(now))
    except ValueError as exc:
        reason = f"answer rejected: {exc}"
        moved = _move(
            conn, qid, "blocked", version, owner, "answer_rejected", key, reason, now,
            missing_inputs=json.dumps(["a valid reply"]),
        )  # fmt: skip
        return {"ok": False, "reason": reason, "question": moved}
    to = KIND_STATE[clean["kind"]]
    review = (
        datetime.fromisoformat(clean["review_date"]).astimezone() if clean["review_date"] else None
    )
    expires = review or now + timedelta(days=ADVISORY_EXPIRY_DAYS)
    moved = _move(
        conn, qid, to, version, owner, "answer", key, None, now,
        answer_kind=clean["kind"], answer_refs=json.dumps(clean),
        missing_inputs=json.dumps(clean["missing_fields"]), next_review_at=review, expires_at=expires,
    )  # fmt: skip
    if clean["kind"] == "preference_needed":
        ask_budget.log_shown(conn, now, "coach_question", q["subject_key"])
    return {"ok": True, "question": moved}


def reopen(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    observation: str,
    expected_version: int,
    actor: str,
    event_key: str | None = None,
) -> dict[str, Any]:
    """needs_data, inconclusive or blocked back to queued, on a new observation that resolves."""
    _resolve(conn, [observation])
    return _move(
        conn,
        qid,
        "queued",
        expected_version,
        actor,
        "reopen",
        event_key,
        f"new observation {observation}",
    )


def settle(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    to: str,
    expected_version: int,
    actor: str,
    event_key: str | None = None,
) -> dict[str, Any]:
    """answered to applied_to_explanation or closed; the answer is kept."""
    if to not in ("applied_to_explanation", "closed"):
        raise ValueError("to must be applied_to_explanation or closed")
    return _move(conn, qid, to, expected_version, actor, "settle", event_key)


def retire(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    to: str,
    reason: str,
    expected_version: int,
    actor: str,
    event_key: str | None = None,
) -> dict[str, Any]:
    """Any open question to expired or superseded, with a stated reason."""
    if to not in _RETIRE:
        raise ValueError("to must be expired or superseded")
    if not reason.strip():
        raise ValueError("a reason is required")
    return _move(conn, qid, to, expected_version, actor, to, event_key, reason.strip())


def expire_due(conn: duckdb.DuckDBPyConnection, now: datetime | None = None) -> int:
    """Expire open questions past their expiry; returns how many."""
    now = now or datetime.now().astimezone()
    ph = ",".join("?" * len(TERMINAL))
    rows = conn.execute(
        f"SELECT id, version FROM coach_questions WHERE expires_at < ? AND state NOT IN ({ph})",
        [now, *sorted(TERMINAL)],
    ).fetchall()
    for qid, ver in rows:
        retire(conn, qid, "expired", "expiry reached", ver, AUTHOR, f"{qid}:expire:{ver}")
    return len(rows)


def propose(
    conn: duckdb.DuckDBPyConnection,
    qid: str,
    expected_version: int,
    proposal: dict[str, Any],
    actor: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """answered to proposed_change, storing the Current vs Proposed comparison."""
    now = now or datetime.now().astimezone()
    for k in ("current", "proposed", "scope", "reason"):
        if not proposal.get(k):
            raise ValueError(f"proposal.{k} is required")
    if proposal["current"] == proposal["proposed"]:
        raise ValueError("a proposal must differ from the current setting")
    q = _move(
        conn,
        qid,
        "proposed_change",
        expected_version,
        actor,
        "propose",
        None,
        proposal["reason"],
        now,
    )
    if q.get("idempotent"):
        return get(conn, qid)
    conn.execute(
        "INSERT INTO coach_proposals (id, question_id, current_json, proposed_json, scope, reason, expires_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            str(uuid.uuid4()), qid, json.dumps(proposal["current"]), json.dumps(proposal["proposed"]),
            str(proposal["scope"]), str(proposal["reason"]), now + timedelta(days=ADVISORY_EXPIRY_DAYS),
        ],
    )  # fmt: skip
    return get(conn, qid)


def decide(
    conn: duckdb.DuckDBPyConnection,
    proposal_id: str,
    decision: str,
    expected_version: int,
    actor: str,
    event_key: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """approve or decline a pending proposal; a declined one stays closed.

    Raises:
        NotFound: Unknown proposal. Conflict: stale version, already decided, or expired.
        ValueError: Decision is not approve or decline.
    """
    if decision not in ("approve", "decline"):
        raise ValueError("decision must be approve or decline")
    now = now or datetime.now().astimezone()
    p = conn.execute(
        "SELECT question_id, state, version, expires_at FROM coach_proposals WHERE id = ?",
        [proposal_id],
    ).fetchone()
    if p is None:
        raise NotFound(f"no proposal {proposal_id}")
    qid, state, ver, exp = p
    key = event_key or f"{proposal_id}:decision:{expected_version}"
    if _seen(conn, key):
        return get(conn, qid) | {"idempotent": True}
    if ver != expected_version:
        raise Conflict(f"stale version: expected {expected_version}, current {ver}", get(conn, qid))
    if state != "pending":
        raise Conflict(f"proposal already {state}", get(conn, qid))
    if exp < now:
        q = _fetch(conn, qid)
        retire(conn, qid, "expired", "proposal expired before a decision", q["version"], AUTHOR)
        raise Conflict("proposal expired", get(conn, qid))
    q = _fetch(conn, qid)
    to = "approved" if decision == "approve" else "declined"
    _move(conn, qid, to, q["version"], actor, "decision", key, decision, now)
    conn.execute(
        "UPDATE coach_proposals SET state = ?, version = version + 1, decided_at = ? WHERE id = ?",
        [to, now, proposal_id],
    )
    return get(conn, qid)


def queue_p4_questions(
    conn: duckdb.DuckDBPyConnection, today: date | None = None
) -> dict[str, int]:
    """Queue one question per movement Rob keeps changing; the scheduler may call this.

    Source is ``execution_features.p4_candidates``. Idempotent (the fingerprint returns
    the open question) and skips movements Rob asked not to be asked about. Queueing is
    not asking: the one-a-day budget applies when a question is shown.

    Returns:
        Counts of ``created``, ``existing`` and ``opted_out``.
    """
    from shc.training import execution_features

    today = today or pacific_today()
    counts = {"created": 0, "existing": 0, "opted_out": 0}
    for c in execution_features.p4_candidates(conn, today):
        key = f"p4:{c['movement']}"
        if conn.execute("SELECT 1 FROM ask_optout WHERE subject_key = ?", [key]).fetchone():
            counts["opted_out"] += 1
            continue
        _, made = create(
            conn,
            decision_key=f"p4:{c['movement']}:{c['dates'][0]}",
            subject_key=key,
            owner="hypertrophy",
            question=(
                f"Rob changed {c['movement']} in {c['changed']} of the last 3 delivered "
                "sessions. Should the prescription follow what he does?"
            ),
            phase="execution",
            movement=c["movement"],
            outcome="prescription_fit",
            comparator="delivered_vs_executed",
            horizon="next_session",
            candidate_actions=[
                {"key": "keep", "label": "Keep the current prescription"},
                {"key": "follow", "label": "Adopt the executed version"},
            ],
        )
        counts["created" if made else "existing"] += 1
    return counts
