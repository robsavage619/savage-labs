"""Weekly research conference: what the lab actually did, one Monday-start Pacific week.

A deterministic report over recorded artifacts. Every statement names its source entity
and date and carries the real author on record (the four specialists by their live IDs,
or the analyst, methodologist and runner as recorded). No staff, conversations, model
calls, emails or notifications are created, and no block-experiment result is read.
Counts come from timestamped events; a transition nobody recorded is unavailable.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import research, research_coverage, research_team

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
KIND = "conference"
DEFINITION_VERSION = 1
LENSES = ("discovery", "methods", "replication", "simulation", "director")
GENERATED_AUTHORS = ("director", "conference", "journal")  # editions never cite themselves
_NOTEBOOK_LENS = {
    "proposal": "discovery",
    "exploration": "discovery",
    "review": "methods",
    "rejection": "methods",
    "objection": "methods",
    "retirement": "director",
    "agenda": "director",
    "roadmap": "director",
}
_HEARTBEAT_KINDS = ("nightly", "error")


def monday_of(d: date) -> date:
    """Monday on or before `d`."""
    return d - timedelta(days=d.weekday())


def last_complete_week(today: date) -> date:
    """Start of the last Monday-to-Sunday week that has ended."""
    return monday_of(today) - timedelta(days=7)


def validate_week(week: date, today: date) -> date:
    """A Monday whose Sunday is already past.

    Raises:
        ValueError: Not a Monday, or the week has not finished.
    """
    if week.weekday() != 0:
        raise ValueError("week must be a Monday")
    if week + timedelta(days=7) > monday_of(today):
        raise ValueError("week has not finished; pick a complete week")
    return week


def bounds(week: date) -> tuple[datetime, datetime]:
    """Pacific midnight to Pacific midnight, so a DST week is 167 or 169 hours, not 168."""
    return (
        datetime.combine(week, time.min, PT),
        datetime.combine(week + timedelta(days=7), time.min, PT),
    )


def _pt_date(ts: datetime) -> str:
    return ts.astimezone(PT).date().isoformat()


def statement(
    kind: str, lens: str, entity_type: str, entity_id: str, when: str, text: str, author: str | None
) -> dict[str, Any]:
    """One assertion: it names its source so the UI can open it."""
    return {
        "id": f"{entity_type}:{entity_id}",
        "kind": kind,
        "lens": lens,
        "date": when,
        "author": author,
        "text": text,
        "source": {"type": entity_type, "id": entity_id},
    }


def split_results(results: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    """Completed work (first result, or one that changed the verdict) versus reruns.

    `results` are one hypothesis's rows in time order, each with ``prior_verdict``
    (the verdict of the result before it, or None).
    """
    done = [r for r in results if r["prior_verdict"] != r["verdict"]]
    return done, [r for r in results if r["prior_verdict"] == r["verdict"]]


def content_hash(week: date, manifest: list[dict], statements: list[dict]) -> str:
    """Hash of the inputs and findings only: generated_at and state snapshots stay out."""
    body = json.dumps(
        {"v": DEFINITION_VERSION, "week": week.isoformat(), "manifest": manifest, "s": statements},
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()


def _notebook(conn: duckdb.DuckDBPyConnection, lo: datetime, hi: datetime) -> tuple[list, list]:
    stmts, beats = [], []
    rows = conn.execute(
        "SELECT id, written_at, author, kind, title, body FROM research_notebook "
        "WHERE written_at >= ? AND written_at < ? ORDER BY written_at, id",
        [lo, hi],
    ).fetchall()
    for nid, at, author, kind, title, body in rows:
        if author in GENERATED_AUTHORS or title.startswith("Research Director weekly"):
            continue
        when = _pt_date(at)
        if kind in _HEARTBEAT_KINDS:
            beats.append({"id": f"research_notebook:{nid}", "kind": kind, "date": when})
        elif kind == "agenda":
            lines = [x for x in (body or "").splitlines() if x.startswith(("Priority", "Opened"))]
            for i, line in enumerate(lines):
                stmts.append(
                    statement(
                        "priority_change",
                        "director",
                        "research_notebook",
                        f"{nid}#{i}",
                        when,
                        line,
                        author,
                    )
                )
            if not lines:
                stmts.append(
                    statement(
                        "agenda_update", "director", "research_notebook", nid, when, title, author
                    )
                )
        elif kind in _NOTEBOOK_LENS:
            stmts.append(
                statement(kind, _NOTEBOOK_LENS[kind], "research_notebook", nid, when, title, author)
            )
    return stmts, beats


def _results(conn: duckdb.DuckDBPyConnection, lo: datetime, hi: datetime) -> tuple[list, list]:
    stmts: list[dict] = []
    beats: list[dict] = []
    rows = conn.execute(
        "SELECT r.id, r.run_at, r.verdict, r.power, h.slug, h.id, "
        "lag(r.verdict) OVER (PARTITION BY r.hypothesis_id ORDER BY r.run_at, r.id) "
        "FROM research_results r JOIN research_hypotheses h ON h.id = r.hypothesis_id"
    ).fetchall()
    for rid, at, verdict, power, slug, _hid, prior in rows:
        if not lo <= at < hi:
            continue
        r = {
            "id": rid,
            "at": at,
            "verdict": verdict,
            "prior_verdict": prior,
            "slug": slug,
            "power": power,
        }
        if split_results([r])[1]:
            beats.append({"id": f"research_results:{rid}", "kind": "rerun", "date": _pt_date(at)})
            continue
        look = bool(power) and json.loads(power).get("look") is not None
        text = f"{slug}: {verdict}" + (" (read at a planned look)" if look else "")
        stmts.append(
            statement(
                "result",
                "replication" if look else "discovery",
                "research_results",
                rid,
                _pt_date(at),
                text,
                "runner",
            )
        )
    return stmts, beats


def _challenges(conn: duckdb.DuckDBPyConnection, lo: datetime, hi: datetime) -> list[dict]:
    return [
        statement(
            "challenge",
            "methods",
            "research_challenges",
            cid,
            _pt_date(at),
            f"{slug} / {check}: {status}",
            "adversary",
        )
        for cid, at, check, status, slug in conn.execute(
            "SELECT c.id, c.created_at, c.check_id, c.status, h.slug FROM research_challenges c "
            "JOIN research_hypotheses h ON h.id = c.hypothesis_id "
            "WHERE c.created_at >= ? AND c.created_at < ? AND c.status IN ('invalid', 'fragile') "
            "ORDER BY c.created_at, c.id",
            [lo, hi],
        ).fetchall()
    ]


def _starts(conn: duckdb.DuckDBPyConnection, week: date) -> list[dict]:
    return [
        statement(
            "study_started",
            "director",
            "experiments",
            str(i),
            str(d),
            f"Study {slug} started",
            None,
        )
        for i, slug, d in conn.execute(
            "SELECT id, slug, started_on FROM experiments WHERE started_on >= ? AND started_on < ? "
            "AND status <> 'approved' ORDER BY started_on, slug",
            [week, week + timedelta(days=7)],
        ).fetchall()
    ]


def _forecast_errors(conn: duckdb.DuckDBPyConnection, week: date) -> list[dict]:
    rows = conn.execute(
        "SELECT p.target, p.model_id, count(*), avg(abs(p.prediction - o.actual)) "
        "FROM shadow_predictions p JOIN shadow_outcomes o "
        "ON o.target_date = p.target_date AND o.target = p.target AND o.status = 'observed' "
        "AND o.revision = (SELECT max(revision) FROM shadow_outcomes x "
        "WHERE x.target_date = o.target_date AND x.target = o.target) "
        "WHERE p.target_date >= ? AND p.target_date < ? AND p.prediction IS NOT NULL "
        "AND p.version = (SELECT max(version) FROM shadow_predictions y WHERE y.target_date = p.target_date "
        "AND y.target = p.target AND y.model_id = p.model_id) "
        "GROUP BY 1, 2 ORDER BY 1, 2",
        [week, week + timedelta(days=7)],
    ).fetchall()
    return [
        statement(
            "forecast_error",
            "methods",
            "shadow",
            f"{t}:{m}:{week}",
            week.isoformat(),
            f"{t} / {m}: mean absolute error {err:.2f} over {n} scored day(s)",
            None,
        )
        for t, m, n, err in rows
    ]


def _blockers(conn: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """State when the edition was generated; never projected back into the week."""
    waiting = conn.execute(
        "SELECT id, slug, created_at FROM research_hypotheses WHERE status = 'proposed' ORDER BY created_at"
    ).fetchall()
    plan = research.roadmap(conn)
    needs = [q for q in (plan or {}).get("questions", []) if q["status"] == "open" and q["needs"]]
    return {
        "basis": "state at generation, not part of the week's events",
        "awaiting_review": [{"id": i, "slug": s, "since": _pt_date(c)} for i, s, c in waiting],
        "roadmap_needs": [{"id": q["id"], "needs": q["needs"]} for q in needs],
    }


def assemble(conn: duckdb.DuckDBPyConnection, week: date) -> dict[str, Any]:
    """Statements, heartbeats, manifest and hash for one complete week."""
    lo, hi = bounds(week)
    nb, nb_beats = _notebook(conn, lo, hi)
    rs, rs_beats = _results(conn, lo, hi)
    stmts = [
        *nb,
        *rs,
        *_challenges(conn, lo, hi),
        *_starts(conn, week),
        *_forecast_errors(conn, week),
    ]
    stmts.sort(key=lambda s: (s["date"], s["id"]))
    manifest = sorted(
        ({"type": s["source"]["type"], "id": s["source"]["id"], "date": s["date"]} for s in stmts),
        key=lambda m: (m["type"], m["id"]),
    )
    beats = sorted([*nb_beats, *rs_beats], key=lambda b: b["id"])
    return {
        "statements": stmts,
        "heartbeats": beats,
        "manifest": manifest,
        "hash": content_hash(week, manifest, stmts),
    }


def _payload(conn: duckdb.DuckDBPyConnection, week: date, a: dict[str, Any]) -> dict[str, Any]:
    stmts = a["statements"]
    lenses = {k: [s["id"] for s in stmts if s["lens"] == k] for k in LENSES}
    people = {k: [s["id"] for s in stmts if s["author"] == k] for k in research_team.RESEARCHERS}
    return {
        "week_start": week.isoformat(),
        "week_end": (week + timedelta(days=6)).isoformat(),
        "statements": stmts,
        "lenses": lenses,
        "specialists": {
            k: {"name": v["name"], "statements": people[k]}
            for k, v in research_team.RESEARCHERS.items()
        },
        "heartbeats": {
            "count": len(a["heartbeats"]),
            "items": a["heartbeats"],
            "note": "job runs and unchanged reruns; not findings",
        },
        "unavailable": {
            "study_end_dates": "no end-date event is recorded for studies, so the active set at week end cannot be rebuilt",
            "simulation": "no simulation artifacts exist yet",
        },
        "no_work_recorded": not stmts,
        "blockers": _blockers(conn),
    }


def latest_edition(conn: duckdb.DuckDBPyConnection, week: date) -> dict[str, Any] | None:
    r = conn.execute(
        "SELECT revision, generated_at, content_hash, payload FROM research_editions "
        "WHERE kind = ? AND period_start = ? ORDER BY revision DESC LIMIT 1",
        [KIND, week],
    ).fetchone()
    return (
        None
        if r is None
        else {
            "revision": r[0],
            "generated_at": r[1],
            "content_hash": r[2],
            "payload": json.loads(r[3]),
        }
    )


def generate(
    conn: duckdb.DuckDBPyConnection, week: date, now: datetime | None = None
) -> dict[str, Any]:
    """Store this week's edition once; a changed source appends a labeled revision.

    Returns:
        ``{"week", "action": "created"|"unchanged"|"revised", "revision"}``.
    """
    now = now or datetime.now(PT)
    a = assemble(conn, week)
    prior = latest_edition(conn, week)
    if prior and prior["content_hash"] == a["hash"]:
        return {"week": week.isoformat(), "action": "unchanged", "revision": prior["revision"]}
    payload = _payload(conn, week, a)
    revision = (prior["revision"] + 1) if prior else 1
    if prior:
        payload["correction"] = (
            f"Revised: sources changed after revision {prior['revision']} was generated"
        )
    conn.execute(
        "INSERT INTO research_editions (kind, period_start, revision, period_end, generated_at, "
        "definition_version, source_manifest, payload, content_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            KIND,
            week,
            revision,
            week + timedelta(days=6),
            now,
            DEFINITION_VERSION,
            json.dumps(a["manifest"]),
            json.dumps(payload),
            a["hash"],
        ],
    )
    return {
        "week": week.isoformat(),
        "action": "revised" if prior else "created",
        "revision": revision,
    }


def generate_last_week(
    conn: duckdb.DuckDBPyConnection, now: datetime | None = None
) -> dict[str, Any]:
    """The Monday 07:00 Pacific job body."""
    now = now or datetime.now(PT)
    return generate(conn, last_complete_week(now.astimezone(PT).date()), now)


def build(
    conn: duckdb.DuckDBPyConnection, week: date | None = None, today: date | None = None
) -> dict[str, Any]:
    """Conference envelope: the stored edition if there is one, else a labeled preview. Read-only.

    Raises:
        ValueError: The week is not a finished Monday-start week.
    """
    today = today or datetime.now(PT).date()
    week = validate_week(week or last_complete_week(today), today)
    stored = latest_edition(conn, week)
    a = assemble(conn, week)
    if stored:
        payload, revision, label = stored["payload"], stored["revision"], "stored edition"
        stale = stored["content_hash"] != a["hash"]
    else:
        payload, revision, label, stale = (
            _payload(conn, week, a),
            None,
            "preview, not stored",
            False,
        )
    reasons = ["No work recorded this week."] if payload["no_work_recorded"] else []
    if stale:
        reasons.append(
            "Sources changed since this edition was generated; the next run appends a revision."
        )
    lo, hi = bounds(week)
    n = {
        "research_notebook": 0,
        "research_results": 0,
        "research_challenges": 0,
        "experiments": 0,
        "shadow": 0,
    }
    for s in payload["statements"]:
        n[s["source"]["type"]] = n.get(s["source"]["type"], 0) + 1
    return {
        "as_of": today.isoformat(),
        "generated_at": datetime.now().astimezone().isoformat(),
        "status": "stale" if stale else "descriptive",
        "reasons": reasons,
        "sources": [
            {
                "key": k,
                "first_date": week.isoformat(),
                "last_date": (week + timedelta(days=6)).isoformat(),
                "valid_dates": v,
                "unit": "entries",
                "definition_version": research_coverage.DICTIONARY_VERSION,
            }
            for k, v in sorted(n.items())
        ],
        "counts": {
            "raw": len(payload["statements"]) + payload["heartbeats"]["count"],
            "eligible": len(payload["statements"]),
            "excluded_by_reason": {"heartbeat": payload["heartbeats"]["count"]},
            "missing": {k: 1 for k in payload["unavailable"]},
            "independent_units": len({s["id"] for s in payload["statements"]}),
        },
        "data": payload
        | {
            "edition": {
                "label": label,
                "revision": revision,
                "window": [lo.isoformat(), hi.isoformat()],
            }
        },
    }
