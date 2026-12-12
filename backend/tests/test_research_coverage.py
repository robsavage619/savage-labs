from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

from shc import research, research_coverage

D = date(2026, 6, 10)


def _plan(conn, d: date, names: list[str], created: datetime | None = None) -> None:
    body = json.dumps({"blocks": [{"exercises": [{"name": n, "sets": 3} for n in names]}]})
    created = created or datetime(d.year, d.month, d.day, 1, tzinfo=UTC)
    conn.execute(
        "INSERT INTO workout_plans (date, plan_json, source, created_at) VALUES (?, ?, 'claude', ?)",
        [d, body, created],
    )


def _workout(conn, wid: str, d: date, ex: str, *, source="hevy", reps=10, hour=18) -> None:
    started = datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(hours=hour + 7)  # LA, UTC-7
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) VALUES (?, ?, ?, 'strength', ?)",
        [wid, source, started, wid],
    )
    conn.execute(
        "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, is_warmup, content_hash) "
        "VALUES (?, ?, ?, 1, ?, 20, FALSE, ?)",
        [f"{wid}s", wid, ex, reps, f"{wid}s"],
    )


def _adh(conn, d: date, wid: str | None, pct: float | None = 100) -> None:
    conn.execute(
        "INSERT INTO plan_adherence (date, plan_date, workout_id, completion_pct) VALUES (?, ?, ?, ?)",
        [d, d, wid, pct],
    )


def _case(conn, n: int, **kw) -> date:
    """Seed one fully valid day n days before D, then let kw break one rule."""
    d = D - timedelta(days=n)
    _plan(conn, d, ["Curl"], created=kw.get("created"))
    _workout(
        conn,
        f"w{n}",
        d,
        kw.get("ex", "curl"),
        source=kw.get("source", "hevy"),
        reps=kw.get("reps", 10),
    )
    _adh(conn, d, f"w{n}", kw.get("pct", 100))
    return d


def test_each_rule_excludes_exactly_one_day_and_first_failure_wins(conn) -> None:
    good = _case(conn, 0)
    _case(conn, 1, source="whoop")
    _case(conn, 2, reps=0)
    _case(conn, 3, pct=140)
    _case(conn, 4, created=datetime(2026, 6, 7, 3, tzinfo=UTC))  # after the 18:00 PT start
    _case(conn, 5, ex="Squat")
    d6 = _case(conn, 6)
    d7 = D - timedelta(days=7)
    _plan(conn, d7, ["Curl"])
    _adh(conn, d7, "w6")  # same workout, wrong day: wrong_day beats duplicate_link
    _plan(conn, D - timedelta(days=8), ["Curl"])
    _adh(conn, D - timedelta(days=8), None, None)  # no session
    _workout(conn, "w9", D - timedelta(days=9), "curl")
    _adh(conn, D - timedelta(days=9), "w9")  # session but no plan row
    _case(conn, 10, source="whoop", pct=140, ex="Squat")  # three failures, counted once

    a = research_coverage.audit_sessions(conn)
    ex = a["excluded_by_reason"]
    assert a["raw"] == 11 and set(a["eligible"]) == {good}
    assert ex["no_session"] == 1 and ex["orphan_plan"] == 1
    assert ex["non_hevy_copy"] == 2 and ex["empty_session"] == 1
    assert ex["completion_out_of_range"] == 1 and ex["plan_edited_after_start"] == 1
    assert ex["exercise_mismatch"] == 1 and ex["duplicate_link"] == 1 and ex["wrong_day"] == 1
    assert sum(ex.values()) + len(a["eligible"]) == a["raw"]
    assert d6 not in a["eligible"]


def test_timezone_boundary_uses_pacific_date(conn) -> None:
    _plan(conn, D, ["Curl"])
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES ('wz','hevy',?, 'strength','wz')",
        [datetime(2026, 6, 11, 2, tzinfo=UTC)],  # 19:00 PT on D
    )
    conn.execute(
        "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, is_warmup, content_hash) "
        "VALUES ('wzs','wz','curl',1,8,FALSE,'wzs')"
    )
    _adh(conn, D, "wz")
    assert D in research_coverage.audit_sessions(conn)["eligible"]


