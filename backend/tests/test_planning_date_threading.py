"""Sunday-evening planning for Monday, and Pacific dates, on the prescription path."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from shc.training import autoregulation, mesocycle
from shc.training.mesocycle import active_mesocycle, mesocycle_context_block
from shc.training.objective import pacific_today

SUNDAY = date(2026, 12, 13)
MONDAY = date(2026, 12, 14)


@pytest.fixture
def block(conn):
    """A 4-week block that started 2026-11-16: Sunday is week 4, Monday is week 5 (deload)."""
    conn.execute(
        "UPDATE mesocycles SET started_on = ?, planned_weeks = 4, status = 'active'",
        [date(2026, 11, 16)],
    )


def test_a_monday_plan_made_sunday_gets_mondays_meso_week(conn, block) -> None:
    sun, mon = active_mesocycle(conn, SUNDAY), active_mesocycle(conn, MONDAY)
    assert (sun.week_number, sun.is_deload_week) == (4, False)
    assert (mon.week_number, mon.is_deload_week) == (5, True)


def test_daily_state_reads_the_deload_decision_for_the_planning_date(conn, monkeypatch) -> None:
    from shc.metrics import compute_daily_state

    seen: list[date | None] = []
    real = autoregulation.weekly_deload_status

    def spy(c, today=None):
        seen.append(today)
        return real(c, today)

    monkeypatch.setattr(autoregulation, "weekly_deload_status", spy)
    compute_daily_state(conn, planning_date=MONDAY)
    assert seen == [MONDAY]


def test_the_deload_context_counts_the_meso_week_as_of_the_planning_date(conn, block) -> None:
    state_sun = autoregulation._weekly_deload_context(conn, SUNDAY)[0]
    state_mon = autoregulation._weekly_deload_context(conn, MONDAY)[0]
    assert (state_sun.week_number, state_mon.week_number) == (4, 5)


def test_context_block_and_maintenance_table_use_the_planning_week(
    conn, block, monkeypatch
) -> None:
    import shc.training.volume as volume

    weeks: list[date] = []
    starts: list[date] = []
    real_vol = volume.weekly_muscle_volume
    real_direct = mesocycle.direct_sets_by_week
    monkeypatch.setattr(
        volume,
        "weekly_muscle_volume",
        lambda c, w, *a, **k: weeks.append(w) or real_vol(c, w, *a, **k),
    )
    monkeypatch.setattr(
        mesocycle,
        "direct_sets_by_week",
        lambda c, s, *a, **k: starts.append(s) or real_direct(c, s, *a, **k),
    )
    mesocycle_context_block(conn, MONDAY)
    assert weeks == [MONDAY]  # Monday's own ISO week, not Sunday's
    assert starts and all(s <= MONDAY for s in starts)
    assert max(starts) + timedelta(weeks=mesocycle._MAINTENANCE_LOOKBACK_WEEKS - 1) == MONDAY


def test_pacific_today_is_the_calendar_date_in_los_angeles_not_the_host(monkeypatch) -> None:
    # 06:30 UTC on the 13th is still the 12th, 22:30, in Los Angeles (PST).
    assert pacific_today(datetime(2026, 12, 13, 6, 30, tzinfo=UTC)) == date(2026, 12, 12)
    assert pacific_today(datetime(2026, 12, 13, 8, 30, tzinfo=UTC)) == date(2026, 12, 13)


def test_defaults_on_the_planning_path_follow_the_pacific_date(conn, block, monkeypatch) -> None:
    """With no date passed, every default reads Pacific today (Sunday here), never the host."""
    import shc.training.objective as objective

    monkeypatch.setattr(objective, "pacific_today", lambda now=None: SUNDAY)
    assert active_mesocycle(conn).week_number == 4
    assert autoregulation._weekly_deload_context(conn)[0].week_number == 4
    assert autoregulation.weekly_prescription(conn).week_start == date(2026, 12, 7)


def test_validation_and_save_defaults_are_pacific(conn, monkeypatch) -> None:
    import shc.ai.workout_planner as wp

    monkeypatch.setattr(wp, "pacific_today", lambda now=None: date(2026, 12, 12))
    plan = {"blocks": [{"exercises": [{"name": "Cable Curl", "weight_lbs": 30.0}]}]}
    import asyncio

    async def go() -> None:
        from shc.db import schema

        monkeypatch.setattr(schema, "write_ctx", lambda: _Ctx(conn))
        monkeypatch.setattr(wp, "write_ctx", lambda: _Ctx(conn))
        await wp.save_plan(plan)

    class _Ctx:
        def __init__(self, c):
            self.c = c

        async def __aenter__(self):
            return self.c

        async def __aexit__(self, *a):
            return False

    asyncio.run(go())
    assert conn.execute("SELECT date FROM workout_plans").fetchone()[0] == date(2026, 12, 12)
    assert conn.execute("SELECT plan_date FROM plan_revisions").fetchone()[0] == date(2026, 12, 12)
