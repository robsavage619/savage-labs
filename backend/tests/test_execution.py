"""Executed work: revisions, the plan-to-workout link, openers and exposure (P1a)."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from shc.training.execution import (
    delete_revisions,
    exposure_vector,
    match_plan,
    record_revision,
    regions_touched,
)
from shc.training.session_design import executed_days

D = date(2026, 12, 8)
INCLINE = "Incline Bench Press (Dumbbell)"
CHEST_PRESS = "Chest Fly (Cable)"
ROW = "Lat Pulldown (Cable)"
SQUAT = "Hack Squat (Machine)"


def _plan(*names: str, day: str = "Upper-A") -> dict:
    return {
        "session_day": day,
        "blocks": [{"label": "main", "exercises": [{"name": n, "reps": "8-10"} for n in names]}],
    }


def _session(
    conn,
    day: date,
    lifts: list[tuple[str, int]],
    *,
    hour: int = 9,
    source: str = "hevy",
    index: list[int | None] | None = None,
) -> str:
    wid = f"w-{source}-{day}-{hour}"
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES (?, ?, ?, 'strength', ?)",
        [wid, source, datetime.combine(day, datetime.min.time()) + timedelta(hours=hour), wid],
    )
    for i, (name, n_sets) in enumerate(lifts):
        idx = i if index is None else index[i]
        for k in range(n_sets):
            sid = f"{wid}-{i}-{k}"
            conn.execute(
                "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, "
                "rpe, is_warmup, exercise_index, content_hash) "
                "VALUES (?, ?, ?, ?, 10, 50, 8, FALSE, ?, ?)",
                [sid, wid, name, k, idx, sid],
            )
    return wid


def _revision_at(conn, day: date, plan: dict, hours_from_midnight: float) -> None:
    """Record a revision, then pin its accepted_at relative to the day's midnight."""
    rev = record_revision(conn, day, plan, source="test")
    at = datetime.combine(day, datetime.min.time()) + timedelta(hours=hours_from_midnight)
    conn.execute(
        "UPDATE plan_revisions SET accepted_at = ? WHERE plan_date = ? AND revision = ?",
        [at, day, rev["revision"]],
    )


def test_seven_lower_sets_with_paired_curls_and_rear_delts_is_a_lower_day(conn) -> None:
    _session(
        conn,
        D,
        [
            (SQUAT, 7),
            ("Single Arm Dumbbell Curl (Left)", 4),
            ("Single Arm Dumbbell Curl (Right)", 4),
            ("Rear Delt Fly (Cable)", 2),
        ],
    )
    vec = exposure_vector(conn, D)
    assert regions_touched(vec) == {"lower"}
    biceps = vec["biceps"]
    assert biceps["physical_sets"] == 4.0  # left/right rows are halves of 4 physical sets
    assert biceps["primary_credit"] == 4.0  # side-aware credit, applied once
    assert vec["quads"]["physical_sets"] == 7
    assert vec["rear_delts"]["primary_credit"] == 2.0
    assert vec["quads"]["last_touch"] == D.isoformat() and vec["quads"]["effort"] == 8.0


def test_full_body_day_touches_both_regions(conn) -> None:
    _session(conn, D, [(INCLINE, 3), (ROW, 3), (SQUAT, 3)])
    assert regions_touched(exposure_vector(conn, D)) == {"upper", "lower"}


def test_arms_only_day_touches_no_region(conn) -> None:
    _session(conn, D, [("Cable Curl", 4), ("Rear Delt Fly (Cable)", 3)])
    assert regions_touched(exposure_vector(conn, D)) == set()


def test_pre_start_plan_with_the_opener_first_locks(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -2)
    _session(conn, D, [(INCLINE, 3), (ROW, 3)])
    m = match_plan(conn, D)
    assert m.status == "matched" and m.opener_status == "matched" and m.revision == 1
    assert [d[2] for d in executed_days(conn, D + timedelta(days=1))] == [INCLINE]


def test_planned_opener_performed_third_is_not_locked(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW, SQUAT), -2)
    _session(conn, D, [(ROW, 3), (SQUAT, 3), (INCLINE, 3)])
    m = match_plan(conn, D)
    assert m.status == "matched" and m.opener_status == "performed_later"
    (day,) = executed_days(conn, D + timedelta(days=1))
    assert day[1] == "Upper-A" and day[2] is None  # rotation advances, anchor does not lock


def test_logged_substitute_is_recorded_and_does_not_lock(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -2)
    _session(conn, D, [(CHEST_PRESS, 3), (ROW, 3)])
    m = match_plan(conn, D)
    assert m.opener_status == "substituted" and m.actual_opener == CHEST_PRESS
    assert m.as_dict()["approved_substitution"] is None  # no approval ledger yet
    assert executed_days(conn, D + timedelta(days=1))[0][2] is None


def test_planned_opener_never_performed_is_skipped(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -2)
    _session(conn, D, [(ROW, 3), (SQUAT, 3)])
    assert match_plan(conn, D).opener_status == "skipped"


