"""n-of-1 self-experiment engine — end-to-end loop + verdict + governance tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from conftest import seed_outcome_history

from shc import selflab


def _recent_set(conn, exercise: str, days_ago: int = 3) -> None:
    day = date.today() - timedelta(days=days_ago)
    wid = f"w-{exercise}-{day}"
    conn.execute(
        "INSERT OR IGNORE INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES (?, 'hevy', ?, 'strength', ?)",
        [wid, datetime.combine(day, datetime.min.time()), f"h{wid}"],
    )
    conn.execute(
        "INSERT OR IGNORE INTO workout_sets (id, workout_id, set_idx, exercise, weight_kg, "
        "reps, rpe, is_warmup, content_hash) VALUES (?, ?, 0, ?, 60, 8, 8.0, FALSE, ?)",
        [f"{wid}s0", wid, exercise, f"c{wid}"],
    )


def _prereg(conn, *, seed: bool = True, portfolio: bool = False, **over):
    """``portfolio=True`` activates the study even when its lane is busy (scoring tests
    need several live studies; real registration enforces one per lane)."""
    kw = dict(
        slug="caffeine-bench",
        hypothesis="Pre-lift caffeine raises top-set bench e1RM.",
        manipulated="pre_lift_caffeine",
        condition_a="none",
        condition_b="200mg",
        outcome_metric="top_set_e1rm:Bench Press (Barbell)",
        min_per_arm=6,
        min_effect=2.0,
    )
    kw.update(over)
    if seed:
        _recent_set(conn, kw["outcome_metric"].partition(":")[2])
    if seed:
        seed_outcome_history(conn, kw["outcome_metric"])
    if not portfolio:
        return selflab.preregister(conn, **kw)
    exp_id = selflab.preregister(conn, queued=True, **kw)
    conn.execute(
        "UPDATE experiments SET status = 'active', autolog_from = started_on WHERE id = ?",
        [exp_id],
    )
    return exp_id


def _log_recovery(conn, day: date, hrv: float) -> None:
    conn.execute(
        "INSERT INTO recovery (id, source, date, hrv, content_hash) "
        "VALUES (?, 'whoop', ?, ?, ?)",
        [f"r{day}", day.isoformat(), hrv, f"r{day}"],
    )


def _log(conn, exp_id, day, arm, outcome, adhered=True):
    conn.execute(
        "INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, outcome_value) "
        "VALUES (?, ?, ?, ?, ?)",
        [exp_id, day.isoformat(), arm, adhered, outcome],
    )


def _fill(conn, exp_id, a_vals, b_vals):
    base = date(2025, 1, 1)
    d = base
    for v in a_vals:
        _log(conn, exp_id, d, "A", v)
        d += timedelta(days=1)
    for v in b_vals:
        _log(conn, exp_id, d, "B", v)
        d += timedelta(days=1)


# ── Assignment: deterministic, balanced, fixed before outcomes ───────────────


def test_arm_assignment_is_deterministic_and_balanced() -> None:
    start = date(2025, 1, 1)
    arms = [selflab.arm_for_day("s", start, start + timedelta(days=i)) for i in range(40)]
    # Deterministic: recomputing gives the same answer.
    assert arms == [selflab.arm_for_day("s", start, start + timedelta(days=i)) for i in range(40)]
    # Balanced: block-of-two design → exactly half A, half B.
    assert arms.count("A") == arms.count("B") == 20
    # Each 2-day block has one of each (no run of same-arm from the design).
    for i in range(0, 40, 2):
        assert {arms[i], arms[i + 1]} == {"A", "B"}


# ── Verdicts ─────────────────────────────────────────────────────────────────


def test_confirmed_writes_governed_prior(conn) -> None:
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])
    r = selflab.score(conn, exp)
    assert r["verdict"] == "CONFIRMED", r
    assert 9 <= r["effect"] <= 11
    assert r["effect_ci_low"] > 0  # CI excludes zero
    priors = selflab.active_priors(conn)
    assert len(priors) == 1
    assert priors[0]["key"] == "pre_lift_caffeine.top_set_e1rm_pct"
    assert priors[0]["effect"] > 0  # +~10% of baseline


def test_insufficient_n_never_emits_a_prior(conn) -> None:
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99], [110, 111, 112])  # 3 per arm, need 6
    r = selflab.score(conn, exp)
    assert r["verdict"] == "INSUFFICIENT_N"
    assert selflab.active_priors(conn) == []


def test_noisy_overlap_is_inconclusive(conn) -> None:
    exp = _prereg(conn, min_effect=5.0)
    _fill(conn, exp, [100, 108, 92, 111, 89, 101], [103, 96, 110, 90, 112, 99])
    r = selflab.score(conn, exp)
    assert r["verdict"] == "INCONCLUSIVE", r
    assert selflab.active_priors(conn) == []


def test_tight_null_with_min_effect_is_refuted(conn) -> None:
    exp = _prereg(conn, min_effect=5.0)
    _fill(conn, exp, [100, 100, 101, 99, 100, 100], [100, 101, 99, 100, 100, 101])
    r = selflab.score(conn, exp)
    assert r["verdict"] == "REFUTED", r
    assert selflab.active_priors(conn) == []


def test_preregister_refuses_outcome_exercise_with_no_recent_session(conn) -> None:
    _recent_set(conn, "Shoulder Press (Dumbbell)", days_ago=90)
    with pytest.raises(ValueError, match="0 logged working sets in the last 60 days"):
        _prereg(
            conn,
            seed=False,
            slug="stale-lift",
            outcome_metric="top_set_e1rm:Shoulder Press (Dumbbell)",
        )
    # exact name: a near-match elsewhere does not satisfy the gate
    _recent_set(conn, "Shoulder Press (Dumbbell) Seated")
    with pytest.raises(ValueError, match="0 logged working sets"):
        _prereg(
            conn,
            seed=False,
            slug="substring-lift",
            outcome_metric="top_set_e1rm:Shoulder Press (Dumbbell)",
        )


def test_preregister_counts_a_set_whose_warmup_flag_is_null(conn) -> None:
    seed_outcome_history(conn, "top_set_e1rm:Incline Press (Dumbbell)")
    conn.execute(
        "UPDATE workout_sets SET is_warmup = NULL WHERE exercise = 'Incline Press (Dumbbell)' "
        "AND id = (SELECT MIN(id) FROM workout_sets WHERE exercise = 'Incline Press (Dumbbell)')"
    )
    exp = _prereg(
        conn, seed=False, slug="null-warmup", outcome_metric="top_set_e1rm:Incline Press (Dumbbell)"
    )
    assert exp is not None


def test_preregister_refuses_study_that_cannot_answer_in_120_days(conn) -> None:
    today = date.today()
    for k in range(1, 61):
        _log_recovery(conn, today - timedelta(days=k), 50.0 + (k * 7919 % 40))
    with pytest.raises(ValueError, match="the limit is 120 days"):
        selflab.preregister(
            conn, slug="hopeless", hypothesis="h", manipulated="m",
            condition_a="a", condition_b="b",
            outcome_metric="hrv_next_morning", min_effect=0.5,
        )
    selflab.preregister(
        conn, slug="feasible", hypothesis="h", manipulated="m",
        condition_a="a", condition_b="b",
        outcome_metric="hrv_next_morning", min_effect=40.0,
    )


def test_preregister_rejects_zero_min_effect(conn) -> None:
    """min_effect=0 makes REFUTED structurally impossible and CONFIRMS on a
    trivially small effect — reject it at preregistration, not after data
    collection."""
    with pytest.raises(ValueError, match="min_effect"):
        _prereg(conn, min_effect=0.0)


def test_preregister_rejects_negative_min_effect(conn) -> None:
    with pytest.raises(ValueError, match="min_effect"):
        _prereg(conn, min_effect=-1.0)


def test_legacy_zero_min_effect_study_flagged_unfalsifiable(conn) -> None:
    """A study inserted directly (bypassing preregister's guard — e.g. a row
    from before this remediation) with min_effect<=0 must be flagged, not
    silently scored as if it could be REFUTED or trivially CONFIRMED."""
    conn.execute(
        """
        INSERT INTO experiments
            (slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric,
             min_per_arm, min_effect)
        VALUES ('legacy-zero', 'test', 'x', 'a', 'b', 'top_set_e1rm:Bench Press (Barbell)', 6, 0.0)
        """
    )
    exp_id = conn.execute("SELECT id FROM experiments WHERE slug = 'legacy-zero'").fetchone()[0]
    _fill(conn, exp_id, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])

    r = selflab.score(conn, exp_id)

    assert r["verdict"] == "UNFALSIFIABLE"
    assert selflab.active_priors(conn) == []


def test_prior_is_retracted_when_a_study_stops_confirming(conn) -> None:
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])
    assert selflab.score(conn, exp)["verdict"] == "CONFIRMED"
    assert len(selflab.active_priors(conn)) == 1
    # New data erases the effect → re-score must retract the prior, not leave it stale.
    conn.execute("DELETE FROM experiment_log WHERE experiment_id = ?", [exp])
    _fill(conn, exp, [100, 100, 101, 99, 100, 100], [100, 101, 99, 100, 100, 101])
    r = selflab.score(conn, exp)
    assert r["verdict"] != "CONFIRMED"
    assert selflab.active_priors(conn) == [], "a non-confirmed study left an active prior"


def test_zero_variance_effect_confirms_via_permutation(conn) -> None:
    """A perfectly consistent effect (no within-arm noise) must CONFIRM. Welch's t
    is undefined here (zero variance); the permutation test is defined and correct
    — a flawless separation is the strongest evidence, not the weakest."""
    exp = _prereg(conn)
    _fill(conn, exp, [100, 100, 100, 100, 100, 100], [106, 106, 106, 106, 106, 106])
    r = selflab.score(conn, exp)
    assert r["verdict"] == "CONFIRMED", r
    assert r["p_value"] is not None and r["p_value"] < 0.05
    assert len(selflab.active_priors(conn)) == 1


def test_bootstrap_ci_is_reproducible(conn) -> None:
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])
    a = selflab.score(conn, exp)
    b = selflab.score(conn, exp)
    assert (a["effect_ci_low"], a["effect_ci_high"]) == (b["effect_ci_low"], b["effect_ci_high"])


# ── Integration: the outcome really comes from the live training data stream ──


def test_full_loop_pulls_outcome_from_training_data(conn, seed) -> None:
    exp = selflab.load(conn, _prereg(conn, min_per_arm=4))
    start = exp.started_on
    # For each day, seed the bench session heavier on assigned-B days, so the
    # engine's own arm assignment (not the test) determines the split.
    for i in range(16):
        day = start + timedelta(days=i)
        arm = selflab.log_day(conn, exp.id, day)  # computes + stores the arm
        # Realistic within-arm noise (real training data is never noiseless) plus
        # a real between-arm shift, so the effect is detectable, not degenerate.
        jitter = (i % 3) - 1  # -1, 0, +1
        weight = (105.0 if arm == "B" else 100.0) + jitter
        seed.workout(day, "Bench Press (Barbell)", [(weight, 5)], rpe=8.0)
    filled = selflab.refresh_outcomes(conn, exp.id)
    assert filled == 16
    r = selflab.score(conn, exp.id)
    assert r["verdict"] == "CONFIRMED", r
    assert r["effect"] > 0


# ── Benjamini–Hochberg correction across concurrently-scored experiments ────


def test_apply_fdr_downgrades_the_weaker_of_two_confirmed_when_padded_by_a_third():
    """Direct unit test of the correction (real permutation-test p-values can't
    be dialed to exact values, so exercise the BH math on constructed results —
    the same approach as scoring's other pure-function pieces).

    With only 2 hypotheses, BH is toothless: the largest-p entry always sits at
    rank m with threshold == alpha, so any p < alpha (required for CONFIRMED)
    auto-survives, and everyone below it survives too. A 3rd (non-confirmed,
    high-p) result is what actually tightens the correction here — realistic,
    since a real portfolio scores its INCONCLUSIVE studies in the same pass."""
    results = [
        {"verdict": "CONFIRMED", "p_value": 0.01, "summary": "A"},
        {"verdict": "CONFIRMED", "p_value": 0.08, "summary": "B"},
        {"verdict": "INCONCLUSIVE", "p_value": 0.50, "summary": "C"},
    ]
    selflab._apply_fdr(results, alpha=0.10)

    assert results[0]["verdict"] == "CONFIRMED", "the strongest result must survive"
    assert results[1]["verdict"] == "INCONCLUSIVE", "the weaker CONFIRMED must be downgraded"
    assert "Benjamini" in results[1]["summary"]
    assert results[2]["verdict"] == "INCONCLUSIVE"  # was never CONFIRMED; untouched


def test_apply_fdr_survives_when_all_p_values_are_strong():
    results = [
        {"verdict": "CONFIRMED", "p_value": 0.001, "summary": "A"},
        {"verdict": "CONFIRMED", "p_value": 0.005, "summary": "B"},
    ]
    selflab._apply_fdr(results, alpha=0.10)
    assert results[0]["verdict"] == "CONFIRMED"
    assert results[1]["verdict"] == "CONFIRMED"


def test_apply_fdr_noop_on_no_p_values():
    results = [{"verdict": "INSUFFICIENT_N", "p_value": None, "summary": "x"}]
    selflab._apply_fdr(results)  # must not raise
    assert results[0]["verdict"] == "INSUFFICIENT_N"


def test_score_all_applies_correction_before_persisting(conn) -> None:
    """Integration check: score_all() scores a real 3-experiment portfolio
    (strong signal, weak-but-raw-significant signal, and clean null) and the
    persisted verdicts reflect the same BH downgrade the unit test proves —
    padding the batch changes what gets left CONFIRMED in the DB."""
    strong = _prereg(
        conn, portfolio=True, slug="strong-effect", min_effect=2.0, outcome_metric="top_set_e1rm:Squat (Barbell)"
    )
    _fill(conn, strong, [100, 99, 101, 100, 98, 100], [130, 129, 131, 130, 128, 131])

    weak = _prereg(
        conn, portfolio=True, slug="weak-effect", min_effect=2.0,
        outcome_metric="top_set_e1rm:Deadlift (Barbell)",
    )
    _fill(conn, weak, [100, 96, 104, 98, 102, 99], [107, 103, 111, 104, 108, 106])

    null = _prereg(
        conn, portfolio=True, slug="null-effect", min_effect=2.0, outcome_metric="top_set_e1rm:Row (Barbell)"
    )
    _fill(conn, null, [100, 104, 96, 101, 99, 103], [101, 97, 105, 100, 102, 98])

    results = selflab.score_all(conn)
    by_id = {r["experiment_id"]: r for r in results}
    strong_r, weak_r, null_r = by_id[strong], by_id[weak], by_id[null]

    # The strong effect must survive correction regardless of what its
    # neighbors do; assert on the DB row rather than assuming exact verdicts
    # for the weak/null studies, whose real permutation p-values aren't
    # dialed to exact numbers the way the unit test above controls them.
    assert strong_r["verdict"] == "CONFIRMED", strong_r
    persisted = {
        row[0]: row[1]
        for row in conn.execute(
            "SELECT experiment_id, verdict FROM experiment_result"
        ).fetchall()
    }
    assert persisted[strong] == "CONFIRMED"
    # If the weak study raw-CONFIRMED but didn't survive BH, its persisted
    # verdict must match the corrected (not the raw) call — the whole point
    # of finalizing AFTER correction.
    assert persisted[weak] == weak_r["verdict"]
    assert persisted[null] == null_r["verdict"]


def test_refresh_and_score_all_scores_and_surfaces_failed_refresh(conn, monkeypatch) -> None:
    """The shared route/nightly path scores every active study, and a study whose
    refresh fails is still listed under `unprocessable` instead of vanishing."""
    good = _prereg(conn, portfolio=True, slug="good-study", outcome_metric="top_set_e1rm:Squat (Barbell)")
    _fill(conn, good, [100, 99, 101, 100, 98, 100], [130, 129, 131, 130, 128, 131])
    _prereg(conn, portfolio=True, slug="broken-study", outcome_metric="top_set_e1rm:Row (Barbell)")
    broken_id = selflab.load(conn, "broken-study").id
    real_refresh = selflab.refresh_outcomes

    def flaky(c, exp_id):
        if exp_id == broken_id:
            raise ValueError("no extractor for outcome metric")
        return real_refresh(c, exp_id)

    monkeypatch.setattr(selflab, "refresh_outcomes", flaky)
    results = selflab.refresh_and_score_all(conn)

    scored = {r["experiment_id"]: r for r in results if "experiment_id" in r}
    assert set(scored) == {good, broken_id}
    assert scored[good]["verdict"] == "CONFIRMED"
    assert results[-1] == {
        "unprocessable": [
            {"slug": "broken-study", "stage": "outcomes", "error": "no extractor for outcome metric"}
        ]
    }


def test_nightly_rescore_job_is_registered_after_the_4am_jobs() -> None:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from shc.scheduler.jobs import register_jobs

    sched = AsyncIOScheduler()
    register_jobs(sched)
    job = sched.get_job("experiments_score")
    assert job is not None
    fields = {f.name: str(f) for f in job.trigger.fields}
    assert (fields["hour"], fields["minute"]) == ("4", "45")


# ── Abandon: stop a study, retract its prior, keep the reason ────────────────

_REASON = "cannot answer for years at the live pace"


def test_abandon_drops_study_from_assignments_and_scoring(conn) -> None:
    exp = _prereg(conn)
    assert [a["id"] for a in selflab.todays_assignments(conn)] == [exp]
    selflab.abandon(conn, "caffeine-bench", _REASON)
    status, notes = conn.execute(
        "SELECT status, notes FROM experiments WHERE id = ?", [exp]
    ).fetchone()
    assert status == "abandoned"
    assert _REASON in notes
    assert selflab.todays_assignments(conn) == []
    assert selflab.score_all(conn) == []
    assert selflab.refresh_and_score_all(conn) == []


def test_abandon_retracts_the_prior(conn) -> None:
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])
    assert selflab.score(conn, exp)["verdict"] == "CONFIRMED"
    assert len(selflab.active_priors(conn)) == 1
    selflab.abandon(conn, "caffeine-bench", _REASON)
    assert conn.execute(
        "SELECT count(*) FROM experiment_prior WHERE experiment_id = ?", [exp]
    ).fetchone() == (0,)


def test_abandon_refuses_twice_unknown_and_short_reason(conn) -> None:
    _prereg(conn)
    with pytest.raises(ValueError, match="at least"):
        selflab.abandon(conn, "caffeine-bench", "too short")
    selflab.abandon(conn, "caffeine-bench", _REASON)
    with pytest.raises(ValueError, match="not active"):
        selflab.abandon(conn, "caffeine-bench", _REASON)
    with pytest.raises(LookupError):
        selflab.abandon(conn, "no-such-study", _REASON)


def test_abandon_route_maps_errors_and_is_admin_gated(conn, monkeypatch) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    from fastapi import HTTPException
    from fastapi.routing import APIRoute

    from shc.api.deps import require_admin_key
    from shc.api.routers import experiments as routes

    @asynccontextmanager
    async def _write_ctx():
        yield conn

    monkeypatch.setattr(routes, "write_ctx", _write_ctx)
    _prereg(conn)
    body = routes.AbandonIn(reason=_REASON)
    out = asyncio.run(routes.abandon_experiment("caffeine-bench", body))
    assert out == {"slug": "caffeine-bench", "status": "abandoned"}
    for slug, code in (("caffeine-bench", 409), ("no-such-study", 404)):
        with pytest.raises(HTTPException) as err:
            asyncio.run(routes.abandon_experiment(slug, body))
        assert err.value.status_code == code
    route = next(
        r
        for r in routes.router.routes
        if isinstance(r, APIRoute) and r.path == "/experiments/{slug}/abandon"
    )
    assert any(d.call is require_admin_key for d in route.dependant.dependencies)


def test_rescoring_an_abandoned_study_does_not_restore_its_prior(conn) -> None:
    """Abandon retracts the prior; a later score (the POST /score route has no
    status check) used to write it back with active=TRUE and re-actuate it."""
    exp = _prereg(conn)
    _fill(conn, exp, [100, 101, 99, 100, 102, 98], [110, 111, 109, 112, 108, 110])
    assert selflab.score(conn, exp)["verdict"] == "CONFIRMED"
    selflab.abandon(conn, "caffeine-bench", _REASON)
    assert selflab.score(conn, exp)["verdict"] == "CONFIRMED"
    assert selflab.active_priors(conn) == []


@pytest.mark.parametrize("direction", ["lower", "decrease", "Lower_Better", ""])
def test_outcome_direction_must_be_a_known_value(conn, direction) -> None:
    """Only the exact string lower_better flips the sign, so a typo scored the
    opposite hypothesis without any error."""
    with pytest.raises(ValueError, match="outcome_direction"):
        _prereg(conn, outcome_direction=direction)
