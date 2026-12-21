"""The no-plan fallback must obey DailyState gates and never invent green readiness."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from shc.api.routers import dashboard as dash

DAYS = {"legs": 5, "push": 3, "pull": 2}
PICKS = {
    "legs": [("Leg Press (Machine)", 100.0)] * 5,
    "push": [("Bench Press (Barbell)", 80.0)] * 5,
    "pull": [("Seated Row (Cable)", 60.0)] * 5,
}


@pytest.fixture(autouse=True)
def _no_db(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        dash, "_select_exercises_for_focus", lambda g, n, *a, **k: PICKS.get(g, [])[:n]
    )
    monkeypatch.setattr(dash, "_walking_asymmetry_28d", lambda: None)


def _state(tier: str | None = None, **gates: Any) -> dict[str, Any]:
    base = {
        "max_intensity": "high",
        "forbid_muscle_groups": [],
        "forbid_muscles": [],
        "z2_only": False,
        "deload_required": False,
        "reentry": False,
        "caps": [],
    }
    return {"readiness": {"tier": tier}, "gates": {**base, **gates}}


def _plan(state: dict[str, Any], days: dict[str, int] | None = None) -> dict[str, Any]:
    return dash._fallback_plan(
        None, DAYS if days is None else days, None, None, None, "2026-12-20", state
    )


def _names(plan: dict[str, Any]) -> list[str]:
    return [e["name"] for b in plan["blocks"] for e in b["exercises"]]


def test_missing_recovery_is_not_green_and_respects_moderate_cap() -> None:
    plan = _plan(_state(None, max_intensity="moderate", caps=["recovery_missing_cap"]))
    assert plan["readiness_tier"] == "unavailable"
    assert plan["recommendation"]["intensity"] != "high"
    assert plan["provisional"] is True and plan["validated"] is False


def test_green_readiness_with_low_gate_never_exceeds_low() -> None:
    plan = _plan(_state("green", max_intensity="low"))
    assert plan["recommendation"]["intensity"] == "low"


def test_rest_gate_has_no_loaded_work() -> None:
    plan = _plan(_state("green", max_intensity="rest"))
    assert plan["recommendation"]["intensity"] == "rest"
    assert plan["blocks"] == []


def test_forbidden_group_is_never_the_focus() -> None:
    plan = _plan(_state("green", forbid_muscle_groups=["legs"]))
    assert "Leg Press (Machine)" not in _names(plan)
    assert "Kettlebell Swing" not in _names(plan)


def test_all_groups_forbidden_leaves_conditioning_only() -> None:
    plan = _plan(_state("green", forbid_muscle_groups=["legs", "push", "pull", "other", "core"]))
    assert not {"Leg Press (Machine)", "Bench Press (Barbell)", "Seated Row (Cable)"} & set(
        _names(plan)
    )


def test_z2_only_drops_strength_blocks() -> None:
    plan = _plan(_state("green", z2_only=True))
    assert all("Primary" not in b["label"] for b in plan["blocks"])


def test_deload_required_uses_low_prescription() -> None:
    plan = _plan(_state("green", deload_required=True))
    assert plan["recommendation"]["intensity"] == "low"
    assert plan["recommendation"]["target_rpe"] <= 5.0


def test_gates_are_surfaced_on_the_plan() -> None:
    plan = _plan(_state("yellow", max_intensity="moderate", caps=["rr_sentinel_cap"]))
    assert plan["gate_caps"] == ["rr_sentinel_cap"]


_API_TS = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "api.ts"


def _declared(interface: str, indent: str) -> set[str]:
    src = _API_TS.read_text()
    body = src.split(f"export interface {interface} {{", 1)[1].split("\n}\n", 1)[0]
    return set(re.findall(rf"^{indent}(\w+)\??:", body, flags=re.M))


@pytest.mark.parametrize("tier", [None, "green", "red"])
def test_fallback_plan_keys_are_declared_in_the_frontend_type(tier: str | None) -> None:
    gates = {"max_intensity": "rest"} if tier == "red" else {}
    plan = _plan(_state(tier, **gates))
    assert set(plan) <= _declared("WorkoutPlan", "  ")
    assert set(plan["recommendation"]) <= _declared("WorkoutPlan", "    ")
