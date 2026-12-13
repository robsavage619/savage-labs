"""Weekly review for Training: three sentences and one adjustment, or "Continue unchanged".

Read-only. Performance comes from ``execution_features`` (verified, delivered
prescriptions only), body-composition and conditioning evidence from the cut review.
The three are kept apart: no composite score, no claim about fat or muscle. Data gaps
are named plainly. A question is offered only when something actionable is missing
and the shared daily budget allows it; this builder never records the ask.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import ask_budget, cut_review
from shc.training import execution_features as ef

PT = ZoneInfo("America/Los_Angeles")
WINDOW_DAYS = 28
CONTINUE = "Continue unchanged"


def _performance(conn: duckdb.DuckDBPyConnection, today: date) -> tuple[str, dict[str, Any]]:
    start = today - timedelta(days=WINDOW_DAYS)
    rows = conn.execute(
        """
        SELECT f.state, count(*) FROM execution_features f
        JOIN (SELECT plan_date, max(revision) r FROM execution_features
              WHERE processing_version = ? GROUP BY plan_date) m
          ON m.plan_date = f.plan_date AND m.r = f.revision
        WHERE f.processing_version = ? AND f.plan_date > ? AND f.plan_date <= ?
        GROUP BY f.state
        """,
        [ef.PROCESSING_VERSION, ef.PROCESSING_VERSION, start, today],
    ).fetchall()
    by = {s: int(n) for s, n in rows}
    verified = sum(n for s, n in by.items() if s in ef.LEARNABLE)
    undelivered = by.get("not_delivered", 0)
    counts = {"verified": verified, "undelivered": undelivered, "by_state": by}
    if verified == 0:
        text = "No delivered prescription has a matched session in the last 4 weeks, so there is no execution history to read yet."
    else:
        done = by.get("completed", 0) + by.get("performed", 0)
        parts = [f"{done} done as written"]
        for s, label in (
            ("attempted", "stopped short"),
            ("substituted", "substituted"),
            ("omitted", "not done, no reason recorded"),
            ("unavailable", "blocked by equipment"),
            ("deliberately_skipped", "skipped on purpose"),
        ):
            if by.get(s):
                parts.append(f"{by[s]} {label}")
        text = f"Of {verified} delivered prescriptions with a matched session in the last 4 weeks, {', '.join(parts)}"
        text += "; description only, fewer than 3." if verified < ef.MIN_VERIFIED else "."
    if undelivered:
        text += f" {undelivered} planned movements never reached Hevy and are not counted."
    return text, counts


def _gap_prompt(
    conn: duckdb.DuckDBPyConnection, now: datetime, waist: dict[str, Any] | None
) -> dict[str, Any] | None:
    if not waist or waist.get("trend"):
        return None
    verdict = ask_budget.can_ask(conn, now, "coach", "waist-tape")
    if not verdict["allowed"]:
        return None
    return {
        "subject_key": "waist-tape",
        "text": "One more tape reading would let waist count toward the cut review. Optional; skip or turn off any time.",
    }


def build(
    conn: duckdb.DuckDBPyConnection, today: date | None = None, now: datetime | None = None
) -> dict[str, Any]:
    """The weekly-review envelope."""
    now = now or datetime.now(PT)
    today = today or now.astimezone(PT).date()
    cut = cut_review.build(conn, today)
    cd = cut["data"]
    perf_text, counts = _performance(conn, today)
    gaps: list[str] = []
    if counts["verified"] == 0:
        gaps.append("no verified execution history in the last 4 weeks")
    if counts["undelivered"]:
        gaps.append(f"{counts['undelivered']} planned movements were never delivered")

    adjustment: dict[str, Any] = {"kind": "continue", "text": CONTINUE, "evidence": []}
    if cd.get("visible"):
        s, w, c, dec = cd["strength"], cd["weight"], cd["conditioning"], cd["decision"]
        wt = w.get("trend")
        body = (
            f"Weekly mean weight moved {wt['change_lbs']:+} lb from {wt['from_week']} to {wt['to_week']} ({wt['direction']})"
            if wt and wt.get("direction") != "unknown"
            else f"Weight has no verified trend yet ({w['trend_status']})"
        )
        waist = cd["waist"]
        body += (
            "; waist has a verified tape trend."
            if waist.get("trend")
            else f"; waist is not verifiable yet ({waist['status']})."
        )
        if c["structured_aerobic_minutes"] is None:
            cond = "Structured aerobic minutes are unknown for these weeks."
        else:
            cond = (
                f"{c['structured_aerobic_minutes']} structured aerobic minutes over 4 weeks; "
                f"court coverage is {'recorded' if c['court_weeks_recorded'] else 'unknown, so no entry is not a rest week'}."
            )
        perf_text += f" Strength: {s['held']} held, {s['changed']} changed, {s['unknown']} unknown of {s['denominator']} lifts."
        if w["covered_weeks"] < w["denominator"]:
            gaps.append(f"weight covers {w['covered_weeks']} of {w['denominator']} weeks")
        if not waist.get("trend"):
            gaps.append("waist is not yet verifiable")
        if c["court_weeks_recorded"] == 0:
            gaps.append("court coverage is unknown")
        if dec["kind"] == "review":
            adjustment = {
                "kind": "review",
                "text": dec["text"],
                "evidence": [f"cut review: {', '.join(s['review'])}"],
            }
        prompt = _gap_prompt(conn, now, waist)
    else:
        body = "Body-composition evidence is reviewed during a Performance Cut."
        cond = "Conditioning is reviewed during a Performance Cut."
        prompt = None
    cands = ef.p4_candidates(conn, today)
    if cands and adjustment["kind"] == "continue":
        c0 = cands[0]
        adjustment = {
            "kind": "ask_coach",
            "text": f"{c0['movement']} changed in {c0['changed']} of its last 3 delivered prescriptions. Worth a coach question before prescribing it again.",
            "evidence": [f"{', '.join(c0['states'])} on {', '.join(c0['dates'])}"],
        }
    return {
        "as_of": str(today),
        "generated_at": now.isoformat(),
        "status": "descriptive" if counts["verified"] >= ef.MIN_VERIFIED else "insufficient",
        "reasons": []
        if counts["verified"] >= ef.MIN_VERIFIED
        else ["fewer than 3 verified opportunities"],
        "sources": ["execution_features", "cut_review"],
        "counts": {
            "raw": counts["verified"] + counts["undelivered"],
            "eligible": counts["verified"],
            "excluded_by_reason": {"not_delivered": counts["undelivered"]},
            "missing": {},
            "independent_units": counts["verified"],
        },
        "data": {
            "sentences": {"performance": perf_text, "body_composition": body, "conditioning": cond},
            "adjustment": adjustment,
            "data_gaps": gaps,
            "prompt": prompt,
            "claims": "three separate readings; no composite score; no fat or muscle change is named",
        },
    }
