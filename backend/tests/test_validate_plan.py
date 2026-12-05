from __future__ import annotations

from datetime import date

import duckdb
import pytest

from shc.ai.workout_planner import (
    _RELATIVE_CLINICAL_CAP,
    GateViolation,
    _clinical_volume_cap,
    validate_plan,
)

_UNSET = object()


def _plan(intensity="low", target_rpe=7, exercises=None):
    rec: dict = {
        "intensity": intensity,
        "focus": "test",
        "rationale": "x",
        "estimated_duration_min": 40,
    }
    if target_rpe is not _UNSET:
        rec["target_rpe"] = target_rpe
    return {
        "readiness_tier": "yellow",
        "recommendation": rec,
        "warmup": [{"name": "Walking", "sets": 1, "reps": 5}],
        "blocks": [{"label": "A", "exercises": exercises or []}],
        "cooldown": "walk",
        "clinical_notes": ["propranolol PRN; asthma"],
        "vault_insights": ["a", "b"],
    }


def _ex(name, weight_lbs, reps, **kw):
    return {
        "name": name,
        "sets": 3,
        "reps": reps,
        "weight_lbs": weight_lbs,
        "rpe_target": kw.get("rpe_target", 6),
        "rest_seconds": kw.get("rest_seconds", 120),
        "notes": "n",
    }


# ── schema validation ────────────────────────────────────────────────────────


def test_rejects_bad_readiness_tier() -> None:
    p = _plan(exercises=[_ex("Face Pull", 75, "8")])
    p["readiness_tier"] = "purple"
    with pytest.raises(ValueError):
        validate_plan(p)


def test_rejects_block_using_name_instead_of_label() -> None:
    p = _plan(exercises=[_ex("Face Pull", 75, "8")])
    del p["blocks"][0]["label"]
    p["blocks"][0]["name"] = "A"
    with pytest.raises(ValueError):
        validate_plan(p)


def test_rejects_missing_rest_seconds() -> None:
    ex = _ex("Face Pull", 75, "8")
    del ex["rest_seconds"]
    with pytest.raises(ValueError):
        validate_plan(_plan(exercises=[ex]))


# ── load-ceiling enforcement (fix #1) ────────────────────────────────────────

# Face Pull e1RM ~48 kg (~105 lb). low-day cap 78% → ceiling ~82 lb e1RM.
CEIL = {"Face Pull": 48.0, "Bench Press (Barbell)": 49.0}
LOW_STATE = {
    "gates": {
        "max_intensity": "low",
        "deload_required": False,
        "forbid_muscle_groups": [],
        "reasons": [],
    }
}
HIGH_STATE = {
    "gates": {
        "max_intensity": "high",
        "deload_required": False,
        "forbid_muscle_groups": [],
        "reasons": [],
    }
}
DELOAD_STATE = {
    "gates": {
        "max_intensity": "low",
        "deload_required": True,
        "forbid_muscle_groups": [],
        "reasons": [],
    }
}
REST_STATE = {
    "gates": {
        "max_intensity": "rest",
        "deload_required": False,
        "forbid_muscle_groups": ["legs"],
        "reasons": ["Resistance ACWR 2.04 > 1.87 — lifting fatigue spike, rest required"],
    }
}


def test_rejects_supramaximal_pseudo_deload() -> None:
    """The reported bug: hold near-max weight, add reps.

    90lb x 12 against a 105.8lb e1RM implies ~RPE 16.7 — well past failure — and
    breaches the deload day's RPE-6 effort ceiling (~69lb at 12 reps). Recalibrated
    2026-07-26: the old 70lb case was flagged by a ceiling that compared IMPLIED
    e1RM against a fraction of the real one, which conflates implied-1RM with
    effort; 70x12 is really 3.3 RIR, a perfectly good deload set.
    """
    p = _plan(exercises=[_ex("Face Pull", 90, "12")])
    with pytest.raises(GateViolation, match="harder set than today allows"):
        validate_plan(p, state=DELOAD_STATE, e1rm_ceilings=CEIL)


def test_accepts_load_under_ceiling() -> None:
    p = _plan(exercises=[_ex("Face Pull", 75, "8")])
    assert validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL) is True


def test_high_day_allows_progressive_overload() -> None:
    """A new-peak attempt on a high day must pass (cap > 100%). rpe_target=10:
    a genuine new-PR attempt against a stale e1RM is a true max effort, which
    RPE 9 (1 RIR) under-states — coherence needs the honest RPE 10 label."""
    p = _plan(
        intensity="high",
        target_rpe=9,
        exercises=[_ex("Bench Press (Barbell)", 95, "6", rpe_target=10, rest_seconds=240)],
    )
    assert validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL) is True


def test_skips_null_weight_exercises() -> None:
    p = _plan(exercises=[_ex("Face Pull", None, "8")])
    assert validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL) is True


def test_skips_exercises_without_e1rm_record() -> None:
    p = _plan(exercises=[_ex("Brand New Lift", 500, "8")])
    assert validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL) is True


def test_unverified_ceiling_surfaces_a_validation_note_on_a_capped_day() -> None:
    """A loaded exercise with no e1RM on record is a fail-OPEN (the ceiling
    can't be enforced) on a capped day — must be visible on the plan itself,
    not just in the log, so Rob sees it, not just an operator reading logs."""
    p = _plan(exercises=[_ex("Brand New Lift", 500, "8")])
    assert validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL) is True
    assert any("UNVERIFIED" in n for n in p.get("validation_notes", [])), p.get("validation_notes")


