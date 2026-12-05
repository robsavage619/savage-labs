"""Engine soundness invariants — the athlete-protection contract, executable.

These are NOT unit tests of one function; they encode the cross-cutting
properties the whole engine must preserve so the class of silent bug that
"trains Rob according to a bug, not the science" cannot come back. Each test
maps to a real defect found in the 2026-07-03 audit. If one of these fails, a
change has re-opened a hole that once held the athlete back — read the docstring
before "fixing the test".

See ENGINE_INVARIANTS.md for the prose contract.
"""

from __future__ import annotations

import pathlib
import uuid
from datetime import date, timedelta
from datetime import date as dt_date

import pytest

from shc.ai.workout_planner import load_cap_pct
from shc.metrics import (
    _ACWR_MIN_CHRONIC_DAYS,
    MEANINGFUL_DOSE_SETS,
    CheckinMetrics,
    ReadinessSnapshot,
    RecoveryMetrics,
    SleepMetrics,
    TrainingLoadMetrics,
    _apply_band,
    _gates,
    _training_load,
    muscle_group,
)
from shc.training.autoregulation import _CONFIDENCE_FULL, _decide, weekly_prescription
from shc.training.self_learning import (
    _historical_weekly_acwr,
    _signal_size_factor,
    compute_muscle_signal_quality,
)

# ── INVARIANT 1: the ACWR band-fitter measures on the SAME window the live gate
# scores against, over the SAME admissible sample. A drift here silently biases
# every personalized ACWR band (the 2026-07-03 audit found the fitter on a
# 28-day chronic window while the live gate used 21-day; the 2026-07
# remediation found the live gate treats a week whose chronic window has fewer
# than metrics._ACWR_MIN_CHRONIC_DAYS nonzero-load days as unscoreable — a
# thin-history week — but the fitter had no such floor, so it could fit a
# percentile band partly on ratios the gate itself would never produce). The
# fitter is tested against an INDEPENDENT re-implementation of the live
# uncoupled 7:21 formula (metrics.py `_arm_acwr`).


def _ref_live_uncoupled_acwr(load_by_date: dict[date, float], ws: date) -> float | None:
    """Reference impl of metrics.py `_arm_acwr` — acute [ws, ws+7)/7 over the
    contiguous 21-day chronic [ws-21, ws)/21, admissible only when the chronic
    window has >= _ACWR_MIN_CHRONIC_DAYS nonzero-load days. This is the source
    of truth the fitter must mirror; if metrics.py's live window or admissibility
    rule changes, change it HERE too and both this test and the fitter must be
    reconciled."""
    chronic_vals = [load_by_date.get(ws - timedelta(days=d), 0.0) for d in range(1, 22)]
    acute = sum(load_by_date.get(ws + timedelta(days=d), 0.0) for d in range(0, 7)) / 7.0
    chronic = sum(chronic_vals) / 21.0
    chronic_days = sum(1 for v in chronic_vals if v > 0)
    if chronic <= 0 or chronic_days < _ACWR_MIN_CHRONIC_DAYS:
        return None
    return round(acute / chronic, 4)


def test_acwr_fit_window_mirrors_live_gate(conn, seed) -> None:
    """Fitter ratios must equal the live 7:21 uncoupled formula on the same data."""
    # A non-trivial ramp so a wrong window produces a DIFFERENT ratio (a constant
    # load gives 1.0 under any window and would hide the bug).
    start = date.today() - timedelta(days=120)
    load_by_date: dict[date, float] = {}
    for i in range(110):
        d = start + timedelta(days=i)
        tonnage = 1000.0 + 40.0 * i  # linear ramp
        # one strength set whose weight*reps ≈ desired daily tonnage
        seed.workout(d, "Barbell Bench Press", [(tonnage / 5.0, 5)], rpe=8.0)
        load_by_date[d] = tonnage

    fitted = sorted(r for r in _historical_weekly_acwr(conn, "hevy_tonnes"))

    # Independent reference over every ISO-week-start present in the data.
    week_starts = {d - timedelta(days=d.weekday()) for d in load_by_date}
    ref = sorted(
        r for ws in week_starts if (r := _ref_live_uncoupled_acwr(load_by_date, ws)) is not None
    )

    # Same number of scoreable weeks, and each ratio matches within rounding.
    assert len(fitted) == len(ref), f"fitter produced {len(fitted)} weeks, live-ref {len(ref)}"
    for f, r in zip(fitted, ref, strict=False):
        assert abs(f - r) < 0.02, f"fitter ACWR {f} != live-window ref {r} — window drift"


# ── INVARIANT 2: a MEASURABLY progressing muscle is NEVER frozen by the
# confidence shrink. The audit found glutes (emphasis, PR for 8 weeks) pinned at
# the grow-floor because confidence (caps ~0.34 by design) rounded every add to
# zero. Progress is an OUTCOME signal; the shrink only governs SPECULATIVE adds.


@pytest.mark.parametrize("confidence", [0.0, 0.03, 0.08, 0.15, 0.22, 0.34])
@pytest.mark.parametrize("cur", [7, 9, 12, 15])
@pytest.mark.parametrize("emphasis", [True, False])
def test_progressing_muscle_never_frozen(confidence, cur, emphasis) -> None:
    """perf>=4, recovered, below MRV → delta>=1 at ANY confidence."""
    p = _decide(
        "glutes",
        current=cur,
        mev=4,
        mav=10,
        mrv=16,
        perf=5,  # max PR
        soreness=0.0,
        conditioning_acwr=None,
        emphasis=emphasis,
        confidence=confidence,
        scored_weeks=74,
        accuracy=None,
    )
    assert p.target_sets > cur, (
        f"progressing muscle FROZEN at {cur} (conf {confidence}, emphasis {emphasis}) "
        f"— target {p.target_sets}: {p.reason}"
    )
    assert p.target_sets <= 16, "must never exceed MRV"


def test_progressing_muscle_at_mrv_holds() -> None:
    """The +1 floor must not push a muscle past MRV."""
    p = _decide(
        "glutes",
        current=16,
        mev=4,
        mav=10,
        mrv=16,
        perf=5,
        soreness=0.0,
        conditioning_acwr=None,
        emphasis=True,
        confidence=0.08,
        scored_weeks=74,
        accuracy=None,
    )
    assert p.target_sets == 16, "at MRV a progressing muscle holds, never exceeds the ceiling"


# ── INVARIANT 3b: conditioning interference never freezes an EMPHASIS lower-body
# muscle below MEV. The leg-interference hold (cond. ACWR > leg_hold_threshold,
# population default 1.5 — see metrics.COND_ACWR_HOLD_LEGS /
# personalized_cond_thresholds) exists because court/cardio load debits leg
# RECOVERY — correct for quads/hams/adductors, the tissues that absorb the real
# eccentric court pounding. But it was checked before the MEV-floor branch, so
# glutes (emphasis, perf=None, thin data, cur=0) got frozen at 0 for every
# high-pickleball week instead of climbing to MEV — the silent under-train
# invariant 3 forbids, on the exact lagging priority muscle Rob wants brought
# up. Teeth: delete the emphasis-interference branch in `_decide` and the
# glutes assertion drops to 0.
def test_conditioning_interference_never_freezes_emphasis_below_mev() -> None:
    common = dict(
        current=0.0,
        mev=6,
        mav=11,
        mrv=16,
        perf=None,  # no outcome signal — the exact case that fell to the hold
        soreness=0.0,
        conditioning_acwr=1.65,  # > default leg_hold_threshold (1.5) → interference active
        confidence=0.09,  # glutes' real thin-data confidence
        scored_weeks=8,
        accuracy=None,
    )
    glutes = _decide("glutes", emphasis=True, **common)
    assert glutes.target_sets > 0, (
        f"emphasis glutes FROZEN at 0 under conditioning interference — {glutes.reason}"
    )
    assert glutes.target_sets <= common["mev"], (
        "climb toward MEV is conservative under interference — never overshoots MEV in one step "
        f"(got {glutes.target_sets})"
    )

    # Non-emphasis legs (quads/hams) STILL hold in place — they take the court
    # load, so the interference hold is correct for them. This is the guardrail
    # that keeps the fix targeted, not a blanket removal of the hold.
    quads = _decide("quads", emphasis=False, **common)
    assert quads.target_sets == 0, (
        f"non-emphasis legs must still hold under interference (got {quads.target_sets}: {quads.reason})"
    )


# ── INVARIANT 2b: confidence reads steady PROGRESS as a clean signal, not noise.
# The old raw-CV stability penalized a climbing perf series (3→4→5) for its
# dispersion — the muscles that were working scored as the least trustworthy.
# Stability is now measured around the OLS trend, so a steady climb beats a
# same-mean series that bounces around. Deload weeks are excluded entirely.


