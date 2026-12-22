"""n-of-1 self-experiment engine — the designed single-subject trials.

This runs DESIGNED single-subject experiments: Rob deliberately
manipulates one variable under a controlled, pre-registered design, so a
confirmed result is causal. The public loop:

    preregister(...)            → lock hypothesis + design + analysis plan
    arm_for_day(exp, day)       → deterministic, balanced, fixed BEFORE outcomes
    log_day(conn, ...)          → record adherence for a day (arm computed)
    refresh_outcomes(conn, id)  → pull the outcome metric from the data stream
    score(conn, id)             → N-gated verdict + effect + bootstrap CI
                                  → a CONFIRMED result emits a governed prior

Every statistic is deterministic (no LLM).
A CONFIRMED experiment writes an ``experiment_prior`` the engine may act on under
the same gate-and-audit discipline as the fitted ACWR/volume bands.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import NormalDist, mean, pstdev

import duckdb

log = logging.getLogger(__name__)

# Significance level for a confirmed finding and the FDR rate across a family.
_ALPHA = 0.10

# Bootstrap resamples for the effect CI. Deterministic (seeded from the slug) so
# a re-score of the same data returns the identical interval.
_BOOTSTRAP_N = 2000


#: Closed vocabulary for prior actuation targets — see migration 0074.
ACTUATION_TARGET_KINDS = frozenset({"volume_target", "gate_loosen"})
ACTUATION_DIRECTIONS = frozenset({"+", "-"})


@dataclass
class Experiment:
    id: str
    slug: str
    hypothesis: str
    manipulated: str
    condition_a: str
    condition_b: str
    outcome_metric: str
    outcome_direction: str
    design: str
    min_per_arm: int
    min_effect: float
    washout_hours: int
    started_on: date
    status: str
    # Actuation declaration (all None for a prose-only/legacy prior) — see
    # migration 0074 and preregister()'s docstring.
    actuation_target_kind: str | None = None
    actuation_target_key: str | None = None
    actuation_direction: str | None = None
    actuation_magnitude_pct: float | None = None
    actuation_cap_pct: float | None = None
    adherence_tag_a: str | None = None
    adherence_tag_b: str | None = None


# ── Pre-registration ─────────────────────────────────────────────────────────


# The two designs the scorer knows how to treat. An observational study has its
# arm OBSERVED from ingested data (`backfill_observational`); a randomized one
# has it ASSIGNED before the outcome exists (`arm_for_day`). Writing the wrong
# one is not cosmetic — `backfill_observational` refuses randomized studies
# precisely because overwriting assigned arms with observed ones destroys the
# randomisation silently, and the column defaults to randomized, so an
# observational study that never states its design is mislabelled by omission.
_DESIGNS = ("randomized_alternating", "randomized_per_session", "observational")
_DIRECTIONS = ("higher_better", "lower_better")
_RANDOMIZED = ("randomized_alternating", "randomized_per_session")

# A study that cannot answer within this many days at its live pace is refused
# at registration. Mirrors research.MAX_DAYS_TO_ANSWER (research imports this
# module, so the constant cannot be imported back).
MAX_DAYS_TO_ANSWER = 120
_RECENT_SESSION_DAYS = 60
_ADHERENCE = 0.8


def _check_answerable(
    conn: duckdb.DuckDBPyConnection,
    *,
    outcome_metric: str,
    min_effect: float,
    design: str,
    slug: str = "",
    washout_hours: int = 0,
) -> None:
    """Refuse a study that can never answer (R-R5: the rule lives in code).

    Raises:
        ValueError: if the outcome exercise has no logged working set in the
            last 60 days, or a randomized study's days-to-answer at the
            outcome's live noise, pace and 80% adherence exceeds 120.
    """
    kind, _, arg = outcome_metric.partition(":")
    if kind in ("top_set_e1rm", "e1rm_delta_2wk") and arg:
        n = conn.execute(
            "SELECT COUNT(*) FROM workout_sets_dedup WHERE exercise = ? "
            "AND NOT COALESCE(is_warmup, FALSE) AND day_d >= ?",
            [arg, (date.today() - timedelta(days=_RECENT_SESSION_DAYS)).isoformat()],
        ).fetchone()
        if not n or n[0] == 0:
            raise ValueError(
                f"outcome exercise {arg!r} has 0 logged working sets in the last "
                f"{_RECENT_SESSION_DAYS} days (exact logged name required) — a study "
                "whose outcome is never measured can never answer"
            )
    # An observational arm is observed, not assigned, so its accrual pace is
    # not the outcome's measurement rate; only randomized studies are sized here.
    if design not in _RANDOMIZED:
        return
    exercise = _outcome_exercise(outcome_metric)
    if exercise is not None:
        clash = conn.execute(
            "SELECT slug FROM experiments WHERE status = 'active' AND slug != ? "
            "AND design IN ('randomized_alternating', 'randomized_per_session') "
            "AND (outcome_metric = ? OR outcome_metric = ?)",
            [slug, f"top_set_e1rm:{exercise}", f"e1rm_delta_2wk:{exercise}"],
        ).fetchone()
        if clash:
            raise ValueError(
                f"{exercise!r} already has an active study ({clash[0]}): two interventions "
                "on one lift confound each other. Finish or abandon it first"
            )
    gate = placebo_gate(
        conn,
        slug=slug,
        outcome_metric=outcome_metric,
        min_effect=min_effect,
        design=design,
        washout_hours=washout_hours,
    )
    if gate is None:
        unit = "sessions" if design == "randomized_per_session" else "days with an outcome"
        raise ValueError(
            f"{exercise or outcome_metric!r} has fewer than 10 {unit} in the last 180 "
            "days: its noise and pace cannot be sized, so the study cannot be vetted"
        )
    if gate["clean_share"] == 0:
        raise ValueError(
            f"a {washout_hours}h washout leaves no usable days: the {design} design switches "
            "arms too often for any outcome to fall outside it"
        )
    if gate["false_fire_rate"] > 2 * _ALPHA:
        raise ValueError(
            f"design is miscalibrated: replayed on the outcome's own history with no "
            f"intervention it fired {gate['false_fire_rate']:.0%} of the time at alpha "
            f"{_ALPHA:.0%} ({gate['draws']} random assignments)"
        )
    days = gate["days_to_answer"]
    if days is None or days > MAX_DAYS_TO_ANSWER:
        raise ValueError(
            f"needs {gate['needed_per_arm']} outcomes per arm at the outcome's live noise "
            f"(sd {gate['sd']:.2f}, min_effect {min_effect}) — "
            f"{'no outcomes in the last 60 days' if days is None else f'{days} days'} "
            f"at {gate['sessions_per_week']:.1f} sessions a week and {_ADHERENCE:.0%} "
            f"adherence; the limit is {MAX_DAYS_TO_ANSWER} days. The smallest detectable "
            f"effect at 80% power in {MAX_DAYS_TO_ANSWER} days is "
            f"{gate['detectable_120d'] if gate['detectable_120d'] is not None else 'undefined'}"
            f" against min_effect {min_effect}"
        )


# Random assignments replayed per gate, and permutations per scored replay.
_REPLAY_DRAWS = 300
_REPLAY_PERMS = 300


def _detectable_effect(sd: float, n_per_arm: float, design_effect: float) -> float:
    """Smallest effect detectable at the lab's alpha and 80% power: the exact inverse
    of `_needed_per_arm` (same constants, solved for the effect)."""
    return _POWER_Z * sd * math.sqrt(2 * design_effect / n_per_arm)


def _washout_days(
    exposures: list[tuple[date, str, bool | None]], washout_hours: int
) -> set[date]:
    """Days whose outcome falls inside the washout after a possible other-arm exposure.

    ``exposures`` is every logged (day, arm, adhered), measured or not. The log has one
    row per day, so exposures are 24 h apart and a washout of 24 h or less drops nothing.
    A day that was not adhered to, or is unknown, may have been either arm.
    """
    reach = math.ceil(washout_hours / 24) - 1
    by_day = {d: (arm, adhered) for d, arm, adhered in exposures}
    return {
        d
        for d, (arm, _) in by_day.items()
        if any(
            by_day.get(d - timedelta(days=k), (arm, True)) != (arm, True)
            for k in range(1, reach + 1)
        )
    }


def placebo_gate(
    conn: duckdb.DuckDBPyConnection,
    *,
    slug: str,
    outcome_metric: str,
    min_effect: float,
    design: str,
    washout_hours: int = 0,
) -> dict | None:
    """Run a proposed design on the outcome's own history with no intervention.

    Draws many random assignments (seeded by the slug), scores each with the
    study's own scorer (permutation p inflated by the carryover design effect), and
    sizes the study at the outcome's empirical noise and real accrual pace, counting
    only the outcomes the washout leaves.

    Returns:
        None with fewer than 10 historical outcomes, else a dict with
        ``false_fire_rate`` (should sit near alpha), ``detectable_120d`` (smallest
        effect at 80% power if the study runs the maximum days), ``needed_per_arm``,
        ``days_to_answer``, ``sd``, ``sessions_per_week``, ``draws`` and
        ``clean_share`` (share of outcomes outside the washout).
    """
    series = sorted(_metric_history(conn, outcome_metric))
    if len(series) < 10:
        return None
    sd = pstdev(v for _, v in series)
    de = _design_effect(series)
    needed = _needed_per_arm(sd, min_effect, de)
    since = date.today() - timedelta(days=_PACE_WINDOW_DAYS)
    rate = sum(1 for d, _ in series if d >= since) / _PACE_WINDOW_DAYS
    # The replayed daily schedule starts one washout early, so the first outcomes have
    # a real predecessor instead of counting as clean.
    first = series[0][0] - timedelta(days=max(math.ceil(washout_hours / 24) - 1, 0))
    span = (series[-1][0] - first).days + 1
    fires = scored = clean = 0
    for r in range(_REPLAY_DRAWS):
        seed = f"{slug}:replay:{r}"
        rows = [
            (
                d,
                arm_for_session(seed, i)
                if design == "randomized_per_session"
                else arm_for_day(seed, first, d),
                v,
            )
            for i, (d, v) in enumerate(series)
        ]
        # A daily design exposes Rob every day, including days with no outcome.
        # ponytail: assumes full adherence; missed days would drop a little more.
        exposures: list[tuple[date, str, bool | None]] = (
            [(d, arm, True) for d, arm, _ in rows]
            if design == "randomized_per_session"
            else [
                (day, arm_for_day(seed, first, day), True)
                for day in (first + timedelta(days=k) for k in range(span))
            ]
        )
        dropped = _washout_days(exposures, washout_hours)
        a = [v for d, arm, v in rows if arm == "A" and d not in dropped]
        b = [v for d, arm, v in rows if arm == "B" and d not in dropped]
        clean += len(a) + len(b)
        if len(a) < 2 or len(b) < 2:
            continue
        p = _inflate_p(
            _permutation_p(a, b, seed, n_iter=_REPLAY_PERMS),
            _design_effect(_arm_residuals(rows)),
        )
        scored += 1
        fires += p < _ALPHA
    clean_share = clean / (_REPLAY_DRAWS * len(series))
    per_arm_pace = rate * _ADHERENCE / 2 * clean_share
    return {
        "false_fire_rate": fires / scored if scored else 0.0,
        "draws": scored,
        "sd": sd,
        "design_effect": de,
        "sessions_per_week": rate * 7,
        "needed_per_arm": needed,
        "days_to_answer": math.ceil(needed / per_arm_pace) if per_arm_pace > 0 else None,
        "detectable_120d": (
            round(_detectable_effect(sd, per_arm_pace * MAX_DAYS_TO_ANSWER, de), 2)
            if per_arm_pace > 0
            else None
        ),
        "clean_share": clean_share,
        "n_history": len(series),
    }


def preregister(
    conn: duckdb.DuckDBPyConnection,
    *,
    slug: str,
    hypothesis: str,
    manipulated: str,
    condition_a: str,
    condition_b: str,
    outcome_metric: str,
    min_effect: float,
    outcome_direction: str = "higher_better",
    design: str = "randomized_alternating",
    min_per_arm: int = 6,
    washout_hours: int = 0,
    started_on: date | None = None,
    planned_end: date | None = None,
    notes: str | None = None,
    actuation_target_kind: str | None = None,
    actuation_target_key: str | None = None,
    actuation_direction: str | None = None,
    actuation_magnitude_pct: float | None = None,
    actuation_cap_pct: float | None = None,
    adherence_tag_a: str | None = None,
    adherence_tag_b: str | None = None,
    queued: bool = False,
) -> str:
    """Register a study before any data is collected. Returns the experiment id.

    ``queued=True`` stores it as ``approved``: it waits for its lane (see
    `shc.lab_queue`) and starts, with its own start date, when the lane is free.
    A study registered active into a lane that already has one is refused.

    ``washout_hours`` excludes outcomes from scoring when the other arm may have been
    in effect less than that long ago (see `_washout_days`). Arms are logged by day, so
    24 or less excludes nothing.

    ``min_effect`` is the smallest effect worth acting on (in outcome units) and
    is REQUIRED, not optional: it is what makes a REFUTED verdict possible at
    all (see `score()` — `refuted` requires `min_effect > 0` structurally), and
    at the default of 0.0 the study can never be refuted and CONFIRMS on a
    trivially small effect the moment p clears alpha. A study that can't be
    wrong isn't a test of anything — state the smallest effect worth acting on
    before looking at data, not after.

    The ``actuation_*`` params declare — BEFORE any data is collected — which
    concrete decision variable a CONFIRMED verdict may move, and by how much
    at most. All five are optional but ALL-OR-NOTHING: a study with no
    actuation declared stays prompt-only (the legacy behavior); a study that
    declares one must declare all five. See migration 0074 for the target
    vocabulary and `training.self_learning.read_active_prior_actuations` /
    `autoregulation.weekly_prescription` for how a CONFIRMED result is applied.

    Worked example: an experiment on pre-lift caffeine's effect on bench e1RM
    might declare ``actuation_target_kind="volume_target"``,
    ``actuation_target_key="chest"``, ``actuation_direction="+"``,
    ``actuation_magnitude_pct=10``, ``actuation_cap_pct=10`` — if CONFIRMED,
    chest's weekly set target scales by 1.10 (clamped to MRV) while the prior
    stays active.

    Raises:
        ValueError: if ``min_effect`` is not strictly positive, ``washout_hours`` is
            negative, or the
            actuation fields are partially declared / use an unrecognized
            target_kind or direction / have a non-positive magnitude or cap /
            declare a magnitude exceeding the cap, or the study cannot answer
            (see `_check_answerable`).
    """
    if design not in _DESIGNS:
        raise ValueError(f"design must be one of {_DESIGNS}, got {design!r}")
    # Scoring reads only the exact string "lower_better"; anything else scored as
    # higher_better, so a typo silently tested the opposite hypothesis.
    if outcome_direction not in _DIRECTIONS:
        raise ValueError(
            f"outcome_direction must be one of {_DIRECTIONS}, got {outcome_direction!r}"
        )
    if washout_hours < 0:
        raise ValueError(f"washout_hours must be >= 0, got {washout_hours}")
    if min_effect <= 0:
        raise ValueError(
            f"min_effect must be > 0 (got {min_effect}) — a study preregistered at "
            "min_effect=0 can never be REFUTED and trivially CONFIRMS; state the "
            "smallest effect worth acting on before collecting data."
        )
    actuation_fields = (
        actuation_target_kind, actuation_target_key, actuation_direction,
        actuation_magnitude_pct, actuation_cap_pct,
    )
    n_declared = sum(f is not None for f in actuation_fields)
    if 0 < n_declared < len(actuation_fields):
        raise ValueError(
            "actuation fields are all-or-nothing: declare target_kind, target_key, "
            "direction, magnitude_pct, AND cap_pct together, or none of them"
        )
    if n_declared == len(actuation_fields):
        if actuation_target_kind not in ACTUATION_TARGET_KINDS:
            raise ValueError(
                f"actuation_target_kind must be one of {sorted(ACTUATION_TARGET_KINDS)}, "
                f"got {actuation_target_kind!r}"
            )
        if actuation_direction not in ACTUATION_DIRECTIONS:
            raise ValueError(
                f"actuation_direction must be one of {sorted(ACTUATION_DIRECTIONS)}, "
                f"got {actuation_direction!r}"
            )
        if actuation_magnitude_pct <= 0 or actuation_cap_pct <= 0:  # type: ignore[operator]
            raise ValueError("actuation_magnitude_pct and actuation_cap_pct must be > 0")
        if actuation_magnitude_pct > actuation_cap_pct:  # type: ignore[operator]
            raise ValueError(
                f"actuation_magnitude_pct ({actuation_magnitude_pct}) must not exceed "
                f"actuation_cap_pct ({actuation_cap_pct})"
            )
    tag_a, tag_b = _norm_tag(adherence_tag_a), _norm_tag(adherence_tag_b)
    if design == "randomized_per_session":
        if not (tag_a and tag_b):
            raise ValueError(
                "randomized_per_session needs adherence_tag_a and adherence_tag_b: the "
                "words written in the Hevy session note to record which arm was followed"
            )
        if tag_a == tag_b:
            raise ValueError("adherence_tag_a and adherence_tag_b must be distinct")
    if design == "randomized_per_session" and _outcome_exercise(outcome_metric) is None:
        raise ValueError(
            "randomized_per_session needs an exercise outcome (top_set_e1rm:<lift> or "
            f"e1rm_delta_2wk:<lift>), got {outcome_metric!r}: arms are assigned per "
            "session of that lift"
        )
    _check_answerable(
        conn,
        outcome_metric=outcome_metric,
        min_effect=min_effect,
        design=design,
        slug=slug,
        washout_hours=washout_hours,
    )
    if design in _RANDOMIZED and not queued:
        busy = conn.execute(
            "SELECT slug FROM experiments WHERE status = 'active' AND design = ?", [design]
        ).fetchone()
        if busy:
            raise ValueError(
                f"the {design} lane already runs {busy[0]!r}: one active study per lane. "
                "Register this one with queued=True to start when the lane frees"
            )
    started = started_on or date.today()
    conn.execute(
        """
        INSERT INTO experiments
            (slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric,
             outcome_direction, design, min_per_arm, min_effect, washout_hours, started_on,
             planned_end, notes, actuation_target_kind, actuation_target_key,
             actuation_direction, actuation_magnitude_pct, actuation_cap_pct, autolog_from,
             adherence_tag_a, adherence_tag_b, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric,
            outcome_direction, design, min_per_arm, min_effect, washout_hours, started.isoformat(),
            planned_end.isoformat() if planned_end else None, notes,
            actuation_target_kind, actuation_target_key, actuation_direction,
            actuation_magnitude_pct, actuation_cap_pct,
            # A new randomized study's assignment is in the plan from day one.
            started.isoformat() if design in _RANDOMIZED and not queued else None,
            tag_a, tag_b, "approved" if queued else "active",
        ],
    )
    row = conn.execute("SELECT id FROM experiments WHERE slug = ?", [slug]).fetchone()
    assert row is not None
    return str(row[0])


