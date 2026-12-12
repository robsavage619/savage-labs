"""Training / mesocycle API endpoints.

GET  /api/training/mesocycle          → current mesocycle state + volume summary
GET  /api/training/progression        → per-exercise scores for recent exercises
POST /api/training/mesocycle/advance  → transition active → deloading → completed + new
POST /api/training/scores/recompute   → recompute all exercise scores for this week
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, timedelta
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx
from shc.training.mesocycle import (
    advance_mesocycle,
    compute_all_scores,
    ensure_active_mesocycle,
    mesocycle_context_block,
    score_exercise,
    volume_targets,
    weekly_e1rm,
)
from shc.training.self_learning import (
    detect_accuracy_degradation,
    fit_all,
    prescription_accuracy,
    read_accuracy_history,
    read_acwr_bands,
    read_deload_calibration,
    read_signal_quality_cache,
)

router = APIRouter(tags=["training"])
log = logging.getLogger(__name__)


class AdvanceRequest(BaseModel):
    trigger: str = "manual"  # 'scheduled' | 'hrv_drop' | 'volume_cap' | 'manual'


@router.get("/training/mesocycle")
async def get_mesocycle() -> dict[str, Any]:
    conn = get_read_conn()
    try:
        state = ensure_active_mesocycle(conn)
        targets = volume_targets(conn, state.id)
        return {
            "id": state.id,
            "started_on": state.started_on.isoformat(),
            "planned_weeks": state.planned_weeks,
            "status": state.status,
            "week_number": state.week_number,
            "weeks_remaining": state.weeks_remaining,
            "is_deload_week": state.is_deload_week,
            "deload_trigger": state.deload_trigger,
            "notes": state.notes,
            "volume_targets": {
                mg: {"mev": t.mev, "mav": t.mav, "mrv": t.mrv} for mg, t in targets.items()
            },
        }
    finally:
        conn.close()


@router.get("/training/load-curve")
async def get_load_curve(days: int = 90) -> dict[str, Any]:
    """Banister fitness-fatigue model over the last N days.

    Returns per-day composite_load + CTL (42d EWMA, fitness), ATL (7d EWMA,
    fatigue), and TSB = CTL - ATL (form). Positive TSB = fresh, negative TSB
    = fatigued. Window of -10 to +5 is typical race-ready zone.
    """
    import math

    days = max(28, min(days, 365))
    conn = get_read_conn()
    try:
        # Pull a 60d warm-up so EWMAs at the start of the visible window are
        # initialised against real history, not zero.
        start = date.today() - timedelta(days=days + 60)
        rows = conn.execute(
            "SELECT date, COALESCE(composite_load, 0) "
            "FROM v_daily_load WHERE date >= ? ORDER BY date",
            [start.isoformat()],
        ).fetchall()
        if not rows:
            return {"as_of": date.today().isoformat(), "points": []}

        # Fill missing dates with 0 load so EWMAs decay correctly on rest days.
        by_date = {str(r[0]): float(r[1] or 0) for r in rows}
        first_date = date.fromisoformat(min(by_date.keys()))
        last_date = date.today()
        full: list[tuple[date, float]] = []
        d = first_date
        while d <= last_date:
            full.append((d, by_date.get(d.isoformat(), 0.0)))
            d = d + timedelta(days=1)

        # Banister EWMA: x_t = x_{t-1} * exp(-1/tau) + load_t * (1 - exp(-1/tau))
        ctl_tau, atl_tau = 42.0, 7.0
        ctl_decay = math.exp(-1.0 / ctl_tau)
        atl_decay = math.exp(-1.0 / atl_tau)
        ctl, atl = 0.0, 0.0
        points: list[dict[str, Any]] = []
        cutoff = last_date - timedelta(days=days)
        for d, load in full:
            ctl = ctl * ctl_decay + load * (1 - ctl_decay)
            atl = atl * atl_decay + load * (1 - atl_decay)
            if d >= cutoff:
                points.append(
                    {
                        "date": d.isoformat(),
                        "load": round(load, 2),
                        "ctl": round(ctl, 2),
                        "atl": round(atl, 2),
                        "tsb": round(ctl - atl, 2),
                    }
                )

        latest = points[-1] if points else None
        return {
            "as_of": last_date.isoformat(),
            "points": points,
            "today": latest,
            "tau": {"ctl_days": int(ctl_tau), "atl_days": int(atl_tau)},
        }
    finally:
        conn.close()


@router.get("/training/progression/all")
async def get_progression_all(weeks: int = 8) -> dict[str, Any]:
    """All-exercises e1RM + trend scores — used by goal scorecard.

    Same logic as get_progression but at a distinct path to avoid shadowing
    the dashboard.py per-exercise progression route.
    """
    conn = get_read_conn()
    try:
        cutoff = date.today() - timedelta(weeks=weeks)
        exercises = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT exercise
                FROM workout_sets_dedup
                WHERE started_at::DATE >= ?
                  AND weight_kg > 0 AND reps > 0
                ORDER BY exercise
                """,
                [cutoff],
            ).fetchall()
        ]
        results: list[dict[str, Any]] = []
        for ex in exercises:
            ps = score_exercise(conn, ex)
            if ps is None:
                history = weekly_e1rm(conn, ex, n_weeks=weeks)
                if history:
                    latest = history[-1]
                    results.append(
                        {
                            "exercise": ex,
                            "e1rm_lbs": round(latest.e1rm_kg * 2.20462),
                            "work_sets": latest.work_sets,
                            "perf_score": None,
                            "trend": None,
                            "recommendation": "insufficient history",
                        }
                    )
            else:
                results.append(
                    {
                        "exercise": ps.exercise,
                        "e1rm_lbs": round(ps.e1rm_lbs),
                        "work_sets": ps.work_sets,
                        "perf_score": ps.perf_score,
                        "trend": ps.trend,
                        "recommendation": ps.recommendation,
                    }
                )
        return {"exercises": results, "as_of": date.today().isoformat()}
    finally:
        conn.close()


