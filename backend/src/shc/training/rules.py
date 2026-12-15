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


CAP_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "whoop_stale_cap",
            1,
            "heuristic",
            "WHOOP recovery older than two days caps intensity at moderate while the HRV, skin-temperature and SpO2 caps cannot see.",
            "A data-freshness guard; it says nothing about recovery itself.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("stale_days", 2, "none"),),
        ),
        Rule(
            "hrv_red_cap",
            1,
            "heuristic",
            "HRV more than 1.5 standard deviations below baseline caps intensity at low.",
            "A personal-baseline deviation with no recorded origin for the cutoff.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("hrv_sigma", -1.5, "none"),),
        ),
        Rule(
            "skin_temp_fever_cap",
            1,
            "heuristic",
            "A skin-temperature rise of 2.0 F or more above baseline caps intensity at low and limits the day to easy aerobic work.",
            "Smaller rises are a note only; the code's own replay found they did not predict sick days.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("fever_delta_f", 2.0, "none"),),
        ),
        Rule(
            "spo2_cap",
            1,
            "gate",
            "Overnight SpO2 below 92% caps intensity at low.",
            "The code calls 92% a clinical threshold; no source is recorded.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("spo2_pct", 92.0, "none"),),
        ),
        Rule(
            "rr_sentinel_cap",
            1,
            "heuristic",
            "A respiratory-rate rise of 1.0 breath per minute or more, corroborated by another recovery signal, caps intensity at moderate.",
            "The code cites Bourdillon for the cutoffs; that paper has not been read for this registry. A lone or smaller rise is a note.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(
                Threshold("cap_bpm", 1.0, "source"),
                Threshold("note_bpm", 0.5, "source"),
            ),
        ),
        Rule(
            "sleep_fragmented_cap",
            1,
            "heuristic",
            "Two or more fragmented-sleep markers cap intensity at moderate; one marker is a note.",
            "Single markers can be off at baseline, so one alone is not acted on. The cycle floor cites Vitale 2019 in the code, unread here.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(
                Threshold("markers_needed", 2, "convention"),
                Threshold("cycles_floor", 4.0, "source"),
                Threshold("disturbances", 12.0, "none"),
                Threshold("efficiency_pct", 75.0, "none"),
                Threshold("performance_pct", 60.0, "none"),
            ),
        ),
        Rule(
            "illness_flag_rest",
            1,
            "gate",
            "A self-reported illness flag makes the day a rest day.",
            "Self-report: the athlete sets the flag.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
        ),
        Rule(
            "resistance_acwr_rest_cap",
            1,
            "heuristic",
            "Resistance ACWR above 2.0 caps intensity at low, never rest.",
            "A fixed fatigue heuristic (Gabbett bands used as priors), not a validated injury-risk gate; never personalized.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("acwr", 2.0, "convention"),),
        ),
        Rule(
            "resistance_acwr_low_cap",
            1,
            "heuristic",
            "Resistance ACWR above 1.8 caps intensity at low.",
            "A fixed fatigue heuristic, not a validated injury-risk gate; never personalized.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("acwr", 1.8, "convention"),),
        ),
        Rule(
            "resistance_acwr_moderate_cap",
            1,
            "heuristic",
            "Resistance ACWR above 1.5 caps intensity at moderate.",
            "A fixed fatigue heuristic, not a validated injury-risk gate; never personalized.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("acwr", 1.5, "convention"),),
        ),
        Rule(
            "readiness_yellow_cap",
            1,
            "heuristic",
            "A yellow readiness tier caps intensity at moderate only when it reflects a real negative deviation.",
            "The score floor and HRV step are reasoned in a code comment; the tier floors have no recorded origin.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(
                Threshold("score_floor", 50.0, "convention"),
                Threshold("hrv_sigma", -1.0, "convention"),
                Threshold("green_floor", 67.0, "none"),
                Threshold("yellow_floor", 34.0, "none"),
            ),
        ),
        Rule(
            "readiness_red_cap",
            1,
            "heuristic",
            "A red readiness tier caps intensity at low.",
            "The tier floor has no recorded origin.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(Threshold("yellow_floor", 34.0, "none"),),
        ),
        Rule(
            "soreness_subjective_cap",
            1,
            "heuristic",
            "Acute soreness in a muscle group with no objective under-recovery caps intensity at moderate and does not forbid the group.",
            "Soreness is the weakest recovery signal; the code cites Damas 2016 for that, unread here.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(
                Threshold("acute_severity", 3, "source"),
                Threshold("corroborating_hrv_sigma", -1.0, "none"),
            ),
        ),
        Rule(
            "soreness_moderate_cap",
            1,
            "heuristic",
            "Moderate soreness in two or more muscles of a group caps intensity at moderate.",
            "Soreness is the weakest recovery signal; the code cites Damas 2016 for the severity bands, unread here.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
            thresholds=(
                Threshold("moderate_severity", 2, "source"),
                Threshold("muscles_needed", 2, "convention"),
            ),
        ),
        Rule(
            "travel_cap",
            1,
            "heuristic",
            "A travel day caps intensity at moderate.",
            "No origin recorded for the cap.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
        ),
        Rule(
            "recovery_missing_cap",
            1,
            "heuristic",
            "No recovery data at all caps intensity at moderate until it is verified manually.",
            "A missing-data guard; no origin recorded.",
            "Cap intensity at the level the claim names.",
            "The cap stands; nothing relaxes it.",
        ),
    )
}
"""One entry per cap in ``metrics._gates``, cited by a record through its ``gate_cap`` facts.

Kept apart from ``RULES`` because a cap is not a reason code a plan displays. None is
``population_evidence``: a safety cap must never switch off for want of a verified paper.
"""


