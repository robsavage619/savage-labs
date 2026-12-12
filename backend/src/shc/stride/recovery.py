"""Degraded-state facts for the page: what to warn about and what STRIDE must not claim.

Built only from ``TodayState``. Nothing here fetches or guesses; a missing or stale source is
a warning, never a zero and never an "all clear".
"""

from __future__ import annotations

from typing import Any

from .models import TodayState
from .scenarios import SCENARIOS

AI_UNAVAILABLE = (
    "AI summaries are not connected in this build. Source facts, ranking, calendar and metrics "
    "are shown as read. Replies start empty and stay editable."
)


def recovery_block(state: TodayState, scenario: str | None) -> dict[str, Any]:
    """Banners, the AI fallback label and the claims the page is allowed to make."""
    banners: list[dict[str, Any]] = []
    for row in state.sources.rows:
        if row.warning:
            banners.append(
                {
                    "kind": "source",
                    "source": row.source,
                    "status": row.status,
                    "text": row.warning,
                    "action": {
                        "label": "Reconnect" if row.status in ("revoked", "error") else "Retry",
                        "enabled": False,
                        "why": "Sample data has no live source to refresh.",
                    },
                }
            )
    if state.agenda.free_time_suppressed:
        banners.append(
            {"kind": "calendar", "text": "Free time is hidden because the calendar is not current."}
        )
    if state.needs_review_count:
        banners.append(
            {
                "kind": "review",
                "text": f"{state.needs_review_count} message(s) need a manual look. "
                "They are not counted as FYIs.",
            }
        )
    return {
        "scenario": scenario if scenario in SCENARIOS else None,
        "scenario_label": SCENARIOS.get(scenario or ""),
        "ai": {"available": False, "label": AI_UNAVAILABLE},
        "banners": banners,
        "clear_claim_allowed": state.empty_state == "clear",
        "free_time_claim_allowed": not state.agenda.free_time_suppressed,
    }
