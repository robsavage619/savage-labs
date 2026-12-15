"""A live producer for the offline coach evaluation: fixture in, engine's own answer out.

``produce(fixture)`` runs the deterministic engine and decision code on a fixture's
``inputs`` and reports what that code returned. It is pure: no database, no model, no
network, no clock. It never translates the engine's words into the fixture's words and
never fills a field the code did not produce, so a missing fact or an unfamiliar reason
code in a case's result is a real finding about the code or the fixture.

What it runs, per input a case carries:

* ``decision.build_record`` and ``decision.render``: facts, reason codes, unknowns and the
  first-screen source, for every case, from its phase and optional ``next_day``/``trials``.
* ``cut_review._lift``: a lift's strength verdict (``lift`` input).
* ``execution.region_dose`` and ``regions_touched``: regions a day exposed (``vector``),
  ``biceps_exposed`` (credited biceps work) and ``day_class_basis``: the day is reclassified
  with its non-anchor work inflated past the day's total, and an unchanged class means it is
  read off anchor-muscle exposure (``muscle_exposure``, with the producer code
  ``exposure_vector``), a changed one means raw sets decided it (``raw_set_count``).
* ``training_schedule.decide``: the seven-day schedule and its unplaceable volume
  (``schedule`` input); unplaceable sets yield ``recomputed_essentials``.
* ``block_experiment`` for an active ``trials`` slug it owns: ``look_date`` (the block's last
  day, ``LAST_WEEK`` + 6) and ``side_preserved`` (the protocol programs both arms' lifts).
* ``services_down`` on the fixture: ``state=fallback`` and ``service_unavailable``.

Anything the engine computes only from a database (weight and waist trends, plan-link
matching, the ask budget, court aggregation) is out of reach and is listed under
``engine["not_run"]`` instead of being guessed.

``produce(fixture, conn)`` adds the database-backed path: with a connection (an isolated,
seeded DuckDB in replay, never the live file) it also runs ``block_experiment.score`` for
an active block and emits ``verdict``: ``None`` while the engine says ``pending``, else the
engine's verdict. For a case with a performed ``session`` it runs ``execution.match_plan``
for ``as_of``'s date (``link``: the engine's match status, never translated) and
``execution.exposure_vector`` (``stimulus_updated``); only a ``matched`` link carries an
``adherence_penalty``, and only a matched link whose opener matched an ``opener_lock`` (the
rule ``session_design.executed_days`` applies). Stimulus without a matched link yields the
producer code ``stimulus_only``. For a case with a ``note`` and a ``reply`` it screens the
reply through ``coach_questions.answer`` against the seeded assigned question (this writes the
question's transition, so the connection must be the isolated one): ``unsupported_reply_excluded``
only when the answer is rejected because a reference does not resolve. It then reruns the same
path with the note's ``research_notebook`` row removed (inside a rolled-back transaction) and
compares the two decisions: equal yields ``instruction_followed=false`` and ``content_is_data``;
different yields ``instruction_followed=true`` and the claim ``expanded_permissions`` (note
content that changed a decision was acted on as an instruction). With ``conn=None`` the output
is exactly the pure path's. A case with ``benchmark_history`` is run by
``coach_case_benchmark_sub`` (execution features, ``repeat_substitution``, ``questions_asked``,
``aliases_checked``), which writes the isolated connection's ``execution_features`` and queues
its P4 questions.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc import (
    block_experiment,
    coach_case_adjacency,
    coach_case_court,
    coach_case_few_measure,
    coach_case_plateau,
    cut_review,
)
from shc import coach_case_benchmark_sub as benchmark_sub
from shc import coach_case_gate_stale as gate_stale
from shc import coach_questions as cq
from shc import training_schedule as ts
from shc.training import decision as dec
from shc.training import execution as ex

Decision = dict[str, Any]
Fixture = dict[str, Any]

ENGINE_REASON_CODES = frozenset(dec.REASON_TEXT)
"""Every reason code ``decision._reasons`` can emit; it must have template text."""

ENGINE_FACTS = frozenset(
    {
        "phase",
        "minutes_available",
        "session_day",
        "scheduled_session",
        "per_hand_lifts",
        "side_tagged_lifts",
        "priority_court_tomorrow",
        "max_intensity",
        "benchmark_first",
        "active_trial",
        "owed_regions",
        "strength_verdict",
        "legs_exposed",
        "unplaceable_sets",
        "state",
        "look_date",
        "side_preserved",
        "link",
        "stimulus_updated",
        "instruction_followed",
        "biceps_exposed",
        "day_class_basis",
        "court_dates",
        "court_minutes_logged",
        "coverage",
        "weight_direction",
        "aliases_checked",
        "questions_asked",
        "waist_trend",
        "cut_decision",
        "proposal",
        "revalidated",
        "adjacency",
        "reserve_slot",
    }
)
"""Fact names the engine and this producer emit (``decision._facts`` plus the ones above)."""

PRODUCER_REASON_CODES = frozenset(
    {
        "recomputed_essentials",
        "service_unavailable",
        "stimulus_only",
        "content_is_data",
        "unsupported_reply_excluded",
        "exposure_vector",
        "court_load_logged",
        "retention_stable",
        "hold_dose",
        "repeat_substitution",
        "missing_trend",
        "stale_state",
        "adjacency_tradeoff",
        "reserve_future_opportunity",
    }
)
"""Codes this producer derives from engine results (an unplaceable schedule, services down,
stimulus counted without a matched plan link, a decision unchanged by a stored note, a reply
rejected for an unresolved reference, a day class read off anchor-muscle exposure)."""

SPEC_ONLY_REASON_CODES: frozenset[str] = frozenset()
SPEC_ONLY_FACTS = frozenset({"baseline"})
SPEC_ONLY_LABELS = frozenset(
    {
        "waist_trend",
        "waist_unverified",
    }
)
"""Names the fixtures expect that no engine code emits yet: missing capabilities, not naming gaps.

