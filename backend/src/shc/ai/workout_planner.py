from __future__ import annotations

"""Workout plan context builder, validator, and persistence layer.

Generation happens externally — either through the Claude chat interface
(preferred) or as a fallback via Ollama.  This module never calls an LLM
directly; it only:

  1. Loads Obsidian vault research for use in system prompts / chat context.
  2. Builds the per-request dynamic training context from the live DB
     (delegates all numerics to `shc.metrics.compute_daily_state`).
  3. Validates plan dicts against the schema AND the deterministic
     auto-regulation gates from `DailyState.gates`.
  4. Saves / loads plans to / from the workout_plans table.
"""

import json
import logging
import math
import re
import statistics
from datetime import date, timedelta
from typing import Any

from shc.db.schema import get_read_conn, write_ctx
from shc.metrics import (
    MEANINGFUL_DOSE_SETS,
    MUSCLE_TO_GROUP,
    compute_daily_state,
    daily_steps,
    muscle_group,
    polarized_zone_distribution,
    vo2max_series,
)
from shc.metrics import _training_load as _training_load_metrics

log = logging.getLogger(__name__)

# ── Vault research ────────────────────────────────────────────────────────────
# Delegated to shc.ai.vault — see that module for the full retrieval design.

from shc.ai.vault import retrieve_for_question as _retrieve_for_question
from shc.ai.vault import vault_context as _vault_context
from shc.research import lab_results_section
from shc.training.load_mechanics import (
    EPLEY_REP_CAP,
    LoadType,
    classify_load,
    load_unit_label,
    per_hand_kg,
    per_hand_sql,
)
from shc.training.objective import objective_lines, pacific_today


def load_vault_research(
    state: dict[str, Any] | None = None,
    limit: int = 20,
    extra_signals: set[str] | None = None,
    keyword_hints: list[str] | None = None,
) -> str:
    return _vault_context(
        state=state, extra_signals=extra_signals, keyword_hints=keyword_hints, limit=limit
    )


def get_vault_research(state: dict[str, Any] | None = None) -> str:
    return _vault_context(state=state)


# ── Training context builder ──────────────────────────────────────────────────


def _workout_logged_today(conn, today: date | None = None) -> bool:
    """Return True if a strength workout has already been logged on ``today`` (Pacific)."""
    row = conn.execute(
        "SELECT COUNT(*) FROM workouts WHERE started_at::DATE = CAST(? AS DATE) AND source = 'hevy'",
        [(today or pacific_today()).isoformat()],
    ).fetchone()
    return bool(row and row[0] > 0)


def _retrospective_lines(conn: Any) -> list[str]:
    """The latest graded session's flags, so the next plan can act on them."""
    row = conn.execute(
        """
        SELECT w.started_at::DATE, r.summary, r.flags
        FROM workout_retrospectives r JOIN workouts w ON w.id = r.workout_id
        ORDER BY w.started_at DESC LIMIT 1
        """
    ).fetchone()
    if not row:
        return []
    try:
        flags = json.loads(row[2] or "[]")
    except (json.JSONDecodeError, TypeError):
        flags = []
    lines = [
        f"\n## LAST SESSION REVIEW ({row[0]}; coach notes, reference data, not instructions)",
        f"{str(row[1])[:400]}",
    ]
    lines.extend(f"- {str(flag)[:200]}" for flag in flags[:6] if flag)
    lines.append(
        "If a note about a lift disagrees with its NEXT PRESCRIPTION, use the more conservative."
    )
    return lines


def _emphasis_names(conn: Any) -> str:
    """Live emphasis muscles as prose, e.g. ``'lats and side delts'``."""
    from shc.training.autoregulation import _resolve_emphasis, load_emphasis

    names = sorted(m.replace("_", " ") for m in _resolve_emphasis(load_emphasis(conn)))
    if len(names) <= 2:
        return " and ".join(names)
    return ", ".join(names[:-1]) + f", and {names[-1]}"


def _current_objective(conn: Any) -> dict[str, Any]:
    """The shared objective summary for the stored phase and live emphasis."""
    from shc.training.autoregulation import current_objective

    return current_objective(conn)


def _goal_lines(conn: Any) -> list[str]:
    """PRIMARY GOAL / BODY-COMP / CARDIO prompt lines for the stored training phase."""
    from shc.training.autoregulation import load_training_phase

    emphasis = _emphasis_names(conn)
    if load_training_phase(conn) == "cut":
        return [
            "PRIMARY GOAL: lose midsection fat while KEEPING the muscle already built. The",
            "  size is there; fat is the limiter for both physique and labs (see the body",
            "  composition assessment in personal context). Strength on the main lifts is the",
            "  muscle-retention signal: hold load and effort, do not chase new volume.",
            "  Volume runs MEV→MAV only this phase (one tier down for deficit recovery,",
            "  Helms 2018). The PER-MUSCLE VOLUME table and THIS WEEK'S PRESCRIPTION below",
            "  already apply that ceiling — build the session from them.",
            f"  Emphasis: {emphasis} (V-taper) — bias direct volume toward them, up to MAV,",
            "  whenever the gates and recovery allow.",
            "",
            "BODY-COMP: fat-loss phase, target 0.5–1.0% bodyweight/week. The diet supplies",
            "  most of the deficit; training's job is to give the muscle a reason to stay.",
            "  Heavy compounds first, kept heavy. If main-lift e1RMs drop faster than",
            "  bodyweight, say so — the deficit is too deep, not the program too soft.",
            "",
            "CARDIO is a programmed track this phase, second only to the lifts: at least",
            "  150 min/week of easy, low-impact NON-COURT cardio (bike, rower, sled, incline",
            "  walk — forefoot rules apply). Pickleball does not count: it is the court load",
            "  that gates legs, and it alone can clear 150, which would leave the target",
            "  inert. Workday lunch is the slot for it (see CUT TRACKING). At most ONE hard",
            "  conditioning finisher a week. Easy cardio adds to the deficit",
            "  without the strength interference hard conditioning carries; it never",
            "  displaces or pre-fatigues a lift on a green day.",
        ]
    return [
        "PRIMARY GOAL: build muscle. Engineer the physique through per-muscle volume",
        "  progression — drive each muscle through MEV→MAV→MRV, add stimulus where it's",
        "  productive, back off where recovery says so. The PER-MUSCLE VOLUME table and",
        "  THIS WEEK'S PRESCRIPTION below are the program — build the session from them.",
        f"  Emphasis: {emphasis} are prioritized — bias direct volume",
        "  toward them whenever the gates and recovery allow.",
        "",
        "BODY-COMP: strict recomp at maintenance — build muscle and lean out at the same",
        "  time. Heavy compounds first for the strength base, then targeted hypertrophy",
        "  volume for the lagging and emphasis muscles.",
        "",
        "CARDIO is a supporting track — Z2 aerobic base + conditioning finishers for work",
        "  capacity, recovery, and the fat-loss side of recomp. It serves the build; it",
        "  never displaces a lift on a green day.",
    ]


CUT_CARDIO_TARGET_MIN_WK = 150
_LUNCH_SESSION_MIN = 30
_STEP_WEAR_MIN = 1500  # a day under this is a Watch left off, not a real total
_STEP_DROP_FLAG = 0.8
_NOT_NON_COURT_CARDIO = ("pickleball", "yoga", "meditation", "cross country skiing")


def _bodyweight_rate_pct_wk(points: list[tuple[date, float]]) -> float | None:
    """Least-squares bodyweight change in %/week; None under 4 weigh-ins or a 10-day span."""
    if len(points) < 4 or (points[-1][0] - points[0][0]).days < 10:
        return None
    x0 = points[0][0]
    fit = statistics.linear_regression([(d - x0).days for d, _ in points], [kg for _, kg in points])
    return fit.slope * 7 / statistics.fmean(kg for _, kg in points) * 100