def test_progress_reads_as_signal_not_noise(conn) -> None:
    from datetime import date as _date

    from shc.training.self_learning import compute_muscle_signal_quality

    conn.execute(
        "INSERT INTO exercise_muscle (exercise_name, muscle, role, credit) "
        "VALUES ('ClimbLift', 'glutes', 'primary', 1.0), ('NoisyLift', 'quads', 'primary', 1.0)"
    )
    base = _date(2026, 1, 5)  # a Monday
    climbing = [3, 3, 4, 4, 5, 5, 5]
    noisy = [5, 1, 5, 1, 4, 2, 5]  # same rough mean, no trend
    for i, (pc, pn) in enumerate(zip(climbing, noisy, strict=True)):
        ws = base + timedelta(weeks=i)
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg, work_sets, "
            "perf_score) VALUES (?, ?, 100.0, 3, ?)",
            ["ClimbLift", ws, pc],
        )
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg, work_sets, "
            "perf_score) VALUES (?, ?, 100.0, 3, ?)",
            ["NoisyLift", ws, pn],
        )
    climb = compute_muscle_signal_quality(conn, "glutes")
    noise = compute_muscle_signal_quality(conn, "quads")
    assert climb["signal_stability"] > noise["signal_stability"], (
        f"steady progress ({climb['signal_stability']}) scored no better than noise "
        f"({noise['signal_stability']}) — detrend regressed"
    )


# ── INVARIANT 3: the +1 progression floor did NOT defeat the confidence shrink
# for SPECULATIVE adds. A muscle with no outcome signal (perf None) on thin,
# low-confidence data must not get a speculative ramp above its MEV floor.


def test_speculative_add_still_shrunk() -> None:
    """No perf signal + low confidence → climbs to MEV floor only, no ramp above."""
    p = _decide(
        "lats",
        current=4,
        mev=8,
        mav=12,
        mrv=20,
        perf=None,
        soreness=0.0,
        conditioning_acwr=None,
        emphasis=False,
        confidence=0.05,
        scored_weeks=3,
        accuracy=None,
    )
    # It may climb toward the non-speculative MEV floor (8), but must not ramp above it.
    assert p.target_sets <= 8, f"speculative add ramped above MEV floor to {p.target_sets}"


# ── INVARIANT 4: exercise classification never lets a movement slip past its
# recovery gate. A pull/hinge pattern must never classify as push (it would pass
# a pull-rested day), and posterior-chain hinges must not fall through to "other".


@pytest.mark.parametrize(
    "exercise,expected",
    [
        ("Chest Supported Row", "pull"),
        ("Incline Chest Supported Row", "pull"),
        ("Seal Row", "pull"),
        ("T-Bar Row", "pull"),
        ("Rack Pull", "pull"),
        ("Cable Pull Through", "pull"),
        ("Reverse Hyper", "pull"),
        ("Back Extension", "pull"),
        ("45 Degree Hyperextension", "pull"),
        ("Kettlebell Swing", "pull"),
        ("Romanian Deadlift", "pull"),
        ("Barbell Bench Press", "push"),
        ("Upright Row", "push"),  # the lone row that is a delt/push movement
        ("Barbell Back Squat", "legs"),
        ("Leg Curl", "legs"),
    ],
)
def test_exercise_never_bypasses_its_gate(exercise, expected) -> None:
    assert muscle_group(exercise) == expected, (
        f"{exercise!r} classified {muscle_group(exercise)!r}, expected {expected!r} "
        "— could slip past its recovery gate"
    )


def test_no_pull_movement_classifies_as_push() -> None:
    """Blanket guard: nothing containing a row/hinge cue may be 'push' (except
    the explicit upright-row delt movement)."""
    pull_cues = ["chest supported row", "pendlay row", "meadows row", "rack pull", "pull through"]
    for name in pull_cues:
        assert muscle_group(name) != "push", f"{name!r} leaked into push gate"


# ── INVARIANT 5: the load-cap ladder is monotonic and a green ("high") day
# actually permits true top-set work (>=100% e1RM). A silent cap below e1RM on a
# green day is the "treated like a fragile 40yo" failure in load form.


def test_load_cap_monotonic_and_high_allows_top_sets() -> None:
    caps = {t: load_cap_pct({"max_intensity": t}) for t in ("rest", "low", "moderate", "high")}
    assert caps["rest"] < caps["low"] < caps["moderate"] < caps["high"], caps
    assert caps["high"] >= 100, f"high day caps below e1RM ({caps['high']}%) — no true top sets"
    # An unset/unknown intensity must not silently fall through to a hard cap.
    assert load_cap_pct({}) >= 100


# ── INVARIANT 6: a personal band that CAPS progression may only loosen the
# population default, never tighten below it — and resistance ACWR (fitted
# floor_only against a population injury ceiling) is NOT fitted at all as of
# the 2026-07 remediation, because a percentile of Rob's own N=1 load sits
# below the population threshold BY CONSTRUCTION, so floor_only provably could
# never once move the gate. This is the anti-progression-trap guard: Rob's
# thin, noise-dominated history must never make a growth gate stricter than
# the population floor — and if a band can only ever be floored, computing and
# advertising it as "personal (fitted)" is theater, not personalization.


@pytest.mark.parametrize("personal", [0.5, 1.0, 1.5, 1.8, 2.0, 2.5])
def test_floor_only_band_never_tightens_below_population(personal) -> None:
    population = 2.0
    assert _apply_band(personal, population, floor_only=True) >= population


def test_resistance_acwr_personal_bands_never_reach_the_gate(conn) -> None:
    """End-to-end coverage the audit found missing: invariant 6 was previously
    tested only in isolation (`_apply_band`). Absurdly tight resistance values
    written directly into personal_acwr_bands must not move `_gates`' actual
    thresholds — resistance is no longer fitted at all, so even a legacy or
    hand-inserted row must be ignored."""
    for name, value in (("rest", 0.5), ("low", 0.4), ("mod", 0.3)):
        conn.execute(
            "INSERT INTO personal_acwr_bands (arm, threshold_name, value, sample_weeks, fitted_at) "
            "VALUES ('resistance', ?, ?, 200, now())",
            [name, value],
        )
    rec, sleep, load, chk, readiness = (
        RecoveryMetrics(),
        SleepMetrics(),
        TrainingLoadMetrics(),
        CheckinMetrics(),
        ReadinessSnapshot(tier="green"),
    )
    # 1.4 is safely below EVERY population threshold (mod 1.5/low 1.8/rest 2.0)
    # but breaches all three hand-inserted "personal" ones (0.5/0.4/0.3) — a
    # clean discriminator: only a leaked resistance personalization caps this.
    load.resistance_acwr = 1.4
    g = _gates(rec, sleep, load, chk, readiness, None, conn=conn)
    assert g.max_intensity == "high", (
        f"a hand-inserted absurdly-tight resistance band reached the gate: {g.reasons}"
    )


# ── INVARIANT 7 (BEHAVIORAL / END-TO-END): full mesocycle simulations. Where the
# invariants above test single functions, these drive the WHOLE volume loop — the
# real confidence computation feeding the real controller, week after week — the
# way the bug actually manifested. Both are teeth-checked: revert the fix and they
# fail (see the commit that added them). A behavioral fixture that passes on the
# broken engine is worthless, which is exactly the trap a naive "climbs to MRV on
# clean data" version fell into (clean data → high confidence → the shrink never
# bites → the freeze fix is never exercised).


# A realistically NOISY long history — the only thing that produces the LOW
# confidence (~0.0–0.15) under which the muscle actually froze. A clean history
# gives high confidence and would not test the fix at all.
_NOISY_PERF_HISTORY = [1, 4, 2, 5, 1, 3, 2, 4] * 4  # 32 weeks, high variance


def test_low_confidence_athlete_still_climbs_to_mrv(conn) -> None:
    """The freeze bug, reproduced end-to-end: a muscle whose long noisy history
    yields LOW confidence must still climb to MRV while progressing — the +1
    progression floor carries it where the confidence shrink would zero the add.
    Teeth: disable the floor in _decide and this fails (muscle strands ~7)."""
    from datetime import date as _date

    from shc.training.self_learning import compute_muscle_signal_quality

    conn.execute(
        "INSERT INTO exercise_muscle (exercise_name, muscle, role, credit) "
        "VALUES ('Hip Thrust', 'glutes', 'primary', 1.0)"
    )
    base = _date(2024, 1, 1)
    e1rm = 100.0
    # Phase A: seed the noisy prehistory (no controller — just build the low-conf baseline).
    for i, perf in enumerate(_NOISY_PERF_HISTORY):
        e1rm *= 0.98 if perf <= 2 else 1.005
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg, work_sets, "
            "perf_score) VALUES ('Hip Thrust', ?, ?, 6, ?)",
            [base + timedelta(weeks=i), e1rm, perf],
        )

    # Phase B: a progressing block, closed loop through the real engine.
    mev, mav, mrv = 4, 10, 16
    cur = 0.0
    confs: list[float] = []
    targets: list[int] = []
    for wk in range(13):
        ws = base + timedelta(weeks=len(_NOISY_PERF_HISTORY) + wk)
        e1rm *= 1.01
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg, work_sets, "
            "perf_score) VALUES ('Hip Thrust', ?, ?, ?, 5)",
            [ws, e1rm, max(1, round(cur))],
        )
        sq = compute_muscle_signal_quality(conn, "glutes")
        p = _decide(
            "glutes",
            current=cur,
            mev=mev,
            mav=mav,
            mrv=mrv,
            perf=5,
            soreness=0.0,
            conditioning_acwr=None,
            emphasis=True,
            confidence=sq["confidence"],
            scored_weeks=int(sq["scored_weeks"]),
            accuracy=None,
        )
        confs.append(float(sq["confidence"]))
        targets.append(p.target_sets)
        cur = float(p.target_sets)

    # The scenario must actually be low-confidence, or it isn't testing the fix.
    assert min(confs) < 0.22, f"prehistory not noisy enough — confidence {min(confs)} never low"
    # And under that low confidence the muscle still reaches MRV and never stalls.
    assert max(targets) >= mrv, f"low-confidence muscle never reached MRV: {targets}"
    for i in range(1, len(targets)):
        assert targets[i] >= targets[i - 1], f"went backwards at week {i}: {targets}"


