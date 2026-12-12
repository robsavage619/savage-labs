"""Shadow Coach: a prospective prediction contest, scored only against what happened.

Forecasts are frozen before the outcome exists and never overwritten. Nothing here
touches the planner, the gates or the daily recommendation. A favorable result
earns a replication, not a promotion.
"""

from __future__ import annotations

import json
import logging
from bisect import bisect_left
from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

import duckdb
import numpy as np

from shc import research
from shc.prediction import _fit_predict

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
TARGETS = ("completion_verified_pct", "lnhrv_dev_pct")
ARMS = ("mean", "last", "compact", "court", "physiology")
MODEL_VERSION = 1
TRAIN_DAYS = 365
MIN_TRAIN = 30
ISSUE_HOUR = 4
MISSED_HOUR = 5
RESCORE_DAYS = 30
UNAVAILABLE_AFTER_DAYS = 7
WINDOWS = (30, 90, 180, 365)
REVIEW_AFTER_DAYS = 90
REVIEW_MIN_PAIRED = 30
REVIEW_MIN_WEEKS = 8
REVIEW_MIN_PER_BIN = 10
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 55
COURT_BINS = ("0", "1-59", "60+")
_ONE = timedelta(days=1)


def load_inputs(conn: duckdb.DuckDBPyConnection) -> dict[str, dict[date, float]]:
    """Every series the arms read, as {local date: value}."""
    names = {
        "completion_verified_pct": "completion_verified_pct",
        "lnhrv_dev_pct": "lnhrv_dev_pct",
        "court": "pickleball_min",
        "hrv": "hrv_ms",
        "rhr": "rhr_bpm",
        "sleep": "sleep_hours",
    }
    return {k: research.series(conn, v) for k, v in names.items()}


def _ridge(xtr: np.ndarray, ytr: np.ndarray, xte: np.ndarray) -> float:
    """Ridge on columns standardized with training statistics, targets centered on training."""
    m, sd = xtr.mean(axis=0), xtr.std(axis=0)
    keep = [i for i in range(xtr.shape[1]) if sd[i] > 0]
    safe = np.where(sd > 0, sd, 1.0)
    mu = float(ytr.mean())
    pred = _fit_predict((xtr - m) / safe, ytr - mu, (xte - m) / safe, keep)
    return float(pred[0]) + mu


def _bin(minutes: float) -> str:
    return COURT_BINS[0] if minutes <= 0 else COURT_BINS[1] if minutes < 60 else COURT_BINS[2]


