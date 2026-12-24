from __future__ import annotations

import hashlib
import math
import statistics
from datetime import date, timedelta
from typing import Any

import duckdb

from shc.training.load_mechanics import effective_reps_sql, per_hand_sql

# Protocol, fixed in advance: lab notebook note "Biceps block switched to left arm
# against right arm: right 14 sets, left 8" (approved 2026-11-24). Do not edit.
# Moved one week on 2026-12-02, approved by the subject, before any set was logged:
# the planner had never been told about the block.
SLUG = "biceps-volume-left-vs-right-2026-11"
EXERCISE = {
    "left": "Single Arm Dumbbell Curl (Left)",
    "right": "Single Arm Dumbbell Curl (Right)",
}
PLACEBO_WEEK = date(2026, 12, 7)  # Monday; both arms 8 sets
FIRST_DOSE_WEEK = date(2026, 12, 14)
LAST_WEEK = date(2027, 2, 1)  # Monday of the final week, ends Sun 2027-02-07
DELOAD_WEEK = date(2027, 1, 11)  # excluded from dose weeks and delivery
SCORED_WEEKS = (date(2027, 1, 25), date(2027, 2, 1))  # the last two dose weeks
HIGH_SETS_MIN = 13.0
LOW_SETS_RANGE = (7.0, 9.0)
SUPPORTED_MIN_CHANGE = 2.0
RULED_OUT_BELOW = 1.0
SD_MULTIPLE = 2.0
# Per curl session, two sessions a week: biceps need two days between hard sessions.
SESSION_SETS_BASE = 4
SESSION_SETS_HIGH = 7
SESSIONS_PER_WEEK = 2
# What the result does to the plan, fixed 2026-12-23, before the look. The verdict above is
# untouched; this only decides whether a "supported" verdict is sure enough to move sets.
# The prior is centered on the smallest change worth having (RULED_OUT_BELOW), so on its own
# it argues for neither dose. Its spread puts the published gap between 5-9 and 10+ weekly
# sets (9.8% against 6.6%, training-volume-hypertrophy.md) about one SD above that center.
ACTION_PRIOR_SD = 2.0
ACTION_MIN_PROBABILITY = 0.80
ONE_REP_PCT = 2.5  # one rep at 10 reps moves an Epley e1RM by 1/40: the readout's resolution


def high_arm(slug: str = SLUG) -> str:
    """The high-dose arm, fixed by sha256(slug) parity: even is left, odd is right."""
    return "left" if int(hashlib.sha256(slug.encode()).hexdigest(), 16) % 2 == 0 else "right"


HIGH_ARM = high_arm()


def _weeks() -> list[date]:
    n = (LAST_WEEK - PLACEBO_WEEK).days // 7
    return [PLACEBO_WEEK + timedelta(weeks=i) for i in range(n + 1)]


def _phase(week: date) -> str:
    if week == PLACEBO_WEEK:
        return "placebo"
    return "deload" if week == DELOAD_WEEK else "dose"


def _week_status(week: date, today: date) -> str:
    """completed once its Sunday has passed, in_progress during it, else future."""
    if week > today:
        return "future"
    return "completed" if week + timedelta(days=7) <= today else "in_progress"


def _until(today: date) -> date:
    """Last day whose sets may be read: nothing after `today`, nothing past the block."""
    return min(today, LAST_WEEK + timedelta(days=6))


def _set_counts(
    conn: duckdb.DuckDBPyConnection, until: date = LAST_WEEK + timedelta(days=6)
) -> dict[tuple[date, str], int]:
    rows = conn.execute(
        """
        SELECT date_trunc('week', day_d)::DATE, exercise, COUNT(*)
        FROM workout_sets_dedup
        WHERE exercise IN (?, ?) AND NOT COALESCE(is_warmup, FALSE)
          AND day_d BETWEEN ? AND ?
        GROUP BY 1, 2
        """,
        [EXERCISE["left"], EXERCISE["right"], PLACEBO_WEEK, until],
    ).fetchall()
    arm_of = {v: k for k, v in EXERCISE.items()}
    return {(wk, arm_of[ex]): int(n) for wk, ex, n in rows}