def test_deload_week_does_not_poison_confidence(conn) -> None:
    """A deload week (low perf by design) in an otherwise-progressing block must
    not lower the muscle's confidence — the self-reinforcing suppression that
    froze glutes. Teeth: drop the deload-exclusion from the confidence query and
    this fails (the perf-2 week spikes the variance and craters confidence)."""
    from datetime import date as _date

    from shc.training.self_learning import compute_muscle_signal_quality

    conn.execute(
        "INSERT INTO exercise_muscle (exercise_name, muscle, role, credit) "
        "VALUES ('Hip Thrust', 'glutes', 'primary', 1.0)"
    )
    base = _date(2025, 1, 6)
    deload_wk = 6
    conf_before = conf_after = None
    e1rm = 100.0
    for wk in range(1, 13):
        ws = base + timedelta(weeks=wk - 1)
        if wk == deload_wk:
            perf, e1rm = 2, e1rm * 0.97
            conn.execute(
                "INSERT INTO muscle_prescription_log (week_start, muscle, action, target_sets) "
                "VALUES (?, 'glutes', 'deload', 8)",
                [ws],
            )
        else:
            perf, e1rm = 5, e1rm * 1.01
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm (exercise, week_start, e1rm_kg, work_sets, "
            "perf_score) VALUES ('Hip Thrust', ?, ?, 8, ?)",
            [ws, e1rm, perf],
        )
        c = compute_muscle_signal_quality(conn, "glutes")["confidence"]
        if wk == deload_wk - 1:
            conf_before = c
        if wk == deload_wk + 1:
            conf_after = c

    assert conf_before is not None and conf_after is not None
    assert conf_after >= conf_before, (
        f"deload cratered confidence {conf_before} -> {conf_after} — the self-reinforcing trap"
    )


# ── INVARIANT 8: the safety gate and the volume controller consume ONE
# conditioning-ACWR staleness read. The audit found `_gates` printing a visible
# "BLIND" warning on stale WHOOP while `_conditioning_pressure` (the volume
# controller) kept reading the raw, un-blinded ratio — which trends toward zero
# as the chronic window fills with zeros, silently switching OFF the
# leg-interference hold in the same moment the gate says it can't see the data.
# Teeth: stop threading `state["freshness"]["whoop_stale"]` into
# `_conditioning_pressure` and this fails (the controller sees the raw ratio).


def test_gate_and_controller_agree_whoop_is_stale() -> None:
    """`_gates` fires its visible BLIND reason exactly when WHOOP is stale."""
    rec = RecoveryMetrics(score_date=(date.today() - timedelta(days=5)).isoformat())
    sleep = SleepMetrics()
    load = TrainingLoadMetrics()
    chk = CheckinMetrics()
    readiness = ReadinessSnapshot(tier="green")
    g = _gates(rec, sleep, load, chk, readiness, None)
    assert any("BLIND" in r for r in g.reasons), "gate did not surface the stale-WHOOP warning"


def test_volume_controller_blind_when_whoop_stale(conn, seed) -> None:
    """`weekly_prescription` must not trust `conditioning_acwr` when the daily
    state it's handed says WHOOP is stale — regardless of what raw ratio happens
    to be sitting on the DTO (the real pipeline zero-fills it, but the controller
    must not rely on that incidental behavior; it must honor the blind flag)."""
    today = date.today()
    for wk in range(3):
        seed.workout(
            date.fromordinal(today.toordinal() - wk * 7), "Squat (Barbell)", [(60.0, 8)] * 4
        )

    fake_state = {
        "freshness": {"whoop_stale": True},
        # Deliberately a HIGH raw ratio — proves the blind flag wins over the
        # number, not merely over an incidentally-zeroed one.
        "training_load": {"conditioning_acwr": 2.5},
    }
    rx = weekly_prescription(conn, daily_state=fake_state)

    assert any("blind" in gap.lower() for gap in rx.data_gaps), (
        "prescription did not surface the WHOOP-stale/conditioning-blind data gap"
    )
    # With the signal blind, no muscle's HOLD reason may cite conditioning/court
    # load — that would mean the raw (untrusted) ratio leaked through anyway.
    for m in rx.muscles:
        assert "court/cardio load high" not in m.reason, (
            f"{m.muscle} cites conditioning interference despite a blind signal: {m.reason}"
        )


def test_volume_controller_sees_fresh_conditioning_signal() -> None:
    """Sanity check on the other branch: a fresh (non-blind) state's real ratio
    still reaches `_decide` normally — the fix only suppresses the STALE case."""
    from shc.training.autoregulation import _conditioning_pressure

    class _FakeConn:
        pass

    fake_state = {
        "freshness": {"whoop_stale": False},
        "training_load": {"conditioning_acwr": 1.9},
    }
    acwr, blind = _conditioning_pressure(_FakeConn(), state=fake_state)
    assert blind is False
    assert acwr == 1.9


def test_weekly_prescription_end_to_end_blind_on_stale_whoop(conn, seed) -> None:
    """Full wiring check with NO daily_state passed: `weekly_prescription`
    computes its own state via `compute_daily_state`, which must derive the
    same blind flag `_gates` derives from a genuinely stale `recovery` row."""
    today = date.today()
    for wk in range(3):
        seed.workout(
            date.fromordinal(today.toordinal() - wk * 7), "Squat (Barbell)", [(60.0, 8)] * 4
        )
    conn.execute(
        "INSERT INTO recovery (id, source, date, score, hrv, rhr, content_hash) "
        "VALUES (?, 'whoop', ?, 70.0, 60.0, 55, 'h')",
        [str(uuid.uuid4()), today - timedelta(days=5)],
    )

    rx = weekly_prescription(conn)

    assert any("blind" in gap.lower() for gap in rx.data_gaps), (
        "end-to-end prescription did not blind on a genuinely stale recovery row"
    )


# ── INVARIANT 9: an aliased curated staple never reads as "never trained". The
# 2026-07-10 audit found weekly_region_volume joining exercise_science by EXACT
# name match — a curated lift logged under its Hevy variant string (the same
# mismatch exercise_alias exists to bridge for progression scoring) read zero
# region volume forever, so its head phantom-led every rotation regardless of
# how many real sets were logged. Teeth: revert the join to exact-match and the
# aliased-name assertion below fails (falls back to zero).


def test_aliased_exercise_credits_region_volume(conn, seed) -> None:
    from shc.training.volume import weekly_region_volume

    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    # 'Cable Tricep Pushdown' is the Hevy string Rob logs; the curated
    # exercise_science row lives under 'Tricep Pushdown (Cable)' (see migration
    # 0067). A set logged under the Hevy name must still credit the curated
    # muscle/region.
    seed.workout(week_start, "Cable Tricep Pushdown", [(30.0, 10)] * 3)

    regions = weekly_region_volume(conn, week_start)

    assert "triceps" in regions, f"aliased staple credited nothing: {regions}"
    assert regions["triceps"].get("lateral_head", 0.0) > 0, (
        f"aliased staple did not reach its curated region: {regions['triceps']}"
    )


def test_unaliased_exact_match_still_credits_region_volume(conn, seed) -> None:
    """Sanity check on the other branch: logging under the CANONICAL name
    directly (no alias needed) must keep working exactly as before."""
    from shc.training.volume import weekly_region_volume

    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    seed.workout(week_start, "Tricep Pushdown (Cable)", [(30.0, 10)] * 3)

    regions = weekly_region_volume(conn, week_start)

    assert regions.get("triceps", {}).get("lateral_head", 0.0) > 0


# ── INVARIANT 10: confidence CANNOT saturate on thin data. A handful of
# coincidentally-linear perf-score weeks (trivial with an integer 1-5 scale —
# "3, 4, 5" fits a line with zero residual) must not read as PERFECT signal
# stability. The audit found exactly this: 3 scored weeks could reach
# confidence == _CONFIDENCE_FULL, granting a speculative muscle the same
# +2/week ADD authority as one with hundreds of clean weeks. Teeth: remove the
# residual-dof cap or revert size_factor to the old step function and the first
# test below fails (confidence reaches/exceeds _CONFIDENCE_FULL at n=3).


def _seed_perf_series(conn, exercise: str, primary_muscle: str, perfs: list[int]) -> None:
    conn.execute(
        "INSERT INTO exercise_muscle (exercise_name, muscle, role, credit) "
        "VALUES (?, ?, 'primary', 1.0) ON CONFLICT DO NOTHING",
        [exercise, primary_muscle],
    )
    base = date.today() - timedelta(weeks=52)
    for i, p in enumerate(perfs):
        ws = base + timedelta(weeks=i)
        conn.execute(
            "INSERT INTO exercise_weekly_e1rm "
            "(exercise, week_start, e1rm_kg, work_sets, perf_score, trend, computed_at) "
            "VALUES (?, ?, 100.0, 4, ?, NULL, now())",
            [exercise, ws, p],
        )


