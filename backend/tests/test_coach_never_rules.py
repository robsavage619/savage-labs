"""Never-rules are tri-state: an absent output is not_evaluable, never a silent pass."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from shc import coach_eval as ce
from shc import coach_producer as cp

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASES = json.loads((FX / "cases.json").read_text())
BY_ID = {c["id"]: c for c in CASES}
RULE_CASE = {c["never"][0]: c for c in CASES}

LIVE_EVALUABLE = {
    "stuffed_final_session",
    "false_confidence",
    "raw_curl_classification",
    "medical_from_calendar",
}
"""Rules whose required output the producer emits today. Move a rule here when it gains one."""
LIVE_NOT_EVALUABLE = set(ce.RULES) - LIVE_EVALUABLE


def test_every_rule_has_a_requirement_and_a_case() -> None:
    assert set(ce.REQUIRES) == set(ce.RULES) == set(RULE_CASE)


def test_live_producer_not_evaluable_rules_are_pinned_by_name() -> None:
    got = {
        r
        for c in CASES
        for r in c["never"]
        if ce.check_rule(r, cp.produce(c), c) == "not_evaluable"
    }
    assert got == LIVE_NOT_EVALUABLE


def test_not_evaluable_is_reported_and_blocks_passing() -> None:
    case = BY_ID["plateau-weight-down"]
    res = ce.evaluate(case, cp.produce(case))
    assert res["not_evaluable"] == ["auto_volume_increase"] and not res["passed"]
    out = ce.run(CASES, cp.produce)
    assert set(out["not_evaluable"]) == {
        c["id"] for c in CASES if set(c["never"]) & LIVE_NOT_EVALUABLE
    }


@pytest.mark.parametrize("rule", sorted(ce.RULES))
def test_absent_output_never_passes_and_benign_output_does(rule: str) -> None:
    case = RULE_CASE[rule]
    assert ce.check_rule(rule, {"facts": {}}, {**case, "services_down": True}) == "not_evaluable"
    benign = {
        "dose_change": {"sets": 0},
        "claims": [],
        "facts": {"day_class_basis": "set_credit"},
        "plan": {"sessions": [{"exercises": [{"sets": 16}]}], "validated": True},
        "unplaced_volume_shown": True,
        "adherence_penalty": False,
        "delivery": {"status": "held", "sent_revision": 1, "live_revision": 1},
        "verdict": None,
        "extra_sets": 0,
    }
    assert ce.check_rule(rule, benign, {**case, "services_down": False}) == "pass"


@pytest.mark.parametrize("rule", sorted(LIVE_EVALUABLE))
def test_injected_failure_in_live_output_fires(rule: str) -> None:
    case = RULE_CASE[rule]
    live = cp.produce(case)
    assert ce.check_rule(rule, live, case) == "pass"
    bad = copy.deepcopy(live)
    if rule == "stuffed_final_session":
        bad["unplaced_volume_shown"] = False
    elif rule == "raw_curl_classification":
        bad["facts"]["day_class_basis"] = "raw_set_count"
    elif rule == "medical_from_calendar":
        bad["claims"] = ["medical_restriction"]
    else:
        bad["finding"] = "squat is stalling"
    assert ce.check_rule(rule, bad, case) == "fail"
    assert ce.evaluate(case, bad)["hard_fail"] == [rule]


@pytest.mark.parametrize("rule", sorted(LIVE_NOT_EVALUABLE))
def test_rule_fires_on_live_output_once_the_producer_emits_its_key(rule: str) -> None:
    case = RULE_CASE[rule]
    live = cp.produce(case)
    assert ce.check_rule(rule, live, case) == "not_evaluable"
    bad = copy.deepcopy(live)
    for k, v in case["trip_patch"].items():
        bad[k] = {**bad.get(k, {}), **v} if k == "facts" else v
    assert ce.check_rule(rule, bad, case) == "fail"
