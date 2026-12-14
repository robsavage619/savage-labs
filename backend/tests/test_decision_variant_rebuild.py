"""adopt_variant rebuilds the shortened decision from the final exercises and adopted time."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from shc.training import decision as dc
from shc.training.session_order import Movement

D = date(2026, 12, 14)


def _rec(minutes: int = 75, **kw: Any) -> dict[str, Any]:
    moves = [
        Movement("Alpha Press", "chest", "benchmark", 4, frozenset({"chest", "triceps"}), True),
        Movement("Beta Row", "lats", "compound", 4, frozenset({"lats", "biceps"})),
        Movement("Gamma Raise", "side_delts", "isolation", 3, frozenset({"side_delts"})),
        Movement("Delta Plank", "abs", "core", 2, frozenset({"abs"})),
    ]
    base: dict[str, Any] = dict(
        plan_date=D, phase="cut", session_day="Upper-A", minutes=minutes,
        minutes_source="confirmed_availability", gates={"max_intensity": "moderate"},
        as_of=str(D), movements=moves, benchmark="Alpha Press",
    )  # fmt: skip
    return dc.build_record(**(base | kw))


def test_adopted_time_flows_everywhere_without_mutating_the_original() -> None:
    r = _rec()
    before = json.dumps(r, sort_keys=True)
    n = dc.adopt_variant(r, 3)
    assert json.dumps(r, sort_keys=True) == before
    assert n["minutes_available"] == 30 and n["original_minutes"] == 75
    assert n["variant_of"] == 3 and n["short_variant"] is None
    fact = next(f for f in n["facts"] if f["key"] == "minutes_available")
    assert fact["value"] == 30 and fact["source"] == "adopted_variant"
    assert "30" in "\n".join(dc.summary_lines(n))
    text = dc.render(n)["text"]
    assert "30 minutes" in text and "75" not in text


def test_no_duplicate_reason_codes() -> None:
    for minutes in (75, 40):
        codes = [x["code"] for x in dc.adopt_variant(_rec(minutes), 1)["reasons"]]
        assert len(codes) == len(set(codes)) and "time_window" in codes


def test_no_dropped_exercise_survives_anywhere() -> None:
    r = _rec()
    dropped = r["short_variant"]["dropped"]
    assert dropped
    n = dc.adopt_variant(r, 1)
    blob = json.dumps(n) + "\n".join(dc.summary_lines(n)) + dc.render(n)["text"]
    assert not any(d in blob for d in dropped)


def test_benchmark_fact_dropped_with_its_lift() -> None:
    r = _rec()
    r["short_variant"] = {**r["short_variant"], "keeps": ["Beta Row"], "dropped": ["Alpha Press"]}
    n = dc.adopt_variant(r, 1)
    assert "Alpha Press" not in json.dumps(n)
    assert "hold_benchmark" not in [x["code"] for x in n["reasons"]]
    ids = {f["id"] for f in n["facts"]}
    assert all(set(x["fact_ids"]) <= ids for x in n["reasons"])
