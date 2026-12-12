"""Opportunity cost engine: which optional time slots fit a week's minute budget.

Computation only. A minute is a discretionary allocation; v1 compares per-day budgets,
not clock-time collisions. No gain, injury, recovery or sleep outcome is estimated, and
nothing here writes to the database or to Hevy.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

import duckdb
from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

LOCAL_TZ = "America/Los_Angeles"
MAX_SLOTS = 12
MAX_SUBSETS = 4096
MAX_DAY_MINUTES = 1440
EXTRA_HOUR_MINUTES = 60
MAX_OPTIONS_PER_ROW = 20
CONTEXT_WEEKS = 4

SlotKind = Literal["lift", "court", "cardio", "sleep_opportunity", "mobility"]

OBJECTIVE_KEYS = (
    "lift_days",
    "lift_minutes",
    "court_minutes",
    "cardio_minutes",
    "sleep_opportunity_minutes",
    "mobility_minutes",
    "free_minutes",
)
DEFAULT_OBJECTIVES = ("lift_days", "court_minutes", "free_minutes")
_KIND_AXIS = {
    "lift": "lift_minutes",
    "court": "court_minutes",
    "cardio": "cardio_minutes",
    "sleep_opportunity": "sleep_opportunity_minutes",
    "mobility": "mobility_minutes",
}


class ScheduleInputError(ValueError):
    """The request is internally impossible; the route maps this to 422."""


class SlotIn(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    day: int = Field(ge=0, le=6)
    kind: SlotKind
    minutes: int = Field(ge=1, le=MAX_DAY_MINUTES)
    template_id: str | None = Field(default=None, max_length=80)


class ExtraHourIn(BaseModel):
    day: int = Field(ge=0, le=6)
    candidate_slot_ids: list[str] = Field(min_length=1, max_length=MAX_SLOTS)


class SchedulePreviewIn(BaseModel):
    week_start: date
    available_minutes: list[int] = Field(min_length=7, max_length=7)
    locked_minutes: list[int] = Field(min_length=7, max_length=7)
    optional_slots: list[SlotIn] = Field(default_factory=list, max_length=MAX_SLOTS)
    objectives: list[str] = Field(default_factory=list, max_length=len(OBJECTIVE_KEYS))
    one_more_hour: ExtraHourIn | None = None
    obligations_unrepresentable: bool = False


def _validate(req: SchedulePreviewIn) -> tuple[list[SlotIn], tuple[str, ...]]:
    if req.week_start.weekday() != 0:
        raise ScheduleInputError(f"week_start {req.week_start} is not a Monday")
    for name, vals in (
        ("available_minutes", req.available_minutes),
        ("locked_minutes", req.locked_minutes),
    ):
        for d, v in enumerate(vals):
            if not 0 <= v <= MAX_DAY_MINUTES:
                raise ScheduleInputError(f"{name}[{d}]={v} outside 0-{MAX_DAY_MINUTES}")
    for d, (a, k) in enumerate(zip(req.available_minutes, req.locked_minutes, strict=True)):
        if k > a:
            raise ScheduleInputError(
                f"locked_minutes[{d}]={k} exceeds available_minutes[{d}]={a} by {k - a}"
            )
    ids = [s.id for s in req.optional_slots]
    if len(set(ids)) != len(ids):
        raise ScheduleInputError("optional slot ids must be unique")
    objectives = tuple(dict.fromkeys(req.objectives)) or DEFAULT_OBJECTIVES
    bad = [o for o in objectives if o not in OBJECTIVE_KEYS]
    if bad:
        raise ScheduleInputError(f"unknown objectives {bad}; allowed {list(OBJECTIVE_KEYS)}")
    if req.one_more_hour:
        missing = [i for i in req.one_more_hour.candidate_slot_ids if i not in ids]
        if missing:
            raise ScheduleInputError(f"one_more_hour candidates not in optional_slots: {missing}")
        day = req.one_more_hour.day
        if req.available_minutes[day] + EXTRA_HOUR_MINUTES > MAX_DAY_MINUTES:
            raise ScheduleInputError(
                f"day {day} cannot take {EXTRA_HOUR_MINUTES} more minutes "
                f"({req.available_minutes[day]} of {MAX_DAY_MINUTES} already)"
            )
    return sorted(req.optional_slots, key=lambda s: s.id), objectives


def _enumerate(
    slots: list[SlotIn], residual: list[int], objectives: tuple[str, ...], free_total: int
) -> tuple[list[dict[str, Any]], int]:
    """Every feasible subset as {ids, axes, adjacent}; plus the count enumerated."""
    n = len(slots)
    out: list[dict[str, Any]] = []
    for mask in range(1 << n):
        chosen = [slots[i] for i in range(n) if mask >> i & 1]
        per_day = [0] * 7
        for s in chosen:
            per_day[s.day] += s.minutes
        if any(per_day[d] > residual[d] for d in range(7)):
            continue
        axes: dict[str, int] = dict.fromkeys(OBJECTIVE_KEYS, 0)
        for s in chosen:
            axes[_KIND_AXIS[s.kind]] += s.minutes
        lift_days = {s.day for s in chosen if s.kind == "lift"}
        court_days = {s.day for s in chosen if s.kind == "court"}
        axes["lift_days"] = len(lift_days)
        axes["free_minutes"] = free_total - sum(per_day)
        adjacent = sum(1 for c in court_days for lf in lift_days if abs(c - lf) == 1)
        out.append(
            {
                "ids": [s.id for s in chosen],
                "axes": axes,
                "tuple": tuple(axes[o] for o in objectives),
                "adjacent_court_lift_pairs": adjacent,
            }
        )
    return out, 1 << n


def _dominates(a: tuple[int, ...], b: tuple[int, ...]) -> bool:
    return all(x >= y for x, y in zip(a, b, strict=True)) and a != b


def _frontier(
    subsets: list[dict[str, Any]], objectives: tuple[str, ...]
) -> tuple[list[dict[str, Any]], int]:
    groups: dict[tuple[int, ...], list[dict[str, Any]]] = {}
    for s in subsets:
        groups.setdefault(s["tuple"], []).append(s)
    tuples = list(groups)
    front = [t for t in tuples if not any(_dominates(o, t) for o in tuples)]
    rows = []
    for t in sorted(front, reverse=True):
        opts = sorted(groups[t], key=lambda s: (len(s["ids"]), s["ids"]))
        rows.append(
            {
                "objectives": dict(zip(objectives, t, strict=True)),
                "option_count": len(opts),
                "options": [
                    {
                        "slot_ids": o["ids"],
                        "axes": o["axes"],
                        "adjacent_court_lift_pairs": o["adjacent_court_lift_pairs"],
                    }
                    for o in opts[:MAX_OPTIONS_PER_ROW]
                ],
                "text": _row_text(dict(zip(objectives, t, strict=True)), len(opts)),
            }
        )
    dominated = len(subsets) - sum(len(groups[t]) for t in front)
    return rows, dominated


def _row_text(values: dict[str, int], n: int) -> str:
    body = ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in values.items())
    return f"{body}; {n} equivalent option{'s' if n != 1 else ''}"


def _binding(slots: list[SlotIn], residual: list[int]) -> list[dict[str, int | str]]:
    """Per-slot deficit for slots that cannot fit alone, smallest deficit first."""
    rows = [
        {
            "slot_id": s.id,
            "day": s.day,
            "minutes": s.minutes,
            "residual": residual[s.day],
            "deficit": s.minutes - residual[s.day],
        }
        for s in slots
        if s.minutes > residual[s.day]
    ]
    return sorted(rows, key=lambda r: (r["deficit"], r["day"], r["slot_id"]))


def _solve(
    slots: list[SlotIn], available: list[int], locked: list[int], objectives: tuple[str, ...]
) -> dict[str, Any]:
    residual = [a - k for a, k in zip(available, locked, strict=True)]
    subsets, enumerated = _enumerate(slots, residual, objectives, sum(residual))
    rows, dominated = _frontier(subsets, objectives)
    placeable = [s for s in slots if s.minutes <= residual[s.day]]
    return {
        "residual": residual,
        "subsets": subsets,
        "enumerated": enumerated,
        "feasible": len(subsets),
        "dominated": dominated,
        "frontier": rows,
        "nothing_placeable": bool(slots) and not placeable,
        "binding": _binding(slots, residual) if slots and not placeable else [],
    }


def _context(conn: duckdb.DuckDBPyConnection | None, week_start: date) -> dict[str, Any]:
    """Recent logged weeks as context only; never projected into the preview week."""
    if conn is None:
        return {"available": False, "reason": "no database connection supplied"}
    try:
        rows = conn.execute(
            f"""
            SELECT date_trunc('week', started_at AT TIME ZONE '{LOCAL_TZ}')::DATE AS wk,
                   count(*) AS sets,
                   count(DISTINCT (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE) AS lift_days
            FROM workout_sets_dedup
            WHERE NOT is_warmup AND source = 'hevy'
              AND (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE < ?
              AND (started_at AT TIME ZONE '{LOCAL_TZ}')::DATE >=
                  ?::DATE - INTERVAL (?) DAY
            GROUP BY 1 ORDER BY 1
            """,
            [week_start, week_start, CONTEXT_WEEKS * 7],
        ).fetchall()
    except duckdb.Error as exc:
        log.warning("schedule context unavailable: %s", exc)
        return {"available": False, "reason": "workout history query failed"}
    return {
        "available": bool(rows),
        "reason": None if rows else "no logged lifting in the prior four weeks",
        "weeks": [{"week_start": str(w), "working_sets": s, "lift_days": d} for w, s, d in rows],
        "note": "context only; not projected into the previewed week",
    }


def _templates(conn: duckdb.DuckDBPyConnection | None, slots: list[SlotIn]) -> dict[str, Any]:
    wanted = sorted({s.template_id for s in slots if s.template_id})
    if not wanted:
        return {"requested": 0, "verified": [], "unverified": []}
    known: set[str] = set()
    if conn is not None:
        try:
            ph = ",".join("?" * len(wanted))
            known = {
                r[0]
                for r in conn.execute(
                    f"SELECT id FROM hevy_exercise_templates WHERE id IN ({ph})", wanted
                ).fetchall()
            }
        except duckdb.Error as exc:
            log.warning("template lookup failed: %s", exc)
    return {
        "requested": len(wanted),
        "verified": [t for t in wanted if t in known],
        "unverified": [t for t in wanted if t not in known],
        "set_counts": None,
        "set_counts_reason": "no verified per-template set accounting in v1",
    }


def build(
    request: SchedulePreviewIn | dict[str, Any],
    conn: duckdb.DuckDBPyConnection | None = None,
) -> dict[str, Any]:
    """Compute the feasible slot subsets and their Pareto frontier for one week.

    Args:
        request: Validated request model or its dict form.
        conn: Optional read connection for context and template checks only.

    Returns:
        The common analytics envelope; ``data.frontier`` holds the non-dominated rows.

    Raises:
        ScheduleInputError: Locked minutes, slots or objectives are impossible.
    """
    req = (
        request
        if isinstance(request, SchedulePreviewIn)
        else SchedulePreviewIn.model_validate(request)
    )
    slots, objectives = _validate(req)
    if (1 << len(slots)) > MAX_SUBSETS:
        raise ScheduleInputError(f"at most {MAX_SLOTS} optional slots")
    base = _solve(slots, req.available_minutes, req.locked_minutes, objectives)

    reasons: list[str] = []
    if not slots:
        status = "insufficient"
        reasons.append("no optional slots supplied")
    elif base["nothing_placeable"]:
        status = "insufficient"
        b = base["binding"][0]
        reasons.append(
            f"no optional slot fits: day {b['day']} has {b['residual']} residual minutes, "
            f"slot {b['slot_id']} needs {b['minutes']} (deficit {b['deficit']})"
        )
    else:
        status = "descriptive"
    if req.obligations_unrepresentable:
        reasons.append("obligations not representable: protocol compatibility unknown")

    extra = None
    if req.one_more_hour:
        day = req.one_more_hour.day
        avail2 = list(req.available_minutes)
        avail2[day] += EXTRA_HOUR_MINUTES
        wide = _solve(slots, avail2, req.locked_minutes, objectives)
        base_keys = {tuple(s["ids"]) for s in base["subsets"]}
        cand = set(req.one_more_hour.candidate_slot_ids)
        fresh = [
            s for s in wide["subsets"] if tuple(s["ids"]) not in base_keys and cand & set(s["ids"])
        ]
        fresh.sort(key=lambda s: (len(s["ids"]), s["ids"]))
        extra = {
            "day": day,
            "added_minutes": EXTRA_HOUR_MINUTES,
            "candidate_slot_ids": sorted(cand),
            "newly_feasible_count": len(fresh),
            "newly_feasible": [
                {"slot_ids": s["ids"], "axes": s["axes"]} for s in fresh[:MAX_OPTIONS_PER_ROW]
            ],
            "frontier": wide["frontier"],
            "text": f"{len(fresh)} newly feasible option(s) with 60 more minutes on day {day}",
        }

    days = [
        {"day": d, "available": a, "locked": k, "residual": a - k}
        for d, (a, k) in enumerate(zip(req.available_minutes, req.locked_minutes, strict=True))
    ]
    now = datetime.now(ZoneInfo(LOCAL_TZ))
    return {
        "as_of": str(now.date()),
        "generated_at": now.isoformat(),
        "status": status,
        "reasons": reasons,
        "sources": [
            {
                "key": "request",
                "first_date": str(req.week_start),
                "last_date": None,
                "valid_dates": 7,
                "unit": "minutes",
                "definition_version": "p11-v1",
            },
        ],
        "counts": {
            "raw": base["enumerated"],
            "eligible": base["feasible"],
            "excluded_by_reason": {"exceeds_day_residual": base["enumerated"] - base["feasible"]},
            "missing": {"template_set_counts": sum(1 for s in slots if s.template_id)},
            "independent_units": len(slots),
        },
        "data": {
            "week_start": str(req.week_start),
            "provisional": True,
            "provisional_note": "future sessions must pass day-of validation; never sent to Hevy",
            "protocol_compatibility": "unknown"
            if req.obligations_unrepresentable
            else "time_budget_only",
            "suggestion_enabled": not req.obligations_unrepresentable,
            "objectives": list(objectives),
            "days": days,
            "slot_count": len(slots),
            "subsets_enumerated": base["enumerated"],
            "subsets_feasible": base["feasible"],
            "subsets_dominated": base["dominated"],
            "frontier": base["frontier"],
            "binding": base["binding"],
            "one_more_hour": extra,
            "templates": _templates(conn, slots),
            "weekly_capacity_context": _context(conn, req.week_start),
            "claims": "time accounting only; no gain, injury, recovery or sleep estimate",
        },
    }