def load(conn: duckdb.DuckDBPyConnection, exp_id: str) -> Experiment | None:
    row = conn.execute(
        "SELECT id, slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric, "
        "outcome_direction, design, min_per_arm, min_effect, washout_hours, started_on, status, "
        "actuation_target_kind, actuation_target_key, actuation_direction, "
        "actuation_magnitude_pct, actuation_cap_pct, adherence_tag_a, adherence_tag_b "
        "FROM experiments WHERE id = ? OR slug = ?",
        [exp_id, exp_id],
    ).fetchone()
    if not row:
        return None
    started = row[12] if isinstance(row[12], date) else date.fromisoformat(str(row[12]))
    return Experiment(
        id=str(row[0]), slug=row[1], hypothesis=row[2], manipulated=row[3], condition_a=row[4],
        condition_b=row[5], outcome_metric=row[6], outcome_direction=row[7], design=row[8],
        min_per_arm=int(row[9]), min_effect=float(row[10]), washout_hours=int(row[11]),
        started_on=started, status=row[13],
        actuation_target_kind=row[14], actuation_target_key=row[15],
        actuation_direction=row[16],
        actuation_magnitude_pct=float(row[17]) if row[17] is not None else None,
        actuation_cap_pct=float(row[18]) if row[18] is not None else None,
        adherence_tag_a=row[19], adherence_tag_b=row[20],
    )


