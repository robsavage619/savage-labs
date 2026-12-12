"""Cut phase: volume tops out at MAV, and the planner prompt follows the stored phase."""

from __future__ import annotations

from datetime import date, timedelta

import duckdb

from shc.ai.workout_planner import _bodyweight_rate_pct_wk, _cut_tracking_lines, _goal_lines
from shc.training.autoregulation import _decide, load_training_phase


def _d(current: float, perf: int, phase: str, emphasis: bool = False):
    # chest-like landmarks MEV 10 / MAV 16 / MRV 22; confidence clears the add gate.
    return _decide(
        "chest", current, 10, 16, 22, perf, 0.0, None,
        emphasis=emphasis, confidence=0.6, scored_weeks=4, phase=phase,
    )  # fmt: skip


def test_cut_holds_at_mav_where_build_keeps_adding():
    assert _d(16, perf=5, phase="build").target_sets == 17
    cut = _d(16, perf=5, phase="cut")
    assert cut.target_sets == 16
    assert "MAV (cut phase)" in cut.reason


def test_cut_trims_volume_already_above_mav():
    rx = _d(20, perf=5, phase="cut")
    assert rx.action == "cut"
    assert rx.target_sets == 16


def test_cut_still_lets_emphasis_ramp_below_mav():
    rx = _d(12, perf=5, phase="cut", emphasis=True)
    assert rx.target_sets == 14


def _set_phase(conn: duckdb.DuckDBPyConnection, value: str) -> None:
    conn.execute("DELETE FROM athlete_profile WHERE key = 'training_phase'")
    conn.execute("INSERT INTO athlete_profile (key, value) VALUES ('training_phase', ?)", [value])


def test_phase_defaults_to_build_and_rejects_unknown_values(conn):
    assert load_training_phase(conn) == "build"
    _set_phase(conn, " Cut ")
    assert load_training_phase(conn) == "cut"
    _set_phase(conn, "bulk")
    assert load_training_phase(conn) == "build"


def test_goal_lines_follow_phase_and_live_emphasis(conn):
    conn.execute("DELETE FROM muscle_emphasis")
    conn.execute(
        "INSERT INTO muscle_emphasis (muscle, weight, note) VALUES "
        "('side_delts', 1.0, 't'), ('lats', 1.0, 't')"
    )
    build = "\n".join(_goal_lines(conn))
    assert "PRIMARY GOAL: build muscle" in build
    assert "lats and side delts" in build
    _set_phase(conn, "cut")
    cut = "\n".join(_goal_lines(conn))
    assert "lose midsection fat" in cut
    assert "150 min/week" in cut
    assert "lats and side delts" in cut
    assert "biceps" not in cut


def test_research_goals_follow_phase(conn):
    from shc import research

    assert research.goal_weights(conn)["muscle"] > research.goal_weights(conn)["body"]
    assert research.brief(conn)["rules"]["goals"].startswith("Build muscle first")
    _set_phase(conn, "cut")
    weights = research.goal_weights(conn)
    assert weights["body"] > weights["muscle"]
    assert set(weights) == set(research.GOAL_WEIGHTS)  # research_team validates goal keys
    assert research.brief(conn)["rules"]["goals"].startswith("Lose fat while keeping muscle")


def test_bodyweight_rate_needs_enough_weigh_ins_and_reads_loss_per_week():
    d0 = date(2026, 11, 1)
    assert _bodyweight_rate_pct_wk([(d0, 100.0), (d0 + timedelta(days=20), 98.0)]) is None
    pts = [(d0 + timedelta(days=i), 100.0 - 0.1 * i) for i in range(0, 15, 2)]
    assert round(_bodyweight_rate_pct_wk(pts), 2) == -0.70


