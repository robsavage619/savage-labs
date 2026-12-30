"""The morning journal: question rules, medication exceptions and pain exclusions."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from shc import journal, research
from shc.training.autoregulation import unavailable_exercises

TODAY = date.today()
YESTERDAY = TODAY - timedelta(days=1)


def _pain(conn, region: str, level: int, day: date = TODAY) -> None:
    conn.execute(
        "INSERT INTO daily_checkin (date, joint_pain_by_region_json) VALUES (?, ?) "
        "ON CONFLICT (date) DO UPDATE SET joint_pain_by_region_json = "
        "EXCLUDED.joint_pain_by_region_json",
        [day, json.dumps({region: level})],
    )


def _lift(conn, name: str, muscle: str) -> None:
    conn.execute(
        "INSERT INTO exercise_muscle (exercise_name, muscle, role) VALUES (?, ?, 'primary') "
        "ON CONFLICT DO NOTHING",
        [name, muscle],
    )


def _med(conn, mid: str, name: str, frequency: str, started: date | None = None) -> None:
    conn.execute(
        "INSERT INTO medications (id, name, dose, frequency, started) VALUES (?, ?, '1 mg', ?, ?)",
        [mid, name, frequency, started],
    )


def _keys(conn) -> list[str]:
    return [q["key"] for q in journal.today_journal(conn, TODAY)["questions"]]


def test_a_quiet_day_asks_only_the_fixed_questions(conn) -> None:
    out = journal.today_journal(conn, TODAY)
    assert [q["key"] for q in out["questions"]] == ["energy", "sick", "meds"]
    assert all(q["answer"] is None for q in out["questions"])


def test_limiting_pain_excludes_the_loading_lifts_and_a_twinge_does_not(conn) -> None:
    _lift(conn, "Test Knee Lift", "quads")
    _lift(conn, "Test Curl", "biceps")
    _pain(conn, "knee", 1)
    assert "Test Knee Lift" not in unavailable_exercises(conn)
    _pain(conn, "knee", 2)
    out = unavailable_exercises(conn)
    assert "Test Knee Lift" in out and "Test Curl" not in out
    assert "pain" in _keys(conn)


def test_pain_expires_after_the_window(conn) -> None:
    _lift(conn, "Test Knee Lift", "quads")
    _pain(conn, "knee", 3, TODAY - timedelta(days=journal.PAIN_WINDOW_DAYS))
    assert journal.pain_excluded(conn, TODAY) == {}


def test_a_recent_dose_change_asks_about_side_effects(conn) -> None:
    _med(conn, "m1", "Testol", "daily", TODAY - timedelta(days=3))
    assert "side_effects" in _keys(conn)


def test_medication_exceptions_are_stored_and_gate_propranolol(conn) -> None:
    _med(conn, "m1", "Testol", "daily", TODAY - timedelta(days=40))
    _med(conn, "m2", "Propranolol (test)", "PRN")
    journal.save_medications(
        conn,
        TODAY,
        [("Testol", "skipped", YESTERDAY), ("Propranolol (test)", "taken", TODAY)],
    )
    taken = dict(conn.execute("SELECT date, propranolol_taken FROM daily_checkin").fetchall())
    assert taken[TODAY] is True and taken[YESTERDAY] is False
    days = research.series(conn, "med:Testol")
    assert days[YESTERDAY] == 0.0 and days[TODAY] == 1.0

    journal.save_medications(conn, TODAY, [])
    assert research.series(conn, "med:Testol")[YESTERDAY] == 1.0
    assert research.series(conn, "med_exception")[YESTERDAY] == 0.0


def test_an_unknown_medication_is_refused(conn) -> None:
    with pytest.raises(ValueError, match="not on the medication list"):
        journal.save_medications(conn, TODAY, [("Nope", "skipped", YESTERDAY)])


def test_unanswered_is_absent_from_the_lab_and_none_is_zero(conn) -> None:
    conn.execute("INSERT INTO daily_checkin (date, energy_1_10) VALUES (?, 7)", [YESTERDAY])
    assert YESTERDAY not in research.series(conn, "self_pain")
    assert YESTERDAY not in research.series(conn, "self_sick")
    conn.execute(
        "INSERT INTO daily_checkin (date, joint_pain_by_region_json, muscle_soreness) "
        "VALUES (?, '{}', '{\"quads\": 2}')",
        [TODAY],
    )
    assert research.series(conn, "self_pain")[TODAY] == 0
    assert research.series(conn, "self_soreness")[TODAY] == 2


def test_lab_questions_are_asked_only_once_approved(conn) -> None:
    conn.execute(
        "INSERT INTO journal_question (key, text, purpose, start_date, end_date) "
        "VALUES ('lab_late_meal', 'Ate late?', 'sleep study', ?, ?)",
        [YESTERDAY, TODAY],
    )
    out = journal.today_journal(conn, TODAY)
    assert "lab_late_meal" not in [q["key"] for q in out["questions"]]
    assert [p["key"] for p in out["proposals"]] == ["lab_late_meal"]
    conn.execute("UPDATE journal_question SET status = 'approved'")
    assert "lab_late_meal" in _keys(conn)
    journal.save_answer(conn, TODAY, "lab_late_meal", 1)
    assert research.series(conn, "journal:Ate late?")[TODAY] == 1
    assert "journal:Ate late?" in [e["name"] for e in research.dictionary(conn)]
    assert journal.question_history(conn)[0]["yes"] == 1


def test_a_full_morning_still_asks_both_lab_questions(conn) -> None:
    _med(conn, "m1", "Testol", "daily", TODAY - timedelta(days=3))
    _pain(conn, "knee", 2)
    for key in ("lab_one", "lab_two"):
        conn.execute(
            "INSERT INTO journal_question (key, text, purpose, start_date, end_date, status) "
            "VALUES (?, ?, 'study', ?, ?, 'approved')",
            [key, key, YESTERDAY, TODAY],
        )
    assert {"side_effects", "pain", "lab_one", "lab_two"} <= set(_keys(conn))
