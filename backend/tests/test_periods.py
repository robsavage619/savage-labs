from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from shc import periods

TODAY = date(2026, 12, 12)  # Saturday; newest complete week starts 2026-11-30
DENSE = periods.SPECS["hrv_ms"]
SPARSE = periods.SPECS["completion_verified_pct"]
ACTIVITY = periods.SPECS["lifting_days"]


def _daily(start: date, weeks: int, per_week: int, value: float, era: str = "whoop"):
    d, e = {}, {}
    for w in range(weeks):
        for i in range(per_week):
            day = start + timedelta(days=7 * w + i)
            d[day], e[day] = value, era
    return d, e


def _rows(spec, data, start: date, n: int):
    return [periods.week_row(spec, data, s) for s in periods.mondays(start, n)]


def test_default_windows_are_last_two_complete_eight_week_blocks() -> None:
    a, b = periods.validate(None, None, 8, TODAY)
    assert b + timedelta(days=55) == date(2026, 11, 30) + timedelta(days=6)
    assert (b - a).days == 56 and a.weekday() == b.weekday() == 0


@pytest.mark.parametrize(
    ("a", "b", "weeks"),
    [
        (date(2026, 9, 1), date(2026, 9, 7), 8),  # a not a Monday
        (date(2026, 9, 7), date(2026, 10, 5), 8),  # overlap
        (date(2026, 9, 7), date(2026, 10, 5), 5),  # bad weeks
        (date(2026, 9, 7), date(2026, 12, 7), 8),  # b window unfinished/future
        (date(2026, 9, 7), None, 8),  # only one given
    ],
)
def test_validate_rejects(a, b, weeks) -> None:
    with pytest.raises(ValueError):
        periods.validate(a, b, weeks, TODAY)


def test_pacific_mondays_across_dst() -> None:
    # Sun 2026-03-08 23:30 PST is already Mon in UTC; the spring-forward is that night.
    late_sunday = datetime(2026, 3, 9, 6, 30, tzinfo=UTC)  # 23:30 PST on Sun 03-08
    assert periods.local_date(late_sunday) == date(2026, 3, 8)
    assert periods.monday_of(periods.local_date(late_sunday)) == date(2026, 3, 2)
    fall = datetime(2026, 11, 2, 7, 59, tzinfo=UTC)  # 23:59 PST Sun 11-01 after fall-back
    assert periods.local_date(fall) == date(2026, 11, 1)
    for start in (date(2026, 3, 2), date(2026, 10, 26)):
        ms = periods.mondays(start, 4)
        assert all(m.weekday() == 0 for m in ms)
        assert {(y - x).days for x, y in zip(ms, ms[1:], strict=False)} == {7}


def test_dense_week_needs_five_days_and_gap_is_not_zero() -> None:
    start = date(2026, 9, 7)
    d, e = _daily(start, 1, 4, 60.0)
    row = periods.week_row(DENSE, periods.Loaded(daily=d, era=e), start)
    assert not row["qualified"] and row["value"] is None and row["state"] == "too_few_days"
    d, e = _daily(start, 1, 5, 60.0)
    assert periods.week_row(DENSE, periods.Loaded(daily=d, era=e), start)["qualified"]


def test_one_extreme_session_cannot_win_a_sparse_period() -> None:
    base = date(2026, 1, 5)
    # Window 1: one extreme week in 8 (12.5% coverage). Window 2: steady 70s.
    daily = {base + timedelta(days=7 * 2): 100.0}
    for w in range(8, 16):
        daily[base + timedelta(days=7 * w)] = 70.0
    data = periods.Loaded(daily=daily, default_era="hevy")
    rows = _rows(SPARSE, data, base, 16)
    best = periods.best_period(rows, "higher", SPARSE)
    assert best["windows_searched"] == 9
    assert [t["start"] for t in best["top"]][0] == str(base + timedelta(days=56))
    assert all(t["value"] == 70.0 for t in best["top"])
    assert best["skipped"]["insufficient_coverage"] >= 1


