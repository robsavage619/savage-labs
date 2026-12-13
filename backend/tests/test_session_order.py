"""P2 step 7: in-session order and shortened variants."""

from __future__ import annotations

import pytest

from shc.training.session_order import (
    Movement,
    order_session,
    session_sets,
    shorten_session,
    validate_order,
)

CHEST = frozenset({"chest", "triceps", "front_delts"})


def _m(name, primary, role, sets, credits=None, **kw) -> Movement:
    return Movement(name, primary, role, sets, frozenset(credits or {primary}), **kw)


def _session() -> list[Movement]:
    return [
        _m("Cable Fly", "chest", "isolation", 3, {"chest"}),
        _m("Row", "lats", "compound", 4, {"lats", "biceps"}),
        _m("Incline Press", "chest", "compound", 4, CHEST, protected=True),
        _m("Lateral Raise", "side_delts", "isolation", 3),
        _m("Plank", "abs", "core", 2),
    ]


def test_benchmark_first_then_compounds_then_accessories_then_core() -> None:
    names = [m.name for m in order_session(_session(), benchmark="Incline Press")]
    assert names[0] == "Incline Press" and names[-1] == "Plank"
    assert names.index("Row") < names.index("Lateral Raise")


def test_a_priority_isolation_that_would_fatigue_a_protected_lift_stays_behind_it() -> None:
    names = [
        m.name
        for m in order_session(_session(), "Incline Press", priority_muscles=frozenset({"chest"}))
    ]
    assert names.index("Incline Press") < names.index("Cable Fly")


def test_a_priority_isolation_with_no_conflict_may_move_ahead_of_other_accessories() -> None:
    items = [m for m in _session() if m.name not in ("Cable Fly",)]
    names = [m.name for m in order_session(items, "Incline Press", frozenset({"side_delts"}))]
    assert names.index("Lateral Raise") < names.index("Plank")


def test_time_sensitive_work_ranks_right_after_the_benchmark() -> None:
    items = [*_session(), _m("Sprint Prep", "quads", "accessory", 2, time_sensitive=True)]
    assert [m.name for m in order_session(items, "Incline Press")][1] == "Sprint Prep"


def test_validation_flags_a_benchmark_that_does_not_open_and_pre_fatigue() -> None:
    bad = [_m("Cable Fly", "chest", "isolation", 3), *_session()[1:3]]
    problems = validate_order(bad, benchmark="Incline Press")
    assert any("must open" in p for p in problems) and any("pre-fatigue" in p for p in problems)
    assert validate_order(order_session(_session(), "Incline Press"), "Incline Press") == []


def test_shortening_drops_droppable_work_first_then_trims_accessories_not_the_tail() -> None:
    out = shorten_session(_session(), 45, benchmark="Incline Press")
    assert out["capacity"] == session_sets(45) and out["status"] == "feasible"
    assert "Plank" not in out["items"] and "Incline Press" in out["items"]
    assert out["items"][0] == "Incline Press" and out["validated"] is True
    assert sum(out["sets"].values()) <= out["capacity"]
    assert all(d["reason"] for d in out["dropped"])


def test_a_tiny_window_keeps_the_protected_core_and_says_when_it_cannot_fit() -> None:
    items = [
        _m("Incline Press", "chest", "compound", 12, CHEST, protected=True),
        *[m for m in _session() if m.name != "Incline Press"],
    ]
    out = shorten_session(items, 20, benchmark="Incline Press")
    assert "Incline Press" in out["items"]
    assert out["status"] == "infeasible" and out["validated"] is False


def test_an_active_trial_lift_is_never_dropped() -> None:
    out = shorten_session(_session(), 30, benchmark="Incline Press", assigned=frozenset({"Plank"}))
    assert "Plank" in out["items"]


def test_the_result_is_deterministic_and_rejects_unknown_roles() -> None:
    assert shorten_session(_session(), 40, "Incline Press") == shorten_session(
        list(reversed(_session())), 40, "Incline Press"
    )
    with pytest.raises(ValueError):
        _m("X", "chest", "mystery", 1)
