"""Every planner and midday validator names a registry rule, and a refusal says which."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest
from test_validate_plan import CEIL, LOW_STATE, _ex, _plan

from shc.ai.workout_planner import GateViolation, validate_plan
from shc.api.routers.dashboard import _rule_tag
from shc.training.rules import VALIDATOR_RULES

SRC = Path(__file__).parent.parent / "src" / "shc"
FILES = (SRC / "ai" / "workout_planner.py", SRC / "api" / "routers" / "dashboard.py")


def _raised_codes() -> list[str | None]:
    out: list[str | None] = []
    for path in FILES:
        for node in ast.walk(ast.parse(path.read_text())):
            call = node.exc if isinstance(node, ast.Raise) else None
            if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") == "GateViolation"):
                continue
            kw = {k.arg: k.value for k in call.keywords}
            code = kw.get("code")
            out.append(str(code.value) if isinstance(code, ast.Constant) else None)
    return out


def test_every_raise_site_names_a_registered_rule() -> None:
    codes = _raised_codes()
    assert len(codes) == 36
    assert None not in codes, "a GateViolation site has no literal code"
    assert set(codes) <= set(VALIDATOR_RULES)


def test_every_registered_rule_is_raised_somewhere() -> None:
    assert set(VALIDATOR_RULES) <= set(_raised_codes())


def test_each_rule_states_its_claim_and_fallback() -> None:
    for rule in VALIDATOR_RULES.values():
        assert rule.claim and rule.applicability and rule.allowed_action and rule.fallback


def _violation(**kw: Any) -> GateViolation:
    plan = kw.pop("plan")
    with pytest.raises(GateViolation) as info:
        validate_plan(plan, **kw)
    return info.value


def test_a_real_intensity_refusal_carries_its_code() -> None:
    plan = _plan(intensity="high", target_rpe=9, exercises=[_ex("Face Pull", 75, "8")])
    exc = _violation(plan=plan, state=LOW_STATE, e1rm_ceilings=CEIL)
    assert exc.code == "validate_intensity_gate"


def test_a_real_set_cap_refusal_carries_its_code() -> None:
    plan = _plan(intensity="low", exercises=[_ex(f"Move {i}", None, "10") for i in range(8)])
    assert _violation(plan=plan).code == "validate_set_cap"


def test_a_reentry_week_is_capped_at_twelve_sets_and_a_normal_week_is_not() -> None:
    plan = _plan(intensity="low", exercises=[_ex(f"Move {i}", None, "10") for i in range(5)])
    reentry = {**LOW_STATE, "gates": {**LOW_STATE["gates"], "reentry": True}}
    assert _violation(plan=plan, state=reentry).code == "validate_reentry_set_cap"
    validate_plan(plan, state=LOW_STATE)


def test_a_real_duration_refusal_carries_its_code() -> None:
    plan = _plan(intensity="low", exercises=[_ex("Face Pull", None, "10")])
    plan["recommendation"]["estimated_duration_min"] = 90
    assert _violation(plan=plan).code == "validate_duration_cap"


def test_the_refusal_text_names_the_rule_and_keeps_the_message() -> None:
    exc = GateViolation("Plan prescribes 24 working sets", code="validate_set_cap")
    assert _rule_tag(exc) == " [rule: validate_set_cap]"
    assert str(exc) == "Plan prescribes 24 working sets"
    assert _rule_tag(ValueError("plain")) == ""
    assert _rule_tag(GateViolation("uncoded")) == ""