def test_unverified_ceiling_silent_on_a_high_day() -> None:
    """cap == 1.0 on a high day means there's no ceiling to fail open on —
    no note should be added."""
    p = _plan(intensity="high", exercises=[_ex("Brand New Lift", 500, "8")])
    validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL)
    assert "validation_notes" not in p


def test_parses_reps_from_each_side_string() -> None:
    # 70lb × 10/side still parses reps=10 → demand 93lb, over deload ceiling.
    p = _plan(exercises=[_ex("Face Pull", 90, "10 each side")])
    with pytest.raises(GateViolation):
        validate_plan(p, state=DELOAD_STATE, e1rm_ceilings=CEIL)


# ── existing gate enforcement still holds ────────────────────────────────────


def test_intensity_exceeding_gate_rejected() -> None:
    p = _plan(intensity="high", target_rpe=9, exercises=[_ex("Face Pull", 75, "8")])
    with pytest.raises(GateViolation):
        validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL)


# ── override_reason (gate-override feature) ─────────────────────────────────


def test_rest_gate_rejects_low_intensity_without_override() -> None:
    p = _plan(intensity="low", exercises=[_ex("Face Pull", 40, "8")])
    with pytest.raises(GateViolation, match="rest"):
        validate_plan(p, state=REST_STATE, e1rm_ceilings=CEIL)


def test_override_reason_loosens_rest_gate_by_one_tier() -> None:
    """override_reason lets a "low" plan clear a "rest" gate — exactly one tier."""
    p = _plan(intensity="low", exercises=[_ex("Face Pull", 40, "8")])
    assert (
        validate_plan(
            p, state=REST_STATE, e1rm_ceilings=CEIL, override_reason="feel good, want to lift"
        )
        is True
    )


def test_override_reason_does_not_jump_two_tiers() -> None:
    """A "rest" gate loosens to "low" at most — "moderate" still rejected even
    with a reason. The override is a bounded concession, not a blank check."""
    p = _plan(intensity="moderate", target_rpe=7, exercises=[_ex("Face Pull", 40, "8")])
    with pytest.raises(GateViolation):
        validate_plan(
            p, state=REST_STATE, e1rm_ceilings=CEIL, override_reason="feel good, want to lift"
        )


def test_override_reason_does_not_bypass_forbidden_muscle_groups() -> None:
    """override_reason loosens the fatigue-model intensity cap only — it must
    NOT let a forbidden muscle group (here: legs, forbidden independent of
    today's sleep/ACWR signals) train through."""
    p = _plan(intensity="low", exercises=[_ex("Goblet Squat", 60, "8")])
    with pytest.raises(GateViolation, match="forbidden"):
        validate_plan(
            p, state=REST_STATE, e1rm_ceilings=CEIL, override_reason="feel good, want to lift"
        )


# ── override_muscle_groups (deliberate train-through of a recovery gate) ──────

FORBID_LEGS_STATE = {
    "gates": {
        "max_intensity": "moderate",
        "deload_required": False,
        "forbid_muscle_groups": ["legs"],
        "reasons": ["Legs 1d ago — needs ≥2d rest"],
    }
}
FORBID_PULL_STATE = {
    "gates": {
        "max_intensity": "moderate",
        "deload_required": False,
        "forbid_muscle_groups": ["pull"],
        "reasons": ["Pull 1d ago — needs ≥2d rest"],
    }
}


def test_muscle_group_override_allows_a_gated_group() -> None:
    """An explicit override_muscle_groups + reason lets a rested-gate group train."""
    p = _plan(intensity="low", exercises=[_ex("Goblet Squat", None, "8")])
    assert (
        validate_plan(
            p,
            state=FORBID_LEGS_STATE,
            e1rm_ceilings=CEIL,
            override_reason="deliberate light legs, feel great",
            override_muscle_groups=["legs"],
        )
        is True
    )


def test_muscle_group_override_requires_a_reason() -> None:
    """No silent bypass — overriding a recovery gate demands a recorded reason."""
    p = _plan(intensity="low", exercises=[_ex("Goblet Squat", None, "8")])
    with pytest.raises(ValueError, match="override_reason"):
        validate_plan(
            p, state=FORBID_LEGS_STATE, e1rm_ceilings=CEIL, override_muscle_groups=["legs"]
        )


def test_muscle_group_override_only_loosens_listed_groups() -> None:
    """Overriding one group must not unlock a different forbidden group."""
    p = _plan(intensity="low", exercises=[_ex("Goblet Squat", None, "8")])
    with pytest.raises(GateViolation, match="forbidden"):
        validate_plan(
            p,
            state=FORBID_LEGS_STATE,
            e1rm_ceilings=CEIL,
            override_reason="wrong group listed",
            override_muscle_groups=["push"],  # legs still blocked
        )


def test_hip_thrust_allowed_under_pull_forbid() -> None:
    """Hip Thrust is a fixed-back bridge, not a spinal hip-hinge — metrics._HINGE
    already excludes it (routes to legs/glutes, same as Glute Bridge). It must
    NOT be blocked when the pull gate forbids hinge patterns."""
    p = _plan(intensity="moderate", exercises=[_ex("Hip Thrust", None, "8")])
    assert validate_plan(p, state=FORBID_PULL_STATE, e1rm_ceilings=CEIL) is True


