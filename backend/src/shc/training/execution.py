"""Executed work: plan revisions, the plan-to-workout link, openers and muscle exposure.

Three questions were answered from the wrong evidence:

* *Was this plan written before the session started?* ``workout_plans`` keeps one
  row per date and overwrites its ``created_at``, so a plan saved after the workout
  looked identical to one saved before it. Accepted plans are now also appended to
  ``plan_revisions`` (migration 0136) and the link reads the last revision accepted
  before the session began.
* *Which movement did Rob actually open with?* Hevy's ``exercise_index`` says; a
  missing or tied index is unknown, never guessed.
* *Which region did yesterday train?* A raw set majority called seven lower sets
  plus eight curl sets and two rear-delt sets "upper". The exposure vector keeps
  physical sets, primary credit, secondary credit, effort and last touch per muscle,
  and a region is read off the muscles its anchor lifts need.

A real workout always contributes its stimulus, matched to a plan or not; only the
adherence link and the opener lock need a verified match.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc.research_coverage import LOCAL_TZ, _after, _aliases
from shc.training.load_mechanics import _SIDE_SUFFIX_RE, set_weight_sql

log = logging.getLogger(__name__)

MATCH_OVERLAP = 0.5
"""Share of the performed distinct working movements the plan must name (the existing rotation rule)."""

REGION_TOUCH_SETS = 2.0
"""Primary-credited sets on a region's anchor muscles before the region counts as touched.

