from __future__ import annotations

from shc.ingest.hevy import _plan_to_hevy_exercises

TEMPLATES = [("T1", "Face Pull"), ("T2", "Treadmill")]


def _sets(reps: str) -> list[dict]:
    plan = {"blocks": [{"exercises": [{"name": "Face Pull", "sets": 2, "reps": reps}]}]}
    return _plan_to_hevy_exercises(plan, TEMPLATES)[0]["sets"]


def test_a_rep_range_reaches_hevy_as_a_range() -> None:
    """'6-8' used to arrive as a flat 6; the top of the range was lost."""
    s = _sets("6-8")
    assert all(x["rep_range"] == {"start": 6, "end": 8} and x["reps"] is None for x in s)


def test_a_single_rep_count_stays_flat() -> None:
    s = _sets("12")
    assert all(x["reps"] == 12 and "rep_range" not in x for x in s)


def test_a_timed_move_gets_no_rep_range() -> None:
    plan = {"blocks": [{"exercises": [{"name": "Treadmill", "sets": 1, "reps": "10-15 min"}]}]}
    (s,) = _plan_to_hevy_exercises(plan, TEMPLATES)[0]["sets"]
    assert "rep_range" not in s