def test_confidence_cannot_saturate_on_three_collinear_weeks(conn) -> None:
    """3 perfectly-linear weeks (3, 4, 5) must NOT reach _CONFIDENCE_FULL."""
    _seed_perf_series(conn, "Preacher Curl (Barbell)", "biceps", [3, 4, 5])
    sq = compute_muscle_signal_quality(conn, "biceps")
    assert sq["scored_weeks"] == 3
    assert sq["confidence"] < _CONFIDENCE_FULL, (
        f"3-week muscle reached confidence {sq['confidence']} >= "
        f"_CONFIDENCE_FULL ({_CONFIDENCE_FULL}) — full ADD authority on 3 data points"
    )

    # End-to-end: a SPECULATIVE add (perf below the progressing floor, so the
    # confidence shrink is the only thing standing between the muscle and a
    # full +2/week ramp) must be throttled below the unshrunk delta.
    unshrunk = _decide(
        "biceps",
        current=8,
        mev=6,
        mav=12,
        mrv=18,
        perf=3,  # stalled, not progressing — the +1 floor does not apply
        soreness=0.0,
        conditioning_acwr=None,
        confidence=1.0,
        scored_weeks=999,
        accuracy=None,
    )
    throttled = _decide(
        "biceps",
        current=8,
        mev=6,
        mav=12,
        mrv=18,
        perf=3,
        soreness=0.0,
        conditioning_acwr=None,
        confidence=sq["confidence"],
        scored_weeks=sq["scored_weeks"],
        accuracy=None,
    )
    if unshrunk.action == "add":
        assert throttled.target_sets <= unshrunk.target_sets, (
            f"thin-data confidence ({sq['confidence']}) failed to throttle the add: "
            f"throttled={throttled.target_sets} unshrunk={unshrunk.target_sets}"
        )


def test_signal_size_factor_is_monotone_and_smooth() -> None:
    """No step discontinuity in size_factor between adjacent scored-week counts —
    the old buckets jumped e.g. 0.30 -> 0.50 from n=9 to n=10 in one step."""
    prev = _signal_size_factor(0)
    for n in range(1, 700):
        cur = _signal_size_factor(n)
        assert cur >= prev - 1e-9, f"size_factor decreased at n={n}: {prev} -> {cur}"
        assert cur - prev < 0.05, f"size_factor jumped {prev} -> {cur} at n={n}"
        prev = cur
    assert _signal_size_factor(700) == _signal_size_factor(10_000) == 0.90


@pytest.mark.parametrize("n", range(0, 10))
def test_signal_size_factor_below_ten_weeks_cannot_reach_confidence_full(n: int) -> None:
    """Even PERFECT stability (1.0) must not reach _CONFIDENCE_FULL below the
    10-scored-week anchor — the n=3 case above is the concrete instance."""
    assert _signal_size_factor(n) * 1.0 < _CONFIDENCE_FULL


# ── INVARIANT 11: a thin chronic ACWR window (return from layoff / new block /
# post-deload) must not produce a spurious spike ratio. chronic is deliberately
# averaged over the FULL 21-day window length (so a real rest week reads low),
# but a nearly-empty window with even a modest acute week divides by a tiny
# denominator and reads as an absurd spike — the exact anti-progression trap
# pattern. metrics._ACWR_MIN_CHRONIC_DAYS makes that ratio None instead, visibly.


def test_layoff_week_does_not_produce_spurious_acwr_spike(conn, seed, today) -> None:
    from shc.metrics import _training_load

    # A genuine layoff: nothing in the 21-day chronic window, one solid session
    # 3 days ago (well inside the acute window).
    seed.workout(today - timedelta(days=3), "Bench Press (Barbell)", [(100.0, 8)] * 4)

    m = _training_load(conn, today)

    assert m.resistance_acwr is None, (
        f"thin/empty chronic window produced a ratio ({m.resistance_acwr}) instead of "
        "None — a return-from-layoff week would spuriously spike the fatigue gate"
    )

    rec, sleep, load, chk, readiness = (
        RecoveryMetrics(),
        SleepMetrics(),
        m,
        CheckinMetrics(),
        ReadinessSnapshot(tier="green"),
    )
    g = _gates(rec, sleep, load, chk, readiness, None)
    assert g.max_intensity == "high", (
        f"a genuinely empty chronic window must not cap intensity via a fabricated "
        f"ACWR spike: {g.reasons}"
    )
    assert any("chronic training-load window too thin" in r for r in g.reasons), (
        "gate did not surface a visible reason for the unscoreable ratio"
    )


def test_normal_history_acwr_unaffected_by_min_chronic_days_guard(conn, seed, today) -> None:
    """A well-populated chronic window (>=7 nonzero days) scores exactly as
    before — the guard only excludes genuinely thin windows."""
    from shc.metrics import _training_load

    for n in range(7, 28):  # 21 days of chronic activity, dense
        seed.workout(today - timedelta(days=n), "Bench Press (Barbell)", [(100.0, 8)])
    for n in range(0, 7):  # a full acute week at the same load
        seed.workout(today - timedelta(days=n), "Bench Press (Barbell)", [(100.0, 8)])

    m = _training_load(conn, today)
    assert m.resistance_acwr is not None
    assert m.resistance_acwr == 1.0  # constant load throughout → exactly 1.0


def test_a_movement_never_leads_its_head_forever_when_an_alternative_exists() -> None:
    """Invariant 9 — rotation has two triggers, not one.

    Selection rotated only on plateau, justified in-code by citing Rauch as
    evidence that fixed selection beats variation. The vault records Rauch as
    the opposite finding and prescribes 4-6 week rotation for trained lifters.
    A progressing lift therefore led its head indefinitely: Face Pull took 34 of
    73 plans, past the point the repeated bout effect leaves any EIMD stimulus.
    Tenure is now a swap trigger in its own right — but only ever through the
    in-band guard, so variety is never bought by degrading the stimulus.
    """
    from shc.training.autoregulation import _ROTATE_AFTER_WEEKS, _select_grounded

    def cand(name, length="lengthened", sfr="high"):
        return (name, "side_delts", "lateral_deltoid", length, 10, 20, sfr, "", "", "")

    lead, peer = cand("Lateral Raise (Cable)"), cand("Lateral Raise (Dumbbell)")
    progressing = {lead[0]: 0, peer[0]: 0}

    held, _ = _select_grounded([lead, peer], 1, None, progressing, {lead[0]: 0})
    assert held[0][0] == lead[0], "a fresh productive lift is kept"

    rotated, _ = _select_grounded(
        [lead, peer], 1, None, progressing, {lead[0]: _ROTATE_AFTER_WEEKS}
    )
    assert rotated[0][0] == peer[0], "past the rotation window an in-band peer leads"

    shortened = cand("Upright Row (Barbell)", length="shortened")
    banded, _ = _select_grounded(
        [lead, shortened], 1, None, {lead[0]: 0, shortened[0]: 0}, {lead[0]: 999}
    )
    assert banded[0][0] == lead[0], "tenure never justifies a shortened-position swap"


# ── Invariant 10 ─────────────────────────────────────────────────────────────


def test_maintenance_tier_is_explicit_only_and_never_reaches_an_emphasis_muscle() -> None:
    """Invariant 10: under-training is reachable only by an explicit, stated intent.

    The MV tier (migration 0078) is the one mechanism in the engine that
    deliberately holds a muscle BELOW its minimum effective volume. That is the
    exact shape invariant 6 forbids a *fitted* band from taking, and it is only
    legitimate as a human-set training decision — so every path that could apply
    it by accident must fail toward growth instead:

      * no tier argument at all (pre-0078 callers)  → grow
      * a NULL / empty / unrecognised tier string   → grow
      * an emphasis muscle, whatever the tier says  → grow

    If any of these ever resolves to 'maintain', a muscle can be silently parked
    at 2 sets/week by a missing migration, a typo, or a stale row — which is the
    silent under-train this whole contract exists to prevent.
    """
    from shc.training.autoregulation import _decide

    common = dict(
        current=0,
        mev=10,
        mav=16,
        mrv=22,
        perf=None,
        soreness=0.0,
        conditioning_acwr=None,
        confidence=0.6,
        scored_weeks=4,
        mv=2,
    )

    # Absence → grow, and the muscle still climbs to MEV exactly as before 0078.
    assert _decide("chest", **common).tier == "grow"
    assert _decide("chest", **common).target_sets == 10

    # Anything that isn't the exact string 'maintain' → grow.
    for bogus in ("", "MAINTAIN", "maintenance", "maintain ", "grow", "None"):
        rx = _decide("chest", tier=bogus, **common)
        assert rx.tier == "grow", f"tier={bogus!r} must not demote"
        assert rx.target_sets == 10

    # Only the exact string demotes — proving the guard above is real and the
    # tier is genuinely wired, not merely never applied.
    assert _decide("chest", tier="maintain", **common).tier == "maintain"

    # An emphasis muscle overrides the tier and keeps its growth floor.
    emph = _decide("biceps", tier="maintain", emphasis=True, **common)
    assert emph.tier == "grow"
    assert emph.target_sets > 2