VOLUME_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "volume_deload",
            1,
            "heuristic",
            "A deload week roughly halves a muscle's sets, never below 40% of its minimum effective volume.",
            "The 40% floor cites Renaissance Periodization in the code, unread here; the halving has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("floor_fraction_of_mev", 0.4, "source"),
                Threshold("halving", 0.5, "none"),
            ),
        ),
        Rule(
            "volume_regressing",
            1,
            "heuristic",
            "A muscle whose strength is regressing (performance score 2 or lower) is cut toward its productive floor, or built up to it when below.",
            "The score cutoff has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("perf_max", 2, "none"),),
        ),
        Rule(
            "volume_under_recovered",
            1,
            "heuristic",
            "Soreness at or above the block level backs a muscle off one set, never below its floor, and never raises it, even toward its floor.",
            "Soreness is a weak recovery signal; the cutoff has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("soreness_block", 2.0, "none"),),
        ),
        Rule(
            "volume_ceiling_hold",
            1,
            "heuristic",
            "A muscle at its ceiling holds there; the ceiling is MAV in a cut phase and MRV otherwise.",
            "The code cites Helms 2018 for the lower cut-phase ceiling, unread here.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "volume_leg_interference_hold",
            1,
            "heuristic",
            "High conditioning load holds a lower-body muscle where it is.",
            "The cutoff is a documented heuristic (engine invariant 7), not fitted.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("conditioning_acwr", 1.5, "convention"),),
        ),
        Rule(
            "volume_maintenance_topup",
            1,
            "heuristic",
            "A maintenance-tier muscle below its maintenance volume is topped up to it.",
            "Maintenance volume of 2 sets cites a vault note in the code, unread here.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("mv_sets", 2, "source"),),
        ),
        Rule(
            "volume_maintenance_hold",
            1,
            "heuristic",
            "A maintenance-tier muscle at or above its maintenance volume holds where it is; it is never added to.",
            "Maintenance volume of 2 sets cites a vault note in the code, unread here.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("mv_sets", 2, "source"),),
        ),
        Rule(
            "volume_progressing_add",
            1,
            "heuristic",
            "A muscle whose strength is progressing (performance score 4 or higher) adds sets toward its ceiling, two for an emphasis muscle.",
            "The score cutoff is a documented heuristic (engine invariant 2); the step sizes have no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("perf_min", 4, "convention"),
                Threshold("emphasis_step", 2, "none"),
                Threshold("step", 1, "none"),
            ),
        ),
        Rule(
            "volume_stall_load_not_sets",
            1,
            "heuristic",
            "A stalled muscle with sustained effort headroom holds its sets and raises load instead.",
            "The headroom cutoff has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("rpe_drift_mean", -0.75, "none"),),
        ),
        Rule(
            "volume_stall_ramp",
            1,
            "heuristic",
            "A stalled muscle without effort headroom adds a set, two for an emphasis muscle, to break the stall.",
            "The step sizes have no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("perf", 3, "none"),
                Threshold("emphasis_step", 2, "none"),
                Threshold("step", 1, "none"),
            ),
        ),
        Rule(
            "volume_below_floor_ramp",
            1,
            "heuristic",
            "With no performance signal, a muscle below its floor ramps up to it.",
            "The emphasis floor (midpoint of MEV and MAV) comes from a panel review noted in the code.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "volume_in_range_hold",
            1,
            "heuristic",
            "With no clear signal and the muscle in range, volume holds while data accrues.",
            "No origin recorded.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "volume_rpe_damped",
            1,
            "heuristic",
            "Sustained effort drift damps a set change toward zero, never below one set on an add.",
            "The damper's size and floor have no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("factor_min", 0.5, "none"),
                Threshold("min_drift", 0.8, "none"),
            ),
        ),
        Rule(
            "volume_add_capped",
            1,
            "heuristic",
            "Below the confidence bar a large add is capped at one set.",
            "The bar has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("large_add_confidence_bar", 0.22, "none"),),
        ),
        Rule(
            "volume_add_shrunk",
            1,
            "heuristic",
            "Low confidence or low past accuracy shrinks an add.",
            "Full confidence was calibrated in the code from the confidence ramp at 10 scored weeks; the accuracy hedge has no recorded origin.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("full_confidence", 0.3, "convention"),
                Threshold("accuracy_hedge", 0.55, "none"),
            ),
        ),
        Rule(
            "volume_progress_floor",
            1,
            "heuristic",
            "A progressing muscle always keeps at least a one-set add despite low confidence.",
            "A documented heuristic (engine invariant 2).",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("perf_min", 4, "convention"),
                Threshold("floor_sets", 1, "convention"),
            ),
        ),
        Rule(
            "volume_emphasis_court_floor",
            1,
            "heuristic",
            "An emphasis lower-body muscle is floored at its minimum effective volume even when court load would freeze it.",
            "A documented invariant against silently under-training an emphasis muscle.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "volume_mev_initialize",
            1,
            "heuristic",
            "A muscle below its minimum effective volume is initialized straight to it, ignoring the weekly step limit.",
            "No origin recorded.",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "volume_step_clamped",
            1,
            "heuristic",
            "The weekly change is limited to a fixed number of sets up and down.",
            "The limits come from a panel review noted in the code (Renaissance Periodization's accumulation range).",
            "Set the weekly target the claim names.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(
                Threshold("max_weekly_add", 2, "convention"),
                Threshold("max_weekly_cut", 4, "convention"),
            ),
        ),
    )
}
"""One entry per branch (and per adjustment on top of it) in ``autoregulation._decide``.

A prescription names its branch in ``rule`` and its adjustments in ``modifiers``. Nothing in a
plan record cites these yet: ``decision_build`` never passes the owed regions, so the record
has no volume facts to attach them to.
"""


