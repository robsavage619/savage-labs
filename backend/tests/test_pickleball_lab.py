from __future__ import annotations

from datetime import date, timedelta

import duckdb
import pytest

from shc import pickleball_lab as pl

TODAY = date(2026, 12, 14)


def _court(conn: duckdb.DuckDBPyConnection, d: date, minutes: int | None, n: int = 0) -> None:
    conn.execute(
        "INSERT INTO cardio_sessions (id, date, modality, duration_min, content_hash) "
        "VALUES (?, ?, 'Pickleball', ?, 'h')",
        [f"c{d}-{n}", d, minutes],
    )


def _hrv(conn: duckdb.DuckDBPyConnection, d: date, v: float) -> None:
    conn.execute(
        "INSERT INTO recovery (id, source, date, hrv, content_hash) VALUES (?, 'whoop', ?, ?, 'h')",
        [f"r{d}", d, v],
    )


def _match(conn: duckdb.DuckDBPyConnection, mid: int, d: date, g2: int | None) -> None:
    conn.execute(
        "INSERT INTO dupr_matches (match_id, event_date, won, game1_us, game1_them, "
        "game2_us, game2_them) VALUES (?, ?, true, 11, 5, ?, ?)",
        [mid, d, g2, None if g2 is None else 7],
    )


def test_same_day_sessions_sum_and_invalid_excluded(conn) -> None:
    d = TODAY - timedelta(days=5)
    _court(conn, d, 40, 0)
    _court(conn, d, 35, 1)
    _court(conn, d - timedelta(days=1), -3)
    _court(conn, d - timedelta(days=2), None)
    out = pl.build(conn, TODAY)
    w = out["data"]["workload"]
    assert (w["court_days"], w["sessions"], w["total_minutes"]) == (1, 2, 75.0)
    assert out["counts"]["excluded_by_reason"] == {
        "duration_not_positive": 1,
        "duration_missing": 1,
    }


def test_next_day_only_never_d_plus_2(conn) -> None:
    d = TODAY - timedelta(days=10)
    _court(conn, d, 60)
    _hrv(conn, d + timedelta(days=2), 99.0)
    g = pl.build(conn, TODAY)["data"]["workload"]["court_days_group"]
    assert g["hrv_ms"] == {"n": 0, "median": None, "missing": 1, "missing_rate": 1.0}
    _hrv(conn, d + timedelta(days=1), 55.0)
    g = pl.build(conn, TODAY)["data"]["workload"]["court_days_group"]
    assert g["hrv_ms"]["median"] == 55.0 and g["hrv_ms"]["missing"] == 0


def test_dose_curve_suppressed_below_bin_thresholds(conn) -> None:
    for i in range(1, 30):
        d = TODAY - timedelta(days=i + 1)
        _hrv(conn, d + timedelta(days=1), 50.0)
        if i % 3 == 0:
            _court(conn, d, 90)
    dose = pl.build(conn, TODAY)["data"]["workload"]["dose_curve"]
    assert dose["status"] == "suppressed" and "curve" not in dose
    assert dose["unmet"]["60+"]["have"]["days"] < pl.MIN_DAYS_PER_BIN


def test_dose_curve_shown_when_every_bin_qualifies(conn) -> None:
    for i in range(2, 200):
        d = TODAY - timedelta(days=i)
        _hrv(conn, d + timedelta(days=1), 50.0)
        if i % 3 == 0:
            _court(conn, d, 90)
        elif i % 3 == 1:
            _court(conn, d, 30)
    dose = pl.build(conn, TODAY)["data"]["workload"]["dose_curve"]
    assert dose["status"] == "descriptive" and set(dose["curve"]) == set(pl.BINS)


def test_nineteen_matches_three_events_three_independent_dates(conn) -> None:
    dates = [TODAY - timedelta(days=30), TODAY - timedelta(days=20), TODAY - timedelta(days=10)]
    mid = 9000
    for d, n in zip(dates, (7, 6, 6), strict=True):
        for k in range(n):
            mid -= 1
            _match(conn, mid, d, None if k % 2 else 11)
    comp = pl.build(conn, TODAY)["data"]["competition"]
    assert comp["unique_matches"] == 19
    assert comp["independent_event_dates"] == 3
    assert sum(e["game2_missing"] for e in comp["events"]) > 0
    assert all(e["with_game1"] == e["matches"] for e in comp["events"])
    assert all("name" not in k for e in comp["events"] for k in e)


def test_absent_context_blocks_badge_and_fatigue(conn) -> None:
    _match(conn, 1, TODAY - timedelta(days=3), 11)
    comp = pl.build(conn, TODAY)["data"]["competition"]
    assert comp["matchup_model"]["status"] == "blocked"
    assert comp["matchup_model"]["opponent_adjusted_badge"] is None
    assert comp["fatigue"]["status"] == "blocked"
    assert not any(f["available"] for f in comp["context_contract"]["fields"].values())


def test_video_blocked_and_forecast_degrades_without_ledger(conn) -> None:
    data = pl.build(conn, TODAY)["data"]
    assert data["video"]["status"] == "blocked"
    assert data["workload"]["forecast_comparison"]["status"] in {"insufficient", "blocked"}


def test_empty_window_insufficient_and_bounds(conn) -> None:
    out = pl.build(conn, TODAY)
    assert out["status"] == "insufficient"
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    with pytest.raises(ValueError):
        pl.build(conn, TODAY, days=3)


def test_no_database_writes(conn) -> None:
    _court(conn, TODAY - timedelta(days=4), 50)
    tables = [r[0] for r in conn.execute("SHOW TABLES").fetchall()]
    before = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    pl.build(conn, TODAY)
    after = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    assert before == after


def test_route_returns_envelope_and_rejects_bad_days(conn, monkeypatch) -> None:
    import pytest

    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.court_lab(days=365)
    assert {"as_of", "status", "data"} <= set(out)
    with pytest.raises(ValueError):
        pl.build(conn, days=3)
