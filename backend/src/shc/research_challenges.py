"""Scientific Adversary: deterministic challenges to a finished result.

Every check reuses the estimator's own arm rules, gates and design effect; none
runs a new intervention, searches subgroups, or changes a stored verdict. A
retired question is shown with its challenges but never reopened or rewritten.
Rows are appended once per (hypothesis, spec hash, cutoff, check, version).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any

import duckdb
import numpy as np

from shc import research, research_coverage

log = logging.getLogger(__name__)

VERSION = 1
MIN_MONTHS = 3  # leave-one-month-out needs at least this many calendar months
MISSING_GAP = 0.20  # share of exposure days lacking an outcome may differ this much by arm
LEAK_R = 0.98  # |r| at which an exposure is a copy of the outcome, not a predictor
LIFT_SERIES = "working_sets"
WEEKDAYS = (0, 1, 2, 3, 4)
_REVIEWED = ("active", "retired")
_REPLACEMENT = re.compile(r"Replacement:\s*([a-z0-9][a-z0-9-]+)", re.IGNORECASE)

Row = tuple[date, int, float, list[float]]


def window_days(name: str) -> int:
    """Days of data one reading of `name` summarizes (1 for a point reading)."""
    m = re.search(r"pct(\d+)", name)
    if m:
        return 2 * int(m[1])  # N days against the N before
    m = re.search(r"_(\d+)d(?:_|$)", name)
    return int(m[1]) if m else 1


def required_lag(exposure_timing: str, outcome_timing: str) -> int:
    """Smallest lag at which the exposure is finished before the outcome starts.

    A morning reading (keyed to the wake date) precedes a day total of the same
    date; every other pairing is simultaneous at lag 0.
    """
    return 0 if exposure_timing == "morning" and outcome_timing == "day" else 1


def spec_hash(spec: dict) -> str:
    """Hash as register() stores it."""
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:16]


def _result(check_id: str, status: str, reason: str | None, **kw: Any) -> dict[str, Any]:
    return {
        "check_id": check_id,
        "version": VERSION,
        "status": status,
        "reason": reason,
        "n": kw.get("n"),
        "effect": kw.get("effect"),
        "ci_low": kw.get("ci_low"),
        "ci_high": kw.get("ci_high"),
    }


def design_rows(raw: dict[str, dict[date, float]], spec: dict, today: date) -> list[Row]:
    """Analysis rows exactly as `research.estimate` forms them."""
    unit = spec.get("unit", "day")
    lag = int(spec.get("lag", 1))
    start = today - timedelta(days=int(spec.get("window_days", 730)))
    if "start_date" in spec:
        start = max(start, date.fromisoformat(str(spec["start_date"])))
    step = timedelta(days=7 if unit == "week" else 1)
    last_day = step - timedelta(days=1)
    exp, out = spec["exposure"]["feature"], spec["outcome"]
    adj = list(spec.get("adjust", []))
    rows: list[Row] = []
    for d, x in raw[exp].items():
        if d < start or d + lag * step + last_day > today:
            continue
        a, b = spec["exposure"]["a"], spec["exposure"]["b"]
        arm = 0 if research._in(x, a) else 1 if research._in(x, b) else None
        y = raw[out].get(d + lag * step)
        covs = [raw[c].get(d) for c in adj]
        if arm is None or y is None or any(c is None for c in covs):
            continue
        rows.append((d, arm, y, [float(c) for c in covs if c is not None]))
    return sorted(rows)


def fit(rows: list[Row], spec: dict) -> dict[str, Any]:
    """B − A with the estimator's own gate, design effect and 95% range."""
    n_a = sum(1 for r in rows if r[1] == 0)
    n_b = len(rows) - n_a
    if n_a < research._MIN_PER_ARM or n_b < research._MIN_PER_ARM:
        return {
            "n": len(rows),
            "n_a": n_a,
            "n_b": n_b,
            "effect": None,
            "ci_low": None,
            "ci_high": None,
        }
    X = np.array([[1.0, float(r[1]), *r[3]] for r in rows])
    y = np.array([r[2] for r in rows])
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(len(y) - X.shape[1], 1)
    cov = float(resid @ resid) / dof * np.linalg.pinv(X.T @ X)
    de = research._hac_design_effect(X, resid, float(cov[1, 1]), dof)
    se = math.sqrt(float(cov[1, 1]) * de)
    eff = float(beta[1])
    return {
        "n": len(rows),
        "n_a": n_a,
        "n_b": n_b,
        "effect": round(eff, 3),
        "ci_low": round(eff - 1.96 * se, 3),
        "ci_high": round(eff + 1.96 * se, 3),
    }