def _test_set_e1rm(
    conn: duckdb.DuckDBPyConnection, until: date = LAST_WEEK + timedelta(days=6)
) -> dict[date, dict[str, float]]:
    """Per day and arm, e1RM of the first non-warmup set (lowest set_idx).

    The RIR adjustment is used for a day only when BOTH arms' test sets carry an RPE;
    otherwise both arms fall back to raw reps, so one arm's logged effort cannot
    read as a gap between equal arms (invariant 13's consistent-basis rule).
    """
    eff = effective_reps_sql("reps", "rpe")
    hand = per_hand_sql("weight_kg", "exercise", "day_d")
    rows = conn.execute(
        f"""
        SELECT day_d, exercise, ({hand}) * (1 + ({eff}) / 30.0),
               ({hand}) * (1 + reps / 30.0), rpe IS NOT NULL
        FROM (
            SELECT *, row_number() OVER (
                PARTITION BY day_d, exercise ORDER BY started_at, set_idx) AS rn
            FROM workout_sets_dedup
            WHERE exercise IN (?, ?) AND NOT COALESCE(is_warmup, FALSE)
              AND day_d BETWEEN ? AND ?
        )
        WHERE rn = 1 AND weight_kg > 0 AND reps > 0
        """,
        [EXERCISE["left"], EXERCISE["right"], PLACEBO_WEEK, until],
    ).fetchall()
    arm_of = {v: k for k, v in EXERCISE.items()}
    seen: dict[date, dict[str, tuple[float, float, bool]]] = {}
    for day, ex, adj, raw, has_rpe in rows:
        seen.setdefault(day, {})[arm_of[ex]] = (float(adj), float(raw), bool(has_rpe))
    out: dict[date, dict[str, float]] = {}
    for day, arms in seen.items():
        adjusted = len(arms) == 2 and all(a[2] for a in arms.values())
        out[day] = {arm: a[0] if adjusted else a[1] for arm, a in arms.items()}
    return out


def _gaps(tests: dict[date, dict[str, float]]) -> list[tuple[date, float]]:
    """Per-session gap%, right over left; sessions missing an arm are skipped."""
    return sorted(
        (d, 100.0 * (a["right"] / a["left"] - 1.0))
        for d, a in tests.items()
        if "left" in a and "right" in a
    )


def _mean(xs: list[float]) -> float | None:
    return statistics.fmean(xs) if xs else None


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 3)


def _action(
    verdict: str, change: float | None, gaps: list[tuple[date, float]], n_placebo: int, n_final: int
) -> dict[str, Any]:
    """What the finished block does to the weekly biceps budget.

    The verdict's own noise bound is the SD of two placebo sessions, which reads 0 when both
    arms log the same reps and then guards nothing. This one takes the noise from every
    session of the block (residuals about its trend, never below one rep) and asks how
    likely the high dose is to be worth more than RULED_OUT_BELOW.

    Args:
        verdict: The pre-registered verdict.
        change: Final minus placebo gap, in percent.
        gaps: Every paired session's gap.
        n_placebo: Paired sessions in the placebo week.
        n_final: Paired sessions in the scored weeks.

    Returns:
        ``weekly_sets`` (None leaves the budget alone), ``probability`` and ``reason``.
    """
    if verdict != "supported" or change is None:
        return {"weekly_sets": None, "probability": None, "reason": f"verdict is {verdict}"}
    xs = [float(d.toordinal()) for d, _ in gaps]
    ys = [g for _, g in gaps]
    slope, intercept = statistics.linear_regression(xs, ys)
    resid = sum((y - intercept - slope * x) ** 2 for x, y in zip(xs, ys, strict=True))
    # ponytail: treats sessions as independent; model the week if the gap drifts in runs.
    sd = max(math.sqrt(resid / max(len(ys) - 2, 1)), ONE_REP_PCT)
    noise_var = sd**2 * (1 / n_placebo + 1 / n_final)
    weight = ACTION_PRIOR_SD**2 / (ACTION_PRIOR_SD**2 + noise_var)
    post_sd = math.sqrt(weight * noise_var)
    prob = statistics.NormalDist().cdf(weight * (change - RULED_OUT_BELOW) / post_sd)
    act = prob >= ACTION_MIN_PROBABILITY
    return {
        "weekly_sets": SESSION_SETS_HIGH * SESSIONS_PER_WEEK if act else None,
        "probability": _r(prob),
        "reason": f"{prob:.0%} likely the high dose adds {RULED_OUT_BELOW:g}% or more "
        f"({'clears' if act else 'short of'} the {ACTION_MIN_PROBABILITY:.0%} needed to move sets)",
    }


