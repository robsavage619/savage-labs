from __future__ import annotations

from datetime import date, datetime, timedelta

import duckdb
import pytest

from shc import walking_views as wv
from shc.pickleball_lab import PT

TODAY = date(2026, 6, 17)  # a Wednesday


def _m(
    conn: duckdb.DuckDBPyConnection,
    metric: str,
    d: date,
    v: float,
    hour: int = 9,
    daily: bool = False,
) -> None:
    ts = datetime(d.year, d.month, d.day, 0 if daily else hour, tzinfo=PT)
    ext = f"shortcut:{metric}:{ts.isoformat()}" if daily else f"x:{metric}:{d}:{hour}"
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, unit, external_id, content_hash) "
        "VALUES ('apple_health', ?, ?, ?, 'u', ?, 'h')",
        [metric, ts, v, ext],
    )


def _court(conn: duckdb.DuckDBPyConnection, d: date, minutes: int = 60, n: int = 0) -> None:
    conn.execute(
        "INSERT INTO cardio_sessions (id, date, modality, duration_min, content_hash) VALUES (?, ?, 'pickleball', ?, 'h')",
        [f"c{d}-{n}", d, minutes],
    )


def _gait_day(conn: duckdb.DuckDBPyConnection, d: date, speed: float) -> None:
    for m in wv.GAIT:
        _m(conn, m, d, speed)


def _workout(conn: duckdb.DuckDBPyConnection, wid: str, start: datetime, minutes: int) -> None:
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, ended_at, kind, content_hash) VALUES (?, 'whoop', ?, ?, 'x', 'h')",
        [
            wid,
            start,
            start + timedelta(minutes=minutes),
        ],
    )


def test_overlapping_court_windows_are_counted_and_kept_out_of_isolated(conn) -> None:
    a = TODAY - timedelta(days=20)
    _court(conn, a)
    _court(conn, a, 30, 1)  # a second entry the same date groups once
    _court(conn, a + timedelta(days=1))  # consecutive court day
    iso = TODAY - timedelta(days=10)
    _court(conn, iso)
    for d in (a + timedelta(days=1), a + timedelta(days=2), iso + timedelta(days=1)):
        _gait_day(conn, d, 1.3)
    out = wv.gait_after_court(conn, TODAY, weeks=8)
    assert out["counts"]["court_dates"] == 3
    d1 = out["data"]["lags"]["walking_speed_m_s"]["+1"]
    # a+1 (itself court), (a+1)+1, iso+1: three values, two of them in overlapping windows
    assert d1["all"]["n"] == 3
    assert d1["lag_day_is_court"] == 1
    assert d1["window_overlaps_other_court"] == 2
    assert d1["isolated"]["n"] == 1
    assert out["data"]["lab_eligible"] is False


def test_missing_lag_day_is_missing_not_zero(conn) -> None:
    c = TODAY - timedelta(days=9)
    _court(conn, c)
    _gait_day(conn, c - timedelta(days=1), 1.2)
    lag = wv.gait_after_court(conn, TODAY, weeks=4)["data"]["lags"]["walking_speed_m_s"]
    assert lag["-1"]["all"] == {"n": 1, "median": 1.2, "q1": 1.2, "q3": 1.2}
    assert lag["+1"]["all"]["n"] == 0 and lag["+1"]["missing"] == 1


def test_gait_history_marks_recording_change_and_gap_weeks(conn) -> None:
    _m(conn, "walking_speed_m_s", TODAY - timedelta(days=30), 1.25)
    _m(conn, "walking_speed_m_s", TODAY - timedelta(days=2), 1.15, daily=True)
    out = wv.gait_after_court(conn, TODAY, weeks=6)
    hist = out["data"]["history"]
    assert [w["eras"] for w in hist if w["eras"]] == [["samples"], ["daily"]]
    assert any(
        w["walking_speed_m_s"]["n_days"] == 0 and w["walking_speed_m_s"]["median"] is None
        for w in hist
    )
    assert any("recording changed" in r for r in out["reasons"])


