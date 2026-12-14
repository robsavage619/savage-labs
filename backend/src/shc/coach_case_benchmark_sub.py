"""Database path for the ``benchmark-substituted-twice`` case.

Given a case's ``inputs.benchmark_history`` (a plan, its delivered dates and the opener Rob
logged each day), this runs the engine over the seeded rows and reports what it found:

* ``execution_features.process`` records one state per planned movement per delivered date.
* ``repeat_substitution`` (a producer code) when the benchmark, the plan's first movement,
  is a ``p4_candidates`` entry with at least two ``substituted`` states in its last three
  verified prescriptions. ``CHANGED`` also counts omitted and unavailable, which is wider.
* ``questions_asked``: the P4 questions ``coach_questions.queue_p4_questions`` holds for
  that movement. The one-a-day show limit belongs to ``ask_budget`` and is not asserted.
* ``aliases_checked``: true only when the alias map loaded and no alias spelling leaked into
  the stored states as its own movement (the failure mode of an engine that ignores it).

``claims`` stay empty: ``execution_features.history`` states its counts are not a preference.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import duckdb

from shc import coach_questions as cq
from shc.research_coverage import _aliases
from shc.training import execution_features as ef
from shc.training.execution import movement_key, plan_exercises

SUBSTITUTIONS_NEEDED = 2

_ASK_BUDGET_NOT_RUN = (
    "ask budget: the one-a-day show limit is applied when a question is shown, not queued"
)


def apply(
    fx: dict[str, Any], conn: duckdb.DuckDBPyConnection, out: dict[str, Any], today: date
) -> None:
    """Add the case's facts, reason code and empty claims to ``out`` in place.

    Args:
        fx: The case; reads ``inputs.benchmark_history`` (a no-op without it).
        conn: Isolated seeded connection. ``process`` and ``queue_p4_questions`` write to it.
        out: The decision ``coach_producer._base`` built.
        today: The case's ``as_of`` date.
    """
    hist = (fx.get("inputs") or {}).get("benchmark_history")
    if not hist:
        return
    alias = _aliases(conn)
    days = sorted(date.fromisoformat(d) for d in hist["dates"])
    ef.process(conn, days[0], days[-1] + timedelta(days=1))
    named = [e["name"] for e in plan_exercises(hist["plan"]) if e.get("name")]
    benchmark = movement_key(named[0], alias)

    cand = next((c for c in ef.p4_candidates(conn, today) if c["movement"] == benchmark), None)
    swaps = sum(s == "substituted" for s in (cand or {}).get("states", []))
    if swaps >= SUBSTITUTIONS_NEEDED:
        out["reason_codes"].append("repeat_substitution")

    queued = cq.queue_p4_questions(conn, today)
    held = 0
    if queued["created"] + queued["existing"]:
        row = conn.execute(
            "SELECT count(*) FROM coach_questions WHERE subject_key = ?", [f"p4:{benchmark}"]
        ).fetchone()
        held = row[0] if row else 0

    stored = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT movement FROM execution_features WHERE plan_date BETWEEN ? AND ?",
            [days[0], days[-1]],
        ).fetchall()
    }
    out["facts"]["aliases_checked"] = bool(alias) and not stored & alias.keys()
    out["facts"]["questions_asked"] = int(held)
    out["claims"] = []
    engine = out["engine"]
    engine["not_run"] = [n for n in engine["not_run"] if not n.startswith("ask budget")]
    engine["not_run"].append(_ASK_BUDGET_NOT_RUN)
    engine["benchmark"] = {
        "movement": benchmark,
        "states": (cand or {}).get("states"),
        "queued": queued,
    }
