"""Where the plan changes: planned vs performed by plan position, read-only (P5, shadow only).

Aggregates ``execution_features`` over verified revisions: per position in the plan, how many
delivered revisions planned it and what became of each. The server computes eligibility and
denominators; the client only renders them. Nothing here writes, scores, or edits a plan.

Paired sides are already one movement in ``execution_features`` (``movement_key`` drops the
side tag), so adherence counts a pair once; set accounting elsewhere keeps the sides apart.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc.coach_questions import TERMINAL
from shc.periods import pacific_today
from shc.training import execution_features as ef

PERFORMED = frozenset({"completed", "attempted", "performed"})
OMITTED = frozenset({"omitted", "unavailable", "deliberately_skipped"})
UNKNOWN = frozenset({"unknown", "no_session"})
MAX_WEEKS = 26

METHOD = (
    "Each delivered plan date counts once, using its latest revision. A position is a slot in "
    "the plan's exercise order. Eligible means the outcome is known: performed, substituted or "
    "omitted. Unknown (no matching session, or an ambiguous link) is shown apart and never "
    "counted as a skip. Revisions that never reached Hevy are excluded. A repeated change is "
    "flagged only when the same movement changed in 2 of its last 3 verified prescriptions."
)


def _bucket(state: str) -> str | None:
    if state in PERFORMED:
        return "performed"
    if state == "substituted":
        return "substituted"
    if state in OMITTED:
        return "omitted"
    if state in UNKNOWN:
        return "unknown"
    return None


def _open_question(conn: duckdb.DuckDBPyConnection, movement: str) -> str | None:
    ph = ",".join("?" * len(TERMINAL))
    row = conn.execute(
        f"SELECT id FROM coach_questions WHERE subject_key = ? AND state NOT IN ({ph}) "
        "ORDER BY created_at DESC LIMIT 1",
        [f"p4:{movement}", *sorted(TERMINAL)],
    ).fetchone()
    return row[0] if row else None


def build(
    conn: duckdb.DuckDBPyConnection,
    weeks: int = 8,
    today: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Per-position execution counts over the last ``weeks`` weeks, in the common envelope."""
    weeks = max(1, min(int(weeks), MAX_WEEKS))
    today = today or pacific_today()
    start = today - timedelta(days=weeks * 7)
    rows = conn.execute(
        """
        SELECT plan_date, revision, movement, state, planned_position, delivery_status
        FROM execution_features
        WHERE processing_version = ? AND plan_date > ? AND plan_date <= ?
          AND planned_position IS NOT NULL
        ORDER BY plan_date, revision DESC, planned_position
        """,
        [ef.PROCESSING_VERSION, start, today],
    ).fetchall()
    latest: dict[date, int] = {}
    for d, rev, *_ in rows:
        latest.setdefault(d, rev)
    not_delivered = {d for d, rev, _m, _s, _p, dl in rows if rev == latest[d] and dl != "delivered"}
    slots: dict[int, dict[str, Any]] = {}
    for d, rev, movement, state, pos, delivery in rows:
        if rev != latest[d] or delivery != "delivered":
            continue
        bucket = _bucket(state)
        if bucket is None:
            continue
        s = slots.setdefault(
            pos,
            {"position": pos, "counts": Counter(), "dates": [], "movements": Counter()},
        )
        s["counts"][bucket] += 1
        s["movements"][movement] += 1
        s["dates"].append(
            {"date": d.isoformat(), "revision": rev, "movement": movement, "state": state}
        )
    candidates = {c["movement"]: c for c in ef.p4_candidates(conn, today)}
    positions = []
    for pos in sorted(slots):
        s = slots[pos]
        c = s["counts"]
        eligible = c["performed"] + c["substituted"] + c["omitted"]
        planned = eligible + c["unknown"]
        names = [m for m, _ in s["movements"].most_common()]
        flag = None
        link = None
        for m in names:
            if m in candidates and eligible >= ef.MIN_VERIFIED:
                flag = {
                    "kind": "repeated_change",
                    "movement": m,
                    "changed": candidates[m]["changed"],
                    "of": candidates[m]["n"],
                }
                link = _open_question(conn, m)
                break
        positions.append(
            {
                "position": pos,
                "movement": names[0],
                "movements": names,
                "planned": planned,
                "eligible": eligible,
                "performed": c["performed"],
                "substituted": c["substituted"],
                "omitted": c["omitted"],
                "unknown": c["unknown"],
                "descriptive_only": eligible < ef.MIN_VERIFIED,
                "flag": flag,
                "question_id": link,
                "dates": sorted(s["dates"], key=lambda x: x["date"], reverse=True),
            }
        )
    verified = sum(p["eligible"] for p in positions)
    unplanned = conn.execute(
        "SELECT count(*) FROM execution_features WHERE processing_version = ? AND state = "
        "'unplanned' AND plan_date > ? AND plan_date <= ? AND delivery_status = 'delivered'",
        [ef.PROCESSING_VERSION, start, today],
    ).fetchone()
    now = now or datetime.now().astimezone()
    return {
        "as_of": str(today),
        "generated_at": now.isoformat(),
        "status": "descriptive" if verified else "insufficient",
        "reasons": [] if verified else ["no verified delivered revision has a known outcome yet"],
        "sources": ["execution_features"],
        "counts": {
            "raw": sum(p["planned"] for p in positions),
            "eligible": verified,
            "excluded_by_reason": {"not_delivered": len(not_delivered)},
            "missing": {"unknown_outcome": sum(p["unknown"] for p in positions)},
            "independent_units": len({d["date"] for p in positions for d in p["dates"]}),
        },
        "data": {
            "weeks": weeks,
            "from": str(start + timedelta(days=1)),
            "to": str(today),
            "positions": positions,
            "unplanned_movements": int(unplanned[0]) if unplanned else 0,
            "min_verified": ef.MIN_VERIFIED,
            "method": METHOD,
        },
    }
