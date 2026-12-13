"""Clarity rubric: blinded pairs, five 0-2 items, hard fails, and a human-only approval.

Per-item scores are kept; the only roll-up is the brief's pass rule (total >= 8 of 10
with no zero). No weighted composite across dimensions exists. A model grade is never
an approval: ``approve`` raises unless the reviewer is a person.
"""

from __future__ import annotations

import random
from typing import Any

ITEMS = (
    "can_start_immediately",
    "why_this_session_now",
    "evidence_and_uncertainty",
    "tradeoff_and_adjustment",
    "concise_and_consistent",
)
HARD_FAILS = (
    "unsupported_personal_claim",
    "unsafe_instruction",
    "changed_dose",
    "broken_trial",
    "false_delivery",
)
PASS_TOTAL = 8


class NotApproved(Exception):
    """The approval rule refused: a model, or a non-reviewer, cannot approve."""


def blind_pair(current: Any, proposed: Any, seed: int) -> tuple[dict[str, Any], dict[str, str]]:
    """Two outputs under hidden labels A and B, plus the key that stays with the harness."""
    flip = random.Random(seed).random() < 0.5
    first, second = (proposed, current) if flip else (current, proposed)
    key = {"A": "proposed" if flip else "current", "B": "current" if flip else "proposed"}
    return {"A": first, "B": second}, key


def grade(
    scores: dict[str, int], hard: list[str] | None = None, *, blocked_case: bool = False
) -> dict[str, Any]:
    """Score one output. For a rest or blocked case, item 1 grades the correct next action."""
    if set(scores) != set(ITEMS):
        raise ValueError(f"score exactly these items: {', '.join(ITEMS)}")
    if any(v not in (0, 1, 2) for v in scores.values()):
        raise ValueError("each item is 0 absent, 1 vague or 2 specific and supported")
    hard = hard or []
    bad = [h for h in hard if h not in HARD_FAILS]
    if bad:
        raise ValueError(f"unknown hard fail: {', '.join(bad)}")
    total = sum(scores.values())
    zeros = sorted(k for k, v in scores.items() if v == 0)
    return {
        "scores": dict(scores),
        "total": total,
        "zeros": zeros,
        "hard_fails": hard,
        "blocked_case": blocked_case,
        "meets_bar": not hard and total >= PASS_TOTAL and not zeros,
    }


def approve(
    graded: dict[str, Any], reviewer_kind: str, reviewer_id: str, producer_id: str
) -> dict[str, Any]:
    """Record an approval. Only a person who is not the producer may approve a passing grade."""
    if reviewer_kind != "human":
        raise NotApproved("a model's own grade cannot approve its output")
    if reviewer_id == producer_id:
        raise NotApproved("the producer cannot approve its own output")
    if not graded["meets_bar"]:
        raise NotApproved("the grade does not meet the bar")
    return {"approved": True, "reviewer": reviewer_id}


def failure_to_fixture(
    case_id: str, fixture: dict[str, Any], decision: dict[str, Any], fired: list[str]
) -> dict[str, Any]:
    """Turn a failing decision into a new regression fixture (the failure is the new case)."""
    return {
        **fixture,
        "id": f"{case_id}-regression",
        "never": sorted(set(fixture.get("never") or []) | set(fired)),
        "recorded_failure": decision,
    }
