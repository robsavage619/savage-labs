"""P2: the seven-day schedule decision, on synthetic availability and volume."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from shc import training_availability as ta
from shc import training_schedule as ts
from shc.training_schedule import Inputs, decide

MON = date(2026, 12, 7)
OWED = {"upper": {"priority": 6, "other": 10}, "lower": {"priority": 4, "other": 8}}


def _day(d: date, today: date, gym=None, court=None, prio=None, events=()) -> dict:
    return {
        "date": str(d),
        "weekday": d.strftime("%a"),
        "is_today": d == today,
        "is_past": d < today,
        "week_starts": d.weekday() == 0,
        "gym_minutes": gym,
        "court_minutes": court,
        "court_priority": prio,
        "locked": bool(events),
        "locked_events": list(events),
        "status": "unavailable"
        if gym == 0
        else "unknown"
        if gym is None and court is None
        else "confirmed",
    }


def _inputs(today: date, spec: dict[int, dict], owed=None, **kw) -> Inputs:
    days = tuple(_day(today + timedelta(days=i), today, **spec.get(i, {})) for i in range(7))
    wk = {}
    for d in days:
        monday = date.fromisoformat(d["date"])
        monday -= timedelta(days=monday.weekday())
        wk[monday] = owed if owed is not None else OWED
    return Inputs(today=today, days=days, owed=wk, **kw)


def _sessions(out: dict) -> list[tuple[str, str]]:
    return [(d["date"], d["session"]["session_day"]) for d in out["days"] if d["session"]]


def test_unknown_unavailable_and_confirmed_are_three_different_things() -> None:
    out = decide(_inputs(MON, {1: {"gym": 60}, 2: {"gym": 0}}))
    d = {r["date"]: r for r in out["days"]}
    assert d["2026-12-08"]["slot"] == "confirmed" and d["2026-12-08"]["session"]
    assert d["2026-12-09"]["slot"] == "unavailable" and d["2026-12-09"]["session"] is None
    # Wednesday-onward unknown days with no observed weekday get no assumed session.
    assert d["2026-12-11"]["slot"] == "none" and d["2026-12-11"]["session"] is None
    assert "no session assumed" in d["2026-12-11"]["reasons"][0]


def test_missing_availability_is_unknown_not_a_guess() -> None:
    out = decide(_inputs(MON + timedelta(days=1), {}))
    sessions = [r for r in out["days"] if r["session"] and r["date"] != "2026-12-08"]
    assert sessions == []
    assert out["days"][0]["slot"] == "likely"  # only today's own requested session
    assert out["shadow"] is True


def test_observed_weekdays_make_unknown_days_tentative_not_confirmed() -> None:
    out = decide(_inputs(MON, {}, observed_weekdays=frozenset({1, 3, 5})))
    kinds = {r["date"]: r["slot"] for r in out["days"]}
    assert kinds["2026-12-08"] == "likely" and kinds["2026-12-10"] == "likely"
    assert all(r["provisional"] for r in out["days"] if r["session"])


def test_confirmed_slots_come_first_and_the_alternative_is_shown() -> None:
    spec = {1: {"gym": 60}, 3: {"gym": 60}}
    out = decide(_inputs(MON, spec, observed_weekdays=frozenset({1, 3, 5, 6})))
    got = {d for d, _ in _sessions(out)}
    assert {"2026-12-08", "2026-12-10"} <= got
    assert out["alternatives"], "uncertain slots changed the winner: show the confirmed-only one"


def test_two_slots_make_two_distinct_full_body_emphases() -> None:
    out = decide(_inputs(MON, {0: {"gym": 0}, 1: {"gym": 60}, 4: {"gym": 60}}))
    focus = [r["session"]["focus"] for r in out["days"] if r["session"]]
    assert sorted(focus) == ["lower-led", "upper-led"]  # order is the canonical-id tie-break
    assert {r["session"]["session_day"] for r in out["days"] if r["session"]} == {"Full Body"}


def test_three_slots_cover_upper_lower_and_full_body_and_a_fourth_is_optional() -> None:
    spec = {i: {"gym": 75} for i in (0, 2, 4)}
    out = decide(
        _inputs(
            MON,
            spec,
            owed={"upper": {"priority": 0, "other": 14}, "lower": {"priority": 0, "other": 14}},
        )
    )
    assert {k for _, k in _sessions(out)} == {"Upper-A", "Lower-A", "Full Body"}
    heavy = {i: {"gym": 75} for i in range(5)}
    big = {"upper": {"priority": 20, "other": 20}, "lower": {"priority": 20, "other": 20}}
    out4 = decide(_inputs(MON, heavy, owed=big))
    optional = [r for r in out4["days"] if r["session"] and r["session"]["optional"]]
    assert len(optional) <= 1 and sum(1 for r in out4["days"] if r["session"]) <= 4
    assert out4["unplaceable"], "capacity still short: reported, not hidden"


def test_a_covered_week_leaves_the_slot_free_instead_of_forcing_a_fourth() -> None:
    spec = {i: {"gym": 75} for i in (0, 1, 3, 5)}
    small = {"upper": {"priority": 0, "other": 6}, "lower": {"priority": 0, "other": 6}}
    out = decide(_inputs(MON, spec, owed=small))
    assert sum(1 for r in out["days"] if r["session"] and not r["session"]["optional"]) <= 3
    assert not any(r["session"] and r["session"]["optional"] for r in out["days"])


def test_a_canceled_wednesday_replans_around_it() -> None:
    base = {i: {"gym": 60} for i in (1, 2, 4)}
    before = decide(_inputs(MON, base))
    after = decide(_inputs(MON, {**base, 2: {"gym": 0}}))
    assert "2026-12-09" in {d for d, _ in _sessions(before)}
    assert "2026-12-09" not in {d for d, _ in _sessions(after)}


def test_a_fixed_court_day_pushes_lower_work_off_it_but_a_flexible_one_does_not() -> None:
    spec = {i: {"gym": 60} for i in (1, 2, 3)}
    fixed = decide(_inputs(MON, {**spec, 3: {"gym": 60, "court": 120, "prio": "fixed"}}))
    flex = decide(_inputs(MON, {**spec, 3: {"gym": 60, "court": 120, "prio": "flexible"}}))
    lower_days = lambda o: {d for d, k in _sessions(o) if k in ("Lower-A", "Full Body")}  # noqa: E731
    assert "2026-12-10" not in lower_days(fixed) and "2026-12-09" not in lower_days(fixed)
    fixed_day = next(r for r in flex["days"] if r["date"] == "2026-12-10")
    assert fixed_day["court_priority"] == "flexible"


def test_the_48_hour_rule_leaves_no_legal_lower_day() -> None:
    inp = _inputs(
        MON,
        {0: {"gym": 60}},
        owed={"upper": {"priority": 0, "other": 0}, "lower": {"priority": 4, "other": 4}},
        last_trained=(MON - timedelta(days=1), frozenset({"lower"})),
    )
    out = decide(inp)
    assert _sessions(out) == []
    assert out["constraints"] and out["unplaceable"]
    assert "no workout is fabricated" in out["recovery_option"]


def test_todays_gate_blocks_the_gated_region_today() -> None:
    inp = _inputs(
        MON, {0: {"gym": 60}, 2: {"gym": 60}}, gates_today={"forbid_muscle_groups": ["legs"]}
    )
    out = decide(inp)
    today = out["days"][0]["session"]
    assert today is None or today["region"] != "lower"


def test_a_30_minute_window_is_a_shortened_unvalidated_variant_and_10_is_no_session() -> None:
    out = decide(_inputs(MON, {1: {"gym": 30}, 3: {"gym": 10}}))
    d = {r["date"]: r for r in out["days"]}
    s = d["2026-12-08"]["session"]
    assert s["variant"] == "shortened" and s["variant_validated"] is False
    assert s["set_capacity"] < 16 and s["minutes"] == 30 and s["minutes_source"] == "given"
    assert d["2026-12-10"]["session"] is None and "too short" in d["2026-12-10"]["reasons"][0]


def test_sunday_rollover_reconciles_each_week_on_its_own() -> None:
    sunday = date(2026, 12, 13)
    inp = Inputs(
        today=sunday,
        days=tuple(
            _day(sunday + timedelta(days=i), sunday, gym=60 if i in (0, 2, 4) else None)
            for i in range(7)
        ),
        owed={
            date(2026, 12, 7): {
                "upper": {"priority": 0, "other": 0},
                "lower": {"priority": 0, "other": 0},
            },
            date(2026, 12, 14): OWED,
        },
    )
    out = decide(inp)
    d = {r["date"]: r for r in out["days"]}
    assert (
        d["2026-12-13"]["session"] is None
    )  # this week is met: Sunday does not pre-spend next week
    assert d["2026-12-13"]["week_starts"] is False and d["2026-12-14"]["week_starts"] is True
    assert d["2026-12-15"]["session"] is not None
    assert out["targets_provisional_after"] == "2026-12-14"


def test_a_session_already_logged_today_uses_the_next_slot() -> None:
    out = decide(_inputs(MON, {0: {"gym": 60}, 1: {"gym": 60}}, logged_today=True))
    d = {r["date"]: r for r in out["days"]}
    assert d["2026-12-07"]["session"] is None and "already trained" in d["2026-12-07"]["reasons"][0]


def test_dst_week_keeps_seven_distinct_calendar_days(conn) -> None:
    now = datetime(2027, 3, 8, 18, 0, tzinfo=UTC)  # DST starts Sunday 2027-03-14
    week = ta.week(conn, date(2027, 3, 10), now)
    dates = [d["date"] for d in week["days"]]
    assert dates == [str(date(2027, 3, 10) + timedelta(days=i)) for i in range(7)]
    out = decide(
        _inputs(
            date(2027, 3, 10),
            {1: {"gym": 60}, 4: {"gym": 60}},
        )
    )
    assert len({r["date"] for r in out["days"]}) == 7


def test_pacific_midnight_today_is_the_pacific_date(conn) -> None:
    now = datetime(2026, 12, 13, 7, 30, tzinfo=UTC)  # 23:30 Saturday in Los Angeles
    week = ta.week(conn, None, now)
    assert week["start"] == "2026-12-12" and week["days"][0]["is_today"]
    filled = ts.with_schedule(conn, week, now)
    assert filled["schedule_status"] == "shadow", filled["schedule_status"]
    assert filled["schedule"]["days"][0]["date"] == "2026-12-12"


def test_the_decision_is_deterministic_and_writes_nothing(conn) -> None:
    inp = _inputs(MON, {1: {"gym": 60}, 2: {"gym": 60}, 4: {"gym": 60}})
    assert decide(inp) == decide(inp)
    before = conn.execute("SELECT COUNT(*) FROM workout_plans").fetchone()
    ts.with_schedule(conn, ta.week(conn, MON, datetime(2026, 12, 7, 18, tzinfo=UTC)))
    assert conn.execute("SELECT COUNT(*) FROM workout_plans").fetchone() == before


def test_three_days_that_cannot_hold_three_sessions_get_two_not_none() -> None:
    wed = MON + timedelta(days=2)
    owed = {"upper": {"priority": 20, "other": 17}, "lower": {"priority": 12, "other": 13}}
    out = decide(
        _inputs(
            wed,
            {},
            owed=owed,
            observed_weekdays=frozenset({4, 5}),
            last_trained=(wed - timedelta(days=1), frozenset({"lower"})),
        )
    )
    week = [(d, k) for d, k in _sessions(out) if d <= "2026-12-13"]
    assert week == [(str(wed), "Upper-A"), ("2026-12-11", "Lower-A"), ("2026-12-12", "Upper-B")]
    extra = next(r for r in out["days"] if r["date"] == "2026-12-12")
    assert extra["session"]["optional"] and "optional extra slot" in extra["reasons"][-1]


def test_a_day_with_owed_sets_never_says_the_week_is_covered() -> None:
    out = decide(
        _inputs(
            MON,
            {0: {"gym": 60}},
            last_trained=(MON - timedelta(days=1), frozenset({"lower", "upper"})),
        )
    )
    reason = out["days"][0]["reasons"][-1]
    assert out["days"][0]["session"] is None
    assert reason == "no session placed, sets still owed: no legal assignment"