A conservative default, not a physiological rule: one anchor-muscle pair (two sets)
is a real exposure, a single set is warm-up-like. Named so a review can move it.
"""

OPENER_STATUSES = ("matched", "performed_later", "substituted", "skipped", "unknown")

ANCHOR_REGION_MUSCLES: dict[str, frozenset[str]] = {
    "upper": frozenset({"chest", "lats", "mid_back", "front_delts"}),
    "lower": frozenset({"quads", "glutes", "hamstrings"}),
}


def plan_hash(plan: dict) -> str:
    """Stable hash of the plan's content, ignoring volatile bookkeeping keys."""
    body = {k: v for k, v in plan.items() if k not in ("generated_at", "snapped", "rep_outs")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def plan_exercises(plan: dict) -> list[dict]:
    """Exercises in plan order across blocks."""
    return [ex for b in plan.get("blocks") or [] for ex in b.get("exercises") or []]


def movement_key(name: str, alias: dict[str, str] | None = None) -> str:
    """Canonical movement identity: lowercase, alias-resolved, side tag removed.

    ``(Left)`` and ``(Right)`` are one movement here (the two halves of one bilateral
    pair); set accounting keeps the sides apart through ``set_weight_sql``.
    """
    n = _SIDE_SUFFIX_RE.sub("", str(name).strip()).strip().lower()
    return (alias or {}).get(n, n)


# ── Revisions ────────────────────────────────────────────────────────────────


def record_revision(
    conn: duckdb.DuckDBPyConnection,
    plan_date: date,
    plan: dict,
    *,
    source: str,
    decision: dict | None = None,
    objective_version: int | None = None,
) -> dict[str, Any]:
    """Append an accepted plan as the next revision of ``plan_date``.

    Identical content is not a new revision: the existing one is returned with
    ``created`` False, so a retried submit is idempotent. Never rewrites an earlier
    revision and never backdates ``accepted_at``.
    """
    digest = plan_hash(plan)
    last = conn.execute(
        "SELECT revision, plan_hash FROM plan_revisions WHERE plan_date = ? "
        "ORDER BY revision DESC LIMIT 1",
        [plan_date],
    ).fetchone()
    if last and last[1] == digest:
        return {"revision": int(last[0]), "plan_hash": digest, "created": False}
    revision = (int(last[0]) + 1) if last else 1
    conn.execute(
        """
        INSERT INTO plan_revisions
            (plan_date, revision, accepted_at, plan_hash, plan_json, source,
             objective_version, decision_json, superseded_revision)
        VALUES (?, ?, now(), ?, ?, ?, ?, ?, ?)
        """,
        [
            plan_date,
            revision,
            digest,
            json.dumps(plan, default=str),
            source,
            objective_version,
            json.dumps(decision, default=str) if decision is not None else None,
            int(last[0]) if last else None,
        ],
    )
    return {"revision": revision, "plan_hash": digest, "created": True}


def delete_revisions(conn: duckdb.DuckDBPyConnection, plan_date: date | str) -> None:
    """Explicit deletion of a day's plan removes its linked copies too."""
    conn.execute("DELETE FROM plan_revisions WHERE plan_date = ?", [plan_date])


# ── Plan status ──────────────────────────────────────────────────────────────

PLAN_STATUSES = (
    "prior_date",
    "provisional",
    "executed",
    "validated_today",
    "sending",
    "delivery_failed",
)


def plan_status(
    plan_date: date, today: date, *, executed: bool, delivery_status: str | None
) -> str:
    """One explicit status for a served plan, so the frontend never infers it.

    Order matters: a past date is prior regardless of delivery; an executed plan is
    executed; a failed or in-flight delivery outranks "validated"; a future date is
    provisional (it was validated against today's state, not its own).
    """
    if plan_date < today:
        return "prior_date"
    if executed:
        return "executed"
    if delivery_status == "delivery_failed":
        return "delivery_failed"
    if delivery_status == "sending":
        return "sending"
    if plan_date > today:
        return "provisional"
    return "validated_today"


def set_delivery(
    conn: duckdb.DuckDBPyConnection,
    plan_date: date,
    revision: int,
    status: str,
    *,
    key: str | None = None,
    detail: str | None = None,
) -> None:
    """Record a revision's delivery state (saved_locally, sending, delivered, delivery_failed)."""
    conn.execute(
        "UPDATE plan_revisions SET delivery_status = ?, delivery_key = COALESCE(?, delivery_key), "
        "delivery_detail = ?, delivered_at = CASE WHEN ? = 'delivered' THEN now() "
        "ELSE delivered_at END WHERE plan_date = ? AND revision = ?",
        [status, key, detail, status, plan_date, revision],
    )


def latest_delivery(conn: Any, plan_date: date | str) -> dict[str, Any] | None:
    """Latest revision's identity and delivery state for a plan date."""
    row = conn.execute(
        "SELECT revision, plan_hash, delivery_status, delivery_key, delivery_detail "
        "FROM plan_revisions WHERE plan_date = ? ORDER BY revision DESC LIMIT 1",
        [plan_date],
    ).fetchone()
    if not row:
        return None
    return {
        "revision": int(row[0]),
        "plan_hash": row[1],
        "delivery_status": row[2],
        "delivery_key": row[3],
        "delivery_detail": row[4],
    }


# ── Plan to workout link ─────────────────────────────────────────────────────


# ExecutionMatch.status vocabulary, served as plan.execution.match_status. A real link is
# "matched" (read opener_status for matched / performed_later / substituted / skipped).
# "no_session", "non_hevy", "no_plan" mean no link exists; "unknown" is served only when
# the link could not be computed (never a guess).
MATCH_STATUSES = (
    "matched", "plan_after_start", "mismatch", "ambiguous", "empty_session",
    "unreadable_plan", "no_plan", "no_session", "non_hevy", "unknown",
)  # fmt: skip


def match_fields(conn: Any, plan_date: date) -> dict[str, Any]:
    """The additive ``plan.execution`` match fields; ``unknown`` when the link fails.

    ``sets_by_exercise`` is present only for a ``matched`` session: plan exercise name
    (as written in the plan) to working sets logged so far, warm-ups excluded and
    ``reps > 0`` like the link itself. Each logged row counts once, so a ``(Left)`` and
    a ``(Right)`` set are two, the way the session cap counts a one-arm set. A planned
    movement not yet touched reads 0.
    """
    try:
        m = match_plan(conn, plan_date)
        sets = _sets_by_exercise(conn, m) if m.status == "matched" else None
    except (duckdb.Error, ValueError, KeyError, TypeError) as exc:
        log.warning("match_plan failed for %s: %s", plan_date, exc)
        return {"match_status": "unknown", "match_reason": f"link failed: {type(exc).__name__}",
                "match_opener_status": "unknown"}  # fmt: skip
    out: dict[str, Any] = {"match_status": m.status, "match_reason": m.reason,
                           "match_opener_status": m.opener_status}  # fmt: skip
    if sets is not None:
        out["sets_by_exercise"] = sets
    return out


def _sets_by_exercise(conn: Any, m: ExecutionMatch) -> dict[str, int]:
    alias = _aliases(conn)
    counts: dict[str, int] = defaultdict(int)
    for (name,) in conn.execute(
        "SELECT exercise FROM workout_sets "
        "WHERE workout_id = ? AND NOT COALESCE(is_warmup, FALSE) AND reps > 0",
        [m.workout_id],
    ).fetchall():
        counts[movement_key(str(name), alias)] += 1
    names = [str(e["name"]) for e in plan_exercises(m.plan or {}) if e.get("name")]
    return {n: counts.get(movement_key(n, alias), 0) for n in names}


_TAG_RE = re.compile(r"\s*\(([^)]*)\)\s*$")


def _base_and_tag(name: str) -> tuple[str, str | None]:
    """Hevy title split into ``(base movement, equipment tag)``; side tags are dropped."""
    n = _SIDE_SUFFIX_RE.sub("", str(name).strip()).strip()
    hit = _TAG_RE.search(n)
    if not hit:
        return n.lower(), None
    return n[: hit.start()].strip().lower(), hit.group(1).strip().lower()


def context_fields(conn: Any, plan_date: date, plan: dict) -> dict[str, Any]:
    """``context_by_exercise``: per plan exercise, only the flags the stored data supports.

    Compared with the last earlier Hevy session (within 90 days) that did the movement:
      * ``machine_changed``: same base title, but the equipment tag in parentheses
        differs from every tag logged that session. Absent when either side has no tag.
        There is no equipment column anywhere (the template cache holds muscle and
        category only), so a change within one title is not detectable and never guessed.
      * ``moved_earlier``: the movement's 1-based position among that session's
        movements is later than its position in this plan's order. Absent unless that
        session's ``exercise_index`` order is complete and untied.
    An exercise with no derivable flag is left out; an unreadable lookup returns ``{}``.
    """
    names = [str(e["name"]) for e in plan_exercises(plan) if e.get("name")]
    if not names:
        return {}
    try:
        alias = _aliases(conn)
        rows = conn.execute(
            f"""
            SELECT w.id, (w.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE AS d, ws.exercise,
                   ws.exercise_index
            FROM workout_sets ws JOIN workouts w ON w.id = ws.workout_id
            WHERE w.source = 'hevy' AND NOT COALESCE(ws.is_warmup, FALSE) AND ws.reps > 0
              AND (w.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE < ?
              AND (w.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE >= ?
            """,
            [plan_date, plan_date - timedelta(days=90)],
        ).fetchall()
    except (duckdb.Error, ValueError, TypeError) as exc:
        log.warning("context lookup failed for %s: %s", plan_date, exc)
        return {}
    sessions: dict[str, dict[str, Any]] = {}
    for wid, d, ex, idx in rows:
        s = sessions.setdefault(wid, {"d": d, "names": set(), "idx": {}})
        s["names"].add(str(ex))
        key = movement_key(str(ex), alias)
        s["idx"].setdefault(key, set()).add(idx)
    newest = sorted(sessions.values(), key=lambda s: s["d"], reverse=True)
    plan_pos = {movement_key(n, alias): i + 1 for i, n in enumerate(names)}
    out: dict[str, dict[str, bool]] = {}
    for name in names:
        flags: dict[str, bool] = {}
        base, tag = _base_and_tag(name)
        prior = next(
            (s for s in newest if any(_base_and_tag(x)[0] == base for x in s["names"])), None
        )
        if prior and tag:
            tags = {
                t
                for x in prior["names"]
                if _base_and_tag(x)[0] == base
                for t in [_base_and_tag(x)[1]]
            }
            if None not in tags:
                flags["machine_changed"] = tag not in tags
        key = movement_key(name, alias)
        prior_m = next((s for s in newest if key in s["idx"]), None)
        if prior_m:
            firsts: dict[str, int] = {}
            ok = True
            for k, idxs in prior_m["idx"].items():
                if None in idxs:
                    ok = False
                    break
                firsts[k] = min(idxs)
            if ok and len(set(firsts.values())) == len(firsts):
                pos = sorted(firsts, key=firsts.__getitem__).index(key) + 1
                flags["moved_earlier"] = plan_pos[key] < pos
        if flags:
            out[name] = flags
    return out


@dataclass
class ExecutionMatch:
    """One plan date's link to one Hevy workout, or the reason there is none."""

    plan_date: date
    status: str
    reason: str
    workout_id: str | None = None
    revision: int | None = None
    legacy_revision: bool = False
    overlap: float | None = None
    planned_opener: str | None = None
    actual_opener: str | None = None
    opener_status: str = "unknown"
    opener_reason: str = ""
    performed: list[str] = field(default_factory=list)
    plan: dict | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_date": self.plan_date.isoformat(),
            "status": self.status,
            "reason": self.reason,
            "workout_id": self.workout_id,
            "revision": self.revision,
            "legacy_revision": self.legacy_revision,
            "overlap": self.overlap,
            "planned_opener": self.planned_opener,
            "actual_opener": self.actual_opener,
            "opener_status": self.opener_status,
            "opener_reason": self.opener_reason,
            "approved_substitution": None,
        }