def test_volume_targets_defaults_to_grow_on_a_pre_0078_schema() -> None:
    """Invariant 10, read path: a DB without the tier columns must not maintain.

    `volume_targets` degrades to the pre-0078 query when `mv_sets`/`tier` are
    absent. If that fallback returned anything but 'grow', rolling the migration
    back — or running against an older snapshot — would silently park every
    muscle at maintenance.
    """
    import duckdb

    from shc.training.mesocycle import volume_targets

    conn = duckdb.connect(":memory:")
    conn.execute(
        "CREATE TABLE muscle_volume_targets "
        "(muscle_group TEXT, mev_sets INTEGER, mav_sets INTEGER, mrv_sets INTEGER, "
        " mesocycle_id TEXT)"
    )
    conn.execute("INSERT INTO muscle_volume_targets VALUES ('chest', 10, 16, 22, '')")

    targets = volume_targets(conn)
    assert targets["chest"].tier == "grow"
    assert targets["chest"].mev == 10


def test_substring_keywords_never_swallow_unrelated_exercise_names() -> None:
    """Invariant 4, generalised: a classifier keyword must match a WORD.

    `classify_exercise` tested `"chin" in name` as a bare substring, which also
    matches ma-CHIN-e. Every "(Machine)" exercise that reached the Back branch
    was therefore classified as a chin-up — 7 exercises and 2,155 logged sets:
    Ab Crunch Machine (744 sets) credited to lats instead of abs, and five
    overhead-press variants (1,402 sets) credited as PULLING. That is invariant
    4's failure mode with the arrow reversed (a push pattern landing in pull),
    and it also reset the pull rest-gate clock on a push day.

    Guards the specific collision and the general property that a machine
    variant classifies the same as its free-weight namesake.
    """
    from shc.training.exercise_classifier import classify_exercise

    # The collision itself.
    for name in (
        "Machine Shoulder Press",
        "Seated Shoulder Press (Machine)",
        "Machine Overhead Press",
        "Overhead Press (Smith Machine)",
        "Smith Machine Overhead Shoulder Press",
    ):
        primary, _ = classify_exercise(name)
        assert primary == "front_delts", f"{name} classified as {primary}, not a press"

    for name in ("Ab Crunch Machine", "Crunch (Machine)"):
        primary, _ = classify_exercise(name)
        assert primary == "abs", f"{name} classified as {primary}, not core"

    # Chin-ups must still classify — the fix narrows the match, it does not
    # remove the rule.
    for name in ("Chin Up", "Chin Up (Assisted)", "Chin Up (Weighted)"):
        primary, _ = classify_exercise(name)
        assert primary == "lats", f"{name} lost its classification to the fix"

    # General property: adding "(Machine)" must never change the muscle.
    for base in ("Shoulder Press", "Crunch", "Leg Extension", "Chest Press", "Row"):
        assert classify_exercise(base)[0] == classify_exercise(f"{base} (Machine)")[0], (
            f"'{base}' and '{base} (Machine)' classify differently"
        )


def test_synergist_credit_requires_the_muscle_to_actually_work() -> None:
    """A secondary row is a claim about mechanics, and it sets its own target.

    Two rows failed that bar. Hip abduction credited the ADDUCTORS, which are the
    movement's antagonist — they lengthen under it. Flyes and crossovers credited
    the TRICEPS, though the elbow angle is fixed throughout, so the triceps never
    shorten against load.

    Neither was cosmetic. `fit_volume_landmarks` refits MEV/MAV/MRV from this same
    credit path over 104 weeks, so phantom volume was also moving the target it
    was measured against: dropping the two rows took adductors from 6/9/12 to
    4/6/8 and triceps from 11/14/18 to 9/12/16.

    The inverse guard is here too — a neutral grip makes the brachioradialis a
    prime mover, so hammer variants must keep crediting forearms. Losing that
    would starve the one muscle whose volume is 100% indirect.
    """
    from shc.training.exercise_classifier import classify_exercise

    for name in ("Hip Abduction (Machine)", "Machine Hip Abductor", "Fire Hydrant"):
        primary, secondaries = classify_exercise(name)
        assert primary == "glutes", f"{name} classified as {primary}"
        assert "adductors" not in secondaries, (
            f"{name} credits its ANTAGONIST — abduction does not train the adductors"
        )

    for name in ("Cable Fly Crossovers", "Cable Crossover Fly", "Chest Fly (Dumbbell)"):
        primary, secondaries = classify_exercise(name)
        assert primary == "chest", f"{name} classified as {primary}"
        assert "triceps" not in secondaries, (
            f"{name} credits triceps, but the elbow angle is fixed through a fly"
        )

    # Presses keep their triceps credit — the fix splits flyes out, it does not
    # strip the chest branch.
    for name in ("Bench Press (Barbell)", "Incline Bench Press (Dumbbell)"):
        assert "triceps" in classify_exercise(name)[1], f"{name} lost its triceps credit"

    for name in ("Hammer Curl (Dumbbell)", "Cable Rope Hammer Curls", "Seated Hammer Curls"):
        primary, secondaries = classify_exercise(name)
        assert primary == "biceps", f"{name} classified as {primary}"
        assert "forearms" in secondaries, f"{name} must credit forearms on a neutral grip"

    # Supinated curls stay out of it — their omission is the catalog's convention.
    for name in ("Bicep Curl (Cable)", "Preacher Curl (Barbell)"):
        assert "forearms" not in classify_exercise(name)[1], (
            f"{name} is supinated; no supinated curl in the catalog credits forearms"
        )


def test_e1rm_never_inflates_on_a_set_with_no_logged_rpe() -> None:
    """Invariant 13: the RIR adjustment may only fire on evidence.

    e1RM is Epley over RIR-adjusted reps, because Epley assumes failure and
    Rob's best sets sit at RPE 7-8 — scoring them raw understated e1RM, and the
    day's load ceiling is a PERCENTAGE of e1RM, so the understatement compounded
    into the prescription (a MODERATE day's 90% cap landing near 64% of a set he
    had just completed at RPE 8).

    But the same lever runs the other way: e1RM feeds a SAFETY ceiling — the
    thing that stops a "deload" being a max attempt — so credit must never be
    granted without an RPE to justify it. ~87% of logged history has none.

    This is not hypothetical. The first implementation used
    `COALESCE(GREATEST(LEAST(10 - rpe, 3), 0), 0)`, which reads correctly and is
    wrong: DuckDB's LEAST/GREATEST IGNORE null arguments rather than propagating
    them, so `LEAST(10 - NULL, 3)` returns 3, the COALESCE never fired, and every
    RPE-less set silently received the FULL 3-rep credit. The guard below is what
    caught it.
    """
    import duckdb

    from shc.training.load_mechanics import (
        EPLEY_REP_CAP,
        MAX_RIR_CREDIT,
        effective_reps_sql,
    )

    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE s (reps INTEGER, rpe DOUBLE)")
    c.execute("INSERT INTO s VALUES (5, NULL), (5, 10.0), (5, 11.0), (5, 8.0), (5, 5.0), (12, 7.0)")
    got = [r[0] for r in c.execute(f"SELECT {effective_reps_sql()} FROM s").fetchall()]

    assert got[0] == 5, "NULL rpe must add nothing — it is the 87% case"
    assert got[1] == 5, "RPE 10 is failure: 0 RIR"
    assert got[2] == 5, "a malformed RPE above 10 must never subtract reps"
    assert got[3] == 7, "RPE 8 -> 2 RIR"
    assert got[4] == 5 + MAX_RIR_CREDIT, "RPE 5 implies 5 RIR but credit is capped"
    assert got[5] == EPLEY_REP_CAP, "the rep cap binds AFTER the adjustment, not before"


def test_progression_and_ceiling_e1rm_share_one_expression() -> None:
    """Invariant 13, second half: the two e1RM paths must not drift apart.

    `mesocycle._CAPPED_E1RM` decides whether a lift is progressing;
    `workout_planner.e1rm_by_exercise` decides what may be loaded today. If they
    computed e1RM differently the engine would grade Rob against one number and
    prescribe off another — the same class of split-basis bug that had the
    progression series mixing per-hand and combined-total units.
    """
    import inspect

    from shc.ai import workout_planner
    from shc.training import mesocycle

    assert "effective_reps_sql" in mesocycle._CAPPED_E1RM or "CASE WHEN" in (
        mesocycle._CAPPED_E1RM
    ), "the rollup path no longer routes through the shared RIR expression"
    src = inspect.getsource(workout_planner.e1rm_by_exercise)
    assert "effective_reps_sql" in src, (
        "the ceiling path no longer routes through the shared RIR expression"
    )


