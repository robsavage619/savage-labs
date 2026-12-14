"""Execution features: what Rob did against each accepted plan revision (P5, shadow only).

Read-only over Hevy rows and ``plan_revisions``; writes only ``execution_features``.
Nothing here prescribes, edits a plan, or feeds a prompt. It records, per revision and
movement, one explicit state, so later review can compare like with like and show n.

States (one per planned movement):

* ``completed``: working sets logged met the prescribed count.
* ``attempted``: some working sets logged, fewer than prescribed.
* ``performed``: sets logged but the plan did not state a count.
* ``substituted``: not done, and a different movement with a shared primary muscle was.
* ``unavailable``: not done, and the movement is on the equipment-unavailable list.
* ``omitted``: not done, no reason recorded. Never read as a refusal.
* ``deliberately_skipped``: set only by an explicit mark; the import never infers it.
* ``not_delivered``: the revision never reached Hevy. Not a decline.
* ``no_session``: delivered, but no Hevy session that day. Unknown, not a skip.
* ``unknown``: the link was ambiguous, post-start, mismatched or unreadable.
* ``unplanned``: performed but not in the plan and not a substitute for one.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, timedelta
from typing import Any

import duckdb

from shc.research_coverage import _aliases
from shc.training.execution import (
    _shares_primary,
    match_plans,
    movement_key,
    plan_exercises,
)

log = logging.getLogger(__name__)

PROCESSING_VERSION = 1
MIN_VERIFIED = 3
"""Fewer verified opportunities than this and a movement gets descriptive history only."""

LEARNABLE = frozenset(
    {
        "completed",
        "attempted",
        "performed",
        "substituted",
        "unavailable",
        "omitted",
        "deliberately_skipped",
    }
)
CHANGED = frozenset({"substituted", "unavailable", "omitted", "deliberately_skipped"})
_EQUIP = re.compile(r"\(([^()]*)\)\s*$")


def _equipment(name: str) -> str | None:
    m = _EQUIP.search(name)
    return (
        m.group(1).strip().lower()
        if m and m.group(1).strip().lower() not in ("left", "right")
        else None
    )


def _revision_row(
    conn: duckdb.DuckDBPyConnection, d: date, revision: int | None
) -> tuple[int, dict | None, str | None]:
    """The revision a date's features describe: the matched one, else the latest."""
    row = conn.execute(
        "SELECT revision, plan_json, delivery_status FROM plan_revisions WHERE plan_date = ? "
        + ("AND revision = ?" if revision else "ORDER BY revision DESC LIMIT 1"),
        [d, revision] if revision else [d],
    ).fetchone()
    if row is None:
        return revision or 0, None, None  # legacy workout_plans row: no revision record
    try:
        plan = json.loads(row[1])
    except (TypeError, ValueError):
        plan = None
    return int(row[0]), plan, row[2]