def _load_window(conn: duckdb.DuckDBPyConnection, start: date, end: date) -> dict[str, Any]:
    """Everything the link needs for plan dates in ``[start, end)``, in four queries."""
    workouts = conn.execute(
        f"""
        SELECT id, started_at, (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE, source
        FROM workouts
        WHERE (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE >= ?
          AND (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE < ?
        """,
        [start, end],
    ).fetchall()
    ids = [w[0] for w in workouts if w[3] == "hevy"]
    sets: dict[str, list[tuple[str, int | None, int | None]]] = defaultdict(list)
    if ids:
        marks = ",".join("?" for _ in ids)
        for wid, ex, idx, set_idx in conn.execute(
            f"""
            SELECT workout_id, exercise, exercise_index, set_idx FROM workout_sets
            WHERE workout_id IN ({marks}) AND NOT COALESCE(is_warmup, FALSE) AND reps > 0
            """,
            ids,
        ).fetchall():
            sets[wid].append((str(ex), idx, set_idx))
    revs: dict[date, list[tuple[int, datetime, str, bool]]] = defaultdict(list)
    for d, rev, at, pj in conn.execute(
        "SELECT plan_date, revision, accepted_at, plan_json FROM plan_revisions "
        "WHERE plan_date >= ? AND plan_date < ? ORDER BY plan_date, revision",
        [start, end],
    ).fetchall():
        revs[d].append((int(rev), at, pj, False))
    for d, at, pj in conn.execute(
        "SELECT date, created_at, plan_json FROM workout_plans WHERE date >= ? AND date < ?",
        [start, end],
    ).fetchall():
        if d not in revs:
            revs[d].append((0, at, pj, True))
    return {"workouts": workouts, "sets": sets, "revs": revs}