def test_cut_tracking_excludes_pickleball_and_flags_blind_weight(conn):
    today = date(2026, 11, 16)
    conn.execute(
        "INSERT INTO cardio_sessions (id, date, modality, duration_min, content_hash) VALUES "
        "('a', ?, 'pickleball', 231, 'h'), ('b', ?, 'walking', 40, 'h'), "
        "('c', ?, 'cross country skiing', 60, 'h'), ('d', ?, 'walking', 90, 'h')",
        [today, today - timedelta(days=2), today, today - timedelta(days=7)],
    )
    text = "\n".join(_cut_tracking_lines(conn, today))
    assert "Non-court cardio: 40 / 150 min" in text
    assert "Pickleball 231 min" in text
    assert "about 4 workday-lunch session(s)" in text
    assert "UNMEASURED — 0 weigh-in(s)" in text


def _steps(conn: duckdb.DuckDBPyConnection, day: date, n: int) -> None:
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, external_id, content_hash) "
        "VALUES ('apple', 'step_count', ?, ?, ?, 'h')",
        [day, n, f"apple:{day}"],
    )


def test_cut_tracking_flags_a_step_drop_against_worn_baseline(conn):
    today = date(2026, 11, 16)
    for i in range(7, 30):
        _steps(conn, today - timedelta(days=i), 14000)
    for i in range(5):
        _steps(conn, today - timedelta(days=i), 6000)
    _steps(conn, today - timedelta(days=5), 300)  # Watch off: not a worn day
    text = "\n".join(_cut_tracking_lines(conn, today))
    assert "Steps: 6,000/day over 5 worn days vs 14,000 baseline" in text
    assert "-57%" in text
    assert "lunch walk" in text


# ── P0: shared objective, planning_date, phase agreement ─────────────────────

import asyncio  # noqa: E402
import hashlib  # noqa: E402
from datetime import UTC, datetime  # noqa: E402

from shc.training.autoregulation import (  # noqa: E402
    _protein_gate,
    _recent_soreness,
    current_objective,
    load_training_phase_state,
    weekly_prescription,
)
from shc.training.objective import objective_lines, objective_summary, pacific_today  # noqa: E402


def _emphasis(conn: duckdb.DuckDBPyConnection) -> None:
    conn.execute("DELETE FROM muscle_emphasis")
    conn.execute(
        "INSERT INTO muscle_emphasis (muscle, weight, note) VALUES "
        "('side_delts', 1.0, 't'), ('lats', 1.0, 't')"
    )


def test_build_goal_text_is_byte_for_byte_unchanged(conn):
    """Characterization: P0 must not move the build-phase goal prose."""
    _emphasis(conn)
    text = "\n".join(_goal_lines(conn))
    assert hashlib.sha1(text.encode()).hexdigest()[:12] == "b266cc9b58e5"


def test_phase_state_reports_default_vs_stored(conn):
    assert load_training_phase_state(conn) == {"phase": "build", "source": "default"}
    _set_phase(conn, "cut")
    assert load_training_phase_state(conn) == {"phase": "cut", "source": "stored"}
    _set_phase(conn, "bulk")
    assert load_training_phase_state(conn) == {"phase": "build", "source": "default"}


def test_cut_objective_orders_priorities_and_flags_configured_cardio():
    cut = objective_summary("cut", emphasis=["lats"])
    assert cut["label"] == "Performance Cut"
    assert [p["code"] for p in cut["priorities"]] == ["safety", "retention", "hypertrophy"]
    assert cut["configured"]["non_court_cardio_min_wk"] == 150
    assert cut["suggested"] == []
    assert "muscle was kept" in cut["success_note"]
    build = objective_summary("build")
    assert build["label"] == "Build"
    assert build["configured"] == {} and build["success_note"] is None
    assert objective_summary("bulk")["phase"] == "build"


def test_one_objective_feeds_every_surface(conn):
    from shc.ai.workout_planner import _current_objective
    from shc.api.routers.report import render_prompt

    _emphasis(conn)
    _set_phase(conn, "cut")
    obj = current_objective(conn)
    assert _current_objective(conn) == obj
    block = "\n".join(objective_lines(obj))
    assert "OBJECTIVE v1: Performance Cut" in block and "lats" in block
    prompt = render_prompt(obj)
    assert prompt.startswith(block)
    assert "hypertrophy is the" not in prompt and "Performance" in prompt
    _set_phase(conn, "build")
    build_prompt = render_prompt(current_objective(conn))
    assert "OBJECTIVE v1: Build" in build_prompt and "Goal: build muscle" in build_prompt


