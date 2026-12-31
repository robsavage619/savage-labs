"""Stress samples must land on the day they were measured."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from shc.ingest import whoop_private_metrics as wpm


def _payload(clocks: list[str]) -> dict:
    return {
        "extended24_hour_graph": [
            {"data_scrubber_details": {"primary_contextual_display": c}} for c in clocks
        ]
    }


def _stamps(clocks: list[str], day: date, now: datetime) -> list[datetime]:
    return [s for s, _, _ in wpm._stress_samples(_payload(clocks), day, now)]


def test_morning_rolling_window_is_never_in_the_future() -> None:
    day = date(2026, 3, 10)
    now = datetime(2026, 3, 10, 10, 50, tzinfo=wpm._LOCAL_TZ)
    # Mostly yesterday: the majority rule pushed this whole series a day ahead.
    clocks = ["11:00 AM", "3:00 PM", "9:00 PM", "12:30 AM", "10:49 AM"]
    stamps = _stamps(clocks, day, now)
    assert stamps[0].date() == day - timedelta(days=1)
    assert stamps[-1] == datetime(2026, 3, 10, 10, 49, tzinfo=wpm._LOCAL_TZ)


def test_completed_day_keeps_its_calendar_window() -> None:
    day = date(2026, 3, 9)
    now = datetime(2026, 3, 10, 10, 50, tzinfo=wpm._LOCAL_TZ)
    stamps = _stamps(["12:04 AM", "12:00 PM", "11:59 PM", "12:54 AM"], day, now)
    assert [s.date() for s in stamps] == [day, day, day, day + timedelta(days=1)]
