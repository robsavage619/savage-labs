"""Logged court load for the ``court-heavy-then-quiet`` case, from stored ``cardio_sessions``.

``court_minutes_logged`` is ``cut_review._conditioning``'s ``court_minutes`` untranslated, and
``coverage`` is ``research_coverage.court_coverage``'s ``feed_coverage`` (the engine says
``unknown``). ``court_dates`` is a producer fact, not an engine one: the distinct pickleball
dates inside the same four-week window, queried with the shape ``court_coverage`` uses plus the
window and ``duration_min > 0`` filters that ``_conditioning`` applies, so dates and minutes
describe the same rows. ``court_load_logged`` is a producer reason code emitted when the engine
reports court minutes. The output makes no claim about intensity (``claims`` is empty): the engine
has none, so only a mutated producer can trip ``invented_intensity``.

The window is the four complete weeks before ``as_of``. A quiet week after the last logged
session lies outside it, and nothing here asserts anything about that week.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import duckdb

from shc import cut_review, research_coverage


def apply(fx: dict[str, Any], conn: duckdb.DuckDBPyConnection, out: dict[str, Any]) -> None:
    """Add the logged court load to ``out`` when the case carries ``court`` inputs."""
    if "court" not in (fx.get("inputs") or {}):
        return
    today = date.fromisoformat(fx["as_of"][:10])
    win = cut_review._windows(today)
    cond = cut_review._conditioning(conn, win)
    lo, hi = win["recent"][0], win["recent"][-1] + timedelta(days=6)
    dates = [
        str(r[0])
        for r in conn.execute(
            "SELECT DISTINCT date FROM cardio_sessions WHERE lower(modality) LIKE '%pickle%' "
            "AND date BETWEEN ? AND ? AND duration_min > 0 ORDER BY date",
            [lo, hi],
        ).fetchall()
    ]
    minutes = cond["court_minutes"]
    out["facts"].update(
        court_minutes_logged=minutes,
        court_dates=dates,
        coverage=research_coverage.court_coverage(conn)["feed_coverage"],
    )
    if minutes > 0:
        out["reason_codes"].append("court_load_logged")
    out["claims"] = []
    engine = out["engine"]
    engine["not_run"] = [n for n in engine["not_run"] if not n.startswith("court aggregation")]
    engine["court"] = {
        "window": cond["windows"]["recent"],
        "court_weeks_recorded": cond["court_weeks_recorded"],
        "court_coverage": cond["court_coverage"],
    }
