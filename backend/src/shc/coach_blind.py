"""Blind paired comparison of a plan against its shortened variant (engine plan, section 3.4).

The pair is the stored plan (baseline) and the plan with its ``short_variant`` applied
(candidate), the only candidate workout the system produces. Code computes what can be
counted: working sets, protected lifts kept, peak effort. A person grades the rest, blind.
A model grade is refused, and a grade that contradicts a count is listed as disputed for an
independent reviewer instead of being settled here.
"""

from __future__ import annotations

import random
from typing import Any

from shc.coach_rubric import NotApproved
from shc.training import decision

DIMENSIONS = (
    "feasibility",
    "protected_work",
    "effort",
    "court_tradeoff",
    "explanation_accuracy",
)
VERDICTS = ("A", "B", "tie")


def pair(plan: dict[str, Any], record: dict[str, Any], revision: int) -> dict[str, Any]:
    """The baseline and candidate plans with the decision record each is explained by."""
    if not record.get("short_variant"):
        raise ValueError("no short_variant on this record, so there is no candidate")
    return {
        "baseline": {"plan": plan, "record": record},
        "candidate": {
            "plan": decision.apply_variant_to_plan(plan, record["short_variant"], revision),
            "record": decision.adopt_variant(record, revision),
        },
    }


def _exercises(plan: dict[str, Any]) -> list[dict[str, Any]]:
    return [ex for b in plan.get("blocks") or [] for ex in b.get("exercises") or []]


def measures(side: dict[str, Any]) -> dict[str, Any]:
    """Counted facts for one side. Nothing here is a judgment."""
    plan, record = side["plan"], side["record"]
    sets = sum(ex["sets"] for ex in _exercises(plan) if isinstance(ex.get("sets"), int))
    names = {ex.get("name") for ex in _exercises(plan)}
    rpes = [ex["rpe_target"] for ex in _exercises(plan) if ex.get("rpe_target") is not None]
    protected = list(record.get("protected") or [])
    return {
        "working_sets": sets,
        "minutes_available": record.get("minutes_available"),
        "estimated_min": (plan.get("recommendation") or {}).get("estimated_duration_min"),
        "protected_missing": [n for n in protected if n not in names],
        "peak_rpe": max(rpes) if rpes else None,
    }


def _objective(base: dict[str, Any], cand: dict[str, Any]) -> dict[str, str]:
    """The counted winner per dimension where a count decides one; others are human-only.

    Feasibility is left to the reviewer: an estimate on the plan says nothing about whether it fits.
    """
    out: dict[str, str] = {}

    gap = len(base["protected_missing"]) - len(cand["protected_missing"])
    if gap:
        out["protected_work"] = "candidate" if gap > 0 else "baseline"
    return out


def _explanation(record: dict[str, Any]) -> str:
    """First-screen copy without the offer of a shorter plan, which would name the baseline."""
    return decision.render({**record, "short_variant": None})["text"]


def packet(pairs: dict[str, dict[str, Any]], seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """The blinded sheet for the reviewer, and the key that stays with the harness.

    Each side shows its exercises and its first-screen explanation under a hidden label A or B.
    Nothing in the sheet names the baseline, the candidate or the variant.
    """
    rng = random.Random(seed)
    sheet: dict[str, Any] = {}
    key: dict[str, Any] = {}
    for pid in sorted(pairs):
        p = pairs[pid]
        flip = rng.random() < 0.5
        order = ("candidate", "baseline") if flip else ("baseline", "candidate")
        sheet[pid] = {
            label: {
                "exercises": [
                    {k: ex.get(k) for k in ("name", "sets", "reps", "weight_lbs", "rpe_target")}
                    for ex in _exercises(p[side]["plan"])
                ],
                "explanation": _explanation(p[side]["record"]),
            }
            for label, side in zip("AB", order, strict=True)
        }
        key[pid] = {
            "labels": dict(zip("AB", order, strict=True)),
            "objective": _objective(measures(p["baseline"]), measures(p["candidate"])),
        }
    return sheet, key


def collect(key: dict[str, Any], grades: dict[str, dict[str, Any]], producer_id: str) -> dict:
    """Unblind a person's verdicts and list every one that needs an independent second look.

    Raises:
        NotApproved: the reviewer is a model or the producer.
        ValueError: a pair is missing, or a dimension or verdict is not one of the allowed.
    """
    out: dict[str, Any] = {"results": {}, "disputed": []}
    for pid, g in grades.items():
        if g["reviewer_kind"] != "human":
            raise NotApproved("a model's grade cannot decide a comparison")
        if g["reviewer_id"] == producer_id:
            raise NotApproved("the producer cannot grade its own comparison")
        if set(g["verdicts"]) != set(DIMENSIONS):
            raise ValueError(f"grade exactly these dimensions: {', '.join(DIMENSIONS)}")
        if any(v not in VERDICTS for v in g["verdicts"].values()):
            raise ValueError("each verdict is A, B or tie")
        k = key[pid]
        res = {d: k["labels"].get(v, "tie") for d, v in g["verdicts"].items()}
        out["results"][pid] = res
        for dim, counted in k["objective"].items():
            if res[dim] != counted:
                out["disputed"].append(
                    {"pair": pid, "dimension": dim, "counted": counted, "graded": res[dim]}
                )
    return out
