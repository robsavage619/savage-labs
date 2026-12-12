"""Source health: freshness, coverage and the one-line footer."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .models import Records, SourceHealth, SourceRow, SourcesState
from .timeutil import clock_label, minutes_floor

SOURCE_NAMES = {
    "jira": "Jira",
    "github": "GitHub",
    "slack": "Slack",
    "outlook-mail": "Outlook mail",
    "outlook-calendar": "Outlook calendar",
}
STALE_CYCLES = 2


def source_name(source: str) -> str:
    return SOURCE_NAMES.get(source, source)


def health_status(h: SourceHealth, now: datetime) -> str:
    """Classify one source. A known error stales it at once; otherwise two missed cycles."""
    if h.error_class == "revoked":
        return "revoked"
    if h.error_class:
        return "error"
    if h.partial:
        return "partial"
    if h.last_complete_success is None:
        return "unavailable"
    missed = now - h.last_complete_success > timedelta(
        minutes=STALE_CYCLES * h.refresh_interval_minutes
    )
    return "stale" if missed else "fresh"


def _warning(name: str, status: str, h: SourceHealth | None, tz: ZoneInfo) -> str | None:
    if status == "fresh":
        return None
    if status == "unconfigured":
        return f"{name} is not configured"
    last = (
        f"last complete read {clock_label(h.last_complete_success, tz)}"
        if h and h.last_complete_success
        else "no complete read yet"
    )
    text = {
        "partial": f"{name} read was partial; showing the {last}",
        "error": f"{name} refresh failed; showing the {last}",
        "revoked": f"{name} access was revoked; its excerpts are hidden. Reconnect to resume",
        "unavailable": f"{name} is unavailable; {last}",
        "stale": f"{name} is stale; {last}",
    }
    return text[status]


def build_sources(
    records: Records, now: datetime, tz: ZoneInfo
) -> tuple[SourcesState, dict[str, str]]:
    """Return the footer state and a ``source -> worst status`` map."""
    rows: list[SourceRow] = []
    worst: dict[str, str] = {}
    order = ["revoked", "error", "partial", "unavailable", "stale", "fresh"]
    by_source: dict[str, list[SourceHealth]] = {}
    for h in records.source_health.values():
        by_source.setdefault(h.source, []).append(h)
    names = list(records.config.required_sources) + [
        s for s in by_source if s not in records.config.required_sources
    ]
    for source in names:
        hs = sorted(by_source.get(source, []), key=lambda x: x.account)
        if not hs:
            rows.append(
                SourceRow(
                    source=source,
                    account=None,
                    status="unconfigured",
                    last_complete_success=None,
                    last_attempt=None,
                    minutes_since_success=None,
                    warning=_warning(source_name(source), "unconfigured", None, tz),
                )
            )
            worst[source] = "unconfigured"
            continue
        statuses = []
        for h in hs:
            status = health_status(h, now)
            statuses.append(status)
            since = (
                minutes_floor(now - h.last_complete_success) if h.last_complete_success else None
            )
            rows.append(
                SourceRow(
                    source=source,
                    account=h.account,
                    status=status,  # type: ignore[arg-type]
                    last_complete_success=h.last_complete_success,
                    last_attempt=h.last_attempt,
                    minutes_since_success=since,
                    warning=_warning(source_name(source), status, h, tz),
                )
            )
        worst[source] = min(statuses, key=order.index)
    required = records.config.required_sources
    all_current = all(worst.get(s) == "fresh" for s in required) and bool(required)
    if all_current:
        last = min(
            h.last_complete_success
            for h in records.source_health.values()
            if h.source in required and h.last_complete_success
        )
        line = f"All sources current · last refresh {clock_label(last, tz)}"
    else:
        n = sum(1 for s in required if worst.get(s) != "fresh")
        line = f"{n} source{'s' if n != 1 else ''} need attention"
    return SourcesState(rows=rows, all_current=all_current, line=line), worst
