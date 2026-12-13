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
* ``execution.region_dose`` and ``regions_touched``: regions a day exposed (``vector``).
* ``training_schedule.decide``: the seven-day schedule and its unplaceable volume
  (``schedule`` input).

Anything the engine computes only from a database (weight and waist trends, plan-link
matching, the ask budget, court aggregation) is out of reach and is listed under
``engine["not_run"]`` instead of being guessed.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from shc import cut_review
from shc import training_schedule as ts
from shc.training import decision as dec
from shc.training import execution as ex

Decision = dict[str, Any]
Fixture = dict[str, Any]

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


def _schedule(spec: dict[str, Any]) -> dict[str, Any]:
    owed = {date.fromisoformat(k): v for k, v in spec["owed"].items()}
    return ts.decide(
        ts.Inputs(today=date.fromisoformat(spec["today"]), days=tuple(spec["days"]), owed=owed)
    )


def produce(fx: Fixture) -> Decision:
    """Run the engine on a fixture's inputs and return the normalized decision it implies."""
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
    if "vector" in inp:
        touched = ex.regions_touched(inp["vector"])
        facts["legs_exposed"] = "lower" in touched
        engine["region_dose"] = ex.region_dose(inp["vector"])
    out: Decision = {
        "facts": facts,
        "reason_codes": [r["code"] for r in record["reasons"]],
        "uncertainty": list(record["unknowns"]),
        "engine": engine,
    }
    if "schedule" in inp:
        sched = _schedule(inp["schedule"])
        engine["schedule_unplaceable"] = sched["unplaceable"]
        short = [u["shortfall_sets"] for u in sched["unplaceable"] if "shortfall_sets" in u]
        facts["unplaceable_sets"] = sum(s["priority"] + s["other"] for s in short)
        out["unplaced_volume_shown"] = bool(sched["unplaceable"])
    return out
