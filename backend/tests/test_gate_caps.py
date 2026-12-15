"""Every intensity cap in ``metrics._gates`` names itself in ``AutoRegGates.caps``.

One scenario per cap: the baseline inputs (green, no signals) plus the fewest overrides that
trip it. ``caps`` is output only; ``max_intensity`` is asserted per scenario so naming a cap
can never change what it does.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from shc import metrics as m
from shc.metrics import (
    CheckinMetrics,
    ReadinessSnapshot,
    RecoveryMetrics,
    SleepMetrics,
    TrainingLoadMetrics,
    _gates,
)

# cap code -> (overrides by input name, expected max_intensity)
SCENARIOS: dict[str, tuple[dict[str, Any], str]] = {
    "whoop_stale_cap": ({"rec": {"score_date": "2020-01-01"}}, "moderate"),
    "hrv_red_cap": ({"rec": {"hrv_sigma": -2.0}}, "low"),
    "skin_temp_fever_cap": ({"rec": {"skin_temp_delta": m._SKIN_TEMP_FEVER_DELTA}}, "low"),
    "spo2_cap": ({"rec": {"spo2_pct": 90.0}}, "low"),
    "rr_sentinel_cap": ({"rec": {"respiratory_rate_delta": 1.2}}, "moderate"),
    "sleep_fragmented_cap": (
        {"sleep": {"efficiency_pct_last": 70.0, "performance_pct_last": 50.0}},
        "moderate",
    ),
    "illness_flag_rest": ({"chk": {"illness_flag": True}}, "rest"),
    "resistance_acwr_rest_cap": (
        {"load": {"resistance_acwr": m.RES_ACWR_REST + 0.1}},
        "low",
    ),
    "resistance_acwr_low_cap": (
        {"load": {"resistance_acwr": (m.RES_ACWR_LOW + m.RES_ACWR_REST) / 2}},
        "low",
    ),
    "resistance_acwr_moderate_cap": (
        {"load": {"resistance_acwr": (m.RES_ACWR_MOD + m.RES_ACWR_LOW) / 2}},
        "moderate",
    ),
    "readiness_yellow_cap": ({"readiness": {"tier": "yellow"}}, "moderate"),
    "readiness_red_cap": ({"readiness": {"tier": "red"}}, "low"),
    "soreness_subjective_cap": ({"chk": {"muscle_soreness": {"quads": 3}}}, "moderate"),
    "soreness_moderate_cap": (
        {"chk": {"muscle_soreness": {"quads": 2, "hamstrings": 2}}},
        "moderate",
    ),
    "travel_cap": ({"chk": {"travel_flag": True}}, "moderate"),
}

_BASE: dict[str, Any] = {
    "rec": RecoveryMetrics,
    "sleep": SleepMetrics,
    "load": TrainingLoadMetrics,
    "chk": CheckinMetrics,
    "readiness": lambda **kw: ReadinessSnapshot(**{"tier": "green", **kw}),
}


def run(overrides: dict[str, dict[str, Any]]) -> Any:
    """``_gates`` on the baseline inputs with ``overrides`` applied per input."""
    built = {k: make(**overrides.get(k, {})) for k, make in _BASE.items()}
    return _gates(
        built["rec"], built["sleep"], built["load"], built["chk"], built["readiness"], None
    )


def test_baseline_has_no_caps() -> None:
    g = run({})
    assert g.max_intensity == "high" and g.caps == []


@pytest.mark.parametrize("code", sorted(SCENARIOS))
def test_each_cap_names_itself_and_keeps_its_effect(code: str) -> None:
    overrides, intensity = SCENARIOS[code]
    g = run(overrides)
    assert code in g.caps
    assert g.max_intensity == intensity


def test_every_cap_site_in_gates_is_named() -> None:
    """A new ``g.max_intensity =`` needs a ``g.caps.append`` within the same branch."""
    src = Path(m.__file__).read_text()
    start = src.index("def _gates(")
    body = src[start : src.index("\ndef ", start + 1)]
    sites = [i.start() for i in re.finditer(r"\bg\.max_intensity = ", body)]
    named = [i.start() for i in re.finditer(r"\bg\.caps\.append\(", body)]
    assert len(named) == len(sites), (len(named), len(sites))
    for s in sites:
        assert any(0 <= n - s < 600 for n in named), body[s - 80 : s + 80]


def test_registry_has_exactly_the_caps_metrics_can_emit() -> None:
    from shc.training import rules

    src = Path(m.__file__).read_text()
    emitted = set(re.findall(r'\.caps\.append\("([a-z_0-9]+)"\)', src))
    assert emitted == set(rules.CAP_RULES), emitted ^ set(rules.CAP_RULES)
    assert set(SCENARIOS) <= emitted
    assert all(r.basis != "population_evidence" for r in rules.CAP_RULES.values())


def test_registry_thresholds_match_the_constants_they_copy() -> None:
    from shc.training import rules

    def value(code: str, name: str) -> float:
        return next(t.value for t in rules.CAP_RULES[code].thresholds if t.name == name)

    assert value("resistance_acwr_rest_cap", "acwr") == m.RES_ACWR_REST
    assert value("resistance_acwr_low_cap", "acwr") == m.RES_ACWR_LOW
    assert value("resistance_acwr_moderate_cap", "acwr") == m.RES_ACWR_MOD
    assert value("skin_temp_fever_cap", "fever_delta_f") == m._SKIN_TEMP_FEVER_DELTA
    assert value("readiness_yellow_cap", "score_floor") == m._YELLOW_CAP_SCORE
    assert value("readiness_yellow_cap", "hrv_sigma") == m._YELLOW_CAP_HRV_SIGMA
    assert value("sleep_fragmented_cap", "disturbances") == m._SLEEP_DISTURBANCE_POPULATION
    assert value("sleep_fragmented_cap", "cycles_floor") == m._SLEEP_CYCLE_POPULATION