@router.get("/training/progression")
async def get_progression(weeks: int = 4) -> dict[str, Any]:
    conn = get_read_conn()
    try:
        cutoff = date.today() - timedelta(weeks=weeks)
        exercises = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT exercise_name
                FROM workout_sets_dedup
                WHERE started_at::DATE >= ?
                  AND weight_kg > 0 AND reps > 0
                ORDER BY exercise_name
                """,
                [cutoff],
            ).fetchall()
        ]

        results: list[dict[str, Any]] = []
        for ex in exercises:
            ps = score_exercise(conn, ex)
            if ps is None:
                history = weekly_e1rm(conn, ex, n_weeks=weeks)
                if history:
                    latest = history[-1]
                    results.append(
                        {
                            "exercise": ex,
                            "e1rm_lbs": round(latest.e1rm_kg * 2.20462),
                            "work_sets": latest.work_sets,
                            "perf_score": None,
                            "trend": None,
                            "recommendation": "insufficient history",
                        }
                    )
            else:
                results.append(
                    {
                        "exercise": ps.exercise,
                        "e1rm_lbs": round(ps.e1rm_lbs),
                        "work_sets": ps.work_sets,
                        "perf_score": ps.perf_score,
                        "trend": ps.trend,
                        "recommendation": ps.recommendation,
                    }
                )

        return {"exercises": results, "as_of": date.today().isoformat()}
    finally:
        conn.close()


@router.post("/training/mesocycle/advance", dependencies=[Depends(require_admin_key)])
async def post_advance(req: AdvanceRequest) -> dict[str, Any]:
    async with write_ctx() as conn:
        new_state = advance_mesocycle(conn, trigger=req.trigger)
    return {
        "status": new_state.status,
        "id": new_state.id,
        "started_on": new_state.started_on.isoformat(),
        "week_number": new_state.week_number,
    }


@router.get("/training/reconcile")
async def reconcile_engine() -> dict:
    """Compare what the engine SAYS against what the raw rows SHOW.

    Independent recomputation from the rawest available data, deliberately NOT a
    re-run of the engine's own helpers — a check that calls the function it is
    checking proves nothing. Exists because a green 719-test suite sat on top of
    a dozen live calculation defects on 2026-07-26: unit tests assert a function
    does what its author believed, and each of those was a belief that was wrong.

    Served here rather than only from the CLI because the running API holds an
    exclusive DuckDB lock, so `shc reconcile` can only run while the app is down.
    """
    from shc.training.reconcile import run_all

    conn = get_read_conn()
    try:
        findings = run_all(conn)
    finally:
        conn.close()
    return {
        "clean": sum(f.ok for f in findings),
        "total": len(findings),
        "checks": [
            {"check": f.check, "ok": f.ok, "detail": f.detail, "rows": f.rows[:20]}
            for f in findings
        ],
    }


@router.post("/training/scores/recompute", dependencies=[Depends(require_admin_key)])
async def post_recompute() -> dict[str, Any]:
    """Recompute scores, then act on any engine accuracy degradation.

    After the nightly score recompute, check whether prescription accuracy is
    trending down. If it is, take a real remediation: force an immediate re-fit
    of the personal landmarks / ACWR bands (``fit_all``) so the engine
    self-corrects rather than continuing to prescribe off stale parameters. The
    same check + action is mirrored in the scheduler's nightly job (handoff to
    ``scheduler/jobs.py:_recompute_scores``).
    """
    async with write_ctx() as conn:
        compute_all_scores(conn)
        degradation = detect_accuracy_degradation(conn)
        refit_triggered = False
        if degradation.get("degrading"):
            meso = ensure_active_mesocycle(conn)
            fit_all(conn, meso.id)
            refit_triggered = True
            log.warning(
                "engine accuracy degradation detected (%s) — re-fit triggered",
                degradation.get("message"),
            )
    return {
        "ok": True,
        "message": "Scores recomputed for current week",
        "accuracy_degradation": degradation,
        "refit_triggered": refit_triggered,
    }


@router.get("/training/self-learning/status")
async def get_self_learning_status() -> dict[str, Any]:
    """Show which personal parameters are active vs population defaults.

    Surfaces fitted ACWR bands, per-muscle landmark overrides, scored-weeks
    coverage, and when the last fit ran — making the self-learning engine
    auditable without reading the DB directly.
    """
    from shc.metrics import (
        COND_ACWR_FORBID_LEGS,
        RES_ACWR_LOW,
        RES_ACWR_MOD,
        RES_ACWR_REST,
    )

    conn = get_read_conn()
    try:
        meso = ensure_active_mesocycle(conn)
        meso_id = meso.id

        # ACWR bands: personal vs population defaults.
        personal_bands = read_acwr_bands(conn)
        population_bands = {
            "RES_ACWR_REST": RES_ACWR_REST,
            "RES_ACWR_LOW": RES_ACWR_LOW,
            "RES_ACWR_MOD": RES_ACWR_MOD,
            "COND_ACWR_FORBID_LEGS": COND_ACWR_FORBID_LEGS,
        }
        acwr_meta_row = conn.execute(
            "SELECT MIN(fitted_at), MAX(sample_weeks) FROM personal_acwr_bands"
        ).fetchone()

        # Volume landmarks: personal overrides vs global defaults.
        global_rows = conn.execute(
            "SELECT muscle_group, mev_sets, mav_sets, mrv_sets "
            "FROM muscle_volume_targets WHERE mesocycle_id = '' ORDER BY muscle_group"
        ).fetchall()
        personal_rows = conn.execute(
            "SELECT muscle_group, mev_sets, mav_sets, mrv_sets, updated_at "
            "FROM muscle_volume_targets WHERE mesocycle_id = ? ORDER BY muscle_group",
            [meso_id],
        ).fetchall()
        personal_map = {r[0]: r for r in personal_rows}

        landmarks = []
        for mg, mev_d, mav_d, mrv_d in global_rows:
            p = personal_map.get(mg)
            fit_mrv = p[3] if p else mrv_d
            # "undertrained" when personal MRV hasn't reached population MAV —
            # means Rob has only explored the low-volume half of the productive range.
            undertrained = bool(p and fit_mrv < mav_d)
            landmarks.append(
                {
                    "muscle": mg,
                    "source": "personal" if p else "population",
                    "mev": p[1] if p else mev_d,
                    "mav": p[2] if p else mav_d,
                    "mrv": fit_mrv,
                    "population_mev": mev_d,
                    "population_mav": mav_d,
                    "population_mrv": mrv_d,
                    "fitted_at": str(p[4]) if p else None,
                    "undertrained": undertrained,
                }
            )

        # Signal quality from materialized cache.
        signal_quality = read_signal_quality_cache(conn)

        # Merge signal quality into landmarks.
        for lm in landmarks:
            sq = signal_quality.get(lm["muscle"], {})
            lm["scored_weeks"] = int(sq.get("scored_weeks", 0))
            lm["signal_stability"] = float(sq.get("signal_stability", 0.0))
            lm["confidence"] = float(sq.get("confidence", 0.0))

        # Prescription accuracy (retroactive backtesting + logged outcomes).
        accuracy = prescription_accuracy(conn)

        # Accuracy-degradation trigger: surface whether the engine's accuracy is
        # trending down so a decline is visible here, not just inferable from the
        # raw history. The remediation (re-fit/down-weight) is actuated on the
        # nightly recompute path (see post_recompute / _recompute_scores).
        degradation = detect_accuracy_degradation(conn)

        # Deload trigger calibration status (read-only; fitting happens in the pipeline).
        deload_cal = read_deload_calibration(conn)

        # RPE data coverage — explain why RPE-adjusted ACWR isn't active.
        rpe_row = conn.execute(
            "SELECT COUNT(*) FILTER (WHERE rpe IS NOT NULL), COUNT(*) FROM workout_sets_dedup"
        ).fetchone()
        rpe_pct = round(rpe_row[0] / rpe_row[1] * 100, 1) if rpe_row and rpe_row[1] else 0

        cond_meta_row = conn.execute(
            "SELECT fitted_at, sample_weeks FROM personal_acwr_bands "
            "WHERE arm = 'conditioning' AND threshold_name = 'forbid_legs'"
        ).fetchone()
        from shc.api.routers.subject import _personalization

        return {
            "acwr_bands": {
                # Top-level fields are conditioning-only in practice — resistance
                # is never fitted (floor_only downstream, see
                # self_learning.fit_acwr_bands' docstring), so personal_bands
                # only ever contains COND_ACWR_FORBID_LEGS.
                # A fit that landed on the population value is not personalization.
                "source": (
                    "personal"
                    if personal_bands
                    and any(population_bands.get(k) != v for k, v in personal_bands.items())
                    else "population"
                ),
                "active": personal_bands or population_bands,
                "population": population_bands,
                "fitted_at": str(acwr_meta_row[0]) if acwr_meta_row and acwr_meta_row[0] else None,
                "sample_weeks": acwr_meta_row[1] if acwr_meta_row else None,
                # Explicit per-arm breakdown so resistance's status isn't just
                # inferred from active == population — it's never fitted, by
                # design, because it's floor_only against the population
                # injury ceiling and a personal fit can never move the gate.
                "resistance": {
                    "source": "population (by design)",
                    "reason": (
                        "REST/LOW/MOD are fixed load-spike ceilings applied "
                        "floor_only — a personal fit sits below the population "
                        "threshold by construction and can never tighten or "
                        "loosen the gate, so it is not fitted"
                    ),
                },
                "conditioning": {
                    "source": "personal (fitted)" if cond_meta_row else "population",
                    "fitted_at": (
                        str(cond_meta_row[0]) if cond_meta_row and cond_meta_row[0] else None
                    ),
                    "sample_weeks": cond_meta_row[1] if cond_meta_row else None,
                },
                "rpe_adjusted": False,
                "rpe_adjusted_blocked": (
                    f"RPE logged on only {rpe_pct}% of sets — "
                    "need >50% coverage for meaningful RPE-adjusted load signal"
                ),
            },
            "volume_landmarks": landmarks,
            "volume_landmarks_fitted": _personalization(conn)["families"]["volume_landmarks"][
                "fitted"
            ],
            "prescription_accuracy": accuracy,
            "accuracy_degradation": degradation,
            "accuracy_history": read_accuracy_history(conn),
            "deload_calibration": deload_cal,
            "mesocycle_id": meso_id,
        }
    finally:
        conn.close()


@router.get("/training/context")
async def get_training_context() -> dict[str, str]:
    """Return the mesocycle context block that gets injected into workout planner prompts."""
    conn = get_read_conn()
    try:
        block = mesocycle_context_block(conn)
        return {"context": block}
    finally:
        conn.close()


@router.get("/training/muscle-volume")
async def get_muscle_volume(weeks_ago: int = Query(0, ge=0, le=26)) -> dict[str, Any]:
    """Per-muscle weekly set counts vs MEV/MAV/MRV targets from the active mesocycle.

    ``weeks_ago`` counts a past Monday-start week (0 = this week). Targets are
    always the active mesocycle's, so a past week is read against today's block.

    Volume is credited per muscle via ``exercise_muscle_map`` (primary 1.0,
    each secondary 1.0 — the vault's 1:1 synergist ratio) by
    :func:`shc.training.volume.weekly_muscle_volume`, the corrected single source
    of truth (see migration 0040). The ``exercise_muscle.credit`` column still
    stores 0.5/0.3 per secondary; those stored weights are not what this endpoint
    counts by.
    """
    from dataclasses import asdict

    from shc.training.volume import (
        build_muscle_report,
        rpe_coverage,
        unmapped_exercise_sets,
        unmapped_exercises,
        weekly_muscle_volume,
    )

    conn = get_read_conn()
    try:
        today = date.today()
        week_start = today - timedelta(days=today.weekday(), weeks=weeks_ago)  # Monday

        state = ensure_active_mesocycle(conn)
        targets = volume_targets(conn, state.id)
        actuals = weekly_muscle_volume(conn, week_start)
        report = build_muscle_report(actuals, targets)

        muscles = [
            {
                "muscle": r.muscle,
                "weekly_sets": r.actual_sets,
                "mev": r.mev,
                "mav": r.mav,
                "mrv": r.mrv,
                "status": r.status,
            }
            for r in report
        ]
        return {
            "as_of": today.isoformat(),
            "week_start": week_start.isoformat(),
            "mesocycle_id": state.id,
            "muscles": muscles,
            "unmapped_exercises": unmapped_exercises(conn, week_start),
            # Richer unmapped view (#25): which lifts credit zero volume + their
            # dropped set counts, so the UI can show what's contributing nothing.
            "unmapped_exercise_sets": [
                {"exercise": ex, "sets": n} for ex, n in unmapped_exercise_sets(conn, week_start)
            ],
            # RPE coverage (#23): how much of the volume rests on the NULL-RPE
            # assumption (assumed_pct) — surfaces whether the RIR gate is inert.
            "rpe_coverage": asdict(rpe_coverage(conn, week_start)),
        }
    finally:
        conn.close()


@router.get("/training/brief")
def get_training_brief(weeks: int = Query(26, ge=4, le=52)) -> dict[str, Any]:
    """Weekly per-muscle sets beside court days, and each recent lift's working e1RM.

    ``weeks`` lists Monday-start weeks oldest first, each with the engine's own
    credited sets per muscle (:func:`weekly_muscle_volume`, secondaries 1:1) and
    the distinct pickleball days in it, so the cost of court weeks to leg volume
    can be read off one series. ``lifts`` are the Hevy lifts trained in the last
    90 days: ``e1rm_lbs`` is the WORKING WEIGHTS number the planner prescribes
    and validates from (:func:`e1rm_by_exercise`, per hand, 90d), ``trend`` is
    the progression classifier's, and ``series`` the stored weekly e1RM
    over the same 26 weeks (trained weeks only).
    """
    from shc.ai.workout_planner import e1rm_by_exercise
    from shc.training.load_mechanics import load_unit_label
    from shc.training.volume import weekly_muscle_volume_by_week

    conn = get_read_conn()
    try:
        today = date.today()
        this_week = today - timedelta(days=today.weekday())
        starts = [this_week - timedelta(weeks=i) for i in range(weeks - 1, -1, -1)]
        # One row per date: WHOOP and Apple can both log the same session.
        court = {
            r[0]: (int(r[1]), float(r[2] or 0))
            for r in conn.execute(
                """
                SELECT date_trunc('week', d)::DATE AS wk, COUNT(*), SUM(m)
                FROM (
                    SELECT date AS d, MAX(duration_min) AS m FROM cardio_sessions
                    WHERE modality ILIKE '%pickleball%' AND date >= ?
                    GROUP BY date
                )
                GROUP BY wk
                """,
                [starts[0]],
            ).fetchall()
        }
        by_week = weekly_muscle_volume_by_week(conn, starts)
        week_rows = []
        for ws in starts:
            vol = by_week[ws]
            days, minutes = court.get(ws, (0, 0.0))
            week_rows.append(
                {
                    "week_start": ws.isoformat(),
                    "sets": {m: round(v, 1) for m, v in vol.items()},
                    "court_days": days,
                    "court_min": round(minutes),
                }
            )

        since = today - timedelta(days=90)
        recent = conn.execute(
            """
            SELECT ws.exercise, MAX(ws.started_at)::DATE, COUNT(DISTINCT ws.started_at::DATE),
                   ANY_VALUE(m.primary_muscle)
            FROM workout_sets_dedup ws
            LEFT JOIN exercise_muscle_map m ON m.exercise_name = ws.exercise
            WHERE ws.source = 'hevy' AND ws.is_warmup = FALSE AND ws.weight_kg > 0
              AND ws.started_at::DATE >= ?
            GROUP BY ws.exercise
            """,
            [since],
        ).fetchall()
        e1 = e1rm_by_exercise(conn, today)
        series_from = this_week - timedelta(weeks=25)
        lifts = []
        for ex, last, sessions, muscle in recent:
            if ex not in e1:
                continue
            ps = score_exercise(conn, ex)
            lifts.append(
                {
                    "exercise": ex,
                    "muscle": muscle,
                    "e1rm_lbs": round(e1[ex] * 2.20462, 1),
                    "unit": load_unit_label(ex),
                    "last_done": last.isoformat(),
                    "sessions_90d": int(sessions),
                    "trend": ps.trend if ps else None,
                    "perf_score": ps.perf_score if ps else None,
                    "recommendation": ps.recommendation if ps else "insufficient history",
                    "series": [
                        {
                            "week_start": w.week_start.isoformat(),
                            "e1rm_lbs": round(w.e1rm_kg * 2.20462, 1),
                        }
                        for w in weekly_e1rm(conn, ex, n_weeks=26)
                        if w.week_start >= series_from
                    ],
                }
            )
        return {"as_of": today.isoformat(), "weeks": week_rows, "lifts": lifts}
    finally:
        conn.close()


_rx_lock = threading.Lock()
_rx_cache: tuple[float, date, Any] | None = None


def shared_prescription(
    conn: Any, max_age_s: float = 60.0, planning_date: date | None = None
) -> Any:
    """``weekly_prescription(conn)``, computed once per minute per planning date.

    The Training page asks for the prescription and the tier at the same moment, and
    each built the whole prescription (seconds on the host). The lock makes the second
    caller wait for the first and reuse it; a minute of staleness is the trade.
    """
    global _rx_cache
    from shc.training.autoregulation import weekly_prescription
    from shc.training.objective import pacific_today

    day = planning_date or pacific_today()
    with _rx_lock:
        now = time.monotonic()
        if _rx_cache and _rx_cache[1] == day and now - _rx_cache[0] < max_age_s:
            return _rx_cache[2]
        rx = weekly_prescription(conn, planning_date=day)
        _rx_cache = (now, day, rx)
        return rx


@router.get("/training/prescription")
def get_prescription() -> dict[str, Any]:
    """This week's self-learning per-muscle volume prescription + rationale.

    Deterministic output of the autoregulation controller
    (:func:`shc.training.autoregulation.weekly_prescription`): for each targeted
    muscle, the set target the engine set from Rob's performance + recovery, the
    action (add/hold/cut/deload) and why; plus lift progressions and an exercise
    menu for muscles needing volume.
    """
    from dataclasses import asdict

    conn = get_read_conn()
    try:
        rx = shared_prescription(conn)
        return {
            "week_start": rx.week_start.isoformat(),
            "mesocycle_id": rx.mesocycle_id,
            "deload": rx.deload,
            "muscles": [asdict(m) for m in rx.muscles],
            "lift_progressions": rx.lift_progressions,
            "exercise_menu": rx.exercise_menu,
            "exercise_science": rx.exercise_science,
            "session_split": rx.session_split,
            "protein_gate": rx.protein_gate,
        }
    finally:
        conn.close()


@router.get("/training/curation-gaps")
async def get_curation_gaps(min_sets: int = 10) -> dict[str, Any]:
    """Movements Rob trains that no exercise_science row can see.

    The inverse of ``/training/alias-gaps``: not "a curated name with no history"
    but "real training volume the selector is blind to". A movement with no science
    row can never be selected and never credits a region, however central it is —
    Dumbbell Upright Row sat at 1,541 sets while the traps menu offered movements
    never once performed. Read-only.
    """
    from shc.training.alias_audit import curation_gap_report

    conn = get_read_conn()
    try:
        gaps = curation_gap_report(conn, min_sets=min_sets)
        by_muscle: dict[str, int] = {}
        for g in gaps:
            key = g["muscle"] or "unmapped"
            by_muscle[key] = by_muscle.get(key, 0) + 1
        return {
            "gaps": gaps,
            "unseen": len(gaps),
            "unseen_sets": sum(g["sets"] for g in gaps),
            "by_muscle": dict(sorted(by_muscle.items(), key=lambda kv: -kv[1])),
        }
    finally:
        conn.close()


@router.get("/training/alias-gaps")
async def get_alias_gaps() -> dict[str, Any]:
    """Curated exercise names the plateau signal can't see, plus alias candidates.

    Diagnostic for the ``exercise_alias`` bridge: every ``exercise_science`` name
    with no logged match, each paired with muscle- and equipment-guarded candidate
    logged names to confirm and add via migration. Read-only — mutates nothing.
    """
    from shc.training.alias_audit import alias_gap_report
    from shc.training.autoregulation import unloggable_curated

    conn = get_read_conn()
    try:
        gaps = alias_gap_report(conn)
        return {
            "gaps": gaps,
            "unresolved": len(gaps),
            "with_candidates": sum(1 for g in gaps if g["verdict"] == "candidates_found"),
            # Curated movements outside the Hevy vocabulary. Distinct from the
            # gaps above (which are about the plateau signal): these are filtered
            # out of the exercise menu entirely, because programming one produces
            # a session Rob cannot log. Each needs either a Hevy template or a
            # migration retiring it — see 0089.
            "unloggable": unloggable_curated(conn),
        }
    finally:
        conn.close()


@router.get("/pickleball/trend")
async def get_pickleball_trend(days: int = 90) -> dict[str, Any]:
    """Pickleball session history with recovery context.

    Returns session list, next-day HRV delta per session, play freshness
    (recovery score on play days), and tournament events.
    """
    conn = get_read_conn()
    try:
        since = (date.today() - timedelta(days=days)).isoformat()

        # Pickleball cardio sessions
        sessions = conn.execute(
            """
            SELECT cs.date, cs.duration_min, cs.avg_hr, cs.rpe,
                   r.score AS recovery_day_of,
                   r.hrv AS hrv_day_of,
                   r2.hrv AS hrv_next_day
            FROM cardio_sessions cs
            LEFT JOIN recovery r ON r.date = cs.date
            LEFT JOIN recovery r2 ON r2.date = cs.date + INTERVAL '1 day'
            WHERE cs.modality ILIKE '%pickleball%'
              AND cs.date >= ?
            ORDER BY cs.date DESC
            """,
            [since],
        ).fetchall()

        # HRV baseline for delta calculation
        hrv_baseline_row = conn.execute(
            "SELECT AVG(hrv) FROM recovery WHERE date >= ? AND hrv IS NOT NULL",
            [since],
        ).fetchone()
        hrv_baseline = (
            float(hrv_baseline_row[0]) if hrv_baseline_row and hrv_baseline_row[0] else None
        )

        session_list = []
        for r in sessions:
            hrv_delta = None
            if r[5] is not None and r[6] is not None:
                hrv_delta = round(r[6] - r[5], 1)
            session_list.append(
                {
                    "date": str(r[0]),
                    "duration_min": r[1],
                    "avg_hr": r[2],
                    "rpe": r[3],
                    "recovery_day_of": round(r[4], 0) if r[4] is not None else None,
                    "hrv_day_of": round(r[5], 1) if r[5] is not None else None,
                    "hrv_next_day": round(r[6], 1) if r[6] is not None else None,
                    "hrv_delta": hrv_delta,
                }
            )

        # Tournament events
        events_exist = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'tournament_events'"
        ).fetchone()[0]

        tournaments: list[dict[str, Any]] = []
        if events_exist:
            t_rows = conn.execute(
                "SELECT id, event_date, event_name, format, dupr_before, dupr_after, result_notes "
                "FROM tournament_events ORDER BY event_date DESC LIMIT 20"
            ).fetchall()
            tournaments = [
                {
                    "id": r[0],
                    "date": str(r[1]),
                    "name": r[2],
                    "format": r[3],
                    "dupr_before": r[4],
                    "dupr_after": r[5],
                    "dupr_delta": round(r[5] - r[4], 2)
                    if r[4] is not None and r[5] is not None
                    else None,
                    "result_notes": r[6],
                }
                for r in t_rows
            ]

        # Freshness summary: avg recovery on play days vs non-play days
        play_dates = {str(r[0]) for r in sessions}
        freshness = None
        if play_dates:
            avg_play_recovery = conn.execute(
                f"SELECT AVG(score) FROM recovery WHERE date IN ({','.join(['?' for _ in play_dates])})",
                list(play_dates),
            ).fetchone()
            freshness = (
                round(float(avg_play_recovery[0]), 1)
                if avg_play_recovery and avg_play_recovery[0]
                else None
            )

        return {
            "as_of": date.today().isoformat(),
            "sessions": session_list,
            "tournaments": tournaments,
            "hrv_baseline": hrv_baseline,
            "avg_recovery_on_play_days": freshness,
            "total_sessions": len(session_list),
            "total_duration_min": sum(s["duration_min"] or 0 for s in session_list),
        }
    finally:
        conn.close()


# DUPR doubles improvement goal. The *target* is anchored to the live synced
# rating + this increment rather than a hardcoded absolute — a fixed 5.0 was
# divorced from reality (live rating ~3.2), so narratives claimed a goal Rob is
# nowhere near. Override DUPR_GOAL_INCREMENT to chase a more/less aggressive gain.
DUPR_GOAL_INCREMENT = 0.5
# Floor target used only when no synced rating exists yet (cold start).
DUPR_TARGET_FALLBACK = 4.0


def _dupr_target_doubles(current_doubles: float | None) -> float:
    """Anchor the doubles target to the live rating plus a realistic increment.

    Returns ``current + DUPR_GOAL_INCREMENT`` (rounded to 0.25, DUPR's step) when
    a synced rating exists, else a cold-start fallback. This keeps the goal a
    real, reachable step ahead of where Rob actually is instead of a static memo.
    """
    if current_doubles is None:
        return DUPR_TARGET_FALLBACK
    return round((current_doubles + DUPR_GOAL_INCREMENT) * 4) / 4


@router.get("/pickleball/dupr")
def dupr_rating() -> dict[str, Any]:
    """Return the DUPR rating snapshot series plus the current value and sync state."""
    conn = get_read_conn()
    try:
        table_exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'dupr_snapshots'"
        ).fetchone()[0]
        snapshots: list[dict[str, Any]] = []
        if table_exists:
            rows = conn.execute(
                "SELECT date, doubles, singles, doubles_provisional "
                "FROM dupr_snapshots ORDER BY date"
            ).fetchall()
            snapshots = [
                {
                    "date": str(r[0]),
                    "doubles": r[1],
                    "singles": r[2],
                    "doubles_provisional": r[3],
                }
                for r in rows
            ]
        state = conn.execute(
            "SELECT last_sync_at, needs_reauth FROM oauth_state WHERE source = 'dupr'"
        ).fetchone()
    finally:
        conn.close()

    current = snapshots[-1] if snapshots else None
    first_doubles = next((s["doubles"] for s in snapshots if s["doubles"] is not None), None)
    current_doubles = current["doubles"] if current else None
    return {
        "as_of": date.today().isoformat(),
        "snapshots": snapshots,
        "current": current,
        "baseline_doubles": first_doubles,
        "target_doubles": _dupr_target_doubles(current_doubles),
        "last_sync_at": state[0] if state else None,
        "needs_reauth": bool(state[1]) if state else False,
    }


@router.post("/pickleball/dupr/sync", dependencies=[Depends(require_admin_key)])
async def dupr_sync() -> dict[str, Any]:
    """Pull the current DUPR rating and store today's snapshot."""
    from shc.ingest import dupr

    try:
        return await dupr.sync_rating(force_login=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"DUPR API error: {exc}") from exc


class DuprCode(BaseModel):
    code: str = Field(min_length=4, max_length=12, pattern=r"^\d+$")


@router.post("/pickleball/dupr/code", dependencies=[Depends(require_admin_key)])
async def dupr_request_code() -> dict[str, Any]:
    """Ask DUPR to email a sign-in code (a password login; one email per call)."""
    from shc.ingest import dupr

    try:
        return await dupr.request_code()
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"DUPR API error: {exc}") from exc


@router.post("/pickleball/dupr/verify", dependencies=[Depends(require_admin_key)])
async def dupr_verify(body: DuprCode) -> dict[str, Any]:
    """Submit the emailed code; on success the session is kept and the rating synced."""
    from shc.ingest import dupr

    try:
        return await dupr.verify_code(body.code)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"DUPR API error: {exc}") from exc


