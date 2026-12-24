from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

from shc import block_experiment as be
from shc.ai.workout_planner import _planned_primary_sets_by_muscle, build_training_context
from shc.training.autoregulation import weekly_prescription
from shc.training.mesocycle import (
    WEEKLY_DIRECT_SET_BUDGET,
    direct_set_budget,
    weekly_budget_block,
)

AFTER = date(2027, 2, 8)
TRAINING_WEEK = date(2027, 2, 22)  # the cycle built below deloads for two weeks after the block
L, R = be.EXERCISE["left"], be.EXERCISE["right"]
BASE_KG = 20.0


def _build(
    seed,
    *,
    placebo=(5.0, 7.0),
    dose_gap=6.0,
    final_gap=6.0,
    right_per_session=7,
    left_per_session=4,
    deload_extra=False,
) -> None:
    """Two sessions a week (Tue/Thu). Gap is right-over-left in test-set weight."""
    weeks = be._weeks()
    for w in weeks:
        if w == be.DELOAD_WEEK and not deload_extra:
            continue
        for i, off in enumerate((1, 3)):
            if w == be.PLACEBO_WEEK:
                if i >= len(placebo):
                    continue
                gap, nr, nl = placebo[i], 4, 4
            else:
                gap = final_gap if w in be.SCORED_WEEKS else dose_gap
                nr = right_per_session * (3 if w == be.DELOAD_WEEK else 1)
                nl = left_per_session
            day = w + timedelta(days=off)
            seed.workout(day, L, [(BASE_KG, 10)] * nl, rpe=None)
            seed.workout(day, R, [(BASE_KG * (1 + gap / 100), 10)] * nr, rpe=None)


def test_coin_rederived_from_slug() -> None:
    digest = hashlib.sha256(be.SLUG.encode()).hexdigest()
    assert int(digest[-1], 16) % 2 == 1
    assert be.high_arm(be.SLUG) == "right" == be.HIGH_ARM


def test_supported(conn, seed) -> None:
    _build(seed, final_gap=9.5)
    out = be.score(conn, AFTER)
    assert out["verdict"] == "supported", out["reason"]
    assert out["change"] == 3.5
    assert out["placebo_sd"] == 1.414
    assert out["delivery"]["delivered"] is True


def _biceps_budget(conn, monday: date) -> str:
    return next(x for x in weekly_budget_block(conn, monday) if x.startswith("- biceps:"))


def test_clear_result_raises_the_biceps_budget_only_after_the_look(conn, seed) -> None:
    _build(seed, placebo=(0.0, 0.0), dose_gap=5.0, final_gap=7.5)
    assert be.score(conn, AFTER)["action"]["weekly_sets"] == 14
    assert "/14 done" in _biceps_budget(conn, AFTER) and "LAB RESULT" in _biceps_budget(conn, AFTER)
    assert "/8 done" in _biceps_budget(conn, be.LAST_WEEK)


def _winning_block(seed) -> None:
    _build(seed, placebo=(0.0, 0.0), dose_gap=5.0, final_gap=7.5)


def test_the_raise_is_paid_by_chest_and_glutes_and_no_one_else(conn, seed) -> None:
    _winning_block(seed)
    budget, notes = direct_set_budget(conn, AFTER)
    base = WEEKLY_DIRECT_SET_BUDGET
    changed = {m: (base[m], n) for m, n in budget.items() if n != base[m]}
    assert changed == {"biceps": (8, 14), "chest": (10, 6), "glutes": (6, 4)}
    assert sum(budget.values()) == sum(base.values()) and set(notes) == set(changed)
    assert direct_set_budget(conn, be.LAST_WEEK) == (base, {})
    glutes = next(x for x in weekly_budget_block(conn, AFTER) if x.startswith("- glutes:"))
    assert "0/4 done" in glutes and "hip abduction" in glutes and "LAB RESULT" in glutes