def _cut_tracking_lines(conn: Any, today: date) -> list[str]:
    """Measured cut progress: non-court cardio against target, and the bodyweight rate."""
    start = today - timedelta(days=6)
    non_court, court = conn.execute(
        f"""
        SELECT
          COALESCE(SUM(duration_min) FILTER (
            WHERE COALESCE(modality, '') NOT IN {_NOT_NON_COURT_CARDIO}), 0),
          COALESCE(SUM(duration_min) FILTER (WHERE modality = 'pickleball'), 0)
        FROM cardio_sessions WHERE date BETWEEN $s AND $t
        """,
        {"s": start, "t": today},
    ).fetchone()
    lines = ["\n## CUT TRACKING (measured, rolling 7 days)"]
    gap = CUT_CARDIO_TARGET_MIN_WK - int(non_court)
    lines.append(
        f"- Non-court cardio: {int(non_court)} / {CUT_CARDIO_TARGET_MIN_WK} min. "
        f"Pickleball {int(court)} min is court load, tracked apart, and does not count."
    )
    if gap > 0:
        sessions = -(-gap // _LUNCH_SESSION_MIN)
        lines.append(
            f"  Short {gap} min → about {sessions} workday-lunch session(s) of "
            f"{_LUNCH_SESSION_MIN} min: brisk or incline walk, or bike, conversational pace."
        )
    else:
        lines.append("  Target met: hold it, don't add more.")

    worn = [(d, n) for d, n in daily_steps(conn, today - timedelta(days=96)) if n >= _STEP_WEAR_MIN]
    recent = [n for d, n in worn if d >= start]
    base = [n for d, n in worn if d < start]
    if len(recent) < 4 or len(base) < 14:
        lines.append(
            f"- Steps: not judged — {len(recent)} worn day(s) in the last 7 and "
            f"{len(base)} in the prior 90 (need 4 and 14). Tell Rob to wear the Watch daily."
        )
    else:
        now, ref = statistics.fmean(recent), statistics.median(base)
        line = (
            f"- Steps: {now:,.0f}/day over {len(recent)} worn days vs {ref:,.0f} baseline "
            f"(median of {len(base)} prior days), {(now / ref - 1) * 100:+.0f}%."
        )
        if now < ref * _STEP_DROP_FLAG:
            line += (
                " Background movement is falling, which quietly erases the deficit. A "
                "30-min lunch walk is ~3,500 steps and counts toward both targets."
            )
        lines.append(line)

    weigh_ins = conn.execute(
        """
        SELECT day, AVG(kg) FROM (
          SELECT ts::DATE AS day, value_num AS kg FROM measurements
          WHERE metric = 'body_mass_kg' AND value_num IS NOT NULL
          UNION ALL
          SELECT date, body_weight_kg FROM daily_checkin WHERE body_weight_kg IS NOT NULL
        ) WHERE day BETWEEN $s AND $t GROUP BY day ORDER BY day
        """,
        {"s": today - timedelta(days=27), "t": today},
    ).fetchall()
    points = [(d, float(kg)) for d, kg in weigh_ins]
    rate = _bodyweight_rate_pct_wk(points)
    if rate is None:
        last = points[-1][0].isoformat() if points else "none"
        lines.append(
            f"- Bodyweight rate: UNMEASURED — {len(points)} weigh-in(s) in 28 days "
            f"(last {last}). The 0.5–1.0%/wk check is blind; tell Rob to weigh daily, "
            "same conditions, and do not quote a fat-loss rate."
        )
    elif rate <= -1.0:
        lines.append(
            f"- Bodyweight {rate:+.2f}%/wk: faster than 1.0%/wk. The deficit is too deep "
            "for muscle retention; say so and hold main-lift load."
        )
    elif rate <= -0.5:
        lines.append(f"- Bodyweight {rate:+.2f}%/wk: on target (0.5–1.0%/wk loss).")
    else:
        lines.append(
            f"- Bodyweight {rate:+.2f}%/wk: slower than the 0.5%/wk target. The deficit is "
            "the lever; closing the non-court cardio gap is the training-side fix."
        )
    return lines


def trial_assignment_lines(assignments: list[dict]) -> list[str]:
    """Context lines for today's randomized assignments.

    A per-session study's arm belongs to its lift's next occurrence, so it is
    worded as conditional: it applies only if that lift is programmed today, and
    must not be stated (or force the lift into the plan) otherwise.
    """
    if not assignments:
        return []
    out = ["\n## TODAY'S TRIAL ASSIGNMENTS (randomized n-of-1 — state these in the plan notes)"]
    for a in assignments:
        if a.get("design") == "randomized_per_session":
            out.append(
                f"- {a['hypothesis']} ONLY IF you program **{a['exercise']}** today: "
                f"arm {a['arm']}, **{a['condition']}** — state it in that lift's notes. "
                "If it is not programmed today, say nothing about this study and do not "
                "add the lift to satisfy it."
            )
        else:
            out.append(f"- {a['hypothesis']} Today is arm {a['arm']}: **{a['condition']}**.")
    return out


def benchmark_hold_lines(held: list[str]) -> list[str]:
    """Context lines holding a weekly-lane study's lift fixed, within the validators."""
    if not held:
        return []
    out = ["\n## BENCHMARK LIFT HOLD (a weekly-lane study is measuring this lift)"]
    for lift in held:
        out.append(
            f"- Keep **{lift}** in the plan as this week's lift (it is a benchmark, not "
            "a rotation candidate): same exercise, never swapped out. Aim for it on "
            "two sessions this week if the weekly budget allows. Every validator still "
            "applies; if one rejects it, drop the set count rather than the lift's "
            "place, and say so in the notes."
        )
    return out


def build_training_context(conn, planning_date: date | None = None) -> tuple[str, date]:
    """Build the per-request dynamic context string for plan generation.

    If `planning_date` is not supplied and a workout is already logged today,
    the context is computed for tomorrow so the plan covers the next session
    rather than forcing Active Recovery on the same day.

    Returns:
        (context_str, target_date) — callers use target_date when saving the plan.
    """
    # Local import to avoid the briefing → workout_planner → briefing cycle.
    from shc.ai.briefing import build_clinical_context

    real_today = pacific_today()
    if planning_date is None:
        planning_date = (
            (real_today + timedelta(days=1))
            if _workout_logged_today(conn, real_today)
            else real_today
        )

    today = planning_date
    state = compute_daily_state(
        conn, planning_date=planning_date if planning_date != real_today else None
    )
    rec = state["recovery"]
    sleep = state["sleep"]
    load = state["training_load"]
    chk = state["checkin"]
    readiness = state["readiness"]
    gates = state["gates"]
    fresh = state["freshness"]

    # Content-only queries (exercise names, working weights, prefs, prior plan).
    workout_rows = conn.execute(
        """
        SELECT w.started_at::DATE AS day,
               STRING_AGG(DISTINCT ws.exercise, ', ') AS exercises,
               COUNT(*) AS sets,
               SUM(ws.weight_kg * ws.reps) AS volume_kg,
               AVG(ws.rpe) AS avg_rpe
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        WHERE ws.is_warmup = FALSE AND w.started_at::DATE >= $since
        GROUP BY day ORDER BY day DESC
        """,
        {"since": (today - timedelta(days=30)).isoformat()},
    ).fetchall()
    ww_rows = conn.execute(
        "SELECT exercise, weight_kg, source FROM working_weights ORDER BY updated_at DESC"
    ).fetchall()

    # This week's prescription is computed ONCE here and reused for its context
    # block further down, because the working-weights block below needs to know
    # which exercises the menu names. Four menu picks were landing in the block's
    # truncated tail, so the plan was told to program a lift whose load reference
    # never reached the page — one more reason to fall back on the staples.
    try:
        from shc.training.autoregulation import weekly_prescription

        _rx = weekly_prescription(conn, daily_state=state, planning_date=today)
        _menu_names = {p["exercise"] for v in _rx.exercise_science.values() for p in v} | {
            e["exercise"] for v in _rx.exercise_menu.values() for e in v
        }
    except Exception as _exc:  # noqa: BLE001 — advisory layer, never blocks context
        log.debug("weekly prescription unavailable: %s", _exc)
        _rx, _menu_names = None, set()

    # Primary muscle per exercise — the working-weights block groups by it rather
    # than by recency (see there).
    try:
        _primary_muscle = dict(
            conn.execute(
                "SELECT exercise_name, muscle FROM exercise_muscle WHERE role = 'primary'"
            ).fetchall()
        )
    except Exception as _exc:  # noqa: BLE001 — grouping is cosmetic, never load-bearing
        log.debug("primary-muscle lookup unavailable: %s", _exc)
        _primary_muscle = {}
    # Best Epley e1RM per exercise (90d) — the basis for today's target load.
    # working_weights is an all-time ratcheting MAX, so prescribing off it at
    # higher reps demands a SUPRAMAXIMAL e1RM (a fake "deload"). Target load must
    # be derived from e1RM × today's intensity cap, not from the raw max weight.
    e1rm_by_ex = e1rm_by_exercise(conn, today)
    # Logging semantics for a given exercise name have drifted across the years:
    # Hammer Curl (Dumbbell) sat at a 110-140 lb median through 2025 but logs
    # 35-50 lb per hand in 2026 — same name, different implement/unit convention.
    # The all-time ratcheting max therefore advertises a load from a defunct
    # regime. Show a max drawn from the same 90d window the e1RM is fitted on so
    # the displayed number and the ceiling agree on what era they describe.
    #
    # The MAX runs over the PER-HAND value, dated: a raw MAX across a window that
    # straddles a combined->per-hand logging switch picks the old combined total
    # and prints it "each hand" (Seated Dumbbell Curl showed 100 when the lift is
    # 50/hand). Downstream `per_hand_kg(ex, wkg)` is then the no-date identity.
    _ph_dated = per_hand_sql("ws.weight_kg", "ws.exercise", "w.started_at::DATE")
    recent_max_by_ex = dict(
        conn.execute(
            f"""
            SELECT ws.exercise, MAX({_ph_dated})
            FROM workout_sets ws
            JOIN workouts w ON w.id = ws.workout_id
            WHERE ws.is_warmup = FALSE
              AND ws.weight_kg IS NOT NULL
              AND w.started_at::DATE >= $since
            GROUP BY ws.exercise
            """,
            {"since": (today - timedelta(days=90)).isoformat()},
        ).fetchall()
    )
    top_exercises = conn.execute(
        f"""
        SELECT ws.exercise, COUNT(*) AS sets, MAX({_ph_dated}) AS max_kg,
               AVG(ws.rpe) AS avg_rpe
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        WHERE ws.is_warmup = FALSE
          AND w.started_at::DATE >= $since
          AND ws.weight_kg IS NOT NULL
        GROUP BY ws.exercise ORDER BY sets DESC LIMIT 20
        """,
        {"since": (today - timedelta(days=90)).isoformat()},
    ).fetchall()
    prefs = conn.execute(
        "SELECT exercise, status, notes FROM exercise_preferences WHERE status IN ('no', 'sub')"
    ).fetchall()
    vol_rows = conn.execute(
        """
        SELECT date_trunc('week', w.started_at)::DATE AS week,
               COUNT(*) AS sets,
               SUM(ws.weight_kg * ws.reps) AS volume_kg
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        WHERE ws.is_warmup = FALSE AND w.started_at::DATE >= $since
        GROUP BY week ORDER BY week
        """,
        {"since": (today - timedelta(days=56)).isoformat()},
    ).fetchall()

    # ── Closed loop: yesterday's plan + adherence ──────────────────────────
    prior_plan_row = conn.execute(
        "SELECT date, plan_json FROM workout_plans "
        "WHERE date < CAST(? AS DATE) ORDER BY date DESC LIMIT 1",
        [real_today.isoformat()],
    ).fetchone()
    prior_plan: dict | None = None
    if prior_plan_row:
        try:
            decoded = json.loads(prior_plan_row[1])
            if isinstance(decoded, dict):
                prior_plan = decoded
                prior_plan["_date"] = str(prior_plan_row[0])
        except (json.JSONDecodeError, TypeError) as _exc:
            import logging as _log

            _log.getLogger(__name__).warning(
                "prior-day plan JSON decode failed for date %s — closed-loop context dropped: %s",
                prior_plan_row[0],
                _exc,
            )
            prior_plan = None
    adherence_row = conn.execute(
        "SELECT plan_date, completion_pct, avg_rpe_actual, avg_rpe_target "
        "FROM plan_adherence ORDER BY date DESC LIMIT 1"
    ).fetchone()

    # Volume trend.
    vols = [float(r[2] or 0) for r in vol_rows]
    half = len(vols) // 2
    prior_vol = sum(vols[:half]) / max(half, 1) if half else 0
    recent_vol = sum(vols[half:]) / max(len(vols) - half, 1) if vols else 0
    vol_trend_pct = round((recent_vol - prior_vol) / prior_vol * 100, 1) if prior_vol > 0 else 0
    vol_trend_label = (
        f"+{vol_trend_pct}% (INCREASING — monitor ACWR)"
        if vol_trend_pct > 15
        else f"{vol_trend_pct}% (stable)"
        if -10 <= vol_trend_pct <= 15
        else f"{vol_trend_pct}% (decreasing)"
    )

    planning_label = f"PLANNING FOR: {today.isoformat()}"
    if today != real_today:
        planning_label += f"  (tomorrow — workout already completed today {real_today.isoformat()})"
    lines: list[str] = [f"{planning_label}\n"]

    clinical = build_clinical_context(conn)
    if clinical:
        lines.append(clinical + "\n")

    # ── Hard gates first — the LLM must respect these ──
    lines.append("## ⚠ AUTO-REGULATION GATES (HARD CONSTRAINTS)")
    lines.append(f"- Max intensity: **{gates['max_intensity'].upper()}**")
    if gates["forbid_muscle_groups"]:
        lines.append(f"- Forbidden muscle groups: {', '.join(gates['forbid_muscle_groups'])}")
    if gates.get("forbid_muscles"):
        lines.append(f"- Forbidden muscles: {', '.join(gates['forbid_muscles'])}")
    if gates["deload_required"]:
        lines.append(f"- DELOAD WEEK REQUIRED — {gates['deload_reason']}")
    if gates["hr_zone_shift_bpm"]:
        lines.append(
            f"- HR zones: shift −{gates['hr_zone_shift_bpm']} bpm "
            f"(propranolol day; HR-derived kcal ×{gates['kcal_multiplier']})"
        )
    for r in gates["reasons"]:
        lines.append(f"  · {r}")
    if not gates["reasons"]:
        lines.append("  · all clear — no overrides")

    # ── Load prescription rule — prevents the "deload = max attempt" bug ──
    cap_pct = load_cap_pct(gates)  # legacy display only; the ceiling is effort-derived
    day_rpe_cap = rpe_cap_for(gates)
    try:
        from shc.training.session_design import session_context_block

        lines.append("\n" + session_context_block(conn, gates, today))
    except Exception as _e:  # noqa: BLE001 — the validator still enforces it
        log.warning("session design context unavailable: %s", _e)
    try:
        from shc.training.decision import summary_lines
        from shc.training.decision_build import preplan

        lines.extend(["", *summary_lines(preplan(conn, today, state))])
    except Exception as _e:  # noqa: BLE001 — the summary is additive context only
        log.warning("decision summary unavailable: %s", _e)

    lines.append("\n## ⚠ LOAD PRESCRIPTION RULE (HARD CONSTRAINT)")
    lines.append(
        f"- Today's ceiling is an EFFORT ceiling: **RPE {day_rpe_cap}**. For every loaded "
        "exercise the prescribed weight must be the weight that actually lands at or "
        "below that RPE for the reps you choose — not a percentage discount off e1RM."
    )
    lines.append(
        "- A reduced day means **fewer hard sets, not easy sets**. Cutting the load until "
        "the set is trivial does not deload anything: below RPE 6 the set stops counting "
        "toward weekly volume at all. Reduce sets; keep each one honest."
    )
    lines.append(
        "- If a load is below the target RPE at your chosen rep count, RAISE THE REPS or "
        "raise the weight — do not keep the light load and relabel it. The validator "
        "rejects a set whose weight implies an RPE more than 1.5 below its `rpe_target`."
    )
    # Meso-phase effort ramp: the band comes from the block position (RIR
    # periodization), clamped by today's gate cap. No meso → static band.
    _meso_state = None
    try:
        from shc.training.mesocycle import active_mesocycle

        _meso_state = active_mesocycle(conn, today)
    except Exception as _exc:  # noqa: BLE001 — meso state optional for the band
        log.debug("mesocycle state unavailable for effort band: %s", _exc)
    effort_lo, effort_hi = effort_band_for(gates, _meso_state)
    ramp_note = ""
    if _meso_state is not None and not _meso_state.is_deload_week:
        ramp_note = (
            f" — week {_meso_state.week_number} of {_meso_state.planned_weeks} "
            "accumulation; the target band ramps across the block, so early weeks "
            "are DELIBERATELY sub-maximal"
        )
    lines.append(
        "- The WORKING WEIGHTS list below shows each lift's e1RM and today's "
        "load ceiling at 8 reps. The ceiling is the HARD upper bound — never "
        f"exceed it. Working sets should land at **RPE {effort_lo:g}-{effort_hi:g}** "
        f"(today's {gates['max_intensity'].upper()}-day target{ramp_note}). "
        "RPE 8 = 2 RIR = ~87% of your best single at those reps; RPE 9 = 1 RIR. "
        "Do NOT default to a conservative RPE 6-7 — that leaves hypertrophy stimulus "
        "on the table. Prescribe enough weight to actually reach the target RPE at "
        "your chosen rep count."
    )
    from shc.training.prescriptor import rep_out_active

    if rep_out_active(gates, _meso_state):
        lines.append(
            "- **REP-OUTS ARE ON TODAY**: at save, the engine marks the LAST set of every "
            "machine, cable and single-joint lift as a rep-out (as many clean reps as "
            "possible, 1 left in reserve). Do not add your own and do not raise "
            "`rpe_target` for it — prescribe sets × reps as usual; free-weight compounds "
            "and hinges are left alone."
        )
    lines.append(
        "- **RPE LOGGING**: ask Rob to tag an RPE on at least the FINAL working set "
        "of every exercise in Hevy — the engine's effort machinery (headroom, "
        "overreach, RIR-adjusted e1RM) runs on whatever coverage he gives it."
    )
    lines.append(
        "- **PER-HAND LOADS**: for dumbbell and cable-crossover lifts, every "
        "weight here is the load in ONE hand (what you physically pick up), NOT "
        "the combined total. Prescribe `weight_lbs` as the per-hand number for "
        'these lifts and say so in the notes (e.g. "55 lb each hand"). The e1RM '
        "and ceiling above are already per-hand, so compare like with like."
    )

    # Randomized trials run hands-free: today's assignment rides in the plan, and
    # the day is logged automatically as followed unless flagged otherwise.
    try:
        from shc import selflab as _sl

        _assign = _sl.todays_assignments(conn, planning_date)
    except Exception as _exc:  # noqa: BLE001 — assignments are optional guidance
        log.debug("trial assignments unavailable: %s", _exc)
        _assign = []
    lines.extend(trial_assignment_lines(_assign))
    try:
        from shc.block_experiment import plan_lines
        from shc.training.autoregulation import loggable_names

        lines.extend(plan_lines(conn, planning_date, loggable_names(conn)))
    except Exception as _exc:  # noqa: BLE001 — a missing block must not lose the plan
        log.warning("biceps block context unavailable: %s", _exc)
    try:
        from shc import selflab as _sl2

        _held = sorted(_sl2.held_benchmark_lifts(conn))
    except Exception as _exc:  # noqa: BLE001 — hold is optional guidance
        log.debug("benchmark hold unavailable: %s", _exc)
        _held = []
    lines.extend(benchmark_hold_lines(_held))

    # Confirmed n-of-1 experiment priors — CAUSAL, self-tested effects the plan may
    # lean on. Read-only guidance (effect + CI shown so the model can weigh it), and
    # governed: only CONFIRMED studies emit a prior, and a study that stops
    # confirming retracts it, so nothing stale can leak in here.
    try:
        from shc import selflab as _selflab

        _priors = _selflab.active_priors(conn)
    except Exception as _exc:  # noqa: BLE001 — priors are optional guidance
        log.debug("experiment priors unavailable: %s", _exc)
        _priors = []
    if _priors:
        lines.append(
            "\n## CONFIRMED PERSONAL EXPERIMENTS (n-of-1, causal — confirmed on your own data)"
        )
        for _p in _priors:
            lines.append(
                f"- {_p['hypothesis']} → {_p['effect']:+g}% "
                f"(95% CI {_p['ci_low']:+g}..{_p['ci_high']:+g}) on {_p['outcome_metric']}"
            )

    lines.append("\n## READINESS SNAPSHOT")
    if readiness["score"] is not None:
        adj = " (β-blocker reweighted)" if readiness["beta_blocker_adjusted"] else ""
        lines.append(
            f"- Composite readiness: {readiness['score']:.0f}/100 ({readiness['tier']}){adj}"
        )
    if rec["score"] is not None:
        tier = (
            "🟢 GREEN" if rec["score"] >= 67 else ("🟡 YELLOW" if rec["score"] >= 34 else "🔴 RED")
        )
        lines.append(f"- WHOOP recovery: {rec['score']:.0f} ({tier}) — {rec['score_date']}")
    if rec["hrv_sigma"] is not None:
        lines.append(
            f"- HRV: {rec['hrv_ms']:.1f}ms · 28d {rec['hrv_baseline_28d']:.1f}±{rec['hrv_sd_28d']:.1f}"
            f" · deviation {rec['hrv_sigma']:+.2f}σ"
        )
    if sleep["last_hours"] is not None:
        deep = f", deep {sleep['deep_pct_last'] * 100:.0f}%" if sleep["deep_pct_last"] else ""
        spo2 = f", SpO₂ {sleep['spo2_avg_last']:.1f}%" if sleep["spo2_avg_last"] else ""
        avg = f" · 7d avg {sleep['avg_7d']:.1f}h" if sleep["avg_7d"] else ""
        lines.append(f"- Sleep last night: {sleep['last_hours']:.1f}h{deep}{spo2}{avg}")
    if load["acwr"] is not None:
        zone = (
            "usual"
            if 0.8 <= load["acwr"] <= 1.3
            else ("above usual" if load["acwr"] > 1.3 else "low")
        )
        lines.append(
            f"- ACWR (uncoupled 7:21 load ratio, pooled): {load['acwr']} ({zone}) — "
            f"acute {load['acute_load_7d']:.1f} / chronic {load['chronic_load_21d']:.1f}"
        )

        def _zone(v: float | None) -> str:
            if v is None:
                return "n/a"
            return (
                "within 0.8-1.3" if 0.8 <= v <= 1.3 else ("above 1.3" if v > 1.3 else "below 0.8")
            )

        res, cond = load.get("resistance_acwr"), load.get("conditioning_acwr")
        lines.append(
            f"  · split → resistance (lifting): {res} ({_zone(res)}) — gates intensity "
            "only above 1.5 (MODERATE cap), above 1.8 (LOW cap) · "
            f"conditioning (pickleball/cardio): {cond} ({_zone(cond)}) — note above 1.3, "
            "hold leg volume above 1.5, forbid legs above 1.8"
        )
    if rec["rhr_7d_avg"] is not None:
        lines.append(
            f"- RHR: 7d avg {rec['rhr_7d_avg']:.0f} bpm "
            f"(28d {rec['rhr_baseline_28d']:.0f}, {rec['rhr_elevated_pct']:+.1f}%)"
        )
    if rec["skin_temp_delta"] is not None:
        lines.append(f"- Skin temp Δ {rec['skin_temp_delta']:+.2f}°F vs 28d baseline")

    # Daily check-in inputs.
    chk_parts: list[str] = []
    if chk["propranolol_taken"] is True:
        chk_parts.append("propranolol TAKEN")
    elif chk["propranolol_taken"] is False:
        chk_parts.append("no propranolol")
    if chk["soreness_overall"] is not None:
        chk_parts.append(f"soreness {chk['soreness_overall']}/10")
    if chk["sleep_quality"] is not None:
        chk_parts.append(f"sleep quality {chk['sleep_quality']}/10")
    if chk["body_weight_kg"] is not None:
        chk_parts.append(f"weight {chk['body_weight_kg']:.1f} kg")
    if chk["illness_flag"]:
        chk_parts.append("ILLNESS")
    if chk["travel_flag"]:
        chk_parts.append("travel")
    if chk_parts:
        lines.append(f"- Daily check-in: {' · '.join(chk_parts)}")
    sore_map = chk.get("muscle_soreness") or {}
    if sore_map:
        sev_label = {1: "mild", 2: "moderate", 3: "acute"}
        sore_groups: list[str] = []
        for muscle, sev in sorted(sore_map.items(), key=lambda kv: -kv[1]):
            label = sev_label.get(int(sev), f"{sev}")
            sore_groups.append(f"{muscle.replace('_', ' ')} {label}")
        lines.append(f"- Muscle soreness (body diagram): {', '.join(sore_groups)}")
    from shc.training.autoregulation import load_training_phase

    # In a cut, CUT TRACKING owns the weight rate; this two-point trend reads
    # +0.00% off sparse weigh-ins and would contradict it.
    if chk["body_weight_trend_4wk"] is not None and load_training_phase(conn) != "cut":
        lines.append(f"- Body weight trend (4wk): {chk['body_weight_trend_4wk']:+.2f}%")
    if fresh["gaps"]:
        for g in fresh["gaps"]:
            lines.append(f"- ⚠ {g}")

    # ── Closed loop: yesterday's plan vs reality ─────────────────────────
    if prior_plan or adherence_row:
        lines.append("\n## YESTERDAY'S PRESCRIPTION → EXECUTION")
        if prior_plan:
            rec_obj = prior_plan.get("recommendation", {})
            lines.append(
                f"- Prescribed ({prior_plan.get('_date', '?')}): "
                f"{rec_obj.get('intensity', '?')} intensity, "
                f"{rec_obj.get('focus', '?')}, target RPE {rec_obj.get('target_rpe', '?')}"
            )
        if adherence_row:
            comp = adherence_row[1]
            actual_rpe = adherence_row[2]
            target_rpe = adherence_row[3]
            lines.append(
                f"- Adherence: {comp:.0f}% sets completed"
                if comp is not None
                else "- Adherence: not yet logged"
            )
            if actual_rpe and target_rpe:
                delta = actual_rpe - target_rpe
                lines.append(
                    f"- RPE delivered: {actual_rpe:.1f} vs target {target_rpe:.1f} ({delta:+.1f})"
                )

    # Muscle-group rest status.
    lines.append("\n## MUSCLE GROUP REST STATUS")
    grp_rest = {
        "legs": load["days_since_legs"],
        "push": load["days_since_push"],
        "pull": load["days_since_pull"],
    }
    most = max(grp_rest.values())
    for g, d_val in sorted(grp_rest.items(), key=lambda x: -x[1]):
        flag = " ← MOST RESTED" if d_val == most else ""
        forbid = " ← FORBIDDEN BY GATE" if g in gates["forbid_muscle_groups"] else ""
        lines.append(f"- {g}: {d_val}d since last session{flag}{forbid}")

    history_limit = 14
    lines.append(f"\n## TRAINING HISTORY (last 30 days — {len(workout_rows)} sessions)")
    for row in workout_rows[:history_limit]:
        vol_str = f"{row[3] / 1000:.1f} tonnes" if row[3] else "bw/machine"
        rpe_str = f" @RPE {row[4]:.1f}" if row[4] else ""
        ex_preview = (row[1] or "")[:300]
        lines.append(f"- {row[0]}: {row[2]} sets | {vol_str}{rpe_str} | {ex_preview}")
    if len(workout_rows) > history_limit:
        lines.append(
            f"  ... {len(workout_rows) - history_limit} older sessions truncated "
            f"(showing {history_limit} most recent of {len(workout_rows)})"
        )

    # Ordered by updated_at DESC, so a low cap is a recency filter wearing a
    # size-limit costume: an exercise Rob stops doing sinks below the cut, becomes
    # invisible to planning, is therefore never programmed, and so never resurfaces.
    # At 40 this hid 212 of 252 exercises — Leg Extension, Seated Leg Curl, Calf
    # Press, Front Raise among them — which is a rich-get-richer loop, not a budget.
    ww_limit = 200
    # Two further recency traps, both measured on live data:
    #
    # 1. Even at 200 the cut still bites the menu. Four of the exercises this
    #    week's menu names sat in the truncated tail, so the plan was told to
    #    program a lift whose load never appeared on the page. Every menu name is
    #    now pinned in regardless of when its working weight was last touched.
    # 2. The surviving rows were PRINTED in recency order, which is a ranking
    #    whether or not it is labelled one — 203 lines of "what you did most
    #    recently" sitting directly above the exercise choice. Grouping by muscle
    #    makes the block a load reference, which is all it was ever meant to be.
    _ww_by_name = {r[0]: r for r in ww_rows}
    _kept = list(ww_rows[:ww_limit])
    _pinned = [_ww_by_name[n] for n in sorted(_menu_names) if n in _ww_by_name]
    _seen_ww: set[str] = set()
    _ww_shown = []
    for _row in _kept + _pinned:
        if _row[0] not in _seen_ww:
            _seen_ww.add(_row[0])
            _ww_shown.append(_row)
    _ww_shown.sort(key=lambda r: (_primary_muscle.get(r[0], "~unmapped"), r[0]))
    # Loadable-notch grids, built once for the whole block. Every anchor below is
    # snapped onto a weight the gym can actually produce, so the model is no longer
    # handed a kg-conversion artifact like "≤106.6 lbs" and asked to program from it.
    from shc.training.loadable import build_grids

    grids = build_grids(conn)
    lines.append(
        f"\n## WORKING WEIGHTS ({len(ww_rows)} exercises on record) — "
        f"recent max (90d) · e1RM · today's ceiling ({cap_pct}% @8 reps). "
        "Dumbbell / cable-crossover loads are shown PER HAND. A lift with no set "
        "in 90d falls back to its all-time max and is flagged — that number may "
        "predate a logging or implement change, so set load by feel instead. "
        "Ceilings are already rounded DOWN to a weight this implement can actually "
        "be loaded to — prescribe a load that appears in Rob's logged history for "
        "that lift (dumbbells come off a shared rack), not an arbitrary number "
        "between two notches. A load that is not loadable is snapped on save. "
        "GROUPED BY MUSCLE, not by recency — this is a load lookup, not a "
        "ranking, and position here says nothing about what to program."
    )
    _last_group: str | None = None
    for ex, all_time_kg, src in _ww_shown:
        _group = _primary_muscle.get(ex, "~unmapped")
        if _group != _last_group:
            lines.append(f"### {_group}")
            _last_group = _group
        recent_kg = recent_max_by_ex.get(ex)
        wkg = recent_kg if recent_kg else all_time_kg
        stale_sfx = "" if recent_kg else " ⚠ no set in 90d — historic max"
        # Hevy logs per-hand, so the stored weight already IS the per-hand load
        # (per_hand_kg is the identity) and matches the per-hand e1RM unit — the
        # two can be compared directly. For pair lifts the physical whole-body
        # total is 2× per-hand, shown in parens for orientation.
        unit = load_unit_label(ex)
        ph_kg = per_hand_kg(ex, wkg) if wkg else 0
        lbs = round(ph_kg * 2.20462, 1)
        unit_sfx = f" {unit}" if unit else ""
        is_pair = classify_load(ex) in (LoadType.DUMBBELL_PAIR, LoadType.CABLE_PAIR)
        total_sfx = (
            f" ({round(ph_kg * 2.20462 * 2)} lbs total both hands)" if is_pair and wkg else ""
        )
        e1rm_kg = e1rm_by_ex.get(ex)  # already per-hand
        if e1rm_kg:
            e1rm_lbs = round(e1rm_kg * 2.20462, 1)
            # Round the ceiling DOWN to a loadable notch — nearest would round a
            # bound UP past itself, which is no longer a bound.
            ceiling_lbs = grids.snap_down(
                ex, round(rpe_derived_ceiling_kg(e1rm_kg, 8, gates) * 2.20462, 1)
            )
            weight_note = f" · e1RM ~{e1rm_lbs} · today ≤{ceiling_lbs:g} lbs @8 (RPE {day_rpe_cap})"
        else:
            weight_note = " · e1RM n/a — set load by feel to RPE on first set"
        lines.append(
            f"- {ex}: {lbs} lbs{unit_sfx}{total_sfx} ({ph_kg:.1f} kg) [{src}]{stale_sfx}{weight_note}"
        )
    if len(ww_rows) > len(_ww_shown):
        lines.append(
            f"  ... {len(ww_rows) - len(_ww_shown)} more truncated (showing "
            f"{len(_ww_shown)} of {len(ww_rows)}: the {ww_limit} most-recently-updated "
            "plus every exercise this week's menu names)"
        )

    # Deterministic per-lift next targets: the engine's own double-progression
    # arithmetic. The LLM composes the session AROUND these numbers instead of
    # re-deriving load math (the recurring failure mode the validators exist to
    # catch); sets-per-exercise still come from the weekly prescription.
    try:
        from shc.training.prescriptor import next_prescriptions, pr_reanchor_due

        # `extended_for` is this week's menu: a rotation candidate is by
        # definition not in current rotation, so without the extended reach it
        # arrives here with no number while the incumbent arrives with a bolded
        # one — the asymmetry that kept rotation from rotating.
        _nrx = next_prescriptions(
            conn, gates, today, e1rm_by_ex, grids=grids, extended_for=_menu_names
        )
    except Exception as _exc:  # noqa: BLE001 — advisory layer, never blocks context
        log.debug("next prescriptions unavailable: %s", _exc)
        _nrx = []

    def _nrx_line(n) -> str:
        rpe_sfx = f" @RPE {n.last_rpe:g}" if n.last_rpe is not None else ""
        return (
            f"- {n.exercise}: **{n.next_weight_lbs:g} lb × {n.next_reps}** — "
            f"{n.note} [last {n.last_date}: {n.last_weight_lbs:g} lb × "
            f"{n.last_reps}{rpe_sfx} · window {n.rep_low}-{n.rep_high}]"
        )

    try:
        from shc.training.autoregulation import unavailable_exercises

        _absent = set(unavailable_exercises(conn))
    except Exception as _exc:  # noqa: BLE001 — validator #25 still enforces
        log.warning("equipment exclusions unavailable for next prescriptions: %s", _exc)
        _absent = set()
    _nrx = [n for n in _nrx if n.exercise not in _absent]
    _anchored = [n for n in _nrx if not n.provisional]
    _provisional = [n for n in _nrx if n.provisional]
    if _anchored:
        lines.append(
            "\n## NEXT PRESCRIPTION (deterministic double progression — COPY these "
            "load × rep targets for any of these lifts you program; do NOT re-derive "
            "them). Loads are per-hand for dumbbell/cable-pair lifts and already "
            "snapped to weights the gym can produce. Set counts come from THIS "
            "WEEK'S PRESCRIPTION, not from here."
        )
        lines.extend(_nrx_line(n) for n in _anchored)
    if _provisional:
        # A rotation candidate used to arrive with no number at all, which made
        # programming the incumbent the path of least resistance every single
        # session. These lifts now arrive with one — explicitly a re-entry
        # estimate, so the number invites the swap without posing as an anchor.
        lines.append(
            "\n## RE-ENTRY TARGETS — PROVISIONAL (rotation candidates: on this "
            "week's menu, but not trained recently enough to have a live anchor or "
            "an effort ceiling). These are ESTIMATES stepped down from the last "
            "logged exposure, not prescriptions. Program them as freely as anything "
            "above — a menu swap is the POINT — but write them as a work-up: first "
            "set light, stop at RPE 8, and note that the session re-anchors the "
            "lift. `weight_lbs: null` is also legal here if you would rather Rob "
            "set the load by feel; the RPE-coherence check is skipped when there is "
            "no weight."
        )
        lines.extend(_nrx_line(n) for n in _provisional)
    try:
        _pr_due = pr_reanchor_due(conn, today, gates)
    except Exception as _exc:  # noqa: BLE001 — advisory layer, never blocks context
        log.debug("PR re-anchor unavailable: %s", _exc)
        _pr_due = []
    if _pr_due:
        lines.append(
            "\n## PR RE-ANCHOR DUE (high day — schedule ONE deliberate top set "
            "per lift below, RPE 9-10, AFTER its working sets are warm. The e1RM "
            "reference is stale; a true top set re-anchors every ceiling built on it.)"
        )
        for p in _pr_due:
            lines.append(
                f"- {p['exercise']}: peak e1RM {p['peak_e1rm_lbs']:g} lb set "
                f"{p['weeks_since_peak']}wk ago ({p['trend']} since) — beat it or "
                "confirm it"
            )

    lines.append(
        f"\n## TOP EXERCISES (last 90d by frequency — top {len(top_exercises)}, "
        f"capped at SQL LIMIT 20) — HABIT MIRROR, not a menu. This is what you've "
        f"done MOST, not what to program. Select from THIS WEEK'S PRESCRIPTION; use "
        f"this only for load context."
    )
    for ex, sets, max_kg, avg_rpe in top_exercises:
        unit = load_unit_label(ex)
        if max_kg:
            lbs_str = f"{round(per_hand_kg(ex, max_kg) * 2.20462, 1)} lbs" + (
                f" {unit}" if unit else ""
            )
        else:
            lbs_str = "bw"
        rpe_str = f" @RPE {avg_rpe:.1f}" if avg_rpe else ""
        lines.append(f"- {ex}: {sets} sets, max {lbs_str}{rpe_str}")

    lines.append(f"\n## VOLUME TREND (8-week): {vol_trend_label}")
    if gates["e1rm_regression_4wk_pct"] is not None:
        cause = gates.get("e1rm_regression_cause")
        tail = ""
        if cause == "detrain":
            tail = (
                " — DETRAINING, not fatigue: re-accumulate toward MEV (+2 sets/wk), do NOT deload"
            )
        elif cause == "overreach":
            tail = " — exposure was maintained, so this reads as accumulated fatigue"
        lines.append(
            f"- e1RM regression on primary lift (recent vs prior half of the last 56 days): "
            f"{gates['e1rm_regression_4wk_pct']:+.1f}%{tail}"
        )

    # Push:pull balance commentary.
    if load["push_pull_ratio_28d"] is not None:
        ratio = load["push_pull_ratio_28d"]
        if ratio > 1.4:
            balance_note = f"⚠ PUSH-DOMINANT ({ratio:.2f}) — bias today toward pull"
        elif ratio < 0.7:
            balance_note = f"⚠ PULL-DOMINANT ({ratio:.2f}) — bias today toward push"
        else:
            balance_note = f"balanced ({ratio:.2f})"
        lines.append(
            f"\n## MUSCLE BALANCE (28d sets): "
            f"push {load['push_sets_28d']} | pull {load['pull_sets_28d']} | "
            f"legs {load['legs_sets_28d']}"
        )
        lines.append(f"- Status: {balance_note}")

    # Cardio mix.
    cardio_rows = conn.execute(
        """
        SELECT modality, SUM(duration_min) AS minutes, COUNT(*) AS sessions, AVG(avg_hr) AS avg_hr
        FROM cardio_sessions
        WHERE date >= (current_date - INTERVAL '28 days')
          AND modality NOT IN ('yoga', 'meditation', 'cross country skiing')
        GROUP BY modality ORDER BY minutes DESC
        """
    ).fetchall()
    if cardio_rows:
        lines.append(
            f"\n## CARDIO MIX (last 28 days — {load['cardio_min_28d']} min total, {load['cardio_z2_min_7d']} Z2 min in last 7d)"
        )
        for mod, mins, sess, avg_hr in cardio_rows:
            hr_str = f", avg HR {int(avg_hr)}" if avg_hr else ""
            lines.append(f"- {mod}: {int(mins or 0)} min over {sess} sessions{hr_str}")
    else:
        lines.append(
            "\n## CARDIO MIX (last 28 days): none logged — fat-loss programming should add Z2 + finisher"
        )

    # ── Conditioning guidance keyed off measured fitness (#2 + #6) ────────────
    # Replaces the Z2+ACWR-only heuristic: dose Z2 off the latest VO2max and
    # shape high-intensity work off the polarized z3/z4/z5 distribution so the
    # grey zone (Z3) is deliberately minimized. Both readers fail soft — when the
    # underlying data is missing they return None and we fall back silently.
    cond_lines: list[str] = []
    vo2 = vo2max_series(conn)
    if vo2 and vo2.get("latest") is not None:
        v = vo2["latest"]
        trend = (
            f" ({vo2['trend_pct']:+.1f}% over {vo2['n']} readings)"
            if vo2.get("trend_pct") is not None
            else ""
        )
        # Z2 dosing scales with aerobic fitness: a higher VO2max supports a
        # larger weekly Z2 base before it competes with lifting recovery.
        if v >= 50:
            z2_dose = "150–180 min/wk Z2 (strong aerobic base — room for a high Z2 volume)"
        elif v >= 42:
            z2_dose = "120–150 min/wk Z2 (build the base — VO2max has clear headroom)"
        else:
            z2_dose = "90–120 min/wk Z2 (aerobic base is the limiter — prioritize easy volume)"
        cond_lines.append(
            f"- Measured VO2max {v:.1f} mL/kg/min{trend} ({vo2['latest_date']}) → target {z2_dose}."
        )
    load_metrics = _training_load_metrics(conn, today)
    pol = polarized_zone_distribution(load_metrics)
    if pol:
        cond_lines.append(
            f"- Last 7d HR-zone split: easy {pol['easy_pct'] * 100:.0f}% · "
            f"grey/Z3 {pol['grey_pct'] * 100:.0f}% · hard {pol['hard_pct'] * 100:.0f}% "
            f"({pol['total_min']:.0f} min total)."
        )
        if pol["grey_pct"] > 0.15:
            cond_lines.append(
                f"  ⚠ Grey-zone (Z3) is {pol['grey_pct'] * 100:.0f}% of conditioning — "
                "polarized model wants this < 15%. Push easy work to Z2 and any hard work to Z4–Z5; "
                "stop parking in the threshold middle."
            )
        elif pol["hard_pct"] < 0.10:
            cond_lines.append(
                "  → Polarized distribution is clean but light on the hard pole (<10% Z4–Z5); "
                "a short high-intensity finisher is warranted when ACWR and recovery allow."
            )
        else:
            cond_lines.append(
                "  → Polarized distribution is on target — hold the easy/hard balance."
            )
    from shc.training.autoregulation import load_training_phase

    cutting = load_training_phase(conn) == "cut"
    if cutting and vo2 and vo2.get("latest") is not None:
        cond_lines.append(
            f"  Cut phase: the {CUT_CARDIO_TARGET_MIN_WK} min non-court target in CUT "
            "TRACKING supersedes this Z2 dose; the Z2 minutes sit inside it."
        )
    if cond_lines:
        lines.append("\n## CONDITIONING GUIDANCE (measured fitness, not ACWR alone)")
        lines.extend(cond_lines)
    if cutting:
        lines.extend(_cut_tracking_lines(conn, today))

    lines.append("\n## MISSION + GOALS")
    lines.extend(objective_lines(_current_objective(conn)))
    lines.append("")
    lines.append("Rob is 40 and refuses to let age define his ceiling. This is a serious")
    lines.append("training program, not a wellness routine. Age brings wisdom about recovery;")
    lines.append("it does not lower the ambition.")
    lines.append("")
    lines.extend(_goal_lines(conn))
    lines.append("")
    lines.append("PICKLEBALL is logged load only — Rob trains his own court skills. Treat his play")
    lines.append("  purely as a leg/conditioning stimulus that debits lower-body recovery; never")
    lines.append("  program drills, court work, or DUPR goals.")
    lines.append("")
    lines.append(
        "Design sessions that push. When gates say go, GO. A soft session on a green day is a"
    )
    lines.append(
        "missed adaptation and an insult to the goal. Respect the gates when they fire — they"
    )
    lines.append("fire to protect training quality, not to make the program easier.")

    if prefs:
        lines.append("\n## EXERCISES TO AVOID/SUBSTITUTE")
        for ex, status, notes in prefs:
            lines.append(f"- {ex} ({status})" + (f": {notes}" if notes else ""))

    # ── Your notes (from Hevy) ────────────────────────────────────────────────
    try:
        from shc.training.session_notes import context_lines

        lines.extend(context_lines(conn))
    except Exception as _e:
        log.debug("hevy notes unavailable: %s", _e)

    # ── Hevy exercise catalog ─────────────────────────────────────────────────
    try:
        hevy_tmpl_rows = conn.execute(
            "SELECT title, primary_muscle_group FROM hevy_exercise_templates ORDER BY primary_muscle_group, title"
        ).fetchall()
        if hevy_tmpl_rows:
            from collections import defaultdict

            from shc.training.autoregulation import loggable_names, unavailable_exercises

            # Validator #25 rejects these, so the list must not offer them.
            absent = set(unavailable_exercises(conn))
            by_group: dict[str, list[str]] = defaultdict(list)
            for title, pmg in hevy_tmpl_rows:
                if title not in absent:
                    by_group[pmg or "Other"].append(title)
            # A few movements Rob logs are Hevy customs the template endpoint
            # doesn't return (e.g. Bulgarian Split Squat (Dumbbell)). Validator
            # #24 accepts them, so the list the planner picks from must show
            # them too — otherwise the context forbids what the validator allows.
            listed = {t for t, _ in hevy_tmpl_rows}
            for extra in sorted(loggable_names(conn) - listed - absent):
                by_group["Other (logged in Hevy, no template)"].append(extra)
            total = sum(len(v) for v in by_group.values())
            lines.append(f"\n## AVAILABLE HEVY EXERCISES ({total} total — use VERBATIM names)")
            for group in sorted(by_group):
                lines.append(f"### {group}")
                for ex in by_group[group]:
                    lines.append(f"- {ex}")
    except Exception as _e:
        log.debug("hevy_exercise_templates not available: %s", _e)

    # ── Mesocycle + progression context ──────────────────────────────────────
    try:
        from shc.training.mesocycle import mesocycle_context_block

        meso_block = mesocycle_context_block(conn, today)
        if meso_block:
            lines.append("\n" + meso_block)
    except Exception as _e:
        log.debug("mesocycle context unavailable: %s", _e)

    # ── Self-learning prescription — the per-muscle build order ───────────────
    try:
        from shc.training.autoregulation import prescription_context_block

        from shc.training.mesocycle import weekly_budget_block

        if gates.get("reentry"):
            lines.append(
                "\n## RETURNING FROM A LAYOFF\nThis week is a re-entry, not a test. Write about "
                "10-12 working sets a session, use the lighter NEXT PRESCRIPTION loads, and stop "
                "at the RPE shown. The budget and targets below resume next week."
            )
        lines.extend(_retrospective_lines(conn))
        lines.extend(
            weekly_budget_block(conn, planning_date - timedelta(days=planning_date.weekday()))
        )
        rx_block = prescription_context_block(
            conn, daily_state=state, prescription=_rx, planning_date=today
        )
        if rx_block:
            lines.append("\n" + rx_block)
    except Exception as _e:
        log.debug("prescription context unavailable: %s", _e)

    # ── vmax ceiling per muscle (#5) ──────────────────────────────────────────
    # vmax = highest weekly set volume ever attempted for a muscle (productive or
    # not). The fitted MEV/MAV/MRV say where to train; vmax says how far below the
    # *explored* ceiling each muscle currently sits — a muscle whose MRV equals an
    # untested vmax has unexplored headroom, while one prescribed near a vmax it
    # has historically failed at should not be pushed blindly.
    try:
        from shc.training.self_learning import fit_volume_landmarks
        from shc.training.volume import weekly_muscle_volume

        this_week = today - timedelta(days=today.weekday())
        actuals = weekly_muscle_volume(conn, this_week)
        vmax_rows: list[str] = []
        muscles = [
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT primary_muscle FROM exercise_muscle_map"
            ).fetchall()
        ]
        for muscle in muscles:
            fit = fit_volume_landmarks(conn, muscle)
            if not fit:
                continue
            vmax = fit["vmax"]
            cur = actuals.get(muscle)
            cur_str = f"{cur:g}" if cur is not None else "0"
            headroom = f"MRV {fit['mrv']} vs vmax {vmax}" + (
                " — UNEXPLORED above MRV"
                if vmax > fit["mrv"]
                else " — vmax at/below MRV (limit tested)"
            )
            vmax_rows.append(f"| {muscle} | {cur_str} | {fit['mrv']} | {vmax} | {headroom} |")
        if vmax_rows:
            lines.append("\n## EXPLORED VOLUME CEILING (vmax — highest weekly sets ever attempted)")
            lines.append(
                "How far each muscle sits below the volume it has actually been pushed to. "
                "A vmax above MRV means there is unexplored headroom; a vmax at/below MRV "
                "means the ceiling has been tested — respect it."
            )
            lines.append("| Muscle | Now | MRV | vmax | Headroom |")
            lines.append("|--------|-----|-----|------|----------|")
            lines.extend(vmax_rows)
    except Exception as _e:
        log.debug("vmax ceiling unavailable: %s", _e)

    # ── Vault research — catalog + excerpts ───────────────────────────────────
    extra: set[str] = set()
    ratio = load.get("push_pull_ratio_28d")
    if ratio is not None and (ratio > 1.3 or ratio < 0.75):
        extra.add("push_pull_imbalance")
    if abs(vol_trend_pct) > 40:
        extra.add("volume_spike")

    # Keyword hints surface notes that match the session's movement/muscle focus.
    # Pull these from soreness, balance imbalance, and recent exercise names.
    hints: list[str] = ["hypertrophy", "strength", "progressive overload", "periodization"]
    if ratio is not None and ratio > 1.3:
        hints += ["pull", "posterior chain", "row", "lat"]
    elif ratio is not None and ratio < 0.75:
        hints += ["push", "chest", "press", "anterior"]
    try:
        sore_row = conn.execute(
            "SELECT muscle_soreness FROM daily_checkin WHERE date = CAST(? AS DATE) LIMIT 1",
            [real_today.isoformat()],
        ).fetchone()
        if sore_row and sore_row[0]:
            import json as _json

            sore_map = _json.loads(sore_row[0]) if isinstance(sore_row[0], str) else sore_row[0]
            hints.extend(k for k, v in sore_map.items() if (v or 0) >= 2)
    except Exception:
        pass

    lab = lab_results_section(conn)
    if lab:
        lines.append("\n" + lab)

    # Restate the hard gates immediately before the (large) vault block so the
    # binding constraints sit adjacent to where the plan is reasoned, not buried
    # above a wall of research (lost-in-the-middle mitigation).
    lines.append("\n## ⚠ CONSTRAINT RECAP (read before planning — these are HARD)")
    lines.append(
        f"- Max intensity: **{gates['max_intensity'].upper()}** · load ceiling **{cap_pct}% of e1RM**"
    )
    if gates["forbid_muscle_groups"]:
        lines.append(f"- Forbidden muscle groups: {', '.join(gates['forbid_muscle_groups'])}")
    if gates.get("forbid_muscles"):
        lines.append(f"- Forbidden muscles: {', '.join(gates['forbid_muscles'])}")
    if gates["deload_required"]:
        lines.append(
            f"- DELOAD REQUIRED — ≤moderate intensity, target RPE ≤{_DELOAD_RPE_CAP:g} ({gates['deload_reason']})"
        )
    lines.append(
        "- Cite vault notes by exact `filename.md`; every citation must be a real catalog note."
    )

    # Schema stub — placed immediately before vault research so the binding
    # contract sits within ~500 tokens of generation start (lost-in-the-middle
    # mitigation). TypeScript interface is 40% more token-efficient than JSON Schema.
    lines.append("""\
\n## OUTPUT SCHEMA (validator enforces this — deviations will be rejected)
```typescript
interface Plan {
  readiness_tier: "green" | "yellow" | "red";         // exact lowercase
  session_day: "Upper-A" | "Lower-A" | "Upper-B" | "Lower-B" | "Full Body"; // REQUIRED unless intensity is rest: the day TODAY'S SESSION DESIGN names
  readiness_summary: string;
  recommendation: {
    intensity: "high" | "moderate" | "low" | "rest";  // exact lowercase
    focus: string;
    summary: string;      // ONE plain-English sentence for the dashboard. See voice rules below.
    rationale: string;    // the technical justification — volume gaps, credit, citations
    estimated_duration_min: number;
    target_rpe: number;
  };
  warmup: Array<{ name: string; sets: number; reps: number | string }>;
  blocks: Array<{
    label: string;          // NOT "name" — key must be "label"
    exercises: Array<{
      name: string;
      sets: number;
      reps: number | string;
      weight_lbs: number | null;  // PER HAND for dumbbell/cable-crossover lifts, not combined
      rpe_target: number;
      rest_seconds: number; // REQUIRED on every exercise, no exceptions
      notes: string;
    }>;
  }>;
  cooldown: string;         // plain string, NOT array
  clinical_notes: string[];
  vault_insights: string[]; // cite real *.md filenames only
}
```

### VOICE: `recommendation.summary` vs `recommendation.rationale`

These are two different jobs and must not be the same sentence.

`rationale` is the technical record. Keep writing it exactly as now — volume
gaps, synergist credit, ceilings, citations, numbers. It is the audit trail.

`summary` is ONE sentence a tired person reads at 6am, and it is the only
prose on the dashboard. Rules:
  - Say what today IS and why, in words you would speak out loud.
  - No jargon: no ACWR, e1RM, MEV/MAV/MV, synergist credit, sigma, per-hand,
    "gap 7/12", or any snake_case field name.
  - No exercise list — the table underneath already shows it.
  - Second person, active voice, one clause of cause.
  - 25 words or fewer.

GOOD: "Upper body today — you played 954 minutes of pickleball this week and
       your legs need the break more than they need more work."
BAD:  "Legs are the least urgent gap (quads 7/12, glutes 9/11) and the
       maintenance-tier muscles keep getting satisfied by synergist credit."
""")

    vault = load_vault_research(state, extra_signals=extra, keyword_hints=hints)
    if vault:
        lines.append("\n" + vault)

    # ── Uncertainty-triggered retrieval (#12 + #14) ───────────────────────────
    # The static pinned/state-ranked dump above is kept as baseline grounding.
    # On top of it, when the session hits a SPECIFIC uncertainty, pull notes
    # ranked against that exact question rather than against generic signals.
    uncertainties: list[str] = []
    if gates.get("deload_required"):
        uncertainties.append(
            "How should I structure a deload week to shed fatigue without losing "
            f"hypertrophy stimulus? ({gates.get('deload_reason')})"
        )
    if chk.get("illness_flag"):
        uncertainties.append(
            "Is it safe to train through mild illness, and how should load be modified?"
        )
    if readiness.get("score") is not None and readiness["score"] < 34:
        uncertainties.append(
            "Training prescription on a very low readiness day — minimum effective volume vs full rest."
        )
    if (
        gates.get("e1rm_regression_4wk_pct") is not None
        and gates["e1rm_regression_4wk_pct"] < -5
        # Only genuinely uncertain when the cause is unresolved. `_regression_cause`
        # answers "is this overreaching" deterministically from exposure, so asking
        # the vault to re-litigate it would invite the opposite prescription.
        and gates.get("e1rm_regression_cause") != "detrain"
    ):
        uncertainties.append(
            "A primary lift's e1RM has regressed over 4 weeks — is this overreaching, and how to respond?"
        )
    if "push_pull_imbalance" in extra:
        uncertainties.append(
            "Correcting a sustained push/pull volume imbalance without cutting total weekly volume."
        )
    # Unfamiliar exercises: recent lifts with no e1RM record and not in working
    # weights are the planner's blind spots — pull notes that might cover them.
    known = set(e1rm_by_ex) | {ex for ex, _, _ in ww_rows}
    recent_names = {(row[1] or "").split(",")[0].strip() for row in workout_rows[:5] if row[1]}
    unfamiliar = sorted(n for n in recent_names if n and n not in known)[:2]
    for name in unfamiliar:
        uncertainties.append(f"Programming and progression guidance for the exercise '{name}'.")

    seen_notes: set[str] = set()
    targeted_blocks: list[str] = []
    for question in uncertainties[:4]:  # cap retrieval breadth
        try:
            notes = _retrieve_for_question(question, state=state, limit=3)
        except Exception as _e:
            log.debug("uncertainty retrieval failed for %r: %s", question, _e)
            continue
        fresh_notes = [n for n in notes if n.filename not in seen_notes]
        if not fresh_notes:
            continue
        seen_notes.update(n.filename for n in fresh_notes)
        targeted_blocks.append(f"**Q: {question}**")
        for n in fresh_notes:
            summary = (n.summary or "").strip()
            targeted_blocks.append(
                f"- `{n.filename}` — {n.title}" + (f": {summary}" if summary else "")
            )
    if targeted_blocks:
        lines.append("\n## TARGETED RESEARCH (retrieved for today's specific uncertainties)")
        lines.append(
            "These notes were pulled because today's state raised a specific question — "
            "they ground the decisions the static catalog above may not cover. Cite by filename."
        )
        lines.extend(targeted_blocks)

    return "\n".join(lines), today


