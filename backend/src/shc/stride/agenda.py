"""Your-day math: minutes until, in-meeting state and the gap after, from merged busy time."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .models import AgendaMeeting, AgendaState, Meeting
from .timeutil import Block, clock_label, merge_busy, minutes_ceil, minutes_floor


def meeting_title(m: Meeting) -> str:
    """Private titles never leave this function."""
    return "Private event" if m.private else (m.title or "Busy")


def is_busy(m: Meeting) -> bool:
    """Declined, canceled, free and all-day events do not block time."""
    return not (m.canceled or m.response == "declined" or m.availability == "free" or m.all_day)


def build_agenda(
    meetings: list[Meeting],
    now: datetime,
    tz: ZoneInfo,
    *,
    calendar_status: str,
    prep: dict[str, list[str]],
) -> AgendaState:
    """Derive the agenda for ``now``.

    Args:
        meetings: Every known occurrence.
        now: Current instant (UTC).
        tz: Rob's display zone.
        calendar_status: Health status of the calendar source.
        prep: Occurrence ID to open linked action IDs.

    Returns:
        Agenda state. Free-time numbers are withheld when the calendar is not fresh.
    """
    stale = calendar_status != "fresh"
    busy = [m for m in meetings if is_busy(m) and m.end > m.start]
    blocks = merge_busy([(m.start, m.end, m.occurrence_id) for m in busy])
    current = sorted(
        (m for m in busy if m.start <= now < m.end), key=lambda m: (m.start, m.occurrence_id)
    )
    upcoming = sorted((m for m in busy if m.start > now), key=lambda m: (m.start, m.occurrence_id))

    def overlaps(m: Meeting) -> list[str]:
        return sorted(
            o.occurrence_id
            for o in busy
            if o.occurrence_id != m.occurrence_id and o.start < m.end and m.start < o.end
        )

    def row(m: Meeting) -> AgendaMeeting:
        return AgendaMeeting(
            occurrence_id=m.occurrence_id,
            title=meeting_title(m),
            start=m.start,
            end=m.end,
            minutes_until=minutes_ceil(m.start - now) if m.start > now else None,
            tentative=m.response == "tentative" or m.availability == "tentative",
            private=m.private,
            prep_action_ids=prep.get(m.occurrence_id, []),
            overlaps_with=overlaps(m),
        )

    anchor = current[0] if current else (upcoming[0] if upcoming else None)
    ref: Block | None = None
    if anchor:
        ref = next(b for b in blocks if anchor.occurrence_id in b.ids)
    later = [b for b in blocks if ref is not None and b.start > ref.end]
    open_after = minutes_floor(later[0].start - ref.end) if later and ref else None

    if calendar_status in ("unavailable", "unconfigured", "revoked"):
        state, headline, until = "unavailable", "Calendar unavailable", None
    elif current:
        state = "in_meeting"
        headline = f"In {meeting_title(current[0])}, ends {clock_label(current[0].end, tz)}"
        until = None
    elif upcoming:
        until = minutes_ceil(upcoming[0].start - now)
        state = "before_meeting"
        headline = f"{until} min until {meeting_title(upcoming[0])}"
    else:
        state, headline, until = "no_more_meetings", "No more meetings today", None

    pairs = sorted({(a, b) for m in busy for a in [m.occurrence_id] for b in overlaps(m) if a < b})
    return AgendaState(
        state=state,  # type: ignore[arg-type]
        headline=headline,
        minutes_until_next=until,
        current=[row(m) for m in current],
        next_two=[row(m) for m in upcoming[:2]],
        busy_until=ref.end if ref and current else None,
        open_after_minutes=None if stale else open_after,
        stale=stale,
        free_time_suppressed=stale,
        all_day=sorted(m.occurrence_id for m in meetings if m.all_day and not m.canceled),
        conflicts=pairs,
    )
