"""One structured training objective shared by the workout context, briefing, report and UI.

Pure: no database access. The stored phase stays ``athlete_profile.training_phase``
(``build`` or ``cut``, read by ``autoregulation.load_training_phase``); this module
only turns that value into a single summary so every surface states the same
priorities in the same order. ``cut`` displays as "Performance Cut".
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

OBJECTIVE_VERSION = 1

PACIFIC = ZoneInfo("America/Los_Angeles")


def pacific_today(now: datetime | None = None) -> date:
    """Rob's calendar date in Pacific time; ``now`` (any tz-aware time) is for tests."""
    return (now.astimezone(PACIFIC) if now else datetime.now(PACIFIC)).date()


PHASE_LABELS: dict[str, str] = {"build": "Build", "cut": "Performance Cut"}

# Configured values, shown as references until Rob chooses; never derived here.
CONFIGURED_NON_COURT_CARDIO_MIN_WK = 150

_BUILD_PRIORITIES: tuple[tuple[str, str], ...] = (
    ("safety", "Safety gates, clinical limits and active protocols come first."),
    ("hypertrophy", "Build muscle through per-muscle volume progression."),
    ("recomp", "Strict recomp at maintenance: lean out while building."),
    ("cardio_support", "Cardio supports the lifting and never displaces it."),
)

_CUT_PRIORITIES: tuple[tuple[str, str], ...] = (
    ("safety", "Safety gates, clinical limits and active protocols come first."),
    (
        "retention",
        "Hold absolute strength on the important lifts and aerobic and court "
        "capability during gradual fat loss.",
    ),
    ("hypertrophy", "Discretionary muscle growth, only where recovery allows."),
)

_CUT_SUCCESS = (
    "Stable performance during a verified downward weight and waist trend counts as success. "
    "Strength alone does not show that muscle was kept."
)


def objective_summary(
    phase: str,
    *,
    source: str = "stored",
    emphasis: list[str] | None = None,
) -> dict[str, Any]:
    """Return the shared objective for ``phase``.

    Args:
        phase: ``build`` or ``cut``; anything else is treated as ``build``.
        source: ``stored`` when the phase came from the profile, ``default`` when
            nothing was stored. The phase is never switched on scarce data.
        emphasis: Live emphasis muscles, as display names.

    Returns:
        A JSON-safe dict with the phase, display label, ordered priorities and the
        configured (not suggested) references.
    """
    phase = phase if phase in PHASE_LABELS else "build"
    priorities = _CUT_PRIORITIES if phase == "cut" else _BUILD_PRIORITIES
    summary: dict[str, Any] = {
        "version": OBJECTIVE_VERSION,
        "phase": phase,
        "label": PHASE_LABELS[phase],
        "phase_source": source,
        "priorities": [
            {"rank": i + 1, "code": c, "text": t} for i, (c, t) in enumerate(priorities)
        ],
        "emphasis": list(emphasis or []),
        "configured": {},
        "suggested": [],
        "success_note": None,
    }
    if phase == "cut":
        summary["configured"] = {
            "non_court_cardio_min_wk": CONFIGURED_NON_COURT_CARDIO_MIN_WK,
            "non_court_cardio_status": "configured reference, pending Rob's choice",
        }
        summary["success_note"] = _CUT_SUCCESS
    return summary


def objective_lines(summary: dict[str, Any]) -> list[str]:
    """Prompt lines for the objective, identical wherever it is rendered."""
    src = "" if summary["phase_source"] == "stored" else " (no stored phase; default)"
    lines = [f"OBJECTIVE v{summary['version']}: {summary['label']}{src}. Priorities in order:"]
    lines.extend(f"  {p['rank']}. {p['text']}" for p in summary["priorities"])
    if summary["emphasis"]:
        lines.append(f"  Emphasis muscles: {', '.join(summary['emphasis'])}.")
    cfg = summary["configured"]
    if cfg:
        lines.append(
            f"  Configured reference: {cfg['non_court_cardio_min_wk']} min/week non-court "
            f"cardio ({cfg['non_court_cardio_status']})."
        )
    if summary["success_note"]:
        lines.append(f"  {summary['success_note']}")
    return lines
