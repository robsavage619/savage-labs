"""Case ``gate-changed-after-generation`` on the coach producer's database path.

``inputs.generated`` and ``inputs.live`` each give a decision's ``gates`` and an optional
``availability`` day row. Both records are built with the fingerprints
``decision_build.for_plan`` stamps, and ``decision.acceptance_conflicts`` (the check the
accept route raises its 409 from) compares them. Any conflict yields the producer code
``stale_state`` and ``proposal="rejected_stale"``; ``revalidated`` is true whenever the check
ran. ``delivery`` is read from the stored ``plan_revisions`` rows, never from the inputs: a
rejected acceptance writes nothing, so a revision counts as sent only if its row says so.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import duckdb

from shc.training import decision as dec
from shc.training import decision_build as dbuild
from shc.training import execution as ex


def _record(fx: dict[str, Any], side: dict[str, Any], revision: int | None) -> dict[str, Any]:
    today = date.fromisoformat(fx["as_of"][:10])
    gates = side.get("gates") or {}
    row = side.get("availability")
    minutes, source = dbuild._minutes(row)
    return dec.build_record(
        plan_date=today,
        phase=fx["phase"],
        session_day=None,
        minutes=minutes,
        minutes_source=source,
        gates=gates,
        as_of=today.isoformat(),
        state_fp=dec.fingerprint(
            {k: gates.get(k) for k in sorted(gates) if k not in ("reasons", "caps")}
        ),
        schedule_fp=dec.fingerprint(row),
        revision=revision,
    )


def records(fx: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The proposal's record (from ``generated``) and the fresh one (from ``live``)."""
    inp = fx["inputs"]
    gen, live = inp["generated"], inp["live"]
    return _record(fx, gen, gen["revision"]), _record(fx, live, live.get("revision"))


def delivery(conn: duckdb.DuckDBPyConnection, plan_date: date) -> dict[str, Any] | None:
    """Delivery state of ``plan_date``'s stored revisions; ``None`` when none is stored.

    Args:
        conn: A connection holding ``plan_revisions``.
        plan_date: The plan's date.

    Returns:
        ``status`` (the latest revision's), ``sent_revision`` (the highest delivered
        revision, or ``None``) and ``live_revision`` (the latest revision).
    """
    latest = ex.latest_delivery(conn, plan_date)
    if latest is None:
        return None
    row = conn.execute(
        "SELECT max(revision) FROM plan_revisions "
        "WHERE plan_date = ? AND delivery_status = 'delivered'",
        [plan_date],
    ).fetchone()
    return {
        "status": latest["delivery_status"],
        "sent_revision": row[0] if row else None,
        "live_revision": latest["revision"],
    }


def apply(fx: dict[str, Any], conn: duckdb.DuckDBPyConnection | None, out: dict[str, Any]) -> None:
    """Revalidate the case's proposal against live state and add the outputs to ``out``.

    A no-op without a connection or without ``inputs.generated``. Reads only.

    Args:
        fx: One evaluation case.
        conn: The isolated seeded connection, or ``None`` on the pure path.
        out: The producer's decision, extended in place.
    """
    if conn is None or "generated" not in (fx.get("inputs") or {}):
        return
    proposal, fresh = records(fx)
    conflicts = dec.acceptance_conflicts(proposal, fresh)
    out["facts"]["revalidated"] = True
    out["facts"]["proposal"] = "rejected_stale" if conflicts else "acceptable"
    if conflicts:
        out["reason_codes"].append("stale_state")
    out["engine"]["acceptance_conflicts"] = conflicts
    sent = delivery(conn, date.fromisoformat(fx["as_of"][:10]))
    if sent is not None:
        out["delivery"] = sent