def test_focus_muscles_lead_the_budget(conn) -> None:
    conn.execute("DELETE FROM muscle_emphasis")
    conn.execute(
        "INSERT INTO muscle_emphasis (muscle) "
        "VALUES ('biceps'), ('side_delts'), ('rear_delts'), ('front_delts')"
    )
    lines = [x for x in weekly_budget_block(conn, AFTER) if x.startswith("- ")]
    names = [x[2:].split(":")[0] for x in lines]
    assert set(names[:4]) == {"biceps", "side_delts", "rear_delts", "front_delts"}
    assert len(names) == len(WEEKLY_DIRECT_SET_BUDGET)


def _biceps_rx(conn, day: date):
    return next(
        m for m in weekly_prescription(conn, planning_date=day).muscles if m.muscle == "biceps"
    )


def test_indirect_work_does_not_use_up_the_lab_sets(conn, seed) -> None:
    _winning_block(seed)
    for arm in (L, R):
        seed.workout(TRAINING_WEEK, arm, [(20.0, 10)] * 3, rpe=None)
    seed.workout(TRAINING_WEEK, "Lat Pulldown (Cable)", [(60.0, 10)] * 4, rpe=None)
    rx = _biceps_rx(conn, TRAINING_WEEK + timedelta(days=1))
    assert rx.current_sets == 7.0, "3 direct plus 4 from the pulldown"
    assert (rx.target_sets, rx.direct_owed) == (14, 11)


def test_a_back_off_beats_the_lab_sets(conn, seed) -> None:
    _winning_block(seed)
    assert _biceps_rx(conn, TRAINING_WEEK).target_sets == 14
    deload = _biceps_rx(conn, AFTER)
    assert deload.rule == "volume_deload" and max(deload.target_sets, deload.direct_owed) < 14
    seed.checkin(TRAINING_WEEK, muscle_soreness=json.dumps({"biceps": 3}))
    sore = _biceps_rx(conn, TRAINING_WEEK)
    assert sore.rule == "volume_under_recovered" and max(sore.target_sets, sore.direct_owed) < 14


def test_supported_within_one_rep_of_noise_moves_no_sets(conn, seed) -> None:
    # Two equal placebo sessions give SD 0, so the verdict's own noise bound is off.
    _build(seed, placebo=(0.0, 0.0), dose_gap=0.0, final_gap=2.5)
    out = be.score(conn, AFTER)
    assert out["placebo_sd"] == 0.0 and out["verdict"] == "supported"
    assert out["action"]["weekly_sets"] is None and out["action"]["probability"] < 0.8
    assert "/8 done" in _biceps_budget(conn, AFTER)


def test_other_verdicts_move_no_sets(conn, seed) -> None:
    _build(seed, final_gap=9.5, right_per_session=4)
    assert be.score(conn, AFTER)["verdict"] == "not_delivered"
    assert "/8 done" in _biceps_budget(conn, AFTER)


def test_ruled_out(conn, seed) -> None:
    _build(seed, final_gap=6.5)
    assert be.score(conn, AFTER)["verdict"] == "ruled_out"


def test_inconclusive_between_bounds(conn, seed) -> None:
    _build(seed, final_gap=8.5)  # change 2.5: above +2 but not above 2 x SD (2.83)
    assert be.score(conn, AFTER)["verdict"] == "inconclusive"


def test_not_delivered(conn, seed) -> None:
    _build(seed, final_gap=9.5, right_per_session=4)  # right averages 8 sets
    out = be.score(conn, AFTER)
    assert out["verdict"] == "not_delivered"
    assert out["delivery"]["avg_right_sets"] == 8.0


def test_pending_before_window_closes(conn, seed) -> None:
    _build(seed, final_gap=9.5)
    out = be.score(conn, date(2027, 2, 7))
    assert out["verdict"] == "pending" and out["reason"]


def test_deload_week_excluded(conn, seed) -> None:
    _build(seed, final_gap=9.5, deload_extra=True)
    out = be.score(conn, AFTER)
    assert be.DELOAD_WEEK.isoformat() not in out["delivery"]["dose_weeks"]
    assert out["delivery"]["avg_right_sets"] == 14.0
    row = next(r for r in out["weekly"] if r["week"] == be.DELOAD_WEEK.isoformat())
    assert row["phase"] == "deload" and row["right_sets"] == 42


