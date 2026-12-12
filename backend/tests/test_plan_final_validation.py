"""P1b: the delivered plan is the validated plan, and its status is explicit."""

from __future__ import annotations

from datetime import date

import pytest

from shc.api.routers.dashboard import _final_plan_refusal, _resnap_within_asked
from shc.training.execution import (
    PLAN_STATUSES,
    latest_delivery,
    plan_status,
    record_revision,
    set_delivery,
)
from shc.training.loadable import build_grids

LB = 2.20462
DAY = date(2026, 7, 1)
D = date(2026, 12, 8)


def _log(seed, exercise: str, lbs: list[float]) -> None:
    for _ in range(4):
        seed.workout(DAY, exercise, [(v / LB, 8) for v in lbs])


def test_snap_within_never_exceeds_the_bound(conn, seed) -> None:
    _log(seed, "Hip Thrust (Machine)", [230.0, 250.0, 270.0])
    g = build_grids(conn)
    # 265 is nearest 270 (an upward move past a 265 ceiling): take 250.
    s = g.snap_within("Hip Thrust (Machine)", 265.0, 265.0)
    assert s is not None and s.weight_lbs == pytest.approx(250.0)
    # Nearest is already legal: unchanged behavior.
    s2 = g.snap_within("Hip Thrust (Machine)", 235.0, 240.0)
    assert s2 is not None and s2.weight_lbs == pytest.approx(230.0)
    # Exact tie snaps down.
    s3 = g.snap_within("Hip Thrust (Machine)", 240.0, 300.0)
    assert s3 is not None and s3.weight_lbs == pytest.approx(230.0)


def test_snap_within_has_no_answer_without_a_legal_bound(conn, seed) -> None:
    _log(seed, "Hip Thrust (Machine)", [230.0, 250.0, 270.0])
    assert build_grids(conn).snap_within("Hip Thrust (Machine)", 235.0, 0.0) is None


def test_an_upward_snap_crossing_the_ask_is_resnapped_down(conn, seed) -> None:
    _log(seed, "Hip Thrust (Machine)", [230.0, 250.0, 270.0])
    plan = {
        "blocks": [
            {
                "exercises": [
                    {
                        "name": "Hip Thrust (Machine)",
                        "weight_lbs": 270.0,
                        "snapped": {"from_lbs": 265.0, "reason": "nearest"},
                    },
                    {"name": "Cable Curl", "weight_lbs": 30.0},
                ]
            }
        ]
    }
    assert _resnap_within_asked(conn, plan) == ["Hip Thrust (Machine)"]
    ex = plan["blocks"][0]["exercises"][0]
    assert ex["weight_lbs"] == pytest.approx(250.0) and ex["snapped"]["from_lbs"] == 265.0
    assert _resnap_within_asked(conn, plan) == []  # already within the ask: idempotent


def test_the_refusal_is_a_409_for_a_gate_and_names_the_snaps() -> None:
    from shc.ai.workout_planner import GateViolation
    from shc.training.loadable import Snap

    exc = _final_plan_refusal(
        GateViolation("too heavy"), [Snap("Hip Thrust (Machine)", 270.0, 265.0, "nearest")]
    )
    assert exc.status_code == 409
    assert "Hip Thrust (Machine) 265->270" in str(exc.detail)
    assert _final_plan_refusal(ValueError("shape"), []).status_code == 422


def test_plan_status_is_explicit_for_every_state() -> None:
    today = date(2026, 12, 12)
    kw = {"executed": False, "delivery_status": None}
    assert plan_status(date(2026, 12, 11), today, **kw) == "prior_date"
    assert plan_status(date(2026, 12, 13), today, **kw) == "provisional"
    assert plan_status(today, today, **kw) == "validated_today"
    assert plan_status(today, today, executed=True, delivery_status=None) == "executed"
    assert plan_status(today, today, executed=False, delivery_status="sending") == "sending"
    failed = plan_status(today, today, executed=False, delivery_status="delivery_failed")
    assert failed == "delivery_failed"
    # A failed delivery on a past date is still a prior-date plan.
    assert (
        plan_status(date(2026, 12, 11), today, executed=False, delivery_status="delivery_failed")
        == "prior_date"
    )
    assert {
        "prior_date",
        "provisional",
        "executed",
        "validated_today",
        "sending",
        "delivery_failed",
    } == set(PLAN_STATUSES)


def test_delivery_state_machine_and_duplicate_identity(conn) -> None:
    plan = {"blocks": [{"exercises": [{"name": "Cable Curl", "weight_lbs": 30.0}]}]}
    rev = record_revision(conn, D, plan, source="t")
    assert latest_delivery(conn, D)["delivery_status"] == "saved_locally"
    key = f"{D}:{rev['plan_hash'][:16]}"
    set_delivery(conn, D, rev["revision"], "sending", key=key)
    set_delivery(conn, D, rev["revision"], "delivery_failed", key=key, detail="boom")
    d = latest_delivery(conn, D)
    assert d["delivery_status"] == "delivery_failed" and d["delivery_detail"] == "boom"
    set_delivery(conn, D, rev["revision"], "delivered", key=key)
    d = latest_delivery(conn, D)
    assert d["delivery_status"] == "delivered" and d["delivery_key"] == key
    # The same plan resubmitted is the same identity, so a duplicate submit can be recognized.
    again = record_revision(conn, D, plan, source="t")
    assert again["created"] is False and again["plan_hash"] == rev["plan_hash"]
    # A changed plan is a new revision with a fresh, undelivered state.
    new = record_revision(conn, D, {**plan, "note": "x"}, source="t")
    assert new["revision"] == 2 and latest_delivery(conn, D)["delivery_status"] == "saved_locally"


def test_the_decision_fingerprint_binds_phase_trial_and_revision(conn) -> None:
    from shc.api.routers.dashboard import _decision_fingerprint

    state = {"gates": {"max_intensity": "high", "deload_required": False}}
    before = _decision_fingerprint(conn, D, state)
    assert before["planning_date"] == D.isoformat() and before["revision"] == 0

    conn.execute(
        "INSERT INTO athlete_profile (key, value) VALUES ('training_phase', 'cut') "
        "ON CONFLICT (key) DO UPDATE SET value = 'cut'"
    )
    record_revision(conn, D, {"blocks": []}, source="t")
    conn.execute(
        "INSERT INTO experiments (slug, hypothesis, manipulated, condition_a, condition_b, "
        "outcome_metric, status) VALUES ('t-trial', 'h', 'm', 'a', 'b', 'x', 'active')"
    )
    after = _decision_fingerprint(conn, D, state)
    drift = [k for k in before if before[k] != after[k]]
    assert set(drift) == {"phase", "revision", "trial"}