SELECTION_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "select_swapped_in",
            1,
            "heuristic",
            "A lift that plateaued, or held its head past the rotation window, is replaced by an alternative for the same head inside the science band.",
            "The band (never into a shortened position, at most one fatigue tier lower) and the rotation window cite vault notes in the code, unread here.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("rotate_after_weeks", 6, "convention"),),
        ),
        Rule(
            "select_swap_candidate",
            1,
            "heuristic",
            "The lift displaced by a swap is shown as swap-eligible with the reason, so it stays visible.",
            "Same band and window as a swap.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("rotate_after_weeks", 6, "convention"),),
        ),
        Rule(
            "select_held_no_alternative",
            1,
            "heuristic",
            "A plateaued or long-held lift stays in the menu when no alternative for its head fits the science band.",
            "Typical of a heavy compound that is the only option for its head.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("rotate_after_weeks", 6, "convention"),),
        ),
        Rule(
            "select_trial_unverified",
            1,
            "heuristic",
            "A head with no recently logged option leads with its best candidate, tagged as a trial to verify the equipment exists.",
            "Availability is inferred from logging recency, not from the gym.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "select_past_rotation_window",
            1,
            "heuristic",
            "A progressing lift held past the rotation window is flagged so the menu prefers an alternative above it.",
            "The window cites a vault note in the code, unread here.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("rotate_after_weeks", 6, "convention"),),
        ),
        Rule(
            "select_kept_progressing",
            1,
            "heuristic",
            "A lift with a rising strength trend is kept.",
            "The trend comes from the e1RM fit; no cutoff beyond that.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "select_stalled_swap_eligible",
            1,
            "heuristic",
            "A lift whose strength trend has stalled is swap-eligible.",
            "The stall call comes from the e1RM trend bands, which have no recorded origin.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "select_regressing_swap_eligible",
            1,
            "heuristic",
            "A lift whose strength trend is falling is swap-eligible.",
            "The regression call comes from the e1RM trend bands, which have no recorded origin.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "select_young_building_signal",
            1,
            "heuristic",
            "A lift with under 3 weeks of data is kept while its signal builds.",
            "The 3-week minimum has no recorded origin.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("min_weeks", 3, "none"),),
        ),
        Rule(
            "select_stale_trend",
            1,
            "heuristic",
            "A lift not trained recently has no live trend, so none is read.",
            "The staleness window has no recorded origin.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
            thresholds=(Threshold("stale_weeks", 6, "none"),),
        ),
        Rule(
            "select_untrained_verify",
            1,
            "heuristic",
            "A lift with no logs is shown as untrained, to verify the equipment exists.",
            "No trend exists to read.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
        Rule(
            "select_kept",
            1,
            "heuristic",
            "A lift with no stronger call is kept as listed.",
            "The fallback when no rank reason applies.",
            "Show the rank reason on the menu entry; the choice of exercise is made elsewhere.",
            "The branch stands; no evidence gate applies to it.",
        ),
    )
}
"""One entry per rank reason on an exercise-menu pick (``autoregulation.evidence_menu``).

Each pick carries its code in ``rule``. The planner's validators (about 35 ``GateViolation`` sites with
free-text messages) are not registered: they reject plans and leave no record to attach a code to.
"""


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


def applied(
    reasons: list[dict[str, Any]],
    caps: list[str] | None = None,
    codes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """The registry entries behind a record's reason codes, fired gate caps and volume or selection codes, frozen as is."""
    out = []
    entries = [RULES[r["code"]] for r in reasons]
    entries += [CAP_RULES[c] for c in dict.fromkeys(caps or []) if c in CAP_RULES]
    detail = VOLUME_RULES | SELECTION_RULES
    entries += [detail[c] for c in dict.fromkeys(codes or []) if c in detail]
    for rule in entries:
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