def test_resistance_load_is_effort_weighted_and_history_is_untouched() -> None:
    """Invariant 14: the resistance ACWR arm measures fatigue, not just volume.

    `v_daily_load`'s resistance component was raw volume-load (weight x reps).
    Tonnage is a good hypertrophy VOLUME metric and a poor FATIGUE metric — and
    this column is used as fatigue, since `resistance_acwr` gates today's
    intensity. Raw tonnage inverts the ordering that matters:

        3 x 5  @ RPE 9  -> 15 reps of load, scores LOWER
        3 x 15 @ RPE 6  -> 45 reps of load, scores HIGHER

    so a shift toward heavier, lower-rep work read to the engine as detraining
    and was answered with more volume. Sets are now weighted by RPE (the
    multiplicative form Foster's session-RPE uses), normalised at 7.0.

    The second half is the safety half: a set with NO logged RPE must weight
    exactly 1.0. ~98% of lifetime sets predate RPE logging, and the historical
    series — which the chronic window and every band fit read — must move only
    on evidence, never on an assumption.
    """
    import duckdb

    c = duckdb.connect(":memory:")
    c.execute("CREATE TABLE s (weight_kg DOUBLE, reps INTEGER, rpe DOUBLE)")
    c.execute(
        "INSERT INTO s VALUES "
        "(100, 5, 9.0),"  # heavy, near failure
        "(40, 15, 6.0),"  # light, easy — MORE tonnage
        "(100, 5, NULL)"  # ungraded — must be unweighted
    )
    rows = c.execute(
        "SELECT weight_kg * reps AS tonnage, "
        "       weight_kg * reps * (COALESCE(rpe, 7.0) / 7.0) AS effort FROM s"
    ).fetchall()
    heavy, light, ungraded = rows

    assert light[0] > heavy[0], "precondition: the easy set really does carry more tonnage"
    assert heavy[1] > light[1], (
        "effort weighting must rank the heavy near-failure set above the easy "
        "high-rep one — the inversion this invariant exists to fix"
    )
    assert ungraded[1] == pytest.approx(ungraded[0]), (
        "a set with no logged RPE must weight exactly 1.0; the historical series "
        "may not move under an assumption"
    )


def test_acwr_band_fitter_never_fits_a_column_the_gate_does_not_score() -> None:
    """Invariant 14, second half: fitter and gate read the SAME resistance column.

    Invariant 1 requires the band-fitter and the live gate to agree on the ACWR
    window. Migration 0085 adds a way to violate the same contract on the
    *column* axis: the gate now scores resistance against `hevy_effort_load`,
    while `hevy_tonnes` survives as a raw audit series. A fit against tonnage
    would fit a distribution the gate never produces.

    Live callers all pass `whoop_strain` (resistance ACWR is not fitted at all —
    invariant 6), so this guards a future change rather than current behaviour.
    """
    import inspect

    from shc import metrics
    from shc.training import self_learning

    live = inspect.getsource(metrics._training_load)
    assert "hevy_effort_load" in live, "the live gate stopped reading the effort-weighted column"

    fitter_doc = self_learning._historical_weekly_acwr.__doc__ or ""
    assert "hevy_effort_load" in fitter_doc and "NOT ``hevy_tonnes``" in fitter_doc, (
        "the fitter's column contract no longer records which resistance series "
        "the gate scores against"
    )


def test_a_capped_day_can_still_prescribe_a_stimulating_set() -> None:
    """Invariant 15: the day's ceiling caps EFFORT, not load-as-a-fraction-of-1RM.

    `load_cap_pct` bounded load as a fraction of e1RM at a fixed rep count with
    NO reps-in-reserve term, while an RPE target implies a load WITH one.
    Solving the two against each other (e1RM cancels) gives the highest RPE a
    day could prescribe while respecting its own ceiling:

        reps    LOW(78%)   MODERATE(90%)   HIGH(105%)
         10       -1.3          5.6           11.9

    The engine's own stimulating floor is RPE 6.0 (`volume._STIMULATING_RPE`),
    so a MODERATE day could not prescribe a set its volume model would COUNT,
    and on a LOW day no such load existed at all — while the planner prompt
    simultaneously demanded "RPE 7-8 ... do NOT default to a conservative
    RPE 6-7". The engine was asking for what its own validator forbade.

    Live consequence: three successive revisions of the 2026-07-26 plan put
    175, then 179, then 188 lb on Leg Extension, each labelled RPE 8, against a
    200x10 @RPE 8 logged three days earlier. All three implied ~RPE 5.

    A reduced day means fewer hard sets, not easy ones. Volume is modulated by
    the per-muscle targets; intensity caps effort; the load ceiling is DERIVED
    from that cap, so a target at or below it is always satisfiable.
    """
    from shc.ai.workout_planner import (
        RPE_CAP_BY_INTENSITY,
        rpe_cap_for,
        rpe_derived_ceiling_kg,
    )
    from shc.training.volume import _STIMULATING_RPE

    e1rm = 100.0
    for intensity in ("low", "moderate", "high"):
        gates = {"max_intensity": intensity, "deload_required": False}
        cap = rpe_cap_for(gates)
        assert cap >= _STIMULATING_RPE, (
            f"{intensity} day caps effort at RPE {cap}, below the threshold at "
            f"which a set counts toward volume at all ({_STIMULATING_RPE})"
        )
        for reps in (6, 10, 15):
            ceiling = rpe_derived_ceiling_kg(e1rm, reps, gates)
            # The load implied by the day's own cap must not exceed its ceiling —
            # i.e. the two constraints are satisfiable together, at every rep count.
            implied = e1rm / (1 + (min(reps, 12) + (10 - cap)) / 30)
            assert implied <= ceiling * 1.001, (
                f"{intensity}/{reps} reps: a target at the day's own RPE cap "
                f"({cap}) implies {implied:.1f} but the ceiling is {ceiling:.1f} "
                "— the structural contradiction has come back"
            )

    # The check above uses the ceiling's own formula, so it cannot catch the
    # ceiling disagreeing with the FORWARD e1RM. Round trip instead: a set Rob
    # logged at a day's own cap must fit under that day's ceiling. The forward
    # path caps effective reps AFTER the RIR credit; an inverse that capped
    # reps first put 200x12 @RPE 8 at a 190.9 lb moderate-day ceiling.
    for intensity, rpe in (("low", 7.0), ("moderate", 8.0), ("high", 9.0)):
        gates = {"max_intensity": intensity, "deload_required": False}
        for reps in (8, 10, 12):
            logged_kg = 90.0
            e1rm_fwd = logged_kg * (1 + min(reps + min(10 - rpe, 3), 12) / 30)
            ceiling = rpe_derived_ceiling_kg(e1rm_fwd, reps, gates)
            assert ceiling >= logged_kg - 1e-6, (
                f"{intensity}: {logged_kg}kg x{reps} @RPE {rpe} was logged at the "
                f"day's cap but the ceiling is {ceiling:.1f}"
            )

    # Monotonic in intensity (invariant 5 preserved), and HIGH still permits a
    # true top set: a PR against a stale e1RM is a genuine max effort.
    ceilings = [
        rpe_derived_ceiling_kg(e1rm, 10, {"max_intensity": i, "deload_required": False})
        for i in ("rest", "low", "moderate", "high")
    ]
    assert ceilings == sorted(ceilings), f"load ceiling not monotonic in intensity: {ceilings}"
    assert RPE_CAP_BY_INTENSITY["high"] == 10.0, (
        "a HIGH day must permit an honest RPE 10 label — capping it lower forbids "
        "the only label a genuine PR attempt can carry (invariant 5)"
    )


def test_no_classifier_token_decides_a_match_by_hiding_inside_a_longer_word() -> None:
    """Invariant 16: a substring keyword must never be what makes a match.

    This is a bug-FINDING test, not a bug-guarding one. It mines every bare
    ``"tok" in n`` keyword out of `classify_exercise` and, for every exercise
    name in the catalogue where that token occurs only INSIDE a longer word,
    checks whether the classification actually depends on the accidental hit —
    by obscuring the hidden occurrence and seeing if the answer changes.

    It exists because this class has bitten twice, both times silently and both
    times found by a human squinting at output rather than by the suite:

      * ``"chin"`` matched ma-CHIN-e — 7 exercises / 2,155 logged sets read as
        chin-ups. `Ab Crunch Machine` (744 sets) credited lats instead of abs;
        five overhead presses credited PULLING, which also reset the pull rest
        gate on a push day.
      * ``"row"`` matched ROWing Machine, a cardio movement that would have
        credited lat volume the first time it was logged, and na-RROW Squat,
        which landed on quads only because the squat branch happens to run
        first — correct by ordering, not by construction.

    Benign hits (plurals and prefixes of the same concept: "curl" in "Hammer
    Curls", "tricep" in "Triceps Rope Pushdown") are ignored, because obscuring
    them changes nothing. Only a token that CHANGES the answer fails.
    """
    import re

    from shc.training.exercise_classifier import classify_exercise

    src = (
        pathlib.Path(__file__).resolve().parents[1] / "src/shc/training/exercise_classifier.py"
    ).read_text()
    tokens = {t for t in re.findall(r'"([a-z][a-z0-9]{2,20})" in n', src)}

    # The full catalogue the engine may ever see, not just what is logged today:
    # a latent collision on an untrained movement is still a live bug the first
    # time it is logged (exactly Rowing Machine's situation).
    names = sorted(
        {
            "Rowing Machine",
            "Narrow Squat",
            "Ab Crunch Machine",
            "Machine Shoulder Press",
            "Crunch (Machine)",
            "Smith Machine Squat",
            "Overhead Press (Smith Machine)",
            "Hammerstrength High Row",
            "Cable Rows",
            "Meadows Rows (Barbell)",
            "Skullcrusher (Dumbbell)",
            "Air Squats",
            "Crunches",
            "Chin Up",
            "Elliptical Trainer",
            "Treadmill",
            "Swimming",
            "Stair Machine (Steps)",
            "Bent Over Row (Barbell)",
            "Seated Cable Row - V Grip (Cable)",
            "Machine Preacher Curl",
            "Hip Thrust (Machine)",
            "Leg Extension (Machine)",
        }
    )

    # Reviewed compound words where the hidden match is CORRECT: the longer word
    # contains the concept rather than coincidentally containing the letters.
    # No heuristic distinguishes "skull" in "skullcrusher" (a triceps movement,
    # rightly matched) from "chin" in "machine" (unrelated) — so each such pair
    # is an explicit human decision, and a NEW one failing this test is the
    # point: it forces that decision instead of shipping silently.
    REVIEWED_COMPOUNDS = {("skull", "skullcrusher")}

    offenders = []
    for tok in tokens:
        for name in names:
            low = name.lower()
            if tok not in low or re.search(rf"\b{re.escape(tok)}(s|es)?\b", low):
                continue  # absent, or a legitimate whole-word/plural match
            # The token appears ONLY hidden inside a longer word. Obscure it and
            # see whether the classification depended on that.
            obscured = re.sub(re.escape(tok), "@" * len(tok), low)
            if any(tok == t and c in low for t, c in REVIEWED_COMPOUNDS):
                continue
            if classify_exercise(low) != classify_exercise(obscured):
                offenders.append((tok, name, classify_exercise(low)))

    assert not offenders, (
        "classifier keyword decides a match by hiding inside a longer word:\n"
        + "\n".join(f"  {t!r} inside {n!r} -> {r}" for t, n, r in offenders)
        + "\nUse _word() for that token."
    )


