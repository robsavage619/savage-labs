"""Synthetic failures for the sample build (sample only, never live).

Each scenario returns changed records and clock so every degraded state can be exercised
without a real provider. Applied inside the local service; a live build has no scenarios.
"""

from __future__ import annotations

from datetime import datetime

from .fixture import t
from .models import Records

SCENARIOS: dict[str, str] = {
    "stale_calendar": "Calendar last read at 8:00 AM",
    "slack_revoked": "Slack access revoked",
    "jira_partial": "Jira read was partial",
    "all_failed": "Every source failed to refresh",
    "resume_1002": "Laptop woke at 10:02 AM",
}


def apply_scenario(name: str | None, records: Records, now: datetime) -> tuple[Records, datetime]:
    """Return ``records`` and ``now`` with the named failure applied; unknown names change nothing."""
    if name not in SCENARIOS:
        return records, now
    health = dict(records.source_health)
    for key, h in records.source_health.items():
        if name == "stale_calendar" and h.source == "outlook-calendar":
            health[key] = h.model_copy(update={"last_complete_success": t(8, 0)})
        elif name == "slack_revoked" and h.source == "slack":
            health[key] = h.model_copy(update={"error_class": "revoked"})
        elif name == "jira_partial" and h.source == "jira":
            health[key] = h.model_copy(update={"partial": True})
        elif name == "all_failed":
            health[key] = h.model_copy(update={"error_class": "timeout"})
    return records.model_copy(update={"source_health": health}), t(
        10, 2
    ) if name == "resume_1002" else now
