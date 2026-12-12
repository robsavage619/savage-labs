"""Clock helpers. All arithmetic happens on UTC instants.

Two aware datetimes sharing one ``ZoneInfo`` subtract as wall-clock time in Python, which
is wrong across a DST change, so every difference here goes through UTC first.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo


def as_utc(value: datetime) -> datetime:
    """Return ``value`` as a UTC instant.

    Raises:
        ValueError: If ``value`` has no timezone; logic never reads the system clock.
    """
    if value.tzinfo is None:
        raise ValueError("naive datetime: pass an explicit, timezone-aware `now`")
    return value.astimezone(UTC)


def local_date(value: datetime, tz: ZoneInfo) -> date:
    return as_utc(value).astimezone(tz).date()


def local_midnight(day: date, tz: ZoneInfo) -> datetime:
    """UTC instant of the start of local ``day``."""
    return datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)


def day_minutes(day: date, tz: ZoneInfo) -> int:
    """Length of local ``day`` in minutes (1380 or 1500 across a DST change)."""
    span = local_midnight(day + timedelta(days=1), tz) - local_midnight(day, tz)
    return int(span.total_seconds() // 60)


def clock_label(value: datetime, tz: ZoneInfo, *, bare_hour: bool = False) -> str:
    """Format as ``9:45 AM``; with ``bare_hour`` an on-the-hour time is ``10 AM``."""
    local = as_utc(value).astimezone(tz)
    hour = local.hour % 12 or 12
    suffix = "AM" if local.hour < 12 else "PM"
    if bare_hour and local.minute == 0:
        return f"{hour} {suffix}"
    return f"{hour}:{local.minute:02d} {suffix}"


def date_label(day: date) -> str:
    """Format as ``Thursday Dec 17`` (no hour; date-only stays date-only)."""
    return f"{day.strftime('%A')} {day.strftime('%b')} {day.day}"


def minutes_ceil(delta: timedelta) -> int:
    """Whole minutes, rounded up so a future event never reads ``0 min``."""
    return math.ceil(delta.total_seconds() / 60)


def minutes_floor(delta: timedelta) -> int:
    return math.floor(delta.total_seconds() / 60)


@dataclass
class Block:
    """Merged busy interval, half-open ``[start, end)``."""

    start: datetime
    end: datetime
    ids: list[str] = field(default_factory=list)


def merge_busy(intervals: list[tuple[datetime, datetime, str]]) -> list[Block]:
    """Merge overlapping or touching half-open intervals; drops empty or inverted ones."""
    blocks: list[Block] = []
    for start, end, ident in sorted(intervals, key=lambda i: (i[0], i[1], i[2])):
        if end <= start:
            continue
        if blocks and start <= blocks[-1].end:
            last = blocks[-1]
            last.end = max(last.end, end)
            last.ids.append(ident)
        else:
            blocks.append(Block(start, end, [ident]))
    return blocks