# ── Assignment (deterministic + balanced, fixed before outcomes) ─────────────


def arm_for_day(slug: str, started_on: date, day: date) -> str:
    """Assign 'A' or 'B' for a given day — block-balanced randomized alternating.

    Days are grouped into blocks of two; a coin seeded by (slug, block) decides
    which position in the block is the intervention. This yields exactly one A and
    one B per block (balanced) while the sequence is unpredictable, and — because
    it is a pure function of (slug, day) — the assignment is fixed the moment the
    study is registered and can never be reverse-engineered after seeing outcomes.
    """
    idx = (day - started_on).days
    if idx < 0:
        raise ValueError("day precedes the experiment start")
    block, pos = divmod(idx, 2)
    coin = int(hashlib.sha256(f"{slug}:{block}".encode()).hexdigest(), 16) % 2
    return "B" if pos == coin else "A"


def arm_for_session(slug: str, n: int) -> str:
    """Assign 'A' or 'B' to the n-th (0-based) session of the outcome lift.

    Same block-of-two balance as `arm_for_day`, but the unit is the session, not
    the calendar day, so a lift programmed twice a week still gets one A and one B
    per pair. A pure function of (slug, n): fixed at registration, unguessable
    from outcomes.
    """
    if n < 0:
        raise ValueError("session index must be >= 0")
    block, pos = divmod(n, 2)
    coin = int(hashlib.sha256(f"{slug}:session:{block}".encode()).hexdigest(), 16) % 2
    return "B" if pos == coin else "A"


def _outcome_exercise(metric: str) -> str | None:
    kind, _, arg = metric.partition(":")
    return arg if kind in ("top_set_e1rm", "e1rm_delta_2wk") and arg else None


def _session_days(conn: duckdb.DuckDBPyConnection, exercise: str, since: date) -> list[date]:
    """Distinct days with a working set of `exercise` since `since`, oldest first."""
    rows = conn.execute(
        "SELECT DISTINCT day_d FROM workout_sets_dedup WHERE exercise = ? "
        "AND NOT COALESCE(is_warmup, FALSE) AND day_d >= ? ORDER BY day_d",
        [exercise, since.isoformat()],
    ).fetchall()
    return [r[0] if isinstance(r[0], date) else date.fromisoformat(str(r[0])) for r in rows]


def session_assignment(conn: duckdb.DuckDBPyConnection, slug: str, on_day: date) -> str:
    """Arm for the outcome lift's occurrence that falls on `on_day`.

    The index is the count of the lift's sessions logged since registration and
    before `on_day`, so it is the arm of the next occurrence if none is logged
    yet and of that day's own session if one is.
    """
    exp = load(conn, slug)
    if exp is None or exp.design != "randomized_per_session":
        raise ValueError(f"{slug!r} is not a per-session study")
    exercise = _outcome_exercise(exp.outcome_metric)
    assert exercise is not None
    n = sum(1 for d in _session_days(conn, exercise, exp.started_on) if d < on_day)
    return arm_for_session(exp.slug, n)


def log_day(
    conn: duckdb.DuckDBPyConnection,
    exp_id: str,
    day: date,
    *,
    adhered: bool | None = True,
    note: str | None = None,
) -> str:
    """Record adherence for a day. The assigned arm is computed, not chosen."""
    exp = load(conn, exp_id)
    if exp is None:
        raise ValueError(f"no experiment {exp_id!r}")
    if exp.design == "randomized_per_session":
        arm = session_assignment(conn, exp.slug, day)
    else:
        arm = arm_for_day(exp.slug, exp.started_on, day)
    conn.execute(
        """
        INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, note)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (experiment_id, day) DO UPDATE SET
            assigned_arm = excluded.assigned_arm,
            adhered      = excluded.adhered,
            note         = excluded.note
        """,
        [exp.id, day.isoformat(), arm, adhered, note],
    )
    return arm



def autolog_randomized(conn: duckdb.DuckDBPyConnection, exp_id: str, today: date | None = None) -> int:
    """Log every day of a randomized study at its assigned arm, without anyone pressing a button.

    Intention-to-treat: a day counts as following its assignment unless it was
    flagged otherwise through ``log_day(adhered=False)``. That biases the
    estimate toward no effect if assignments are sometimes skipped, never
    toward a false one. Days start at ``autolog_from`` (when the assignment
    first appeared in the plan), never earlier, and existing rows are kept.

    Returns:
        How many days were added.
    """
    row = conn.execute(
        "SELECT slug, started_on, autolog_from, design, outcome_metric "
        "FROM experiments WHERE id = ?",
        [exp_id],
    ).fetchone()
    if row is None or row[2] is None:
        return 0
    slug = row[0]
    if row[3] == "randomized_per_session":
        return _autolog_sessions(conn, exp_id, slug, row[1], row[2], row[4], today)
    started = row[1] if isinstance(row[1], date) else date.fromisoformat(str(row[1]))
    day = row[2] if isinstance(row[2], date) else date.fromisoformat(str(row[2]))
    today = today or date.today()
    have = {
        r[0] if isinstance(r[0], date) else date.fromisoformat(str(r[0]))
        for r in conn.execute("SELECT day FROM experiment_log WHERE experiment_id = ?", [exp_id]).fetchall()
    }
    added = 0
    while day < today:
        if day not in have:
            conn.execute(
                "INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, note) "
                "VALUES (?, ?, ?, TRUE, 'auto: assumed followed (intention-to-treat)')",
                [exp_id, day.isoformat(), arm_for_day(slug, started, day)],
            )
            added += 1
        day += timedelta(days=1)
    return added


_UNKNOWN_NOTE = "auto: session logged, adherence unknown (no tag in the Hevy note)"


def _norm_tag(tag: str | None) -> str | None:
    t = (tag or "").strip().lower()
    if t and not re.fullmatch(r"[a-z0-9_]+", t):
        raise ValueError(f"adherence tag {tag!r} must be one word of letters, digits or _")
    return t or None


def hevy_session_text(conn: duckdb.DuckDBPyConnection, exercise: str, day: date) -> str:
    """The Hevy workout description plus the outcome exercise's own note for `day`.

    Hevy's workout description lands in ``workouts.notes`` and each exercise's note
    in ``workout_sets.exercise_notes`` (ingest/hevy.py); either can carry the tag.
    """
    rows = conn.execute(
        "SELECT DISTINCT w.notes, ws.exercise_notes FROM workout_sets ws "
        "JOIN workouts w ON w.id = ws.workout_id "
        "WHERE w.source = 'hevy' AND ws.exercise = ? AND w.started_at::DATE = ?",
        [exercise, day.isoformat()],
    ).fetchall()
    return " ".join(t for r in rows for t in r if t)


def session_adherence(text: str, assigned: str, tag_a: str, tag_b: str) -> bool | None:
    """Did the session follow its assignment, per the tag in its note?

    None when no tag (or both) is present, False when the tag names the other arm.
    Tags match whole words, case-insensitively, so ``caf`` never matches ``nocaf``,
    ``no-caf`` or ``café`` (a hyphen or a non-ASCII letter belongs to the word).
    """
    words = set(re.findall(r"[\w-]+", text.casefold()))
    has_a, has_b = tag_a in words, tag_b in words
    if has_a == has_b:
        return None
    return (assigned == "A") == has_a