def test_walking_hr_marks_recording_change(conn) -> None:
    _m(conn, "walking_heart_rate_avg", TODAY - timedelta(days=30), 90.0)
    _m(conn, "walking_heart_rate_avg", TODAY - timedelta(days=2), 85.0, daily=True)
    out = wv.walking_hr_weekly(conn, TODAY, weeks=6)
    eras = [w["eras"] for w in out["data"]["weeks"]]
    assert ["samples"] in eras and ["daily"] in eras
    assert any("recording changed" in r for r in out["reasons"])


def test_day_median_uses_pacific_date(conn) -> None:
    d = TODAY - timedelta(days=5)
    _m(conn, "walking_heart_rate_avg", d, 100.0, hour=23)  # 23:00 PT is the next UTC day
    rows = wv.walking_hr_weekly(conn, TODAY, weeks=4)["data"]["weeks"]
    week = next(w for w in rows if w["week"] == str(d - timedelta(days=d.weekday())))
    assert week["hr_days"] == 1 and week["hr_median"] == 100.0


def test_walking_hr_and_speed_stay_separate_with_matched_count(conn) -> None:
    d = TODAY - timedelta(days=3)
    _m(conn, "walking_heart_rate_avg", d, 104.0)
    _m(conn, "walking_heart_rate_avg", d - timedelta(days=1), 108.0)
    _m(conn, "walking_speed_m_s", d, 1.25)
    out = wv.walking_hr_weekly(conn, TODAY, weeks=4)
    w = next(x for x in out["data"]["weeks"] if x["hr_days"])
    assert (
        w["hr_median"],
        w["hr_days"],
        w["speed_median"],
        w["speed_days"],
        w["matched_days"],
    ) == (106.0, 2, 1.25, 1, 1)
    assert not any(k for k in w if "ratio" in k or "efficiency" in k)
    _m(conn, "six_min_walk_test_m", date(2025, 9, 10), 600.0)
    tests = wv.walking_hr_weekly(conn, TODAY, weeks=4)["data"]["historical_tests"]
    assert tests[0] == {"metric": "six_min_walk_test_m", "n": 1, "last_date": "2025-09-10"}


def test_movement_never_splits_steps_and_counts_overlaps_once(conn) -> None:
    out0 = wv.movement_daily(conn, TODAY, weeks=2)
    lo = date.fromisoformat(out0["data"]["window_start"])
    for i in range(14):
        _m(conn, "step_count", lo + timedelta(days=i), 1000.0 + i, daily=True)
    start = datetime(lo.year, lo.month, lo.day, 7, tzinfo=PT)
    _workout(conn, "w1", start, 60)
    _workout(conn, "w2", start + timedelta(minutes=30), 60)  # overlaps w1 by 30 min
    _court(conn, lo, 45)
    out = wv.movement_daily(conn, TODAY, weeks=2)
    first = out["data"]["days"][0]
    assert (first["steps"], first["activity_min"], first["court_min"], first["recording"]) == (
        1000.0,
        90.0,
        45.0,
        "daily_total",
    )
    assert out["data"]["split_supported"] is False
    assert out["counts"]["complete_weeks"] == 2
    assert out["data"]["window_end"] < str(TODAY)


def test_movement_gap_day_breaks_complete_week_and_is_not_zero(conn) -> None:
    lo = date.fromisoformat(wv.movement_daily(conn, TODAY, weeks=2)["data"]["window_start"])
    for i in range(14):
        if i != 3:
            _m(conn, "step_count", lo + timedelta(days=i), 5000.0)
    out = wv.movement_daily(conn, TODAY, weeks=2)
    assert out["data"]["days"][3]["steps"] is None
    assert out["counts"] == {
        "days": 14,
        "days_with_steps": 13,
        "missing_days": 1,
        "complete_weeks": 1,
    }
    assert out["data"]["weekdays"][3]["steps"]["n"] == 1


@pytest.mark.parametrize(
    "fn,bad", [(wv.gait_after_court, 3), (wv.walking_hr_weekly, 600), (wv.movement_daily, 1)]
)
def test_window_bounds(conn, fn, bad) -> None:
    with pytest.raises(ValueError):
        fn(conn, TODAY, bad)


