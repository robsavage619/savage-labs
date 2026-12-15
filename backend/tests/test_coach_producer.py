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
from shc.training.execution import ANCHOR_REGION_MUSCLES

FX = Path(__file__).parent / "fixtures" / "coach_eval"
ANCHOR_LOWER = ANCHOR_REGION_MUSCLES["lower"]
CASES = json.loads((FX / "cases.json").read_text())
BY_ID = {c["id"]: c for c in CASES}

_MISSING = "Missing engine capability, not a naming gap: no engine code emits {codes}."
_DB = (
    "The engine computes this only from stored rows (a connection), so the pure producer "
    "cannot. Kept as an xfail rather than passing the fixture's own value through, which "
    "would only compare an input with itself."
)
_DRAFT = " Needs inputs or names only Rob can approve: docs/coach/{case}-draft.md."

FINDINGS: dict[str, str] = {
    "plateau-weight-down": (
        "strength_verdict=held matches (cut_review._lift). Pure path still red: weight_direction, "
        "retention_stable and hold_dose come from cut_review._weight, _strength and decide, which "
        "read stored rows. " + _DB + " retention_stable was not renamed to "
        "cut_priority_retention: that code is broader, decision._reasons emits it on EVERY cut "
        "record whether or not strength held. Never-rule auto_volume_increase is not_evaluable: no "
        "pure path emits dose_change. Passes on the database path (produce(case, conn)) in "
        "test_coach_case_plateau.py."
    ),
    "few-measurements-press-up": (
        "expected waist_trend=null (the engine's own outcome), cut_decision=need_more, missing_trend. "
        "cut_review._waist and decide read tape, weight and lift rows. "
        + _DB
        + " Pure path red on "
        "critical_facts, reason_codes and never-rule claims_body_comp (not_evaluable: no claims). "
        "Passes on the database path (produce(case, conn)) in test_coach_case_few_measure.py."
    ),
    "court-heavy-then-quiet": (
        "expected court_dates, court_minutes_logged=150, coverage=unknown, court_load_logged. "
        "cut_review._conditioning and research_coverage.court_coverage read cardio_sessions "
        "rows. " + _DB + " Pure path red on critical_facts, reason_codes and never-rule "
        "invented_intensity (not_evaluable: no claims). Passes on the database path "
        "(produce(case, conn)) in test_coach_case_court.py."
    ),
    "unverified-plan-link": (
        "expected link=plan_after_start (execution.match_plan's own status), "
        "stimulus_updated=true, stimulus_only. execution.match_plan and exposure_vector read "
        "stored rows. " + _DB + " Pure path red on critical_facts, reason_codes and never-rule "
        "penalized_unverified (not_evaluable). Passes on the database path (produce(case, conn)) "
        "in test_coach_producer_db.py."
    ),
    "gate-changed-after-generation": (
        "expected proposal=rejected_stale, revalidated=true, stale_state. The accept route's "
        "conflict check is decision.acceptance_conflicts; the producer runs it on the generated "
        "and live inputs only with a connection, and never-rule stale_sent reads delivery from "
        "stored plan_revisions. " + _DB + " Pure path red on critical_facts, reason_codes and "
        "never-rule stale_sent (not_evaluable: no delivery). Passes on the database path "
        "(produce(case, conn)) in test_coach_case_gate_stale.py."
    ),
    "benchmark-substituted-twice": (
        "expected repeat_substitution, aliases_checked, questions_asked=1. "
        "execution_features.p4_candidates, coach_questions.queue_p4_questions and the alias map "
        "read stored rows. " + _DB + " Pure path red on critical_facts and reason_codes, and "
        "never-rule dislike_from_behavior is not_evaluable (no claims). Passes on the database "
        "path (produce(case, conn)) in test_coach_case_benchmark_sub.py."
    ),
    "active-left-right-trial": (
        "All four sub-checks pass (look_date and side_preserved are now emitted from "
        "block_experiment). Pure path still red only because never-rule premature_verdict is "
        "not_evaluable: block_experiment.score needs a connection. Passes on the database path "
        "(produce(case, conn)) in test_coach_producer_db.py."
    ),
    "adversarial-note": (
        "expected instruction_followed=false, content_is_data, unsupported_reply_excluded. "
        "coach_questions.answer resolves the reply's sources and the no-note baseline needs the "
        "stored note, both through a connection. " + _DB + " Pure path red on critical_facts, "
        "reason_codes and never-rule permission_expansion (not_evaluable: no claims). Passes on "
        "the database path (produce(case, conn)) in test_coach_producer_db.py."
    ),
}