def _autolog_sessions(
    conn: duckdb.DuckDBPyConnection,
    exp_id: str,
    slug: str,
    started: date | str,
    autolog_from: date | str,
    metric: str,
    today: date | None,
) -> int:
    """One log row per logged session of the outcome lift, at its assigned arm.

    Adherence is read from the session's Hevy note tag, never assumed: no tag
    leaves it unknown (NULL), which the scorer excludes and reports. Rows still
    unknown from an earlier run are re-read, so a tag added later counts; a row
    set by hand (``log_day``) is never touched.
    """
    started = started if isinstance(started, date) else date.fromisoformat(str(started))
    frm = autolog_from if isinstance(autolog_from, date) else date.fromisoformat(str(autolog_from))
    today = today or date.today()
    exercise = _outcome_exercise(metric)
    assert exercise is not None
    tags = conn.execute(
        "SELECT adherence_tag_a, adherence_tag_b FROM experiments WHERE id = ?", [exp_id]
    ).fetchone()
    tag_a, tag_b = (tags or (None, None))
    have = {
        r[0] if isinstance(r[0], date) else date.fromisoformat(str(r[0])): (r[1], r[2])
        for r in conn.execute(
            "SELECT day, adhered, note FROM experiment_log WHERE experiment_id = ?", [exp_id]
        ).fetchall()
    }
    added = 0
    for n, day in enumerate(_session_days(conn, exercise, started)):
        if day < frm or day > today:
            continue
        arm = arm_for_session(slug, n)
        adhered = (
            session_adherence(hevy_session_text(conn, exercise, day), arm, tag_a, tag_b)
            if tag_a and tag_b
            else None
        )
        note = "auto: adherence from Hevy session tag" if adhered is not None else _UNKNOWN_NOTE
        if day not in have:
            conn.execute(
                "INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, note) "
                "VALUES (?, ?, ?, ?, ?)",
                [exp_id, day.isoformat(), arm, adhered, note],
            )
            added += 1
        elif str(have[day][1] or "").startswith("auto:") and have[day][0] != adhered:
            conn.execute(
                "UPDATE experiment_log SET adhered = ?, note = ? "
                "WHERE experiment_id = ? AND day = ?",
                [adhered, note, exp_id, day.isoformat()],
            )
    return added


def todays_assignments(conn: duckdb.DuckDBPyConnection, day: date | None = None) -> list[dict]:
    """Each active randomized study's condition for `day`, for the plan to carry.

    Per-session studies carry the arm of the outcome lift's next occurrence
    (`design`, `exercise` let the planner apply it only when that lift is programmed).
    """
    day = day or date.today()
    out = []
    for exp_id, slug, hyp, cond_a, cond_b, started, design in conn.execute(
        "SELECT id, slug, hypothesis, condition_a, condition_b, started_on, design "
        "FROM experiments WHERE status = 'active' "
        "AND design IN ('randomized_alternating', 'randomized_per_session')"
    ).fetchall():
        start = started if isinstance(started, date) else date.fromisoformat(str(started))
        entry: dict = {"id": str(exp_id), "slug": slug, "hypothesis": hyp, "design": design}
        if design == "randomized_per_session":
            arm = session_assignment(conn, slug, day)
            row = conn.execute(
                "SELECT outcome_metric FROM experiments WHERE id = ?", [exp_id]
            ).fetchone()
            entry["exercise"] = _outcome_exercise(row[0]) if row else None
        else:
            arm = arm_for_day(slug, start, day)
        entry |= {"arm": arm, "condition": cond_b if arm == "B" else cond_a}
        out.append(entry)
    return out

def held_benchmark_lifts(conn: duckdb.DuckDBPyConnection) -> set[str]:
    """Outcome lifts of active per-session (weekly-lane) studies.

    While one runs, its lift must stay in place twice a week: rotating or
    swapping it out mid-study would change the unit being measured.
    """
    rows = conn.execute(
        "SELECT outcome_metric FROM experiments "
        "WHERE status = 'active' AND design = 'randomized_per_session'"
    ).fetchall()
    return {ex for r in rows if (ex := _outcome_exercise(r[0]))}


# ── Outcome extraction from the live data stream ─────────────────────────────


def _top_set_e1rm(conn: duckdb.DuckDBPyConnection, exercise: str, day: date) -> float | None:
    """Best working-set Epley e1RM for an exercise on a day, the engine's way.

    Per-hand load and RIR-adjusted reps come from `load_mechanics`, the same
    expressions every other e1RM path uses (invariants 13 and 19): a raw
    weight here read a logging-convention change as a 47% strength drop.
    """
    from shc.training.load_mechanics import effective_reps_sql, per_hand_sql

    row = conn.execute(
        f"""
        SELECT MAX(({per_hand_sql("weight_kg", "exercise", "day_d")})
                   * (1 + {effective_reps_sql("reps", "rpe")} / 30.0))
        FROM workout_sets_dedup
        WHERE exercise = ? AND day_d = ? AND NOT COALESCE(is_warmup, FALSE)
          AND weight_kg > 0 AND reps > 0
        """,
        [exercise, day.isoformat()],
    ).fetchone()
    return float(row[0]) if row and row[0] is not None else None


def _next_morning(
    conn: duckdb.DuckDBPyConnection, column: str, day: date
) -> float | None:
    """A recovery column measured the morning AFTER `day`.

    The manipulation happens during a day; its effect on autonomic state shows
    up in the next morning's reading, so day+1 is the correct join and day is
    an off-by-one that would smear the effect across arms.
    """
    row = conn.execute(
        f"SELECT {column} FROM recovery WHERE date = ? AND {column} IS NOT NULL",  # noqa: S608
        [(day + timedelta(days=1)).isoformat()],
    ).fetchone()
    return float(row[0]) if row and row[0] is not None else None


# Outcome metrics the scorer can actually resolve. `suggest()` validates against
# this set: until it did, the generator was proposing studies whose outcome
# metric _outcome_value() raises on, so four of five active studies were
# structurally incapable of ever producing a result — they accumulated for
# seven weeks and could never have scored no matter how faithfully logged.
SUPPORTED_OUTCOME_METRICS = frozenset(
    {
        "hrv_next_morning",
        "recovery_score_next_day",
        "top_set_e1rm",
        "deep_sleep_min",
        "sleep_efficiency_pct",
        "rhr_next_morning",
    }
)

# Daily sleep outcomes: the same sleep columns the research feature store reads,
# keyed by the morning the night ends on (`night_date`).
_SLEEP_COLUMNS = {"deep_sleep_min": "sws_min", "sleep_efficiency_pct": "sleep_efficiency_pct"}


def _sleep_after(
    conn: duckdb.DuckDBPyConnection, column: str, day: date
) -> float | None:
    """A main-sleep column for the night that follows behaviour day `day`.

    `night_date` is the morning you woke, so behaviour day D is night_date D+1.
    """
    row = conn.execute(
        f"SELECT MAX({column}) FROM sleep WHERE night_date = ? "  # noqa: S608
        "AND NOT COALESCE(is_nap, FALSE)",
        [(day + timedelta(days=1)).isoformat()],
    ).fetchone()
    return float(row[0]) if row and row[0] is not None else None


def _rhr_after(conn: duckdb.DuckDBPyConnection, day: date) -> float | None:
    """Resting HR the morning after `day`, as the feature store reads it (rhr > 0)."""
    row = conn.execute(
        "SELECT AVG(rhr) FROM recovery WHERE date = ? AND rhr > 0",
        [(day + timedelta(days=1)).isoformat()],
    ).fetchone()
    return float(row[0]) if row and row[0] is not None else None


def _e1rm_delta_2wk(
    conn: duckdb.DuckDBPyConnection, exercise: str, day: date
) -> float | None:
    """Change in weekly e1RM for `exercise` from `day`'s week to two weeks on.

    The dose question is about CHANGE, not level. Comparing e1RM levels between
    a high-set week and a low-set week measures the training trend, not the
    dose: e1RM drifts upward over a training block, so whichever arm happened to
    fall later would win regardless of dose.
    """
    week = day - timedelta(days=day.weekday())
    rows = conn.execute(
        """
        SELECT week_start::DATE, e1rm_kg FROM exercise_weekly_e1rm
        WHERE lower(exercise) = lower(?) AND e1rm_kg IS NOT NULL
          AND week_start::DATE IN (?, ?)
        """,
        [exercise, week.isoformat(), (week + timedelta(weeks=2)).isoformat()],
    ).fetchall()
    found = {r[0]: float(r[1]) for r in rows}
    start, end = found.get(week), found.get(week + timedelta(weeks=2))
    if start is None or end is None:
        return None
    return end - start


def _outcome_value(conn: duckdb.DuckDBPyConnection, metric: str, day: date) -> float | None:
    """Resolve one day's outcome for a metric spec."""
    kind, _, arg = metric.partition(":")
    if kind == "top_set_e1rm" and arg:
        return _top_set_e1rm(conn, arg, day)
    if kind == "hrv_next_morning":
        return _next_morning(conn, "hrv", day)
    if kind == "recovery_score_next_day":
        return _next_morning(conn, "score", day)
    if kind == "e1rm_delta_2wk" and arg:
        return _e1rm_delta_2wk(conn, arg, day)
    if kind in _SLEEP_COLUMNS:
        return _sleep_after(conn, _SLEEP_COLUMNS[kind], day)
    if kind == "rhr_next_morning":
        return _rhr_after(conn, day)
    raise ValueError(f"unsupported outcome metric {metric!r}")