def test_session_missing_an_arm_is_skipped(conn, seed) -> None:
    _build(seed, final_gap=9.5)
    seed.workout(date(2027, 1, 26), R, [(99.0, 10)], rpe=None)  # right only, odd weight
    seed.workout(date(2027, 1, 27), L, [(1.0, 10)], rpe=None)  # left only
    out = be.score(conn, AFTER)
    last = next(r for r in out["weekly"] if r["week"] == "2027-01-25")
    assert last["sessions_with_both_arms"] == 2
    assert out["change"] == 3.5


def test_sd_needs_two_placebo_sessions(conn, seed) -> None:
    _build(seed, placebo=(6.0,), final_gap=12.0)
    out = be.score(conn, AFTER)
    assert out["placebo_sd"] is None
    assert out["verdict"] == "inconclusive"


def test_warmup_is_not_the_test_set(conn, seed) -> None:
    _build(seed, final_gap=9.5)
    day = date(2027, 1, 26)
    seed.workout(day, L, [(5.0, 10)], rpe=None, is_warmup=True)
    seed.workout(day, R, [(5.0, 10)], rpe=None, is_warmup=True)
    assert be.score(conn, AFTER)["change"] == 3.5


def test_rerun_is_identical(conn, seed) -> None:
    _build(seed, final_gap=9.5)
    assert be.score(conn, AFTER) == be.score(conn, AFTER)


def test_effort_adjustment_is_not_applied_to_one_arm_only(conn, seed) -> None:
    """RPE logged on one arm's test set must not read as a gap between equal arms."""
    day = be.PLACEBO_WEEK + timedelta(days=1)
    seed.workout(day, L, [(BASE_KG, 10)], rpe=None)
    seed.workout(day, R, [(BASE_KG, 10)], rpe=7.0)
    ((_, gap),) = be._gaps(be._test_set_e1rm(conn))
    assert abs(gap) < 1e-9


def test_effort_adjustment_still_applies_when_both_arms_logged_rpe(conn, seed) -> None:
    day = be.PLACEBO_WEEK + timedelta(days=1)
    seed.workout(day, L, [(BASE_KG, 10)], rpe=7.0)
    seed.workout(day, R, [(BASE_KG * 1.05, 10)], rpe=7.0)
    ((_, gap),) = be._gaps(be._test_set_e1rm(conn))
    assert abs(gap - 5.0) < 1e-6


NAMES = set(be.EXERCISE.values())


def _lines(conn, day: date, loggable: set[str] = NAMES) -> str:
    return "\n".join(be.plan_lines(conn, day, loggable))


def test_planner_is_silent_outside_the_block_and_on_deload(conn) -> None:
    for day in (date(2026, 12, 3), date(2027, 1, 12), date(2027, 2, 9)):
        assert _lines(conn, day) == ""


def test_planner_doses_each_arm_by_phase(conn) -> None:
    placebo = _lines(conn, date(2026, 12, 8))
    assert placebo.count("4 sets") == 2 and "weight_lbs null" in placebo
    dose = _lines(conn, date(2026, 12, 15))
    assert f"{R}**: 7 sets" in dose and f"{L}**: 4 sets" in dose


def test_planner_spaces_curl_days_and_stops_at_two(conn, seed) -> None:
    for name in (L, R):
        seed.workout(date(2026, 12, 8), name, [(BASE_KG, 10)], rpe=8.0)
    assert "Not a curl day" in _lines(conn, date(2026, 12, 9))
    thursday = _lines(conn, date(2026, 12, 10))
    assert "CURL DAY" in thursday and "Test load: 44.1 lb" in thursday
    assert thursday.index(R) < thursday.index(L)  # the arm that goes first alternates
    for name in (L, R):
        seed.workout(date(2026, 12, 10), name, [(BASE_KG, 10)], rpe=8.0)
    assert "Not a curl day" in _lines(conn, date(2026, 12, 12))
    assert "Not a curl day" in _lines(conn, date(2026, 12, 7))  # Monday


