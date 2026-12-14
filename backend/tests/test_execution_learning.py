"""P5: execution features, shared ask budget and the weekly review (synthetic data)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from shc import ask_budget as ab
from shc import weekly_review as wr
from shc.training import execution_features as ef
from shc.training.execution import record_revision, set_delivery

NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
D = date(2026, 12, 8)
A, B, C = "Incline Bench Press (Dumbbell)", "Lat Pulldown (Cable)", "Hack Squat (Machine)"


def _plan(*lifts: tuple[str, int]) -> dict:
    return {"blocks": [{"exercises": [{"name": n, "sets": s} for n, s in lifts]}]}


def _revision(conn, day: date, plan: dict, *, delivered: bool = True) -> int:
    rev = record_revision(conn, day, plan, source="test")["revision"]
    conn.execute(
        "UPDATE plan_revisions SET accepted_at = ? WHERE plan_date = ? AND revision = ?",
        [datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=1), day, rev],
    )
    set_delivery(conn, day, rev, "delivered" if delivered else "delivery_failed")
    return rev


def _session(conn, day: date, lifts: list[tuple[str, int]]) -> str:
    wid = f"w-{day}"
    start = datetime.combine(day, datetime.min.time(), tzinfo=UTC) + timedelta(hours=17)
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, ended_at, kind, content_hash) "
        "VALUES (?, 'hevy', ?, ?, 'strength', ?)",
        [wid, start, start + timedelta(minutes=50), wid],
    )
    for i, (name, n) in enumerate(lifts):
        for k in range(n):
            sid = f"{wid}-{i}-{k}"
            conn.execute(
                "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, "
                "rpe, is_warmup, exercise_index, content_hash) VALUES (?, ?, ?, ?, 10, 50, 8, FALSE, ?, ?)",
                [sid, wid, name, k, i, sid],
            )
    return wid


def _states(conn, day: date = D) -> dict[str, str]:
    return dict(
        conn.execute(
            "SELECT movement, state FROM execution_features WHERE plan_date = ?", [day]
        ).fetchall()
    )


def test_reimport_is_idempotent_and_states_are_explicit(conn) -> None:
    _revision(conn, D, _plan((A, 3), (B, 3), (C, 3)))
    _session(conn, D, [(A, 3), (B, 2)])
    r1 = ef.process(conn, D, D + timedelta(days=1))
    snap = conn.execute(
        "SELECT * EXCLUDE (updated_at) FROM execution_features ORDER BY movement"
    ).fetchall()
    r2 = ef.process(conn, D, D + timedelta(days=1))
    assert r1["rows"] == r2["rows"] == 3
    assert conn.execute("SELECT count(*) FROM execution_features").fetchone()[0] == 3
    assert (
        conn.execute(
            "SELECT * EXCLUDE (updated_at) FROM execution_features ORDER BY movement"
        ).fetchall()
        == snap
    )
    s = _states(conn)
    assert s[A.lower()] == "completed" and s[B.lower()] == "attempted" and s[C.lower()] == "omitted"
    mins = conn.execute(
        "SELECT DISTINCT session_minutes FROM execution_features WHERE workout_id IS NOT NULL"
    ).fetchall()
    assert mins == [(50.0,)]


def test_undelivered_plan_is_not_a_decline(conn) -> None:
    _revision(conn, D, _plan((A, 3), (B, 3)), delivered=False)
    ef.process(conn, D, D + timedelta(days=1))
    assert set(_states(conn).values()) == {"not_delivered"}
    assert not (set(_states(conn).values()) & ef.LEARNABLE)
    assert ef.history(conn, A, D)["n"] == 0


def test_delivered_with_no_session_is_unknown_not_skipped(conn) -> None:
    _revision(conn, D, _plan((A, 3)))
    ef.process(conn, D, D + timedelta(days=1))
    assert set(_states(conn).values()) == {"no_session"}


def test_skip_needs_an_explicit_mark_and_survives_reimport(conn) -> None:
    rev = _revision(conn, D, _plan((A, 3), (C, 3)))
    _session(conn, D, [(A, 3)])
    ef.process(conn, D, D + timedelta(days=1))
    assert _states(conn)[C.lower()] == "omitted"
    assert ef.mark_skipped(conn, D, rev, C) is True
    ef.process(conn, D, D + timedelta(days=1))
    assert _states(conn)[C.lower()] == "deliberately_skipped"


def test_history_is_descriptive_below_three_and_shows_n(conn) -> None:
    for i in range(2):
        d = D - timedelta(days=7 * i)
        _revision(conn, d, _plan((A, 3)))
        _session(conn, d, [(A, 3)])
    ef.process(conn, D - timedelta(days=7), D + timedelta(days=1))
    h = ef.history(conn, A, D)
    assert h["n"] == 2 and h["descriptive_only"] is True
    assert "score" not in json.dumps(h).lower().replace("scored", "")


def test_two_of_last_three_changed_goes_to_p4(conn) -> None:
    for i, did in enumerate([True, False, False]):
        d = D - timedelta(days=7 * i)
        _revision(conn, d, _plan((A, 3), (B, 3)))
        _session(conn, d, [(B, 3)] + ([(A, 3)] if did else []))
    ef.process(conn, D - timedelta(days=14), D + timedelta(days=1))
    cands = ef.p4_candidates(conn, D)
    assert [c["movement"] for c in cands] == [A.lower()] and cands[0]["changed"] == 2


def _alias_of(conn, canonical: str) -> str:
    return conn.execute(
        "SELECT logged_name FROM exercise_alias WHERE canonical_name = ?", [canonical]
    ).fetchone()[0]


def test_lift_logged_under_its_alias_is_done_as_written(conn) -> None:
    from shc import coach_questions as cq

    logged = _alias_of(conn, A)
    for i, name in enumerate([A, logged, logged]):
        d = D - timedelta(days=7 * i)
        _revision(conn, d, _plan((A, 3), (B, 3)))
        _session(conn, d, [(name, 3), (B, 3)])
    ef.process(conn, D - timedelta(days=14), D + timedelta(days=1))
    for i in range(3):
        assert _states(conn, D - timedelta(days=7 * i)) == {
            A.lower(): "completed",
            B.lower(): "completed",
        }
    assert ef.history(conn, logged, D)["counts"] == {"completed": 3}
    assert ef.p4_candidates(conn, D) == []
    assert cq.queue_p4_questions(conn, D)["created"] == 0


def test_rebuild_drops_pre_fix_alias_rows_and_keeps_skip_marks(conn) -> None:
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "rebuild_ef", Path(__file__).parents[1] / "scripts" / "rebuild_execution_features.py"
    )
    assert spec and spec.loader
    rb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rb)

    logged = _alias_of(conn, A)
    _revision(conn, D, _plan((A, 3), (B, 3)))
    _session(conn, D, [(logged, 3), (B, 3)])
    ef.process(conn, D, D + timedelta(days=1))
    rev = conn.execute("SELECT max(revision) FROM execution_features").fetchone()[0]
    for mv, st in ((logged.lower(), "unplanned"), ("old lift", "deliberately_skipped")):
        conn.execute(
            "INSERT INTO execution_features (plan_date, revision, movement, processing_version, "
            "state) VALUES (?, ?, ?, ?, ?)",
            [D, rev, mv, ef.PROCESSING_VERSION, st],
        )
    end = D + timedelta(days=1)
    assert rb.rebuild(conn, D, end, apply=False)["stale"] == 1
    assert logged.lower() in _states(conn, D)
    assert rb.rebuild(conn, D, end, apply=True)["stale"] == 1
    states = _states(conn, D)
    assert logged.lower() not in states and states["old lift"] == "deliberately_skipped"
    assert states[A.lower()] == "completed"


def test_a_different_lift_is_still_a_change(conn) -> None:
    other = "Incline Bench Press (Barbell)"
    for i, name in enumerate([A, other, other]):
        d = D - timedelta(days=7 * i)
        _revision(conn, d, _plan((A, 3), (B, 3)))
        _session(conn, d, [(name, 3), (B, 3)])
    ef.process(conn, D - timedelta(days=14), D + timedelta(days=1))
    assert _states(conn, D - timedelta(days=7))[A.lower()] == "substituted"
    cands = ef.p4_candidates(conn, D)
    assert [c["movement"] for c in cands] == [A.lower()] and cands[0]["changed"] == 2


def test_budget_one_a_day_cooldown_optout_and_mandatory(conn) -> None:
    a1 = ab.record_ask(conn, NOW, "coach", "q1")
    with pytest.raises(ab.Refused, match="one optional question"):
        ab.record_ask(conn, NOW + timedelta(hours=1), "measurement", "q2")
    ab.record_ask(conn, NOW + timedelta(hours=1), "measurement", "safety", mandatory=True)
    nxt = NOW + timedelta(days=1)
    assert not ab.can_ask(conn, nxt, "coach", "q1")["allowed"]  # unanswered: 7-day cooldown
    assert ab.can_ask(conn, NOW + timedelta(days=8), "coach", "q1")["allowed"]
    ab.record_outcome(conn, a1, "dismissed", nxt, do_not_ask_again=True)
    assert "not to be asked" in ab.can_ask(conn, NOW + timedelta(days=9), "coach", "q1")["reason"]
    assert not ab.can_ask(conn, nxt, "coach", "q3", during_set=True)["allowed"]
    assert not ab.can_ask(conn, nxt, "coach", "q3", trial_logging_due=True)["allowed"]


def test_pilot_needs_all_statements_one_active_and_keeps_feasibility_apart(conn) -> None:
    with pytest.raises(ab.Refused):
        ab.propose_pilot(conn, what_changes="", effort="5 s", endpoint="x", starts_on=D)
    p = ab.propose_pilot(
        conn,
        what_changes="Ask effort after set 3",
        effort="5 s",
        endpoint="n answered",
        starts_on=D,
    )
    assert p["stops_on"] == (D + timedelta(days=14)).isoformat() and p["notify_opt_in"] is False
    ab.accept_pilot(conn, p["id"])
    p2 = ab.propose_pilot(conn, what_changes="x", effort="y", endpoint="z", starts_on=D)
    with pytest.raises(ab.Refused, match="already active"):
        ab.accept_pilot(conn, p2["id"])
    ab.record_pilot_day(conn, p["id"], valid=True)
    ab.record_pilot_day(conn, p["id"], valid=False)
    f = ab.pilot(conn, p["id"])["feasibility"]
    assert f["completion"] == 0.5 and f["scientific_finding"] is None
    assert ab.expire_pilots(conn, D + timedelta(days=30)) == 1


def test_weekly_review_three_sentences_and_continue_unchanged(conn) -> None:
    out = wr.build(conn, date(2026, 12, 12), NOW)
    d = out["data"]
    assert set(d["sentences"]) == {"performance", "body_composition", "conditioning"}
    assert d["adjustment"]["text"] == "Continue unchanged" and d["prompt"] is None
    assert out["status"] == "insufficient" and out["counts"]["eligible"] == 0
    assert "composite" not in json.dumps(d).replace("no composite score", "")


def test_weekly_review_counts_undelivered_separately_and_writes_nothing(conn) -> None:
    _revision(conn, D, _plan((A, 3)), delivered=False)
    ef.process(conn, D, D + timedelta(days=1))
    before = conn.execute("SELECT count(*) FROM ask_log").fetchone()[0]
    out = wr.build(conn, date(2026, 12, 12), NOW)
    assert out["counts"]["excluded_by_reason"] == {"not_delivered": 1}
    assert "never reached Hevy" in out["data"]["sentences"]["performance"]
    assert conn.execute("SELECT count(*) FROM ask_log").fetchone()[0] == before