def test_best_period_tie_goes_to_most_recent_and_respects_direction() -> None:
    base = date(2026, 1, 5)
    daily = {base + timedelta(days=7 * w): 50.0 for w in range(12)}
    rows = _rows(SPARSE, periods.Loaded(daily=daily, default_era="h"), base, 12)
    top = periods.best_period(rows, "higher", SPARSE)["top"]
    assert top[0]["end"] == rows[-1]["end"]
    assert periods.best_period(rows, "lower", SPARSE)["top"][0]["end"] == rows[-1]["end"]


def test_sensor_transition_splits_era_and_withholds_delta() -> None:
    base = date(2026, 1, 5)
    d1, e1 = _daily(base, 8, 6, 50.0, "whoop")
    d2, e2 = _daily(base + timedelta(days=56), 8, 6, 80.0, "apple")
    data = periods.Loaded(daily={**d1, **d2}, era={**e1, **e2})
    wa = periods.summarize(_rows(DENSE, data, base, 8))
    wb = periods.summarize(_rows(DENSE, data, base + timedelta(days=56), 8))
    cmp = periods.compare(wa, wb)
    assert cmp["absolute"] is None and "incompatible" in cmp["reason"]
    assert wa["value"] == 50.0 and wb["value"] == 80.0  # still shown side by side
    rows = _rows(DENSE, data, base, 16)
    best = periods.best_period(rows, "higher", DENSE)
    assert best["skipped"]["incompatible_era"] == 7  # windows straddling the switch
    assert best["eligible"] == 2


def test_delta_relative_needs_positive_denominator_and_noise_band() -> None:
    base = date(2026, 1, 5)
    vals = [10, 12, 9, 11, 10, 13, 9, 12]
    d, e = {}, {}
    for w, v in enumerate(vals):
        for i in range(6):
            d[base + timedelta(days=7 * w + i)] = float(v)
            e[base + timedelta(days=7 * w + i)] = "w"
    b0 = base + timedelta(days=56)
    for w in range(8):
        for i in range(6):
            d[b0 + timedelta(days=7 * w + i)] = 20.0
            e[b0 + timedelta(days=7 * w + i)] = "w"
    data = periods.Loaded(daily=d, era=e)
    cmp = periods.compare(
        periods.summarize(_rows(DENSE, data, base, 8)),
        periods.summarize(_rows(DENSE, data, b0, 8)),
    )
    assert cmp["absolute"] == 9.5 and cmp["relative_pct"] == 90.5
    assert cmp["noise"]["band"] > 0 and cmp["noise"]["within_noise"] is False
    zero = periods.Loaded(
        daily={k: 0.0 for k in d if k < b0} | {k: 5.0 for k in d if k >= b0}, era=e
    )
    z = periods.compare(
        periods.summarize(_rows(DENSE, zero, base, 8)),
        periods.summarize(_rows(DENSE, zero, b0, 8)),
    )
    assert z["absolute"] == 5.0 and z["relative_pct"] is None


def test_a_shift_two_medians_cannot_resolve_is_inside_the_noise_band() -> None:
    """1.5 is past half an SD here, but eight noisy weeks a side cannot show it."""
    base = date(2026, 1, 5)
    b0 = base + timedelta(days=56)
    vals = [10, 12, 9, 11, 10, 13, 9, 12] + [12] * 8
    d = {base + timedelta(days=7 * w + i): float(v) for w, v in enumerate(vals) for i in range(6)}
    data = periods.Loaded(daily=d, era=dict.fromkeys(d, "w"))
    cmp = periods.compare(
        periods.summarize(_rows(DENSE, data, base, 8)),
        periods.summarize(_rows(DENSE, data, b0, 8)),
    )
    assert cmp["absolute"] == 1.5
    assert cmp["noise"]["within_noise"] is True


def test_activity_gap_outside_recorded_span_is_unknown_not_zero() -> None:
    base = date(2026, 1, 5)
    data = periods.Loaded(daily={base + timedelta(days=7): 1.0, base + timedelta(days=35): 1.0})
    rows = _rows(ACTIVITY, data, base - timedelta(days=14), 9)
    assert [r["qualified"] for r in rows] == [False] * 3 + [True] * 5 + [False]
    assert [r["value"] for r in rows[3:8]] == [1.0, 0.0, 0.0, 0.0, 1.0]
    assert rows[0]["state"] == "gap" and rows[0]["value"] is None