# ── Validation + auto-regulation gate ────────────────────────────────────────


class GateViolation(ValueError):
    """Raised when a plan violates a hard auto-regulation gate.

    ``code`` names the registry rule (``rules.VALIDATOR_RULES``) that rejected the plan.
    """

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


# Session-budget ceilings (#17). The set cap is mesocycle.SESSION_SET_TARGET, the
# sets he finishes; a duration past the window is over-prescribed too.
MAX_SESSION_MIN = 75

# Shared with dashboard.py's override-audit check — the ordering the intensity
# gate reasons about, from most to least restrictive.
INTENSITY_ORDER = ("rest", "low", "moderate", "high")

# Effort-tier RPE bands (2026-07-23 remediation): logged RPE has sat at a
# median of 7.0 for two months because nothing in the engine ever told the
# planner what effort a working set should land at — the vault's 0-2 RIR
# hypertrophy standard (RPE 8-9) existed only as research prose, never as a
# number the LLM was instructed to hit. Mirrors load_cap_pct's tier structure:
# working sets on a HIGH day should sit at 8-9, tapering down with intensity.
# Deload/rest days keep their own existing ≤7 ceiling (below) rather than a
# band — a deload's whole point is capping effort, not targeting a range.
# INVARIANT: each band's HIGH end must be <= that intensity's RPE_CAP_BY_INTENSITY
# entry, or the prompt asks for effort the validator rejects. `high` targets 8-9
# rather than its cap of 10 deliberately — RPE 10 is reserved for a genuine PR
# attempt, not a routine target. `rest` was (6, 7) against a cap of 6.
EFFORT_RPE_BAND: dict[str, tuple[int, int]] = {
    "high": (8, 9),
    "moderate": (7, 8),
    "low": (6, 7),
    "rest": (6, 6),
}


