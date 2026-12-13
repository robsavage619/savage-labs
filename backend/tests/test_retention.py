"""P2 shadow views: trailing exposure, cut progression holds, aerobic proposals."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from types import SimpleNamespace

from shc.training.retention import aerobic_proposal, cut_progression_shadow, trailing_exposure

TODAY = date(2026, 12, 12)


def _session(conn, day: date, name: str, n: int) -> None:
    wid = f"w-{day}-{name}"
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES (?, 'hevy', ?, 'strength', ?)",
        [wid, datetime.combine(day, datetime.min.time()) + timedelta(hours=9), wid],
    )
    for k in range(n):
        sid = f"{wid}-{k}"
        conn.execute(
            "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, rpe, "
            "is_warmup, exercise_index, content_hash) VALUES (?, ?, ?, ?, 10, 50, 8, FALSE, 0, ?)",
            [sid, wid, name, k, sid],
        )


def test_three_sets_on_three_days_is_visible_though_no_day_met_the_threshold(conn) -> None:
    for i in (0, 2, 4):
        _session(conn, TODAY - timedelta(days=i), "Cable Crossover", 3)
    chest = trailing_exposure(conn, TODAY)["chest"]
    assert chest["sets_7d"] == 9 and chest["days_touched_7d"] == 3
    assert chest["distributed"] is True and chest["last_meaningful_dose"] is None
    assert chest["sets_72h"] == 6  # today and two days ago; four days ago is outside 72 h
    assert chest["effort_7d"] == 8.0


def test_a_day_that_met_the_threshold_is_the_last_meaningful_dose(conn) -> None:
    _session(conn, TODAY - timedelta(days=1), "Cable Crossover", 5)
    chest = trailing_exposure(conn, TODAY)["chest"]
    assert chest["last_meaningful_dose"] == str(TODAY - timedelta(days=1))
    assert chest["distributed"] is False


def _rx(muscle, action="add", emphasis=False, direct_owed=0, baseline=6.0, target=10):
    return SimpleNamespace(
        muscle=muscle,
        action=action,
        emphasis=emphasis,
        direct_owed=direct_owed,
        baseline_sets=baseline,
        target_sets=target,
    )


def test_a_cut_holds_additions_only_when_maintenance_was_delivered_and_performance_is_not_falling() -> (
    None
):
    targets = {m: SimpleNamespace(mv=4) for m in ("chest", "lats", "quads", "calves", "biceps")}
    muscles = [
        _rx("chest"),
        _rx("lats", emphasis=True),
        _rx("quads", direct_owed=2),
        _rx("calves", baseline=2.0),
        _rx("biceps"),
    ]
    out = cut_progression_shadow("cut", muscles, {"chest": 3, "biceps": None, "calves": 4}, targets)
    assert [h["muscle"] for h in out["holds"]] == ["chest"]
    assert out["unknown_performance"] == ["biceps"] and out["shadow"] is True
    declining = cut_progression_shadow("cut", [_rx("chest")], {"chest": 2}, targets)
    assert declining["holds"] == []


def test_build_mode_and_experiment_targets_are_untouched() -> None:
    targets = {"chest": SimpleNamespace(mv=4)}
    assert cut_progression_shadow("build", [_rx("chest")], {"chest": 4}, targets)["holds"] == []
    held = cut_progression_shadow(
        "cut", [_rx("chest")], {"chest": 4}, targets, experiment_muscles=frozenset({"chest"})
    )
    assert held["holds"] == []


def _week(by_index: dict[int, dict] | None = None) -> list[dict]:
    rows = []
    for i in range(7):
        d = TODAY + timedelta(days=i)
        row = {
            "date": str(d),
            "is_past": False,
            "gym_minutes": None,
            "gym_state": "unknown",
            "court_minutes": None,
            "court_priority": None,
        }
        row.update((by_index or {}).get(i, {}))
        rows.append(row)
    return rows


def test_a_low_court_week_proposes_two_easy_slots_and_an_optional_third() -> None:
    out = aerobic_proposal(_week(), recorded_court_min=40, structured_min=None)
    assert out["kind"] == "low_court_week" and out["shadow"] is True
    assert [s["optional"] for s in out["slots"]] == [False, False, True]
    assert out["court_days_unknown"] == 7 and out["structured_aerobic_min"] is None


def test_a_fixed_court_day_makes_a_busy_week_with_nothing_forced() -> None:
    out = aerobic_proposal(
        _week({2: {"court_minutes": 120, "court_priority": "fixed"}}), None, None
    )
    assert out["kind"] == "busy_court_week" and out["slots"] == [] and out["can_drop"]