def predict_day(
    day: date,
    target: str,
    inputs: dict[str, dict[date, float]],
    court_outage: bool = False,
) -> dict[str, dict[str, Any]]:
    """The five arms' forecasts for `day`, from data dated before `day` only.

    Every series is cut at `day - 1` here, so a later value cannot reach an earlier
    forecast even if the caller passes the whole history.
    """
    y_all = {d: v for d, v in inputs[target].items() if d < day}
    seen = {
        k: {d: v for d, v in inputs[k].items() if d < day} for k in ("court", "hrv", "rhr", "sleep")
    }
    window = sorted(d for d in y_all if d >= day - timedelta(days=TRAIN_DAYS))
    out: dict[str, dict[str, Any]] = {a: {"prediction": None, "skip_reason": None} for a in ARMS}
    base = {"training_outcomes": len(window), "input_cutoff": str(day - _ONE)}
    if len(window) < MIN_TRAIN:
        for a in ARMS:
            out[a].update(
                skip_reason="insufficient_training", snapshot=base, training_n=len(window)
            )
        return out

    dates = sorted(y_all)

    def row(d: date) -> dict[str, float | None] | None:
        i = bisect_left(dates, d) - 1
        if i < 0:
            return None
        p = dates[i]
        prev_day = d - _ONE
        return {
            "prev": y_all[p],
            "elapsed": float((d - p).days),
            "weekend": float(d.weekday() >= 5),
            "court_min": seen["court"].get(prev_day, 0.0),
            "court_missing": float(prev_day not in seen["court"]),
            "hrv": seen["hrv"].get(prev_day),
            "rhr": seen["rhr"].get(prev_day),
            "sleep": seen["sleep"].get(prev_day),
        }

    train = [(d, r) for d in window if (r := row(d)) is not None]
    te = row(day)
    ytr = np.array([y_all[d] for d, _ in train])
    clip = (lambda v: min(100.0, max(0.0, v))) if target == "completion_verified_pct" else float
    compact = ["prev", "elapsed", "weekend"]
    court_cols = compact + ["court_min", "court_missing"]
    phys = ["hrv", "rhr", "sleep"]

    def finish(arm: str, pred: float | None, snap: dict, n: int, reason: str | None = None) -> None:
        out[arm].update(
            prediction=None if pred is None else clip(pred),
            skip_reason=reason,
            snapshot={**base, **snap},
            training_n=n,
        )

    mean_pred = float(np.mean([y_all[d] for d in window]))
    finish("mean", mean_pred, {}, len(window))
    finish("last", y_all[dates[-1]], {"last_date": str(dates[-1])}, len(window))

    if te is None or len(train) < MIN_TRAIN:
        for a in ("compact", "court", "physiology"):
            finish(a, None, {}, len(train), "insufficient_training_rows")
        return out

    def matrix(cols: list[str], with_phys: bool) -> tuple[np.ndarray, np.ndarray, dict]:
        meds = {}
        used = list(cols)
        if with_phys:
            for c in phys:
                vals = [float(v) for _, r in train if (v := r[c]) is not None]
                if vals:
                    meds[c] = float(median(vals))
                    used.append(c)

        def vec(r: dict) -> list[float]:
            v = [float(r[c]) for c in cols]
            for c in used[len(cols) :]:
                v += [meds[c] if r[c] is None else float(r[c]), float(r[c] is None)]
            return v

        snap = {"medians": meds, "row": dict(te)}
        return np.array([vec(r) for _, r in train]), np.array([vec(te)]), snap

    for arm, cols, with_phys in (
        ("compact", compact, False),
        ("court", court_cols, False),
        ("physiology", court_cols, True),
    ):
        if arm != "compact" and court_outage:
            finish(arm, None, {}, len(train), "court_feed_outage")
            continue
        xtr, xte, snap = matrix(cols, with_phys)
        finish(arm, _ridge(xtr, ytr, xte), snap, len(train))
    return out


def _outcome_began(
    conn: duckdb.DuckDBPyConnection, target: str, day: date, now: datetime
) -> str | None:
    if target == "completion_verified_pct":
        row = conn.execute(
            "SELECT 1 FROM workouts WHERE source = 'hevy' AND started_at <= ? "
            "AND (started_at AT TIME ZONE 'America/Los_Angeles')::DATE = ? LIMIT 1",
            [now, day],
        ).fetchone()
        return "outcome_began" if row else None
    row = conn.execute(
        "SELECT 1 FROM recovery WHERE date = ? AND hrv IS NOT NULL LIMIT 1", [day]
    ).fetchone()
    return "reading_arrived" if row else None


def issue(
    conn: duckdb.DuckDBPyConnection,
    now: datetime | None = None,
    inputs: dict[str, dict[date, float]] | None = None,
) -> dict[str, int]:
    """Freeze today's forecasts once; late or repeated runs never overwrite or backfill."""
    now = (now or datetime.now(PT)).astimezone(PT)
    day = now.date()
    missed = now.hour >= MISSED_HOUR
    inputs = inputs if inputs is not None else load_inputs(conn)
    rows: list[list[Any]] = []
    for target in TARGETS:
        blocked = "missed" if missed else _outcome_began(conn, target, day, now)
        forecast = None if blocked else predict_day(day, target, inputs)
        for arm in ARMS:
            f = forecast[arm] if forecast else {}
            snap = f.get("snapshot")
            rows.append(
                [
                    day,
                    target,
                    arm,
                    MODEL_VERSION,
                    now,
                    day - _ONE,
                    json.dumps(snap) if snap else None,
                    f.get("training_n"),
                    f.get("prediction"),
                    blocked or f.get("skip_reason"),
                ]
            )
    before = conn.execute("SELECT count(*) FROM shadow_predictions").fetchone()
    conn.execute("BEGIN")
    try:
        conn.executemany(
            "INSERT INTO shadow_predictions (target_date, target, model_id, version, issued_at, "
            "input_cutoff, input_snapshot, training_n, prediction, skip_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            rows,
        )
        conn.execute("COMMIT")
    except duckdb.Error:
        conn.execute("ROLLBACK")
        raise
    after = conn.execute("SELECT count(*) FROM shadow_predictions").fetchone()
    return {
        "inserted": (after[0] if after else 0) - (before[0] if before else 0),
        "missed": int(missed),
    }