def test_report_prompt_endpoint_and_phase_endpoint_agree(conn, monkeypatch):
    import shc.api.routers.dashboard as dashboard
    import shc.api.routers.report as report

    class _Keep:
        def __init__(self, c):
            self._c = c

        def __getattr__(self, name):
            return getattr(self._c, name)

        def close(self) -> None:
            return None

    monkeypatch.setattr(dashboard, "get_read_conn", lambda: _Keep(conn))
    monkeypatch.setattr(report, "get_read_conn", lambda: _Keep(conn))
    _set_phase(conn, "cut")
    phase = asyncio.run(dashboard.get_training_phase())
    prompt = asyncio.run(report.daily_report_prompt())
    assert phase["phase"] == "cut" and phase["label"] == "Performance Cut"
    assert phase["objective"] == prompt["objective"]
    assert phase["phase_source"] == "stored"


def test_context_states_the_stored_phase_once_per_surface(conn):
    from shc.ai.workout_planner import build_training_context

    _set_phase(conn, "cut")
    text, plan_date = build_training_context(conn, planning_date=date(2026, 12, 14))
    assert plan_date == date(2026, 12, 14)
    assert text.count("OBJECTIVE v1: Performance Cut") == 1
    assert "PRIMARY GOAL: lose midsection fat" in text


def test_pacific_midnight_and_dst_boundaries():
    utc = UTC
    assert pacific_today(datetime(2026, 12, 14, 7, 30, tzinfo=utc)) == date(2026, 12, 13)
    assert pacific_today(datetime(2026, 12, 14, 8, 5, tzinfo=utc)) == date(2026, 12, 14)
    # spring forward Sun 2026-03-08 10:00 UTC; fall back Sun 2026-11-01 09:00 UTC
    assert pacific_today(datetime(2026, 3, 9, 6, 59, tzinfo=utc)) == date(2026, 3, 8)
    assert pacific_today(datetime(2026, 3, 9, 7, 0, tzinfo=utc)) == date(2026, 3, 9)
    assert pacific_today(datetime(2026, 11, 2, 7, 59, tzinfo=utc)) == date(2026, 11, 1)
    assert pacific_today(datetime(2026, 11, 2, 8, 0, tzinfo=utc)) == date(2026, 11, 2)


def test_sunday_to_monday_rollover_uses_planning_date_not_host_today(conn):
    sunday = weekly_prescription(conn, planning_date=date(2026, 12, 13))
    monday = weekly_prescription(conn, planning_date=date(2026, 12, 14))
    assert sunday.week_start == date(2026, 12, 7)
    assert monday.week_start == date(2026, 12, 14)
    assert sunday.remaining_week["days_left"] == 1
    assert monday.remaining_week["days_left"] == 5


def test_fall_back_sunday_belongs_to_the_prior_monday_week(conn):
    rx = weekly_prescription(conn, planning_date=date(2026, 11, 1))
    assert rx.week_start == date(2026, 10, 26)


def test_default_planning_date_is_pacific_today(conn):
    from shc.training.objective import pacific_today

    assert (
        weekly_prescription(conn).week_start
        == weekly_prescription(conn, planning_date=pacific_today()).week_start
    )


def test_history_windows_follow_planning_date_and_never_read_ahead(conn):
    conn.execute(
        "INSERT INTO daily_checkin (date, protein_grams, muscle_soreness) "
        "VALUES ('2026-12-10', 100, '{\"chest\": 2}')"
    )
    assert _protein_gate(conn, date(2026, 12, 12))["days_logged"] == 1
    assert _protein_gate(conn, date(2026, 12, 9))["days_logged"] == 0  # not yet measured
    assert _protein_gate(conn, date(2027, 2, 1))["days_logged"] == 0  # aged out
    assert _recent_soreness(conn, today=date(2026, 12, 12)) == {"chest": 2.0}
    assert _recent_soreness(conn, today=date(2026, 12, 9)) == {}
    assert _recent_soreness(conn, today=date(2027, 2, 1)) == {}