@router.post("/pickleball/dupr/sync-matches", dependencies=[Depends(require_admin_key)])
async def dupr_sync_matches() -> dict[str, Any]:
    """Pull full DUPR match history and upsert into dupr_matches."""
    from shc.ingest import dupr

    try:
        return await dupr.sync_matches(force_login=True)
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"DUPR API error: {exc}") from exc


@router.get("/pickleball/events")
def pickleball_events(lead_in: int = 7, after: int = 3) -> dict[str, Any]:
    """Per-tournament readiness profile: how he prepared, played, and recovered.

    One row per day from `lead_in` days before each event through `after` days
    past it, carrying recovery, HRV, RHR, sleep, lifts and court minutes, joined
    to that event's win/loss record and net DUPR movement.

    The point is the SHAPE of the days around the event, not any single number.
    Whether recovery on the day predicts the result is exactly the question this
    cannot answer yet — see `sample_warning`.
    """
    conn = get_read_conn()
    try:
        exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'dupr_matches'"
        ).fetchone()
        if not exists or not exists[0]:
            return {"events": [], "sample_warning": None}

        events = conn.execute(
            """
            SELECT event_date, ANY_VALUE(event_name) AS event_name,
                   ANY_VALUE(venue) AS venue,
                   COUNT(*) FILTER (WHERE won) AS wins,
                   COUNT(*) FILTER (WHERE NOT won) AS losses,
                   SUM(dupr_delta) AS dupr_delta,
                   MIN(dupr_pre) AS dupr_pre, MAX(dupr_post) AS dupr_post
            FROM dupr_matches
            WHERE event_date IS NOT NULL
            GROUP BY event_date
            ORDER BY event_date DESC
            """
        ).fetchall()

        out: list[dict[str, Any]] = []
        for ev in events:
            ev_date = ev[0]
            days: list[dict[str, Any]] = []
            for offset in range(-abs(lead_in), abs(after) + 1):
                day = ev_date + timedelta(days=offset)
                rec = conn.execute(
                    "SELECT score, hrv, rhr FROM recovery WHERE date = ?", [day]
                ).fetchone()
                slp = conn.execute(
                    "SELECT DATE_DIFF('minute', ts_in, ts_out) / 60.0 FROM sleep "
                    "WHERE night_date = ? AND is_nap = FALSE "
                    "ORDER BY 1 DESC LIMIT 1",
                    [day],
                ).fetchone()
                # Lifts exclude pickleball so a match day doesn't read as a gym day.
                lifts = conn.execute(
                    "SELECT COUNT(*) FROM workouts WHERE CAST(started_at AS DATE) = ? "
                    "AND lower(COALESCE(sport_name, kind, '')) NOT LIKE '%pickle%'",
                    [day],
                ).fetchone()
                court = conn.execute(
                    "SELECT COALESCE(SUM(duration_min), 0) FROM cardio_sessions "
                    "WHERE date = ? AND lower(modality) LIKE '%pickle%'",
                    [day],
                ).fetchone()
                days.append(
                    {
                        "date": str(day),
                        "offset": offset,
                        "recovery": rec[0] if rec else None,
                        "hrv": round(rec[1], 1) if rec and rec[1] is not None else None,
                        "rhr": rec[2] if rec else None,
                        "sleep_h": round(slp[0], 1) if slp and slp[0] is not None else None,
                        "lifts": int(lifts[0]) if lifts else 0,
                        "court_min": int(court[0]) if court else 0,
                    }
                )

            on_day = next((d for d in days if d["offset"] == 0), None)
            prior3 = [d for d in days if -3 <= d["offset"] <= -1]
            out.append(
                {
                    "event_date": str(ev_date),
                    "event_name": ev[1],
                    "venue": ev[2],
                    "wins": int(ev[3] or 0),
                    "losses": int(ev[4] or 0),
                    "dupr_delta": round(ev[5], 3) if ev[5] is not None else None,
                    "dupr_pre": ev[6],
                    "dupr_post": ev[7],
                    "recovery_on_day": on_day["recovery"] if on_day else None,
                    "court_min_on_day": on_day["court_min"] if on_day else 0,
                    # A taper is the absence of load in the 72h before. Counting
                    # both lifts and court minutes matters: the day before the
                    # 2026-08-29 event carried 4 lifts AND 216 court minutes,
                    # which no lift-only measure would have called a hard day.
                    "lifts_prior_3d": sum(d["lifts"] for d in prior3),
                    "court_min_prior_3d": sum(d["court_min"] for d in prior3),
                    "days": days,
                }
            )

        warning = None
        if 0 < len(out) < 8:
            warning = (
                f"{len(out)} events on record. That is enough to see how you prepared, "
                "and nowhere near enough to say what preparation works — treat any "
                "pattern here as a question to test, not a finding."
            )
        return {"events": out, "sample_warning": warning}
    finally:
        conn.close()