def reconcile(
    conn: duckdb.DuckDBPyConnection,
    today: date | None = None,
    now: datetime | None = None,
    inputs: dict[str, dict[date, float]] | None = None,
) -> int:
    """Attach outcomes to forecasts from the last 30 days; append corrections, never overwrite."""
    now = (now or datetime.now(PT)).astimezone(PT)
    today = today or now.date()
    inputs = inputs if inputs is not None else load_inputs(conn)
    appended = 0
    pairs = conn.execute(
        "SELECT DISTINCT target_date, target FROM shadow_predictions WHERE prediction IS NOT NULL "
        "AND target_date BETWEEN ? AND ?",
        [today - timedelta(days=RESCORE_DAYS), today],
    ).fetchall()
    for d, target in pairs:
        actual = inputs[target].get(d)
        last = conn.execute(
            "SELECT revision, actual, status FROM shadow_outcomes WHERE target_date = ? AND target = ? "
            "ORDER BY revision DESC LIMIT 1",
            [d, target],
        ).fetchone()
        rev = last[0] + 1 if last else 1
        new: tuple[float | None, str, str] | None = None
        if actual is not None:
            if last is None:
                new = (actual, "observed", "first_observation")
            elif last[2] == "unavailable":
                new = (actual, "observed", "late_arrival")
            elif abs(float(last[1]) - actual) > 1e-9:
                new = (actual, "observed", "corrected")
        elif last is None and (today - d).days >= UNAVAILABLE_AFTER_DAYS:
            new = (None, "unavailable", "no_outcome_after_7_days")
        if new:
            conn.execute(
                "INSERT INTO shadow_outcomes (target_date, target, revision, actual, observed_at, status, reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [d, target, rev, new[0], now, new[1], new[2]],
            )
            appended += 1
    return appended


def _stats(errs: list[float]) -> dict[str, float | None]:
    n = len(errs)
    if not n:
        return {"n": 0, "mae": None, "rmse": None, "bias": None}
    return {
        "n": n,
        "mae": float(np.mean(np.abs(errs))),
        "rmse": float(np.sqrt(np.mean(np.square(errs)))),
        "bias": float(np.mean(errs)),
    }


def _skill(model: list[float], ref: list[float]) -> float | None:
    ref_mse = float(np.mean(np.square(ref))) if ref else 0.0
    return None if ref_mse == 0 else 1 - float(np.mean(np.square(model))) / ref_mse