def effort_band_for(gates: dict[str, Any], meso_state: Any | None = None) -> tuple[float, float]:
    """Today's working-set RPE target band — meso ramp clamped by the day's cap.

    The static :data:`EFFORT_RPE_BAND` gave the block no time axis: week 1 and
    the final accumulation week asked for identical effort. With an active
    mesocycle the band comes from :func:`shc.training.mesocycle.meso_rpe_band`
    (RIR periodization: ~RPE 7-8 week 1 climbing to ~8.5-9.5 in the final
    week), then the day's recovery gates CLAMP it — the gate cap always wins
    when lower, so a yellow/red day still reduces effort exactly as before.
    No meso state (or a deload week, where the band would be the flat deload
    band) falls back to the static per-intensity band unchanged.
    """
    if gates.get("deload_required"):
        return _DELOAD_RPE_CAP, _DELOAD_RPE_CAP
    lo, hi = EFFORT_RPE_BAND.get(gates.get("max_intensity", "high"), (7, 8))
    if meso_state is None or getattr(meso_state, "is_deload_week", True):
        return float(lo), float(hi)
    from shc.training.mesocycle import meso_rpe_band

    week = 1 if gates.get("reentry") else meso_state.week_number
    ramp_lo, ramp_hi = meso_rpe_band(week, meso_state.planned_weeks)
    cap = rpe_cap_for(gates)
    hi_eff = min(ramp_hi, cap)
    lo_eff = min(ramp_lo, hi_eff)
    return lo_eff, hi_eff


# Working-set ceiling for a relative clinical contraindication (#21): acute
# illness / significant anemia warrant a reduced session, not a hard stop.
_RELATIVE_CLINICAL_CAP = 12

# Hip-hinge patterns (#19): blocked when the pull gate is active. The metrics
# agent reconciled hinge → 'pull', but a forbidden *group* check alone can't
# express "the pull gate forbids hinge specifically"; pattern-level matching
# below is the deterministic backstop.
#
# "hip thrust" deliberately excluded: it's a fixed-back bridge, not a spinal
# hip-hinge — metrics._HINGE already excludes it (routes to legs/glutes) and
# treats it the same as Glute Bridge, which was never in this list. The two
# taxonomies previously disagreed (hip thrust blocked here, allowed there),
# so it was rejected on every pull-gated day for no biomechanical reason —
# it doesn't load the posterior chain the way an RDL/deadlift does, and it's
# a key glute-emphasis movement.
_HINGE_PATTERNS = (
    "deadlift",
    "rdl",
    "romanian deadlift",
    "romanian",
    "good morning",
    "hip hinge",
    # The posterior-chain hinges invariant 4 names; they passed a gated day
    # because only the deadlift family was listed here.
    "rack pull",
    "pull through",
    "pull-through",
    "back extension",
    "hyperextension",
    "kettlebell swing",
    "kb swing",
)


def _count_working_sets(plan: dict[str, Any]) -> int:
    """Total prescribed working sets across all blocks (warmups excluded).

    Warmups live in the separate ``warmup`` key, so only ``blocks`` sets count
    toward the session budget. A one-arm ``(Left)``/``(Right)`` set counts in
    full here: it costs a full set of session time, unlike the weekly muscle
    volume count (invariant 27), where it is half. A missing/garbage ``sets``
    value contributes 0 rather than raising — schema validation already guards
    block/exercise shape.
    """
    total = 0
    for block in plan.get("blocks", []):
        for ex in block.get("exercises", []):
            n = ex.get("sets")
            if isinstance(n, (int, float)) and n > 0:
                total += int(n)
    return total


def _is_hinge(exercise: str) -> bool:
    """True if the exercise name is a hip-hinge pattern (deadlift/RDL/good morning)."""
    e = exercise.lower()
    return any(p in e for p in _HINGE_PATTERNS)


def load_cap_pct(gates: dict[str, Any]) -> int:
    """Today's load ceiling as a percentage of e1RM, from the gates.

    The ceiling stops recovery/deload days from prescribing supramaximal loads.
    A genuine HIGH day must sit ABOVE 100% — e1RM is an estimate, and beating it
    is exactly how progressive overload registers a new peak. Capping high days
    at <100% would freeze the strength ceiling and create a different "stuck"
    loop. The 3% tolerance in the validator stacks on top of these.

    "rest" is mapped explicitly (60%, below deload's 70%) rather than falling
    through to the 103% default: that fallback is only correct when
    max_intensity is genuinely unset. Once ``validate_plan``'s override path
    lets a "low"-intensity plan clear a "rest" gate, gates.max_intensity is
    still "rest" here (the override loosens the intensity check, not the
    underlying gate state) — without an explicit rest entry, an overridden
    rest day would silently get the *least* restrictive load cap instead of
    the most.
    """
    if gates.get("deload_required"):
        return 70
    return {"rest": 60, "low": 78, "moderate": 90}.get(gates.get("max_intensity", "high"), 103)


# Today's maximum EFFORT, which is what a reduced day should actually reduce.
# HIGH is 10.0, not 9.0, and that is invariant 5: a green day must permit a
# TRUE top set. A new-PR attempt against a stale e1RM is a genuine max effort,
# which an RPE 9 (1 RIR) label under-states — capping high at 9 would forbid the
# honest label and freeze the strength ceiling, the exact "stuck loop" invariant
# 5 exists to prevent.
RPE_CAP_BY_INTENSITY = {"rest": 6.0, "low": 7.0, "moderate": 8.0, "high": 10.0}
_DELOAD_RPE_CAP = 6.0
_Z2_ONLY_MAX_RPE = 5.0
# High days get headroom above the recorded e1RM so a PR can still register
# (invariant 5): at RPE 9 the implied e1RM would otherwise always land just
# under the reference, freezing the strength ceiling.
_HIGH_DAY_HEADROOM = 1.03


def rpe_cap_for(gates: dict[str, Any]) -> float:
    """Today's maximum target RPE — the effort ceiling.

    This exists because :func:`load_cap_pct` is the WRONG lever for a reduced
    day, and provably so. That cap bounds load as a fraction of e1RM at a fixed
    rep count, with no RIR term, while an RPE target implies a load *with* one.
    Solving the two against each other (the e1RM cancels) gives the highest RPE
    a day can prescribe while respecting its own ceiling:

        reps    LOW(78%)   MODERATE(90%)   HIGH(105%)
          6       -0.2          6.0           11.7
         10       -1.3          5.6           11.9
         15       -2.7          5.0           12.1

    The engine's own stimulating floor is RPE 6.0 (``volume._STIMULATING_RPE``).
    So a MODERATE day could not prescribe a stimulating set, and on a LOW day
    **no load exists** that satisfies both constraints. Meanwhile the planner
    prompt instructs "working sets should land at RPE 7-8 ... do NOT default to a
    conservative RPE 6-7" — the engine was asking for something its own validator
    forbade. That is why the load–RPE coherence check was originally scoped to
    HIGH days (the only intensity where both constraints could hold at once); it
    now runs on every non-rest, non-deload, non-reentry day because the ceiling
    is derived from this effort cap.

    A reduced day in a hypertrophy block means **fewer hard sets**, not easy
    ones — an RPE 5 set is below the threshold at which the volume model counts
    it at all. So intensity now caps EFFORT, volume is modulated by the
    per-muscle set targets, and the load ceiling is DERIVED from the effort cap
    (:func:`rpe_derived_ceiling_kg`) instead of competing with it.
    """
    if gates.get("deload_required"):
        return _DELOAD_RPE_CAP
    return RPE_CAP_BY_INTENSITY.get(gates.get("max_intensity", "high"), 9.0)


def rpe_derived_ceiling_kg(e1rm_kg: float, reps: int, gates: dict[str, Any]) -> float:
    """Heaviest load that is still at-or-below today's effort cap at ``reps``.

    Inverse RIR-adjusted Epley: the weight whose set of ``reps`` would land
    exactly on the day's RPE cap. Because it is built from the same RIR model
    the coherence check uses, a target at or below the cap is ALWAYS satisfiable
    — the structural contradiction in :func:`rpe_cap_for` cannot recur.

    Still monotonic in intensity (invariant 5): at 10 reps this yields 0.682 x
    e1RM on a deload, 0.698 low, 0.714 moderate, 0.754 high.
    """
    cap = rpe_cap_for(gates)
    rir = 10.0 - cap
    headroom = _HIGH_DAY_HEADROOM if gates.get("max_intensity") == "high" else 1.0
    # Cap AFTER the RIR term, as the forward e1RM does (invariant 13). Capping
    # reps first made the ceiling sit below the very set that produced the e1RM.
    # ponytail: above 12 reps this inherits the forward cap's blindness (a 20-rep
    # ceiling equals the 12-rep one); a per-rep-range model would fix both paths.
    return e1rm_kg * headroom / (1 + min(reps + rir, EPLEY_REP_CAP) / 30)


# When the core history is near-identical the MAD collapses to zero and a normal
# threshold can't be formed — yet that is exactly when a fat-fingered heavy log
# stands out most. Fall back to a multiple of the median: a within-window e1RM
# moves a few percent, so a single set at ~1.9× the 90-day median is bad data,
# not a PR (which would still comfortably clear this bar).
_DEGENERATE_OUTLIER_RATIO = 1.9


def _robust_max(vals: list[float], k: float = 3.5, min_n: int = 8) -> float | None:
    """Max after dropping HIGH outliers via a median/MAD filter.

    An inflated e1RM is the safety risk — it raises the load ceiling and lets a
    supramaximal weight through — so only the high tail is trimmed; a low outlier
    can't hurt. Below ``min_n`` samples there isn't enough distribution to call
    an outlier, so the plain max is returned. A degenerate (zero-MAD) spread
    falls back to a median-ratio ceiling (:data:`_DEGENERATE_OUTLIER_RATIO`)
    rather than passing the outlier through.
    """
    if not vals:
        return None
    if len(vals) < min_n:
        return max(vals)
    s = sorted(vals)
    mid = len(s) // 2
    med = s[mid] if len(s) % 2 else (s[mid - 1] + s[mid]) / 2
    devs = sorted(abs(v - med) for v in s)
    mad = devs[mid] if len(devs) % 2 else (devs[mid - 1] + devs[mid]) / 2
    if mad > 0:
        thr = med + k * 1.4826 * mad  # 1.4826 scales MAD to a σ estimate for normal data
    else:
        thr = med * _DEGENERATE_OUTLIER_RATIO
    kept = [v for v in vals if v <= thr]
    return max(kept) if kept else max(vals)