def moved(base: float, other: float, spec: dict) -> str | None:
    """Why `other` disagrees with `base`: a sign reversal or a cross of min_effect."""
    sign = 1.0 if spec["expected_sign"] == "+" else -1.0
    b, o, m = sign * base, sign * other, float(spec["min_effect"])
    if (b > 0) != (o > 0):
        return "the effect reverses sign"
    if (b >= m) != (o >= m):
        return f"the effect crosses the smallest worthwhile effect ({m:g})"
    return None


def _sensitivity(
    check_id: str, rows: list[Row], spec: dict, base: dict[str, Any], label: str
) -> dict[str, Any]:
    sub = fit(rows, spec)
    if sub["effect"] is None:
        return _result(
            check_id,
            "skipped",
            f"{label}: {sub['n_a']} A / {sub['n_b']} B, need {research._MIN_PER_ARM} of each "
            "(the original estimator's gate)",
            n=sub["n"],
        )
    why = moved(base["effect"], sub["effect"], spec)
    return _result(
        check_id,
        "fragile" if why else "pass",
        f"{label}: {why}" if why else f"{label}: same direction and side of the threshold",
        n=sub["n"],
        effect=sub["effect"],
        ci_low=sub["ci_low"],
        ci_high=sub["ci_high"],
    )


def check_timing(
    spec: dict, exposure_timing: str, outcome_timing: str, corr: dict[int, float | None]
) -> dict[str, Any]:
    """Invalid when the exposure is not finished before the outcome, or copies the outcome."""
    lag = int(spec.get("lag", 1))
    need = required_lag(exposure_timing, outcome_timing)
    if spec["exposure"]["feature"] == spec["outcome"] or lag < 0:
        return _result("temporal_order", "invalid", "exposure is the outcome or follows it")
    if lag < need:
        return _result(
            "temporal_order",
            "invalid",
            f"a {exposure_timing} exposure and a {outcome_timing} outcome need lag >= {need}; "
            f"the spec uses {lag}",
        )
    for k, r in sorted(corr.items()):
        if r is not None and abs(r) >= LEAK_R:
            return _result(
                "temporal_order",
                "invalid",
                f"exposure matches the outcome {k:+d} day(s) away at |r| = {abs(r):.2f}: "
                "a copy of the outcome, not an earlier predictor",
            )
    return _result("temporal_order", "pass", "exposure is finished before the outcome starts")


def check_overlap(spec: dict) -> dict[str, Any]:
    """Invalid when the outcome's reading window reaches back into the exposure day."""
    lag = int(spec.get("lag", 1)) * (7 if spec.get("unit") == "week" else 1)
    wo = window_days(spec["outcome"])
    if wo > lag:
        return _result(
            "window_overlap",
            "invalid",
            f"the outcome averages {wo} days, so it overlaps the exposure day at lag {lag}",
        )
    return _result("window_overlap", "pass", "exposure and outcome windows do not overlap")


def check_missingness(raw: dict[str, dict[date, float]], spec: dict, today: date) -> dict[str, Any]:
    """Fragile when outcome readings are missing far more often in one arm."""
    lag = int(spec.get("lag", 1)) * (7 if spec.get("unit") == "week" else 1)
    miss = [[0, 0], [0, 0]]
    for d, x in raw[spec["exposure"]["feature"]].items():
        if d + timedelta(days=lag) > today:
            continue
        arm = (
            0
            if research._in(x, spec["exposure"]["a"])
            else 1
            if research._in(x, spec["exposure"]["b"])
            else None
        )
        if arm is None:
            continue
        miss[arm][1] += 1
        miss[arm][0] += d + timedelta(days=lag) not in raw[spec["outcome"]]
    if min(miss[0][1], miss[1][1]) == 0:
        return _result("missingness", "skipped", "an arm has no exposure days")
    ra, rb = miss[0][0] / miss[0][1], miss[1][0] / miss[1][1]
    if abs(ra - rb) > MISSING_GAP:
        return _result(
            "missingness",
            "fragile",
            f"outcome missing on {ra:.0%} of A days and {rb:.0%} of B days",
        )
    return _result(
        "missingness", "pass", f"outcome missing on {ra:.0%} of A days and {rb:.0%} of B days"
    )


