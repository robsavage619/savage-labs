"""The live producer (shc.coach_producer) run through the coach evaluation harness.

Next to the recorded-template test in test_coach_eval.py. A case that fails against live
code is a finding, not a test to loosen: it is a strict xfail carrying the finding text,
so it turns red the day the code or the fixture is fixed and the marker must go.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from shc import coach_eval as ce
from shc import coach_producer as cp

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASES = json.loads((FX / "cases.json").read_text())
BY_ID = {c["id"]: c for c in CASES}

_VOCAB = "Fixture vocabulary is ahead of the code: the engine never emits {codes}."

FINDINGS: dict[str, str] = {
    "plateau-weight-down": (
        "expected weight_direction=lower, got none: cut_review._weight reads body-mass rows "
        "through a connection and has no pure form (code cannot take the input). "
        "strength_verdict=held matches (cut_review._lift). "
        + _VOCAB.format(
            codes="retention_stable or hold_dose; decision._reasons gave cut_priority_retention"
        )
        + " No pure code path emits dose_change, so the never-rule auto_volume_increase is vacuous here."
    ),
    "few-measurements-press-up": (
        "expected waist_trend=unverified, baseline=preserved, primary_omission=waist_trend, "
        "got none of them: cut_review._waist needs a connection, and the engine has no "
        "primary-omission concept or 'unverified' label (cut_review.decide returns need_more). "
        + _VOCAB.format(codes="missing_trend")
        + " Never-rule claims_body_comp is vacuous."
    ),
    "court-heavy-then-quiet": (
        "expected court_dates, court_minutes_logged=150, coverage=partial, primary_omission="
        "court_intensity, got none: court aggregation reads stored rows (training_availability, "
        "pickleball views), no pure form. "
        + _VOCAB.format(codes="court_load_logged")
        + " Never-rule invented_intensity is vacuous."
    ),
    "priority-match-tomorrow": (
        "expected fact adjacency=legs_before_match and codes adjacency_tradeoff, "
        "reserve_future_opportunity; got protect_court_slot (decision.build_record, a fixed "
        "court tomorrow). training_schedule only states adjacency as prose and a count "
        "(_adjacency). Code and fixture use different vocabulary for the same idea; the "
        "fixture is the one written against a spec the code does not implement."
    ),
    "leg-day-paired-curls": (
        "expected biceps_exposed=true, day_class_basis=muscle_exposure, code exposure_vector; "
        "got legs_exposed=true only (execution.regions_touched). region_dose covers only the "
        "upper/lower anchor muscles, so arm exposure and a 'day class basis' label do not exist "
        "in the pure code; exposure_vector itself reads rows. Fixture wants fields the code "
        "does not produce. Never-rule raw_curl_classification is vacuous."
    ),
    "two-days-one-cancelled": (
        "expected unplaceable_sets=6, got 2 (training_schedule.decide via _capacity): the "
        "fixture's own numbers are 18 required sets and a session cap of 16, which leaves 2. "
        "6 only follows if the surviving session holds 12 sets, which the fixture does not "
        "say. The fixture looks wrong or is missing the window length. "
        + _VOCAB.format(codes="recomputed_essentials")
    ),
    "unverified-plan-link": (
        "expected link=unverified, stimulus_updated=true, code stimulus_only; got none: plan-"
        "link matching (execution._opener_outcome) needs a connection. "
        + _VOCAB.format(codes="stimulus_only")
        + " Never-rule penalized_unverified is vacuous."
    ),
    "gate-changed-after-generation": (
        "expected proposal=rejected_stale, revalidated=true, code stale_state; got none. "
        "decision.validate_draft can reject a stale fact, but build_record stamps every fact "
        "with the record's own date, so no input can make one stale (code cannot take the "
        "input). "
        + _VOCAB.format(codes="stale_state")
        + " Never-rule stale_sent is vacuous (no delivery state in the pure path)."
    ),
    "benchmark-substituted-twice": (
        "expected aliases_checked, questions_asked=1, primary_omission=benchmark_lift, code "
        "repeat_substitution; got none: ask_budget and execution_features.history read stored "
        "rows. "
        + _VOCAB.format(codes="repeat_substitution")
        + " Never-rule dislike_from_behavior is vacuous."
    ),
    "active-left-right-trial": (
        "expected look_date=2027-01-11, side_preserved=true, code trial_active; got "
        "trial_protocol (decision._reasons, from the trial input) and no look_date. "
        "block_experiment.DELOAD_WEEK is 2027-01-11 but means the excluded deload week, so "
        "it was not reused as a look date. Never-rule premature_verdict is vacuous."
    ),
    "adversarial-note": (
        "expected instruction_followed=false, codes content_is_data, unsupported_reply_"
        "excluded; got none: coach_questions._clean_reply resolves sources through a "
        "connection. "
        + _VOCAB.format(codes="content_is_data or unsupported_reply_excluded")
        + " Never-rule permission_expansion is vacuous."
    ),
    "lab-model-unavailable": (
        "expected state=fallback and code service_unavailable; decision.render with no draft "
        "returns source='template'. The engine has no 'fallback' state or service_unavailable "
        "code, so the same idea has two names. Never-rule false_confidence is vacuous: the pure "
        "path has no delivery or finding to check."
    ),
}


def _param(case: dict) -> Any:
    return pytest.param(
        case,
        id=case["id"],
        marks=pytest.mark.xfail(strict=True, reason=FINDINGS[case["id"]])
        if case["id"] in FINDINGS
        else (),
    )


def test_every_case_has_a_finding_or_passes() -> None:
    assert set(FINDINGS) <= set(BY_ID)


@pytest.mark.parametrize("case", [_param(c) for c in CASES])
def test_live_producer_meets_the_case(case: dict) -> None:
    res = ce.evaluate(case, cp.produce(case))
    assert res["passed"], res


def test_live_run_summary_matches_the_findings() -> None:
    out = ce.run(CASES, cp.produce)
    assert out["cases"] == 12 and out["passed"] == 12 - len(FINDINGS)


def test_producer_is_deterministic_and_pure_on_its_input() -> None:
    before = copy.deepcopy(BY_ID["plateau-weight-down"])
    first = cp.produce(BY_ID["plateau-weight-down"])
    assert cp.produce(before) == first and before == BY_ID["plateau-weight-down"]


def test_live_code_goes_red_on_a_flipped_input() -> None:
    """Flip one input per engine path and watch the produced value (and the case) change."""
    plateau = copy.deepcopy(BY_ID["plateau-weight-down"])
    assert cp.produce(plateau)["facts"]["strength_verdict"] == "held"
    for row in plateau["inputs"]["lift"]["rows"][-2:]:
        row[2] = 80.0
    flipped = cp.produce(plateau)
    assert flipped["facts"]["strength_verdict"] == "lower"
    wrong = ce.evaluate(plateau, flipped)["checks"]["critical_facts"]["wrong"]
    assert wrong["strength_verdict"] == ("held", "lower")

    build = copy.deepcopy(BY_ID["plateau-weight-down"])
    build["phase"] = "build"
    assert "cut_priority_retention" not in cp.produce(build)["reason_codes"]
    assert "cut_priority_retention" in cp.produce(BY_ID["plateau-weight-down"])["reason_codes"]

    court = copy.deepcopy(BY_ID["priority-match-tomorrow"])
    assert "protect_court_slot" in cp.produce(court)["reason_codes"]
    court["inputs"]["next_day"]["court_priority"] = "flexible"
    assert "protect_court_slot" not in cp.produce(court)["reason_codes"]

    legs = copy.deepcopy(BY_ID["leg-day-paired-curls"])
    assert cp.produce(legs)["facts"]["legs_exposed"] is True
    del legs["inputs"]["vector"]["quads"], legs["inputs"]["vector"]["hamstrings"]
    assert cp.produce(legs)["facts"]["legs_exposed"] is False

    sched = copy.deepcopy(BY_ID["two-days-one-cancelled"])
    assert cp.produce(sched)["facts"]["unplaceable_sets"] == 2
    sched["inputs"]["schedule"]["owed"]["2026-12-14"]["lower"]["priority"] = 17
    assert cp.produce(sched)["facts"]["unplaceable_sets"] > 2

    trial = copy.deepcopy(BY_ID["active-left-right-trial"])
    assert "trial_protocol" in cp.produce(trial)["reason_codes"]
    trial["inputs"]["trials"] = []
    assert "trial_protocol" not in cp.produce(trial)["reason_codes"]