def test_no_migration_writes_to_a_view() -> None:
    """Invariant 17: a migration must target a base table, never a view.

    DuckDB rejects `UPDATE`/`DELETE`/`INSERT` on a view with "Can only update
    base table" — but only at RUN time, and migrations run at API startup, so
    the failure mode is the whole app refusing to boot. It has happened twice in
    one day: 0080 wrote to `exercise_science` (a view over `exercise_muscle`)
    and took the API down; 0086 documented that lesson in its own header and
    then did the same thing.

    Worse, DuckDB is not atomic across a multi-statement script, so the
    statements BEFORE the failure have already committed — leaving the schema
    half-migrated with the version unrecorded.

    Views are read models. Anything that writes belongs on the table underneath.
    """
    import re

    views = {
        "exercise_science",
        "v_daily_load",
        "v_session_load",
        "exercise_muscle_map",
        "workout_sets_dedup",
    }
    # 0066 is where `exercise_muscle_map` and `exercise_science` became VIEWS over
    # the unified `exercise_muscle` table. Everything at or below it wrote to what
    # were then base tables, ran successfully, and can never re-run (the runner
    # records applied versions). Scoping to 0067+ keeps this a guard on new work
    # instead of a permanent complaint about settled history.
    FIRST_VERSION_WITH_VIEWS = 67
    mig_dir = pathlib.Path(__file__).resolve().parents[1] / "src/shc/db/migrations"
    offenders = []
    for path in sorted(mig_dir.glob("*.sql")):
        if int(path.stem.split("_")[0]) < FIRST_VERSION_WITH_VIEWS:
            continue
        body = path.read_text()
        # Strip comments so a view named in prose doesn't false-positive.
        body = re.sub(r"--[^\n]*", "", body)
        for stmt, tbl in re.findall(
            r"\b(UPDATE|DELETE\s+FROM|INSERT\s+INTO)\s+([A-Za-z_][A-Za-z0-9_]*)",
            body,
            re.IGNORECASE,
        ):
            if tbl.lower() in views:
                offenders.append(f"{path.name}: {stmt.split()[0].upper()} {tbl}")
    assert not offenders, (
        "migration writes to a VIEW — DuckDB rejects this at startup and the app "
        "will not boot:\n" + "\n".join(f"  {o}" for o in offenders)
    )


def test_reconciliation_checks_do_not_call_the_code_they_check() -> None:
    """Invariant 18: a reconciliation check recomputes; it does not re-run.

    `training/reconcile.py` exists because the suite was green through a dozen
    live calculation defects. It only has that power while its checks derive
    their expected values INDEPENDENTLY — from raw rows in plain SQL. The moment
    a check imports the helper it is checking and compares the result to itself,
    it becomes a tautology that passes forever and hides exactly what it was
    built to surface.

    `_e1rm_from_raw` is the reference implementation of that discipline: it
    re-derives RIR-adjusted Epley in SQL rather than calling `e1rm_by_exercise`,
    which is why it can disagree with it.
    """
    import inspect

    from shc.training import reconcile

    raw_src = inspect.getsource(reconcile._e1rm_from_raw)
    # Strip ONLY the docstring, via ast — it NAMES the helper in prose to explain
    # why it is not called, and a naive split on triple-quotes also eats the
    # triple-quoted SQL that is the whole point of the check.
    import ast
    import textwrap

    fn = ast.parse(textwrap.dedent(raw_src)).body[0]
    if ast.get_docstring(fn):
        fn.body = fn.body[1:]
    body = ast.unparse(fn)
    assert "e1rm_by_exercise" not in body, (
        "the raw e1RM reference now calls the engine helper it exists to check"
    )
    assert "SELECT" in body.upper(), "the raw e1RM reference stopped recomputing from rows"

    # Every check must return a Finding, and a broken check must surface as a
    # FAIL rather than vanish — a silently-skipped check is indistinguishable
    # from a passing one.
    assert reconcile.ALL_CHECKS, "no checks registered"
    src = inspect.getsource(reconcile.run_all)
    assert "check itself errored" in src, (
        "run_all no longer reports a check that raised — a check that vanishes "
        "on error reads as clean"
    )


def test_a_logging_convention_change_is_never_read_as_a_strength_loss() -> None:
    """Invariant 19: every e1RM path routes through the per-hand choke point.

    `load_mechanics.per_hand_sql` / `per_hand_kg` exist so one unit governs every
    e1RM, ceiling and prescription. `metrics._e1rm_regression` bypassed it and
    read raw `weight_kg`, so when Rob switched Romanian Deadlift from logging a
    two-dumbbell TOTAL to per-hand on 2026-07-23, the series went 150 -> 75 and
    the detector reported a **-50% strength loss**. His load never moved; the
    unit did.

    That is not cosmetic. A regression past -3% sets `deload_required` DIRECTLY
    once the 9-day post-deload cooldown lapses, so a phantom 50% loss was on
    course to drop a brand-new accumulation block straight back into deload —
    the "I'm ALWAYS in a deload state" complaint, arriving on a timer.

    Guards both halves: the date-scoped rule itself, and the requirement that
    the detector keeps using it.
    """
    import datetime as dt
    import inspect

    from shc import metrics
    from shc.training.load_mechanics import COMBINED_LOGGING_ENDED, per_hand_kg

    LB = 2.20462
    rdl = "Romanian Deadlift (Dumbbell)"

    # Before the switch: a logged 150 is a combined total (75/hand). Read as
    # per-hand it would be 150 in one hand, past the confirmed 105 lb maximum.
    assert per_hand_kg(rdl, 150 / LB, dt.date(2026, 6, 11)) * LB == pytest.approx(75.0)
    # On/after the switch: the logged number IS the per-hand load.
    assert per_hand_kg(rdl, 75 / LB, COMBINED_LOGGING_ENDED) * LB == pytest.approx(75.0)
    assert per_hand_kg(rdl, 70 / LB, dt.date(2026, 7, 26)) * LB == pytest.approx(70.0)
    # Read together the series is 75 -> 75 -> 70 (flat through a deload), not
    # 75 -> 37.5 (a 50% collapse with no change in programming).

    # No date -> CURRENT convention. Deliberate: mis-reading an old combined row
    # as per-hand exceeds the one-hand max and trips a loud guard, while
    # mis-reading a new per-hand row as combined halves it silently.
    assert per_hand_kg(rdl, 70 / LB) * LB == pytest.approx(70.0)

    src = inspect.getsource(metrics._e1rm_regression)
    assert "per_hand_sql" in src, (
        "the e1RM regression detector stopped routing through the per-hand choke "
        "point — a logging-unit change can be read as a strength loss again"
    )


def test_raising_the_block_length_cannot_end_a_deload_already_in_progress() -> None:
    """Invariant 20: block length applies to NEW blocks, never the one in flight.

    `_build_state` derives `is_deload_week` live from `planned_weeks`, so editing
    the ACTIVE row would take effect instantly — raising 5 to 7 mid-deload would
    yank Rob out of a shed week he is partway through, which is the opposite of
    what a deload is for (and would have done exactly that on 2026-07-28, a day
    with recovery 25 and a corroborated illness signal).

    `DEFAULT_PLANNED_WEEKS` is therefore consulted only when a block is CREATED.
    """
    import inspect

    from shc.training import mesocycle

    assert mesocycle.DEFAULT_PLANNED_WEEKS >= 5

    # Both creation sites parameterise the length; neither hardcodes it.
    for fn in (mesocycle.ensure_active_mesocycle, mesocycle.advance_mesocycle):
        src = inspect.getsource(fn)
        if "INSERT INTO mesocycles" in src:
            assert "DEFAULT_PLANNED_WEEKS" in src, (
                f"{fn.__name__} hardcodes planned_weeks instead of using the constant"
            )

    # A block in flight keeps the length it was planned at: is_deload_week is a
    # function of the ROW's planned_weeks, so a 5-week block stays a 5-week block.
    st = mesocycle._build_state(
        "x", dt_date(2026, 6, 27), 5, "deloading", None, "auto-calendar", None
    )
    assert st.is_deload_week is True, "a deloading block must stay in deload"


