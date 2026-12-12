from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta

import numpy as np

from shc import shadow

START = date(2026, 1, 5)  # a Monday
TARGET = "completion_verified_pct"


def _inputs(n: int = 200, court_effect: float = 0.0, seed: int = 1) -> dict[str, dict[date, float]]:
    rng = random.Random(seed)
    days = [START + timedelta(days=i) for i in range(n)]
    court = {d: float(rng.choice([0, 0, 45, 90])) for d in days}
    y = {}
    for d in days:
        played = court.get(d - timedelta(days=1), 0.0) > 0
        y[d] = 70 + court_effect * played + rng.gauss(0, 2)
    return {
        TARGET: y,
        "lnhrv_dev_pct": {d: rng.gauss(0, 5) for d in days},
        "court": court,
        "hrv": {d: 60 + rng.gauss(0, 5) for d in days},
        "rhr": {d: 50 + rng.gauss(0, 2) for d in days},
        "sleep": {d: 7 + rng.gauss(0, 0.5) for d in days},
    }


def _at(d: date, hour: int = 4, minute: int = 0) -> datetime:
    return datetime(d.year, d.month, d.day, hour, minute, tzinfo=shadow.PT)


def test_future_values_cannot_change_an_earlier_forecast() -> None:
    inp = _inputs()
    day = START + timedelta(days=150)
    a = shadow.predict_day(day, TARGET, inp)
    b = shadow.predict_day(day, TARGET, inp)
    assert a == b
    tampered = {k: {d: (v + 1000 if d >= day else v) for d, v in s.items()} for k, s in inp.items()}
    c = shadow.predict_day(day, TARGET, tampered)
    assert {k: v["prediction"] for k, v in a.items()} == {k: v["prediction"] for k, v in c.items()}
    assert all(v["prediction"] is not None for v in a.values())


def _mae(inp: dict, arm: str) -> float:
    errs = []
    for i in range(120, 190):
        d = START + timedelta(days=i)
        errs.append(abs(shadow.predict_day(d, TARGET, inp)[arm]["prediction"] - inp[TARGET][d]))
    return float(np.mean(errs))


def test_court_signal_improves_court_arm_and_noise_does_not() -> None:
    sig = _inputs(court_effect=-15.0)
    assert _mae(sig, "court") < 0.7 * _mae(sig, "compact")
    noise = _inputs(court_effect=0.0)
    assert _mae(noise, "court") > 0.9 * _mae(noise, "compact")


def test_too_little_training_skips_every_arm() -> None:
    inp = _inputs(n=40)
    out = shadow.predict_day(START + timedelta(days=29), TARGET, inp)
    assert {v["skip_reason"] for v in out.values()} == {"insufficient_training"}


def test_completion_is_clipped_to_0_100() -> None:
    inp = _inputs(court_effect=0.0)
    inp[TARGET] = {d: 99.9 if i % 2 else 100.0 for i, d in enumerate(sorted(inp[TARGET]))}
    out = shadow.predict_day(START + timedelta(days=150), TARGET, inp)
    assert all(0.0 <= v["prediction"] <= 100.0 for v in out.values())


def test_issue_is_idempotent_and_missed_window_is_never_backfilled(conn) -> None:
    inp = _inputs()
    day = START + timedelta(days=150)
    first = shadow.issue(conn, now=_at(day), inputs=inp)
    assert first["inserted"] == 10  # 2 targets x 5 arms
    assert shadow.issue(conn, now=_at(day, 4, 20), inputs=inp)["inserted"] == 0
    assert shadow.issue(conn, now=_at(day, 5, 30), inputs=inp)["inserted"] == 0
    late = day + timedelta(days=1)
    assert shadow.issue(conn, now=_at(late, 5, 0), inputs=inp)["missed"] == 1
    rows = conn.execute(
        "SELECT DISTINCT skip_reason, prediction IS NULL FROM shadow_predictions WHERE target_date = ?",
        [late],
    ).fetchall()
    assert rows == [("missed", True)]


def test_dst_days_issue_on_time_and_late_is_still_missed(conn) -> None:
    inp = _inputs(n=400)
    for d in (date(2026, 3, 8), date(2026, 11, 1)):
        r = shadow.issue(conn, now=_at(d, 4, 30), inputs=inp)
        assert r["missed"] == 0 and r["inserted"] == 10
        assert shadow.issue(conn, now=_at(d + timedelta(days=1), 5, 0), inputs=inp)["missed"] == 1