def score(conn: duckdb.DuckDBPyConnection, today: date | None = None) -> dict[str, Any]:
    """Score the left-against-right biceps experiment. Read-only and deterministic.

    Args:
        conn: A DuckDB connection (only read).
        today: Evaluation date; the single look happens after the window closes.

    Returns:
        Weekly table, placebo SD, change, delivery check, verdict, reason and
        what the verdict does to the weekly budget.
    """
    today = today or date.today()
    until = _until(today)
    counts = _set_counts(conn, until)
    gaps = _gaps(_test_set_e1rm(conn, until))

    def week_of(d: date) -> date:
        return d - timedelta(days=d.weekday())

    by_week: dict[date, list[float]] = {}
    for d, g in gaps:
        by_week.setdefault(week_of(d), []).append(g)

    weekly = [
        {
            "week": w.isoformat(),
            "phase": _phase(w),
            "status": _week_status(w, today),
            "left_sets": counts.get((w, "left"), 0),
            "right_sets": counts.get((w, "right"), 0),
            "sessions_with_both_arms": len(by_week.get(w, [])),
            "mean_gap_pct": _r(_mean(by_week.get(w, []))),
        }
        for w in _weeks()
    ]

    placebo = by_week.get(PLACEBO_WEEK, [])
    placebo_sd = statistics.stdev(placebo) if len(placebo) >= 2 else None
    final = [g for w in SCORED_WEEKS for g in by_week.get(w, [])]
    placebo_mean, final_mean = _mean(placebo), _mean(final)
    change = None if placebo_mean is None or final_mean is None else final_mean - placebo_mean

    dose = [w for w in _weeks() if _phase(w) == "dose"]
    status = {w: _week_status(w, today) for w in dose}
    done = [w for w in dose if status[w] == "completed"]
    closed = today >= LAST_WEEK + timedelta(days=7)
    # Averages cover completed dose weeks only: a week that has not happened is
    # unobserved, not zero. Once the block closes every dose week is complete, so
    # the protocol's delivery check below is unchanged.
    avg = {
        arm: (statistics.fmean(counts.get((w, arm), 0) for w in done) if done else None)
        for arm in ("left", "right")
    }
    low = "left" if HIGH_ARM == "right" else "right"
    delivered: bool | None = None
    if closed:
        high_avg, low_avg = avg[HIGH_ARM] or 0.0, avg[low] or 0.0
        delivered = high_avg >= HIGH_SETS_MIN and LOW_SETS_RANGE[0] <= low_avg <= LOW_SETS_RANGE[1]

    def sets_for(arm: str) -> list[int | None]:
        return [None if status[w] == "future" else counts.get((w, arm), 0) for w in dose]

    delivery = {
        "delivered": delivered,
        "high_arm": HIGH_ARM,
        "avg_left_sets": _r(avg["left"]),
        "avg_right_sets": _r(avg["right"]),
        "completed_dose_weeks": len(done),
        "dose_weeks": [w.isoformat() for w in dose],
        "dose_week_status": [status[w] for w in dose],
        "weekly_left": sets_for("left"),
        "weekly_right": sets_for("right"),
    }

    end = LAST_WEEK + timedelta(days=7)
    if today < end:
        verdict, reason = (
            "pending",
            f"the single look is after the window closes ({end - timedelta(days=1)})",
        )
    elif delivered is not True:
        verdict, reason = "not_delivered", "dose delivery check failed"
    elif change is None:
        verdict, reason = (
            "inconclusive",
            "no paired sessions in the placebo week or the last two dose weeks",
        )
    elif (
        change >= SUPPORTED_MIN_CHANGE
        and placebo_sd is not None
        and change > SD_MULTIPLE * placebo_sd
    ):
        verdict, reason = "supported", "change clears +2.0 and twice the placebo SD"
    elif change < RULED_OUT_BELOW:
        verdict, reason = "ruled_out", "change is below +1.0"
    elif placebo_sd is None:
        verdict, reason = (
            "inconclusive",
            "placebo week had fewer than 2 paired sessions, so the noise bound is unknown",
        )
    else:
        verdict, reason = (
            "inconclusive",
            "change is between the bounds or does not exceed twice the placebo SD",
        )

    return {
        "slug": SLUG,
        "high_arm": HIGH_ARM,
        "weekly": weekly,
        "placebo_sd": _r(placebo_sd),
        "placebo_mean_gap_pct": _r(placebo_mean),
        "final_mean_gap_pct": _r(final_mean),
        "change": _r(change),
        "delivery": delivery,
        "verdict": verdict,
        "reason": reason,
        "action": _action(verdict, change, gaps, len(placebo), len(final)),
    }