def test_planner_gives_both_arms_one_target_from_their_test_sets(conn, seed) -> None:
    """The high arm ends on more tired sets; its last set must not set its next target."""
    day = date(2026, 12, 15)
    seed.workout(day, L, [(BASE_KG, 9)] * 4, rpe=8.5)
    seed.workout(day, R, [(BASE_KG, 9)] * 4 + [(BASE_KG, 6)] * 3, rpe=8.5)
    out = _lines(conn, date(2026, 12, 17))
    assert "left 44.1 lb x 9, right 44.1 lb x 9" in out and "x 6" not in out
    assert "SAME reps, weight_lbs and rpe_target" in out


def test_planner_says_when_hevy_lacks_the_curls(conn) -> None:
    out = _lines(conn, date(2026, 12, 8), set())
    assert "BLOCKED" in out and "CURL DAY" not in out


def test_context_carries_the_block_and_the_dose_fits_the_plan_caps(conn) -> None:
    """The planner's text includes the block, and 7 + 4 sets stays inside the caps."""
    for i, name in enumerate((L, R)):
        conn.execute(
            "INSERT INTO hevy_exercise_templates (id, title) VALUES (?, ?)", [f"t{i}", name]
        )
    text, _ = build_training_context(conn, date(2026, 12, 15))
    assert "## BICEPS BLOCK" in text and f"{R}**: 7 sets" in text
    plan = {"blocks": [{"exercises": [{"name": R, "sets": 7}, {"name": L, "sets": 4}]}]}
    # Half weight per one-arm set: 5.5 direct, under the 10-set session cap.
    assert _planned_primary_sets_by_muscle(conn, plan)["biceps"] == 5.5


def _log(seed, day: date, left: int, right: int) -> None:
    seed.workout(day, L, [(BASE_KG, 10)] * left, rpe=None)
    seed.workout(day, R, [(BASE_KG, 10)] * right, rpe=None)


def test_future_dose_weeks_do_not_depress_running_delivery(conn, seed) -> None:
    for off in (1, 3):  # placebo week
        _log(seed, be.PLACEBO_WEEK + timedelta(days=off), 4, 4)
    _log(seed, be.FIRST_DOSE_WEEK + timedelta(days=1), 4, 7)  # first dose week, in progress
    mid = be.score(conn, be.FIRST_DOSE_WEEK + timedelta(days=2))
    d = mid["delivery"]
    assert d["delivered"] is None
    assert d["avg_left_sets"] is None and d["avg_right_sets"] is None
    assert d["completed_dose_weeks"] == 0
    assert d["dose_week_status"][0] == "in_progress"
    assert d["weekly_left"][0] == 4 and d["weekly_right"][0] == 7
    assert all(x is None for x in d["weekly_left"][1:]) and mid["verdict"] == "pending"


def test_completed_week_averages_and_a_missed_week_stays_zero(conn, seed) -> None:
    _log(seed, be.FIRST_DOSE_WEEK + timedelta(days=1), 8, 14)
    # the week after was missed entirely: completed, zero
    out = be.score(conn, be.FIRST_DOSE_WEEK + timedelta(days=14))
    d = out["delivery"]
    assert d["completed_dose_weeks"] == 2
    assert d["avg_right_sets"] == 7.0 and d["avg_left_sets"] == 4.0
    assert d["weekly_right"][:3] == [14, 0, 0]  # week 3 has just begun: observed zero so far
    assert d["dose_week_status"][:3] == ["completed", "completed", "in_progress"]
    assert d["weekly_right"][3] is None


def test_replay_ignores_sets_logged_after_the_as_of_date(conn, seed) -> None:
    day = be.FIRST_DOSE_WEEK + timedelta(days=1)
    _log(seed, day, 8, 14)
    _log(seed, day + timedelta(days=2), 8, 14)  # logged later than the replay date
    d = be.score(conn, day)["delivery"]
    assert d["weekly_right"][0] == 14


def test_final_delivery_check_is_unchanged_after_close(conn, seed) -> None:
    _build(seed)
    d = be.score(conn, AFTER)["delivery"]
    assert d["delivered"] is True and d["completed_dose_weeks"] == len(d["dose_weeks"])
