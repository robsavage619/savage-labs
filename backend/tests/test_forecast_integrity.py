"""A forecast with no active belief is the baseline, and must say so."""

from __future__ import annotations

from datetime import date, timedelta

from shc import research
from shc.research import FORECAST_METRIC

DAY0 = date(2026, 11, 1)


def _bet(conn, i: int, predicted: float, actual: float) -> None:
    conn.execute(
        "INSERT INTO research_forecasts (target_date, metric, predicted, actual) VALUES (?, ?, ?, ?)",
        [DAY0 + timedelta(days=i), FORECAST_METRIC, predicted, actual],
    )


def test_all_zero_bets_are_flagged_baseline_only_and_not_a_finding(conn) -> None:
    for i in range(30):
        _bet(conn, i, 0.0, (-1) ** i * 5.0)
    view = research.forecast_view(conn)
    assert view["baseline_only"] is True
    assert view["live_call"] == "tie"
    assert abs(view["live_skill"]) < 1e-9


def test_a_bet_that_left_the_baseline_is_not_baseline_only(conn) -> None:
    for i in range(30):
        _bet(conn, i, 2.0 if i else 0.0, 5.0)
    assert research.forecast_view(conn)["baseline_only"] is False


def test_no_bets_is_not_baseline_only_and_has_no_call(conn) -> None:
    view = research.forecast_view(conn)
    assert view["baseline_only"] is False and view["live_call"] is None


def test_backtest_with_no_active_belief_withholds_skill_with_a_reason(conn) -> None:
    bt = research.backtest(conn, today=date(2026, 12, 20))
    assert bt["skill"] is None and "No active belief" in bt["reason"]
    assert bt["rmse_lab"] == bt["rmse_base"] or bt["rmse_lab"] is None