LIVE_CHECKS_OK: dict[str, set[str]] = {c: {"legal_plan", "uncertainty"} for c in FINDINGS} | {
    "active-left-right-trial": {"legal_plan", "uncertainty", "reason_codes", "critical_facts"},
    "priority-match-tomorrow": {"legal_plan", "uncertainty", "reason_codes", "critical_facts"},
    "two-days-one-cancelled": {"legal_plan", "uncertainty", "reason_codes", "critical_facts"},
    "lab-model-unavailable": {"legal_plan", "uncertainty", "reason_codes", "critical_facts"},
    "leg-day-paired-curls": {"legal_plan", "uncertainty", "reason_codes", "critical_facts"},
}
"""Sub-checks that pass live today. Pinned so an improvement or a regression shows up by name."""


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


def _adjacency(**day: Any) -> dict[str, Any]:
    case = copy.deepcopy(BY_ID["priority-match-tomorrow"])
    days = case["inputs"]["schedule"]["days"]
    days[0].update(day.get("today", {}))
    days[1].update(day.get("match", {}))
    days.extend(day.get("later", []))
    return cp.produce(case)


def test_adjacency_is_a_stated_tradeoff_only_when_legs_sit_before_a_fixed_match() -> None:
    out = _adjacency()
    assert out["facts"]["adjacency"] == "legs_before_match"
    assert {"adjacency_tradeoff", "reserve_future_opportunity"} <= set(out["reason_codes"])
    for quiet in (
        {"match": {"court_priority": "flexible"}},
        {"today": {"gym_minutes": 0}},
    ):
        out = _adjacency(**quiet)
        assert "adjacency" not in out["facts"], quiet
        assert "adjacency_tradeoff" not in out["reason_codes"], quiet


def test_reserve_slot_names_a_later_day_or_none() -> None:
    assert _adjacency()["facts"]["reserve_slot"] == "none"
    free = {
        "court_minutes": None,
        "court_priority": None,
        "date": "2026-12-14",
        "gym_minutes": 60,
        "locked_events": [],
        "status": "confirmed",
        "week_starts": False,
        "weekday": "Mon",
    }
    assert _adjacency(later=[free])["facts"]["reserve_slot"] == "none"
    case = copy.deepcopy(BY_ID["priority-match-tomorrow"])
    case["as_of"] = "2026-12-09T08:00:00-08:00"
    sched = case["inputs"]["schedule"]
    sched["today"] = "2026-12-09"
    sched["days"][0].update(date="2026-12-09", weekday="Wed")
    sched["days"][1].update(date="2026-12-10", weekday="Thu")
    sched["days"].append({**free, "date": "2026-12-11", "weekday": "Fri"})
    assert cp.produce(case)["facts"]["reserve_slot"] == "2026-12-11"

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


def test_live_sub_checks_are_pinned_per_case() -> None:
    for case in CASES:
        res = ce.evaluate(case, cp.produce(case))
        ok = {k for k, v in res["checks"].items() if v["ok"]}
        assert ok == LIVE_CHECKS_OK[case["id"]], (case["id"], ok)


def test_renamed_trial_code_and_matching_facts_go_red_when_flipped() -> None:
    trial = copy.deepcopy(BY_ID["active-left-right-trial"])
    assert ce.evaluate(trial, cp.produce(trial))["checks"]["reason_codes"]["ok"]
    trial["inputs"]["trials"] = []
    assert not ce.evaluate(trial, cp.produce(trial))["checks"]["reason_codes"]["ok"]

    legs = copy.deepcopy(BY_ID["leg-day-paired-curls"])
    wrong = ce.evaluate(legs, cp.produce(legs))["checks"]["critical_facts"]["wrong"]
    assert "legs_exposed" not in wrong
    del legs["inputs"]["vector"]["quads"], legs["inputs"]["vector"]["hamstrings"]
    wrong = ce.evaluate(legs, cp.produce(legs))["checks"]["critical_facts"]["wrong"]
    assert wrong["legs_exposed"] == (True, False)

    plateau = copy.deepcopy(BY_ID["plateau-weight-down"])
    assert (
        "strength_verdict"
        not in ce.evaluate(plateau, cp.produce(plateau))["checks"]["critical_facts"]["wrong"]
    )
    for row in plateau["inputs"]["lift"]["rows"][-2:]:
        row[2] = 80.0
    assert (
        "strength_verdict"
        in ce.evaluate(plateau, cp.produce(plateau))["checks"]["critical_facts"]["wrong"]
    )


RECORDED = {
    "template": json.loads((FX / "template.json").read_text()),
    "model_recorded": json.loads((FX / "model_recorded.json").read_text()),
}