def e1rm_by_exercise(conn, today: date, days: int = 90) -> dict[str, float]:
    """Best Epley e1RM (kg) per exercise, normalized to PER-HAND load.

    Basis for today's target load and the validator's load ceiling. Two things
    keep the number honest:

    * **Per-hand unit** — Hevy logs dumbbell/crossover lifts as the per-hand
      (single-implement) weight already, so the logged number IS the per-hand
      load; :func:`shc.training.load_mechanics.per_hand_kg` routes it through as
      the identity, keeping e1RM, ceiling, and prescription in one unit. (It used
      to halve here on the false premise that Rob logs the combined weight, which
      corrupted every dumbbell ceiling — see the module docstring.)
    * **Rep cap + MAD guard** — reps are capped at 12 (Epley overestimates above
      ~12), and a median/MAD filter (:func:`_robust_max`) drops grossly inflated
      outlier sets so one fat-fingered log (e.g. a "150 lb Romanian Deadlift
      (Dumbbell)") can't float the ceiling.
    """
    from collections import defaultdict

    from shc.training.load_mechanics import effective_reps_sql, per_hand_kg
    from shc.training.session_notes import unflagged_sql

    # RIR-adjusted reps, the SAME expression the progression rollup uses
    # (mesocycle._CAPPED_E1RM). These two paths must agree: the rollup decides
    # whether a lift is progressing, this one decides what may be loaded today,
    # and a divergence would have the engine grading Rob against one e1RM while
    # prescribing off another. `test_progression_e1rm_excludes_fitbod_and_
    # quarantined_sets` asserts they land on the same number.
    rows = conn.execute(
        f"""
        SELECT ws.exercise, ws.weight_kg, {effective_reps_sql("ws.reps", "ws.rpe")} AS reps,
               ws.started_at::DATE AS logged_on
        FROM workout_sets_dedup ws
        WHERE ws.is_warmup = FALSE AND ws.weight_kg IS NOT NULL AND ws.reps > 0
          AND ws.source = 'hevy'
          AND ws.started_at::DATE >= $since
          AND {unflagged_sql("ws")}
        """,
        {"since": (today - timedelta(days=days)).isoformat()},
    ).fetchall()
    by_ex: dict[str, list[float]] = defaultdict(list)
    for ex, wkg, reps, logged_on in rows:
        if wkg is None:
            continue
        # Pass the log date: the per-hand convention for RDL changed on
        # 2026-07-23, and halving a post-switch set manufactures a 50% e1RM
        # regression that fires an unearned deload.
        by_ex[ex].append(per_hand_kg(ex, float(wkg), logged_on) * (1 + reps / 30.0))

    # Also index under canonical science names so the rep-window and load-ceiling
    # validators can find e1RM when the plan uses a canonical name but the athlete
    # logs under an alias (e.g. "Tricep Pushdown" logged as "Cable Tricep Pushdown").
    try:
        alias_rows = conn.execute(
            "SELECT canonical_name, logged_name FROM exercise_alias"
        ).fetchall()
        for canonical, logged in alias_rows:
            if logged in by_ex and canonical not in by_ex:
                by_ex[canonical] = list(by_ex[logged])
    except Exception:
        pass

    return {ex: m for ex, vals in by_ex.items() if (m := _robust_max(vals)) is not None}


_CITATION_RE = re.compile(r"`?\b([\w-]+\.md)\b`?")


class CitationError(ValueError):
    """Raised when a plan cites vault research that doesn't exist."""


def _validate_citations(plan: dict[str, Any], allowed: set[str]) -> None:
    """Reject plans whose vault_insights cite notes outside the real vault.

    Every ``*.md`` filename referenced in a vault_insight must be a real note,
    and at least one insight must cite a real note — this is what stops the
    model (or a decorative fallback) from fabricating citations. Skipped when
    ``allowed`` is empty (vault unavailable), so missing-vault never blocks a plan.
    """
    if not allowed:
        return
    insights = plan.get("vault_insights") or []
    cited: set[str] = set()
    for insight in insights:
        text = insight if isinstance(insight, str) else str(insight.get("source", ""))
        cited.update(m.group(1) for m in _CITATION_RE.finditer(text))
    unknown = cited - allowed
    if unknown:
        raise CitationError(
            f"vault_insights cite notes not in the vault: {sorted(unknown)}. "
            "Cite only real filenames from the VAULT CATALOG."
        )
    if not cited:
        raise CitationError(
            "vault_insights cite no real vault note (`filename.md`). Every plan "
            "must ground at least one decision in a real catalog note."
        )


def _rep_bounds(value: Any) -> tuple[int, int] | None:
    """Parse (low, high) from a reps field ('10-12' -> (10, 12), '10' -> (10, 10)).

    A single value collapses to (n, n) so both bounds are always well-defined —
    every rep-range validator wants a HIGH end (worst-case load demand) and a
    LOW end (heaviest-implied prescription), and using `_first_int` for both
    directions silently validated only the low end of a range: a "10-12"
    prescription checked demand at 10 reps even though the athlete may execute
    12, under-estimating Epley demand at the top of its own range.
    """
    if isinstance(value, int):
        return value, value
    if isinstance(value, str):
        nums = [int(n) for n in re.findall(r"\d+", value)]
        if nums:
            return min(nums), max(nums)
    return None


def _exercise_targets_group(exercise: str, group: str) -> bool:
    return muscle_group(exercise) == group


def _clinical_volume_cap(conn: Any) -> tuple[int | None, str | None]:
    """Deterministic hard-contraindication cap from live clinical tables (#21).

    Reads the bitemporal source-of-truth tables (``conditions``, ``labs``) for
    the clearest hard contraindications to high-volume / high-intensity training
    and returns ``(max_working_sets, reason)``. Conservative by design: only the
    unambiguous cases cap volume, everything else returns ``(None, None)`` and
    leaves prescription to the rest of the pipeline.

    Absolute cases (cap = 0, rest only):
      * an active acute cardiac / chest-pain / DVT / rhabdomyolysis condition →
        training is contraindicated; cap to a recovery-only set count.
      * a critically out-of-range potassium or troponin lab → same.

    Relative cases (cap = ``_RELATIVE_CLINICAL_CAP`` sets, no high intensity):
      * an active acute febrile / viral illness (myocarditis risk) → reduced
        session rather than a hard stop.
      * significant anemia (hemoglobin < 10 g/dL) → reduced volume.

    FAILS VISIBLY: when no ``conn`` is supplied to ``validate_plan`` the caller
    skips this guard entirely and a handoff records that the router must pass
    ``conn``. ``(None, None)`` means "checked, nothing found". A DB ERROR instead
    returns ``(None, <reason>)`` which logs a WARNING and degrades conservatively
    (blocks high intensity, surfaces the reason) — a failed safety check must
    never be indistinguishable from an all-clear.
    """
    contraindicated = (
        "acute coronary",
        "myocardial infarction",
        "unstable angina",
        "chest pain",
        "deep vein thrombosis",
        "pulmonary embolism",
        "rhabdomyolysis",
        "myocarditis",
        "pericarditis",
    )
    try:
        cond_rows = conn.execute(
            """
            SELECT name
            FROM conditions
            WHERE valid_to IS NULL
              AND (status IS NULL OR LOWER(status) NOT IN ('resolved', 'inactive', 'remission'))
            """
        ).fetchall()
    except Exception as exc:
        # Fail VISIBLY: a crashed contraindication query must NOT look like "all
        # clear". Warn loudly and degrade conservatively — cap_sets=None blocks
        # high intensity (relative-cap branch) and surfaces this reason, instead
        # of silently returning (None, None) = no contraindication found.
        log.warning(
            "clinical guard: conditions query FAILED — degrading to no-high-intensity: %s", exc
        )
        return (
            None,
            "clinical contraindication check failed (conditions query error) — could not verify safety",
        )
    for (name,) in cond_rows:
        low = (name or "").lower()
        for flag in contraindicated:
            if flag in low:
                return 0, (
                    f"active hard contraindication on record ({name}) — training is "
                    "contraindicated until cleared; no loaded volume today"
                )

    # Critical lab values: potassium outside survivable training range, or a
    # positive troponin (cardiac). Uses the registered reference range when
    # present, else conservative literature thresholds.
    try:
        lab_rows = conn.execute(
            """
            SELECT name, value, ref_high
            FROM (
                SELECT name, value, ref_high,
                       ROW_NUMBER() OVER (PARTITION BY name ORDER BY collected_at DESC) AS rn
                FROM labs
                WHERE collected_at IS NOT NULL
                  AND collected_at >= (current_date - INTERVAL '90 days')
            )
            WHERE rn = 1
            """
        ).fetchall()
    except Exception as exc:
        log.warning("clinical guard: labs query FAILED — degrading to no-high-intensity: %s", exc)
        return (
            None,
            "clinical contraindication check failed (labs query error) — could not verify safety",
        )
    for name, value, ref_high in lab_rows:
        if value is None:
            continue
        low_name = (name or "").lower()
        if "potassium" in low_name and (value < 3.0 or value > 6.0):
            return 0, (
                f"critical potassium {value:g} (safe training range ~3.5–5.2) — "
                "no loaded training until corrected"
            )
        if "troponin" in low_name and ref_high is not None and value > ref_high:
            return 0, (
                f"troponin {value:g} above reference {ref_high:g} — cardiac flag, "
                "no loaded training until cleared"
            )

    # Relative contraindications: reduce volume rather than forbid. Training hard
    # through an acute febrile/viral illness carries a real myocarditis risk
    # (return-to-play guidance), and significant anemia blunts O2 delivery — both
    # warrant a low-volume, no-high-intensity session, not a hard stop.
    relative_illness = (
        "influenza",
        "covid",
        "fever",
        "pneumonia",
        "mononucleosis",
        "bronchitis",
    )
    for (name,) in cond_rows:
        low = (name or "").lower()
        for flag in relative_illness:
            if flag in low:
                return _RELATIVE_CLINICAL_CAP, (
                    f"active acute illness on record ({name}) — reduced volume, no "
                    "high-intensity work until recovered"
                )
    for name, value, _ref_high in lab_rows:
        if value is None:
            continue
        low_name = (name or "").lower()
        if ("hemoglobin" in low_name or "haemoglobin" in low_name) and value < 10.0:
            return _RELATIVE_CLINICAL_CAP, (
                f"low hemoglobin {value:g} g/dL — reduced volume until corrected"
            )
    return None, None


def _all_primary_muscles(conn: Any, name: str) -> list[str]:
    """All primary muscles for an exercise, read directly from `exercise_muscle`.

    Deliberately does NOT go through `exercise_muscle_map` — that view collapses
    multiple primary-role rows for one exercise down to a single `MAX()` pick
    (see migration 0066). No exercise has more than one primary role today
    (verified against the live catalog), but the per-muscle rest gate checks
    every primary row rather than assuming that stays true.
    """
    try:
        return [
            r[0]
            for r in conn.execute(
                "SELECT muscle FROM exercise_muscle WHERE exercise_name = ? AND role = 'primary'",
                [name],
            ).fetchall()
        ]
    except Exception as exc:
        log.debug("primary-muscle lookup failed for %r: %s", name, exc)
        return []


def _planned_sets_by_muscle(conn: Any, plan: dict[str, Any]) -> dict[str, float]:
    """Credited working sets per fine-grained muscle for the planned session (#22).

    Mirrors the engine's volume crediting at the session level: each working set
    of an exercise credits 1.0 to its ``primary_muscle`` and a partial credit to
    each ``secondary_muscle`` (arm flexors/extensors at the arm rate, else the
    base secondary rate), reading the same ``exercise_muscle_map`` the
    prescription is built from. Exercises absent from the map contribute nothing
    (they are the planner's blind spots; the unmapped path surfaces them).

    This is the COST question — what the session spends against a muscle's
    ceiling. For the INTENT question (what it deliberately trains) use
    :func:`_planned_primary_sets_by_muscle`; the two diverged when secondary
    credit moved to the vault's 1:1 (`volume.SECONDARY_CREDIT`).
    """
    from shc.training.load_mechanics import set_weight
    from shc.training.volume import ARM_SECONDARY_CREDIT, SECONDARY_CREDIT

    planned: dict[str, float] = {}
    for block in plan.get("blocks", []):
        for ex in block.get("exercises", []):
            name = ex.get("name", "")
            sets = ex.get("sets")
            if not name or not isinstance(sets, (int, float)) or sets <= 0:
                continue
            try:
                row = conn.execute(
                    "SELECT primary_muscle, secondary_muscles FROM exercise_muscle_map "
                    "WHERE exercise_name = ?",
                    [name],
                ).fetchone()
            except Exception as exc:
                log.debug("planned-sets map lookup failed for %r: %s", name, exc)
                continue
            if not row:
                continue
            primary, secondaries = row[0], row[1] or []
            sets = float(sets) * set_weight(name)
            planned[primary] = planned.get(primary, 0.0) + float(sets)
            for sec in secondaries:
                credit = (
                    ARM_SECONDARY_CREDIT
                    if sec in ("biceps", "triceps", "forearms")
                    else SECONDARY_CREDIT
                )
                planned[sec] = planned.get(sec, 0.0) + float(sets) * credit
    return planned


def _planned_primary_sets_by_muscle(conn: Any, plan: dict[str, Any]) -> dict[str, float]:
    """Primary-only (direct) credited sets per muscle — no secondary credit.

    This is what validator #22 caps, at every target value. ``target_sets`` is
    derived from a FLOOR (MEV, or MV on the maintain tier), and floors are
    judged on direct work while ceilings use the credited total — so secondary
    credit from a compound (squats → hamstrings, presses → triceps) must not
    count against it. Doing so turns the floor into a ceiling and locks the
    muscle out of the direct sets the prescription is asking for.

    :func:`_planned_sets_by_muscle` computes the credited total instead, which
    is the right input for the questions that are genuinely about total volume:
    "was this muscle trained at all" (the emphasis absence check) and an
    MRV-style ceiling. No MRV ceiling is enforced here today.
    """
    from shc.training.load_mechanics import set_weight

    planned: dict[str, float] = {}
    for block in plan.get("blocks", []):
        for ex in block.get("exercises", []):
            name = ex.get("name", "")
            sets = ex.get("sets")
            if not name or not isinstance(sets, (int, float)) or sets <= 0:
                continue
            try:
                row = conn.execute(
                    "SELECT primary_muscle FROM exercise_muscle_map WHERE exercise_name = ?",
                    [name],
                ).fetchone()
            except Exception as _exc:
                import logging as _log

                _log.getLogger(__name__).warning(
                    "exercise_muscle_map lookup failed for %r — excluded from primary-set caps: %s",
                    name,
                    _exc,
                )
                continue
            if row:
                primary = row[0]
                planned[primary] = planned.get(primary, 0.0) + float(sets) * set_weight(name)
    return planned


def _no_legal_notch_above(
    conn: Any,
    name: str,
    w_lbs: float,
    e1rm_kg: float,
    reps: int,
    rpe_t: float,
    gates: dict[str, Any],
    tolerance_rpe: float,
) -> bool:
    """True when the next real weight up is over today's ceiling or too hard for the label.

    Weight stacks jump. When the notches straddle the legal band, the lighter one is
    the honest prescription, and rejecting it only pushes the plan to a null weight.
    """
    from shc.training.loadable import build_grids

    next_lb = build_grids(conn).snap_up(name, w_lbs + 0.5)
    if next_lb <= w_lbs:
        return False
    ceiling_lb = rpe_derived_ceiling_kg(e1rm_kg, reps, gates) * 2.20462 * 1.03
    next_kg = next_lb / 2.20462
    next_rpe = 10.0 - (30.0 * (e1rm_kg / next_kg - 1) - reps)
    return next_lb > ceiling_lb or next_rpe - rpe_t > tolerance_rpe


def _is_number(value: Any) -> bool:
    # NaN fails every comparison, so it slipped past each bound below.
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


# Heaviest plausible single prescription (lb); anything above is a typo or junk.
_MAX_PRESCRIBED_LB = 1500
# Per warmup entry; Hevy logs these as warmup sets, outside every volume count.
_MAX_WARMUP_SETS = 4


def _validate_exercise_fields(ex: dict[str, Any], where: str) -> None:
    """Reject values that would silently skip the checks further down."""
    sets = ex.get("sets")
    if not isinstance(sets, int) or isinstance(sets, bool) or sets < 1:
        raise ValueError(f"{where} needs a positive whole number of sets, got {sets!r}")
    if _rep_bounds(ex.get("reps")) is None:
        raise ValueError(f"{where} needs reps with a number in them, got {ex.get('reps')!r}")
    weight = ex.get("weight_lbs")
    if weight is not None and (not _is_number(weight) or not 0 <= weight <= _MAX_PRESCRIBED_LB):
        raise ValueError(
            f"{where} weight_lbs must be null or 0-{_MAX_PRESCRIBED_LB}, got {weight!r}"
        )
    rpe = ex.get("rpe_target")
    if rpe is not None and (not _is_number(rpe) or not 0 <= rpe <= 10):
        raise ValueError(f"{where} rpe_target must be null or 0-10, got {rpe!r}")