def test_alias_bridges_vocabularies_and_unreadable_plan_is_unverified(conn) -> None:
    conn.execute(
        "INSERT INTO exercise_alias (canonical_name, logged_name) VALUES ('Curl', 'Hammer Thing')"
    )
    d = _case(conn, 1, ex="Hammer Thing")
    d2 = D - timedelta(days=2)
    conn.execute(
        "INSERT INTO workout_plans (date, plan_json, source, created_at) "
        "VALUES (?, 'not json', 'claude', '2026-01-01')",
        [d2],
    )
    _workout(conn, "wu", d2, "curl")
    _adh(conn, d2, "wu")
    a = research_coverage.audit_sessions(conn)
    assert d in a["eligible"] and d2 not in a["eligible"]
    assert a["excluded_by_reason"]["exercise_unverified"] == 1


def test_series_is_registered_and_legacy_series_untouched(conn) -> None:
    d = _case(conn, 0, pct=140)
    assert research.series(conn, "completion_verified_pct") == {}
    assert research.series(conn, "session_quality")[d] == 100.0
    assert research.known_feature(conn, "completion_verified_pct")


def test_coverage_envelope_counts_90_of_90_and_ignores_tomorrow(conn) -> None:
    rows = [(f"r{i}", D - timedelta(days=i)) for i in range(91)] + [("rt", D + timedelta(days=1))]
    for rid, d in rows:
        conn.execute(
            "INSERT INTO recovery (id, source, date, score, hrv, rhr, content_hash) "
            "VALUES (?, 'whoop', ?, 60, 80, 50, ?)",
            [rid, d, rid],
        )
    c = research_coverage.coverage(conn, 90, today=D)
    rec = next(s for s in c["sources"] if s["key"] == "recovery")
    assert rec["valid_dates"] == 90 and c["counts"]["missing"]["recovery"] == 0
    assert rec["last_date"] == str(D)
    assert c["status"] == "insufficient" and c["counts"]["raw"] == 0


def test_night_date_court_and_dictionary_in_coverage(conn) -> None:
    # Slept 23:00 PT on D-1, woke 06:00 PT on D; night_date stored as the start date.
    conn.execute(
        "INSERT INTO sleep (id, source, night_date, ts_in, ts_out, content_hash) "
        "VALUES ('s1','whoop',?,?,?,'s1')",
        [
            D - timedelta(days=1),
            datetime(2026, 6, 10, 6, tzinfo=UTC),
            datetime(2026, 6, 10, 13, tzinfo=UTC),
        ],
    )
    conn.execute(
        "INSERT INTO cardio_sessions (id, date, modality, content_hash) "
        "VALUES ('c1',?, 'Pickleball','c1')",
        [D],
    )
    d = research_coverage.coverage(conn, 30, today=D)["data"]
    assert d["sleep_night_date"]["night_date_differs_from_wake_date"] == 1
    assert d["court"]["recorded_dates"] == 1 and d["court"]["feed_coverage"] == "unknown"
    assert d["dictionary"]["terms"]["session_quality"].startswith("plan completion")


def test_e1rm_rollup_staleness_is_reported_with_first_excluded_week(conn) -> None:
    _workout(conn, "wf", date(2026, 6, 9), "curl")  # Tuesday of week 2026-06-08
    conn.execute(
        "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg) VALUES ('curl', ?, 30)",
        [date(2026, 5, 25)],
    )
    f = research_coverage.e1rm_freshness(conn)
    assert f["stale"] and f["weeks_behind"] == 2
    assert f["first_excluded_week"] == "2026-06-01"
    conn.execute("UPDATE exercise_weekly_e1rm SET week_start = ?", [date(2026, 6, 8)])
    assert not research_coverage.e1rm_freshness(conn)["stale"]
