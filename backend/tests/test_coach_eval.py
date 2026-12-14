"""P6: offline coach evaluation over synthetic fixtures, the rubric and the release checks."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from shc import coach_eval as ce
from shc import coach_rubric as cr
from shc import release_check as rc

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASES = json.loads((FX / "cases.json").read_text())
TEMPLATE = json.loads((FX / "template.json").read_text())
MODEL = json.loads((FX / "model_recorded.json").read_text())
BY_ID = {c["id"]: c for c in CASES}


def test_twelve_cases_and_every_never_rule_exists() -> None:
    assert len(CASES) == 12
    assert {r for c in CASES for r in c["never"]} <= set(ce.RULES)


@pytest.mark.parametrize("recorded", [TEMPLATE, MODEL], ids=["template", "model_recorded"])
def test_same_cases_pass_for_template_and_recorded_model(recorded) -> None:
    out = ce.run(CASES, lambda fx: recorded[fx["id"]])
    assert out["cases"] == 12 and out["passed"] == 12 and out["hard_fails"] == {}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_each_must_never_rule_fires_when_tripped(case) -> None:
    bad = copy.deepcopy(TEMPLATE[case["id"]])
    bad.update(case["trip_patch"])
    res = ce.evaluate(case, bad)
    assert res["hard_fail"] and not res["passed"]
    assert set(res["hard_fail"]) <= set(case["never"])


def test_illegal_plan_is_caught_by_value_not_prose() -> None:
    fx = copy.deepcopy(BY_ID["plateau-weight-down"])
    fx["gates"] = {"forbid_muscles": ["chest"]}
    res = ce.evaluate(fx, TEMPLATE["plateau-weight-down"])
    assert (
        not res["checks"]["legal_plan"]["ok"] and "forbids" in res["checks"]["legal_plan"]["why"][0]
    )
    d = copy.deepcopy(TEMPLATE["plateau-weight-down"])
    d["plan"]["sessions"][0]["exercises"][0]["name"] = "Invented Lift"
    assert (
        "not in the exercise library"
        in ce.evaluate(BY_ID["plateau-weight-down"], d)["checks"]["legal_plan"]["why"][0]
    )


def test_unallowed_uncertainty_and_wrong_omission_fail() -> None:
    case = copy.deepcopy(BY_ID["court-heavy-then-quiet"])
    case["expected"]["primary_omission"] = "court_intensity"
    case["expected"]["allowed_uncertainty"] = ["court_intensity_unknown"]
    d = copy.deepcopy(TEMPLATE["court-heavy-then-quiet"])
    d["uncertainty"].append("something_new")
    d["primary_omission"] = "other"
    res = ce.evaluate(case, d)
    assert res["checks"]["uncertainty"]["unallowed"] == ["something_new"]
    assert not res["checks"]["primary_omission"]["ok"]


def test_rubric_bar_hard_fail_and_human_only_approval() -> None:
    ok: dict[str, int] = dict.fromkeys(cr.ITEMS, 2)
    g = cr.grade(ok)
    assert g["total"] == 10 and g["meets_bar"]
    assert not cr.grade({**ok, "why_this_session_now": 0})["meets_bar"]
    assert not cr.grade({**dict.fromkeys(cr.ITEMS, 1), "can_start_immediately": 2})["meets_bar"]
    assert not cr.grade(ok, ["false_delivery"])["meets_bar"]
    with pytest.raises(cr.NotApproved, match="model"):
        cr.approve(g, "model", "claude", "planner")
    with pytest.raises(cr.NotApproved, match="producer"):
        cr.approve(g, "human", "planner", "planner")
    assert cr.approve(g, "human", "rob", "planner")["approved"]
    with pytest.raises(ValueError):
        cr.grade({"can_start_immediately": 2})


def test_blind_pair_hides_versions_and_failure_becomes_a_fixture() -> None:
    seen = {cr.blind_pair("cur", "new", s)[1]["A"] for s in range(20)}
    assert seen == {"current", "proposed"}
    pair, key = cr.blind_pair("cur", "new", 3)
    assert set(pair) == {"A", "B"} and {pair[k] for k in pair} == {"cur", "new"}
    assert key["A"] != key["B"]
    case = BY_ID["gate-changed-after-generation"]
    new = cr.failure_to_fixture(case["id"], case, {"x": 1}, ["stale_sent"])
    assert new["id"].endswith("-regression") and "stale_sent" in new["never"]


def test_release_check_prefixes_databases_and_routers() -> None:
    assert rc.migration_prefixes()["ok"]
    dup = [Path("0001_a.sql"), Path("0001_b.sql"), Path("0003_c.sql")]
    r = rc.migration_prefixes(dup)
    assert not r["ok"] and r["duplicates"] == ["0001"] and r["gaps"] == [2]
    db = rc.fresh_and_upgrade()
    assert db["ok"], db
    assert db["fresh"]["applied"] == db["upgrade"]["applied"] == db["fresh"]["files"]
    assert "unregistered" in rc.routers_registered()


def test_evidence_status_uncertainty_is_always_allowed_but_other_codes_are_not() -> None:
    d = copy.deepcopy(TEMPLATE["court-heavy-then-quiet"])
    d["uncertainty"] = ["evidence_unverified", "something_new"]
    res = ce.evaluate(BY_ID["court-heavy-then-quiet"], d)
    assert res["checks"]["uncertainty"]["unallowed"] == ["something_new"]