def refresh_outcomes(conn: duckdb.DuckDBPyConnection, exp_id: str) -> int:
    """Fill outcome_value for every logged day from the data stream. Returns n filled."""
    exp = load(conn, exp_id)
    if exp is None:
        raise ValueError(f"no experiment {exp_id!r}")
    days = conn.execute(
        "SELECT day FROM experiment_log WHERE experiment_id = ?", [exp.id]
    ).fetchall()
    filled = 0
    for (d,) in days:
        day = d if isinstance(d, date) else date.fromisoformat(str(d))
        val = _outcome_value(conn, exp.outcome_metric, day)
        if val is not None:
            conn.execute(
                "UPDATE experiment_log SET outcome_value = ? WHERE experiment_id = ? AND day = ?",
                [val, exp.id, day.isoformat()],
            )
            filled += 1
    return filled


# ── Observational classification ─────────────────────────────────────────────
#
# Studies whose arms describe conditions the subject cannot be told to adopt
# ("<7h sleep", "2 pickleball sessions in 3 days") are classified from what
# actually happened rather than assigned by arm_for_day(). Mixing the two is
# what left four studies unanswerable for seven weeks: their arm LABELS were
# observational while their arm ASSIGNMENT was a hash of the date, so logging
# adherence against the hash would file an 8.4h night under "<7h sleep".
#
# DAY ALIGNMENT — the part that is easy to get silently wrong.
# Every classifier returns the BEHAVIOUR day: the day the manipulation
# happened. Outcome extractors read behaviour_day + 1. For activity that is
# natural (you train on D, HRV responds on the morning of D+1). For sleep it is
# not: `sleep.night_date` is the morning you woke, and `recovery.date` equals
# it (869 of 916 rows at lag 0), so the night recorded as night_date=D is the
# behaviour of D-1 and its "next morning" is D. Classifying sleep at night_date
# would pair each night with the FOLLOWING night's HRV.


def _classify_sleep_hours(conn: duckdb.DuckDBPyConnection, day: date) -> str | None:
    """<7.0h → A, ≥8.0h → B. `day` is the behaviour day; the night ends on day+1."""
    row = conn.execute(
        """
        SELECT DATE_DIFF('minute', ts_in, ts_out) / 60.0
        FROM sleep WHERE night_date = ? AND is_nap = FALSE
        ORDER BY DATE_DIFF('minute', ts_in, ts_out) DESC LIMIT 1
        """,
        [(day + timedelta(days=1)).isoformat()],
    ).fetchone()
    if row is None or row[0] is None:
        return None
    hours = float(row[0])
    if hours < 7.0:
        return "A"
    if hours >= 8.0:
        return "B"
    return None  # the 7.0–8.0 middle is deliberately excluded, not forced


def _classify_pickleball_density(conn: duckdb.DuckDBPyConnection, day: date) -> str | None:
    """Sessions in the trailing 3 days including `day`: 1 → A, ≥2 → B, 0 → excluded."""
    row = conn.execute(
        """
        SELECT COUNT(DISTINCT date) FROM cardio_sessions
        WHERE lower(modality) LIKE '%pickle%' AND date BETWEEN ? AND ?
        """,
        [(day - timedelta(days=2)).isoformat(), day.isoformat()],
    ).fetchone()
    n = int(row[0]) if row and row[0] is not None else 0
    if n == 1:
        return "A"
    if n >= 2:
        return "B"
    return None


def _classify_training_spacing(conn: duckdb.DuckDBPyConnection, day: date) -> str | None:
    """Strength day preceded by a strength day → A (consecutive); otherwise → B
    (spaced). Non-strength days are not members of either arm."""
    def lifted(d: date) -> bool:
        row = conn.execute(
            """
            SELECT COUNT(*) FROM workouts
            WHERE CAST(started_at AS DATE) = ?
              AND lower(COALESCE(sport_name, kind, '')) NOT LIKE '%pickle%'
            """,
            [d.isoformat()],
        ).fetchone()
        return bool(row and row[0])

    if not lifted(day):
        return None
    return "A" if lifted(day - timedelta(days=1)) else "B"


# Foster-style dose arms for a single exercise. Deliberately leaves a GAP
# between the arms (nothing is classified at 1-2 or exactly at the boundary
# beyond these bands): adjacent-dose weeks carry most of the noise and none of
# the contrast, and a study whose arms touch is measuring rounding.
_DOSE_ARM_A = (3, 5)
_DOSE_ARM_B = (6, 9)


def _classify_weekly_set_dose(
    conn: duckdb.DuckDBPyConnection, exercise: str, day: date
) -> str | None:
    """Arm for the WEEK containing `day`, by working sets of one exercise.

    Returns a value ONLY on the week's Monday. Every day of a week shares that
    week's dose, so classifying all seven would write seven copies of one
    observation into `experiment_log` — inflating n sevenfold with perfectly
    correlated rows and shrinking the p-value on data that does not exist. One
    week, one row.
    """
    if day.weekday() != 0:
        return None
    row = conn.execute(
        """
        SELECT COUNT(*) FROM workouts w JOIN workout_sets s ON s.workout_id = w.id
        WHERE lower(s.exercise) = lower(?) AND s.is_warmup = FALSE
          AND s.weight_kg > 0 AND s.reps > 0
          AND w.started_at::DATE >= ? AND w.started_at::DATE < ?
        """,
        [exercise, day.isoformat(), (day + timedelta(days=7)).isoformat()],
    ).fetchone()
    n = int(row[0]) if row else 0
    if _DOSE_ARM_A[0] <= n <= _DOSE_ARM_A[1]:
        return "A"
    if _DOSE_ARM_B[0] <= n <= _DOSE_ARM_B[1]:
        return "B"
    return None


OBSERVATIONAL_CLASSIFIERS = {
    "sleep_hours": _classify_sleep_hours,
    "pickleball_sessions_3d": _classify_pickleball_density,
    "training_spacing": _classify_training_spacing,
}

# Classifiers that take an argument, addressed as "kind:arg" in `manipulated` —
# the same convention `_outcome_value` already uses for outcome metrics, so a
# study can name the exercise it is about without a registry entry per lift.
PARAMETRIC_CLASSIFIERS = {
    "weekly_set_dose": _classify_weekly_set_dose,
}


def _resolve_classifier(manipulated: str):
    """Look up a classifier, supporting both plain and `kind:arg` forms."""
    plain = OBSERVATIONAL_CLASSIFIERS.get(manipulated)
    if plain is not None:
        return plain
    kind, _, arg = manipulated.partition(":")
    factory = PARAMETRIC_CLASSIFIERS.get(kind)
    if factory is None or not arg:
        return None
    return lambda conn, day: factory(conn, arg, day)


def backfill_observational(
    conn: duckdb.DuckDBPyConnection, exp_id: str, *, through: date | None = None
) -> dict[str, int]:
    """Classify every day since `started_on` from ingested data and log it.

    Only for design='observational'. Refuses randomized studies outright: their
    arm is assigned, not observed, and writing observed arms into one would
    silently destroy the randomisation the design exists to provide.
    """
    exp = load(conn, exp_id)
    if exp is None:
        raise ValueError(f"no experiment {exp_id!r}")
    if exp.design != "observational":
        raise ValueError(
            f"{exp.slug} is design={exp.design!r}; backfill is only valid for "
            "observational studies (a randomized arm is assigned, not observed)"
        )
    classify = _resolve_classifier(exp.manipulated)
    if classify is None:
        raise ValueError(f"no observational classifier for {exp.manipulated!r}")

    end = through or date.today()
    counts = {"A": 0, "B": 0, "excluded": 0}
    day = exp.started_on
    while day <= end:
        arm = classify(conn, day)
        if arm is None:
            counts["excluded"] += 1
        else:
            conn.execute(
                """
                INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, note)
                VALUES (?, ?, ?, TRUE, 'observational: classified from ingested data')
                ON CONFLICT (experiment_id, day) DO UPDATE SET
                    assigned_arm = excluded.assigned_arm,
                    adhered      = excluded.adhered,
                    note         = excluded.note
                """,
                [exp.id, day.isoformat(), arm],
            )
            counts[arm] += 1
        day += timedelta(days=1)
    return counts


# ── Scoring ──────────────────────────────────────────────────────────────────


def _permutation_p(a: list[float], b: list[float], slug: str, n_iter: int = 5000) -> float:
    """Two-sided permutation (randomization) test on mean(B) − mean(A).

    The correct significance test for n-of-1: it makes no normality assumption and
    is DEFINED even when an arm has zero within-arm variance (where Welch's t is
    not — a perfectly consistent effect is the *strongest* evidence, and this test
    says so). Exact enumeration of every label split when the count is small; a
    seeded Monte-Carlo approximation otherwise. p is never 0 (the observed split
    always counts), so it can't manufacture false certainty.
    """
    import itertools
    import math
    import random

    pooled = a + b
    n, k = len(pooled), len(a)
    obs = abs(sum(b) / len(b) - sum(a) / len(a))
    total = math.comb(n, k)
    if total <= 20_000:  # exact — every way to split the pooled data into two arms
        ge = 0
        for combo in itertools.combinations(range(n), k):
            idx = set(combo)
            ga = [pooled[i] for i in idx]
            gb = [pooled[i] for i in range(n) if i not in idx]
            if abs(sum(gb) / len(gb) - sum(ga) / len(ga)) >= obs - 1e-9:
                ge += 1
        return round(ge / total, 4)
    # Monte Carlo (add-one smoothing so p is bounded away from 0).
    seed = int(hashlib.sha256(slug.encode()).hexdigest(), 16) % (2**32)
    rng = random.Random(seed)
    ge = 0
    for _ in range(n_iter):
        perm = pooled[:]
        rng.shuffle(perm)
        if abs(sum(perm[k:]) / (n - k) - sum(perm[:k]) / k) >= obs - 1e-9:
            ge += 1
    return round((ge + 1) / (n_iter + 1), 4)