def _week(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _bootstrap(diffs: list[tuple[date, float]]) -> tuple[float, float] | None:
    by_week: dict[date, list[float]] = defaultdict(list)
    for d, v in diffs:
        by_week[_week(d)].append(v)
    weeks = sorted(by_week)
    if not weeks:
        return None
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    draws = []
    for _ in range(BOOTSTRAP_DRAWS):
        picked = rng.integers(0, len(weeks), len(weeks))
        draws.append(float(np.mean([v for i in picked for v in by_week[weeks[i]]])))
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return float(lo), float(hi)


def score(
    conn: duckdb.DuckDBPyConnection, target: str, window: int, today: date | None = None
) -> dict[str, Any]:
    """Per-arm accuracy on identical dates, paired contrasts and the locked review gate."""
    if target not in TARGETS or window not in WINDOWS:
        raise ValueError("unknown target or window")
    today = today or datetime.now(PT).date()
    lo = today - timedelta(days=window - 1)
    preds: dict[str, dict[date, float]] = {a: {} for a in ARMS}
    issued: dict[str, int] = dict.fromkeys(ARMS, 0)
    skipped: dict[str, int] = defaultdict(int)
    court_min: dict[date, float] = {}
    for d, arm, pred, reason, snap in conn.execute(
        "SELECT target_date, model_id, prediction, skip_reason, input_snapshot FROM shadow_predictions "
        "WHERE target = ? AND version = ? AND target_date BETWEEN ? AND ?",
        [target, MODEL_VERSION, lo, today],
    ).fetchall():
        issued[arm] += 1
        if pred is None:
            skipped[reason or "unknown"] += 1
            continue
        preds[arm][d] = pred
        if arm == "court" and snap:
            court_min[d] = (json.loads(snap).get("row") or {}).get("court_min") or 0.0
    actual: dict[date, float] = {}
    revisions = 0
    for d, rev, act, status in conn.execute(
        "SELECT target_date, revision, actual, status FROM shadow_outcomes o WHERE target = ? "
        "AND revision = (SELECT max(revision) FROM shadow_outcomes WHERE target_date = o.target_date "
        "AND target = o.target) AND target_date BETWEEN ? AND ?",
        [target, lo, today],
    ).fetchall():
        revisions += rev - 1
        if status == "observed" and act is not None:
            actual[d] = act
    err = {a: {d: p - actual[d] for d, p in preds[a].items() if d in actual} for a in ARMS}
    paired = sorted(set.intersection(*(set(err[a]) for a in ARMS)))
    arms = {
        a: {
            "coverage": {"scored": len(err[a]), "issued": issued[a]},
            "paired": _stats([err[a][d] for d in paired]),
        }
        for a in ARMS
    }

    def contrast(a: str, b: str) -> dict[str, Any]:
        ds = sorted(set(err[a]) & set(err[b]))
        return {
            "paired_dates": len(ds),
            "skill": _skill([err[a][d] for d in ds], [err[b][d] for d in ds]),
        }

    diffs = [
        (d, abs(err["court"][d]) - abs(err["compact"][d]))
        for d in sorted(set(err["court"]) & set(err["compact"]))
    ]
    first = conn.execute(
        "SELECT min(target_date) FROM shadow_predictions WHERE target = ? AND prediction IS NOT NULL",
        [target],
    ).fetchone()
    first_valid = first[0] if first else None
    review_on = first_valid + timedelta(days=REVIEW_AFTER_DAYS) if first_valid else None
    weeks = len({_week(d) for d, _ in diffs})
    bins = defaultdict(int)
    for d, _ in diffs:
        bins[_bin(court_min.get(d, 0.0))] += 1
    gates = {
        "paired_outcomes": (len(diffs), REVIEW_MIN_PAIRED),
        "distinct_weeks": (weeks, REVIEW_MIN_WEEKS),
        **{f"court_{b}_dates": (bins[b], REVIEW_MIN_PER_BIN) for b in COURT_BINS},
    }
    unmet = {k: {"have": h, "need": n} for k, (h, n) in gates.items() if h < n}
    due = review_on is not None and today >= review_on
    interval = _bootstrap(diffs) if due and not unmet else None
    if not due:
        verdict = "not_due"
    elif unmet:
        verdict = "descriptive_only"
    elif interval and (interval[0] > 0 or interval[1] < 0):
        verdict = "candidate_for_replication" if interval[1] < 0 else "court_worse"
    else:
        verdict = "unresolved"
    contrasts = {
        "court_vs_compact_primary": {
            "paired_dates": len(diffs),
            "mean_abs_error_diff": float(np.mean([v for _, v in diffs])) if diffs else None,
            "interval95": interval,
        },
        **{
            f"{a}_vs_{r}": contrast(a, r)
            for a in ("compact", "court", "physiology")
            for r in ("mean", "last")
        },
        "court_vs_compact_skill": contrast("court", "compact"),
    }
    return {
        "as_of": str(today),
        "generated_at": datetime.now(PT).isoformat(),
        "status": "insufficient"
        if not paired
        else "ready"
        if verdict in ("candidate_for_replication", "unresolved", "court_worse")
        else "descriptive",
        "reasons": [] if paired else ["no dates are scored by all five arms yet"],
        "sources": [],
        "counts": {
            "raw": sum(issued.values()),
            "eligible": len(paired),
            "excluded_by_reason": dict(skipped),
            "missing": {
                "no_outcome": len(set().union(*(set(preds[a]) for a in ARMS)) - set(actual))
            },
            "independent_units": len({_week(d) for d in paired}),
        },
        "data": {
            "target": target,
            "window": window,
            "arms": arms,
            "contrasts": contrasts,
            "outcome_revisions": revisions,
            "review": {
                "first_valid_issue": str(first_valid) if first_valid else None,
                "review_on": str(review_on) if review_on else None,
                "verdict": verdict,
                "gates_unmet": unmet,
                "note": "A favorable interval is a candidate for replication, never a promotion.",
            },
        },
    }
