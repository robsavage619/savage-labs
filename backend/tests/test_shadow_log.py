from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from shc import training_availability as ta
from shc.training import shadow_log
from shc.training_schedule import SCHEDULE_VERSION

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)  # Monday, Pacific
TODAY = date(2026, 12, 14)


def _accept(conn, day: date, session_day: str, revision: int = 1) -> None:
    conn.execute(
        "INSERT INTO plan_revisions (plan_date, revision, plan_hash, plan_json, source, "
        "decision_json) VALUES (?, ?, 'h', '{}', 'test', ?)",
        [day, revision, json.dumps({"session_day": session_day})],
    )


def test_each_arm_is_logged_once_and_a_disagreement_is_recorded(conn) -> None:
    ta.update(conn, [{"date": str(TODAY), "gym_minutes": 75, "expected_version": 0}], NOW)
    assert shadow_log.capture(conn, "candidate", NOW) == "logged"
    assert shadow_log.capture(conn, "candidate", NOW) == "already logged"
    assert shadow_log.capture(conn, "baseline", NOW).startswith("not logged")
    cand = json.loads(
        conn.execute(
            "SELECT decision_json FROM plan_decision_log WHERE arm='candidate'"
        ).fetchone()[0]
    )
    proposed = (cand["day"]["session"] or {}).get("session_day")
    _accept(conn, TODAY, "Nonexistent-Day")
    assert shadow_log.capture(conn, "baseline", NOW) == "logged"
    why = conn.execute(
        "SELECT disagreement_reason FROM plan_decision_log WHERE arm='baseline'"
    ).fetchone()[0]
    assert why and "Nonexistent-Day" in why and (proposed or "no session") in why
    with pytest.raises(ValueError):
        shadow_log.capture(conn, "other", NOW)


def test_report_counts_toward_the_minimums_and_never_passes_on_one_day(conn) -> None:
    assert shadow_log.report(conn, NOW)["meets_minimum"] is False
    ta.update(conn, [{"date": str(TODAY), "gym_minutes": 75, "expected_version": 0}], NOW)
    shadow_log.capture(conn, "candidate", NOW)
    _accept(conn, TODAY, "Nonexistent-Day")
    shadow_log.capture(conn, "baseline", NOW)
    r = shadow_log.report(conn, NOW)
    assert r["eligible_sessions"] == 1 and len(r["disagreements"]) == 1
    assert r["schedule_change_seen"] is True and r["meets_minimum"] is False
    later = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    assert shadow_log.report(conn, later)["days_elapsed"] == 17


def test_a_session_on_an_unusable_day_is_a_hard_failure(conn) -> None:
    conn.execute(
        "INSERT INTO plan_decision_log (plan_date, arm, decision_json, cutoff_at) VALUES "
        "(?, 'candidate', ?, ?)",
        [
            TODAY,
            json.dumps(
                {
                    "day": {"session": {"session_day": "Upper-A"}, "slot": "unavailable"},
                    "unplaceable": [],
                    "protocol_alerts": [],
                    "schedule_version": SCHEDULE_VERSION,
                }
            ),
            NOW,
        ],
    )
    r = shadow_log.report(conn, NOW)
    assert r["hard_failures"] and r["meets_minimum"] is False


def test_a_date_without_a_candidate_row_counts_for_nothing(conn) -> None:
    _accept(conn, TODAY, "Upper-A")
    assert shadow_log.capture(conn, "baseline", NOW) == "logged"
    r = shadow_log.report(conn, NOW)
    assert r["first_captured"] is None and r["days_elapsed"] == 0
    assert r["eligible_sessions"] == 0 and r["disagreements"] == []
    assert r["schedule_change_seen"] is False


def test_rows_from_an_older_scheduler_do_not_count(conn) -> None:
    conn.execute(
        "INSERT INTO plan_decision_log (plan_date, arm, decision_json, cutoff_at) VALUES "
        "(?, 'candidate', ?, ?)",
        [
            TODAY,
            json.dumps(
                {
                    "day": {"session": None, "slot": "likely"},
                    "unplaceable": [],
                    "protocol_alerts": [],
                    "schedule_version": SCHEDULE_VERSION - 1,
                }
            ),
            NOW,
        ],
    )
    assert shadow_log.report(conn, NOW)["first_captured"] is None