def _opener(rows: list[tuple[str, int | None, int | None]]) -> tuple[str | None, str]:
    """First working movement by ``exercise_index``; missing or tied order is unknown."""
    if not rows:
        return None, "no working sets"
    by_ex: dict[str, int] = {}
    for ex, idx, _ in rows:
        if idx is None:
            return None, "exercise order missing"
        by_ex[ex] = min(by_ex.get(ex, idx), idx)
    first = min(by_ex.values())
    leaders = [ex for ex, i in by_ex.items() if i == first]
    if len(leaders) != 1:
        return None, "exercise order tied"
    return leaders[0], "ok"


def _opener_outcome(
    planned: str | None, actual: str | None, performed: set[str], reason: str, conn: Any
) -> tuple[str, str]:
    if actual is None:
        return "unknown", reason
    if planned is None:
        return "unknown", "plan has no first exercise"
    if planned == actual:
        return "matched", "ok"
    if planned in performed:
        return "performed_later", "planned opener performed later in the session"
    if _shares_primary(conn, planned, actual):
        return "substituted", "a different movement for the same primary muscle opened"
    return "skipped", "planned opener was not performed"


def _shares_primary(conn: Any, a: str, b: str) -> bool:
    rows = conn.execute(
        "SELECT lower(exercise_name), muscle FROM exercise_muscle WHERE role = 'primary' "
        "AND lower(exercise_name) IN (?, ?)",
        [a, b],
    ).fetchall()
    by: dict[str, set[str]] = defaultdict(set)
    for n, m in rows:
        by[_SIDE_SUFFIX_RE.sub("", n).strip()].add(m)
    return bool(by.get(a) and by.get(b) and by[a] & by[b])


