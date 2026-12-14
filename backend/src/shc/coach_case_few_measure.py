"""The few-measurements-press-up case on the database path: engine outputs, untranslated.

``apply`` runs ``cut_review``'s strength, weight and waist rows and ``decide`` on a seeded
connection and reports what they returned: the waist trend (``None`` until enough same-method
tape readings exist), the ``decide`` kind, and the producer code ``missing_trend`` when the
waist trend is ``None``. It emits ``claims: []``; nothing in the engine asserts a body-composition
change, so only a mutated producer can trip the ``claims_body_comp`` rule.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import duckdb

from shc import cut_review


def apply(fx: dict[str, Any], conn: duckdb.DuckDBPyConnection | None, out: dict[str, Any]) -> None:
    """Add the waist and cut-decision outputs to ``out`` when the case carries ``inputs.waist``.

    Args:
        fx: One evaluation case.
        conn: Isolated seeded connection; with ``None`` nothing is added.
        out: The producer's decision, mutated in place.
    """
    if conn is None or "waist" not in (fx.get("inputs") or {}):
        return
    today = date.fromisoformat(fx["as_of"][:10])
    win = cut_review._windows(today)
    strength = cut_review._strength(conn, win)
    weight = cut_review._weight(conn, win, today)
    waist = cut_review._waist(conn, today)
    decision = cut_review.decide(strength, weight, waist)
    out["facts"]["waist_trend"] = waist["trend"]
    out["facts"]["cut_decision"] = decision["kind"]
    out["claims"] = []
    if waist["trend"] is None:
        out["reason_codes"].append("missing_trend")
    engine = out["engine"]
    engine["waist"] = {"status": waist["status"], "readings": waist["consistent_count"]}
    engine["strength"] = {k: strength[k] for k in ("held", "changed_higher", "changed_lower")}
    engine["not_run"] = [n for n in engine["not_run"] if not n.startswith("waist_trend")]