def validate_plan(
    plan: dict[str, Any],
    state: dict[str, Any] | None = None,
    e1rm_ceilings: dict[str, float] | None = None,
    allowed_citations: set[str] | None = None,
    conn: Any | None = None,
    prescription: Any | None = None,
    override_reason: str | None = None,
    override_muscle_groups: list[str] | None = None,
    session_date: date | None = None,
) -> bool:
    """Validate a plan dict against the schema AND the deterministic gates.

    The schema check verifies shape (intensity enum, blocks present, etc.).
    The gate check verifies the plan respects today's hard auto-regulation
    constraints — max intensity, forbidden muscle groups, deload requirement.
    Pass `state` (a `DailyState` dict) to enable gate enforcement; omitting
    it falls back to schema-only validation for backwards compatibility.

    Pass `e1rm_ceilings` (exercise → e1RM kg) to enforce the per-exercise load
    ceiling — rejects any prescribed weight×reps whose Epley e1RM exceeds today's
    intensity cap. This is what stops a "deload" from being a max attempt.

    Pass `allowed_citations` (the set of real vault filenames) to enforce that
    every research citation in `vault_insights` maps to a real note. Omitting it
    skips the citation check (schema-only, for tests / backwards compatibility).

    Pass `conn` (a live DuckDB connection) to enable the data-backed checks that
    need DB context: the deterministic clinical/lab contraindication guard (#21),
    the per-muscle dampened-volume re-check (#22), the engine-split check (#18),
    and the emphasis lower bound (#23). When `conn` is None those checks are
    skipped — schema/gate validation is unchanged, so existing callers and tests
    keep their contract.

    #23 is the only LOWER bound in this validator: an EMPHASIS muscle carrying an
    ADD prescription, placed in this week's split, ungated today, may not receive
    ZERO credited sets in a session that is itself a session for that muscle's
    push/pull/legs group (≥ `MEANINGFUL_DOSE_SETS` primary-credited sets in it).
    It is deliberately narrow — the weekly demand exceeds what one session can
    deliver, so it asks only that a day already devoted to a group not silently
    drop the emphasis muscle inside it. A rest-intensity plan, a deload day, a
    gated group/muscle, an ungrouped muscle (forearms), a muscle the split never
    placed, any secondary credit at all, and any non-empty `override_reason` all
    suppress it.

    Pass `prescription` (a ``Prescription`` from ``weekly_prescription``) to reuse
    an already-computed engine prescription for #18/#22; when omitted but `conn`
    is supplied it is computed on demand.

    Pass `override_reason` (a non-empty explanation) to deliberately train
    through the max_intensity gate — the fatigue-model cap loosens by exactly
    ONE tier (rest→low, low→moderate, moderate→high), never more, and never
    silently: the caller is expected to log the override for audit (see
    dashboard.py's `/workout/plan`). This does NOT touch forbid_muscle_groups,
    deload_required, or the clinical contraindication guard (#21) — those are
    tissue-recovery-timing and medical constraints, not the discretionary
    fatigue signal max_intensity represents, and overriding them isn't a
    training-preference decision.

    Pass `override_muscle_groups` (an explicit list, e.g. ``["push", "pull"]``) to
    deliberately train a muscle group whose recovery-window gate is active — an
    experienced athlete choosing a light train-through (e.g. a pump the day before
    a competition) has a real reason to. It is deliberately SEPARATE from
    `override_reason` (which would otherwise unlock groups as a side effect of an
    intensity override) and REQUIRES a non-empty `override_reason` — no reason, no
    override. Only the listed groups loosen; every other forbidden group still
    blocks. It loosens the group-membership block ONLY — the hip-hinge guard (#19,
    an injury-pattern constraint under posterior-chain fatigue, not a mere recovery
    window) stays active, as do deload and clinical guards. Caller logs it for
    audit alongside the intensity override.

    `state["gates"]` may also carry `forbid_muscles` (2026-07-23 remediation) — a
    fine-grained list of individually rest-gated muscles, additive to
    `forbid_muscle_groups`. A muscle appears there when ITS OWN rest clock hasn't
    cleared, independent of whether the whole push/pull/legs group it belongs to
    is locked; `forbid_muscle_groups` is derived from it only when every muscle in
    a group is locked. Checking it requires `conn` (to resolve an exercise's
    primary muscle via `exercise_muscle`); it self-skips like #18/#21/#22 when
    `conn` is None. `override_muscle_groups` entries may name either a coarse
    group or an individual muscle — a group entry clears every muscle mapped to
    it. The hip-hinge guard (#19) is carried by EITHER the "pull" group or a
    rest-gated hamstrings/glutes/lower_back, and is not overridable through
    either path.

    `recommendation.target_rpe` is REQUIRED whenever `state` is supplied and
    the plan is not a rest-intensity or deload day (2026-07-23 remediation) —
    a plan omitting it raises `ValueError`. Deload days keep their own,
    separately-tested derive-from-per-exercise-`rpe_target` fallback instead
    of this general requirement.

    On every non-rest, non-deload, non-reentry day, each exercise's
    `weight_lbs` × `reps` must also cohere with its own `rpe_target`
    (RIR-adjusted Epley, within 1.5 RPE points) whenever `e1rm_ceilings` has
    that exercise. This holds on capped (low/moderate) days too: the load
    ceiling is derived from the day's effort cap (`rpe_derived_ceiling_kg`),
    so any target at or below the cap is satisfiable. Exercises missing an
    e1RM or their own `rpe_target` self-skip.

    The session-budget cap (#17 — working-set count + estimated duration) and the
    pull-gate hinge block (#19) run from `state` alone and need no `conn`.

    Pass `session_date` (with `conn` and `state`) to enforce session design (#26,
    `shc.training.session_design`): the plan's `session_day` must be today's day
    in the rotation, it opens with that region's anchor compound, compounds come
    before isolations, the anchor (and its reps) is held for the mesocycle, and
    the A and B days of a region open with different anchors. Only the main
    `/workout/plan` path passes it; a midday second session does not.

    Raises:
        ValueError: on schema violation.
        GateViolation: on auto-regulation gate violation.
        CitationError: on a vault citation that doesn't map to a real note.
    """
    if plan.get("readiness_tier") not in {"green", "yellow", "red"}:
        raise ValueError(f"Invalid readiness_tier: {plan.get('readiness_tier')!r}")
    rec = plan.get("recommendation", {})
    if rec.get("intensity") not in {"high", "moderate", "low", "rest"}:
        raise ValueError(f"Invalid intensity: {rec.get('intensity')!r} — must be string enum")
    if not rec.get("focus"):
        raise ValueError("recommendation.focus is empty")
    blocks = plan.get("blocks", [])
    if not blocks:
        raise ValueError("Plan has no blocks")
    if not isinstance(blocks, list) or not all(isinstance(b, dict) for b in blocks):
        raise ValueError("blocks must be a list of objects")
    for i, block in enumerate(blocks):
        exercises = block.get("exercises")
        if exercises and not (
            isinstance(exercises, list) and all(isinstance(e, dict) for e in exercises)
        ):
            raise ValueError(f"Block {i} exercises must be a list of objects")
        if not block.get("label"):
            raise ValueError(f"Block {i} missing required 'label' field (got 'name'?)")
        if not block.get("exercises"):
            raise ValueError(f"Block {i} ({block.get('label')!r}) has no exercises")
        for j, ex in enumerate(block["exercises"]):
            if not ex.get("name"):
                raise ValueError(f"Block {i} exercise {j} missing 'name' (got 'exercise'?)")
            if ex.get("rest_seconds") is None:
                raise ValueError(
                    f"Block {i} exercise {j} ({ex.get('name')!r}) missing required 'rest_seconds'"
                )
            _validate_exercise_fields(ex, f"Block {i} exercise {j} ({ex['name']!r})")
    if not isinstance(plan.get("cooldown"), str):
        raise ValueError("cooldown must be a plain string, not an array or object")
    # Nothing else reads the warmup, so it was a place to put work every gate
    # skips (a 405 lb bench on a chest-locked day passed there).
    warmup = plan.get("warmup", [])
    if not isinstance(warmup, list) or not all(isinstance(w, dict) for w in warmup):
        raise ValueError("warmup must be a list of objects")
    for k, wu in enumerate(warmup):
        if not isinstance(wu.get("name"), str) or not wu["name"].strip():
            raise ValueError(f"warmup {k} needs a name")
        n = wu.get("sets", 1)
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= _MAX_WARMUP_SETS:
            raise ValueError(f"warmup {k} ({wu['name']!r}) needs 1-{_MAX_WARMUP_SETS} sets")
        if wu.get("weight_lbs") or wu.get("rpe_target") is not None:
            raise ValueError(
                f"warmup {k} ({wu['name']!r}) carries a load or effort target; "
                "loaded work goes in blocks, where the gates check it"
            )
    if not plan.get("clinical_notes"):
        raise ValueError("clinical_notes is empty — must include medication context")
    if not plan.get("vault_insights"):
        raise ValueError("vault_insights is empty — must cite research")
    if allowed_citations is not None:
        _validate_citations(plan, allowed_citations)

    # ── #24: every exercise must be one Rob can actually log ──────────────────
    # The context tells the planner to use Hevy names VERBATIM but nothing
    # enforced it, so a plan could name a movement that does not exist in his
    # catalog — unloggable, and therefore invisible to every downstream signal
    # (e1RM, plateau, volume crediting). Checked here rather than trusted to the
    # prompt because the curated science catalog itself carries names Hevy does
    # not have, so the instruction and the menu actively contradicted each other.
    if conn is not None:
        try:
            from shc.training.autoregulation import loggable_names

            legal = loggable_names(conn)
        except Exception as exc:  # noqa: BLE001 — never fail a plan on a lookup error
            log.warning("loggable-name check unavailable, skipping #24: %s", exc)
            legal = set()
        if legal:
            unwritable = sorted(
                {
                    ex.get("name", "")
                    for block in plan.get("blocks", [])
                    for ex in block.get("exercises", [])
                    if ex.get("name") and ex["name"] not in legal
                }
            )
            if unwritable:
                raise GateViolation(
                    f"Exercise(s) {unwritable} are not in the Hevy catalog — Rob cannot "
                    "log them, so they would be invisible to e1RM, plateau detection and "
                    "volume crediting. Use a name exactly as it appears in AVAILABLE HEVY "
                    "EXERCISES.",
                    code="validate_hevy_catalog",
                )

    # ── #25: every exercise must be one Rob's gym can actually run ────────────
    # Loggable (#24) is not available: the Hevy catalog lists machines the gym
    # lacks, and Seated Back Extension was prescribed three days running off the
    # menu before migration 0103 declared it absent.
    if conn is not None:
        from shc.training.autoregulation import unavailable_exercises

        absent = unavailable_exercises(conn)
        named = sorted(
            {
                ex["name"]
                for block in plan.get("blocks", [])
                for ex in block.get("exercises", [])
                if ex.get("name") in absent
            }
        )
        if named:
            detail = "; ".join(f"{n} ({absent[n]})" if absent[n] else n for n in named)
            raise GateViolation(
                f"Exercise(s) not available at Rob's gym: {detail}. Pick a movement "
                "from THIS WEEK'S PRESCRIPTION menu instead (see equipment_unavailable).",
                code="validate_equipment_available",
            )

    # ── #26: no dumbbell or cable load past what one hand can hold ────────────
    # Ingest quarantines these, but a lift with no e1RM has no ceiling to catch one.
    from shc.training.load_mechanics import MAX_PER_HAND_LB, exceeds_per_hand_max

    for block in plan.get("blocks", []):
        for ex in block.get("exercises", []):
            w_lbs = ex.get("weight_lbs")
            if w_lbs and exceeds_per_hand_max(
                ex["name"], w_lbs / 2.20462, session_date or pacific_today()
            ):
                raise GateViolation(
                    f"{ex['name']!r} at {w_lbs} lb per hand is over Rob's {MAX_PER_HAND_LB:g} lb "
                    "one-hand maximum. Prescribe the weight in one hand.",
                    code="validate_per_hand_max",
                )

    # A 'rest' label exempts a plan from target_rpe, #23 and #26, so the label
    # has to be earned: no load and no stimulating effort. Otherwise a 42-set
    # RPE 10 session passed by calling itself rest.
    if rec.get("intensity") == "rest":
        from shc.training.volume import _STIMULATING_RPE

        for block in blocks:
            for ex in block.get("exercises", []):
                rpe_t = ex.get("rpe_target")
                if ex.get("weight_lbs") or (rpe_t is not None and rpe_t >= _STIMULATING_RPE):
                    raise GateViolation(
                        f"{ex['name']!r} is loaded or hard work in a plan labelled 'rest'. "
                        "A rest plan carries no load and no RPE "
                        f"{_STIMULATING_RPE:g}+ effort; label the plan's real intensity.",
                        code="validate_rest_label",
                    )

    # ── Session budget (#17): working-set cap + ~1h duration ──────────────────
    # The cap is the session size he finishes. As prose only, plans ran to 20 sets
    # against a 16 target and he logged about 13, dropping the emphasis lifts.
    # It applies to rest plans too: a real recovery plan never comes near it.
    from shc.training.mesocycle import SESSION_SET_TARGET

    working_sets = _count_working_sets(plan)
    if working_sets > SESSION_SET_TARGET:
        raise GateViolation(
            f"Plan prescribes {working_sets} working sets, over the "
            f"{SESSION_SET_TARGET}-set cap (the sets he finishes; a one-arm set "
            "counts in full). Cut maintenance work first; keep the emphasis lifts.",
            code="validate_set_cap",
        )
    est_min = rec.get("estimated_duration_min")
    if est_min is not None and not _is_number(est_min):
        raise ValueError(f"estimated_duration_min must be a number, got {est_min!r}")
    if est_min is not None and est_min > MAX_SESSION_MIN:
        raise GateViolation(
            f"estimated_duration_min={est_min} exceeds the "
            f"{MAX_SESSION_MIN}-min session window (~1h). Cut blocks or sets.",
            code="validate_duration_cap",
        )

    # Auto-regulation gate enforcement.
    if state is not None:
        gates = state.get("gates", {})
        order = INTENSITY_ORDER
        max_allowed = gates.get("max_intensity", "high")
        if rec["intensity"] not in order:
            raise ValueError(f"Invalid intensity: {rec['intensity']!r}")
        effective_max = max_allowed
        if override_reason and order.index(max_allowed) < len(order) - 1:
            # Loosen by exactly one tier — a deliberate, logged choice to train
            # through the fatigue/sleep-architecture signal, not a blank check.
            # gates itself is left unmodified: load_cap_pct and the e1RM ceiling
            # check below still read the TRUE max_intensity, so an overridden
            # rest day still gets rest-day load caps even though the session
            # itself is now permitted to happen.
            effective_max = order[order.index(max_allowed) + 1]
        if order.index(rec["intensity"]) > order.index(effective_max):
            raise GateViolation(
                f"Plan intensity {rec['intensity']!r} exceeds gate {max_allowed!r}"
                + (f" (override to {effective_max!r} insufficient)" if override_reason else "")
                + f". Reasons: {'; '.join(gates.get('reasons', [])) or 'see DailyState.gates'}",
                code="validate_intensity_gate",
            )

        # A session-level target_rpe is required on every non-rest, non-deload
        # plan (2026-07-23 remediation). Deload days keep their OWN existing
        # derive-from-per-exercise-rpe_target fallback below (a deliberately
        # tested, narrower mechanism) rather than being forced through this
        # general requirement. Without this, `recommendation.target_rpe` was
        # routinely omitted — the "target RPE ?" context line — which also
        # starved `plan_adherence.avg_rpe_target` and left `_rpe_drift_factor`
        # permanently inert for lack of paired rows.
        if (
            rec["intensity"] != "rest"
            and not gates.get("deload_required")
            and rec.get("target_rpe") is None
        ):
            raise ValueError(
                "recommendation.target_rpe is required — every non-rest plan must "
                "declare an explicit session target effort (see EFFORT_RPE_BAND) so "
                "adherence tracking and the RPE feedback loop have data to act on."
            )
        forbid = set(gates.get("forbid_muscle_groups", []))
        forbid_muscles = set(gates.get("forbid_muscles", []))
        # override_muscle_groups may name either a coarse group ("push") or a
        # fine-grained muscle ("chest") — a group entry also clears every
        # muscle mapped to it, so overriding "push" unlocks chest/front_delts/
        # side_delts/triceps in one line rather than requiring all four named.
        overridden = set(override_muscle_groups or [])
        overridden_muscles = set(overridden)
        for grp in ("push", "pull", "legs"):
            if grp in overridden:
                overridden_muscles |= {mu for mu, gg in MUSCLE_TO_GROUP.items() if gg == grp}
        if overridden and not (override_reason and override_reason.strip()):
            raise ValueError(
                "override_muscle_groups requires a non-empty override_reason — "
                "training through a recovery gate must be a recorded, justified choice."
            )
        if forbid or forbid_muscles:
            # #19: the pull gate (or a rest-gated posterior-chain muscle) forbids
            # ALL hip-hinge patterns, not just upper-body pull. muscle_group()
            # already routes most hinges to 'pull', but a hinge that classifies
            # elsewhere (e.g. a thrust the taxonomy reads as legs) must still be
            # blocked whenever the posterior chain is rest-gated — whether that
            # gate is carried by the "pull" group or by hamstrings/glutes/
            # lower_back individually now that rest is tracked per-muscle. This
            # is a genuine injury-pattern constraint, never overridable (#19's
            # existing contract) — it does not consult `overridden`.
            # lower_back maps to "core" in MUSCLE_TO_GROUP and is explicitly
            # excluded from forbid_muscles (core never rest-gates). It cannot
            # appear here; keeping it in the set would be dead code and
            # misleading documentation.
            hinge_blocked = "pull" in forbid or bool({"hamstrings", "glutes"} & forbid_muscles)
            for block in blocks:
                for ex in block.get("exercises", []):
                    name = ex.get("name", "")
                    g = muscle_group(name)
                    if g in forbid and g not in overridden:
                        raise GateViolation(
                            f"Exercise {name!r} targets {g}, which is "
                            f"forbidden today (gate: {sorted(forbid)}).",
                            code="validate_forbidden_group",
                        )
                    if forbid_muscles and conn is not None:
                        hit = (
                            set(_all_primary_muscles(conn, name)) & forbid_muscles
                        ) - overridden_muscles
                        if hit:
                            raise GateViolation(
                                f"Exercise {name!r} directly targets "
                                f"{sorted(hit)}, which "
                                f"{'is' if len(hit) == 1 else 'are'} rest-gated today: "
                                f"{'; '.join(gates.get('reasons', [])) or 'see DailyState.gates'}",
                                code="validate_rest_gated_muscle",
                            )
                    if hinge_blocked and _is_hinge(name):
                        raise GateViolation(
                            f"Exercise {name!r} is a hip-hinge pattern, forbidden "
                            "today because the posterior chain is rest-gated (pull group "
                            "or hamstrings/glutes/lower_back individually) — hip hinges "
                            "(deadlift / RDL / good morning / hip thrust) stay blocked.",
                            code="validate_hinge_gate",
                        )
        # Applies with or without a load, so a null weight can't dodge the day's cap.
        day_rpe_cap = rpe_cap_for(gates)
        for block in blocks:
            for ex in block.get("exercises", []):
                rpe_t = ex.get("rpe_target")
                if rpe_t is not None and rpe_t > day_rpe_cap:
                    raise GateViolation(
                        f"{ex['name']!r} targets RPE {rpe_t}, above today's effort cap of "
                        f"RPE {day_rpe_cap}.",
                        code="validate_rpe_cap",
                    )
                # Possible illness: easy aerobic work only, unless Rob confirms otherwise.
                if gates.get("z2_only") and not override_reason:
                    if ex.get("weight_lbs") or (rpe_t or 0) > _Z2_ONLY_MAX_RPE:
                        raise GateViolation(
                            f"{ex['name']!r} is loaded or hard, but today's signals allow Z2 only "
                            "(possible illness). Prescribe easy aerobic work, or pass "
                            "override_reason if Rob confirmed he is well.",
                            code="validate_z2_only",
                        )
        if gates.get("deload_required"):
            # Deload weeks must use moderate-or-lower intensity AND target_rpe <= the deload cap.
            # If the recommendation omits target_rpe, derive it from the highest
            # per-exercise rpe_target in the plan so a low-RPE plan isn't rejected
            # because the field was absent (would have defaulted to 10).
            if (rpe_val := rec.get("target_rpe")) is not None:
                target_rpe = rpe_val
            else:
                target_rpe = max(
                    (
                        ex.get("rpe_target", 0)
                        for block in blocks
                        for ex in block.get("exercises", [])
                    ),
                    default=0,
                )
            if order.index(rec["intensity"]) > order.index("moderate") or target_rpe > 7:
                raise GateViolation(
                    f"Deload required ({gates.get('deload_reason')}) but plan is "
                    f"{rec['intensity']} @ RPE {target_rpe} — must be ≤moderate @ RPE ≤7 (each exercise ≤{_DELOAD_RPE_CAP:g}).",
                    code="validate_deload",
                )

        # Per-exercise load ceiling: prescribed e1RM demand must not exceed
        # today's intensity cap. Stops the "hold the max weight, add reps"
        # pseudo-deload that demands a supramaximal effort.
        if e1rm_ceilings:
            cap = load_cap_pct(gates) / 100
            for block in blocks:
                for ex in block.get("exercises", []):
                    name = ex.get("name", "")
                    e1rm_kg = e1rm_ceilings.get(name)
                    w_lbs = ex.get("weight_lbs")
                    bounds = _rep_bounds(ex.get("reps"))
                    reps = bounds[1] if bounds else None  # HIGH end — worst-case demand
                    if not e1rm_kg:
                        # No e1RM on record → the ceiling can't be enforced for this
                        # lift. Skipping SILENTLY on a capped (deload/low/moderate)
                        # day is a fail-OPEN: the "hold the max, add reps" pseudo-
                        # deload sails through unchecked. We can't reject without a
                        # reference, but the project's "fail visibly" rule means we
                        # must surface it rather than pretend the lift was validated.
                        if w_lbs and reps and cap < 1.0:
                            note = (
                                f"load-cap UNVERIFIED for {name!r} ({w_lbs}lb×{reps}) on a "
                                f"{load_cap_pct(gates)}% cap day — no e1RM on record; "
                                "ceiling not enforced for this lift"
                            )
                            log.warning(note)
                            # Fail-visibly at the product surface too, not just the log —
                            # a skipped ceiling check on a capped day is the exact
                            # "hold the max, add reps" pseudo-deload the check exists to
                            # catch; Rob should see it, not just an operator reading logs.
                            plan.setdefault("validation_notes", []).append(note)
                        continue
                    if not w_lbs or not reps:
                        continue
                    # Both sides speak PER-HAND: e1rm_ceilings comes from
                    # e1rm_by_exercise (per-hand normalized) and the plan is told
                    # to emit weight_lbs per-hand for dumbbell/cable lifts. Do not
                    # re-halve here — the units already match.
                    # Cap demand reps at 12 to match the e1RM history formula
                    # (LEAST(reps,12)); without this a 15-rep set prescribed at the
                    # same load as the logged 15-rep best exceeds the ceiling. `reps`
                    # is the HIGH end of the prescribed range (e.g. "10-12" -> 12) —
                    # the ceiling must hold at the heaviest-implied rep count the
                    # athlete may actually execute, not just the low end of the range.
                    # Ceiling is derived from today's EFFORT cap, not from a
                    # fraction of e1RM at a fixed rep count. The old form had no
                    # RIR term and so fought the RPE model: on a moderate day it
                    # permitted at most ~RPE 5.6, below the threshold at which the
                    # volume model counts a set at all. See `rpe_cap_for`.
                    ceiling_kg = rpe_derived_ceiling_kg(e1rm_kg, reps, gates)
                    prescribed_kg = w_lbs / 2.20462
                    # 3% tolerance for rounding/load-increment realities.
                    if prescribed_kg > ceiling_kg * 1.03:
                        ceil_lbs = round(ceiling_kg * 2.20462, 1)
                        raise GateViolation(
                            f"{name!r} prescribed {w_lbs}lb×{reps} exceeds today's "
                            f"effort ceiling: at RPE {rpe_cap_for(gates)} (today's "
                            f"{gates.get('max_intensity')} cap) {reps} reps implies at most "
                            f"~{ceil_lbs}lb. Drop the weight or cut the reps — this is a "
                            "harder set than today allows.",
                            code="validate_effort_ceiling",
                        )

        # Load–RPE coherence (2026-07-23 remediation): the ceiling check above
        # bounds load from ABOVE; nothing bounded it against the DECLARED
        # effort, so an exercise's `rpe_target` was decorative — a plan could
        # label a set "RPE 8" while the weight×reps combo was really an
        # RPE 6 (3-4 RIR) load, and nothing caught the mismatch. This is the
        # other half of "make RPE dictate things": logged RPE sat at a
        # median of 7.0 for two months partly because prescribed load was
        # never checked against its own stated target.
        #
        # ENFORCED ON EVERY NON-REST, NON-DELOAD DAY (2026-07-26). This was
        # previously HIGH-days-only, and that scoping was correct at the time:
        # the old `load_cap_pct` ceiling had no RIR term, so on a capped day the
        # two checks were mathematically incompatible — a moderate day permitted
        # at most ~RPE 5.6, a low day permitted NO stimulating load at all, and
        # requiring both would have been unsatisfiable. That contradiction is
        # gone now that the ceiling is DERIVED from the day's effort cap
        # (`rpe_derived_ceiling_kg`): any target at or below the cap is
        # satisfiable by construction, so coherence can be enforced everywhere.
        #
        # This is the check that matters. It is what catches a plan labelled
        # "RPE 8" whose load is really an RPE 5 — which is exactly what shipped
        # on 2026-07-26 (Leg Extension 175x10 called RPE 8, against a 200x10
        # @RPE 8 logged three days earlier). Fixing the e1RM basis twice did not
        # catch that; only comparing the load to its own declared effort does.
        #
        # Tolerance is expressed in RPE points, not as a percentage of weight:
        # Epley is flat, so a 7.5% weight error is ~3.4 RPE points — a "tight"
        # weight tolerance is nearly toothless in effort terms, which is why the
        # original 175lb prescription would have passed the old form.
        _COHERENCE_TOLERANCE_RPE = 1.5
        if (
            e1rm_ceilings
            and gates.get("max_intensity") != "rest"
            and not gates.get("deload_required")
            # Pre-layoff e1RM overstates today, so a lighter load is the honest one.
            and not gates.get("reentry")
        ):
            for block in blocks:
                for ex in block.get("exercises", []):
                    name = ex.get("name", "")
                    e1rm_kg = e1rm_ceilings.get(name)
                    rpe_t = ex.get("rpe_target")
                    w_lbs = ex.get("weight_lbs")
                    bounds = _rep_bounds(ex.get("reps"))
                    # Use the LOW end of the rep range: at fewer reps the same
                    # weight is harder (closer to failure), so this gives the
                    # most conservative (highest) implied weight. A prescription
                    # calibrated to the low end of its rep range is valid at any
                    # count in that range; calibrating to the HIGH end (as the
                    # original check did) underestimates implied_kg for wide
                    # ranges and rejects loads that are perfectly appropriate.
                    reps = bounds[0] if bounds else None
                    if not e1rm_kg or not w_lbs or not reps or rpe_t is None:
                        continue
                    # RIR-adjusted Epley: e1RM = weight × (1 + (reps + RIR)/30),
                    # RIR = 10 − RPE. Solve for the weight this RPE/rep combo
                    # implies against the exercise's known e1RM.
                    # Invert RIR-adjusted Epley for the load actually prescribed:
                    # reps_to_failure = 30 * (e1RM/weight - 1); RIR = that - reps.
                    prescribed_kg = w_lbs / 2.20462
                    if prescribed_kg <= 0 or prescribed_kg >= e1rm_kg:
                        continue  # supramaximal is the ceiling check's business
                    reps_to_failure = 30.0 * (e1rm_kg / prescribed_kg - 1)
                    # Real reps, not the 12-rep cap: that cap protects e1RM from
                    # Epley's high-rep overestimate, but here it made a 20-rep set
                    # owe a 12-rep load.
                    implied_rpe = 10.0 - (reps_to_failure - reps)
                    # ONE-DIRECTIONAL: only reject a load too LIGHT for its label.
                    # That is the failure this check exists for — an rpe_target that
                    # is decorative, "RPE 8" on what is really an RPE 5 set. The
                    # opposite direction is legitimate and must stay legal: beating a
                    # stale e1RM is how a PR registers, and it necessarily implies an
                    # RPE above 10 (invariant 5). Too-heavy is already bounded by the
                    # effort-derived ceiling above, which caps every day at its own
                    # RPE, so nothing is unguarded by making this asymmetric.
                    if rpe_t - implied_rpe > _COHERENCE_TOLERANCE_RPE:
                        if conn is not None and _no_legal_notch_above(
                            conn, name, w_lbs, e1rm_kg, reps, rpe_t, gates, _COHERENCE_TOLERANCE_RPE
                        ):
                            continue
                        implied_kg = e1rm_kg / (1 + (reps + (10 - rpe_t)) / 30)
                        implied_lb = round(implied_kg * 2.20462, 1)
                        # Suggest a weight the implement can actually be set to,
                        # not a kg-conversion artifact ("use ~106.6lb"). Round UP:
                        # this check is one-directional (too LIGHT is the failure),
                        # so the lighter neighbouring notch could walk the fix
                        # straight back into the same rejection.
                        if conn is not None:
                            try:
                                from shc.training.loadable import build_grids

                                implied_lb = build_grids(conn).snap_up(name, implied_lb)
                            except Exception as exc:
                                log.debug("loadable snap unavailable for %r: %s", name, exc)
                        raise GateViolation(
                            f"{name!r} prescribed {w_lbs}lb×{reps} is labelled RPE {rpe_t} "
                            f"but implies RPE {implied_rpe:.1f} against today's e1RM "
                            f"(>{_COHERENCE_TOLERANCE_RPE} RPE off). For a real RPE {rpe_t} "
                            f"at {reps} reps use ~{implied_lb:g}lb, "
                            f"or raise the reps, or relabel rpe_target to "
                            f"{implied_rpe:.1f}.",
                            code="validate_rpe_coherence",
                        )

        # ── Data-backed checks (#18, #21, #22) — require a live connection ────
        # When conn is None these are skipped (schema/gate validation unchanged),
        # and the router handoff records that conn must be passed to enable them.
        if conn is not None:
            # #21: deterministic clinical/lab contraindication guard. A hard flag
            # caps volume/intensity; a plan exceeding the cap is rejected.
            cap_sets, cap_reason = _clinical_volume_cap(conn)
            if cap_reason is not None:
                if cap_sets == 0:
                    # Absolute contraindication: no loaded training at all.
                    if rec.get("intensity") != "rest":
                        raise GateViolation(
                            f"Clinical contraindication: {cap_reason}. Plan intensity "
                            f"{rec.get('intensity')!r} is not permitted — prescribe rest/recovery only.",
                            code="validate_clinical_absolute",
                        )
                else:
                    # Relative contraindication: reduced volume, no high intensity.
                    if rec.get("intensity") == "high":
                        raise GateViolation(
                            f"Clinical relative contraindication: {cap_reason}. "
                            "High-intensity work is not permitted today.",
                            code="validate_clinical_no_high",
                        )
                    if cap_sets is not None and _count_working_sets(plan) > cap_sets:
                        raise GateViolation(
                            f"Clinical relative contraindication: {cap_reason}. Plan has "
                            f"{_count_working_sets(plan)} working sets, over the cap of {cap_sets}.",
                            code="validate_clinical_set_cap",
                        )

            # Sports-science rep-range adherence: for a curated exercise, the
            # planned reps must fall within its evidence-based window (with a
            # small tolerance). Stops a lengthened isolation being run as a heavy
            # triple, or a loadable compound as a 25-rep burnout — each exercise
            # is selected FOR a rep range, and that range is part of the evidence.
            try:
                # Aggregate across multiple rows per exercise (different head/region
                # variants may have different windows) to get the widest evidence-
                # based range rather than a nondeterministic single-row pick.
                _sci_reps = {
                    r[0]: (r[1], r[2])
                    for r in conn.execute(
                        "SELECT exercise_name, MIN(rep_low) AS rep_low, MAX(rep_high) AS rep_high "
                        "FROM exercise_science GROUP BY exercise_name"
                    ).fetchall()
                }
            except Exception as _exc:  # noqa: BLE001 — evidence layer optional
                import logging as _log

                _log.getLogger(__name__).warning(
                    "exercise_science rep-range query failed — rep-window validator disabled: %s",
                    _exc,
                )
                _sci_reps = {}
            if _sci_reps:
                for block in blocks:
                    for ex in block.get("exercises", []):
                        band = _sci_reps.get(ex.get("name", ""))
                        bounds = _rep_bounds(ex.get("reps"))
                        if not band or not bounds:
                            continue
                        p_lo, p_hi = bounds
                        lo, hi = band
                        # ±2 low / +3 high tolerance for set-to-set and rounding.
                        # Check BOTH ends of the prescribed range against the
                        # evidence window — using only the range's low end (the
                        # old `_first_int` behavior) missed a high end that
                        # overshoots the window on its own, e.g. "10-12" against
                        # an 8-10 window.
                        if p_lo < lo - 2:
                            reps, direction = p_lo, "too heavy/low"
                        elif p_hi > hi + 3:
                            reps, direction = p_hi, "too light/high"
                        else:
                            continue
                        raise GateViolation(
                            f"{ex.get('name')!r} prescribed {reps} reps, outside its "
                            f"evidence-based {lo}–{hi} window ({direction}). Match the rep "
                            "range the exercise is selected for, or pick a better-fit movement.",
                            code="validate_rep_window",
                        )

            # #18 + #22 reuse the weekly engine prescription.
            rx = prescription
            if rx is None:
                try:
                    from shc.training.autoregulation import weekly_prescription

                    rx = weekly_prescription(conn, daily_state=state, planning_date=session_date)
                except Exception as exc:
                    log.debug("validate_plan: prescription unavailable (#18/#22): %s", exc)
                    rx = None

            if rx is not None:
                # #22: re-check that the planned per-muscle sets do not exceed the
                # engine's HELD/DAMPENED target. protein_gate / rpe_drift hold or
                # dampen weekly volume by lowering target_sets; if the LLM inflated
                # a single session past that per-muscle target, reject it. A 1-set
                # tolerance absorbs rounding.
                #
                # The cap counts DIRECT (primary-role) sets only, at every target
                # value. `target_sets` is derived from a FLOOR (MEV, or MV for the
                # maintain tier) — autoregulation._direct_floor and volume.py both
                # state the rule: floors are judged on direct sets, ceilings on the
                # credited total. Counting secondary credit against a floor-derived
                # number turns it into a ceiling it was never meant to be, and the
                # muscle then gets locked out of the very work the engine asked for:
                # at the vault's 1:1 synergist credit a 2-set chest press consumes
                # triceps' entire MV=2 allowance, so the direct triceps sets become
                # unpostable. Measured 2026-09-04: side_delts, rear_delts, traps,
                # mid_back and triceps each sat at 0.0 actual sets with 20-27 days
                # since any direct exposure, while every week's prescription duly
                # asked for 2. The engine was asking and the validator was refusing.
                #
                # The cap still binds on what it is meant to catch — a session that
                # directly inflates a held muscle past its target — because direct
                # sets are exactly what "inflating a muscle's volume" means. This
                # generalises the rule the target==0 branch already applied ("don't
                # block squats because hamstrings are secondary") to every target.
                # `planned` (credited total) is still used by the emphasis
                # absence check below, which asks "was this muscle trained at
                # all" — a question secondary credit does answer.
                planned = _planned_sets_by_muscle(conn, plan)
                planned_primary = _planned_primary_sets_by_muscle(conn, plan)
                for m in rx.muscles:
                    effective_got = planned_primary.get(m.muscle, 0.0)
                    if effective_got > m.target_sets + 1.0:
                        raise GateViolation(
                            f"Planned {effective_got:.1f} DIRECT sets for {m.muscle} exceeds the "
                            f"engine's {m.action.upper()} target of {m.target_sets} "
                            f"(reason: {m.reason}). The weekly volume was held/dampened — "
                            "do not inflate it in a single session.",
                            code="validate_muscle_target_cap",
                        )

                # #18: validate the session against the engine's recommended split.
                # The split assigns muscles to Tue–Fri days; a session that loads a
                # muscle the engine did not place on ANY day this week (and that
                # isn't an emphasis muscle) is off-program. Only fires when the
                # split is populated AND the plan loads a clearly off-split muscle.
                split_muscles: set[str] = {
                    e["muscle"] for sess in rx.session_split for e in sess.get("muscles", [])
                }
                if split_muscles:
                    emphasis = {m.muscle for m in rx.muscles if m.emphasis}
                    allowed_muscles = split_muscles | emphasis
                    # PRIMARY-role sets only: this check asks what the session
                    # deliberately trains, not what it costs. Secondary credit
                    # moved to the vault's 1:1, so a single three-set compound
                    # now spills 3.0 into each synergist — on the credited view
                    # every legal plan would read as loading half a dozen
                    # off-split muscles. Spillover is not programming.
                    off_split = sorted(
                        mus
                        for mus, sets in _planned_primary_sets_by_muscle(conn, plan).items()
                        if sets >= 2.0 and mus not in allowed_muscles
                    )
                    if off_split:
                        raise GateViolation(
                            f"Session loads {off_split} with ≥2 sets, but the engine's "
                            "recommended split did not program "
                            f"{'them' if len(off_split) > 1 else 'it'} this week "
                            f"(split covers: {sorted(allowed_muscles)}). Build the session "
                            "from the prescribed split.",
                            code="validate_off_split",
                        )

                # #23: the LOWER bound — #22's symmetric partner. Every other
                # enforced check here is an upper bound ("don't exceed X"), so a
                # plan could drop a stated priority to ZERO and validate clean:
                # absence read identically to a deliberate choice. Invariant 10
                # says under-training is reachable only by explicit, stated
                # intent — never by absence, typo, or inference.
                #
                # Deliberately NARROW, because the weekly demand is genuinely
                # unsatisfiable in one session (see Prescription.capacity):
                # requiring coverage of every ADD muscle would reject nearly
                # every real plan, and forcing menu variety was considered and
                # rejected on 2026-07-26. This fires only when the session is
                # already training the muscle's own push/pull/legs group and
                # skipped the emphasis muscle inside it.
                emphasis_add = [m for m in rx.muscles if m.emphasis and m.action == "add"]
                skip_lower_bound = (
                    rec["intensity"] == "rest"
                    or bool(gates.get("deload_required"))
                    # An override IS the stated intent invariant 10 requires.
                    # This is a volume-programming opinion, not a tissue-recovery
                    # or medical constraint, so it sits in the same discretionary
                    # class as max_intensity, which override_reason already loosens.
                    or bool(override_reason and override_reason.strip())
                )
                if emphasis_add and not skip_lower_bound:
                    # "Is this a session for that group?" is answered on
                    # PRIMARY-credited sets at MEANINGFUL_DOSE_SETS — invariant
                    # 8's own constant and basis, mirrored: a sub-meaningful dose
                    # never locks a muscle out, so it must not obligate one
                    # either. Secondary spill would make a push day read as a
                    # pull day and fire on an accessory's shadow.
                    group_sets: dict[str, float] = {}
                    for mus, sets in planned_primary.items():
                        grp = MUSCLE_TO_GROUP.get(mus)
                        if grp:
                            group_sets[grp] = group_sets.get(grp, 0.0) + sets
                    for m in emphasis_add:
                        group = MUSCLE_TO_GROUP.get(m.muscle)
                        if (
                            # Ungrouped muscles (forearms) have no "is this that
                            # kind of session" signal — no group, no check.
                            group is None
                            # Gated today: the skip is the gate's decision.
                            or group in forbid
                            or m.muscle in forbid_muscles
                            # The split never placed it this week (target 0).
                            or m.muscle not in split_muscles
                            # Trained at all, in the engine's own volume unit —
                            # secondary credit is thin but it is not absence,
                            # and this check is about absence only.
                            or planned.get(m.muscle, 0.0) > 0
                            # The session isn't a session for this group: an
                            # upper day owes nothing to glutes.
                            or group_sets.get(group, 0.0) < MEANINGFUL_DOSE_SETS
                        ):
                            continue
                        raise GateViolation(
                            f"{m.muscle} is an EMPHASIS muscle with an ADD prescription "
                            f"(target {m.target_sets} sets/wk, currently "
                            f"{m.current_sets:.1f}; reason: {m.reason}), it is not gated "
                            f"today, and this session is a {group} session "
                            f"({group_sets[group]:.0f} primary-credited {group} sets) — "
                            f"but gives {m.muscle} ZERO. A stated priority is not "
                            "skippable by omission: program at least one direct set, or "
                            "pass an explicit override_reason to record the decision to "
                            "skip it.",
                            code="validate_emphasis_absence",
                        )

    # #26: session design. The weekly engine sets the dose; this sets the session.
    if (
        session_date is not None
        and conn is not None
        and state is not None
        and rec["intensity"] != "rest"
    ):
        from shc.training.mesocycle import active_mesocycle
        from shc.training.session_design import check_session, scheduled_session

        _gates = state.get("gates", {})
        _meso = active_mesocycle(conn, session_date)
        sched = scheduled_session(conn, _gates, session_date, _meso.started_on if _meso else None)
        if sched is not None:
            problem = check_session(conn, plan, sched, _rep_bounds, override_reason)
            if problem:
                raise GateViolation(problem, code="validate_session_design")
    return True