def leave_month_out(rows: list[Row], spec: dict, base: dict[str, Any]) -> dict[str, Any]:
    """Re-estimate without each calendar month; the worst movement decides."""
    months = sorted({(r[0].year, r[0].month) for r in rows})
    if len(months) < MIN_MONTHS:
        return _result(
            "leave_month_out", "skipped", f"{len(months)} calendar month(s); need {MIN_MONTHS}"
        )
    worst: dict[str, Any] | None = None
    for y, m in months:
        sub = _sensitivity(
            "leave_month_out",
            [r for r in rows if (r[0].year, r[0].month) != (y, m)],
            spec,
            base,
            f"without {y}-{m:02d}",
        )
        if sub["status"] == "fragile":
            return sub
        worst = worst or sub
    assert worst is not None
    return worst | {"reason": f"{len(months)} months each left out; none moved the result"}


def weekdays_only(rows: list[Row], spec: dict, base: dict[str, Any]) -> dict[str, Any]:
    """Repeat on Monday to Friday exposure days only."""
    return _sensitivity(
        "weekdays_only",
        [r for r in rows if r[0].weekday() in WEEKDAYS],
        spec,
        base,
        "weekdays only",
    )


def prior_day_lifting(
    rows: list[Row], spec: dict, base: dict[str, Any], lifting: dict[date, float]
) -> dict[str, Any]:
    """Stratify by whether lifting happened the day before; both strata must clear the gate."""
    out = []
    for name, keep in (("lifted", True), ("did not lift", False)):
        sub = [r for r in rows if (lifting.get(r[0] - timedelta(days=1), 0.0) > 0) == keep]
        out.append(_sensitivity("prior_day_lifting", sub, spec, base, f"day after {name}"))
    skipped = [o for o in out if o["status"] == "skipped"]
    if skipped:
        return _result(
            "prior_day_lifting",
            "skipped",
            "; ".join(o["reason"] or "" for o in skipped)
            + " (underpowered subgroup, not searched)",
            n=min(o["n"] or 0 for o in out),
        )
    worst = next((o for o in out if o["status"] == "fragile"), out[0])
    return worst | {"reason": "; ".join(o["reason"] or "" for o in out)}


def label(checks: list[dict[str, Any]], main_ok: bool, replicated: bool) -> str:
    """invalid > fragile > insufficient > replicated | awaiting_replication."""
    status = {c["status"] for c in checks}
    if "invalid" in status:
        return "invalid"
    if "fragile" in status:
        return "fragile"
    ran = [c for c in checks if c["status"] == "pass"]
    if not main_ok or not ran:
        return "insufficient"
    return "replicated" if replicated else "awaiting_replication"


