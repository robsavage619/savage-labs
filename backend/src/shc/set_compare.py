"""Set by set: two sessions of one lift at one exact load, set position against set position.

Read-only. The best-set e1RM history can hide a change in later sets, so this lines up the
reps of two comparable sessions. Nothing here says a drop is good or bad, and unmatched sets
are absent rather than zero. Ingest keeps set order (Hevy's set index), exercise position
and the superset id, but only a warm-up flag for set type, so "normal" versus failure or
drop sets is reported as unknown instead of guessed.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc.training.load_mechanics import _SIDE_SUFFIX_RE, load_unit_label, per_hand_kg

log = logging.getLogger(__name__)

LOCAL_TZ = "America/Los_Angeles"
LB_PER_KG = 2.20462
WINDOW_DAYS = 180
MAX_MOVEMENTS = 60
MAX_SESSIONS = 20
MIN_SETS = 2
DEFINITION_VERSION = 1
BUCKETS = {"early": "positions 1-2", "middle": "positions 3-4", "late": "position 5 or later"}
SET_TYPE_NOTE = (
    "Hevy set type survives ingest only as a warm-up flag: every non-warm-up set is shown as "
    "'not warm-up'. Normal, failure and drop sets cannot be told apart, and a set quarantined "
    "for an impossible per-hand load is stored as a warm-up too."
)


def _bucket(position: int | None) -> str:
    if position is None:
        return "unknown"
    return "early" if position <= 2 else "middle" if position <= 4 else "late"


def _side(name: str) -> str | None:
    m = _SIDE_SUFFIX_RE.search(name)
    return m.group(1).lower() if m else None


def _rows(conn: duckdb.DuckDBPyConnection, since: date) -> list[tuple[Any, ...]]:
    return conn.execute(
        f"""
        SELECT d.workout_id, d.canon_exercise, d.exercise, d.set_idx, d.reps, d.weight_kg, d.rpe,
               d.is_warmup, d.source, (d.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE AS day,
               s.exercise_index, s.superset_id, s.exercise_template_id
        FROM workout_sets_dedup d JOIN workout_sets s ON s.id = d.id
        WHERE (d.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE >= ?
        ORDER BY d.started_at, d.workout_id, s.exercise_index, d.set_idx
        """,
        [since],
    ).fetchall()


def _flags(conn: duckdb.DuckDBPyConnection) -> dict[tuple[str, str], list[dict[str, Any]]]:
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    try:
        rows = conn.execute(
            "SELECT workout_id, exercise, tag, note, excludes_e1rm FROM session_note_flags"
        ).fetchall()
    except duckdb.Error as exc:
        log.warning("session note flags unavailable: %s", exc)
        return out
    for wid, ex, tag, note, excl in rows:
        out.setdefault((wid, ex), []).append(
            {"tag": tag, "note": note, "excludes_e1rm": bool(excl)}
        )
    return out


def _records(
    rows: list[tuple[Any, ...]], flags: dict[tuple[str, str], list[dict[str, Any]]]
) -> tuple[list[dict[str, Any]], dict[str, int], dict[str, int]]:
    """One record per (workout, exercise entry, exact per-hand load) with at least two sets."""
    skipped = {"warmup": 0, "no_reps": 0, "no_positive_load": 0, "non_hevy_source": 0}
    last_pos: dict[str, int] = {}
    for r in rows:
        if r[10] is not None:
            last_pos[r[0]] = max(last_pos.get(r[0], 0), r[10] + 1)
    groups: dict[tuple[Any, ...], list[tuple[Any, ...]]] = {}
    missing = {"exercise_index": 0, "set_order": 0}
    for r in rows:
        wid, canon, name, set_idx, reps, kg, _rpe, warm, source, day, ex_idx, _ss, _tpl = r
        if warm:
            skipped["warmup"] += 1
            continue
        if source != "hevy":
            skipped["non_hevy_source"] += 1
            continue
        if not reps or reps <= 0:
            skipped["no_reps"] += 1
            continue
        if not kg or kg <= 0:
            skipped["no_positive_load"] += 1
            continue
        if ex_idx is None:
            missing["exercise_index"] += 1
        load = round(per_hand_kg(name, kg, day), 3)
        groups.setdefault((wid, canon, ex_idx, load), []).append(r)
    out = []
    for (wid, canon, ex_idx, load), sets in groups.items():
        if len(sets) < MIN_SETS:
            continue
        first = sets[0]
        name, day, ss, tpl = first[2], first[9], first[11], first[12]
        idxs = [s[3] for s in sets]
        order_ok = all(i is not None for i in idxs) and len(set(idxs)) == len(idxs)
        missing["set_order"] += 0 if order_ok else 1
        pos = None if ex_idx is None else ex_idx + 1
        fl = flags.get((wid, name), [])
        out.append(
            {
                "id": f"{wid}|{ex_idx}|{load}",
                "workout_id": wid,
                "date": str(day),
                "movement": canon,
                "name": name,
                "side": _side(name),
                "equipment": tpl or name,
                "load_key": load,
                "load_lbs": round(load * LB_PER_KG, 1),
                "unit": load_unit_label(name) or "lb",
                "position": pos,
                "of": last_pos.get(wid),
                "bucket": _bucket(pos),
                "superset": ss is not None,
                "order_known": order_ok and pos is not None,
                "note_flags": [f["tag"] for f in fl],
                "note_excluded": any(f["excludes_e1rm"] for f in fl),
                "sets": [
                    {"n": i + 1, "reps": int(s[4]), "rpe": s[6], "set_type": "not warm-up"}
                    for i, s in enumerate(sets)
                ],
            }
        )
    return out, skipped, missing


def _summary(rec: dict[str, Any]) -> dict[str, Any]:
    reps = [s["reps"] for s in rec["sets"]]
    return rec | {
        "set_count": len(reps),
        "total_reps": sum(reps),
        "final_minus_first": reps[-1] - reps[0] if len(reps) >= 2 else None,
    }


def _comparable(x: dict[str, Any], y: dict[str, Any]) -> bool:
    return (
        x["equipment"] == y["equipment"]
        and x["bucket"] == y["bucket"] != "unknown"
        and x["superset"] == y["superset"]
        and len(x["sets"]) == len(y["sets"])
        and x["order_known"]
        and y["order_known"]
        and not x["note_excluded"]
        and not y["note_excluded"]
    )


def _default_pair(recs: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Latest session with its latest comparable earlier session. Chosen by date only."""
    for i, newer in enumerate(recs):
        for older in recs[i + 1 :]:
            if _comparable(newer, older):
                return older, newer
    return None


def _has_pair(recs: list[dict[str, Any]], movement: str) -> bool:
    by_load: dict[float, list[dict[str, Any]]] = {}
    for r in recs:
        if r["movement"] == movement:
            by_load.setdefault(r["load_key"], []).append(r)
    return any(_default_pair(v) for v in by_load.values())


def _warnings(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    w = []
    if len(a["sets"]) != len(b["sets"]):
        w.append(
            f"Unequal set counts ({len(a['sets'])} vs {len(b['sets'])}): unmatched sets are "
            "absent, not zero, and totals are not comparable."
        )
    if a["equipment"] != b["equipment"]:
        w.append("Different equipment or exercise entry in the two sessions.")
    if a["bucket"] != b["bucket"]:
        w.append(f"Different exercise position: {a['bucket']} vs {b['bucket']}.")
    if a["superset"] != b["superset"]:
        w.append("One session was a superset and the other was not.")
    for r, tag in ((a, "A"), (b, "B")):
        if not r["order_known"]:
            w.append(f"Session {tag}: set or exercise order is not verified.")
        if r["note_flags"]:
            w.append(f"Session {tag} has a session note flag: {', '.join(r['note_flags'])}.")
        if any(s["rpe"] is None for s in r["sets"]):
            w.append(f"Session {tag}: RPE missing on some sets.")
    return w


def _sentence(a: dict[str, Any], b: dict[str, Any]) -> str:
    n = min(len(a["sets"]), len(b["sets"]))
    diffs = [
        (i + 1, a["sets"][i]["reps"], b["sets"][i]["reps"])
        for i in range(n)
        if a["sets"][i]["reps"] != b["sets"][i]["reps"]
    ]
    if not diffs:
        same = f"Reps match on all {n} paired sets"
    else:
        same = "; ".join(f"set {i}: {x} then {y} reps" for i, x, y in diffs)
        same = f"Reps differ on {len(diffs)} of {n} paired sets ({same})"
    extra = abs(len(a["sets"]) - len(b["sets"]))
    tail = f"; {extra} set(s) have no counterpart" if extra else ""
    return f"{same}{tail}. This describes these two sessions only."


def _audit(conn: duckdb.DuckDBPyConnection, since: date, missing: dict[str, int]) -> dict[str, Any]:
    n_rows = conn.execute(
        f"SELECT count(*) FROM workout_sets_dedup WHERE (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE >= ?",
        [since],
    ).fetchone()
    return {
        "set_order": "preserved: Hevy set index, unique within an exercise entry",
        "exercise_position": "preserved for Hevy syncs since migration 0037",
        "superset": "preserved",
        "rpe": "preserved; missing values stay missing",
        "set_type": SET_TYPE_NOTE,
        "set_type_known": False,
        "rows_in_window": n_rows[0] if n_rows else 0,
        "eligible_rows_without_exercise_position": missing["exercise_index"],
        "groups_with_unverified_set_order": missing["set_order"],
    }


def build(
    conn: duckdb.DuckDBPyConnection,
    movement: str | None = None,
    load: float | None = None,
    a: str | None = None,
    b: str | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Pick two sessions and compare their sets position by position.

    Args:
        conn: Read connection.
        movement: Canonical movement key; default the most recently trained eligible one.
        load: Exact per-hand load in kg (the ``load_key``); default the latest comparable pair's.
        a: Record id of session A (the earlier); both a and b must be given to override.
        b: Record id of session B (the later).
        today: Pacific date for the window.

    Returns:
        The common analytics envelope with the pair, a per-position table and warnings.

    Raises:
        ValueError: An explicit session id is unknown, or the two are not one movement and load.
    """
    now = datetime.now(ZoneInfo(LOCAL_TZ))
    today = today or now.date()
    since = today - timedelta(days=WINDOW_DAYS)
    rows = _rows(conn, since)
    recs, skipped, missing = _records(rows, _flags(conn))
    recs.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    by_id = {r["id"]: r for r in recs}
    movements: dict[str, dict[str, Any]] = {}
    for r in recs:
        m = movements.setdefault(
            r["movement"],
            {"id": r["movement"], "label": r["name"], "sessions": 0, "last": r["date"]},
        )
        m["sessions"] += 1
    mlist = sorted(movements.values(), key=lambda m: (m["last"], m["id"]), reverse=True)[
        :MAX_MOVEMENTS
    ]

    reasons: list[str] = []
    pair: tuple[dict[str, Any], dict[str, Any]] | None = None
    if a or b:
        if not (a and b) or a not in by_id or b not in by_id:
            raise ValueError("a and b must both be known session ids")
        x, y = sorted((by_id[a], by_id[b]), key=lambda r: (r["date"], r["id"]))
        if x["movement"] != y["movement"] or x["load_key"] != y["load_key"]:
            raise ValueError("sessions must share one movement and one exact load")
        pair, movement, load = (x, y), x["movement"], x["load_key"]
    else:
        if movement not in movements:
            movement = next(
                (m["id"] for m in mlist if _has_pair(recs, m["id"])),
                mlist[0]["id"] if mlist else None,
            )
        mrecs = [r for r in recs if r["movement"] == movement]
        loads = sorted({r["load_key"] for r in mrecs})
        if load is not None and round(load, 3) in loads:
            sel = round(load, 3)
        else:
            sel = next(
                (
                    k
                    for k in (r["load_key"] for r in mrecs)
                    if _default_pair([r for r in mrecs if r["load_key"] == k])
                ),
                None,
            )
            sel = sel if sel is not None else (mrecs[0]["load_key"] if mrecs else None)
        load = sel
        pair = _default_pair([r for r in mrecs if r["load_key"] == sel])
        if pair is None and mrecs:
            reasons.append(
                "No two sessions share equipment, exercise position, superset context and set "
                "count at this exact load; showing single-session history. Pick two sessions "
                "to compare with the mismatch warned."
            )
    sessions = [_summary(r) for r in recs if r["movement"] == movement and r["load_key"] == load][
        :MAX_SESSIONS
    ]
    loads_opt = [
        {
            "load_key": k,
            "label": f"{round(k * LB_PER_KG, 1)} lb",
            "sessions": sum(1 for r in recs if r["movement"] == movement and r["load_key"] == k),
        }
        for k in sorted({r["load_key"] for r in recs if r["movement"] == movement}, reverse=True)
    ]
    if not recs:
        reasons.append(
            "No lift has two or more non-warm-up sets at the same positive load in the window."
        )

    cmp_: dict[str, Any] | None = None
    if pair:
        pa, pb = _summary(pair[0]), _summary(pair[1])
        n = max(len(pa["sets"]), len(pb["sets"]))
        table = [
            {
                "n": i + 1,
                "a": pa["sets"][i] if i < len(pa["sets"]) else None,
                "b": pb["sets"][i] if i < len(pb["sets"]) else None,
            }
            for i in range(n)
        ]
        cmp_ = {
            "a": pa,
            "b": pb,
            "table": table,
            "warnings": _warnings(pa, pb),
            "sentence": _sentence(pa, pb),
            "selected_by": "explicit" if (a and b) else "latest comparable pair by date",
        }
    status = "descriptive" if pair else "insufficient"
    return {
        "as_of": str(today),
        "generated_at": now.isoformat(),
        "status": status,
        "reasons": reasons,
        "sources": [
            {
                "key": "workout_sets_dedup",
                "first_date": str(since),
                "last_date": str(today),
                "valid_dates": len({r["date"] for r in recs}),
                "unit": "sessions",
                "definition_version": DEFINITION_VERSION,
            }
        ],
        "counts": {
            "raw": len(rows),
            "eligible": len(recs),
            "excluded_by_reason": skipped,
            "missing": missing,
            "independent_units": len({r["workout_id"] for r in recs}),
        },
        "data": {
            "movement": movement,
            "load_key": load,
            "movements": mlist,
            "loads": loads_opt,
            "sessions": sessions,
            "comparison": cmp_,
            "buckets": BUCKETS,
            "ingest_audit": _audit(conn, since, missing),
            "method": (
                "Sets are the non-warm-up Hevy sets of one exercise entry at one exact per-hand "
                "load, paired by set position. A and B are the earlier and later session. The "
                "default pair is the latest comparable pair by date; it is never chosen for its "
                "size of change."
            ),
        },
    }