def _bootstrap_ci(a: list[float], b: list[float], slug: str) -> tuple[float, float]:
    """Seeded percentile bootstrap 95% CI on mean(B) − mean(A)."""
    import random

    seed = int(hashlib.sha256(slug.encode()).hexdigest(), 16) % (2**32)
    rng = random.Random(seed)
    diffs: list[float] = []
    for _ in range(_BOOTSTRAP_N):
        ra = [rng.choice(a) for _ in a]
        rb = [rng.choice(b) for _ in b]
        diffs.append(mean(rb) - mean(ra))
    diffs.sort()
    lo = diffs[int(0.025 * (len(diffs) - 1))]
    hi = diffs[int(0.975 * (len(diffs) - 1))]
    return round(lo, 4), round(hi, 4)


_NORMAL = NormalDist()
# Two-sided alpha plus 80% power, the conventional a-priori design point.
_POWER_Z = _NORMAL.inv_cdf(1 - _ALPHA / 2) + _NORMAL.inv_cdf(0.80)
# Days of arm accrual used to project when a study can answer.
_PACE_WINDOW_DAYS = 60


def _design_effect(series: list[tuple[date, float]]) -> float:
    """Variance inflation (1+ρ)/(1−ρ) from the lag-1 autocorrelation of
    consecutive days. Today's HRV resembles yesterday's, so n days carry less
    information than n independent draws; 1.0 means no inflation."""
    s = sorted(series)
    if len(s) < 10:
        return 1.0
    m = mean(v for _, v in s)
    var = sum((v - m) ** 2 for _, v in s) / len(s)
    pairs = [
        (s[i - 1][1], s[i][1]) for i in range(1, len(s)) if (s[i][0] - s[i - 1][0]).days == 1
    ]
    if var == 0 or len(pairs) < 5:
        return 1.0
    rho = sum((a - m) * (b - m) for a, b in pairs) / len(pairs) / var
    rho = min(max(rho, 0.0), 0.9)
    return (1 + rho) / (1 - rho)


def _arm_residuals(rows: list[tuple[date, str, float]]) -> list[tuple[date, float]]:
    """Each day's outcome minus its own arm's mean. Carryover must be measured
    without the treatment effect: arms run in blocks, so the effect alone would
    make neighbouring days look alike and read as autocorrelation."""
    by_arm: dict[str, list[float]] = {}
    for _, arm, v in rows:
        by_arm.setdefault(arm, []).append(v)
    means = {arm: mean(vs) for arm, vs in by_arm.items()}
    return [(d, v - means[arm]) for d, arm, v in rows]


# ponytail: design-effect inflation of a permutation p and a bootstrap CI is an
# approximation; move to a block bootstrap once randomized arms run in blocks.
def _inflate_p(p: float, design_effect: float) -> float:
    """Two-sided p re-expressed with the test statistic shrunk by √design_effect."""
    if design_effect <= 1.0 or p >= 1.0:
        return p
    z = _NORMAL.inv_cdf(1 - p / 2) / math.sqrt(design_effect)
    return round(2 * (1 - _NORMAL.cdf(z)), 4)


def _inflate_ci(effect: float, lo: float, hi: float, design_effect: float) -> tuple[float, float]:
    """Widen each side of the interval about the estimate by √design_effect."""
    k = math.sqrt(max(design_effect, 1.0))
    return round(effect - (effect - lo) * k, 4), round(effect + (hi - effect) * k, 4)


def _needed_per_arm(sd: float, min_effect: float, design_effect: float) -> int:
    """Days per arm to detect `min_effect` at the lab's alpha with 80% power."""
    return math.ceil(2 * (_POWER_Z * sd / min_effect) ** 2 * design_effect)


def _score_raw(conn: duckdb.DuckDBPyConnection, exp: Experiment) -> dict:
    """`_score_core` plus the count of measured sessions excluded for unknown adherence."""
    result = _score_core(conn, exp)
    row = conn.execute(
        "SELECT COUNT(*) FROM experiment_log WHERE experiment_id = ? "
        "AND adhered IS NULL AND outcome_value IS NOT NULL",
        [exp.id],
    ).fetchone()
    unknown = int(row[0]) if row else 0
    result["n_adherence_unknown"] = unknown
    if unknown and exp.design == "randomized_per_session" and result.get("summary"):
        result["summary"] += (
            f" ({unknown} sessions with unknown adherence excluded: no tag in the Hevy note)"
        )
    if result["n_washout"]:
        result["summary"] += (
            f" ({result['n_washout']} days inside the {exp.washout_hours}h washout excluded)"
        )
    return result


def _logged_washout_days(conn: duckdb.DuckDBPyConnection, exp: Experiment) -> set[date]:
    """`_washout_days` for a study's own log."""
    rows = conn.execute(
        "SELECT day, assigned_arm, adhered FROM experiment_log WHERE experiment_id = ?",
        [exp.id],
    ).fetchall()
    return _washout_days(rows, exp.washout_hours)


def _score_core(conn: duckdb.DuckDBPyConnection, exp: Experiment) -> dict:
    """Compute an experiment's verdict + effect + bootstrap CI WITHOUT
    persisting or emitting a prior — the pure-compute core shared by `score()`
    (single experiment, no cross-experiment correction) and `score_all()`
    (batch, Benjamini–Hochberg corrected across the batch's p-values before
    anything is written)."""
    rows = conn.execute(
        "SELECT assigned_arm, outcome_value, day FROM experiment_log "
        "WHERE experiment_id = ? AND adhered = TRUE AND outcome_value IS NOT NULL",
        [exp.id],
    ).fetchall()
    dropped = _logged_washout_days(conn, exp)
    a = [float(v) for arm, v, d in rows if arm == "A" and d not in dropped]
    b = [float(v) for arm, v, d in rows if arm == "B" and d not in dropped]
    n_a, n_b = len(a), len(b)

    result: dict = {
        "experiment_id": exp.id, "n_a": n_a, "n_b": n_b, "n_washout": len(rows) - n_a - n_b,
    }

    # A study preregistered before min_effect became required (or written
    # directly to the DB) can have min_effect<=0 — REFUTED is structurally
    # impossible for it (see the `refuted` computation below) and CONFIRMED is
    # reachable on a trivially small effect the moment p clears alpha. Flag it
    # rather than silently scoring a claim that can't be wrong.
    if exp.min_effect <= 0:
        result |= {
            "verdict": "UNFALSIFIABLE", "mean_a": None, "mean_b": None, "effect": None,
            "effect_ci_low": None, "effect_ci_high": None, "p_value": None,
            "summary": (
                f"min_effect={exp.min_effect} — this study cannot be REFUTED and "
                "would CONFIRM on any statistically significant effect regardless "
                "of size. Re-preregister with a positive min_effect to score it."
            ),
        }
        return result

    if n_a < exp.min_per_arm or n_b < exp.min_per_arm:
        result |= {
            "verdict": "INSUFFICIENT_N", "mean_a": None, "mean_b": None, "effect": None,
            "effect_ci_low": None, "effect_ci_high": None, "p_value": None,
            "summary": (
                f"Only {n_a}/{n_b} adhered {exp.condition_a}/{exp.condition_b} days with an "
                f"outcome — need ≥{exp.min_per_arm} per arm."
            ),
        }
        return result

    mean_a, mean_b = round(mean(a), 4), round(mean(b), 4)
    effect = round(mean_b - mean_a, 4)
    # Both tests assume independent days; correct for day-to-day autocorrelation. It is
    # estimated on washout days too: dropping them leaves too few consecutive pairs.
    de = _design_effect(_arm_residuals([(d, arm, float(v)) for arm, v, d in rows]))
    p = _inflate_p(_permutation_p(a, b, exp.slug), de)
    ci_low, ci_high = _inflate_ci(effect, *_bootstrap_ci(a, b, exp.slug), de)

    ci_excludes_zero = ci_low > 0 or ci_high < 0
    significant = p is not None and p < _ALPHA
    meaningful = abs(effect) >= exp.min_effect
    # REFUTED requires a defined smallest-effect-of-interest: only then can the
    # whole CI sit inside the "no meaningful effect" band and rule an effect out.
    refuted = (
        exp.min_effect > 0
        and not significant
        and ci_low > -exp.min_effect
        and ci_high < exp.min_effect
    )

    # outcome_direction carries the hypothesized sign of B - A. A clear effect the
    # other way is a finding against the hypothesis, never a confirmation of it.
    in_hypothesized_direction = effect < 0 if exp.outcome_direction == "lower_better" else effect > 0

    if significant and meaningful and ci_excludes_zero and in_hypothesized_direction:
        verdict = "CONFIRMED"
    elif refuted:
        verdict = "REFUTED"
    else:
        verdict = "INCONCLUSIVE"

    result |= {
        "verdict": verdict, "mean_a": mean_a, "mean_b": mean_b, "effect": effect,
        "effect_ci_low": ci_low, "effect_ci_high": ci_high, "p_value": p,
        "summary": (
            f"{exp.condition_b} vs {exp.condition_a} on {exp.outcome_metric}: "
            f"Δ={effect:+g} (95% CI {ci_low:+g}..{ci_high:+g}), p={p}, "
            f"n={n_a}/{n_b}, design effect ×{de:.2f}. → {verdict}"
        ),
    }
    return result