def independent_results(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One entry per distinct result: reruns that read the same data count once."""
    seen: dict[tuple, dict[str, Any]] = {}
    for r in results:
        key = (r["n_a"], r["n_b"], r["effect"], r["ci_low"], r["ci_high"], r["verdict"])
        seen.setdefault(key, r)
    return list(seen.values())


def is_replication(result: dict[str, Any] | None) -> bool:
    """The existing rule: a favorable call read at a planned look on days after registration only."""
    if not result or result["verdict"] not in research._FAVOURABLE:
        return False
    power = result.get("power") or {}
    return power.get("look") is not None


def _load_raw(
    conn: duckdb.DuckDBPyConnection, spec: dict, today: date
) -> dict[str, dict[date, float]]:
    start = today - timedelta(days=int(spec.get("window_days", 730)))
    if "start_date" in spec:
        start = max(start, date.fromisoformat(str(spec["start_date"])))
    names = {spec["exposure"]["feature"], spec["outcome"], *spec.get("adjust", []), LIFT_SERIES}
    raw = {n: research._fill_zero(n, research.series(conn, n), (start, today)) for n in names}
    if spec.get("unit", "day") == "week":
        for n in names - {LIFT_SERIES}:
            raw[n] = research._weekly(raw[n])
    return raw


def _corr(a: dict[date, float], b: dict[date, float], k: int) -> float | None:
    pairs = [(v, b[d + timedelta(days=k)]) for d, v in a.items() if d + timedelta(days=k) in b]
    if len(pairs) < research._MIN_PER_ARM * 2:
        return None
    x, y = np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])
    if x.std() == 0 or y.std() == 0:
        return None
    return float(np.corrcoef(x, y)[0, 1])


def _hypothesis(conn: duckdb.DuckDBPyConnection, slug: str) -> tuple:
    row = conn.execute(
        "SELECT id, question, spec, spec_hash, status, created_at FROM research_hypotheses WHERE slug = ?",
        [slug],
    ).fetchone()
    if row is None:
        raise research.SpecError(f"no hypothesis {slug!r}")
    return row


def _results(conn: duckdb.DuckDBPyConnection, hid: str) -> list[dict[str, Any]]:
    cols = ("id", "run_at", "n_a", "n_b", "effect", "ci_low", "ci_high", "verdict", "power")
    out = []
    for r in conn.execute(
        f"SELECT {', '.join(cols)} FROM research_results WHERE hypothesis_id = ? ORDER BY run_at",
        [hid],
    ).fetchall():
        d = dict(zip(cols, r, strict=True))
        d["power"] = json.loads(d["power"]) if d["power"] else None
        out.append(d)
    return out


def _retirement(conn: duckdb.DuckDBPyConnection, hid: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT written_at, body FROM research_notebook WHERE kind = 'retirement' AND ref = ? "
        "ORDER BY written_at DESC LIMIT 1",
        [hid],
    ).fetchone()
    if row is None:
        return None
    m = _REPLACEMENT.search(row[1] or "")
    return {
        "date": row[0].date().isoformat(),
        "reason": row[1] or "",
        "replacement": m[1] if m else None,
    }


def run_checks(
    conn: duckdb.DuckDBPyConnection, spec: dict, cutoff: date
) -> tuple[list[dict[str, Any]], dict[str, Any], list[Row], dict[str, dict[date, float]]]:
    """Every check on the frozen spec as of `cutoff`; also the base fit, rows and series."""
    raw = _load_raw(conn, spec, cutoff)
    rows = design_rows(raw, spec, cutoff)
    base = fit(rows, spec)
    exp, out = spec["exposure"]["feature"], spec["outcome"]
    fe, fo = research.feature(exp), research.feature(out)
    corr = {k: _corr(raw[exp], raw[out], k) for k in range(-3, 4)}
    checks = [
        check_timing(spec, fe.timing if fe else "day", fo.timing if fo else "day", corr),
        check_overlap(spec),
        check_missingness(raw, spec, cutoff),
        _result("source_era", "skipped", "no source-era table exists for these features"),
    ]
    if base["effect"] is None:
        why = f"base estimate has {base['n_a']} A / {base['n_b']} B; need {research._MIN_PER_ARM} of each"
        checks += [
            _result(c, "skipped", why)
            for c in ("leave_month_out", "weekdays_only", "prior_day_lifting")
        ]
    else:
        checks += [
            leave_month_out(rows, spec, base),
            weekdays_only(rows, spec, base),
            prior_day_lifting(rows, spec, base, raw[LIFT_SERIES]),
        ]
    return checks, base, rows, raw


def build(conn: duckdb.DuckDBPyConnection, slug: str, today: date | None = None) -> dict[str, Any]:
    """Challenge envelope for one question. Read-only; never reruns or reopens it.

    Raises:
        SpecError: When the slug is unknown.
    """
    today = today or datetime.now().astimezone().date()
    hid, question, spec_json, stored_hash, status, created = _hypothesis(conn, slug)
    spec = json.loads(spec_json)
    results = _results(conn, hid)
    eligible = [r for r in results if r["verdict"] != "insufficient"]
    uniq = independent_results(eligible)
    latest = eligible[-1] if eligible else None
    frozen = {
        "spec_hash": stored_hash,
        "hash_matches_spec": spec_hash(spec) == stored_hash,
        "exposure": spec["exposure"]["feature"],
        "outcome": spec["outcome"],
        "expected_sign": spec["expected_sign"],
        "min_effect": spec["min_effect"],
        "adjust": list(spec.get("adjust", [])),
        "registered": created.date().isoformat(),
    }
    env: dict[str, Any] = {
        "as_of": today.isoformat(),
        "generated_at": datetime.now().astimezone().isoformat(),
        "sources": [],
        "reasons": [],
    }
    review = conn.execute(
        "SELECT count(*) FROM research_notebook WHERE kind IN ('review', 'rejection') AND ref = ?",
        [hid],
    ).fetchone()
    reviewed = status in _REVIEWED and bool(review and review[0]) or status == "retired"
    data: dict[str, Any] = {
        "slug": slug,
        "question": question,
        "hypothesis_status": status,
        "frozen": frozen,
        "retirement": _retirement(conn, hid) if status == "retired" else None,
        "simulation_input": bool(reviewed and status in _REVIEWED),
        "multiplicity": {
            "status": "exploratory",
            "reason": "no multiplicity control exists across observational questions "
            "(Benjamini-Hochberg in selflab covers randomized studies only)",
        },
        "source_result_id": latest["id"] if latest else None,
        "checks": [],
        "label": "insufficient",
        "replication": {"replicated": False, "independent_results": len(uniq)},
    }
    zero = {
        "raw": 0,
        "eligible": 0,
        "excluded_by_reason": {},
        "missing": {},
        "independent_units": len(uniq),
    }
    if latest is None:
        return env | {
            "status": "insufficient",
            "reasons": ["no eligible result to challenge"],
            "counts": zero,
            "data": data,
        }
    cutoff = latest["run_at"].date()
    try:
        checks, base, rows, raw = run_checks(conn, spec, min(cutoff, today))
    except (KeyError, ValueError, TypeError) as exc:
        return env | {
            "status": "blocked",
            "reasons": [f"spec cannot be run: {exc}"],
            "counts": zero,
            "data": data,
        }
    replicated = is_replication(latest)
    data |= {
        "cutoff": cutoff.isoformat(),
        "base": base,
        "checks": checks,
        "label": label(checks, base["effect"] is not None, replicated),
    }
    data["replication"] = {
        "replicated": data["label"] == "replicated",
        "independent_results": len(uniq),
        "rule": "a favorable call read at a planned look on days after registration, "
        "with no sensitivity check invalid or fragile. A null or failed replication does not prove the opposite.",
    }
    names = sorted(raw)
    sources = []
    for n in names:
        days = sorted(raw[n])
        f = research.feature(n)
        sources.append(
            {
                "key": n,
                "first_date": days[0].isoformat() if days else None,
                "last_date": days[-1].isoformat() if days else None,
                "valid_dates": len(days),
                "unit": f.unit if f else "",
                "definition_version": research_coverage.DICTIONARY_VERSION,
            }
        )
    skipped = [c for c in checks if c["status"] == "skipped"]
    return env | {
        "sources": sources,
        "status": "descriptive" if base["effect"] is not None else "insufficient",
        "reasons": [f"{c['check_id']} skipped: {c['reason']}" for c in skipped],
        "counts": {
            "raw": len(raw[spec["exposure"]["feature"]]),
            "eligible": len(rows),
            "excluded_by_reason": {
                "outside_arms_or_missing": len(raw[spec["exposure"]["feature"]]) - len(rows)
            },
            "missing": {c["check_id"]: 1 for c in skipped},
            "independent_units": len(uniq),
        },
        "data": data,
    }


def record(conn: duckdb.DuckDBPyConnection, slug: str, today: date | None = None) -> dict[str, Any]:
    """Append this cutoff's checks and one objection per problem; idempotent.

    A retired question is evidence in a closed file: nothing is written for it.
    """
    rep = build(conn, slug, today)
    d = rep["data"]
    if d["hypothesis_status"] == "retired":
        return {"slug": slug, "written": 0, "reason": "retired: evidence is frozen"}
    if not d["checks"]:
        return {"slug": slug, "written": 0, "reason": "; ".join(rep["reasons"])}
    hid = conn.execute("SELECT id FROM research_hypotheses WHERE slug = ?", [slug]).fetchone()[0]  # type: ignore[index]
    written = 0
    for c in d["checks"]:
        cur = conn.execute(
            "INSERT INTO research_challenges (id, hypothesis_id, spec_hash, cutoff, check_id, version, "
            "status, n, effect, ci_low, ci_high, reason, source_result_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING RETURNING id",
            [
                str(uuid.uuid4()),
                hid,
                d["frozen"]["spec_hash"],
                d["cutoff"],
                c["check_id"],
                c["version"],
                c["status"],
                c["n"],
                c["effect"],
                c["ci_low"],
                c["ci_high"],
                c["reason"],
                d["source_result_id"],
            ],
        ).fetchall()
        if not cur:
            continue
        written += 1
        if c["status"] in ("invalid", "fragile"):
            research.note(
                conn,
                "adversary",
                "objection",
                f"Objection ({c['status']}): {slug} / {c['check_id']} @ {d['cutoff']}",
                c["reason"] or "",
                ref=hid,
            )
    return {"slug": slug, "written": written, "label": d["label"]}