@router.get("/pickleball/matches")
def get_pickleball_matches() -> dict[str, Any]:
    """Return DUPR match history joined with WHOOP recovery on match days.

    Requires migration 0027 (dupr_matches table). Returns empty list gracefully
    if table doesn't exist yet.
    """
    conn = get_read_conn()
    try:
        table_exists = conn.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_name = 'dupr_matches'"
        ).fetchone()[0]
        if not table_exists:
            return {"matches": [], "total": 0}

        rows = conn.execute(
            """
            SELECT
                m.match_id, m.event_date, m.event_name, m.venue, m.format,
                m.partner_name, m.opponent1_name, m.opponent2_name,
                m.won,
                m.game1_us, m.game1_them,
                m.game2_us, m.game2_them,
                m.game3_us, m.game3_them,
                m.dupr_pre, m.dupr_post, m.dupr_delta,
                r.score   AS recovery_score,
                r.hrv     AS hrv_ms,
                r.rhr     AS rhr_bpm
            FROM dupr_matches m
            LEFT JOIN recovery r ON r.date = m.event_date::DATE
            ORDER BY m.event_date DESC, m.match_id DESC
            """
        ).fetchall()

        matches = [
            {
                "match_id": r[0],
                "event_date": str(r[1]),
                "event_name": r[2],
                "venue": r[3],
                "format": r[4],
                "partner_name": r[5],
                "opponent1_name": r[6],
                "opponent2_name": r[7],
                "won": r[8],
                "games": [
                    {"us": r[9], "them": r[10]} if r[9] is not None else None,
                    {"us": r[11], "them": r[12]} if r[11] is not None else None,
                    {"us": r[13], "them": r[14]} if r[13] is not None else None,
                ],
                "dupr_pre": round(r[15], 3) if r[15] is not None else None,
                "dupr_post": round(r[16], 3) if r[16] is not None else None,
                "dupr_delta": round(r[17], 4) if r[17] is not None else None,
                "recovery_score": round(r[18], 0) if r[18] is not None else None,
                "hrv_ms": round(r[19], 1) if r[19] is not None else None,
                "rhr_bpm": r[20],
            }
            for r in rows
        ]

        return {"matches": matches, "total": len(matches)}
    finally:
        conn.close()