def _match_day(
    conn: duckdb.DuckDBPyConnection, d: date, win: dict[str, Any], alias: dict[str, str]
) -> ExecutionMatch:
    day_workouts = [w for w in win["workouts"] if w[2] == d]
    hevy = [w for w in day_workouts if w[3] == "hevy"]
    revs = win["revs"].get(d, [])
    if not hevy:
        reason = "only non-Hevy sessions that day" if day_workouts else "no session that day"
        return ExecutionMatch(d, "no_session" if not day_workouts else "non_hevy", reason)
    if len(hevy) > 1:
        return ExecutionMatch(d, "ambiguous", f"{len(hevy)} sessions that day; not combined")
    wid, started = hevy[0][0], hevy[0][1]
    if not revs:
        return ExecutionMatch(d, "no_plan", "no accepted plan for that date", workout_id=wid)
    before = [r for r in revs if not _after(r[1], started)]
    post_start = not before
    rev, _, pj, legacy = (before or revs)[-1]
    try:
        plan = json.loads(pj)
    except (TypeError, ValueError):
        return ExecutionMatch(d, "unreadable_plan", "plan JSON unreadable", workout_id=wid)
    exs = plan_exercises(plan)
    names = [str(e["name"]) for e in exs if e.get("name")]
    if not names:
        return ExecutionMatch(d, "unreadable_plan", "plan names no exercises", workout_id=wid)
    rows = win["sets"].get(wid, [])
    performed = {movement_key(ex, alias) for ex, _, _ in rows}
    if not performed:
        return ExecutionMatch(d, "empty_session", "no working sets logged", workout_id=wid)
    planned = {movement_key(n, alias) for n in names}
    overlap = len(planned & performed) / len(performed)
    if overlap < MATCH_OVERLAP:
        return ExecutionMatch(
            d, "mismatch", f"plan names {overlap:.0%} of the movements performed",
            workout_id=wid, revision=rev, legacy_revision=legacy, overlap=round(overlap, 2),
        )  # fmt: skip
    if post_start:
        # Counts for the rotation (existing semantics) but never as adherence or an opener lock.
        return ExecutionMatch(
            d, "plan_after_start", "plan was accepted after the session began",
            workout_id=wid, revision=rev, legacy_revision=legacy, overlap=round(overlap, 2),
            plan=plan,
        )  # fmt: skip
    actual, why = _opener(rows)
    actual_key = movement_key(actual, alias) if actual else None
    planned_open = movement_key(names[0], alias)
    status, status_why = _opener_outcome(planned_open, actual_key, performed, why, conn)
    return ExecutionMatch(
        d, "matched", "ok", workout_id=wid, revision=rev, legacy_revision=legacy,
        overlap=round(overlap, 2), planned_opener=names[0], actual_opener=actual,
        opener_status=status, opener_reason=status_why, performed=sorted(performed), plan=plan,
    )  # fmt: skip