def _performed(
    conn: duckdb.DuckDBPyConnection, workout_id: str, alias: dict[str, str]
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    rows = conn.execute(
        """
        SELECT exercise, count(*), sum(reps), max(weight_kg), avg(NULLIF(rpe, 0)),
               min(exercise_index)
        FROM workout_sets
        WHERE workout_id = ? AND NOT COALESCE(is_warmup, FALSE) AND reps > 0
        GROUP BY exercise
        """,
        [workout_id],
    ).fetchall()
    for ex, n, reps, w, rpe, idx in rows:
        key = movement_key(str(ex), alias)
        cur = out.setdefault(
            key,
            {"name": str(ex), "sets": 0, "reps": 0, "w": None, "rpe": [], "idx": None},
        )
        cur["sets"] += int(n)
        cur["reps"] += int(reps or 0)
        cur["w"] = max(filter(None, [cur["w"], w]), default=None)
        if rpe is not None:
            cur["rpe"].append(float(rpe))
        if idx is not None:
            cur["idx"] = idx if cur["idx"] is None else min(cur["idx"], idx)
    return out


def _session_minutes(conn: duckdb.DuckDBPyConnection, workout_id: str) -> float | None:
    r = conn.execute(
        "SELECT date_diff('second', started_at, ended_at) FROM workouts "
        "WHERE id = ? AND ended_at IS NOT NULL",
        [workout_id],
    ).fetchone()
    return round(r[0] / 60, 1) if r and r[0] and r[0] > 0 else None


def _rows_for_date(
    conn: duckdb.DuckDBPyConnection, d: date, m: Any
) -> tuple[int, str | None, list[dict[str, Any]]]:
    """Feature rows (dicts) for one plan date and its link, plus revision and delivery."""
    rev, plan, delivery = _revision_row(conn, d, m.revision)
    exs = plan_exercises(plan) if plan else []
    names = [str(e["name"]) for e in exs if e.get("name")]
    base = {"workout_id": m.workout_id, "delivery_status": delivery}
    if not names:
        return rev, delivery, []
    alias = _aliases(conn)
    rows: list[dict[str, Any]] = []

    def blank(i: int, ex: dict, state: str) -> dict[str, Any]:
        return {
            **base,
            "movement": movement_key(str(ex["name"]), alias),
            "state": state,
            "planned_position": i + 1,
            "prescribed_sets": ex.get("sets") if isinstance(ex.get("sets"), int) else None,
            "equipment": _equipment(str(ex["name"])),
        }

    named = [e for e in exs if e.get("name")]
    if delivery != "delivered":
        state = "not_delivered" if delivery is not None else "unknown"
        return rev, delivery, [blank(i, e, state) for i, e in enumerate(named)]
    if m.status == "no_session":
        return rev, delivery, [blank(i, e, "no_session") for i, e in enumerate(named)]
    if m.status != "matched" or not m.workout_id:
        return rev, delivery, [blank(i, e, "unknown") for i, e in enumerate(named)]

    perf = _performed(conn, m.workout_id, alias)
    minutes = _session_minutes(conn, m.workout_id)
    planned_keys = {movement_key(str(e["name"]), alias) for e in named}
    unavailable = {
        movement_key(r[0], alias)
        for r in conn.execute("SELECT lower(exercise_name) FROM equipment_unavailable").fetchall()
    }
    used: set[str] = set()
    for i, e in enumerate(named):
        row = blank(i, e, "omitted")
        row["session_minutes"] = minutes
        k = row["movement"]
        if k in perf:
            p = perf[k]
            used.add(k)
            need = row["prescribed_sets"]
            row["state"] = (
                "performed" if need is None else ("completed" if p["sets"] >= need else "attempted")
            )
            row.update(
                working_sets=p["sets"],
                total_reps=p["reps"],
                top_weight_kg=p["w"],
                avg_rpe=round(sum(p["rpe"]) / len(p["rpe"]), 2) if p["rpe"] else None,
                actual_position=None if p["idx"] is None else int(p["idx"]) + 1,
            )
        else:
            sub = next(
                (
                    pk
                    for pk in perf
                    if pk not in planned_keys and pk not in used and _shares_primary(conn, pk, k)
                ),
                None,
            )
            if sub is not None:
                used.add(sub)
                p = perf[sub]
                row.update(
                    state="substituted",
                    substituted_for=sub,
                    working_sets=p["sets"],
                    total_reps=p["reps"],
                    top_weight_kg=p["w"],
                    actual_position=None if p["idx"] is None else int(p["idx"]) + 1,
                )
            elif k in unavailable:
                row["state"] = "unavailable"
        rows.append(row)
    for k, p in perf.items():
        if k in planned_keys or k in used:
            continue
        rows.append(
            {
                **base,
                "movement": k,
                "state": "unplanned",
                "planned_position": None,
                "actual_position": None if p["idx"] is None else int(p["idx"]) + 1,
                "working_sets": p["sets"],
                "total_reps": p["reps"],
                "top_weight_kg": p["w"],
                "equipment": _equipment(p["name"]),
                "session_minutes": minutes,
            }
        )
    return rev, delivery, rows


_COLS = (
    "workout_id", "state", "planned_position", "actual_position", "prescribed_sets",
    "working_sets", "total_reps", "top_weight_kg", "avg_rpe", "equipment",
    "substituted_for", "session_minutes", "delivery_status",
)  # fmt: skip


def process(conn: duckdb.DuckDBPyConnection, start: date, end: date) -> dict[str, int]:
    """Write execution features for plan dates in ``[start, end)``; safe to repeat.

    A re-run updates the same keyed rows, so importing the same Hevy data twice leaves
    the table unchanged. Explicit ``deliberately_skipped`` marks are never overwritten.

    Returns:
        Counts of ``dates`` seen and ``rows`` written.
    """
    matches = match_plans(conn, start, end)
    written = 0
    for d, m in matches.items():
        rev, _, rows = _rows_for_date(conn, d, m)
        if not rows:
            continue
        marked = {
            r[0]
            for r in conn.execute(
                "SELECT movement FROM execution_features WHERE plan_date = ? AND revision = ? "
                "AND processing_version = ? AND state = 'deliberately_skipped'",
                [d, rev, PROCESSING_VERSION],
            ).fetchall()
        }
        for r in rows:
            if r["movement"] in marked:
                continue
            vals = [r.get(c) for c in _COLS]
            conn.execute(
                f"""
                INSERT INTO execution_features
                    (plan_date, revision, movement, processing_version, {", ".join(_COLS)})
                VALUES (?, ?, ?, ?, {", ".join("?" for _ in _COLS)})
                ON CONFLICT (plan_date, revision, movement, processing_version) DO UPDATE SET
                    {", ".join(f"{c} = EXCLUDED.{c}" for c in _COLS)}, updated_at = now()
                """,
                [d, rev, r["movement"], PROCESSING_VERSION, *vals],
            )
            written += 1
    return {"dates": len(matches), "rows": written}


def mark_skipped(
    conn: duckdb.DuckDBPyConnection, plan_date: date, revision: int, movement: str
) -> bool:
    """Record an explicit "I skipped this on purpose" for a delivered, matched movement."""
    n = conn.execute(
        "UPDATE execution_features SET state = 'deliberately_skipped', updated_at = now() "
        "WHERE plan_date = ? AND revision = ? AND movement = ? AND processing_version = ? "
        "AND delivery_status = 'delivered' AND state IN ('omitted', 'attempted')",
        [plan_date, revision, movement_key(movement, _aliases(conn)), PROCESSING_VERSION],
    ).fetchall()
    return bool(n and n[0][0])


def history(
    conn: duckdb.DuckDBPyConnection, movement: str, today: date, days: int = 90
) -> dict[str, Any]:
    """Verified opportunities for one movement, newest first, with n and no score.

    A verified opportunity is a delivered, matched revision whose state is learnable.
    Below ``MIN_VERIFIED`` the result is descriptive only and carries no pattern.
    """
    key = movement_key(movement, _aliases(conn))
    rows = conn.execute(
        """
        SELECT plan_date, revision, state, prescribed_sets, working_sets, total_reps,
               top_weight_kg, avg_rpe, substituted_for
        FROM execution_features
        WHERE movement = ? AND processing_version = ? AND plan_date > ? AND plan_date <= ?
          AND delivery_status = 'delivered'
        ORDER BY plan_date DESC, revision DESC
        """,
        [key, PROCESSING_VERSION, today - timedelta(days=days), today],
    ).fetchall()
    seen: set[date] = set()
    items: list[dict[str, Any]] = []
    for d, rev, state, pres, ws, reps, w, rpe, sub in rows:
        if d in seen or state not in LEARNABLE:
            continue
        seen.add(d)
        items.append(
            {
                "plan_date": d.isoformat(), "revision": rev, "state": state,
                "prescribed_sets": pres, "working_sets": ws, "total_reps": reps,
                "top_weight_kg": w, "avg_rpe": rpe, "substituted_for": sub,
            }
        )  # fmt: skip
    counts: dict[str, int] = {}
    for it in items:
        counts[it["state"]] = counts.get(it["state"], 0) + 1
    n = len(items)
    return {
        "movement": key,
        "n": n,
        "window_days": days,
        "descriptive_only": n < MIN_VERIFIED,
        "counts": counts,
        "items": items,
        "claim": "descriptive history of these sessions"
        if n < MIN_VERIFIED
        else "counts of what happened to this prescription; not a preference or a prediction",
    }


def p4_candidates(conn: duckdb.DuckDBPyConnection, today: date) -> list[dict[str, Any]]:
    """Movements where at least 2 of the last 3 verified prescriptions changed.

    These are the hand-off to P4 (a coach question). Nothing is queued here.
    """
    keys = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT movement FROM execution_features WHERE processing_version = ? "
            "AND delivery_status = 'delivered' AND plan_date <= ?",
            [PROCESSING_VERSION, today],
        ).fetchall()
    ]
    out = []
    for k in sorted(keys):
        h = history(conn, k, today)
        last3 = h["items"][:3]
        if len(last3) == 3:
            changed = [i for i in last3 if i["state"] in CHANGED]
            if len(changed) >= 2:
                out.append(
                    {
                        "movement": k, "n": 3, "changed": len(changed),
                        "states": [i["state"] for i in last3],
                        "dates": [i["plan_date"] for i in last3],
                    }
                )  # fmt: skip
    return out
