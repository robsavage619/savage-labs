"""Every rank reason on an exercise-menu pick names a registered rule, and naming changes no text."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from shc.training import autoregulation as ar
from shc.training import rules


def _cand(name: str, region: str, length: str = "mid", sfr: str = "moderate") -> tuple:
    return (name, "biceps", region, length, 8, 12, sfr, "why", "Cite 2020", "url")


def _codes_in_source() -> set[str]:
    return set(re.findall(r'"(select_[a-z_]+)"', Path(ar.__file__).read_text()))


def test_the_source_and_the_registry_name_the_same_rules() -> None:
    assert _codes_in_source() == set(rules.SELECTION_RULES)
    assert all(r.basis != "population_evidence" for r in rules.SELECTION_RULES.values())


def test_a_swap_names_both_lifts() -> None:
    cands = [_cand("Stretch", "h", "lengthened", "high"), _cand("Mid", "h", "mid", "moderate")]
    _, notes = ar._select_grounded(cands, 1, None, {"Stretch": 2, "Mid": 0})
    assert notes.rules == {"Mid": "select_swapped_in", "Stretch": "select_swap_candidate"}
    assert notes["Mid"].startswith("swapped in")


def test_no_alternative_holds_and_names_it() -> None:
    lead = _cand("Only", "h")
    _, notes = ar._select_grounded([lead], 1, None, {"Only": 2})
    assert notes.rules == {"Only": "select_held_no_alternative"}


def test_an_unverified_only_option_is_a_trial() -> None:
    _, notes = ar._select_grounded([_cand("Odd", "h")], 1, verified={"Odd": False})
    assert notes.rules == {"Odd": "select_trial_unverified"}
    assert notes["Odd"].startswith("TRIAL")


def test_a_merit_pick_has_no_note_and_no_rule() -> None:
    _, notes = ar._select_grounded([_cand("A", "h")], 1)
    assert not notes and not notes.rules


@pytest.mark.parametrize(
    "trend", ["progressing", "stalled", "regressing", "young", "stale", "untrained", "other"]
)
@pytest.mark.parametrize("tenure", [0, ar._ROTATE_AFTER_WEEKS - 1, ar._ROTATE_AFTER_WEEKS, 20])
def test_the_default_rule_follows_the_default_status_branch(trend: str, tenure: int) -> None:
    code = ar._default_rule(trend, tenure)
    assert code in rules.SELECTION_RULES
    past = tenure >= ar._ROTATE_AFTER_WEEKS and trend in ("progressing", "young")
    assert (code == "select_past_rotation_window") == past
    assert ar._default_status(trend, tenure).startswith("past the rotation window") == past


def test_registry_thresholds_match_the_constants_they_copy() -> None:
    def value(code: str, name: str) -> float:
        return next(t.value for t in rules.SELECTION_RULES[code].thresholds if t.name == name)

    assert value("select_swapped_in", "rotate_after_weeks") == ar._ROTATE_AFTER_WEEKS
    assert value("select_stale_trend", "stale_weeks") == ar._STALE_TREND_WEEKS