def test_rdl_still_rejected_under_pull_forbid() -> None:
    """Sanity check: removing Hip Thrust from the hinge list must not weaken
    the guard for genuine hip-hinge patterns. RDL classifies as the 'pull'
    group itself, so overriding that group is what isolates the
    hinge-specific check (the same setup test_muscle_group_override_does_not_
    unlock_hip_hinge below uses) — without an override RDL is caught earlier
    by the plain group-forbid check, which proves nothing about the hinge list."""
    p = _plan(intensity="moderate", exercises=[_ex("Romanian Deadlift (Dumbbell)", None, "8")])
    with pytest.raises(GateViolation, match="hinge"):
        validate_plan(
            p,
            state=FORBID_PULL_STATE,
            e1rm_ceilings=CEIL,
            override_reason="want some posterior work",
            override_muscle_groups=["pull"],
        )


def test_muscle_group_override_does_not_unlock_hip_hinge() -> None:
    """The hinge guard (#19) is an injury-pattern constraint, not a recovery
    window — overriding the pull group must NOT let a hinge through."""
    p = _plan(intensity="low", exercises=[_ex("Romanian Deadlift (Dumbbell)", None, "8")])
    with pytest.raises(GateViolation, match="hinge"):
        validate_plan(
            p,
            state=FORBID_PULL_STATE,
            e1rm_ceilings=CEIL,
            override_reason="want some posterior work",
            override_muscle_groups=["pull"],
        )


# ── per-muscle rest gate (2026-07-23 remediation) ────────────────────────────

FORBID_CHEST_STATE = {
    "gates": {
        "max_intensity": "moderate",
        "deload_required": False,
        "forbid_muscle_groups": [],
        "forbid_muscles": ["chest"],
        "reasons": ["chest 1d ago (5 sets) — needs ≥2d rest (last session avg RPE 8.0)"],
    }
}
FORBID_HAMSTRINGS_STATE = {
    "gates": {
        "max_intensity": "moderate",
        "deload_required": False,
        "forbid_muscle_groups": [],
        "forbid_muscles": ["hamstrings"],
        "reasons": ["hamstrings 1d ago (5 sets) — needs ≥2d rest"],
    }
}


def test_muscle_rest_gate_rejects_directly_targeted_exercise(conn) -> None:
    """A muscle individually rest-gated blocks an exercise that primaries it,
    even though the coarse forbid_muscle_groups list is empty."""
    p = _plan(intensity="low", exercises=[_ex("Bench Press (Barbell)", None, "8")])
    with pytest.raises(GateViolation, match="rest-gated"):
        validate_plan(p, state=FORBID_CHEST_STATE, e1rm_ceilings=CEIL, conn=conn)


def test_muscle_rest_gate_allows_untouched_muscle(conn) -> None:
    """A different exercise whose primary muscle is NOT rest-gated still
    passes — this is the point of per-muscle over group-level locking."""
    p = _plan(intensity="low", exercises=[_ex("Face Pull", 69, "14")])
    assert validate_plan(p, state=FORBID_CHEST_STATE, e1rm_ceilings=CEIL, conn=conn) is True


def test_muscle_rest_gate_self_skips_without_conn() -> None:
    """Matches the #18/#21/#22 contract: without a live conn the per-muscle
    check can't look up primary muscles, so it self-skips rather than erroring."""
    p = _plan(intensity="low", exercises=[_ex("Bench Press (Barbell)", None, "8")])
    assert validate_plan(p, state=FORBID_CHEST_STATE, e1rm_ceilings=CEIL) is True


def test_muscle_rest_gate_blocks_hinge_via_individual_muscle() -> None:
    """The hinge guard must trigger from a per-muscle forbid on the posterior
    chain (hamstrings), not just from the coarse 'pull' group. Deliberately
    omits `conn` so the direct-target check (which WOULD also catch this,
    since RDL's primary muscle is hamstrings) self-skips — isolating that the
    hinge guard alone, reading state's forbid_muscles, blocks it. Mirrors
    test_rdl_still_rejected_under_pull_forbid's isolation technique."""
    p = _plan(intensity="moderate", exercises=[_ex("Romanian Deadlift (Dumbbell)", None, "8")])
    with pytest.raises(GateViolation, match="hinge"):
        validate_plan(p, state=FORBID_HAMSTRINGS_STATE, e1rm_ceilings=CEIL)


def test_muscle_override_unlocks_only_the_named_muscle(conn) -> None:
    """override_muscle_groups may name a fine-grained muscle directly."""
    p = _plan(intensity="low", exercises=[_ex("Bench Press (Barbell)", None, "8")])
    assert (
        validate_plan(
            p,
            state=FORBID_CHEST_STATE,
            e1rm_ceilings=CEIL,
            conn=conn,
            override_reason="deliberate light chest, feels great",
            override_muscle_groups=["chest"],
        )
        is True
    )


def test_muscle_override_does_not_unlock_hip_hinge() -> None:
    """The hinge guard stays non-overridable even via a muscle-level override."""
    p = _plan(intensity="moderate", exercises=[_ex("Romanian Deadlift (Dumbbell)", None, "8")])
    with pytest.raises(GateViolation, match="hinge"):
        validate_plan(
            p,
            state=FORBID_HAMSTRINGS_STATE,
            e1rm_ceilings=CEIL,
            override_reason="want some posterior work",
            override_muscle_groups=["hamstrings"],
        )


def test_group_override_also_unlocks_member_muscles(conn) -> None:
    """Overriding the coarse 'push' group must also clear a per-muscle forbid
    on any push-mapped muscle (chest) in one line, without naming it."""
    p = _plan(intensity="low", exercises=[_ex("Bench Press (Barbell)", None, "8")])
    assert (
        validate_plan(
            p,
            state=FORBID_CHEST_STATE,
            e1rm_ceilings=CEIL,
            conn=conn,
            override_reason="deliberate light push work",
            override_muscle_groups=["push"],
        )
        is True
    )


