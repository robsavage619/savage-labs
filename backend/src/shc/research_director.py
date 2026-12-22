"""Research Director: one read of what the lab could ask next, and why it can or cannot.

A deterministic report over the existing owners. Scores come from
`research.value_score`, power from `research.estimate` and `selflab.power_estimate`,
lanes from `lab_queue`. Nothing here registers, approves, promotes or starts a
study, and nothing reorders `lab_queue.promote_queue`. A suggestion is never an
active trial: running studies are listed apart, read-only, from the lanes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from datetime import date, datetime, timedelta
from typing import Any

import duckdb

from shc import lab_queue, research, research_coverage, research_team, selflab

log = logging.getLogger(__name__)

WINDOW_DAYS = 90  # last complete days read for opportunities
TOP_N = 3
ASSIGNED_ALLOCATION = 0.5  # planned 1:1 allocation of eligible days to each arm
PLACEBO_FAIL_RATE = 2 * selflab._ALPHA  # same bar selflab's own gate applies
META_FIELDS = ("decision_key", "applicable_days_90", "seconds_per_response", "expected_responses")
# decision_key -> the logged series whose positive days are the real opportunities
DECISION_SERIES = {"lift_session": "working_sets", "court_day": "pickleball_min"}
CLOSED_HYPOTHESIS = ("rejected", "retired")
CLOSED_STUDY = ("abandoned", "complete")
_MAX_SECONDS = 3600
_MAX_RESPONSES = 10_000
_NO_DECISION = "no decision linked: an answer would not change what the engine does yet"


def norm_key(text: str) -> str:
    """Words of `text`, lowercased: the exact-match key for prose and proposal fields."""
    return " ".join(re.findall(r"[a-z0-9_]+", text.lower()))


def spec_key(spec: dict) -> tuple[str, str]:
    """(factor, outcome) as `research._proposal_key` words them, from a valid spec."""
    return norm_key(str(spec["exposure"]["feature"])), norm_key(str(spec["outcome"]))


def week_key(today: date) -> str:
    """ISO week key such as ``2026-W50``: the same week always writes the same key."""
    iso = today.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def parse_meta(spec: dict) -> tuple[dict[str, Any], list[str]]:
    """Optional structured metadata from a spec; a bad value is dropped with a reason."""
    meta: dict[str, Any] = dict.fromkeys(META_FIELDS)
    problems: list[str] = []
    limits = {
        "applicable_days_90": (0, WINDOW_DAYS),
        "seconds_per_response": (1, _MAX_SECONDS),
        "expected_responses": (1, _MAX_RESPONSES),
    }
    for key in META_FIELDS:
        if spec.get(key) is None:
            continue
        v = spec[key]
        if key == "decision_key":
            ok = isinstance(v, str) and bool(v.strip())
        else:
            lo, hi = limits[key]
            ok = isinstance(v, int | float) and not isinstance(v, bool) and lo <= v <= hi
        if ok:
            meta[key] = v.strip() if isinstance(v, str) else v
        else:
            problems.append(f"{key} ignored: out of range or wrong type")
    return meta, problems


def count_opportunities(
    values: dict[date, float], arm_a: dict, arm_b: dict, today: date
) -> tuple[int, int]:
    """Days in the last WINDOW_DAYS complete days that fall in each exposure arm."""
    lo = today - timedelta(days=WINDOW_DAYS)
    days = [v for d, v in values.items() if lo <= d < today]
    return (
        sum(1 for v in days if research._in(v, arm_a)),
        sum(1 for v in days if research._in(v, arm_b)),
    )


def applicable_days(conn: duckdb.DuckDBPyConnection, meta: dict, today: date) -> dict[str, Any]:
    """Days in the window a decision was really available, from the log or as declared.

    A known ``decision_key`` is counted from logged data and beats any declared number;
    an unknown key keeps the declared figure, labeled as such. Never read from prose.
    """
    key = meta.get("decision_key")
    name = DECISION_SERIES.get(key) if isinstance(key, str) else None
    if name is not None:
        lo = today - timedelta(days=WINDOW_DAYS)
        n = sum(1 for d, v in research.series(conn, name).items() if lo <= d < today and v > 0)
        return {"days": n, "basis": f"counted from logged {name}"}
    if meta.get("applicable_days_90") is not None:
        return {"days": int(meta["applicable_days_90"]), "basis": "declared, not verified"}
    return {"days": None, "basis": "unknown"}


def effort(meta: dict, applicable: dict[str, Any]) -> dict[str, Any]:
    """Frequency, projected effort and expected date, each shown separately, each nullable."""
    days = applicable["days"]
    secs, n = meta.get("seconds_per_response"), meta.get("expected_responses")
    return {
        "applicable_days_90": days,
        "applicable_basis": applicable["basis"],
        "frequency_per_week": None if days is None else round(days / WINDOW_DAYS * 7, 2),
        "projected_minutes": round(secs * n / 60, 1) if secs and n else None,
    }


def screen(
    needed_per_arm: int | None,
    opp_a: float,
    opp_b: float,
    *,
    adherence: float | None = None,
    max_days: int = research.MAX_DAYS_TO_ANSWER,
) -> dict[str, Any]:
    """Can the window's real opportunities fill both arms inside `max_days`?

    Args:
        needed_per_arm: Units each arm needs; None when power could not be sized.
        opp_a: Valid opportunities for the control arm in the last WINDOW_DAYS days.
        opp_b: Same for the other arm. The slower arm sets the pace.
        adherence: Observed share followed; None means unknown, so the figure is an
            optimistic lower bound on days, not an estimate.
        max_days: Longest wait before a design is parked.

    Returns:
        ``gate`` is ``ok``, ``blocked`` (an arm has no opportunity) or ``parked``
        (cannot be sized, or needs more than `max_days`), with ``reason`` and ``days``.
    """
    base: dict[str, Any] = {
        "needed_per_arm": needed_per_arm,
        "adherence_known": adherence is not None,
    }
    if needed_per_arm is None:
        return base | {"gate": "parked", "reason": "power could not be sized", "days": None}
    slower = min(opp_a, opp_b)
    if slower <= 0:
        arm = "control" if opp_a <= 0 else "comparison"
        return base | {
            "gate": "blocked",
            "reason": f"needs {needed_per_arm} per arm but the last {WINDOW_DAYS} complete "
            f"days gave no {arm} opportunities",
            "days": None,
        }
    pace = slower / WINDOW_DAYS * (adherence if adherence is not None else 1.0)
    if pace <= 0:
        return base | {"gate": "blocked", "reason": "no followed days observed", "days": None}
    days = math.ceil(needed_per_arm / pace)
    bound = "" if adherence is not None else " (optimistic lower bound: adherence unknown)"
    if days > max_days:
        return base | {
            "gate": "parked",
            "reason": f"needs about {days} days at the slower arm's pace{bound}; "
            f"limit is {max_days}",
            "days": days,
        }
    return base | {"gate": "ok", "reason": None, "days": days, "bound": bound.strip(" ()") or None}


def rank_key(c: dict[str, Any]) -> tuple[float, float, str]:
    """Score descending, then lower known effort, unknown effort last, then slug."""
    minutes = (c.get("effort") or {}).get("projected_minutes")
    return (-(c["score"]["value"]), math.inf if minutes is None else minutes, c["slug"])


def draft_request(c: dict[str, Any]) -> str:
    """Plain-text measurement request for a blocked design. A draft only; nothing is filed."""
    return (
        f"Draft measurement request for {c['slug']}: {c['screen']['reason']}. "
        "Decide whether to start logging the missing arm; nothing is enrolled until you approve."
    )


def lane_view(conn: duckdb.DuckDBPyConnection, design: str, today: date) -> dict[str, Any]:
    """Whether an approved study of `design` could start today, per lab_queue's own rules."""
    lane = lab_queue.lane_of(design)
    if lane is None:
        return {"lane": None, "promotable_now": False, "why": "observational: no lane"}
    weekday = lab_queue.LANES[lane][2]
    active = lab_queue._active(conn, design)
    if active:
        return {"lane": lane, "promotable_now": False, "why": f"lane full: {active[1]} is running"}
    if weekday is not None and today.weekday() != weekday:
        return {"lane": lane, "promotable_now": False, "why": "lane free; waits for Monday"}
    return {"lane": lane, "promotable_now": True, "why": "lane free"}