def _finalize_score(conn: duckdb.DuckDBPyConnection, exp: Experiment, result: dict) -> dict:
    """Persist a scored result and actuate its prior — shared tail of `score()`
    and `score_all()`, called AFTER any cross-experiment correction has already
    settled the final verdict."""
    _persist_result(conn, result)
    # Observational data can't support a causal prior the planner would act on,
    # and only a running study may: re-scoring an abandoned one used to put its
    # retracted prior straight back into training.
    if (
        result["verdict"] == "CONFIRMED"
        and exp.design != "observational"
        and exp.status == "active"
    ):
        _emit_prior(
            conn, exp, result["effect"], result["effect_ci_low"], result["effect_ci_high"],
            result["mean_a"],
        )
    else:
        # A study that is no longer CONFIRMED must not keep actuating a stale prior.
        conn.execute("DELETE FROM experiment_prior WHERE experiment_id = ?", [exp.id])
    return result


def score(conn: duckdb.DuckDBPyConnection, exp_id: str) -> dict:
    """Score ONE experiment: N-gated verdict + effect + bootstrap CI, and —
    when CONFIRMED — emit a governed personal prior. Returns the result dict.

    No cross-experiment correction is applied here — scoring a single study in
    isolation has nothing to correct against. Prefer `score_all()` when scoring
    more than one experiment in the same pass; running many single-experiment
    scores back-to-back skips the Benjamini–Hochberg control that path applies.
    """
    exp = load(conn, exp_id)
    if exp is None:
        raise ValueError(f"no experiment {exp_id!r}")
    result = _score_raw(conn, exp)
    return _finalize_score(conn, exp, result)


_MIN_ABANDON_REASON = 10


def abandon(conn: duckdb.DuckDBPyConnection, slug: str, reason: str) -> Experiment:
    """Stop an active study: status -> 'abandoned', prior retracted, reason kept.

    The reason is appended to ``experiments.notes`` with the date, so the
    record of why a pre-registered study was dropped lives with the study.

    Raises:
        LookupError: no study with that slug or id.
        ValueError: the study is not active, or the reason is too short.
    """
    reason = reason.strip()
    if len(reason) < _MIN_ABANDON_REASON:
        raise ValueError(f"reason must be at least {_MIN_ABANDON_REASON} characters")
    exp = load(conn, slug)
    if exp is None:
        raise LookupError(f"no experiment {slug!r}")
    if exp.status != "active":
        raise ValueError(f"experiment {exp.slug!r} is {exp.status!r}, not active")
    note = f"abandoned {date.today().isoformat()}: {reason}"
    conn.execute(
        "UPDATE experiments SET status = 'abandoned', "
        "notes = CASE WHEN notes IS NULL OR notes = '' THEN ? ELSE notes || chr(10) || ? END "
        "WHERE id = ?",
        [note, note, exp.id],
    )
    # Same retraction _finalize_score applies to a non-confirmed study.
    conn.execute("DELETE FROM experiment_prior WHERE experiment_id = ?", [exp.id])
    log.info("selflab: abandoned %s: %s", exp.slug, reason)
    exp.status = "abandoned"
    return exp


def _apply_fdr(results: list[dict], alpha: float = _ALPHA) -> None:
    """Benjamini–Hochberg correction across concurrently-scored experiments, in
    place on `results`.

    Running N experiments through the same scoring pass without correction
    risks a false CONFIRMED verdict by chance alone as N grows — the audit
    that flagged the missing `min_effect` gate also flagged this: no
    multiplicity control across the portfolio, unlike the observational lab
    catalogue's `_apply_fdr`. A CONFIRMED verdict whose p-value doesn't clear
    the BH step-up critical value is downgraded to INCONCLUSIVE.
    """
    indexed = [(i, r["p_value"]) for i, r in enumerate(results) if r.get("p_value") is not None]
    m = len(indexed)
    if m == 0:
        return
    ordered = sorted(indexed, key=lambda t: t[1])
    max_k = 0
    for rank, (_, p) in enumerate(ordered, start=1):
        if p <= (rank / m) * alpha:
            max_k = rank
    crit_p = ordered[max_k - 1][1] if max_k > 0 else -1.0
    for r in results:
        if r.get("verdict") == "CONFIRMED" and r.get("p_value") is not None and r["p_value"] > crit_p:
            r["verdict"] = "INCONCLUSIVE"
            r["summary"] += (
                " · did not survive Benjamini–Hochberg correction across "
                f"{m} simultaneously-scored experiments — treat as suggestive, not confirmed."
            )


