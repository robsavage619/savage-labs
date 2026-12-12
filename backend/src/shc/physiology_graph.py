"""Personal physiology graph: an evidence browser derived at read time.

Edges come only from structured, reviewed records: a hypothesis spec (exposure, outcome,
lag) or an experiment row (manipulated variable, outcome metric). Nothing is inferred from
prose and no causal path is composed: multi-hop effects are never merged. Unreviewed
findings are excluded, withdrawn ones are kept but hidden by default, and a missing prior
citation stays missing. Read-only; there is no graph store.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import block_experiment, research, research_challenges

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
DOMAINS = ("all", "muscle", "body", "cardio", "recovery", "other")
REVIEWED = ("active", "retired")
TEXT_LIMIT = 300
HISTORY_LIMIT = 12
VERDICT_STATUS = {
    "supported": "supported",
    "against": "contradicted",
    "ruled_out": "contradicted",
    "direction": "inconclusive",
    "inconclusive": "inconclusive",
    "retrospective": "inconclusive",
}
EXPERIMENT_STATUS = {
    "CONFIRMED": "supported",
    "REFUTED": "contradicted",
    "INCONCLUSIVE": "inconclusive",
    "INSUFFICIENT_N": "inconclusive",
}
RANDOMIZED = ("randomized_alternating", "randomized_per_session")


def _text(s: str | None) -> str | None:
    """Plain text only, bounded; the client must render it as text, never as HTML."""
    if s is None:
        return None
    s = " ".join(s.split())
    return s if len(s) <= TEXT_LIMIT else s[: TEXT_LIMIT - 1] + "…"


def _label(name: str) -> str:
    f = research.feature(name)
    return f.label if f else name


def _identity(r: dict[str, Any]) -> tuple:
    return (r["n_a"], r["n_b"], r["effect"], r["ci_low"], r["ci_high"], r["verdict"])


def _history(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Reruns on identical data collapse into one entry; newest distinct result first."""
    seen: dict[tuple, dict[str, Any]] = {}
    for r in results:
        h = seen.setdefault(
            _identity(r), {**r, "first_run": r["run_at"], "runs": 0, "result_ids": []}
        )
        h["runs"] += 1
        h["result_ids"].append(r["id"])
        h["run_at"] = r["run_at"]
    return sorted(seen.values(), key=lambda h: h["run_at"], reverse=True)


def _challenge_block(conn: duckdb.DuckDBPyConnection, hid: str) -> dict[str, Any]:
    latest: dict[str, tuple] = {}
    for check, status, reason, _ver, _cutoff in conn.execute(
        "SELECT check_id, status, reason, version, cutoff FROM research_challenges "
        "WHERE hypothesis_id = ? ORDER BY cutoff DESC, version DESC",
        [hid],
    ).fetchall():
        latest.setdefault(check, (status, reason))
    states = {s for s, _ in latest.values()}
    status = (
        "none_run"
        if not latest
        else "invalid"
        if "invalid" in states
        else "fragile"
        if "fragile" in states
        else "pass"
        if "pass" in states
        else "skipped"
    )
    return {
        "status": status,
        "objections": [
            {"check": c, "status": s, "reason": _text(r)}
            for c, (s, r) in sorted(latest.items())
            if s in ("fragile", "invalid")
        ],
    }


def _decisions(conn: duckdb.DuckDBPyConnection, hid: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT written_at, kind, title FROM research_notebook WHERE ref = ? "
        "AND kind IN ('review', 'rejection', 'retirement', 'result') "
        "ORDER BY written_at DESC LIMIT ?",
        [hid, HISTORY_LIMIT],
    ).fetchall()
    return [{"at": w.isoformat(), "kind": k, "title": _text(t)} for w, k, t in rows]


