"""Blind paired comparison: the sheet hides labels, counts decide only what they can."""

from __future__ import annotations

import json

import pytest
from test_decision import _rec

from shc import coach_blind as cb
from shc.coach_rubric import NotApproved


def _plan() -> dict:
    def ex(name: str, sets: int) -> dict:
        return {"name": name, "sets": sets, "reps": "8", "weight_lbs": None, "rpe_target": 8}

    return {
        "recommendation": {"intensity": "moderate", "estimated_duration_min": 75},
        "blocks": [
            {
                "label": "A",
                "exercises": [
                    ex("Incline Press", 4),
                    ex("Row", 4),
                    ex("Lateral Raise", 3),
                    ex("Plank", 2),
                ],
            }
        ],
    }


def _pairs() -> dict:
    return {"2026-12-15": cb.pair(_plan(), _rec(), 1)}


def test_the_candidate_is_shorter_and_keeps_the_protected_lift() -> None:
    p = _pairs()["2026-12-15"]
    base, cand = cb.measures(p["baseline"]), cb.measures(p["candidate"])
    assert cand["working_sets"] < base["working_sets"]
    assert cand["protected_missing"] == []


def test_the_sheet_never_names_a_side() -> None:
    sheet, _key = cb.packet(_pairs(), seed=1)
    text = json.dumps(sheet).lower()
    for word in ("baseline", "candidate", "variant", "short", "adopted"):
        assert word not in text
    assert set(sheet["2026-12-15"]) == {"A", "B"}


def test_labels_are_not_fixed_across_seeds() -> None:
    sides = {cb.packet(_pairs(), s)[1]["2026-12-15"]["labels"]["A"] for s in range(20)}
    assert sides == {"baseline", "candidate"}


def _grade(verdict: str, kind: str = "human", who: str = "rob") -> dict:
    return {
        "reviewer_kind": kind,
        "reviewer_id": who,
        "verdicts": dict.fromkeys(cb.DIMENSIONS, verdict),
    }


def test_a_model_or_the_producer_cannot_grade() -> None:
    _s, key = cb.packet(_pairs(), 1)
    with pytest.raises(NotApproved):
        cb.collect(key, {"2026-12-15": _grade("A", kind="model")}, "claude")
    with pytest.raises(NotApproved):
        cb.collect(key, {"2026-12-15": _grade("A", who="claude")}, "claude")


def test_a_grade_against_the_count_is_disputed_not_settled() -> None:
    key = {
        "p": {
            "labels": {"A": "baseline", "B": "candidate"},
            "objective": {"protected_work": "candidate"},
        }
    }
    out = cb.collect(key, {"p": _grade("A")}, "claude")
    assert out["disputed"] == [
        {"pair": "p", "dimension": "protected_work", "counted": "candidate", "graded": "baseline"}
    ]
    assert cb.collect(key, {"p": _grade("B")}, "claude")["disputed"] == []


@pytest.mark.xfail(strict=True, reason="finding: apply_variant_to_plan leaves the 75-min estimate")
def test_the_candidate_plan_states_the_time_it_was_cut_to() -> None:
    cand = cb.measures(_pairs()["2026-12-15"]["candidate"])
    assert cand["estimated_min"] <= cand["minutes_available"]


def test_unknown_dimension_or_verdict_is_refused() -> None:
    _s, key = cb.packet(_pairs(), 1)
    bad = _grade("A")
    bad["verdicts"]["vibes"] = bad["verdicts"].pop("effort")
    with pytest.raises(ValueError):
        cb.collect(key, {"2026-12-15": bad}, "claude")
    with pytest.raises(ValueError):
        cb.collect(key, {"2026-12-15": _grade("C")}, "claude")