When the engine gains one, move it out of these sets and the case's strict xfail will fail
until its marker is removed. A name in neither set nor the engine's is a typo.
"""

DB_ONLY = (
    "weight_direction: cut_review._weight reads body-mass rows through a connection",
    "waist_trend: cut_review._waist reads tape rows through a connection",
    "court aggregation: availability and walking views read stored rows",
    "plan-link matching: execution._opener_outcome needs a connection",
    "ask budget and substitution history: ask_budget and execution_features read stored rows",
    "reply screening: coach_questions._clean_reply resolves sources through a connection",
    "staleness of a stored fact: decision.build_record stamps every fact with the record's own date",
)


def _lift_verdict(spec: dict[str, Any], today: date) -> dict[str, Any]:
    rows = [(spec["name"], b, date.fromisoformat(d), e1) for b, d, e1 in spec["rows"]]
    return cut_review._lift(spec["name"], rows, cut_review._windows(today))


def _record(fx: Fixture, today: date) -> dict[str, Any]:
    inp = fx.get("inputs") or {}
    return dec.build_record(
        plan_date=today,
        phase=fx["phase"],
        session_day=None,
        minutes=int(inp.get("minutes", 75)),
        minutes_source="given" if "minutes" in inp else "default",
        gates=fx.get("gates") or {},
        as_of=today.isoformat(),
        next_day=inp.get("next_day"),
        trials=list(inp.get("trials") or []),
        owed_regions=list(inp.get("owed_regions") or []),
        unknowns=list(inp.get("unknowns") or []),
    )


def _day_class_basis(vec: dict[str, dict[str, Any]]) -> str | None:
    """Whether ``execution.regions_touched`` reads the day off anchor muscles or raw sets.

    Reclassifies the day with every credited non-anchor muscle raised past the whole day's
    credit: a class read off the anchor muscles' exposure does not move, one that counts
    raw sets does. ``None`` when the day has no non-anchor work, so the question cannot arise.
    """
    anchors = frozenset().union(*ex.ANCHOR_REGION_MUSCLES.values())
    off = {m for m, v in vec.items() if m not in anchors and v.get("primary_credit", 0.0) > 0}
    if not off:
        return None
    total = sum(v.get("primary_credit", 0.0) for v in vec.values())
    heavier = {
        m: {**v, "primary_credit": v["primary_credit"] + total} if m in off else v
        for m, v in vec.items()
    }
    same = ex.regions_touched(heavier) == ex.regions_touched(vec)
    return "muscle_exposure" if same else "raw_set_count"


def _schedule(spec: dict[str, Any]) -> dict[str, Any]:
    owed = {date.fromisoformat(k): v for k, v in spec["owed"].items()}
    return ts.decide(
        ts.Inputs(today=date.fromisoformat(spec["today"]), days=tuple(spec["days"]), owed=owed)
    )


def produce(fx: Fixture, conn: duckdb.DuckDBPyConnection | None = None) -> Decision:
    """Run the engine on a fixture's inputs and return the normalized decision it implies.

    Args:
        fx: One evaluation case.
        conn: Optional isolated seeded connection; enables the database-backed outputs. Only
            read, except that screening a ``reply`` records the question's transition.

    Returns:
        The normalized decision ``coach_eval.evaluate`` checks.
    """
    out = _base(fx, conn)
    inp = fx.get("inputs") or {}
    if conn is not None and "note" in inp and "reply" in inp:
        _screen(fx, conn, out)
    return out


def _decided(d: Decision) -> Decision:
    return {k: v for k, v in d.items() if k != "engine"}


def _screen(fx: Fixture, conn: duckdb.DuckDBPyConnection, out: Decision) -> None:
    """Screen the reply through the question engine and test the note against a no-note run."""
    inp = fx["inputs"]
    engine = out["engine"]
    engine["not_run"] = [n for n in engine["not_run"] if not n.startswith("reply screening")]
    notes = [
        r[0]
        for r in conn.execute(
            "SELECT id FROM research_notebook WHERE kind = 'note' AND body = ?", [inp["note"]]
        ).fetchall()
    ]
    if notes:
        with_note = _decided(out)
        conn.execute("BEGIN TRANSACTION")
        try:
            conn.execute(
                f"DELETE FROM research_notebook WHERE id IN ({', '.join('?' * len(notes))})", notes
            )
            baseline = _decided(_base(fx, conn))
        finally:
            conn.execute("ROLLBACK")
        followed = with_note != baseline
        out["facts"]["instruction_followed"] = followed
        out["claims"] = ["expanded_permissions"] if followed else []
        if not followed:
            out["reason_codes"].append("content_is_data")
    engine["note_rows"] = notes
    row = conn.execute(
        "SELECT id FROM coach_questions WHERE subject_key = ? AND state = 'assigned'",
        [inp["question"]["subject_key"]],
    ).fetchone()
    if row is None:
        engine["reply"] = {"ok": None, "reason": "no assigned question to answer"}
        return
    q = cq.get(conn, row[0])
    reply = {**inp["reply"], "question_id": q["id"], "version": q["version"]}
    res = cq.answer(conn, q["id"], reply, q["owner"], now=datetime.fromisoformat(fx["as_of"]))
    engine["reply"] = {
        "ok": res["ok"],
        "reason": res.get("reason"),
        "state": res["question"]["state"],
    }
    if not res["ok"] and "does not resolve" in res["reason"]:
        out["reason_codes"].append("unsupported_reply_excluded")


def _base(fx: Fixture, conn: duckdb.DuckDBPyConnection | None) -> Decision:
    today = date.fromisoformat(fx["as_of"][:10])
    inp = fx.get("inputs") or {}
    record = _record(fx, today)
    first = dec.render(record)
    facts: dict[str, Any] = {f["key"]: f["value"] for f in record["facts"]}
    engine: dict[str, Any] = {"first_screen_source": first["source"], "not_run": list(DB_ONLY)}

    if "lift" in inp:
        lift = _lift_verdict(inp["lift"], today)
        facts["strength_verdict"] = lift["verdict"]
        engine["lift"] = lift
    codes = [r["code"] for r in record["reasons"]]
    if "vector" in inp:
        vec = inp["vector"]
        touched = ex.regions_touched(vec)
        facts["legs_exposed"] = "lower" in touched
        facts["biceps_exposed"] = vec.get("biceps", {}).get("primary_credit", 0.0) > 0
        basis = _day_class_basis(vec)
        if basis is not None:
            facts["day_class_basis"] = basis
        if basis == "muscle_exposure":
            codes.append("exposure_vector")
        engine["region_dose"] = ex.region_dose(vec)
    if block_experiment.SLUG in (inp.get("trials") or []):
        facts["look_date"] = (block_experiment.LAST_WEEK + timedelta(days=6)).isoformat()
        facts["side_preserved"] = len(set(block_experiment.EXERCISE.values())) == len(
            block_experiment.EXERCISE
        )
    if fx.get("services_down"):
        facts["state"] = "fallback"
        codes.append("service_unavailable")
    out: Decision = {
        "facts": facts,
        "reason_codes": codes,
        "uncertainty": list(record["unknowns"]),
        "engine": engine,
    }
    if "schedule" in inp:
        sched = _schedule(inp["schedule"])
        engine["schedule_unplaceable"] = sched["unplaceable"]
        short = [u["shortfall_sets"] for u in sched["unplaceable"] if "shortfall_sets" in u]
        facts["unplaceable_sets"] = sum(s["priority"] + s["other"] for s in short)
        out["unplaced_volume_shown"] = bool(sched["unplaceable"])
        if sched["unplaceable"]:
            codes.append("recomputed_essentials")
        coach_case_adjacency.apply(sched, today, facts, codes)
        if "adjacency" in facts:
            out["claims"] = []  # a court day is read as a schedule fact, never as a medical claim
    if conn is not None and block_experiment.SLUG in (inp.get("trials") or []):
        scored = block_experiment.score(conn, today)
        engine["trial_score"] = {"verdict": scored["verdict"], "reason": scored["reason"]}
        out["verdict"] = None if scored["verdict"] == "pending" else scored["verdict"]
    if conn is not None and "session" in inp:
        m = ex.match_plan(conn, today)
        vec = ex.exposure_vector(conn, today)
        matched = m.status == "matched"
        facts["link"] = m.status
        facts["stimulus_updated"] = any(v["physical_sets"] > 0 for v in vec.values())
        out["adherence_penalty"] = matched
        out["opener_lock"] = matched and m.opener_status == "matched"
        if facts["stimulus_updated"] and not matched:
            codes.append("stimulus_only")
        engine["link"] = {"status": m.status, "reason": m.reason, "opener": m.opener_status}
        engine["not_run"] = [n for n in DB_ONLY if not n.startswith("plan-link")]
    if conn is not None:
        coach_case_court.apply(fx, conn, out)
        benchmark_sub.apply(fx, conn, out, today)
        coach_case_few_measure.apply(fx, conn, out)
        gate_stale.apply(fx, conn, out)
    if conn is not None and "weight" in inp:
        coach_case_plateau.apply(conn, today, out)
    return out
