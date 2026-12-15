"""Every branch and adjustment in ``autoregulation._decide`` names itself on its prescription.

One scenario per branch: the fewest inputs that reach it. The names are output only, so each
scenario also pins the action the branch produced, which proves naming changed no behavior.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Any, cast

import pytest

from shc import metrics
from shc.training import autoregulation as ar
from shc.training import rules

_BASE: dict[str, Any] = {
    "muscle": "chest",
    "current": 8,
    "mev": 6,
    "mav": 12,
    "mrv": 18,
    "perf": None,
    "soreness": 0.0,
    "conditioning_acwr": None,
}

# rule -> (overrides, expected action)
SCENARIOS: dict[str, tuple[dict[str, Any], str]] = {
    "volume_deload": ({"deload": True}, "deload"),
    "volume_regressing": ({"perf": 1}, "cut"),
    "volume_under_recovered": ({"soreness": 2.5}, "cut"),
    "volume_ceiling_hold": ({"current": 18}, "hold"),
    "volume_leg_interference_hold": (
        {"muscle": "quads", "conditioning_acwr": 2.0},
        "hold",
    ),
    "volume_maintenance_topup": ({"tier": "maintain", "current": 0}, "add"),
    "volume_maintenance_hold": ({"tier": "maintain", "current": 8}, "hold"),
    "volume_progressing_add": ({"perf": 4}, "add"),
    "volume_stall_load_not_sets": ({"perf": 3, "rpe_headroom": True}, "hold"),
    "volume_stall_ramp": ({"perf": 3, "confidence": 0.3}, "add"),
    "volume_below_floor_ramp": ({"current": 3}, "add"),
    "volume_in_range_hold": ({}, "hold"),
}

# modifier -> overrides that trip it (the primary rule is not asserted here)
MODIFIERS: dict[str, dict[str, Any]] = {
    "volume_rpe_damped": {"perf": 4, "emphasis": True, "rpe_factor": 0.5, "confidence": 0.3},
    "volume_add_capped": {"perf": 4, "emphasis": True, "confidence": 0.05},
    "volume_add_shrunk": {"perf": 3, "confidence": 0.05, "scored_weeks": 10},
    "volume_progress_floor": {"perf": 4, "confidence": 0.0},
    "volume_emphasis_court_floor": {
        "muscle": "glutes",
        "emphasis": True,
        "conditioning_acwr": 2.0,
        "current": 0,
    },
    "volume_mev_initialize": {"current": 0},
    "volume_step_clamped": {"perf": 4, "emphasis": True, "confidence": 0.3, "current": 4},
}


def run(**kw: Any) -> ar.MusclePrescription:
    args = {**_BASE, **kw}
    return ar._decide(**args)


@pytest.mark.parametrize("code", sorted(SCENARIOS))
def test_each_branch_names_itself_and_keeps_its_action(code: str) -> None:
    overrides, action = SCENARIOS[code]
    rx = run(**overrides)
    assert rx.rule == code
    assert rx.action == action


@pytest.mark.parametrize("code", sorted(MODIFIERS))
def test_each_adjustment_names_itself(code: str) -> None:
    assert code in run(**MODIFIERS[code]).modifiers


def test_a_muscle_initialized_to_mev_drops_the_hedge_notes_it_no_longer_shows() -> None:
    rx = run(current=0, perf=4, confidence=0.0)
    assert "volume_mev_initialize" in rx.modifiers
    assert not set(rx.modifiers) & ar._HEDGE_MODS


def test_every_rule_and_modifier_in_the_source_is_registered_and_back() -> None:
    src = Path(ar.__file__).read_text()
    named = set(re.findall(r'"(volume_[a-z_]+)"', src)) - {"volume_rpe_damped"} | {
        "volume_rpe_damped"
    }
    assert named == set(rules.VOLUME_RULES), named ^ set(rules.VOLUME_RULES)
    assert set(SCENARIOS) | set(MODIFIERS) == set(rules.VOLUME_RULES)
    assert all(r.basis != "population_evidence" for r in rules.VOLUME_RULES.values())


def test_every_prescription_over_a_wide_grid_names_a_registered_branch() -> None:
    seen: set[str] = set()
    grid = itertools.product(
        ["chest", "quads"], [0, 5, 12, 18, 20], [None, 1, 3, 4], [0.0, 2.5], [None, 2.0],
        [False, True], ["grow", "maintain"], [False, True], [1.0, 0.6], [0.0, 0.3], [False, True],
    )  # fmt: skip
    for row in grid:
        m, cur, perf, sor, cond, dl, tier, emph, rpef, conf, hr = cast("tuple[Any, ...]", row)
        rx = ar._decide(m, cur, 6, 12, 18, perf, sor, cond, deload=dl, tier=tier,
                        emphasis=emph, rpe_factor=rpef, confidence=conf, scored_weeks=10, rpe_headroom=hr)  # fmt: skip
        assert rx.rule in rules.VOLUME_RULES, rx
        assert set(rx.modifiers) <= set(rules.VOLUME_RULES), rx
        seen.add(rx.rule)
    assert seen == {c for c in SCENARIOS}, seen ^ set(SCENARIOS)


def test_registry_thresholds_match_the_constants_they_copy() -> None:
    def value(code: str, name: str) -> float:
        return next(t.value for t in rules.VOLUME_RULES[code].thresholds if t.name == name)

    assert value("volume_under_recovered", "soreness_block") == ar.SORENESS_BLOCK
    assert value("volume_step_clamped", "max_weekly_add") == ar.MAX_WEEKLY_ADD
    assert value("volume_step_clamped", "max_weekly_cut") == ar.MAX_WEEKLY_CUT
    assert value("volume_add_capped", "large_add_confidence_bar") == ar._LARGE_ADD_CONFIDENCE_BAR
    assert value("volume_add_shrunk", "full_confidence") == ar._CONFIDENCE_FULL
    assert value("volume_add_shrunk", "accuracy_hedge") == ar._ACCURACY_HEDGE_BELOW
    assert value("volume_leg_interference_hold", "conditioning_acwr") == metrics.COND_ACWR_HOLD_LEGS