def _hypothesis_edges(
    conn: duckdb.DuckDBPyConnection, excluded: dict[str, int], unlinked: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    results: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid, hid, run_at, na, nb, eff, lo, hi, verdict, de in conn.execute(
        "SELECT id, hypothesis_id, run_at, n_a, n_b, effect, ci_low, ci_high, verdict, "
        "design_effect FROM research_results ORDER BY run_at, id"
    ).fetchall():
        if verdict == "insufficient":
            continue
        results[hid].append(
            {
                "id": rid,
                "run_at": run_at,
                "n_a": na,
                "n_b": nb,
                "effect": eff,
                "ci_low": lo,
                "ci_high": hi,
                "verdict": verdict,
                "design_effect": de,
            }
        )
    out = []
    rows = conn.execute(
        "SELECT h.id, h.slug, h.question, h.spec, h.spec_hash, h.status, h.created_at, "
        "h.belief_id, b.prior_mean, b.prior_sd, b.prior_source, b.unit "
        "FROM research_hypotheses h LEFT JOIN research_beliefs b ON b.id = h.belief_id "
        "ORDER BY h.created_at, h.slug"
    ).fetchall()
    for hid, slug, question, spec_json, shash, status, _created, bid, pm, psd, psrc, unit in rows:
        if status not in REVIEWED:
            excluded[f"unreviewed_{status}"] += 1
            continue
        try:
            spec = json.loads(spec_json)
            exposure, outcome = spec["exposure"]["feature"], spec["outcome"]
        except (ValueError, KeyError, TypeError):
            unlinked.append(
                {
                    "type": "hypothesis",
                    "id": hid,
                    "text": _text(question),
                    "reason": "spec has no structured exposure and outcome",
                }
            )
            continue
        lag = int(spec.get("lag", 1))
        hist = _history(results.get(hid, []))
        cur = hist[0] if hist else None
        retired = status == "retired"
        verdict_status = VERDICT_STATUS.get(cur["verdict"], "inconclusive") if cur else "pending"
        citation = (psrc or "").strip() or None
        span_end = cur["run_at"].date().isoformat() if cur else None
        missing: dict[str, str] = {}
        if cur is None:
            missing["effect"] = "no eligible result yet"
        if unit is None:
            missing["unit"] = "no linked belief unit"
        if bid is None:
            missing["prior"] = "no linked belief"
        elif citation is None:
            missing["prior_citation"] = "belief has no citation"
        out.append(
            {
                "key": f"{exposure}|{outcome}|lag{lag}|observational|{shash}",
                "exposure": exposure,
                "outcome": outcome,
                "lag": lag,
                "temporal": "exposure_precedes_outcome" if lag > 0 else "same_day",
                "design": "observational",
                "evidence_type": "observational",
                "spec_version": shash,
                "status": "withdrawn" if retired else verdict_status,
                "last_status_before_withdrawal": verdict_status if retired else None,
                "question": _text(question),
                "expected_sign": spec.get("expected_sign"),
                "effect": cur["effect"] if cur else None,
                "unit": unit,
                "interval": [cur["ci_low"], cur["ci_high"]] if cur else None,
                "independent_n": (cur["n_a"] or 0) + (cur["n_b"] or 0) if cur else None,
                "design_effect": cur["design_effect"] if cur else None,
                "date_span": {"start": spec.get("start_date"), "end": span_end},
                "confounders": list(spec.get("adjust", [])),
                "prior": {
                    "mean": pm,
                    "sd": psd,
                    "citation": citation,
                    "source": "research_beliefs",
                }
                if bid is not None
                else None,
                "challenge": _challenge_block(conn, hid),
                "source_ids": [{"type": "hypothesis", "id": hid, "slug": slug}]
                + [{"type": "result", "id": i} for i in (cur["result_ids"] if cur else [])]
                + ([{"type": "belief", "id": bid}] if bid else []),
                "history": [
                    {
                        "result_ids": h["result_ids"],
                        "runs": h["runs"],
                        "first_run": h["first_run"].date().isoformat(),
                        "last_run": h["run_at"].date().isoformat(),
                        "verdict": h["verdict"],
                        "effect": h["effect"],
                        "interval": [h["ci_low"], h["ci_high"]],
                    }
                    for h in hist
                ],
                "decisions": _decisions(conn, hid),
                "withdrawal": research_challenges._retirement(conn, hid) if retired else None,
                "review_on": None,
                "protocol": None,
                "missing": missing,
            }
        )
    return out


def _experiment_edges(
    conn: duckdb.DuckDBPyConnection, excluded: dict[str, int]
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT e.id, e.slug, e.hypothesis, e.manipulated, e.outcome_metric, e.design, "
        "e.status, e.started_on, e.planned_end, r.verdict, r.n_a, r.n_b, r.effect, "
        "r.effect_ci_low, r.effect_ci_high, r.scored_at "
        "FROM experiments e LEFT JOIN experiment_result r ON r.experiment_id = e.id "
        "ORDER BY e.started_on, e.slug"
    ).fetchall()
    out = []
    for (
        eid,
        slug,
        hyp,
        manip,
        metric,
        design,
        status,
        start,
        end,
        verdict,
        na,
        nb,
        eff,
        lo,
        hi,
        at,
    ) in rows:
        fixed = slug == block_experiment.SLUG
        etype = (
            "fixed_block" if fixed else "randomized" if design in RANDOMIZED else "observational"
        )
        done = verdict is not None
        if status == "abandoned":
            st = "withdrawn"
        else:
            st = EXPERIMENT_STATUS.get(verdict, "inconclusive") if done else "pending"
        review_on = block_experiment.LAST_WEEK + timedelta(days=6) if fixed else end
        pending_only = fixed and not done
        missing = {"unit": "experiments record no outcome unit"}
        if not done:
            missing["effect"] = "no scored result yet"
        out.append(
            {
                "key": f"intervention:{manip}|{metric}|lag0|{design}|{slug}",
                "exposure": f"intervention:{manip}",
                "outcome": metric,
                "lag": 0,
                "temporal": "assigned_before_outcome" if etype == "randomized" else "protocol",
                "design": design,
                "evidence_type": etype,
                "spec_version": slug,
                "status": st,
                "last_status_before_withdrawal": None,
                "question": _text(hyp),
                "expected_sign": None,
                "effect": None if pending_only else eff,
                "unit": None,
                "interval": None if pending_only or not done else [lo, hi],
                "independent_n": None if pending_only or not done else (na or 0) + (nb or 0),
                "design_effect": None,
                "date_span": {
                    "start": start.isoformat() if start else None,
                    "end": at.date().isoformat() if at else None,
                },
                "confounders": [],
                "prior": None,
                "challenge": {"status": "none_run", "objections": []},
                "source_ids": [{"type": "experiment", "id": eid, "slug": slug}],
                "history": [],
                "decisions": [],
                "withdrawal": None,
                "review_on": review_on.isoformat() if review_on else None,
                "protocol": {"slug": slug, "design": design} if pending_only else None,
                "missing": missing,
            }
        )
    return out


def _flag_opposition(edges: list[dict[str, Any]]) -> None:
    """Mark edges whose estimate points the other way from another edge on the same pair."""
    by_pair: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for e in edges:
        if e["effect"]:
            by_pair[(e["exposure"], e["outcome"])].append(e)
    for e in edges:
        peers = by_pair.get((e["exposure"], e["outcome"]), [])
        e["opposed_by"] = (
            sorted(p["key"] for p in peers if e["effect"] and p["effect"] * e["effect"] < 0)
            if e["effect"]
            else []
        )


def build(
    conn: duckdb.DuckDBPyConnection,
    today: date | None = None,
    domain: str = "all",
    outcome: str | None = None,
    include_withdrawn: bool = False,
) -> dict[str, Any]:
    """Reviewed evidence as nodes and edges, derived from the stored records.

    Args:
        conn: Read connection.
        today: Pacific date to treat as today.
        domain: One of ``DOMAINS``; filters by the outcome's goal category.
        outcome: Keep only edges into this outcome (its direct neighbors).
        include_withdrawn: Also return withdrawn evidence (kept in history otherwise).

    Returns:
        The common analytics envelope; ``data`` has ``nodes``, ``edges``, ``unlinked``.

    Raises:
        ValueError: ``domain`` is not allowed.
    """
    if domain not in DOMAINS:
        raise ValueError(f"domain must be one of {list(DOMAINS)}")
    today = today or datetime.now(PT).date()
    excluded: dict[str, int] = defaultdict(int)
    unlinked: list[dict[str, Any]] = []
    edges = _hypothesis_edges(conn, excluded, unlinked) + _experiment_edges(conn, excluded)
    linked = {r[0] for r in conn.execute("SELECT belief_id FROM research_hypotheses").fetchall()}
    for bid, claim in conn.execute("SELECT id, claim FROM research_beliefs ORDER BY id").fetchall():
        if bid not in linked:
            unlinked.append(
                {
                    "type": "belief",
                    "id": bid,
                    "text": _text(claim),
                    "reason": "no hypothesis gives it a structured exposure",
                }
            )
    total = len(edges)
    if domain != "all":
        edges = [e for e in edges if research.goal_of(e["outcome"], conn) == domain]
    withdrawn = sum(1 for e in edges if e["status"] == "withdrawn")
    if not include_withdrawn:
        edges = [e for e in edges if e["status"] != "withdrawn"]
        if withdrawn:
            excluded["withdrawn_hidden"] = withdrawn
    outcomes: dict[str, int] = defaultdict(int)
    for e in edges:
        outcomes[e["outcome"]] += 1
    if outcome is not None:
        edges = [e for e in edges if e["outcome"] == outcome]
    edges.sort(key=lambda e: (e["outcome"], e["exposure"], e["key"]))
    _flag_opposition(edges)
    ids = {e["exposure"] for e in edges} | {e["outcome"] for e in edges}
    nodes = [
        {
            "id": i,
            "kind": "intervention" if i.startswith("intervention:") else "feature",
            "label": i.removeprefix("intervention:")
            if i.startswith("intervention:")
            else _label(i),
        }
        for i in sorted(ids)
    ]
    missing = {
        "prior_citation": sum(1 for e in edges if "prior_citation" in e["missing"]),
        "effect": sum(1 for e in edges if "effect" in e["missing"]),
    }
    return {
        "as_of": str(today),
        "generated_at": datetime.now(PT).isoformat(),
        "status": "descriptive" if edges else "insufficient",
        "reasons": [] if edges else ["no reviewed evidence with a structured exposure and outcome"],
        "sources": [
            {
                "key": k,
                "first_date": None,
                "last_date": None,
                "valid_dates": 0,
                "unit": "records",
                "definition_version": "p7-v1",
            }
            for k in ("research_hypotheses", "research_results", "experiments")
        ],
        "counts": {
            "raw": total,
            "eligible": len(edges),
            "excluded_by_reason": dict(excluded),
            "missing": missing,
            "independent_units": len({(e["exposure"], e["outcome"]) for e in edges}),
        },
        "data": {
            "domain": domain,
            "selected_outcome": outcome,
            "outcomes": [
                {"id": o, "label": _label(o), "edges": n} for o, n in sorted(outcomes.items())
            ],
            "nodes": nodes,
            "edges": edges,
            "unlinked": unlinked,
            "notes": [
                "an edge records a studied exposure and outcome, not a causal path",
                "multi-hop effects are never combined",
                "only reviewed findings appear; withdrawn evidence is hidden unless requested",
            ],
        },
    }