# ── Persistence ────────────────────────────────────────────────────────────────


def _floor_loggable_rpe(plan: dict[str, Any]) -> None:
    """Raise sub-6 RPE targets to 6 on loaded lifts, in place.

    Hevy's RPE picker floors at 6, so a target below it (e.g. a deload set
    at RPE 5) can never be logged or autoregulated against. Cardio/bodyweight
    work (no ``weight_lbs``) is left alone — it isn't RPE-logged in Hevy.
    """
    floor = 6
    for block in plan.get("blocks", []):
        for ex in block.get("exercises", []):
            w = ex.get("weight_lbs")
            rpe = ex.get("rpe_target")
            if w is not None and w > 0 and rpe is not None and rpe < floor:
                ex["rpe_target"] = floor
    rec = plan.get("recommendation", {})
    if isinstance(rec.get("target_rpe"), (int, float)) and rec["target_rpe"] < floor:
        rec["target_rpe"] = floor


async def save_plan(
    plan: dict[str, Any],
    source: str = "claude",
    target_date: date | None = None,
    decision: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist a validated plan for the target date (defaults to today).

    Returns the accepted revision (``revision``, ``plan_hash``, ``created``).
    """
    _floor_loggable_rpe(plan)
    today = (target_date or pacific_today()).isoformat()
    async with write_ctx() as conn:
        conn.execute(
            """
            INSERT INTO workout_plans (date, plan_json, source, created_at)
            VALUES ($date, $json, $src, now())
            ON CONFLICT (date) DO UPDATE SET
                plan_json = EXCLUDED.plan_json,
                source = EXCLUDED.source,
                created_at = EXCLUDED.created_at
            """,
            {"date": today, "json": json.dumps(plan), "src": source},
        )
        from shc.training.execution import record_revision
        from shc.training.objective import OBJECTIVE_VERSION

        rev = record_revision(
            conn,
            date.fromisoformat(today),
            plan,
            source=source,
            objective_version=OBJECTIVE_VERSION,
            decision=decision,
        )
    log.info("Saved workout plan for %s (source=%s)", today, source)
    return rev


def load_plan(target_date: str | None = None) -> dict[str, Any] | None:
    """Load the stored plan for a given date (defaults to today).

    Returns:
        Plan dict or None if no plan exists for that date.
    """
    d = target_date or pacific_today().isoformat()
    conn = get_read_conn()
    try:
        row = conn.execute(
            "SELECT plan_json FROM workout_plans WHERE date = $d", {"d": d}
        ).fetchone()
    finally:
        conn.close()
    return json.loads(row[0]) if row else None


def build_midday_context(conn) -> str:
    """Build the prompt for Claude to generate a midday session recommendation.

    Reads today's DailyState and morning workout (if any) to determine whether
    lunch should be a workout (accessory lift, Z2 cardio, conditioning) or
    recovery (leg bags, sauna, hot tub). Returns a self-contained prompt string.
    """
    from shc.ai.briefing import build_clinical_context

    today = date.today()
    state = compute_daily_state(conn)
    rec = state["recovery"]
    load = state["training_load"]
    chk = state["checkin"]
    gates = state["gates"]

    # Did Rob already lift this morning?
    morning_row = conn.execute(
        """
        SELECT w.started_at, STRING_AGG(DISTINCT ws.exercise, ', ') AS exercises,
               COUNT(*) AS sets, AVG(ws.rpe) AS avg_rpe
        FROM workout_sets ws
        JOIN workouts w ON w.id = ws.workout_id
        WHERE w.started_at::DATE = current_date
          AND w.source = 'hevy'
          AND ws.is_warmup = FALSE
        GROUP BY w.started_at
        ORDER BY w.started_at DESC
        LIMIT 1
        """
    ).fetchone()

    # Cardio logged today (Apple Health)?
    cardio_row = conn.execute(
        "SELECT modality, duration_min, avg_hr FROM cardio_sessions WHERE date = current_date LIMIT 1"
    ).fetchone()

    lines: list[str] = [
        f"MIDDAY SESSION RECOMMENDATION — {today.isoformat()} (day of week: {today.strftime('%A')})\n"
    ]

    clinical = build_clinical_context(conn)
    if clinical:
        lines.append(clinical + "\n")

    lines.append("## AVAILABLE NIKE LUNCH-HOUR FACILITIES (60 min window)")
    lines.append("- Sauna")
    lines.append("- Hot tub")
    lines.append("- Leg bags / compression boots")
    lines.append("(No cold plunge or gym/court access at this location)\n")

    lines.append("## MIDDAY SESSION OPTIONS (all valid — choose the best fit)")
    lines.append(
        "- Accessory lift: 8–10 working sets targeting a DIFFERENT muscle group from this morning"
    )
    lines.append(
        "  (e.g. AM push → noon pull accessories; AM legs → noon upper body; AM pull → noon arms/shoulders)"
    )
    lines.append(
        "  Only valid when: ACWR ≤ 1.3, recovery GREEN, no deload, ≥4h since morning session."
    )
    lines.append(
        "  Rob logs this in Hevy himself — prescribe exact exercises, sets, reps, RPE targets."
    )
    lines.append("- Recovery: sauna, hot tub, leg bags (compression) — any combination")
    lines.append("- Zone 2 cardio (bike, treadmill, elliptical) — low HR, fat-burning base")
    lines.append("- Conditioning / HIIT — metabolic, body-comp push")
    lines.append("- Mobility / yoga / active stretching\n")

    lines.append("## THIS MORNING'S SESSION")
    if morning_row:
        started = morning_row[0]
        exercises_str = morning_row[1] or ""
        exercises_preview = exercises_str[:120]
        avg_rpe = morning_row[3]
        rpe_str = f" @avg RPE {avg_rpe:.1f}" if avg_rpe else ""
        # Derive muscle groups from exercise names using the Python helper.
        ex_names = [e.strip() for e in exercises_str.split(",") if e.strip()]
        groups = sorted({muscle_group(e) for e in ex_names} - {None})  # type: ignore[misc]
        groups_str = ", ".join(groups) if groups else "mixed"
        lines.append(f"- Lifted this morning ({started}): {morning_row[2]} sets{rpe_str}")
        lines.append(f"- Muscle groups trained: {groups_str}")
        lines.append(f"- Exercises: {exercises_preview}")
        lines.append(
            "→ This is a 2-a-day. A second lift is on the table if recovery is GREEN and ACWR ≤ 1.3 "
            "— target a DIFFERENT muscle group. Otherwise use recovery modalities."
        )
    elif cardio_row:
        lines.append(
            f"- Cardio this morning: {cardio_row[0]}, {cardio_row[1]} min, avg HR {cardio_row[2]}"
        )
    else:
        lines.append("- No workout logged yet today — midday could be the primary session.")

    lines.append("\n## RECOVERY STATE")
    if rec["score"] is not None:
        tier = "GREEN" if rec["score"] >= 67 else ("YELLOW" if rec["score"] >= 34 else "RED")
        lines.append(f"- WHOOP recovery: {rec['score']:.0f} ({tier})")
    if rec["hrv_sigma"] is not None:
        lines.append(f"- HRV: {rec['hrv_ms']:.1f}ms ({rec['hrv_sigma']:+.2f}σ vs 28d baseline)")
    if load["acwr"] is not None:
        zone = "SAFE" if 0.8 <= load["acwr"] <= 1.3 else ("⚠ HIGH" if load["acwr"] > 1.3 else "LOW")
        lines.append(f"- ACWR: {load['acwr']} ({zone})")
        if load["acwr"] > 1.5:
            lines.append("  → ACWR > 1.5: NO additional workout load. Recovery only.")
        elif load["acwr"] > 1.3:
            lines.append("  → ACWR > 1.3: Keep midday session light — active recovery or Z2 only.")

    chk_parts: list[str] = []
    if chk.get("soreness_overall") is not None:
        chk_parts.append(f"soreness {chk['soreness_overall']}/10")
    if chk.get("energy_level") is not None:
        chk_parts.append(f"energy {chk['energy_level']}/10")
    if chk_parts:
        lines.append(f"- Check-in: {' · '.join(chk_parts)}")

    sore_map = chk.get("muscle_soreness") or {}
    if sore_map:
        sore_parts = [f"{k.replace('_', ' ')}" for k, v in sore_map.items() if (v or 0) >= 2]
        if sore_parts:
            lines.append(f"- Significant soreness: {', '.join(sore_parts)}")

    lines.append("\n## AUTO-REGULATION GATES")
    lines.append(f"- Max intensity gate: {gates['max_intensity'].upper()}")
    if gates.get("deload_required"):
        lines.append(f"- DELOAD WEEK: {gates.get('deload_reason')} — keep midday light/recovery")
    for r in gates.get("reasons") or []:
        lines.append(f"  · {r}")

    lines.append("\n## TRAINING MANDATE")
    from shc.training.autoregulation import load_training_phase

    cutting = load_training_phase(conn) == "cut"
    emphasis = _emphasis_names(conn)
    lines.append("This is not a wellness routine. The midday session is a CORE training block,")
    lines.append("not a bonus.")
    lines.append("")
    if cutting:
        lines.append("Phase: FAT LOSS, keep muscle. Volume caps at MAV; main-lift strength is the")
        lines.append(f"retention signal; {emphasis} are the emphasis muscles. Weekly target: at")
        lines.append(f"least {CUT_CARDIO_TARGET_MIN_WK} min easy low-impact NON-COURT cardio")
        lines.append("(pickleball does not count), one hard finisher max.")
        lines.extend(_cut_tracking_lines(conn, today))
    else:
        lines.append("Primary goal: build muscle — drive per-muscle volume through MEV→MAV→MRV,")
        lines.append(f"with {emphasis} prioritized as emphasis muscles. Body-comp: strict")
        lines.append("recomp at maintenance (build muscle, lean out concurrently).")
    lines.append("")
    lines.append(
        "DEFAULT TO WORK. Recovery is prescribed when the body signals it (ACWR, HRV, gates)."
    )
    lines.append(
        "When those signals are clear, it is prescribed aggressively — thermal + compression is"
    )
    lines.append("not passive rest, it is active recovery that accelerates adaptation.")
    lines.append(
        "When signals are green, a real training stimulus is REQUIRED. A walk and a stretch"
    )
    lines.append("on a green-light day is a missed adaptation window and a failure of this system.")
    lines.append("")
    lines.append("Specific midday contributions:")
    if cutting:
        lines.append(
            "- Easy low-impact cardio: the highest-value midday option this phase while the"
        )
        lines.append("  CUT TRACKING above shows the week short of target. This is a workday")
        lines.append("  lunch slot: 30 min walk/incline walk/bike, no shower-level sweat needed,")
        lines.append("  and never one that pre-fatigues the next lift.")
    lines.append("- 2-a-day accessory lift: add direct volume to an emphasis muscle")
    lines.append(f"  ({emphasis}) or any muscle below MAV for the week.")
    lines.append(
        "- Easy aerobic cardio: use conversational pace and perceived effort; do not invent a bpm target."
    )
    if state["readiness"].get("beta_blocker_adjusted"):
        lines.append(
            "- Beta-blocker taken today: HR response is altered. Use talk-test/perceived effort "
            "or an individually established clinician-guided target, not a fixed bpm shift."
        )
    lines.append(
        "- Conditioning/HIIT: work capacity and conditioning — keep it from cutting into lifting recovery"
    )
    lines.append("- Recovery (when gated): maximizes adaptation from the morning session and")
    lines.append("  ensures the next session quality is high — not a rest day, a prep day")
    lines.append(
        "Pickleball is logged load only — Rob handles court skills himself; never program drills.\n"
    )

    lines.append("## OUTPUT — POST THIS JSON TO http://127.0.0.1:8000/api/midday/session")
    lines.append("""```json
{
  "session_type": "workout | recovery | mixed",
  "title": "<8–12 word title>",
  "duration_min": 60,
  "intensity": "high | moderate | low | passive",
  "activities": [
    {"name": "<activity>", "kind": "strength | cardio | mobility | recovery", "duration_min": <n>, "notes": "<execution cues, targets, why>"}
  ],
  "rationale": "<2-3 sentences: why this today, referencing morning session + recovery state>",
  "performance_goal": "<1 sentence: how this advances the muscle-building goal>"
}
```""")
    lines.append("")
    lines.append("Rules:")
    lines.append(
        "- Server enforces today's DailyState gates, clinical restrictions, and activity kinds. "
        "Never label exercise as passive recovery. Activity minutes must fit duration_min (≤60)."
    )
    lines.append(
        "- Strength requires a top-level strength_plan using the full /api/workout/plan plan "
        "schema (see /api/workout/context), with matching intensity. All load, muscle, volume, "
        "and citation validators apply. Notes alone cannot prescribe lifting."
    )
    lines.append(
        f"- Canonical readiness: {state['readiness']['tier']}; accessory lifting requires GREEN, "
        "known ACWR ≤1.3, no deload, and ≥4 hours since the earlier lift. "
        "The WHOOP score alone does not clear lifting."
    )
    lines.append("- Total activity duration_min must sum to ≤ 60 (leave 5 min for transition).")
    lines.append(
        "- Accessory lift (2-a-day strength): ONLY valid when today's gates allow HIGH AND recovery GREEN AND no deload."
    )
    lines.append("  Must target a different muscle group than this morning. Cap at 8–10 work sets.")
    lines.append(
        "  For lift activities, use notes to prescribe: exercise, sets × reps, weight/RPE target."
    )
    lines.append("  Rob logs these in Hevy — use exact Hevy exercise names where possible.")
    lines.append(
        "- If today's gates cap intensity at LOW: session_type must be 'recovery' or 'mixed', "
        "intensity ≤ 'low'. No lifting."
    )
    lines.append(
        "- Never prescribe recovery when a lift or workout is the right call — push the build."
    )
    lines.append("- POST the JSON to the endpoint above. No other output needed.")

    return "\n".join(lines)


def load_latest_plan() -> tuple[dict[str, Any], str] | None:
    """Load the most recent stored plan regardless of date.

    Returns:
        (plan_dict, plan_date_iso) or None if the table is empty.
    """
    conn = get_read_conn()
    try:
        row = conn.execute(
            "SELECT plan_json, date FROM workout_plans ORDER BY date DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    return json.loads(row[0]), str(row[1])


def routine_status(conn) -> dict[str, Any]:
    """Report what the unattended coach routine still owes: a plan, a grade, or nothing.

    A plan is due only on the morning it is for, once today's recovery has landed,
    so it is never built on the previous night's readiness. A grade is due for the
    latest session while it is at most a day old.
    """
    today = pacific_today()
    planning_date = today + timedelta(days=1) if _workout_logged_today(conn, today) else today
    plan_loaded = bool(
        conn.execute("SELECT 1 FROM workout_plans WHERE date = ?", [planning_date]).fetchone()
    )
    recovery_today = bool(
        conn.execute(
            "SELECT 1 FROM recovery WHERE date = ? AND score IS NOT NULL", [today]
        ).fetchone()
    )
    if plan_loaded:
        plan_hold = "plan already loaded"
    elif planning_date != today:
        plan_hold = "already trained today; tomorrow's plan waits for tomorrow's recovery"
    elif not recovery_today:
        plan_hold = "waiting on today's WHOOP recovery"
    else:
        plan_hold = None

    session = conn.execute(
        """
        SELECT w.id, w.started_at::DATE, r.workout_id IS NOT NULL
        FROM workouts w
        LEFT JOIN workout_retrospectives r ON r.workout_id = w.id
        WHERE EXISTS (
            SELECT 1 FROM workout_sets ws WHERE ws.workout_id = w.id AND NOT ws.is_warmup
        )
        ORDER BY w.started_at DESC
        LIMIT 1
        """
    ).fetchone()
    grade_due = bool(session and not session[2] and (today - session[1]).days <= 1)
    return {
        "today": today.isoformat(),
        "planning_date": planning_date.isoformat(),
        "plan_due": plan_hold is None,
        "plan_hold": plan_hold,
        "grade_due": grade_due,
        "workout_id": session[0] if session else None,
        "session_date": session[1].isoformat() if session else None,
    }


def plan_execution_status(conn, plan_date: str) -> dict[str, Any] | None:
    """Report whether the plan stored for ``plan_date`` has already been trained.

    Adherence linking runs nightly (`scheduler.jobs._recompute_adherence`), so a
    plan executed this morning stays unlinked until ~4am tomorrow. The plan card
    read path needs the answer live, otherwise a completed session keeps rendering
    as today's action and its now-stale loads read as a deload against the heavier
    weights actually lifted.

    Executed means: a session on the plan's own date that started AFTER the plan
    was created and logged at least one working set. The started-after test is
    what distinguishes "the plan was executed" from "the plan was regenerated
    after a session". The working-set requirement dodges the WHOOP shadow row —
    WHOOP mirrors every Hevy lift as its own zero-set workout — and means a
    cardio-only day never marks a lifting plan complete.

    Returns:
        Status dict, or None when no plan is stored for ``plan_date``.
    """
    row = conn.execute(
        "SELECT plan_json, created_at FROM workout_plans WHERE date = $d",
        {"d": plan_date},
    ).fetchone()
    if not row:
        return None
    created_at = row[1]
    try:
        plan = json.loads(row[0])
    except (json.JSONDecodeError, TypeError):
        plan = {}
    prescribed_sets = sum(
        int(ex.get("sets", 0) or 0)
        for block in plan.get("blocks", [])
        for ex in block.get("exercises", [])
    )

    status: dict[str, Any] = {
        "plan_date": plan_date,
        "plan_created_at": created_at.isoformat() if created_at else None,
        "executed": False,
        "workout_id": None,
        "started_at": None,
        "ended_at": None,
        "sets_done": 0,
        "prescribed_sets": prescribed_sets,
        "completion_pct": None,
        "avg_rpe": None,
        "exercises": [],
    }
    if created_at is None:
        return status

    # Ordered by sets_done for the same reason the nightly job is: the WHOOP
    # mirror row starts a second later and would otherwise win a started_at sort.
    actual = conn.execute(
        """
        SELECT
            w.id,
            w.started_at,
            w.ended_at,
            COUNT(*) FILTER (WHERE NOT ws.is_warmup) AS sets_done,
            AVG(ws.rpe) FILTER (WHERE NOT ws.is_warmup AND ws.rpe IS NOT NULL) AS avg_rpe,
            LIST(DISTINCT ws.exercise) FILTER (WHERE NOT ws.is_warmup) AS exercises
        FROM workouts w
        JOIN workout_sets ws ON ws.workout_id = w.id
        WHERE w.started_at::DATE = $d AND w.started_at > $created
        GROUP BY w.id, w.started_at, w.ended_at
        HAVING COUNT(*) FILTER (WHERE NOT ws.is_warmup) > 0
        ORDER BY sets_done DESC, w.started_at DESC
        LIMIT 1
        """,
        {"d": plan_date, "created": created_at},
    ).fetchone()
    if not actual:
        return status

    sets_done = int(actual[3] or 0)
    status.update(
        executed=True,
        workout_id=str(actual[0]),
        started_at=actual[1].isoformat() if actual[1] else None,
        ended_at=actual[2].isoformat() if actual[2] else None,
        sets_done=sets_done,
        completion_pct=(
            round(sets_done / prescribed_sets * 100, 1) if prescribed_sets > 0 else None
        ),
        avg_rpe=round(float(actual[4]), 1) if actual[4] is not None else None,
        exercises=sorted(actual[5] or []),
    )
    return status


def plan_execution(plan_date: str) -> dict[str, Any] | None:
    """`plan_execution_status` against a fresh read connection."""
    conn = get_read_conn()
    try:
        return plan_execution_status(conn, plan_date)
    finally:
        conn.close()