def plan_lines(
    conn: duckdb.DuckDBPyConnection, planning_date: date, loggable: set[str]
) -> list[str]:
    """Planner context for the block on one day; empty outside it and on its deload.

    Args:
        conn: A DuckDB connection (only read).
        planning_date: The day being planned.
        loggable: Exercise names the planner may use.

    Returns:
        Context lines saying whether this is a curl day and what to program.
    """
    week = planning_date - timedelta(days=planning_date.weekday())
    if week not in _weeks() or _phase(week) == "deload":
        return []
    head = f"\n## BICEPS BLOCK (running experiment, {_phase(week)} week; overrides the biceps menu, rotation tags and set targets below)"
    missing = [n for n in EXERCISE.values() if n not in loggable]
    if missing:
        return [
            head,
            f"- BLOCKED: {', '.join(missing)} not in the Hevy exercise list. Do not "
            "program substitutes under another name; say in the plan notes that the "
            "block cannot run until they are created and synced.",
        ]
    done = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT day_d FROM workout_sets_dedup WHERE exercise IN (?, ?) "
            "AND NOT COALESCE(is_warmup, FALSE) AND day_d >= ? AND day_d < ? ORDER BY 1",
            [*EXERCISE.values(), PLACEBO_WEEK, planning_date],
        ).fetchall()
    ]
    this_week = [d for d in done if d >= week]
    # Tuesday to Friday are the lifting days.
    due = (
        planning_date.weekday() in (1, 2, 3, 4)
        and len(this_week) < SESSIONS_PER_WEEK
        and not (done and (planning_date - done[-1]).days < 2)
    )
    rule = (
        "- No other exercise with biceps as its primary muscle, today or any day of "
        "the block. Rows, pulldowns and chins stay as they are."
    )
    if not due:
        return [head, "- Not a curl day: program NO direct biceps work.", rule]

    sets = {arm: SESSION_SETS_BASE for arm in EXERCISE}
    if _phase(week) == "dose":
        sets[HIGH_ARM] = SESSION_SETS_HIGH
    first, second = ("left", "right") if len(done) % 2 == 0 else ("right", "left")
    out = [head, "- CURL DAY. Program both, in this order, after the compounds:"]
    for arm in (first, second):
        out.append(f"  · **{EXERCISE[arm]}**: {sets[arm]} sets, 8-12 reps")
    out.append("- If biceps is a forbidden muscle today, the gate wins: program neither arm.")
    out.append(
        "- Each arm's first working set is the test set: same load as last time, reps "
        "to RPE 9 or today's ceiling if lower, RPE logged for both arms."
    )
    out.append(
        "- Give both arms the SAME reps, weight_lbs and rpe_target. Ignore the per-arm "
        "progression lines for these two curls: they read each arm's last set, and the "
        "high-dose arm ends on more tired sets, so its target would come out lower."
    )
    last = {
        arm: conn.execute(
            "SELECT weight_kg, reps FROM workout_sets_dedup WHERE exercise = ? AND day_d = ? "
            "AND NOT COALESCE(is_warmup, FALSE) ORDER BY started_at, set_idx LIMIT 1",
            [name, done[-1] if done else None],
        ).fetchone()
        for arm, name in EXERCISE.items()
    }
    load = last[first]
    out.append(
        f"- Test load: {load[0] * 2.20462:.1f} lb each arm."
        if load and load[0]
        else "- No test load yet: weight_lbs null, pick by feel, same for both arms."
    )
    shown = [f"{arm} {s[0] * 2.20462:.1f} lb x {s[1]}" for arm, s in last.items() if s and s[0]]
    if shown:
        out.append(f"- Last test sets: {', '.join(shown)}. Set the shared target from these.")
    out.append(rule)
    return out
