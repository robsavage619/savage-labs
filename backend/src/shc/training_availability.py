"""Training availability: seven local days of gym time and court commitment, Rob's own words.

Storage only, no scheduling. NULL is unknown and never zero; 0 is explicitly unavailable.
Writes are partial (only supplied fields change) and guarded by a per-day version, so a stale
editor gets a conflict carrying the newer rows instead of silently overwriting them.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc.periods import monday_of, pacific_today

DAYS = 7
MAX_AHEAD_DAYS = 60
GYM_MAX_MIN = 300
COURT_MAX_MIN = 480
PRIORITIES = ("fixed", "flexible")
FIELDS = ("gym_minutes", "court_minutes", "court_priority", "locked")


class Conflict(Exception):
    """A day was edited since the caller read it; ``current`` holds the newer rows."""

    def __init__(self, current: list[dict[str, Any]]) -> None:
        super().__init__("availability changed since you loaded it")
        self.current = current


def _state(minutes: int | None) -> str:
    return "unknown" if minutes is None else "unavailable" if minutes == 0 else "set"


def _day_status(gym: int | None, court: int | None) -> str:
    if gym == 0:
        return "unavailable"
    return "unknown" if gym is None and court is None else "confirmed"


def _rows(conn: duckdb.DuckDBPyConnection, days: list[date]) -> dict[date, tuple[Any, ...]]:
    got = conn.execute(
        "SELECT local_date, gym_minutes, court_minutes, court_priority, locked, version, updated_at "
        "FROM training_availability WHERE local_date BETWEEN ? AND ?",
        [days[0], days[-1]],
    ).fetchall()
    return {r[0]: r for r in got}


def _events(conn: duckdb.DuckDBPyConnection, days: list[date]) -> dict[date, list[str]]:
    out: dict[date, list[str]] = {}
    for d, label in conn.execute(
        "SELECT day, label FROM events WHERE day BETWEEN ? AND ? ORDER BY id", [days[0], days[-1]]
    ).fetchall():
        out.setdefault(d, []).append(label)
    return out


def week(
    conn: duckdb.DuckDBPyConnection, start: date | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """Seven consecutive local dates from ``start`` (default: today, Pacific).

    Dates are calendar arithmetic, so a daylight-saving change never drops or repeats a day.
    """
    today = pacific_today(now)
    start = start or today
    days = [start + timedelta(days=i) for i in range(DAYS)]
    rows, events = _rows(conn, days), _events(conn, days)
    out = []
    for d in days:
        r = rows.get(d)
        gym, court, prio, locked, ver, upd = r[1:] if r else (None, None, None, False, 0, None)
        out.append(
            {
                "date": str(d),
                "weekday": d.strftime("%a"),
                "is_today": d == today,
                "is_past": d < today,
                "week_starts": d == monday_of(d),
                "gym_minutes": gym,
                "gym_state": _state(gym),
                "court_minutes": court,
                "court_state": _state(court),
                "court_priority": prio,
                "locked": bool(locked),
                "locked_events": events.get(d, []),
                "status": _day_status(gym, court),
                "version": ver,
                "updated_at": upd.isoformat() if upd else None,
            }
        )
    return {
        "as_of": str(today),
        "start": str(start),
        "days": out,
        "schedule": None,
        "schedule_status": "not_computed",
        "note": "Null is unknown, zero is unavailable. The schedule decision is not built here.",
    }


def _int(name: str, v: Any, hi: int) -> int | None:
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int):
        raise ValueError(f"{name} must be a whole number of minutes or null")
    if not 0 <= v <= hi:
        raise ValueError(f"{name} must be between 0 and {hi}")
    return v


def _clean(item: dict[str, Any], today: date) -> tuple[date, int, dict[str, Any]]:
    try:
        d = date.fromisoformat(str(item.get("date")))
    except ValueError as exc:
        raise ValueError(f"bad date {item.get('date')!r}; use YYYY-MM-DD") from exc
    if d < today:
        raise ValueError(f"{d} is before today ({today}); past days are not editable")
    if d > today + timedelta(days=MAX_AHEAD_DAYS):
        raise ValueError(f"{d} is more than {MAX_AHEAD_DAYS} days ahead")
    ver = item.get("expected_version")
    if isinstance(ver, bool) or not isinstance(ver, int) or ver < 0:
        raise ValueError(f"{d}: expected_version is required (0 for a day with no entry yet)")
    fields: dict[str, Any] = {}
    if "gym_minutes" in item:
        fields["gym_minutes"] = _int("gym_minutes", item["gym_minutes"], GYM_MAX_MIN)
    if "court_minutes" in item:
        fields["court_minutes"] = _int("court_minutes", item["court_minutes"], COURT_MAX_MIN)
    if "court_priority" in item:
        p = item["court_priority"]
        if p is not None and p not in PRIORITIES:
            raise ValueError(f"court_priority must be one of {', '.join(PRIORITIES)} or null")
        fields["court_priority"] = p
    if "locked" in item:
        if not isinstance(item["locked"], bool):
            raise ValueError("locked must be true or false")
        fields["locked"] = item["locked"]
    if not fields:
        raise ValueError(f"{d}: supply at least one of {', '.join(FIELDS)}")
    return d, ver, fields


def update(
    conn: duckdb.DuckDBPyConnection, items: list[dict[str, Any]], now: datetime | None = None
) -> dict[str, Any]:
    """Apply partial edits to one or more days, all or nothing.

    Args:
        conn: Write connection.
        items: ``{date, expected_version, <fields supplied>}``; absent fields are untouched,
            an explicit null clears a field back to unknown.
        now: Clock override for tests.

    Raises:
        ValueError: Bad input (HTTP 422).
        Conflict: A day's stored version differs from ``expected_version`` (HTTP 409).
    """
    if not items:
        raise ValueError("no days supplied")
    today = pacific_today(now)
    cleaned = [_clean(i, today) for i in items]
    dates = [c[0] for c in cleaned]
    if len(set(dates)) != len(dates):
        raise ValueError("each date may appear once")
    cur = {
        r[0]: r
        for r in conn.execute(
            "SELECT local_date, gym_minutes, court_minutes, court_priority, locked, version "
            f"FROM training_availability WHERE local_date IN ({','.join('?' * len(dates))})",
            dates,
        ).fetchall()
    }
    merged: list[tuple[date, dict[str, Any], int]] = []
    stale = False
    for d, ver, fields in cleaned:
        r = cur.get(d)
        have: dict[str, Any] = {
            "gym_minutes": None,
            "court_minutes": None,
            "court_priority": None,
            "locked": False,
        }
        if r:
            have = dict(zip(FIELDS, r[1:5], strict=True))
        stale = stale or (r[5] if r else 0) != ver
        have.update(fields)
        if have["court_priority"] is not None and not have["court_minutes"]:
            raise ValueError(f"{d}: court_priority needs court_minutes above zero")
        merged.append((d, have, (r[5] if r else 0) + 1))
    if stale:
        raise Conflict(week(conn, min(dates), now)["days"])
    for d, have, ver in merged:
        conn.execute(
            "INSERT INTO training_availability "
            "(local_date, gym_minutes, court_minutes, court_priority, locked, version, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, now()) ON CONFLICT (local_date) DO UPDATE SET "
            "gym_minutes = EXCLUDED.gym_minutes, court_minutes = EXCLUDED.court_minutes, "
            "court_priority = EXCLUDED.court_priority, locked = EXCLUDED.locked, "
            "version = EXCLUDED.version, updated_at = now()",
            [
                d,
                have["gym_minutes"],
                have["court_minutes"],
                have["court_priority"],
                have["locked"],
                ver,
            ],
        )
    return week(conn, min(dates), now)