def test_override_reason_unused_when_plan_already_within_gate() -> None:
    """A reason present on a plan that's already within the true gate changes
    nothing — validate_plan just passes, same as with no reason at all."""
    p = _plan(intensity="low", exercises=[_ex("Face Pull", 75, "8")])
    assert validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL, override_reason="unused") is True


def test_deload_requires_low_rpe() -> None:
    p = _plan(intensity="moderate", target_rpe=9, exercises=[_ex("Face Pull", 40, "8")])
    with pytest.raises(GateViolation):
        validate_plan(p, state=DELOAD_STATE, e1rm_ceilings=CEIL)


# ── Load–RPE coherence (2026-07-23 remediation, HIGH days only) ─────────────
# Bench Press e1RM = 49kg (~108lb). At reps=8, RIR-adjusted Epley: RPE8 (2
# RIR) implies ~81.0lb; RPE6 (4 RIR) implies ~85.4lb-ish downward... the
# exact figures aren't the point — 50lb is far under BOTH, comfortably
# outside the 7.5% tolerance for a labeled RPE8 set.


def test_coherent_high_rpe_set_passes() -> None:
    p = _plan(
        intensity="high",
        exercises=[_ex("Bench Press (Barbell)", 81, "8", rpe_target=8, rest_seconds=180)],
    )
    assert validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL) is True


def test_rpe_label_incoherent_with_light_load_rejected() -> None:
    """A light load (50lb against a 108lb e1RM) labeled RPE 8 is nowhere near
    2 RIR — the coherence check must catch the mismatch, not just accept the
    label at face value."""
    p = _plan(
        intensity="high",
        exercises=[_ex("Bench Press (Barbell)", 50, "8", rpe_target=8, rest_seconds=180)],
    )
    with pytest.raises(GateViolation, match="labelled RPE 8"):
        validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL)


def test_coherence_now_enforced_on_moderate_day() -> None:
    """Coherence is enforced on EVERY non-rest, non-deload day (2026-07-26).

    This test previously asserted the opposite, and that scoping was correct
    while the ceiling was a fraction of e1RM with no RIR term: the two checks
    were then mathematically incompatible below a HIGH day (a moderate day
    permitted at most ~RPE 5.6, a low day permitted no stimulating load at all).
    Now that the ceiling is derived from the day's effort cap, any target at or
    below that cap is satisfiable, so the check applies everywhere — and it must,
    because "moderate day" was exactly where a decorative RPE label could hide.
    """
    p = _plan(
        intensity="low",
        exercises=[_ex("Bench Press (Barbell)", 50, "8", rpe_target=8, rest_seconds=180)],
    )
    state = {
        "gates": {
            "max_intensity": "moderate",
            "deload_required": False,
            "forbid_muscle_groups": [],
            "reasons": [],
        }
    }
    with pytest.raises(GateViolation, match="labelled RPE 8"):
        validate_plan(p, state=state, e1rm_ceilings=CEIL)


def test_coherence_skips_exercise_missing_rpe_target() -> None:
    """An exercise with no rpe_target of its own can't be checked for
    coherence — it self-skips rather than erroring."""
    ex = _ex("Bench Press (Barbell)", 50, "8", rest_seconds=180)
    del ex["rpe_target"]
    p = _plan(intensity="high", exercises=[ex])
    assert validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL) is True


# ── target_rpe absent from recommendation (bug: defaulted to 10, tripped deload gate) ──


def test_deload_passes_when_target_rpe_absent_and_exercise_rpEs_low() -> None:
    """Recommendation omits target_rpe; gate must derive from exercise rpe_targets (≤7).
    Deload days are exempt from the general target_rpe-required check (below) —
    they keep this narrower, already-tested derivation fallback instead."""
    p = _plan(
        intensity="low", target_rpe=_UNSET, exercises=[_ex("Face Pull", 30, "12", rpe_target=2)]
    )
    assert validate_plan(p, state=DELOAD_STATE, e1rm_ceilings=CEIL) is True


def test_deload_rejects_when_target_rpe_absent_and_exercise_rpes_high() -> None:
    """Recommendation omits target_rpe; derived max from exercise rpe_targets (>7) must reject."""
    p = _plan(
        intensity="low", target_rpe=_UNSET, exercises=[_ex("Face Pull", 30, "12", rpe_target=9)]
    )
    with pytest.raises(GateViolation, match="RPE"):
        validate_plan(p, state=DELOAD_STATE, e1rm_ceilings=CEIL)


# ── target_rpe required on every non-rest, non-deload plan ───────────────────


def test_target_rpe_required_on_normal_day() -> None:
    p = _plan(intensity="low", target_rpe=_UNSET, exercises=[_ex("Face Pull", 40, "8")])
    with pytest.raises(ValueError, match="target_rpe"):
        validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL)


def test_target_rpe_not_required_on_rest_day() -> None:
    """A rest-day recommendation (intensity='rest') is exempt, matching #17's
    session-budget exemption — there's no session to declare an effort for."""
    p = _plan(
        intensity="rest",
        target_rpe=_UNSET,
        exercises=[_ex("Walking", None, "10 min", rpe_target=None)],
    )
    assert validate_plan(p, state=HIGH_STATE, e1rm_ceilings=CEIL) is True


def test_target_rpe_not_required_without_state() -> None:
    """Schema-only validation (no state) doesn't enforce gate-level requirements."""
    p = _plan(intensity="low", target_rpe=_UNSET, exercises=[_ex("Face Pull", 40, "8")])
    assert validate_plan(p) is True


# --- #21 deterministic clinical contraindication cap -------------------------


