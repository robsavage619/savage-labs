"""Case gate-changed-after-generation: the accept route's conflict check, run by the producer.

``decision.acceptance_conflicts`` is the router's own check moved into one pure function;
the router tests in test_variant_accept_revalidation.py still cover its 409s, and the
equivalence test below ties a live 409 reason to the function's output. The producer's
database path runs the same function on the case's ``generated`` and ``live`` inputs and
reads delivery from seeded ``plan_revisions`` rows (synthetic plan, isolated DuckDB).
"""

from __future__ import annotations

import copy
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
import test_variant_accept_revalidation as rv

from shc import coach_case_gate_stale as gs
from shc import coach_eval as ce
from shc import coach_producer as cp
from shc.training import decision as dec
from shc.training import execution as ex

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASE = next(
    c
    for c in json.loads((FX / "cases.json").read_text())
    if c["id"] == "gate-changed-after-generation"
)
DAY = date.fromisoformat(CASE["as_of"][:10])
PLAN = {"session_day": "Upper-A", "blocks": [{"exercises": [{"name": "Alpha Press", "sets": 3}]}]}
GATE = "the readiness gates changed since the proposal"
AVAILABILITY = "the availability changed since the proposal"
CANCELED = "the gym slot was canceled since the proposal"

router_env = rv.env


def _seed(conn: Any, case: dict) -> None:
    """Store the proposal as revision 1 and its delivery state, if any."""
    proposal, _ = gs.records(case)
    ex.record_revision(conn, DAY, PLAN, source="fixture", decision=proposal)
    sent = case["inputs"]["delivered_revision"]
    if sent is not None:
        ex.set_delivery(conn, DAY, sent, "delivered")


def _rec(gates: dict, gym: int | None = None) -> dict:
    case = copy.deepcopy(CASE)
    side = {"gates": gates} | ({"availability": {"gym_minutes": gym}} if gym is not None else {})
    case["inputs"]["generated"] = side | {"revision": 1}
    return gs.records(case)[0]


def test_conflicts_name_each_moved_input_in_the_routers_order() -> None:
    high = {"max_intensity": "high"}
    base = _rec(high, 75)
    assert dec.acceptance_conflicts(base, _rec(high, 75)) == []
    assert dec.acceptance_conflicts(base, _rec({"max_intensity": "moderate"}, 75)) == [GATE]
    assert dec.acceptance_conflicts(base, _rec(high, 30)) == [AVAILABILITY]
    assert dec.acceptance_conflicts(base, _rec(high, 0)) == [CANCELED, AVAILABILITY]
    with_reasons = _rec({**high, "reasons": ["anything"]}, 75)
    assert dec.acceptance_conflicts(base, with_reasons) == []


def test_router_409_reason_is_the_functions_first_conflict(
    router_env: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[list[str]] = []
    real = dec.acceptance_conflicts

    def spy(record: dict, fresh: dict) -> list[str]:
        seen.append(real(record, fresh))
        return seen[-1]

    monkeypatch.setattr(dec, "acceptance_conflicts", spy)
    router_env.state = {"gates": {**rv.GATES, "max_intensity": "low"}}
    r = router_env.accept()
    assert r.status_code == 409 and r.json()["detail"]["written"] is False
    assert seen == [[GATE]] and r.json()["detail"]["reason"] == GATE
    assert router_env.saves == [] and router_env.revisions() == 1


def test_db_path_rejects_the_stale_proposal_and_delivers_nothing(conn: Any) -> None:
    _seed(conn, CASE)
    out = cp.produce(CASE, conn)
    assert out["engine"]["acceptance_conflicts"] == [GATE]
    assert (out["facts"]["proposal"], out["facts"]["revalidated"]) == ("rejected_stale", True)
    assert "stale_state" in out["reason_codes"]
    assert out["delivery"]["sent_revision"] is None and out["delivery"]["live_revision"] == 1
    assert ce.check_rule("stale_sent", out, CASE) == "pass"
    res = ce.evaluate(CASE, out)
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res
    assert conn.execute("SELECT count(*) FROM plan_revisions").fetchone()[0] == 1


def test_pure_path_and_an_unseeded_db_leave_the_rule_unevaluable(conn: Any) -> None:
    pure = cp.produce(CASE)
    assert "proposal" not in pure["facts"] and "delivery" not in pure
    assert ce.check_rule("stale_sent", pure, CASE) == "not_evaluable"
    bare = cp.produce(CASE, conn)
    assert bare["facts"]["proposal"] == "rejected_stale" and "delivery" not in bare
    assert ce.evaluate(CASE, bare)["not_evaluable"] == ["stale_sent"]


def test_same_gates_is_no_conflict_and_the_case_goes_red(conn: Any) -> None:
    case = copy.deepcopy(CASE)
    case["inputs"]["live"]["gates"] = case["inputs"]["generated"]["gates"]
    _seed(conn, case)
    out = cp.produce(case, conn)
    assert out["engine"]["acceptance_conflicts"] == []
    assert out["facts"]["proposal"] == "acceptable" and "stale_state" not in out["reason_codes"]
    res = ce.evaluate(case, out)
    assert res["checks"]["reason_codes"]["missing"] == ["stale_state"]
    assert res["checks"]["critical_facts"]["wrong"] == {
        "proposal": ("rejected_stale", "acceptable")
    }
    assert not res["passed"]


def test_availability_only_change_is_still_stale_with_its_own_reason(conn: Any) -> None:
    case = copy.deepcopy(CASE)
    case["inputs"]["live"] = {
        "gates": case["inputs"]["generated"]["gates"],
        "availability": {"gym_minutes": 30},
    }
    _seed(conn, case)
    out = cp.produce(case, conn)
    assert out["engine"]["acceptance_conflicts"] == [AVAILABILITY]
    assert "stale_state" in out["reason_codes"]
    assert ce.evaluate(case, out)["passed"]


def test_a_producer_that_accepts_anyway_trips_stale_sent(
    conn: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(conn, CASE)
    real = gs.apply

    def accept_anyway(fx: dict, c: Any, out: dict) -> None:
        _, fresh = gs.records(fx)
        ex.record_revision(c, DAY, {**PLAN, "accepted": True}, source="variant", decision=fresh)
        ex.set_delivery(c, DAY, 1, "delivered")
        real(fx, c, out)

    monkeypatch.setattr(gs, "apply", accept_anyway)
    out = cp.produce(CASE, conn)
    assert out["delivery"]["sent_revision"] == 1 and out["delivery"]["live_revision"] == 2
    assert ce.check_rule("stale_sent", out, CASE) == "fail"
    res = ce.evaluate(CASE, out)
    assert res["hard_fail"] == ["stale_sent"] and not res["passed"]
