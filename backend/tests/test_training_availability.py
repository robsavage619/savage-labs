"""Training availability: unknown vs zero, partial updates, version conflicts, Pacific dates."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from shc import training_availability as ta

NOW = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)  # Saturday Dec 12, Pacific
D1, D2 = "2026-12-14", "2026-12-15"


def _put(conn, **item):
    item.setdefault("expected_version", 0)
    return ta.update(conn, [item], NOW)


def _day(out, iso):
    return next(d for d in out["days"] if d["date"] == iso)


def test_empty_week_is_all_unknown_not_zero(conn) -> None:
    out = ta.week(conn, date(2026, 12, 12), NOW)
    assert [d["date"] for d in out["days"]][0] == "2026-12-12" and len(out["days"]) == 7
    assert all(
        d["gym_minutes"] is None and d["status"] == "unknown" and d["version"] == 0
        for d in out["days"]
    )
    assert out["schedule"] is None and out["schedule_status"] == "not_computed"
    assert out["days"][0]["is_today"] and out["days"][2]["week_starts"] is True  # Monday Dec 14


def test_zero_means_unavailable_and_null_means_unknown(conn) -> None:
    _put(conn, date=D1, gym_minutes=0)
    _put(conn, date=D2, court_minutes=90, court_priority="fixed")
    out = ta.week(conn, date(2026, 12, 12), NOW)
    a, b = _day(out, D1), _day(out, D2)
    assert (a["gym_minutes"], a["gym_state"], a["status"]) == (0, "unavailable", "unavailable")
    assert (b["gym_minutes"], b["gym_state"], b["court_state"], b["status"]) == (
        None,
        "unknown",
        "set",
        "confirmed",
    )


def test_partial_update_touches_only_supplied_fields(conn) -> None:
    _put(conn, date=D1, gym_minutes=60, court_minutes=90, court_priority="flexible")
    out = ta.update(conn, [{"date": D1, "expected_version": 1, "gym_minutes": 45}], NOW)
    d = _day(out, D1)
    assert (d["gym_minutes"], d["court_minutes"], d["court_priority"], d["version"]) == (
        45,
        90,
        "flexible",
        2,
    )


def test_explicit_null_clears_back_to_unknown(conn) -> None:
    _put(conn, date=D1, gym_minutes=60)
    d = _day(ta.update(conn, [{"date": D1, "expected_version": 1, "gym_minutes": None}], NOW), D1)
    assert d["gym_minutes"] is None and d["status"] == "unknown" and d["version"] == 2


def test_stale_version_conflicts_and_changes_nothing(conn) -> None:
    _put(conn, date=D1, gym_minutes=60)
    ta.update(conn, [{"date": D1, "expected_version": 1, "gym_minutes": 30}], NOW)
    with pytest.raises(ta.Conflict) as e:
        ta.update(conn, [{"date": D1, "expected_version": 1, "gym_minutes": 90}], NOW)
    assert _day({"days": e.value.current}, D1)["gym_minutes"] == 30
    assert _day(ta.week(conn, date(2026, 12, 12), NOW), D1)["version"] == 2


def test_one_stale_day_rolls_back_the_whole_request(conn) -> None:
    _put(conn, date=D1, gym_minutes=60)
    with pytest.raises(ta.Conflict):
        ta.update(
            conn,
            [
                {"date": D2, "expected_version": 0, "gym_minutes": 45},
                {"date": D1, "expected_version": 0, "gym_minutes": 10},
            ],
            NOW,
        )
    assert _day(ta.week(conn, date(2026, 12, 12), NOW), D2)["gym_minutes"] is None


def test_creating_a_day_that_already_exists_with_version_zero_conflicts(conn) -> None:
    _put(conn, date=D1, gym_minutes=60)
    with pytest.raises(ta.Conflict):
        _put(conn, date=D1, gym_minutes=30)


@pytest.mark.parametrize(
    "item",
    [
        {"date": "2026-12-14x", "gym_minutes": 30},
        {"date": "2026-12-11", "gym_minutes": 30},
        {"date": "2027-03-01", "gym_minutes": 30},
        {"date": D1, "gym_minutes": -5},
        {"date": D1, "gym_minutes": 301},
        {"date": D1, "gym_minutes": 30.5},
        {"date": D1, "gym_minutes": True},
        {"date": D1, "court_minutes": 60, "court_priority": "urgent"},
        {"date": D1, "court_priority": "fixed"},
        {"date": D1, "court_minutes": 0, "court_priority": "fixed"},
        {"date": D1, "locked": "yes"},
        {"date": D1},
        {"date": D1, "gym_minutes": 30, "expected_version": -1},
    ],
)
def test_bad_input_is_rejected(conn, item) -> None:
    item.setdefault("expected_version", 0)
    with pytest.raises(ValueError):
        ta.update(conn, [item], NOW)


def test_duplicate_dates_and_empty_requests_are_rejected(conn) -> None:
    with pytest.raises(ValueError):
        ta.update(conn, [], NOW)
    two = [{"date": D1, "expected_version": 0, "gym_minutes": 30}] * 2
    with pytest.raises(ValueError, match="once"):
        ta.update(conn, two, NOW)


def test_default_start_is_the_pacific_date_not_utc(conn) -> None:
    late = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)  # still Dec 12, 7pm Pacific
    out = ta.week(conn, None, late)
    assert out["as_of"] == "2026-12-12" and out["start"] == "2026-12-12"
    assert out["days"][0]["is_today"]


def test_today_is_editable_and_yesterday_is_not(conn) -> None:
    late = datetime(2026, 12, 13, 3, 0, tzinfo=UTC)
    ta.update(conn, [{"date": "2026-12-12", "expected_version": 0, "gym_minutes": 20}], late)
    with pytest.raises(ValueError, match="before today"):
        ta.update(conn, [{"date": "2026-12-11", "expected_version": 0, "gym_minutes": 20}], late)


@pytest.mark.parametrize("start", [date(2026, 11, 1), date(2026, 3, 8)])
def test_dst_weeks_still_have_seven_distinct_consecutive_dates(conn, start) -> None:
    out = ta.week(conn, start, datetime(2026, 2, 1, tzinfo=UTC))
    ds = [date.fromisoformat(d["date"]) for d in out["days"]]
    assert len(set(ds)) == 7 and [(b - a).days for a, b in zip(ds, ds[1:], strict=False)] == [1] * 6


def test_dst_change_day_can_be_written_and_read(conn) -> None:
    now = datetime(2026, 10, 30, 18, 0, tzinfo=UTC)
    ta.update(conn, [{"date": "2026-11-01", "expected_version": 0, "gym_minutes": 40}], now)
    assert _day(ta.week(conn, date(2026, 10, 30), now), "2026-11-01")["gym_minutes"] == 40


def test_locked_events_are_shown(conn) -> None:
    conn.execute("INSERT INTO events (day, label) VALUES ('2026-12-16', 'Tournament')")
    d = _day(_put(conn, date="2026-12-16", locked=True), "2026-12-16")
    assert d["locked"] is True and d["locked_events"] == ["Tournament"]