def _clinical_conn(conditions=(), labs=()):
    conn = duckdb.connect(":memory:")
    conn.execute("CREATE TABLE conditions (name VARCHAR, status VARCHAR, valid_to DATE)")
    conn.execute(
        "CREATE TABLE labs (name VARCHAR, value DOUBLE, ref_high DOUBLE, collected_at DATE)"
    )
    for name, status in conditions:
        conn.execute("INSERT INTO conditions VALUES (?, ?, NULL)", [name, status])
    for name, value, ref_high in labs:
        conn.execute("INSERT INTO labs VALUES (?, ?, ?, current_date)", [name, value, ref_high])
    return conn


def test_clinical_cap_absolute_cardiac_forbids_all() -> None:
    cap, reason = _clinical_volume_cap(
        _clinical_conn(conditions=[("Acute coronary syndrome", None)])
    )
    assert cap == 0
    assert reason is not None


def test_clinical_cap_absolute_critical_potassium() -> None:
    cap, reason = _clinical_volume_cap(_clinical_conn(labs=[("Potassium", 6.4, 5.2)]))
    assert cap == 0
    assert reason is not None


def test_clinical_cap_relative_acute_illness() -> None:
    cap, reason = _clinical_volume_cap(_clinical_conn(conditions=[("Influenza A", None)]))
    assert cap == _RELATIVE_CLINICAL_CAP
    assert reason is not None


def test_clinical_cap_relative_anemia() -> None:
    cap, reason = _clinical_volume_cap(_clinical_conn(labs=[("Hemoglobin", 9.1, 17.5)]))
    assert cap == _RELATIVE_CLINICAL_CAP
    assert reason is not None


def test_clinical_cap_clear_when_healthy() -> None:
    cap, reason = _clinical_volume_cap(_clinical_conn(labs=[("Hemoglobin", 14.2, 17.5)]))
    assert cap is None
    assert reason is None


# ── #18 off-split guard vs. trainable-today (2026-07-23 remediation) ────────


def test_abs_on_gated_day_passes_off_split_check(conn) -> None:
    """Regression pin (verify-only — no code change expected): #18's
    off-split guard is WEEK-scoped (the union of muscles across every session
    in the split), not day-scoped. abs has a positive weekly target and is
    genuinely placed somewhere in the split by _session_split — training it
    on a day when push/pull are gated must NOT trip the off-split guard, even
    though abs sits on an "Upper" day-label. This is exactly the muscle the
    trainable-today projection (autoregulation.trainable_today) surfaces on a
    gated day; #18 must not then rebottle it."""
    from shc.training.autoregulation import MusclePrescription, Prescription

    rx = Prescription(
        week_start=date.today(),
        mesocycle_id="test",
        muscles=[
            MusclePrescription(
                muscle="abs",
                current_sets=0.0,
                target_sets=6,
                delta=6,
                action="add",
                reason="test",
            ),
        ],
        session_split=[
            {
                "session": "Upper-A",
                "weekday": "Tue",
                "region": "upper",
                "cap": 10,
                "credited_muscle_sets": 6,
                "muscles": [{"muscle": "abs", "sets": 6, "over_cap": False}],
            }
        ],
    )
    state = {
        "gates": {
            "max_intensity": "moderate",
            "deload_required": False,
            "forbid_muscle_groups": ["push", "pull"],
            "forbid_muscles": [],
            "reasons": ["Push/pull rest-gated"],
        }
    }
    p = _plan(intensity="moderate", exercises=[_ex("Crunch (Machine)", 40, "15")])
    assert validate_plan(p, state=state, conn=conn, prescription=rx) is True


def test_rep_range_enforced_rejects_out_of_band(conn) -> None:
    # Binding the sports-science layer: Seated Incline Curl is curated for 10–20 reps;
    # a 3-rep grinder defeats the lengthened-isolation stimulus → rejected.
    state = {"gates": {"max_intensity": "high", "forbid_muscle_groups": [], "reasons": []}}
    plan = _plan(intensity="moderate", exercises=[_ex("Seated Incline Curl (Dumbbell)", 30, "3")])
    with pytest.raises(GateViolation, match="evidence-based"):
        validate_plan(plan, state=state, conn=conn)


def test_rep_range_allows_in_band(conn) -> None:
    state = {"gates": {"max_intensity": "high", "forbid_muscle_groups": [], "reasons": []}}
    plan = _plan(intensity="moderate", exercises=[_ex("Seated Incline Curl (Dumbbell)", 30, "12")])
    validate_plan(plan, state=state, conn=conn)  # in-band → no rep violation


def test_rep_range_high_end_of_prescribed_range_rejected(conn) -> None:
    """Seated Incline Curl's window is 10-20 (+3 tolerance -> 23). A "20-25" prescription
    has an in-band LOW end (20) but its HIGH end (25) overshoots — must be caught
    on the range's high end, not just its first/low number."""
    state = {"gates": {"max_intensity": "high", "forbid_muscle_groups": [], "reasons": []}}
    plan = _plan(
        intensity="moderate", exercises=[_ex("Seated Incline Curl (Dumbbell)", 30, "20-25")]
    )
    with pytest.raises(GateViolation, match="evidence-based"):
        validate_plan(plan, state=state, conn=conn)


def test_load_ceiling_checked_against_high_end_of_rep_range() -> None:
    """A "6-8" prescription at 81lb passes the ceiling at 6 reps (~83.8lb with
    tolerance) but breaches it at 8 (~79.7lb): Face Pull e1RM 48kg, low day
    (RPE cap 7). The ceiling must be evaluated at the range's high end (the
    heaviest-implied demand the athlete may actually execute), not just the
    range's first number. Rep counts are kept under the 12-rep Epley cap, where
    reps still move the ceiling."""
    p = _plan(exercises=[_ex("Face Pull", 81, "6-8")])
    with pytest.raises(GateViolation, match="harder set than today allows"):
        validate_plan(p, state=LOW_STATE, e1rm_ceilings=CEIL)


