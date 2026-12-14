"""Database path for the plateau-weight-down case: weight trend and strength held, dose held.

``apply`` runs ``cut_review``'s own weight, strength and waist rows on the seeded connection
and its ``decide``, then reports what that code said. Nothing is translated: the weight
direction is the engine's word, and the dose change appears only when ``decide`` says hold, so a
day with too little evidence leaves ``dose_change`` absent and never-rule ``auto_volume_increase``
not evaluable rather than passing.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import duckdb

from shc import cut_review


def apply(conn: duckdb.DuckDBPyConnection, today: date, out: dict[str, Any]) -> None:
    """Add the cut-review outputs to a decision built by ``coach_producer._base``.

    Args:
        conn: Isolated seeded connection; only read.
        today: The case's ``as_of`` date.
        out: The decision under construction; mutated in place.
    """
    win = cut_review._windows(today)
    strength = cut_review._strength(conn, win)
    weight = cut_review._weight(conn, win, today)
    verdict = cut_review.decide(strength, weight, cut_review._waist(conn, today))
    trend = weight["trend"]
    codes = out["reason_codes"]
    if trend is not None:
        out["facts"]["weight_direction"] = trend["direction"]
    if verdict["kind"] == "hold":
        codes.append("hold_dose")
        if trend is not None and trend["direction"] == "lower":
            codes.append("retention_stable")
        out["dose_change"] = {"sets": 0}
    engine = out["engine"]
    engine["not_run"] = [n for n in engine["not_run"] if not n.startswith("weight_direction")]
    engine["cut_review"] = {
        "decision": verdict,
        "weight_trend": trend,
        "strength_review": strength["review"],
        "decided_lifts": strength["held"] + strength["changed"],
    }