def test_plan_edited_after_start_never_counts_as_adherence_or_a_lock(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), 12)  # accepted at noon, session began at 09:00
    _session(conn, D, [(INCLINE, 3), (ROW, 3)])
    m = match_plan(conn, D)
    assert m.status == "plan_after_start" and m.opener_status == "unknown"
    (day,) = executed_days(conn, D + timedelta(days=1))
    assert day[2] is None


def test_the_last_revision_before_the_start_is_the_one_matched(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -3)
    _revision_at(conn, D, _plan(ROW, INCLINE), 12)  # later edit, after the session began
    _session(conn, D, [(INCLINE, 3), (ROW, 3)])
    m = match_plan(conn, D)
    assert m.status == "matched" and m.revision == 1 and m.planned_opener == INCLINE


def test_missing_or_tied_exercise_order_is_unknown(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -2)
    _session(conn, D, [(INCLINE, 3), (ROW, 3)], index=[None, None])
    assert match_plan(conn, D).opener_status == "unknown"
    d2 = D + timedelta(days=1)
    _revision_at(conn, d2, _plan(INCLINE, ROW), -2)
    _session(conn, d2, [(INCLINE, 3), (ROW, 3)], index=[0, 0])
    m = match_plan(conn, d2)
    assert m.opener_status == "unknown" and "tied" in m.opener_reason


def test_two_same_day_sessions_are_never_combined(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE, ROW), -2)
    _session(conn, D, [(INCLINE, 3)], hour=9)
    _session(conn, D, [(ROW, 3)], hour=17)
    m = match_plan(conn, D)
    assert m.status == "ambiguous" and m.workout_id is None
    assert executed_days(conn, D + timedelta(days=1)) == []


def test_a_non_hevy_copy_is_not_adherence_evidence(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE), -2)
    _session(conn, D, [(INCLINE, 3)], source="fitbod")
    assert match_plan(conn, D).status == "non_hevy"


def test_a_session_the_plan_barely_names_is_a_mismatch(conn) -> None:
    _revision_at(conn, D, _plan(INCLINE), -2)
    _session(conn, D, [(ROW, 3), (SQUAT, 3), ("Cable Curl", 3)])
    m = match_plan(conn, D)
    assert m.status == "mismatch" and m.overlap == 0.0


def test_a_real_workout_without_a_plan_still_contributes_exposure(conn) -> None:
    _session(conn, D, [(INCLINE, 4)])
    assert match_plan(conn, D).status == "no_plan"
    assert exposure_vector(conn, D)["chest"]["primary_credit"] == 4.0


def test_resubmitting_the_same_plan_is_not_a_new_revision(conn) -> None:
    a = record_revision(conn, D, _plan(INCLINE), source="t")
    again = record_revision(conn, D, _plan(INCLINE), source="t")
    changed = record_revision(conn, D, _plan(INCLINE, ROW), source="t")
    assert (a["revision"], a["created"]) == (1, True)
    assert (again["revision"], again["created"]) == (1, False)
    assert (changed["revision"], changed["created"]) == (2, True)
    row = conn.execute(
        "SELECT superseded_revision, delivery_status FROM plan_revisions "
        "WHERE plan_date = ? AND revision = 2",
        [D],
    ).fetchone()
    assert row == (1, "saved_locally")


def test_explicit_delete_removes_the_revisions_too(conn) -> None:
    record_revision(conn, D, _plan(INCLINE), source="t")
    delete_revisions(conn, D)
    assert conn.execute("SELECT COUNT(*) FROM plan_revisions").fetchone() == (0,)


def test_legacy_plan_row_without_revisions_is_read_by_its_created_at(conn) -> None:
    conn.execute(
        "INSERT INTO workout_plans (date, plan_json, source, created_at) VALUES (?, ?, 't', ?)",
        [
            D,
            json.dumps(_plan(INCLINE, ROW)),
            datetime.combine(D, datetime.min.time()) - timedelta(hours=3),
        ],
    )
    _session(conn, D, [(INCLINE, 3), (ROW, 3)])
    m = match_plan(conn, D)
    assert m.status == "matched" and m.legacy_revision and m.revision == 0


def test_bodyweight_sets_count_and_unmapped_lifts_are_ignored(conn) -> None:
    wid = _session(conn, D, [("Push-Up", 3), ("Not A Real Lift", 5)])
    conn.execute("UPDATE workout_sets SET weight_kg = 0 WHERE workout_id = ?", [wid])
    vec = exposure_vector(conn, D)
    assert vec["chest"]["physical_sets"] == 3
    assert set(vec) >= {"chest"} and all(m != "Not A Real Lift" for m in vec)


def test_an_arms_only_day_starts_the_cycle_from_the_stated_default(conn) -> None:
    from shc.training.session_design import scheduled_session

    _session(conn, D, [("Cable Curl", 4), ("Rear Delt Fly (Cable)", 3)])
    s = scheduled_session(conn, {}, D + timedelta(days=1), None)
    assert s is not None and "touched no region" in s.reason