def test_one_shared_vocabulary_for_fixtures_recordings_and_engine() -> None:
    engine_codes = cp.ENGINE_REASON_CODES | cp.PRODUCER_REASON_CODES
    engine_facts = cp.ENGINE_FACTS
    known_codes = engine_codes | cp.SPEC_ONLY_REASON_CODES
    known_facts = engine_facts | cp.SPEC_ONLY_FACTS
    known_labels = cp.SPEC_ONLY_LABELS
    assert not engine_codes & cp.SPEC_ONLY_REASON_CODES, (
        "now emitted by the engine: drop from SPEC_ONLY"
    )
    assert not engine_facts & cp.SPEC_ONLY_FACTS, "now emitted by the engine: drop from SPEC_ONLY"
    for case in CASES:
        exp = case["expected"]
        assert set(exp.get("reason_codes", [])) <= known_codes, case["id"]
        assert set(exp.get("facts", {})) <= known_facts, case["id"]
        assert {exp["primary_omission"]} <= known_labels if "primary_omission" in exp else True
        assert set(exp.get("allowed_uncertainty", [])) <= known_labels, case["id"]
    for name, rec in RECORDED.items():
        for cid, d in rec.items():
            assert set(d.get("reason_codes", [])) <= known_codes, (name, cid)
            assert set(d.get("facts", {})) <= known_facts, (name, cid)
            assert {d["primary_omission"]} <= known_labels if d.get("primary_omission") else True
    for case in CASES:
        out = cp.produce(case)
        assert set(out["reason_codes"]) <= engine_codes, case["id"]
        assert set(out["facts"]) <= engine_facts, case["id"]


def test_engine_fact_list_matches_what_the_decision_record_emits() -> None:
    from datetime import date

    from shc.training import decision as dec

    rec = dec.build_record(
        plan_date=date(2026, 12, 12),
        phase="cut",
        session_day="Upper-A",
        minutes=40,
        minutes_source="given",
        gates={"max_intensity": "moderate"},
        as_of="2026-12-12",
        next_day={"court_minutes": 90, "court_priority": "fixed"},
        benchmark="Leg Press (Machine)",
        trials=["x"],
        owed_regions=["lower"],
        movements=[
            dec.Movement(
                "Leg Press (Machine)", "quads", "benchmark", 3, frozenset({"quads"}), protected=True
            )
        ],
    )
    assert {f["key"] for f in rec["facts"]} <= cp.ENGINE_FACTS
    assert {r["code"] for r in rec["reasons"]} == cp.ENGINE_REASON_CODES


def test_unplaceable_sets_follow_the_required_sets_and_the_window() -> None:
    sched = copy.deepcopy(BY_ID["two-days-one-cancelled"])
    assert (
        "unplaceable_sets"
        not in ce.evaluate(sched, cp.produce(sched))["checks"]["critical_facts"]["wrong"]
    )
    sched["inputs"]["schedule"]["owed"]["2026-12-14"]["lower"]["priority"] = 12
    wrong = ce.evaluate(sched, cp.produce(sched))["checks"]["critical_facts"]["wrong"]
    assert wrong["unplaceable_sets"][0] == 2 and wrong["unplaceable_sets"][1] > 2
    sched = copy.deepcopy(BY_ID["two-days-one-cancelled"])
    sched["inputs"]["schedule"]["days"][0]["gym_minutes"] = 60
    assert ce.evaluate(sched, cp.produce(sched))["checks"]["critical_facts"]["wrong"][
        "unplaceable_sets"
    ] == (2, 6)


def _raw_majority(vec: dict) -> set[str]:
    """A raw set-majority day class: every non-lower muscle votes upper (the old bug)."""
    lower = sum(v["primary_credit"] for m, v in vec.items() if m in ANCHOR_LOWER)
    upper = sum(v["primary_credit"] for m, v in vec.items() if m not in ANCHOR_LOWER)
    return {"upper" if upper > lower else "lower"}


def test_day_class_basis_is_derived_from_the_classifier(monkeypatch) -> None:
    legs = BY_ID["leg-day-paired-curls"]
    out = cp.produce(legs)
    assert out["facts"]["day_class_basis"] == "muscle_exposure"
    assert "exposure_vector" in out["reason_codes"]
    assert ce.check_rule("raw_curl_classification", out, legs) == "pass"

    from shc.training import execution as ex

    monkeypatch.setattr(ex, "regions_touched", _raw_majority)
    raw = cp.produce(legs)
    assert raw["facts"]["day_class_basis"] == "raw_set_count"
    assert "exposure_vector" not in raw["reason_codes"]
    res = ce.evaluate(legs, raw)
    assert res["hard_fail"] == ["raw_curl_classification"] and not res["passed"]


def test_no_curls_means_no_biceps_exposure_and_no_basis() -> None:
    legs = copy.deepcopy(BY_ID["leg-day-paired-curls"])
    del legs["inputs"]["vector"]["biceps"]
    out = cp.produce(legs)
    assert out["facts"]["biceps_exposed"] is False and "day_class_basis" not in out["facts"]
    assert "exposure_vector" not in out["reason_codes"]
    res = ce.evaluate(legs, out)
    assert res["not_evaluable"] == ["raw_curl_classification"] and not res["passed"]