def test_weekly_range_is_min_and_max_of_the_weeks_daily_medians(conn) -> None:
    wk = date(2026, 6, 8)  # a Monday, one full week before the Wednesday TODAY
    for i, v in enumerate((1.0, 1.4, 1.2)):
        _m(conn, "walking_heart_rate_avg", wk + timedelta(days=i), 90.0 + i * 10)
        _m(conn, "walking_speed_m_s", wk + timedelta(days=i), v)
        _m(
            conn, "walking_speed_m_s", wk + timedelta(days=i), v + 0.2, hour=15
        )  # same day, median of two
    _m(conn, "walking_heart_rate_avg", wk + timedelta(days=8), 70.0)  # next week: one day
    hr = {w["week"]: w for w in wv.walking_hr_weekly(conn, TODAY, weeks=4)["data"]["weeks"]}
    week = hr[str(wk)]
    assert (week["hr_min"], week["hr_median"], week["hr_max"], week["hr_days"]) == (
        90.0,
        100.0,
        110.0,
        3,
    )
    assert (week["speed_min"], week["speed_max"]) == (1.1, 1.5)  # daily medians, not raw samples
    single = hr[str(wk + timedelta(days=7))]
    assert (single["hr_min"], single["hr_median"], single["hr_max"]) == (70.0, 70.0, 70.0)
    gap = hr[str(wk - timedelta(days=7))]
    assert gap["hr_min"] is None and gap["hr_max"] is None


def test_gait_history_carries_the_same_range(conn) -> None:
    wk = date(2026, 6, 8)
    for i, v in enumerate((1.0, 1.4)):
        _m(conn, "walking_speed_m_s", wk + timedelta(days=i), v)
    h = {w["week"]: w for w in wv.gait_after_court(conn, TODAY, weeks=4)["data"]["history"]}
    assert (h[str(wk)]["walking_speed_m_s"]["min"], h[str(wk)]["walking_speed_m_s"]["max"]) == (
        1.0,
        1.4,
    )
    assert h[str(wk - timedelta(days=7))]["walking_speed_m_s"]["min"] is None


def test_freshness_flags_a_feed_that_stopped_and_one_that_is_current(conn) -> None:
    _m(conn, "walking_heart_rate_avg", TODAY - timedelta(days=40), 90.0)
    _m(conn, "step_count", TODAY - timedelta(days=1), 5000.0)
    hr = wv.walking_hr_weekly(conn, TODAY, weeks=8)["freshness"]
    assert (hr["newest_reading"], hr["age_days"], hr["stale"]) == (
        str(TODAY - timedelta(days=40)),
        40,
        True,
    )
    assert wv.movement_daily(conn, TODAY, weeks=2)["freshness"] == {
        "newest_reading": str(TODAY - timedelta(days=1)),
        "age_days": 1,
        "stale_after_days": wv.STALE_AFTER_DAYS,
        "stale": False,
    }


def test_freshness_with_no_readings_is_stale_not_current(conn) -> None:
    f = wv.gait_after_court(conn, TODAY, weeks=4)["freshness"]
    assert f["newest_reading"] is None and f["stale"] is True


def test_zero_readings_are_dropped_and_reported_but_zero_asymmetry_is_kept(conn) -> None:
    d = TODAY - timedelta(days=3)
    _m(conn, "walking_heart_rate_avg", d, 0.0)
    _m(conn, "walking_heart_rate_avg", d + timedelta(days=1), 88.0)
    _m(conn, "walking_speed_m_s", d, 0.0)
    _m(conn, "walking_asymmetry_pct", d, 0.0)
    hr = wv.walking_hr_weekly(conn, TODAY, weeks=4)
    assert hr["counts"]["hr_days"] == 1 and hr["counts"]["speed_days"] == 0
    assert hr["counts"]["rows_zero_excluded"] == 2 and wv.ZERO_REASON in hr["reasons"]
    gait = wv.gait_after_court(conn, TODAY, weeks=4)
    assert (
        gait["counts"]["gait_days"] == 1
    )  # the zero asymmetry day counts; the zero speed does not
    assert gait["counts"]["rows_zero_excluded"] == 1