def match_plans(
    conn: duckdb.DuckDBPyConnection, start: date, end: date
) -> dict[date, ExecutionMatch]:
    """Plan-to-workout links for every plan date in ``[start, end)``.

    A plan matches a workout only when it is the Hevy session of that Pacific date
    (one, never combined), the plan was accepted before the session began, and the
    plan names at least half of the distinct working movements performed. Anything
    else is reported with its reason and carries no adherence weight.
    """
    win = _load_window(conn, start, end)
    alias = _aliases(conn)
    dates = sorted(set(win["revs"]))
    return {d: _match_day(conn, d, win, alias) for d in dates}


def match_plan(conn: duckdb.DuckDBPyConnection, plan_date: date) -> ExecutionMatch:
    """The link for one plan date."""
    out = match_plans(conn, plan_date, plan_date + timedelta(days=1))
    return out.get(plan_date) or ExecutionMatch(plan_date, "no_plan", "no accepted plan")


# ── Exposure ─────────────────────────────────────────────────────────────────


def exposure_vector(conn: duckdb.DuckDBPyConnection, day: date) -> dict[str, dict[str, Any]]:
    """Per-muscle exposure for one Pacific day from Hevy working sets.

    ``physical_sets`` counts each physical set once: a left/right pair of side-tagged
    rows is one set (each row weighs 0.5), so it never double-counts a unilateral set;
    bodyweight sets (no logged load) count; an exercise missing from the muscle map
    contributes nothing and is logged at debug;
    ``primary_credit``/``secondary_credit`` use the engine's own side-aware credit, so
    a set is never charged twice toward capacity: capacity reads ``physical_sets``,
    the weekly budget reads the credits. ``effort`` is the mean logged RPE on the
    muscle's primary sets, ``None`` when none were rated.
    """
    from shc.training.volume import _RPE_GATE, _STIMULATING, SECONDARY_CREDIT

    rows = conn.execute(
        f"""
        SELECT ws.exercise, m.primary_muscle, m.secondary_muscles,
               {set_weight_sql("ws.exercise")} AS w, ws.rpe,
               ({_STIMULATING} AND {_RPE_GATE}) AS counts
        FROM workout_sets ws
        JOIN workouts k ON k.id = ws.workout_id AND k.source = 'hevy'
        LEFT JOIN exercise_muscle_map m ON ws.exercise = m.exercise_name
        WHERE (k.started_at AT TIME ZONE '{LOCAL_TZ}')::DATE = ?
          AND NOT COALESCE(ws.is_warmup, FALSE) AND ws.reps > 0
        """,
        [day],
    ).fetchall()
    vec: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"physical_sets": 0, "primary_credit": 0.0, "secondary_credit": 0.0, "_rpe": []}
    )
    for name, primary, secondary, w, rpe, counts in rows:
        if primary is None:
            log.debug("exposure: %r is not in exercise_muscle_map", name)
            continue
        v = vec[primary]
        v["physical_sets"] += float(w)
        if rpe is not None:
            v["_rpe"].append(float(rpe))
        if counts:
            v["primary_credit"] += float(w)
            for sec in secondary or []:
                vec[sec]["secondary_credit"] += float(w) * SECONDARY_CREDIT
    out: dict[str, dict[str, Any]] = {}
    for muscle, v in vec.items():
        rpes = v.pop("_rpe")
        v["effort"] = round(sum(rpes) / len(rpes), 2) if rpes else None
        v["last_touch"] = day.isoformat() if v["physical_sets"] else None
        out[muscle] = v
    return out


def region_dose(vector: dict[str, dict[str, Any]]) -> dict[str, float]:
    """Primary credit on each region's anchor muscles; the basis for "region touched"."""
    return {
        region: round(sum(vector.get(m, {}).get("primary_credit", 0.0) for m in muscles), 2)
        for region, muscles in ANCHOR_REGION_MUSCLES.items()
    }


def regions_touched(vector: dict[str, dict[str, Any]]) -> set[str]:
    """Regions whose anchor muscles got at least :data:`REGION_TOUCH_SETS` credited sets.

    A mixed or full-body day returns both. Arm and rear-delt work alone touches
    neither, so curls after a leg day do not turn it into an upper day.
    """
    return {r for r, dose in region_dose(vector).items() if dose >= REGION_TOUCH_SETS}