# ── #23 emphasis lower bound (the symmetric partner to #22) ─────────────────
#
# Every other enforced check in validate_plan is an upper bound. These pin the
# one lower bound: an emphasis+ADD muscle, ungated, in a session that already
# trains its own group, may not silently get zero. The suppression tests matter
# at least as much as the firing ones — an over-firing validator blocks Rob from
# training at all, which is the worse failure.

_PULL_DAY = [
    {"name": "Lat Pulldown", "sets": 3, "reps": "10-12", "rest_seconds": 120, "notes": "n"},
    {"name": "Face Pull", "sets": 3, "reps": "10-12", "rest_seconds": 90, "notes": "n"},
]
_LEG_DAY = [
    {"name": "Leg Extension", "sets": 3, "reps": "10-12", "rest_seconds": 120, "notes": "n"},
    {"name": "Leg Press", "sets": 3, "reps": "10-12", "rest_seconds": 120, "notes": "n"},
]
_CLEAR_STATE = {
    "gates": {
        "max_intensity": "moderate",
        "deload_required": False,
        "forbid_muscle_groups": [],
        "forbid_muscles": [],
        "reasons": [],
    }
}


def _rx(muscle="biceps", *, emphasis=True, action="add", split=("lats", "rear_delts")):
    """Prescription with one emphasis+ADD muscle and a split covering the test day."""
    from shc.training.autoregulation import MusclePrescription, Prescription

    placed = sorted({muscle, *split})
    return Prescription(
        week_start=date.today(),
        mesocycle_id="test",
        muscles=[
            MusclePrescription(
                muscle=muscle,
                current_sets=1.0,
                target_sets=8,
                delta=2,
                action=action,
                reason="below MEV, lagging bring-up",
                emphasis=emphasis,
            )
        ],
        session_split=[
            {
                "session": "Upper-A",
                "weekday": "Tue",
                "region": "upper",
                "cap": 10,
                "credited_muscle_sets": len(placed),
                "muscles": [{"muscle": m, "sets": 4, "over_cap": False} for m in placed],
            }
        ],
    )


def test_emphasis_add_muscle_skipped_on_its_own_day_is_rejected(conn) -> None:
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    with pytest.raises(GateViolation, match="biceps is an EMPHASIS muscle"):
        validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx())


def test_emphasis_lower_bound_fires_for_glutes_on_a_leg_day(conn) -> None:
    p = _plan(intensity="moderate", exercises=_LEG_DAY)
    with pytest.raises(GateViolation, match="glutes is an EMPHASIS muscle"):
        validate_plan(
            p, state=_CLEAR_STATE, conn=conn, prescription=_rx("glutes", split=("quads",))
        )


def test_emphasis_lower_bound_satisfied_by_one_direct_set(conn) -> None:
    p = _plan(
        intensity="moderate",
        exercises=[
            *_PULL_DAY,
            {
                "name": "Bicep Curl (Dumbbell)",
                "sets": 2,
                "reps": "10-12",
                "rest_seconds": 90,
                "notes": "n",
            },
        ],
    )
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx()) is True


def test_emphasis_lower_bound_counts_secondary_credit_as_trained(conn) -> None:
    # "Literally zero" means zero. Cable Row credits biceps as a secondary —
    # thin, but it is not absence, and this check is about absence only. The
    # session still clears the pull-day threshold (6 primary-credited sets), so
    # only the secondary credit can be what saves it.
    p = _plan(
        intensity="moderate",
        exercises=[
            {"name": "Cable Row", "sets": 3, "reps": "10-12", "rest_seconds": 120, "notes": "n"},
            {"name": "Lat Pulldown", "sets": 3, "reps": "10-12", "rest_seconds": 120, "notes": "n"},
        ],
    )
    rx = _rx(split=("mid_back", "traps", "lats"))
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=rx) is True


def test_emphasis_lower_bound_silent_on_a_sub_meaningful_group_dose(conn) -> None:
    # One 3-set pull accessory on a push day is not a pull day. Mirrors
    # invariant 8: a sub-meaningful dose never locks a muscle out, so it must
    # not obligate one either.
    p = _plan(
        intensity="moderate",
        exercises=[
            {"name": "Face Pull", "sets": 3, "reps": "12-15", "rest_seconds": 90, "notes": "n"}
        ],
    )
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx()) is True


def test_emphasis_lower_bound_self_skips_without_conn() -> None:
    # Matches the #18/#21/#22 contract: no live conn, no data-backed check.
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert validate_plan(p, state=_CLEAR_STATE, prescription=_rx()) is True


def test_emphasis_lower_bound_silent_on_the_wrong_kind_of_day(conn) -> None:
    # An upper day owes nothing to glutes — the session isn't a leg session.
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    rx = _rx("glutes", split=("lats", "rear_delts"))
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=rx) is True


def test_emphasis_lower_bound_silent_when_the_muscle_is_rest_gated(conn) -> None:
    state = {
        "gates": {
            "max_intensity": "moderate",
            "deload_required": False,
            "forbid_muscle_groups": [],
            "forbid_muscles": ["biceps"],
            "reasons": ["biceps 1d ago (6 sets) — needs ≥2d rest"],
        }
    }
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert validate_plan(p, state=state, conn=conn, prescription=_rx()) is True


