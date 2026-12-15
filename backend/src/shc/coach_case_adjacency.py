"""Case ``priority-match-tomorrow``: leg work the day before a fixed match is a stated tradeoff.

Adjacency is a preference in the scheduler (``training_schedule`` ranks it fourth, after
coverage), so when today's session is lower or full and tomorrow is a fixed court day the
coach names the tradeoff and says whether a later slot this week could take the work instead.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any


def _later_slot(days: list[dict[str, Any]], match_day: date) -> str:
    """First usable day after the match in the match's ISO week, or ``"none"``."""
    for row in days:
        d = date.fromisoformat(row["date"])
        same_week = d.isocalendar()[:2] == match_day.isocalendar()[:2]
        if d > match_day and same_week and row["slot"] != "unavailable":
            return row["date"]
    return "none"


def apply(sched: dict[str, Any], today: date, facts: dict[str, Any], codes: list[str]) -> None:
    """Add ``adjacency``, ``adjacency_tradeoff`` and ``reserve_future_opportunity`` when due.

    Args:
        sched: ``training_schedule.decide`` output.
        today: The plan date.
        facts: The producer's facts; gains ``adjacency`` and ``reserve_slot``.
        codes: The producer's reason codes; gains the two codes.
    """
    rows = {r["date"]: r for r in sched["days"]}
    mine = rows.get(today.isoformat())
    nxt = rows.get((today + timedelta(days=1)).isoformat())
    if not mine or not nxt or not mine["session"]:
        return
    if mine["session"]["region"] not in ("lower", "full") or nxt["court_priority"] != "fixed":
        return
    facts["adjacency"] = "legs_before_match"
    facts["reserve_slot"] = _later_slot(sched["days"], today + timedelta(days=1))
    codes += ["adjacency_tradeoff", "reserve_future_opportunity"]