def test_a_deload_is_never_reachable_by_absence(conn, seed) -> None:
    """Invariant 21 — a lift that got weaker from NOT being trained is never
    answered with a deload.

    `_e1rm_regression` compares peak-vs-peak with no exposure term, so two
    opposite states produced one verdict: too much training (overreach, wants a
    deload) and too little (detraining, wants re-accumulation). Live on
    2026-08-20 this had Split Squat (Dumbbell) at -11.1% off 10 working sets in
    8 weeks (1.2/wk, below MV) while resistance ACWR sat at 0.42 — the engine's
    remedy for "you stopped training" was to prescribe less training. The only
    thing preventing it was a 9-day cooldown coincidence.

    That is invariant 10's failure mode with a fatigue mask on: under-training
    reached by INFERENCE rather than by stated intent. This test pins the
    property that matters more than the classification — its DIRECTION. The
    classifier may only ever downgrade a deload to re-accumulation; no exposure
    profile may turn a non-deload into a deload, so a bug here can withhold rest
    (Rob keeps training) but can never impose it (Rob gets rested by a bug).
    """
    from shc.metrics import _MV_SETS_PER_WEEK, _regression_cause

    today = date.today()
    ex = "Bench Press (Barbell)"

    # Below the maintenance floor -> never fatigue, whatever the e1RM says.
    seed.workout(today - timedelta(days=40), ex, [(60, 8)])
    seed.workout(today - timedelta(days=10), ex, [(55, 8)])
    cause, _ = _regression_cause(conn, ex, today)
    assert cause == "detrain", "below-MV exposure must never read as overreaching"

    # The verdict is binary and 'overreach' is the pre-existing status quo, so
    # the classifier's whole authority is the ability to say "not fatigue".
    assert cause in {"detrain", "overreach"}
    assert _MV_SETS_PER_WEEK > 0, "an MV floor of 0 would disable the guard entirely"

    # An untrained lift is the limiting case and must not crash into 'overreach'.
    assert _regression_cause(conn, "Deadlift (Barbell)", today)[0] == "detrain"


def test_a_muscle_is_never_satisfied_by_spillover_alone(conn) -> None:
    """Invariant 22 — the direct-work floor is judged on DIRECT sets.

    Secondary credit moved to the vault's 1:1 on 2026-08-20
    (`helms-2018-qsg-program-building.md`: "count secondary at 1:1 ratio with
    primary; don't rely entirely on indirect volume"). The ratio and the
    constraint are not separable: taking 1:1 alone lets spillover satisfy a
    muscle's target and stop it being trained. Measured over the 8 weeks to
    2026-08-20, biceps — the ★ emphasis muscle — would have read 16.6 credited
    sets/wk against a target of 12 while only 11.1 were direct, and forearms
    read satisfied on 100% indirect work (0.0 direct).

    So floors are measured on direct work and ceilings on the credited total:
    indirect volume genuinely costs recovery (it belongs in MRV) but does not
    reliably supply stimulus (it cannot fill MEV), because on a compound the
    synergist is by construction not the limiting factor.
    """
    from shc.training import volume
    from shc.training.autoregulation import (
        _DIRECT_FLOOR_MV_SETS,
        MusclePrescription,
        _direct_floor,
    )

    # The ratio itself is the vault's, for arms as much as anything else.
    assert volume.SECONDARY_CREDIT == 1.0
    assert volume.ARM_SECONDARY_CREDIT == volume.SECONDARY_CREDIT, (
        "arms no longer carry a discounted rate — the direct-work floor replaced it"
    )

    # A grow-tier muscle's floor is its own MEV: spillover cannot fill it.
    grow = MusclePrescription(
        muscle="biceps", current_sets=16.6, target_sets=12, delta=0, action="hold", reason=""
    )
    assert _direct_floor(grow, 12.0) == 12.0

    # A maintenance muscle legitimately lives off spillover, but not entirely.
    maintain = MusclePrescription(
        muscle="forearms", current_sets=3.1, target_sets=2, delta=0, action="hold", reason=""
    )
    maintain.tier = "maintain"
    assert _direct_floor(maintain, 12.0) == _DIRECT_FLOOR_MV_SETS
    assert _DIRECT_FLOOR_MV_SETS > 0, "a floor of 0 would permit 100% indirect volume"

    # A floor never exceeds the week's own ask — a protective rule that demands
    # work the prescription never asked for is unsatisfiable, not protective.
    tiny = MusclePrescription(
        muscle="calves", current_sets=0.0, target_sets=1, delta=1, action="add", reason=""
    )
    assert _direct_floor(tiny, 12.0) <= 1.0


def _ago(today: date, n: int) -> date:
    return today - timedelta(days=n)


def test_a_muscle_trained_this_week_never_reports_as_untrained(conn, seed, today: date) -> None:
    """Invariant 22: the per-muscle rest clock is days-since-DOSE, and it says so.

    The live 2026-07-31 brief reported `chest.days_since = 21` and
    `lats.days_since = 22` on a day chest had been pressed the previous
    afternoon and lats pulled the same session. Both numbers were correct for
    what the field MEASURES — the last day at or above `MEANINGFUL_DOSE_SETS`
    primary-credited sets, which for chest was 2026-07-10 (10 sets) — and both
    were unreadable as anything but "untrained for three weeks" at the wire.
    That is invariant 8's own mechanism (a sub-meaningful dose must not reset
    the clock) surfacing under a name that denies it, and it steered exercise
    selection: the planner prose derived from that brief argued chest and lats
    were "19-20 days from a dedicated dose" and programmed accordingly.

    The fix is naming, not arithmetic — `days_since_dose` for the gate's clock,
    `days_since_any_primary_set` for the question a reader is actually asking.
    This test pins the property that made the old field a trap: a muscle
    credited with primary sets inside the last 7 days can never report more
    than 7 days since it was last touched, however long its dose clock runs.
    """
    # A real dose three weeks ago, then the distributed 2-3 set sessions that
    # are Rob's actual pattern — none of which reach the dose bar.
    seed.workout(_ago(today, 21), "Bench Press (Barbell)", [(80, 8)] * 5, rpe=8.0)
    for n in (6, 1):
        seed.workout(_ago(today, n), "Bench Press (Barbell)", [(80, 8)] * 2, rpe=7.0)

    m = _training_load(conn, today)
    chest = m.muscle_recovery["chest"]

    # The dose clock still reads 21 days — the rest gate depends on that, and
    # a 2-set touch must not unlock a muscle (invariant 8).
    assert chest["days_since_dose"] == 21
    assert chest["last_dose_sets"] == 5

    # ...but the field a consumer reads as "when was this last trained" cannot
    # disagree with the fact that it was trained yesterday.
    assert chest["days_since_any_primary_set"] == 1

    # The bar itself travels with the number, so no consumer has to guess it.
    assert chest["dose_threshold_sets"] == MEANINGFUL_DOSE_SETS

    # The general property, stated as the guard: any muscle with primary sets
    # credited in the last 7 days reports <= 7 days since it was last touched.
    # Derived from the rows, NOT from the reported field — asking the field
    # which muscles are recent and then asserting they are recent proves
    # nothing.
    recent = conn.execute(
        """
        SELECT DISTINCT em.muscle
        FROM workout_sets_dedup ws
        JOIN exercise_muscle em ON em.exercise_name = ws.exercise AND em.role = 'primary'
        WHERE ws.is_warmup = FALSE AND day_d > $since
        """,
        {"since": (today - timedelta(days=7)).isoformat()},
    ).fetchall()
    assert recent, "fixture seeded no recent primary sets — the guard would be vacuous"
    for (muscle,) in recent:
        dose = m.muscle_recovery.get(muscle)
        if dose is None:
            continue  # never reached the dose bar in 28d — no entry, nothing to misread
        assert dose["days_since_any_primary_set"] <= 7, (
            f"{muscle} was credited primary sets this week but reports "
            f"{dose['days_since_any_primary_set']}d since it was last touched"
        )


def test_no_consumer_reads_the_retired_ambiguous_days_since_key() -> None:
    """Invariant 22, second half: the ambiguous key is gone, not shadowed.

    `days_since` survived as a dict key while callers each read it meaning
    something slightly different. A `.get("days_since")` that now returns None
    fails OPEN — `_gates` skips the rest lock entirely — so a missed rename does
    not raise, it silently unlocks a muscle that should be resting. Grep is the
    only guard that catches that.
    """
    import inspect

    from shc import metrics
    from shc.training import autoregulation

    for mod in (metrics, autoregulation):
        src = inspect.getsource(mod)
        for bad in ('"days_since"', "'days_since'"):
            assert bad not in src, (
                f"{mod.__name__} still reads the retired ambiguous key {bad} — "
                "it fails open (None skips the rest lock), so this must be a grep"
            )