def test_emphasis_lower_bound_silent_on_a_deload_day(conn) -> None:
    state = {
        "gates": {
            "max_intensity": "moderate",
            "deload_required": True,
            "forbid_muscle_groups": [],
            "forbid_muscles": [],
            "reasons": ["deload week"],
        }
    }
    p = _plan(intensity="low", target_rpe=6, exercises=_PULL_DAY)
    assert validate_plan(p, state=state, conn=conn, prescription=_rx()) is True


def test_emphasis_lower_bound_silent_on_a_rest_day(conn) -> None:
    p = _plan(intensity="rest", target_rpe=_UNSET, exercises=_PULL_DAY)
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx()) is True


def test_emphasis_lower_bound_yields_to_an_explicit_override(conn) -> None:
    # Invariant 10: under-training must be REACHABLE — by stated intent, and
    # only by stated intent.
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert (
        validate_plan(
            p,
            state=_CLEAR_STATE,
            conn=conn,
            prescription=_rx(),
            override_reason="arms trashed from yesterday's pickleball; skipping curls today",
        )
        is True
    )


def test_emphasis_lower_bound_silent_when_the_split_never_placed_the_muscle(conn) -> None:
    rx = _rx()
    rx.session_split[0]["muscles"] = [
        m for m in rx.session_split[0]["muscles"] if m["muscle"] != "biceps"
    ]
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=rx) is True


def test_emphasis_lower_bound_ignores_a_non_emphasis_add(conn) -> None:
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx(emphasis=False)) is True


def test_emphasis_lower_bound_ignores_a_held_emphasis_muscle(conn) -> None:
    p = _plan(intensity="moderate", exercises=_PULL_DAY)
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_rx(action="hold")) is True


def test_clinical_cap_db_error_fails_visible_not_silent() -> None:
    # Fail-visible hardening: a crashed contraindication query must NOT look like
    # "all clear" (cap=None, reason=None). It returns a reason so the caller
    # degrades conservatively and Rob sees why, instead of getting full intensity.
    conn = _clinical_conn()
    conn.execute("DROP TABLE conditions")  # force the conditions query to error
    cap, reason = _clinical_volume_cap(conn)
    assert cap is None
    assert reason is not None
    assert "failed" in reason.lower()


def test_unloggable_exercise_rejected(conn) -> None:
    """#24: the planner was TOLD to use Hevy names verbatim but nothing enforced it.

    A movement outside the catalog cannot be logged, so it is invisible to e1RM,
    plateau detection and volume crediting — the plan silently stops feeding the
    engine. The curated catalog itself carried such names, so the instruction and
    the exercise menu actively contradicted each other.
    """
    conn.execute(
        "INSERT INTO hevy_exercise_templates (id, title, primary_muscle_group) "
        "VALUES ('t1', 'Cable Crunch', 'abs')"
    )
    state = {"gates": {"max_intensity": "high", "forbid_muscle_groups": [], "reasons": []}}
    plan = _plan(intensity="moderate", exercises=[_ex("Sorcerer's Curl (Imaginary)", 30, "12")])
    with pytest.raises(GateViolation, match="not in the Hevy catalog"):
        validate_plan(plan, state=state, conn=conn)


def test_loggable_exercise_passes_the_catalog_check(conn) -> None:
    """The catalog gate itself must not fire for a name that IS in the catalog.

    Asserted narrowly: other validators (split coverage, rep windows) have their
    own fixtures and are not what this test is pinning.
    """
    conn.execute(
        "INSERT INTO hevy_exercise_templates (id, title, primary_muscle_group) "
        "VALUES ('t1', 'Cable Crunch', 'abs')"
    )
    state = {"gates": {"max_intensity": "high", "forbid_muscle_groups": [], "reasons": []}}
    plan = _plan(intensity="moderate", exercises=[_ex("Cable Crunch", 30, "12")])
    try:
        validate_plan(plan, state=state, conn=conn)
    except GateViolation as exc:
        assert "not in the Hevy catalog" not in str(exc)


# --- validator #22 counts DIRECT sets, never secondary credit -----------------
#
# Regression for 2026-09-04: `target_sets` is derived from a FLOOR (MEV, or MV on
# the maintain tier). Counting a compound's secondary credit against it turned
# that floor into a ceiling, and the muscle got locked out of the direct work the
# prescription was asking for — at 1:1 synergist credit a 2-set chest press eats
# triceps' entire MV=2 allowance. Measured effect: side_delts, rear_delts, traps,
# mid_back and triceps each sat at 0.0 actual sets for 20-27 days while every
# week's prescription duly asked for 2.


def _maintain_rx(muscle="triceps", target=2):
    """Prescription holding one maintain-tier muscle at MV, with a split that places it."""
    from shc.training.autoregulation import MusclePrescription, Prescription

    return Prescription(
        week_start=date.today(),
        mesocycle_id="test",
        muscles=[
            MusclePrescription(
                muscle=muscle,
                current_sets=0.0,
                target_sets=target,
                delta=target,
                action="add",
                reason="maintenance tier, below MV → top up to hold size",
                emphasis=False,
                tier="maintain",
            )
        ],
        session_split=[
            {
                "session": "Upper-A",
                "weekday": "Tue",
                "region": "upper",
                "cap": 10,
                "credited_muscle_sets": 2,
                "muscles": [
                    {"muscle": "chest", "sets": 2, "over_cap": False},
                    {"muscle": muscle, "sets": target, "over_cap": False},
                ],
            }
        ],
    )