def test_a_lift_that_already_began_blocks_completion_but_not_hrv(conn) -> None:
    inp = _inputs()
    day = START + timedelta(days=150)
    start = _at(day, 3, 0).astimezone(UTC)
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) VALUES ('w','hevy',?,'strength','w')",
        [start],
    )
    shadow.issue(conn, now=_at(day), inputs=inp)
    got = dict(
        conn.execute(
            "SELECT target, any_value(skip_reason) FROM shadow_predictions GROUP BY target"
        ).fetchall()
    )
    assert got[TARGET] == "outcome_began" and got["lnhrv_dev_pct"] is None


def test_outcomes_append_corrections_and_late_arrivals(conn) -> None:
    inp = _inputs()
    day = START + timedelta(days=150)
    shadow.issue(conn, now=_at(day), inputs=inp)
    actual = inp[TARGET][day]
    gone = {
        **inp,
        **{k: {d: v for d, v in inp[k].items() if d != day} for k in shadow.TARGETS},
    }
    assert shadow.reconcile(conn, today=day + timedelta(days=3), inputs=gone) == 0
    assert shadow.reconcile(conn, today=day + timedelta(days=8), inputs=gone) == 2  # unavailable
    assert shadow.reconcile(conn, today=day + timedelta(days=9), inputs=inp) == 2  # late arrival
    fixed = {**inp, TARGET: {**inp[TARGET], day: actual + 5}}
    assert shadow.reconcile(conn, today=day + timedelta(days=10), inputs=fixed) == 1
    assert shadow.reconcile(conn, today=day + timedelta(days=10), inputs=fixed) == 0
    rows = conn.execute(
        "SELECT revision, status, reason FROM shadow_outcomes WHERE target = ? ORDER BY revision",
        [TARGET],
    ).fetchall()
    assert rows == [
        (1, "unavailable", "no_outcome_after_7_days"),
        (2, "observed", "late_arrival"),
        (3, "observed", "corrected"),
    ]


def _run(conn, inp: dict, days: range) -> date:
    for i in days:
        d = START + timedelta(days=i)
        shadow.issue(conn, now=_at(d), inputs=inp)
        shadow.reconcile(conn, today=d, now=_at(d, 23), inputs=inp)
    return START + timedelta(days=days[-1])


def test_score_pairs_identical_dates_and_review_waits_for_the_gate(conn) -> None:
    inp = _inputs(n=260, court_effect=-15.0)
    last = _run(conn, inp, range(100, 160))
    s = shadow.score(conn, TARGET, 90, today=last)
    d = s["data"]
    assert s["counts"]["eligible"] == 60 and d["review"]["verdict"] == "not_due"
    n = {a: v["paired"]["n"] for a, v in d["arms"].items()}
    assert set(n.values()) == {60}
    assert d["contrasts"]["court_vs_compact_skill"]["skill"] > 0
    assert d["arms"]["court"]["coverage"] == {"scored": 60, "issued": 60}
    later = _run(conn, inp, range(160, 205))
    r = shadow.score(conn, TARGET, 90, today=later)["data"]["review"]
    assert r["verdict"] in {"candidate_for_replication", "unresolved", "descriptive_only"}
    assert r["review_on"] == str(START + timedelta(days=190))


def test_selectively_missing_arm_is_excluded_from_paired_dates(conn) -> None:
    inp = _inputs()
    day = START + timedelta(days=150)
    shadow.issue(conn, now=_at(day), inputs=inp)
    conn.execute(
        "UPDATE shadow_predictions SET prediction = NULL, skip_reason = 'court_feed_outage' "
        "WHERE model_id = 'court'"
    )
    shadow.reconcile(conn, today=day, inputs=inp)
    s = shadow.score(conn, TARGET, 30, today=day)
    assert s["counts"]["eligible"] == 0 and s["status"] == "insufficient"
    assert s["counts"]["excluded_by_reason"] == {"court_feed_outage": 1}


def test_skill_is_null_for_a_zero_error_reference_and_bootstrap_is_seeded() -> None:
    assert shadow._skill([1.0, 2.0], [0.0, 0.0]) is None
    diffs = [(START + timedelta(days=i), float(i % 3 - 1)) for i in range(60)]
    assert shadow._bootstrap(diffs) == shadow._bootstrap(diffs)


def test_nightly_job_is_off_unless_enabled(monkeypatch) -> None:
    from shc.config import settings
    from shc.scheduler.jobs import register_jobs

    class Rec:
        def __init__(self) -> None:
            self.ids: list[str] = []

        def add_job(self, *_a, **kw) -> None:
            self.ids.append(kw["id"])

    monkeypatch.setattr(settings, "shadow_coach_enabled", False)
    off = Rec()
    register_jobs(off)  # type: ignore[arg-type]
    monkeypatch.setattr(settings, "shadow_coach_enabled", True)
    on = Rec()
    register_jobs(on)  # type: ignore[arg-type]
    assert "shadow_coach" not in off.ids and "shadow_coach" in on.ids
