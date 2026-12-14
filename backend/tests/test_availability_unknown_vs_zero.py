"""Gym time: unknown is a labeled default, zero is no workout, 30/75 are confirmed and capped."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from shc import training_availability as ta
from shc.training import decision_build as db
from shc.training.session_order import DEFAULT_SESSION_MIN

NOW = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)  # Saturday, Pacific
DAY = date(2026, 12, 15)
STATE = {"gates": {"max_intensity": "moderate"}}
PLAN = {"session_day": "Upper-A", "exercises": []}


def _set_gym(conn, minutes: int | None) -> None:
    if minutes is not None:
        ta.update(conn, [{"date": str(DAY), "gym_minutes": minutes, "expected_version": 0}], NOW)


@pytest.mark.parametrize(
    ("gym", "minutes", "source"),
    [
        (None, DEFAULT_SESSION_MIN, "default_budget"),
        (0, 0, "confirmed_availability"),
        (30, 30, "confirmed_availability"),
        (75, 75, "confirmed_availability"),
        (120, DEFAULT_SESSION_MIN, "confirmed_availability"),
    ],
)
def test_minutes_and_source_for_unknown_zero_and_confirmed(gym, minutes, source) -> None:
    assert db._minutes({"gym_minutes": gym}) == (minutes, source)


@pytest.mark.parametrize(("gym", "unknown"), [(None, True), (0, False), (30, False), (75, False)])
def test_preplan_and_for_plan_agree_on_unknown_vs_zero(conn, gym, unknown) -> None:
    _set_gym(conn, gym)
    pre = db.preplan(conn, DAY, STATE)
    rec = db.for_plan(conn, DAY, PLAN, STATE)
    for r in (pre, rec):
        assert ("gym_time" in r["unknowns"]) is unknown
        if gym == 0:
            assert r["minutes_available"] == 0 and r["status"] == "unavailable"
        else:
            assert r["minutes_available"] == (gym if gym is not None else DEFAULT_SESSION_MIN)
    src = next(f["source"] for f in pre["facts"] if f["key"] == "minutes_available")
    assert src == ("default_budget" if gym is None else "confirmed_availability")


def _accept(conn, day: date, session_day: str = "Upper-A") -> None:
    conn.execute(
        "INSERT INTO workout_plans (date, plan_json) VALUES (?, ?)",
        [day, json.dumps({"session_day": session_day})],
    )


def test_preview_uses_the_same_interpretation_for_proposed_sessions(conn) -> None:
    ta.update(conn, [{"date": "2026-12-14", "gym_minutes": 120, "expected_version": 0}], NOW)
    out = db.preview(conn, date(2026, 12, 12), NOW)
    prop = next(c["proposed"] for c in out["changed"] if c["date"] == "2026-12-14")
    assert prop["minutes_available"] == DEFAULT_SESSION_MIN
    assert "gym_time" not in prop["unknowns"]
    src = next(f["source"] for f in prop["facts"] if f["key"] == "minutes_available")
    assert src == "confirmed_availability"


def test_canceled_accepted_session_is_shown_as_a_removal_and_history_is_untouched(conn) -> None:
    _accept(conn, DAY)
    ta.update(conn, [{"date": str(DAY), "gym_minutes": 0, "expected_version": 0}], NOW)
    before = conn.execute("SELECT * FROM workout_plans").fetchall()
    out = db.preview(conn, date(2026, 12, 12), NOW)
    ch = next(c for c in out["changed"] if c["date"] == str(DAY))
    assert ch["was"] == "Upper-A" and ch["proposed"] is None and ch["removal"] is True
    assert ch["reasons"] and conn.execute("SELECT * FROM workout_plans").fetchall() == before
    assert conn.execute("SELECT count(*) FROM plan_revisions").fetchone()[0] == 0


def test_a_day_with_no_session_and_no_accepted_plan_is_not_listed(conn) -> None:
    ta.update(conn, [{"date": str(DAY), "gym_minutes": 0, "expected_version": 0}], NOW)
    out = db.preview(conn, date(2026, 12, 12), NOW)
    assert all(c["date"] != str(DAY) for c in out["changed"])