def test_secondary_credit_cannot_lock_a_muscle_out_of_its_direct_work(conn) -> None:
    """A press's secondary triceps credit must not block the direct triceps sets.

    2 press sets credit triceps 2.0 at the 1:1 synergist rate; 2 direct sets take
    the credited total to 4.0 against a target of 2. That combined total used to
    trip the cap, which is precisely backwards — the target IS the direct-work
    floor the direct sets are there to satisfy.
    """
    p = _plan(
        intensity="moderate",
        exercises=[
            _ex("Hammerstrength Decline Chest Press", 180, "8"),
            _ex("Overhead Triceps Extension (Cable)", 90, "12"),
        ],
    )
    for block in p["blocks"]:
        for ex in block["exercises"]:
            ex["sets"] = 2
    assert validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_maintain_rx()) is True


def test_direct_inflation_of_a_held_muscle_is_still_rejected(conn) -> None:
    """The cap still binds on what it exists to catch: real direct over-volume."""
    p = _plan(
        intensity="moderate",
        exercises=[_ex("Overhead Triceps Extension (Cable)", 90, "12")],
    )
    p["blocks"][0]["exercises"][0]["sets"] = 6
    with pytest.raises(GateViolation, match="6.0 DIRECT sets for triceps"):
        validate_plan(p, state=_CLEAR_STATE, conn=conn, prescription=_maintain_rx())


# ── #17: session size is the sets he finishes ───────────────────────────────


def test_session_set_cap_counts_one_arm_sets_in_full() -> None:
    """Each arm's set takes a full set of session time, so the cap counts it as one
    (the weekly muscle count still halves it, invariant 27)."""
    from shc.training.mesocycle import SESSION_SET_TARGET

    bilateral = [_ex(f"Lift {i}", 50, "8") for i in range(5)] + [_ex("Face Pull", 75, "8")]
    over = _plan(exercises=bilateral)  # 18 sets
    assert SESSION_SET_TARGET < 18
    with pytest.raises(GateViolation, match="set cap"):
        validate_plan(over)

    curls = [
        {**_ex("Single Arm Dumbbell Curl (Right)", 30, "10"), "sets": 7},
        {**_ex("Single Arm Dumbbell Curl (Left)", 30, "10"), "sets": 4},
    ]
    # 11 one-arm sets + 9 others = 20, over the cap; it passed when they counted 5.5.
    with pytest.raises(GateViolation, match="set cap"):
        validate_plan(_plan(exercises=[_ex(f"Lift {i}", 50, "8") for i in range(3)] + curls))
    # 11 + 3 others = 14 fits.
    assert validate_plan(_plan(exercises=[_ex("Lift 0", 50, "8")] + curls))


# ── Holes found by the 2026-12-05 adversarial review ─────────────────────────


def test_rest_label_does_not_exempt_hard_work() -> None:
    """'rest' skips target_rpe, #23 and #26, so a 42-set RPE 10 plan passed by
    calling itself rest on a HIGH day."""
    hard = [_ex("Face Pull", None, "12", rpe_target=10)]
    with pytest.raises(GateViolation, match="labelled 'rest'"):
        validate_plan(_plan(intensity="rest", target_rpe=_UNSET, exercises=hard), state=HIGH_STATE)


def test_rest_plan_still_meets_the_session_cap() -> None:
    easy = [dict(_ex(f"Walking {i}", None, "5 min", rpe_target=None), sets=4) for i in range(5)]
    with pytest.raises(GateViolation, match="16-set cap"):
        validate_plan(_plan(intensity="rest", target_rpe=_UNSET, exercises=easy), state=HIGH_STATE)


@pytest.mark.parametrize(
    "warmup",
    [
        "jog",
        [{"name": "Bench Press (Barbell)", "sets": 2, "reps": "5", "weight_lbs": 405}],
        [{"name": "Face Pull", "sets": 2, "reps": "12", "rpe_target": 9}],
        [{"name": "Treadmill", "sets": 40, "reps": "1 min"}],
        [{"sets": 1, "reps": 5}],
    ],
)
def test_warmup_cannot_carry_work_the_gates_skip(warmup) -> None:
    p = _plan(exercises=[_ex("Face Pull", 40, "12")])
    p["warmup"] = warmup
    with pytest.raises(ValueError, match="warmup"):
        validate_plan(p)


@pytest.mark.parametrize("weight", [float("nan"), float("inf"), 1e9])
def test_non_finite_or_absurd_weight_is_rejected(weight) -> None:
    with pytest.raises(ValueError, match="weight_lbs"):
        validate_plan(_plan(exercises=[_ex("Face Pull", weight, "12")]))


@pytest.mark.parametrize("minutes", [float("nan"), "300"])
def test_duration_must_be_a_real_number(minutes) -> None:
    """NaN fails every comparison and a string skipped the check, so both
    slipped past the ~1h session window."""
    p = _plan(exercises=[_ex("Face Pull", 40, "12")])
    p["recommendation"]["estimated_duration_min"] = minutes
    with pytest.raises(ValueError, match="estimated_duration_min"):
        validate_plan(p, state=LOW_STATE)


@pytest.mark.parametrize(
    "name",
    [
        "Kettlebell Swing",
        "Back Extensions",
        "Back Extension (Hyperextension)",
        "Reverse Hyperextension",
        "Rack Pull",
        "Cable Pull Through",
    ],
)
def test_every_posterior_chain_hinge_is_blocked_when_hamstrings_rest(name) -> None:
    """Invariant 4 names these as hinges; the guard listed only the deadlift family."""
    state = {"gates": {**HIGH_STATE["gates"], "forbid_muscles": ["hamstrings"]}}
    with pytest.raises(GateViolation, match="hip-hinge"):
        validate_plan(_plan(intensity="high", exercises=[_ex(name, None, "10")]), state=state)
