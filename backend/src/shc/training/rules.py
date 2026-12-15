"""Versioned registry of the decision rules a plan revision can cite (engine plan, section 2).

One entry per reason code in ``decision._reasons``. Each accepted revision stores the version,
a content hash and the source ids of every rule that fired, so a later edit here cannot
rewrite what an old revision said. Every source starts ``unverified``: nothing in the code has
read the full text yet, so no entry may claim more than that.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from typing import Any, Literal

Basis = Literal["gate", "population_evidence", "personal_experiment", "heuristic"]
Status = Literal["unverified", "verified", "withdrawn"]
Evidence = Literal["not_required", "verified", "unverified", "withdrawn"]

TIME_WINDOW_MIN = 45


@dataclass(frozen=True)
class Threshold:
    name: str
    value: float
    origin: Literal["source", "experiment", "convention", "none"]


@dataclass(frozen=True)
class Source:
    id: str
    url: str
    note: str
    status: Status = "unverified"


@dataclass(frozen=True)
class Rule:
    code: str
    version: int
    basis: Basis
    claim: str
    applicability: str
    allowed_action: str
    fallback: str
    thresholds: tuple[Threshold, ...] = ()
    sources: tuple[Source, ...] = ()
    reviewed_on: str | None = None


_NUNES = Source(
    "nunes-2021",
    "https://pubmed.ncbi.nlm.nih.gov/32077380/",
    "Full text read 2026-12-14: the exercise placed first gains more strength, over 6 to 12 weeks, mostly in untrained adults.",
    status="verified",
)
_MURPHY = Source(
    "murphy-koehler-2022",
    "https://pubmed.ncbi.nlm.nih.gov/34623696/",
    "Full text read 2026-12-14, kept unverified: lean-mass gains impaired and strength not significantly impaired, "
    "but mostly in sedentary adults; strength holding in trained lifters rests on one study pair.",
)
_SCHUMANN = Source(
    "schumann-2022",
    "https://pmc.ncbi.nlm.nih.gov/articles/PMC8891239/",
    "More interference with explosive strength in same-session concurrent training; next-day transfer is indirect.",
)

RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "hold_benchmark",
            2,
            "population_evidence",
            "The lift placed first in a session gains more strength in that lift; keeping the "
            "benchmark first so it compares with last time is a convention.",
            "Evidence is mostly untrained adults over 6 to 12 weeks; it does not address "
            "comparability across sessions.",
            "Keep the benchmark as the opener; never changes load or sets.",
            "Keep the current order unchanged.",
            sources=(_NUNES,),
            reviewed_on="2026-12-14",
        ),
        Rule(
            "cut_priority_retention",
            1,
            "population_evidence",
            "In a Performance Cut the aim is holding strength and conditioning.",
            "Stable lifts alone cannot establish muscle retention.",
            "Word the aim as holding strength; add no automatic extra sets.",
            "Report strength separately and leave body composition uncertain.",
            sources=(_MURPHY,),
            reviewed_on="2026-12-14",
        ),
        Rule(
            "protect_court_slot",
            3,
            "heuristic",
            "A fixed court commitment tomorrow makes lower-body work next to it a stated tradeoff.",
            "The source covers same-session spacing only (nothing at 24 hours or more); "
            "next-day transfer is unsupported and court intensity is unknown.",
            "State the tradeoff and any later slot this week; the scheduler may still place legs before the match.",
            "Schedule as planned and say court intensity is unknown.",
            sources=(_SCHUMANN,),
            reviewed_on="2026-12-14",
        ),
        Rule(
            "gate_limit",
            1,
            "gate",
            "Today's recovery gate caps the session intensity.",
            "Constrains the feasible choices; thresholds are reviewed separately.",
            "Cap intensity at the gate's maximum.",
            "The gate stands; nothing relaxes it.",
        ),
        Rule(
            "trial_protocol",
            1,
            "personal_experiment",
            "An active study needs its lift kept in place.",
            "Applies only to the tested lift and conditions.",
            "Keep the trial lift; rank around it.",
            "Treat the study as inactive and rank without it.",
        ),
        Rule(
            "weekly_volume_owed",
            1,
            "heuristic",
            "The week still owes work to named regions.",
            "A coaching target, not a measured biological limit.",
            "Rank owed regions higher when choosing optional work.",
            "Show the shortfall without adding sets.",
        ),
        Rule(
            "time_window",
            1,
            "heuristic",
            "A short window sizes the session to fit.",
            "An operational cutoff, not a biological limit.",
            "Offer the shortened variant and drop optional work first.",
            "Keep the full session and show its length.",
            thresholds=(Threshold("short_window_minutes", TIME_WINDOW_MIN, "none"),),
        ),
    )
}


def content_hash(rule: Rule) -> str:
    """Short stable hash of the entry's full text; changes whenever any field changes."""
    return hashlib.sha256(json.dumps(asdict(rule), sort_keys=True).encode()).hexdigest()[:16]


def _live(rule: Rule) -> tuple[Source, ...]:
    return tuple(s for s in rule.sources if s.status != "withdrawn")


def evidence_status(rule: Rule) -> Evidence:
    """Whether the rule's evidence permits an evidence-based adjustment.

    Only ``population_evidence`` rules need it. One verified, non-withdrawn source is enough;
    with none, the rule is ``withdrawn`` when every source was pulled, else ``unverified``.
    """
    if rule.basis != "population_evidence":
        return "not_required"
    if any(s.status == "verified" for s in rule.sources):
        return "verified"
    if rule.sources and not _live(rule):
        return "withdrawn"
    return "unverified"


def may_adjust(code: str) -> bool:
    """False when a population-evidence rule has no verified source: apply its fallback."""
    return evidence_status(RULES[code]) in ("not_required", "verified")


def evidence_unknowns(applied_rules: list[dict[str, Any]]) -> list[str]:
    """Record-level unknowns for rules that fired without usable evidence."""
    status = {r["evidence"] for r in applied_rules}
    return [f"evidence_{k}" for k in ("unverified", "withdrawn") if k in status]


def applied(reasons: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The registry entries behind a record's reason codes, frozen at their current text."""
    out = []
    for r in reasons:
        rule = RULES[r["code"]]
        out.append(
            {
                "code": rule.code,
                "version": rule.version,
                "content_hash": content_hash(rule),
                "evidence": evidence_status(rule),
                "source_ids": [s.id for s in _live(rule)],
            }
        )
    return out


def lab_refs(rules: list[dict[str, Any]]) -> list[str]:
    """Sorted unique source ids across the rules that fired."""
    return sorted({sid for r in rules for sid in r["source_ids"]})