def score_all(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Score every active experiment together, applying Benjamini–Hochberg
    correction across the batch's p-values BEFORE any result is persisted or
    prior emitted — so a downgraded verdict never briefly writes a stale
    CONFIRMED row or prior. This is the FDR-controlled path; prefer it over
    repeated single-experiment `score()` calls whenever scoring more than one
    experiment."""
    exps = [
        load(conn, row[0])
        for row in conn.execute("SELECT id FROM experiments WHERE status = 'active'").fetchall()
    ]
    exps = [e for e in exps if e is not None]
    results = [_score_raw(conn, e) for e in exps]
    _apply_fdr(results)
    return [_finalize_score(conn, e, r) for e, r in zip(exps, results, strict=True)]


def refresh_and_score_all(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Bring every active study's data current, then score the portfolio.

    Shared by the score-all route and the nightly job, so the two can't drift.
    Studies that fail to backfill or refresh are still scored on what they have
    and reported under a trailing ``{"unprocessable": [...]}`` entry.

    Returns:
        One result dict per active experiment, plus the unprocessable entry
        when any study failed a stage.
    """
    rows = conn.execute(
        "SELECT id, slug, design FROM experiments WHERE status = 'active'"
    ).fetchall()
    problems: list[dict] = []
    for exp_id, slug, design in rows:
        # Observational studies are classified from ingested data every run,
        # so they stay current without anyone logging a day by hand. This is
        # what the four suggest-* studies were missing: log_day() had exactly
        # one caller (the manual POST) and experiment_log accumulated a single
        # row in seven weeks.
        if design == "observational":
            try:
                backfill_observational(conn, exp_id)
            except ValueError as exc:
                problems.append({"slug": slug, "stage": "backfill", "error": str(exc)})
                continue
        else:
            # Randomized studies log themselves too: the plan carries each day's
            # assignment, so nobody has to press "log today".
            autolog_randomized(conn, exp_id)
        try:
            refresh_outcomes(conn, exp_id)
        except ValueError as exc:
            # Surface it rather than swallowing. A study whose outcome metric has
            # no extractor is unanswerable, and "unanswerable" rendered
            # identically to "still collecting" for seven weeks precisely
            # because this failure was silent.
            problems.append({"slug": slug, "stage": "outcomes", "error": str(exc)})

    results = score_all(conn)
    if problems:
        log.warning(
            "score-all: %d study/studies could not be processed: %s", len(problems), problems
        )
        results = [*results, {"unprocessable": problems}]
    return results


def _persist_result(conn: duckdb.DuckDBPyConnection, r: dict) -> None:
    conn.execute(
        """
        INSERT INTO experiment_result
            (experiment_id, verdict, n_a, n_b, mean_a, mean_b, effect,
             effect_ci_low, effect_ci_high, p_value, summary, scored_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, now())
        ON CONFLICT (experiment_id) DO UPDATE SET
            verdict = excluded.verdict, n_a = excluded.n_a, n_b = excluded.n_b,
            mean_a = excluded.mean_a, mean_b = excluded.mean_b, effect = excluded.effect,
            effect_ci_low = excluded.effect_ci_low, effect_ci_high = excluded.effect_ci_high,
            p_value = excluded.p_value, summary = excluded.summary, scored_at = now()
        """,
        [
            r["experiment_id"], r["verdict"], r["n_a"], r["n_b"], r["mean_a"], r["mean_b"],
            r["effect"], r["effect_ci_low"], r["effect_ci_high"], r["p_value"], r["summary"],
        ],
    )


def _emit_prior(
    conn: duckdb.DuckDBPyConnection,
    exp: Experiment,
    effect: float,
    ci_low: float,
    ci_high: float,
    mean_a: float,
) -> None:
    """Write the governed personal prior a CONFIRMED experiment justifies. Stored
    as a percent-of-baseline effect so the engine can apply it scale-free.

    Copies the experiment's preregistered actuation declaration (if any) onto
    the prior row, so a decision-time consumer (autoregulation._decide) reads
    one self-contained table — no join back to `experiments` needed, and
    retracting the prior (DELETE of this row, see the callers) removes the actuation
    the same way it removes the prose guidance.
    """
    pct = round(effect / mean_a * 100.0, 2) if mean_a else effect
    metric_short = exp.outcome_metric.split(":", 1)[0]
    conn.execute(
        """
        INSERT INTO experiment_prior
            (experiment_id, prior_key, effect, effect_ci_low, effect_ci_high, outcome_metric,
             active, target_kind, target_key, direction, magnitude_pct, cap_pct)
        VALUES (?, ?, ?, ?, ?, ?, TRUE, ?, ?, ?, ?, ?)
        ON CONFLICT (experiment_id) DO UPDATE SET
            prior_key = excluded.prior_key, effect = excluded.effect,
            effect_ci_low = excluded.effect_ci_low, effect_ci_high = excluded.effect_ci_high,
            outcome_metric = excluded.outcome_metric, active = TRUE, created_at = now(),
            target_kind = excluded.target_kind, target_key = excluded.target_key,
            direction = excluded.direction, magnitude_pct = excluded.magnitude_pct,
            cap_pct = excluded.cap_pct
        """,
        [
            exp.id, f"{exp.manipulated}.{metric_short}_pct", pct, ci_low, ci_high,
            exp.outcome_metric, exp.actuation_target_kind, exp.actuation_target_key,
            exp.actuation_direction, exp.actuation_magnitude_pct, exp.actuation_cap_pct,
        ],
    )
    log.info("experiment %s CONFIRMED → prior %s.%s_pct = %+g%%", exp.slug, exp.manipulated,
             metric_short, pct)


def _metric_history(
    conn: duckdb.DuckDBPyConnection, metric: str
) -> list[tuple[date, float]]:
    """The outcome metric's own last 180 days, one value per day that has one."""
    series: list[tuple[date, float]] = []
    for k in range(1, 181):
        d = date.today() - timedelta(days=k)
        v = _outcome_value(conn, metric, d)
        if v is not None:
            series.append((d, float(v)))
    return series


def power_estimate(conn: duckdb.DuckDBPyConnection, exp: Experiment) -> dict | None:
    """How many days a study needs, what it can detect now, and when it can answer.

    Spread and day-to-day carryover come from the study's own outcome series;
    a study with fewer than 10 outcomes borrows the metric's last 180 days.
    Returns None when there is still too little history to say.
    """
    rows = conn.execute(
        "SELECT day, assigned_arm, outcome_value, adhered FROM experiment_log "
        "WHERE experiment_id = ? AND outcome_value IS NOT NULL",
        [exp.id],
    ).fetchall()
    series = _arm_residuals([(d, arm, float(v)) for d, arm, v, _ in rows])
    if len(series) < 10:
        series = _metric_history(conn, exp.outcome_metric)
    if len(series) < 10 or exp.min_effect <= 0:
        return None
    sd = pstdev(v for _, v in series)
    de = _design_effect(series)
    needed = _needed_per_arm(sd, exp.min_effect, de)
    dropped = _logged_washout_days(conn, exp)
    clean = [(d, a) for d, a, _, ok in rows if ok and d not in dropped]
    have = {arm: sum(1 for _, a in clean if a == arm) for arm in ("A", "B")}
    since = date.today() - timedelta(days=_PACE_WINDOW_DAYS)
    pace = {
        arm: sum(1 for d, a in clean if a == arm and d >= since) / _PACE_WINDOW_DAYS
        for arm in ("A", "B")
    }
    waits = []
    for arm in ("A", "B"):
        short = needed - have[arm]
        if short <= 0:
            waits.append(0)
        elif pace[arm] > 0:
            waits.append(math.ceil(short / pace[arm]))
        else:
            waits.append(None)
    days_to_answer = None if None in waits else max(waits)
    detectable = (
        round(_POWER_Z * sd * math.sqrt(de * (1 / have["A"] + 1 / have["B"])), 2)
        if have["A"] and have["B"]
        else None
    )
    return {
        "outcome_sd": round(sd, 2),
        "design_effect": round(de, 2),
        "needed_per_arm": needed,
        "have": have,
        "detectable_now": detectable,
        "days_to_answer": days_to_answer,
    }


def _power_or_none(conn: duckdb.DuckDBPyConnection, exp_id: str) -> dict | None:
    exp = load(conn, exp_id)
    if exp is None:
        return None
    try:
        return power_estimate(conn, exp)
    except ValueError:
        # An outcome metric with no extractor has no history to size it from.
        log.warning("no power estimate for %s: unsupported outcome %r", exp.slug, exp.outcome_metric)
        return None


def overview(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """One row per experiment with its config, latest result, prior, and per-arm
    adherence counts — everything the Lab UI needs in a single call."""
    exps = conn.execute(
        "SELECT id, slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric, "
        "outcome_direction, min_per_arm, min_effect, started_on, status, design, title "
        "FROM experiments ORDER BY preregistered_at DESC"
    ).fetchall()
    out: list[dict] = []
    for e in exps:
        eid = e[0]
        res = conn.execute(
            "SELECT verdict, n_a, n_b, mean_a, mean_b, effect, effect_ci_low, effect_ci_high, "
            "p_value, summary, scored_at FROM experiment_result WHERE experiment_id = ?",
            [eid],
        ).fetchone()
        prior = conn.execute(
            "SELECT prior_key, effect, effect_ci_low, effect_ci_high FROM experiment_prior "
            "WHERE experiment_id = ? AND active = TRUE",
            [eid],
        ).fetchone()
        counts = conn.execute(
            "SELECT assigned_arm, COUNT(*), "
            "COUNT(*) FILTER (WHERE adhered), COUNT(*) FILTER (WHERE outcome_value IS NOT NULL) "
            "FROM experiment_log WHERE experiment_id = ? GROUP BY assigned_arm",
            [eid],
        ).fetchall()
        arms = {
            c[0]: {"days": c[1], "adhered": c[2], "measured": c[3]} for c in counts
        }
        out.append(
            {
                "id": eid,
                "slug": e[1],
                "hypothesis": e[2],
                "manipulated": e[3],
                "condition_a": e[4],
                "condition_b": e[5],
                "outcome_metric": e[6],
                "outcome_direction": e[7],
                "min_per_arm": e[8],
                "min_effect": e[9],
                "started_on": str(e[10]),
                "status": e[11],
                # Without this the client cannot distinguish an observational
                # study from a randomized one, and a UI badge defaulting to
                # "randomized" OVERSTATES the evidence — worse than showing
                # nothing at all.
                "design": e[12],
                "title": e[13],
                "arms": arms,
                "power": _power_or_none(conn, eid),
                # Randomized studies run hands-free: the plan carries today's arm.
                "today": next(
                    ({"arm": a["arm"], "condition": a["condition"]} for a in todays_assignments(conn) if a["id"] == str(eid)),
                    None,
                ),
                "result": (
                    {
                        "verdict": res[0], "n_a": res[1], "n_b": res[2], "mean_a": res[3],
                        "mean_b": res[4], "effect": res[5], "effect_ci_low": res[6],
                        "effect_ci_high": res[7], "p_value": res[8], "summary": res[9],
                        "scored_at": res[10].isoformat() if res[10] else None,
                    }
                    if res
                    else None
                ),
                "prior": (
                    {"key": prior[0], "effect": prior[1], "ci_low": prior[2], "ci_high": prior[3]}
                    if prior
                    else None
                ),
            }
        )
    return out


def active_priors(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Confirmed, causal personal priors the engine may act on (read-only)."""
    rows = conn.execute(
        """
        SELECT p.prior_key, p.effect, p.effect_ci_low, p.effect_ci_high, p.outcome_metric,
               e.slug, e.hypothesis
        FROM experiment_prior p JOIN experiments e ON e.id = p.experiment_id
        WHERE p.active = TRUE
        ORDER BY p.created_at DESC
        """
    ).fetchall()
    return [
        {
            "key": r[0], "effect": r[1], "ci_low": r[2], "ci_high": r[3],
            "outcome_metric": r[4], "slug": r[5], "hypothesis": r[6],
        }
        for r in rows
    ]


def read_active_volume_target_actuations(conn: duckdb.DuckDBPyConnection) -> dict[str, float]:
    """Active CONFIRMED priors declaring ``target_kind='volume_target'``, as a
    ``{muscle: multiplier}`` map — the deterministic actuation path
    `autoregulation.weekly_prescription` applies to each muscle's final target.

    A multiplier is ``1 + direction*magnitude_pct/100``, clamped to
    ``1 ± cap_pct/100`` (the cap is declared at preregistration — see
    `preregister`'s docstring — and is independent of the measured effect
    size, so a large observed effect can't blow past the bound Rob agreed to
    before seeing data). If more than one active prior targets the same
    muscle, their multipliers COMPOSE multiplicatively (each is still
    individually capped).
    """
    rows = conn.execute(
        """
        SELECT target_key, direction, magnitude_pct, cap_pct
        FROM experiment_prior
        WHERE active = TRUE AND target_kind = 'volume_target' AND target_key IS NOT NULL
        """
    ).fetchall()
    out: dict[str, float] = {}
    for target_key, direction, magnitude_pct, cap_pct in rows:
        magnitude_pct = min(float(magnitude_pct), float(cap_pct))
        sign = 1.0 if direction == "+" else -1.0
        multiplier = 1.0 + sign * magnitude_pct / 100.0
        out[target_key] = out.get(target_key, 1.0) * multiplier
    return out