def _lead_id(researcher: str, text: str) -> str:
    return f"lead:{researcher}:{hashlib.sha1(norm_key(text).encode()).hexdigest()[:8]}"


def collect_leads(conn: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Open or chasing agenda leads, merged only on exactly equal wording."""
    merged: dict[str, dict[str, Any]] = {}
    for m in research_team.team(conn):
        for x in (m["agenda"] or {}).get("open_leads", []):
            if x["status"] not in ("open", "chasing"):
                continue
            key = norm_key(x["lead"])
            entry = merged.setdefault(
                key,
                {
                    "kind": "lead",
                    "key": key,
                    "slug": key[:60],
                    "text": x["lead"],
                    "priority": x["priority"],
                    "lifecycle_ids": [],
                    "researchers": [],
                },
            )
            entry["priority"] = min(entry["priority"], x["priority"])
            entry["lifecycle_ids"].append(_lead_id(m["researcher"], x["lead"]))
            entry["researchers"].append(m["researcher"])
    return sorted(merged.values(), key=lambda e: (e["priority"], e["slug"]))


def history(conn: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Closed designs with their reasons: shown apart, never actionable."""
    out: list[dict[str, Any]] = []
    why = {
        r[0]: (r[1] or "")[:300]
        for r in conn.execute(
            "SELECT ref, body FROM research_notebook "
            "WHERE kind IN ('rejection', 'retirement') AND ref IS NOT NULL ORDER BY written_at"
        ).fetchall()
    }
    for hid, slug, question, spec_json, status in conn.execute(
        "SELECT id, slug, question, spec, status FROM research_hypotheses "
        "WHERE status IN ('rejected', 'retired') ORDER BY created_at"
    ).fetchall():
        try:
            key = list(spec_key(json.loads(spec_json)))
        except (KeyError, TypeError, ValueError):
            key = None
        out.append(
            {
                "kind": "hypothesis",
                "id": hid,
                "slug": slug,
                "question": question,
                "status": status,
                "key": key,
                "reason": why.get(hid) or "no reason recorded",
            }
        )
    for sid, slug, hyp, status, notes in conn.execute(
        "SELECT id, slug, hypothesis, status, notes FROM experiments "
        "WHERE status = 'abandoned' ORDER BY preregistered_at"
    ).fetchall():
        out.append(
            {
                "kind": "study",
                "id": str(sid),
                "slug": slug,
                "question": hyp,
                "status": status,
                "key": None,
                "reason": (notes or "no reason recorded")[:300],
            }
        )
    return out


def _belief_decision(conn: duckdb.DuckDBPyConnection, belief_id: str | None) -> str | None:
    if not belief_id:
        return None
    row = conn.execute("SELECT decision FROM research_beliefs WHERE id = ?", [belief_id]).fetchone()
    return row[0] if row and row[0] else None


def _candidate_hypothesis(
    conn: duckdb.DuckDBPyConnection,
    row: tuple,
    today: date,
    detectable: dict[str, dict],
    reads: dict[str, dict[date, float]],
) -> dict[str, Any]:
    hid, slug, question, spec_json, belief_id, created = row
    base: dict[str, Any] = {
        "kind": "hypothesis",
        "slug": slug,
        "question": question,
        "lifecycle_ids": [hid],
        "is_active_trial": False,
    }
    try:
        spec = json.loads(spec_json)
        research.validate_spec(conn, spec)
        power = research.estimate(conn, spec, registered=created.date()).get("power")
    except (ValueError, KeyError, TypeError) as exc:
        return base | {
            "disposition": "needs_design",
            "score": None,
            "blocker": f"no valid spec: {exc}",
        }
    meta, problems = parse_meta(spec)
    feat = spec["exposure"]["feature"]
    if feat not in reads:
        reads[feat] = research.series(conn, feat)
    opp_a, opp_b = count_opportunities(
        reads[feat], spec["exposure"]["a"], spec["exposure"]["b"], today
    )
    sc = screen((power or {}).get("needed_per_arm"), opp_a, opp_b)
    det = (detectable.get(spec["outcome"]) or {}).get("detectable_effect")
    if sc["gate"] == "ok" and det is not None and spec["min_effect"] < det:
        sc = sc | {
            "gate": "parked",
            "reason": f"min_effect {spec['min_effect']} is below the {det} that "
            f"{research.MAX_DAYS_TO_ANSWER} days can detect",
        }
    score = research.value_score(conn, spec, belief_id, power=power)
    app = applicable_days(conn, meta, today)
    eff = effort(meta, app)
    if sc["days"] is not None and sc["gate"] == "ok":
        eff["expected_date"] = (today + timedelta(days=float(sc["days"]))).isoformat()
    else:
        eff["expected_date"] = None
    out = base | {
        "disposition": "eligible" if sc["gate"] == "ok" else "parked",
        "key": list(spec_key(spec)),
        "score": score,
        "opportunities": {"a": opp_a, "b": opp_b, "window_days": WINDOW_DAYS},
        "screen": sc,
        "effort": eff,
        "meta_problems": problems,
        "blocker": sc["reason"],
        "what_would_change": _belief_decision(conn, belief_id) or _NO_DECISION,
        "evidence_needed": f"{sc['needed_per_arm']} valid days per arm of {feat}"
        if sc["needed_per_arm"]
        else "power could not be sized",
    }
    if sc["gate"] == "blocked":
        out["draft_request"] = draft_request(out)
    return out


def _merge_duplicates(cands: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Hypotheses with an equal (factor, outcome) become one row; every ID is kept."""
    by_key: dict[tuple, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for c in cands:
        key = tuple(c["key"]) if c.get("key") else None
        if key is None:
            out.append(c)
        elif key in by_key:
            first = by_key[key]
            first["lifecycle_ids"] += c["lifecycle_ids"]
            first["merged_slugs"] = [*first.get("merged_slugs", []), c["slug"]]
        else:
            by_key[key] = c
            out.append(c)
    return out


def _waiting_studies(conn: duckdb.DuckDBPyConnection, today: date) -> list[dict[str, Any]]:
    """Approved studies in lab_queue order. Advisory flags only: the queue is untouched."""
    out: list[dict[str, Any]] = []
    for design, _lane in ((d, k) for k, (d, _, _) in lab_queue.LANES.items() if d):
        lane = lane_view(conn, design, today)
        for pos, q in enumerate(lab_queue._queue(conn, design), start=1):
            exp = selflab.load(conn, q["id"])
            if exp is None:
                continue
            try:
                power = selflab.power_estimate(conn, exp)
            except ValueError:
                power = None
            eligible_days = sum(
                1
                for d, _ in selflab._metric_history(conn, exp.outcome_metric)
                if today - timedelta(days=WINDOW_DAYS) <= d < today
            )
            per_arm = eligible_days * ASSIGNED_ALLOCATION
            sc = screen((power or {}).get("needed_per_arm"), per_arm, per_arm)
            try:
                gate = selflab.placebo_gate(
                    conn,
                    slug=exp.slug,
                    outcome_metric=exp.outcome_metric,
                    min_effect=exp.min_effect,
                    design=exp.design,
                    washout_hours=exp.washout_hours,
                )
            except ValueError:
                gate = None
            if gate and gate["false_fire_rate"] > PLACEBO_FAIL_RATE and sc["gate"] == "ok":
                sc = sc | {
                    "gate": "parked",
                    "reason": f"placebo replay fired {gate['false_fire_rate']:.0%} of the time",
                }
            out.append(
                {
                    "kind": "study",
                    "slug": exp.slug,
                    "lifecycle_ids": [q["id"]],
                    "question": exp.hypothesis,
                    "outcome_metric": exp.outcome_metric,
                    "queue_position": pos,
                    "lane": lane,
                    "advisory_gate": sc["gate"],
                    "screen": sc,
                    "is_active_trial": False,
                    "note": "approved and waiting; promotion order is lab_queue's, unchanged",
                }
            )
    return out


def build(conn: duckdb.DuckDBPyConnection, today: date | None = None) -> dict[str, Any]:
    """The Research Director envelope. Read-only; registers and promotes nothing."""
    today = today or datetime.now().astimezone().date()
    hist = history(conn)
    hist_keys = {tuple(h["key"]) for h in hist if h.get("key")}
    hist_text = {norm_key(h["question"]): h for h in hist}
    detectable = research.detectable_in_120d(conn, today)
    reads: dict[str, dict[date, float]] = {}

    cands: list[dict[str, Any]] = []
    rows = conn.execute(
        "SELECT id, slug, question, spec, belief_id, created_at FROM research_hypotheses "
        "WHERE status = 'proposed' ORDER BY created_at, slug"
    ).fetchall()
    for row in rows:
        cands.append(_candidate_hypothesis(conn, row, today, detectable, reads))
    for c in cands:
        if c.get("key") and tuple(c["key"]) in hist_keys:
            c["disposition"] = "parked"
            c["blocker"] = (
                "same factor and outcome as a closed design; add Follows and What changed"
            )
    cands = _merge_duplicates(cands)

    repeats: list[dict[str, Any]] = []
    for lead in collect_leads(conn):
        closed = hist_text.get(lead["key"])
        if closed is not None:
            repeats.append(lead | {"repeats": closed["slug"], "reason": closed["reason"]})
            continue
        cands.append(
            lead
            | {
                "disposition": "needs_design",
                "score": None,
                "blocker": "no valid spec: write a design and submit it for review",
                "is_active_trial": False,
            }
        )

    waiting = _waiting_studies(conn, today)
    eligible = sorted((c for c in cands if c["disposition"] == "eligible"), key=rank_key)
    top = [
        {
            k: c.get(k)
            for k in (
                "slug",
                "kind",
                "score",
                "effort",
                "what_would_change",
                "evidence_needed",
                "blocker",
                "lifecycle_ids",
            )
        }
        | {"is_active_trial": False}
        for c in eligible[:TOP_N]
    ]
    parked = [c for c in cands if c["disposition"] == "parked"]
    needs = [c for c in cands if c["disposition"] == "needs_design"]
    lanes = lab_queue.lanes(conn, today)
    running = [
        {
            "lane": ln["lane"],
            "slug": ln["running"]["slug"],
            "started_on": ln["running"]["started_on"],
        }
        for ln in lanes["lanes"]
        if ln.get("running")
    ]
    monthly = next(ln for ln in lanes["lanes"] if ln["lane"] == "monthly")["block"]

    sources = []
    lo = today - timedelta(days=WINDOW_DAYS)
    for name, s in sorted(reads.items()):
        f = research.feature(name)
        days = sorted(s)
        sources.append(
            {
                "key": name,
                "first_date": days[0].isoformat() if days else None,
                "last_date": days[-1].isoformat() if days else None,
                "valid_dates": sum(1 for d in days if lo <= d < today),
                "unit": f.unit if f else None,
                "definition_version": research_coverage.DICTIONARY_VERSION,
            }
        )
    raw = len(cands) + len(repeats) + len(waiting) + len(hist)
    reasons = [] if eligible else ["no candidate passes the screen today; an empty queue is valid"]
    return {
        "as_of": today.isoformat(),
        "generated_at": datetime.now().astimezone().isoformat(),
        "status": "ready" if eligible else "descriptive",
        "reasons": reasons,
        "sources": sources,
        "counts": {
            "raw": raw,
            "eligible": len(eligible),
            "excluded_by_reason": {
                "parked": len(parked),
                "needs_design": len(needs),
                "repeats_closed_design": len(repeats),
                "closed_history": len(hist),
            },
            "missing": {s["key"]: WINDOW_DAYS - s["valid_dates"] for s in sources},
            "independent_units": len(cands) + len(waiting),
        },
        "data": {
            "top": top,
            "eligible": eligible,
            "parked": parked,
            "needs_design": needs,
            "waiting_studies": waiting,
            "running": running,
            "monthly_block": {
                "state": monthly["state"],
                "slug": monthly["slug"],
                "unchanged": True,
            },
            "repeats": repeats,
            "history": hist,
            "week_key": week_key(today),
            "window_days": WINDOW_DAYS,
        },
    }


def record_weekly(conn: duckdb.DuckDBPyConnection, today: date | None = None) -> dict[str, Any]:
    """Write one notebook note per ISO week; a second call in the same week writes nothing.

    Raises nothing for a repeat: it returns ``written: False`` with the existing id.
    """
    today = today or datetime.now().astimezone().date()
    wk = week_key(today)
    title = f"Research Director weekly {wk}"
    row = conn.execute("SELECT id FROM research_notebook WHERE title = ?", [title]).fetchone()
    if row:
        return {"week": wk, "written": False, "id": row[0]}
    rep = build(conn, today)
    d = rep["data"]
    lines = [
        f"Eligible {rep['counts']['eligible']}, parked {len(d['parked'])}, "
        f"needs design {len(d['needs_design'])}, waiting studies {len(d['waiting_studies'])}."
    ]
    lines += [f"Top: {t['slug']} (score {t['score']['value']})." for t in d["top"]]
    lines += [x["draft_request"] for x in d["parked"] if x.get("draft_request")]
    nid = research.note(
        conn,
        "director",
        "note",
        title,
        "\n".join(lines),
        data={"week": wk, "counts": rep["counts"]},
    )
    return {"week": wk, "written": True, "id": nid}
