from __future__ import annotations

import asyncio

from shc.ingest.hevy import _map_workout_to_db, _upsert_workout


def _workout(weight_kg: float, updated_at: str) -> dict:
    return {
        "id": "w1",
        "title": "Upper",
        "description": "",
        "start_time": "2026-10-14T13:00:00+00:00",
        "end_time": "2026-10-14T14:00:00+00:00",
        "updated_at": updated_at,
        "exercises": [
            {
                "index": 0,
                "title": "Incline Bench Press (Dumbbell)",
                "notes": None,
                "exercise_template_id": "T1",
                "superset_id": None,
                "sets": [
                    {"index": 0, "type": "normal", "weight_kg": weight_kg, "reps": 8, "rpe": 8}
                ],
            }
        ],
    }


def _sync(conn, w: dict) -> None:
    row, sets, _ = _map_workout_to_db(w)
    asyncio.run(_upsert_workout(conn, row, sets))


def test_correcting_a_quarantined_set_at_the_source_unquarantines_it(conn) -> None:
    _sync(conn, _workout(70.0, "t1"))  # ~154 lb/hand: over the per-hand max
    assert conn.execute("SELECT is_warmup FROM workout_sets").fetchone()[0] is True

    _sync(conn, _workout(35.0, "t2"))  # fixed in Hevy
    assert conn.execute("SELECT is_warmup FROM workout_sets").fetchone()[0] is False


def _rdl(day: str, weight_lb: float) -> dict:
    w = _workout(round(weight_lb / 2.20462, 2), "2026-12-20T00:00:00+00:00")
    w["start_time"], w["end_time"] = f"{day}T13:00:00+00:00", f"{day}T14:00:00+00:00"
    w["exercises"][0]["title"] = "Romanian Deadlift (Dumbbell)"
    return w


def test_a_combined_era_rdl_total_is_not_quarantined() -> None:
    """150 lb logged before the per-hand switch is 75 per hand, a real set (migration 0071)."""
    _, sets, quarantined = _map_workout_to_db(_rdl("2026-06-15", 150))
    assert quarantined == []
    assert sets[0]["is_warmup"] is False


def test_the_same_rdl_set_after_the_switch_is_quarantined() -> None:
    """After the switch the logged number is per hand, and 150 lb in one hand is impossible."""
    _, sets, quarantined = _map_workout_to_db(_rdl("2026-10-14", 150))
    assert [q["logged_lbs"] for q in quarantined] == [150.0]
    assert sets[0]["is_warmup"] is True


def test_an_impossible_combined_era_rdl_total_is_still_quarantined() -> None:
    _, _, quarantined = _map_workout_to_db(_rdl("2026-06-15", 250))
    assert [q["per_hand_lbs"] for q in quarantined] == [125.0]