def test_stale_rollup_weeks_are_excluded_with_last_usable_date() -> None:
    base = date(2026, 1, 5)
    weekly = {base + timedelta(days=7 * i): 200.0 for i in range(4)}
    data = periods.Loaded(weekly=weekly, default_era="r", stale_after=base + timedelta(days=21))
    rows = _rows(periods.SPECS["weekly_e1rm"], data, base + timedelta(days=14), 4)
    assert [r["state"] for r in rows] == ["ok", "ok", "stale_rollup", "stale_rollup"]


def test_drift_needs_six_scored_weeks_each_and_flags_source_change() -> None:
    end = periods.last_complete_monday(TODAY)
    errors = {end - timedelta(days=7 * w): 1.0 for w in range(16)}
    eras = {d: "whoop" for d in errors}
    out = periods.drift_watch(errors, eras, TODAY)
    assert out["change"] == 0.0 and not out["source_changed"]
    sparse = {k: v for k, v in errors.items() if k >= end - timedelta(days=7 * 12)}
    assert periods.drift_watch(sparse, eras, TODAY)["change"] is None
    eras[end] = "apple"
    assert periods.drift_watch(errors, eras, TODAY)["source_changed"]


def _ins_recovery(conn, rid: str, d: date, src: str, hrv: float) -> None:
    conn.execute(
        "INSERT INTO recovery (id, source, date, hrv, content_hash) VALUES (?, ?, ?, ?, ?)",
        [rid, src, d, hrv, rid],
    )


def test_build_duplicate_imports_count_once(conn) -> None:
    start = date(2026, 8, 10)
    for w in range(8):
        for i in range(5):
            d = start + timedelta(days=7 * w + i)
            _ins_recovery(conn, f"w{w}{i}", d, "whoop", 60.0)
            _ins_recovery(conn, f"x{w}{i}", d, "whoop", 60.0)  # duplicate import
    out = periods.build(conn, "hrv_ms", start, date(2026, 10, 5), 8, TODAY)
    a = out["data"]["a"]
    assert a["raw"]["observations"] == 40 and a["value"] == 60.0
    assert out["data"]["b"]["value"] is None
    assert out["status"] == "descriptive"
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}


def test_build_unknown_metric_and_missing_exercise(conn) -> None:
    with pytest.raises(ValueError):
        periods.build(conn, "nope", None, None, 8, TODAY)
    with pytest.raises(ValueError):
        periods.build(conn, "weekly_e1rm", None, None, 8, TODAY)


def test_build_e1rm_stale_rollup_reports_last_usable_date(conn) -> None:
    # Rollup stops at 2026-10-26 while a Hevy lift exists on 2026-11-20.
    for i in range(8):
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg) VALUES (?, ?, ?)",
            ["Bench Press", date(2026, 8, 10) + timedelta(days=7 * i), 100.0],
        )
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES ('h', 'hevy', '2026-11-20 12:00:00+00', 'strength', 'h')"
    )
    conn.execute(
        "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, is_warmup, "
        "content_hash) VALUES ('hs', 'h', 'Bench Press', 1, 5, 100, FALSE, 'hs')"
    )
    out = periods.build(
        conn, "weekly_e1rm", date(2026, 8, 10), date(2026, 10, 5), 8, TODAY, "bench press"
    )
    assert out["data"]["stale_rollup"]["last_usable_date"] == "2026-10-04"
    assert out["data"]["a"]["raw"]["qualified_weeks"] == 8
    assert out["data"]["b"]["raw"]["qualified_weeks"] == 0
    assert out["data"]["a"]["value"] == pytest.approx(220.46, abs=0.01)


def test_route_maps_value_errors_to_422(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn)
    with pytest.raises(HTTPException) as exc:
        router.research_periods(
            metric="not_a_metric", a=None, b=None, weeks=8, exercise=None, direction="higher"
        )
    assert exc.value.status_code == 422
