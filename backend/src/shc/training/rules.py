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
"""One entry per rank reason on an exercise-menu pick (``autoregulation.evidence_menu``)."""

_STANDS = "The rejection stands; the plan is refused and nothing is stored."
_OVERRIDE = "The rejection stands unless the named override is supplied; the override is audited."


def _v(
    code: str,
    basis: Basis,
    claim: str,
    applicability: str,
    action: str,
    *thresholds: Threshold,
    fallback: str = _STANDS,
) -> Rule:
    return Rule(code, 1, basis, claim, applicability, action, fallback, thresholds=thresholds)


_conv = "convention"
VALIDATOR_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        _v(
            "validate_hevy_catalog",
            "gate",
            "A plan may only name exercises that exist in Rob's Hevy catalog, so every set can be logged and read by e1RM, plateau and volume signals.",
            "A data-integrity guard; it says nothing about the exercise's merit.",
            "Refuse a plan naming an exercise outside the catalog.",
        ),
        _v(
            "validate_equipment_available",
            "gate",
            "A plan may not name equipment recorded as unavailable, or a lift that loads a joint reported hurting.",
            "equipment_unavailable rows, plus journal pain of 2/3 or worse in the last 3 days.",
            "Refuse a plan naming an unavailable movement.",
        ),
        _v(
            "validate_per_hand_max",
            "gate",
            "A dumbbell or cable load above what one hand can hold is a logging error, not a prescription.",
            "Applies to per-hand lifts only; bilateral lifts are exempt.",
            "Refuse a per-hand weight over the maximum.",
            Threshold("max_per_hand_lb", 105.0, _conv),
        ),
        _v(
            "validate_rest_label",
            "gate",
            "A plan labelled rest carries no load and no stimulating effort, so the label cannot hide a real session.",
            "Exempts rest plans from the RPE and ceiling checks, so the label must be earned.",
            "Refuse a rest plan with a load or an effort at or above the stimulating RPE.",
            Threshold("stimulating_rpe", 6.0, "none"),
        ),
        _v(
            "validate_set_cap",
            "heuristic",
            "A session is capped at the working sets Rob finishes; prose-only limits ran 20 sets against a 16 target.",
            "Counts every working set, a one-arm set in full, warm-ups excluded; applies to rest plans too.",
            "Refuse a plan over the cap.",
            Threshold("session_set_target", 16, "none"),
        ),
        _v(
            "validate_reentry_set_cap",
            "heuristic",
            "A session in a return-from-layoff week is capped at 12 working sets; the prompt asked for 10-12 and nothing enforced it.",
            "Applies only when the day's gates flag a re-entry week (a gap of 14 days or more); the 12 is the top of the prompt's range, with no recorded origin.",
            "Refuse a re-entry plan over the cap.",
            Threshold("reentry_set_cap", 12, "none"),
        ),
        _v(
            "validate_duration_cap",
            "heuristic",
            "A session longer than the window is over-prescribed.",
            "Reads the plan's own estimated duration; it does not check the sets add up to it.",
            "Refuse a plan estimated over the window.",
            Threshold("max_session_min", 75, _conv),
        ),
        _v(
            "validate_intensity_gate",
            "gate",
            "A plan's intensity may not exceed the day's DailyState gate.",
            "An override_reason raises the ceiling one tier only; the load ceiling stays on the true gate.",
            "Refuse a plan above the gate, after any one-tier override.",
            fallback=_OVERRIDE,
        ),
        _v(
            "validate_forbidden_group",
            "gate",
            "An exercise in a rest-gated muscle group may not be programmed that day.",
            "Uses the exercise's mapped group; a group named in override_muscle_groups is exempt.",
            "Refuse an exercise whose group is gated.",
            fallback=_OVERRIDE,
        ),
        _v(
            "validate_rest_gated_muscle",
            "gate",
            "An exercise whose primary muscle is rest-gated may not be programmed that day.",
            "Reads primary muscles from exercise_muscle; secondary credit does not trigger it.",
            "Refuse an exercise that directly trains a gated muscle.",
            fallback=_OVERRIDE,
        ),
        _v(
            "validate_hinge_gate",
            "gate",
            "A hip-hinge pattern is blocked while the posterior chain is rest-gated, whatever the lift is called.",
            "Classified by movement pattern, so a machine variant is blocked too.",
            "Refuse a hinge exercise on a gated day.",
        ),
        _v(
            "validate_rpe_cap",
            "gate",
            "No exercise may target an effort above the day's cap, with or without a load.",
            "The cap is derived from the day's intensity gate.",
            "Refuse an exercise whose target RPE exceeds the cap.",
        ),
        _v(
            "validate_z2_only",
            "gate",
            "On a possible-illness day only easy aerobic work is allowed.",
            "Set by the skin-temperature signal; override_reason lifts it when Rob confirms he is well.",
            "Refuse a loaded or hard exercise on a Z2-only day.",
            Threshold("z2_only_max_rpe", 5.0, "none"),
            fallback=_OVERRIDE,
        ),
        _v(
            "validate_deload",
            "heuristic",
            "A required deload week caps the plan at moderate intensity and an RPE ceiling.",
            "Fires on the e1RM-regression deload flag, which overrides a higher readiness-driven gate.",
            "Refuse a deload-week plan above moderate or above the RPE ceiling.",
            Threshold("deload_plan_max_rpe", 7.0, "none"),
            Threshold("deload_exercise_rpe_cap", 6.0, "none"),
        ),
        _v(
            "validate_effort_ceiling",
            "heuristic",
            "A load may not exceed the weight the day's effort cap implies for the prescribed reps against the current e1RM.",
            "Reps are capped at 12 in the formula, so the ceiling is flat on high-rep lifts; the e1RM is a model estimate.",
            "Refuse a load above the ceiling.",
            Threshold("tolerance_ratio", 1.03, _conv),
            Threshold("rep_cap", 12, "none"),
        ),
        _v(
            "validate_rpe_coherence",
            "heuristic",
            "A set's weight must imply an effort close to its labelled RPE, so the label cannot hide a trivially light set.",
            "One-directional: only a load too light for its label is rejected. Skipped on deload days and when no weight is given.",
            "Refuse a set whose weight implies an RPE more than the tolerance below its label.",
            Threshold("tolerance_rpe", 1.5, _conv),
        ),
        _v(
            "validate_clinical_absolute",
            "gate",
            "An absolute clinical contraindication permits rest or recovery only.",
            "Read from the clinical profile and recent labs; the cap text names the cause.",
            "Refuse any non-rest plan.",
        ),
        _v(
            "validate_clinical_no_high",
            "gate",
            "A relative clinical contraindication forbids high intensity.",
            "Read from the clinical profile and recent labs.",
            "Refuse a high-intensity plan.",
        ),
        _v(
            "validate_clinical_set_cap",
            "gate",
            "A relative clinical contraindication caps total working sets.",
            "Read from the clinical profile and recent labs.",
            "Refuse a plan over the clinical set cap.",
        ),
        _v(
            "validate_rep_window",
            "heuristic",
            "Reps for a curated exercise must sit inside its evidence-based window, with a small tolerance.",
            "The window comes from exercise_science; the tolerance has no recorded origin.",
            "Refuse reps more than 2 below or 3 above the window.",
            Threshold("low_tolerance_reps", 2, "none"),
            Threshold("high_tolerance_reps", 3, "none"),
        ),
        _v(
            "validate_muscle_target_cap",
            "heuristic",
            "Direct sets for a muscle may not exceed the weekly target the engine set, plus one.",
            "Counts primary-role sets only; synergist spillover is not counted. The target comes from performance and recovery.",
            "Refuse a plan whose direct sets exceed target plus the margin.",
            Threshold("margin_sets", 1.0, "none"),
        ),
        _v(
            "validate_off_split",
            "heuristic",
            "A session may not load, with two or more direct sets, a muscle the recommended split did not program this week.",
            "Direct sets only; applies when the engine's split is available.",
            "Refuse a session that loads an unprogrammed muscle.",
            Threshold("off_split_sets", 2.0, "none"),
        ),
        _v(
            "validate_emphasis_absence",
            "heuristic",
            "A session for a region may not skip an ungated emphasis muscle that has an ADD prescription.",
            "Needs a meaningful dose for the region and no override_reason.",
            "Refuse a session that gives an emphasis muscle no direct set.",
            Threshold("meaningful_dose_sets", 4, "none"),
            fallback=_OVERRIDE,
        ),
        _v(
            "validate_session_design",
            "heuristic",
            "The session must follow the designed day, its anchor lift, rep bounds and order.",
            "Delegated to session_design.check_session, whose individual problems are not registered here.",
            "Refuse a session that departs from the design.",
        ),
        _v(
            "midday_intensity_gate",
            "gate",
            "A midday session's intensity may not exceed the day's DailyState gate.",
            "Midday sessions only.",
            "Refuse a midday session above the gate.",
        ),
        _v(
            "midday_active_as_passive",
            "gate",
            "Active exercise may not be labelled passive recovery.",
            "Midday sessions only.",
            "Refuse active work labelled passive or on a rest-gated day.",
        ),
        _v(
            "midday_session_type",
            "gate",
            "Strength or cardio activities need a workout or mixed session type.",
            "Midday sessions only.",
            "Refuse training activities typed as recovery.",
        ),
        _v(
            "midday_deload",
            "gate",
            "On a deload day a midday session stays low intensity with no extra lifting.",
            "Midday sessions only.",
            "Refuse extra lifting or intensity above low.",
        ),
        _v(
            "midday_acwr_passive",
            "heuristic",
            "Above the conditioning forbid cutoff a midday session carries no cardio or court work.",
            "Reads the conditioning ACWR on the live uncoupled scale and the same personalized cutoff as the leg gate; lifting is judged on the resistance arm instead.",
            "Refuse midday cardio and court work above the cutoff.",
            Threshold("conditioning_acwr_forbid", 1.8, "none"),
        ),
        _v(
            "midday_acwr_no_lift",
            "heuristic",
            "Above the moderate resistance cutoff a midday session carries no lifting.",
            "Reads the resistance ACWR on the live uncoupled scale, where the day's own gate starts capping intensity; intensity is capped by that gate, not here.",
            "Refuse midday lifting above the cutoff.",
            Threshold("resistance_acwr_moderate", 1.5, "none"),
        ),
        _v(
            "midday_lower_body_gate",
            "gate",
            "A rest-gated lower body blocks midday cardio.",
            "Midday sessions only.",
            "Refuse midday cardio on a lower-body-gated day.",
        ),
        _v(
            "midday_clinical",
            "gate",
            "A clinical restriction blocks midday activity or high intensity.",
            "Read from the clinical profile.",
            "Refuse a midday session the clinical cap forbids.",
        ),
        _v(
            "midday_spacing",
            "heuristic",
            "Midday lifting needs a gap after an earlier lifting session.",
            "Looks at sets logged today.",
            "Refuse midday lifting within the gap.",
            Threshold("min_gap_hours", 4, "none"),
        ),
        _v(
            "midday_readiness_acwr",
            "heuristic",
            "Midday lifting needs green readiness and a known resistance ACWR at or below the cutoff.",
            "A missing resistance ACWR counts as not verified.",
            "Refuse midday lifting without both.",
            Threshold("resistance_acwr_moderate", 1.5, "none"),
        ),
        _v(
            "midday_different_groups",
            "heuristic",
            "Midday lifting must target different muscle groups from the earlier lift.",
            "Midday sessions only.",
            "Refuse an exercise that repeats a morning group.",
        ),
        _v(
            "midday_set_cap",
            "heuristic",
            "Midday lifting is capped at a small number of working sets.",
            "Midday sessions only.",
            "Refuse a midday strength plan over the cap.",
            Threshold("max_sets", 10, "none"),
        ),
    )
}
"""One entry per ``GateViolation`` code the planner and midday validators raise.

A refusal cites its code in the 409 text. A rejected plan stores no record, so these entries are
reached by that code and by the source scan in ``test_validator_rules``, not by a decision record.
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


LANDMARK_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "landmarks_population",
            1,
            "heuristic",
            "The muscle's weekly minimum, average and maximum recoverable sets come from fixed population norms, not from Rob's own training.",
            "Seeded in migration 0040 from Renaissance Periodization norms. That source has not been read for this registry, and the numbers are not personal.",
            "Set the weekly target inside the landmarks the claim names.",
            "The landmarks stand; no evidence gate applies to them.",
        ),
        Rule(
            "landmarks_personal",
            1,
            "personal_experiment",
            "The muscle's minimum and maximum are fitted to Rob's own productive weeks: the 20th and 80th percentile of weekly volume in weeks scored 3.0 or better.",
            "Needs enough scored weeks and enough spread in weekly volume; no origin is recorded for the cutoffs.",
            "Set the weekly target inside the landmarks the claim names.",
            "The fit stands; a fitted maximum below the floor falls back to the population landmarks.",
            thresholds=(
                Threshold("min_scored_weeks", 10, "none"),
                Threshold("min_volume_spread_sets", 4, "none"),
                Threshold("productive_score", 3.0, "none"),
            ),
        ),
        Rule(
            "landmarks_personal_floored",
            1,
            "heuristic",
            "The fitted maximum was at or below half the population maximum, so the population landmarks replace it: the muscle may be undertrained rather than limited.",
            "A fitted value is never lowered by the floor. No origin is recorded for the one-half cutoff.",
            "Set the weekly target inside the landmarks the claim names.",
            "The floor stands; nothing relaxes it.",
            thresholds=(Threshold("fitted_to_population_max_ratio", 0.5, "none"),),
        ),
    )
}


MESO_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "scoring_e1rm_estimate",
            1,
            "heuristic",
            "A lift's strength is estimated from its logged sets with the Epley formula, reps capped and reps in reserve credited, and a point far from the median is dropped.",
            "Epley overestimates at higher reps; the cap and the outlier cutoff have no recorded origin. The estimate is a model of strength, not a measurement of it.",
            "Score the muscle's progress from this estimate.",
            "The estimate stands; a lift with too few clean points is not scored.",
            thresholds=(
                Threshold("epley_rep_cap", 12, "none"),
                Threshold("max_rir_credit", 3, "none"),
                Threshold("median_deviation", 0.35, "none"),
            ),
        ),
        Rule(
            "scoring_trend_bands",
            1,
            "heuristic",
            "A muscle's progress score from 1 to 5 comes from the fitted weekly trend of its lifts' estimated strength, over a window that grows with the history.",
            "The score names Israetel's 1-5 scale; the band edges and the window lengths are not cited. Three completed weeks are the minimum.",
            "Score the muscle and let the weekly volume rule read the score.",
            "The score stands; a muscle with too few weeks is not scored and its volume rule falls back.",
            thresholds=(
                Threshold("progressing_pct_per_week", 0.5, "none"),
                Threshold("regressing_pct_per_week", -0.5, "none"),
                Threshold("strongly_regressing_pct_per_week", -1.0, "none"),
                Threshold("min_weeks", 3, "none"),
            ),
        ),
        Rule(
            "meso_block_length",
            1,
            "heuristic",
            "A training block runs seven accumulation weeks before its deload week.",
            "Raised from five weeks on 2026-07-28 at Rob's request; no study backs the length.",
            "Place the session inside the block's week count.",
            "The length stands; nothing relaxes it.",
            thresholds=(Threshold("planned_weeks", 7, "convention"),),
        ),
        Rule(
            "meso_rpe_ramp",
            1,
            "heuristic",
            "The target effort band rises week by week across a block and drops in its deload week; the day's recovery gates cap it when lower.",
            "A reps-in-reserve periodization heuristic with no citation.",
            "Set the effort band the block's week names.",
            "The band stands; the day's gate cap always wins when lower.",
            thresholds=(
                Threshold("start_band_low", 7.0, "none"),
                Threshold("end_band_high", 9.5, "none"),
                Threshold("deload_band", 6.0, "none"),
            ),
        ),
    )
}


SESSION_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "session_rotation",
            1,
            "heuristic",
            "The session day follows an Upper-A, Lower-A, Upper-B, Lower-B rotation, with a three-day cycle until enough sessions are logged for four.",
            "The four-day split needs 16 sessions in 28 days, a comment-only rule; the 48-hour same-region gap names a vault note that has not been read for this registry.",
            "Name the session day the rotation gives.",
            "The rotation stands unless an override reason is supplied and recorded.",
            thresholds=(
                Threshold("four_day_min_sessions_28d", 16, "none"),
                Threshold("same_region_gap_hours", 48, "none"),
            ),
        ),
        Rule(
            "session_window",
            1,
            "heuristic",
            "The minutes available set how many working sets fit: the session set target scaled by the 75-minute budget, never past 75 minutes.",
            "The 75-minute budget, the 16-set target and the trim floor have no recorded origin; the cap is the sets Rob finishes, not a physiological limit.",
            "Size the session to the sets the window allows.",
            "The window stands; a plan over it is refused.",
            thresholds=(
                Threshold("default_session_min", 75, "none"),
                Threshold("session_set_target", 16, "none"),
                Threshold("min_trimmed_sets", 2, "none"),
            ),
        ),
        Rule(
            "session_trim_order",
            1,
            "heuristic",
            "When a session is shortened the benchmark stays, then time-sensitive lifts, then compounds, then priority isolation, then the rest; core and optional work goes first.",
            "A ranking written into the code with no recorded origin; it is a rule for what to protect, not evidence that the dropped work matters less.",
            "Keep the protected lifts and drop or trim the rest in this order.",
            "The order stands; nothing relaxes it.",
            thresholds=(Threshold("short_window_min", 30, "none"),),
        ),
    )
}


LOAD_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "load_per_hand",
            1,
            "heuristic",
            "A dumbbell or two-stack cable lift is read as the load in one hand: the logged number is the per-hand weight, never halved.",
            "The reading is name-based, and a few lifts logged as a two-dumbbell total before a cutoff date are the exception. The 105 lb one-hand maximum is Rob's own statement, not a study.",
            "Prescribe and compare the lift's load per hand.",
            "The logged weight stands as the per-hand load; an impossible value is a data error to fix at the source.",
            thresholds=(Threshold("max_per_hand_lb", 105, "none"),),
        ),
        Rule(
            "load_unilateral_half_set",
            1,
            "heuristic",
            "A set logged on one side, a lift named Left or Right, counts as half a set toward a muscle's weekly volume.",
            "Each such set works one limb of a pair; the half weight is a counting convention with no study behind it.",
            "Count the side-tagged set at half in the weekly volume.",
            "Counting both sides in full would double the muscle's volume, so the half weight stands.",
            thresholds=(Threshold("unilateral_set_weight", 0.5, "convention"),),
        ),
    )
}


RANK_RULES: dict[str, Rule] = {
    r.code: r
    for r in (
        Rule(
            "schedule_rank_trial_coverage",
            1,
            "heuristic",
            "Among legal weekly schedules, the one that gives an active trial the occurrences it still needs ranks first, then the one that keeps a held anchor lift.",
            "A lexicographic order written into the scheduler, with no recorded origin; the trial hold is per week, and the scheduler is a shadow that changes no plan.",
            "Prefer the schedule that covers the trial and the held anchor.",
            "The order stands; a schedule that cannot cover them is still offered, ranked lower.",
            thresholds=(Threshold("trial_hold_per_week", 2, "none"),),
        ),
        Rule(
            "schedule_rank_owed_volume",
            1,
            "heuristic",
            "Among legal weekly schedules, the one that leaves the least owed volume uncovered ranks next, priority muscles before the rest.",
            "Capacity is counted in credited sets per region; the order of priority before other is a choice, not a finding.",
            "Prefer the schedule that covers more of the owed sets.",
            "The order stands; a week with no owed volume gets no session.",
        ),
        Rule(
            "schedule_rank_court_adjacency",
            1,
            "heuristic",
            "Among schedules that cover the same volume, the one with less lower-body work on or before a fixed court day ranks higher.",
            "A preference only, not a ban: the scheduler's own docstring says so, and the key sits below coverage so it never costs a set.",
            "Prefer lower work away from a fixed court day when coverage is equal.",
            "The lower session stays if moving it would cost coverage.",
        ),
        Rule(
            "schedule_rank_stability",
            1,
            "heuristic",
            "Last, the schedule that changes the fewest already-accepted plans ranks higher, then the one that keeps the Upper-A, Lower-A, Full Body order, then the earlier date and key.",
            "Stability and rotation order are conveniences for the reader; the final date and key tie-break exists only so the same inputs always give the same schedule.",
            "Prefer the schedule that moves the fewest accepted plans.",
            "The order stands; nothing outranks coverage.",
        ),
    )
}


def applied(
    reasons: list[dict[str, Any]],
    caps: list[str] | None = None,
    codes: list[str] | None = None,
) -> list[dict[str, Any]]:
    """The registry entries behind a record's reason codes, fired gate caps and volume or selection codes, frozen as is."""
    out = []
    entries = [RULES[r["code"]] for r in reasons]
    entries += [CAP_RULES[c] for c in dict.fromkeys(caps or []) if c in CAP_RULES]
    detail = (
        VOLUME_RULES
        | SELECTION_RULES
        | LANDMARK_RULES
        | MESO_RULES
        | SESSION_RULES
        | LOAD_RULES
        | RANK_RULES
    )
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
