"""Personal scientific journal: one quarterly edition built from frozen aggregates.

Sections come from recorded, timestamped artifacts and the existing read models, as of the
quarter's cutoff. The stored payload is the edition: rendering is a pure text template over
it, so a revision never changes when later data arrives, and nothing needs a hosted model.
Editions live in `research_editions` (kind 'journal'); nothing here writes a file, posts or
publishes. A section that has no evidence says so instead of vanishing.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import duckdb

from shc import healthspan_review, periods, research, research_coverage, shadow

log = logging.getLogger(__name__)

PT = ZoneInfo("America/Los_Angeles")
KIND = "journal"
DEFINITION_VERSION = 1
SECTIONS = (
    ("summary", "Opening summary"),
    ("longitudinal", "Longitudinal comparisons"),
    ("original", "Original results"),
    ("null", "Failed and null findings"),
    ("replications", "Replications"),
    ("calibration", "Forecast calibration"),
    ("healthspan", "Healthspan observations"),
    ("unresolved", "Unresolved questions"),
    ("methodology", "Methodology"),
)
COMPARED = ("lifting_days", "sleep_hours", "hrv_ms")
_FAVOURABLE = research._FAVOURABLE
_DECISIVE = research._DECISIVE
_LABEL = {
    "supported": "supported",
    "direction": "right direction, smaller than worthwhile not shown",
    "against": "evidence against (opposite the prediction)",
    "ruled_out": "no detectable effect at the smallest worthwhile size",
}
_NO_EVIDENCE = "no evidence yet"
_BANNED_KEYS = ("opponent", "partner", "player", "dob", "address", "email")


def quarter_range(year: int, quarter: int) -> tuple[date, date]:
    """First and last calendar day of a quarter.

    Raises:
        ValueError: Unsupported year or a quarter outside 1 to 4.
    """
    if not 2020 <= year <= 2100 or quarter not in (1, 2, 3, 4):
        raise ValueError("year must be 2020-2100 and quarter 1-4")
    start = date(year, 3 * quarter - 2, 1)
    nxt = date(year + 1, 1, 1) if quarter == 4 else date(year, 3 * quarter + 1, 1)
    return start, nxt - timedelta(days=1)


def previous_quarter(today: date) -> tuple[int, int]:
    """The quarter that ended before `today`'s quarter began."""
    q = (today.month - 1) // 3 + 1
    return (today.year - 1, 4) if q == 1 else (today.year, q - 1)


def print_header(year: int, quarter: int, revision: int | None, through: str) -> str:
    """Page header for print: edition identity only, never a name or health value."""
    rev = f"revision {revision}" if revision else "preview"
    return f"Savage Labs research journal · {year} Q{quarter} · {rev} · through {through}"


def _span(start: date, end: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(start, time.min, PT),
        datetime.combine(end + timedelta(days=1), time.min, PT),
    )


def evidence_label(verdict: str) -> str:
    """Plain label for a verdict; unreached verdicts are 'no evidence yet', not a null."""
    return _LABEL.get(verdict, _NO_EVIDENCE)


def section_hash(section: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(section, sort_keys=True, default=str).encode()).hexdigest()[
        :16
    ]


def changed_sections(old: dict[str, str], new: dict[str, str]) -> list[str]:
    """Section ids whose content hash differs between two revisions."""
    return [k for k, _ in SECTIONS if old.get(k) != new.get(k)]


def has_identifiers(obj: Any) -> bool:
    """True if any key in a nested payload names a person or contact detail."""
    if isinstance(obj, dict):
        return any(k.lower() in _BANNED_KEYS or has_identifiers(v) for k, v in obj.items())
    if isinstance(obj, list):
        return any(has_identifiers(v) for v in obj)
    return False


def _results(conn: duckdb.DuckDBPyConnection, lo: datetime, hi: datetime) -> list[dict[str, Any]]:
    """Result events in the span; unchanged reruns are dropped."""
    rows = conn.execute(
        "SELECT r.id, r.run_at, r.verdict, r.effect, r.ci_low, r.ci_high, r.n_a, r.n_b, r.power, h.slug, "
        "lag(r.verdict) OVER (PARTITION BY r.hypothesis_id ORDER BY r.run_at, r.id), r.hypothesis_id "
        "FROM research_results r JOIN research_hypotheses h ON h.id = r.hypothesis_id"
    ).fetchall()
    out = []
    for rid, at, verdict, eff, lo_ci, hi_ci, na, nb, power, slug, prior, hid in rows:
        if not lo <= at < hi or prior == verdict:
            continue
        out.append(
            {
                "evidence": f"research_results:{rid}",
                "as_of": at.astimezone(PT).date().isoformat(),
                "hypothesis": hid,
                "slug": slug,
                "verdict": verdict,
                "label": evidence_label(verdict),
                "effect": eff,
                "ci": [lo_ci, hi_ci],
                "n": [na, nb],
                "look": bool(power) and json.loads(power).get("look") is not None,
            }
        )
    return sorted(out, key=lambda r: (r["as_of"], r["evidence"]))


def _flag_contradictions(items: list[dict[str, Any]]) -> None:
    by: dict[str, set[str]] = {}
    for i in items:
        by.setdefault(i["hypothesis"], set()).add(i["verdict"])
    for i in items:
        v = by[i["hypothesis"]]
        i["contradictory"] = bool(v & set(_FAVOURABLE)) and "against" in v


def _section(sid: str, items: list[Any], note: str | None = None, **extra: Any) -> dict[str, Any]:
    ids = [
        e
        for i in items
        for e in ([i["evidence"]] if isinstance(i, dict) and "evidence" in i else [])
    ]
    return {"id": sid, "items": items, "evidence": ids, "empty": not items, "note": note, **extra}


def assemble(
    conn: duckdb.DuckDBPyConnection, year: int, quarter: int, cutoff: date
) -> dict[str, Any]:
    """Every section as of `cutoff`, plus per-section hashes and coverage."""
    start, end = quarter_range(year, quarter)
    lo, hi = _span(start, min(end, cutoff))
    res = _results(conn, lo, hi)
    _flag_contradictions(res)
    favourable = [r for r in res if r["verdict"] in _FAVOURABLE]
    original = [r for r in favourable if not r["look"]]
    replications = [r for r in favourable if r["look"]]
    null = [r for r in res if r["verdict"] in ("against", "ruled_out") or r["contradictory"]]

    longi = []
    for m in COMPARED:
        try:
            p = periods.build(conn, m, None, None, 8, cutoff)
            longi.append(
                {
                    "evidence": f"periods:{m}@{cutoff.isoformat()}",
                    "as_of": cutoff.isoformat(),
                    "metric": m,
                    "status": p["status"],
                    "reasons": p["reasons"],
                    "delta": p["data"].get("delta"),
                    "stale_rollup": p["data"].get("stale_rollup"),
                }
            )
        except ValueError as exc:
            longi.append(
                {
                    "evidence": f"periods:{m}@{cutoff.isoformat()}",
                    "as_of": cutoff.isoformat(),
                    "metric": m,
                    "status": "unavailable",
                    "reasons": [str(exc)],
                    "delta": None,
                    "stale_rollup": None,
                }
            )

    cal = []
    for t in shadow.TARGETS:
        s = shadow.score(conn, t, 90, cutoff)
        cal.append(
            {
                "evidence": f"shadow:{t}@{cutoff.isoformat()}",
                "as_of": cutoff.isoformat(),
                "target": t,
                "status": s["status"],
                "reasons": s["reasons"],
                "counts": s["counts"],
                "review": s["data"].get("review"),
            }
        )

    hs = healthspan_review.build(conn, cutoff)
    health = [
        {
            "evidence": f"health_markers:{m['marker']}@{cutoff.isoformat()}",
            "as_of": cutoff.isoformat(),
            "marker": m["marker"],
            "value": m.get("value"),
            "unit": m.get("unit"),
        }
        for m in hs["data"]["markers"]
        if m.get("value") is not None
    ]

    end_ts = _span(start, min(end, cutoff))[1]
    decided = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT hypothesis_id FROM research_results WHERE verdict IN "
            f"({', '.join(repr(v) for v in _DECISIVE)}) AND run_at < ?",
            [end_ts],
        ).fetchall()
    }
    closed = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT ref FROM research_notebook WHERE kind IN ('retirement', 'rejection') AND written_at < ?",
            [end_ts],
        ).fetchall()
    }
    unresolved = [
        {
            "evidence": f"research_hypotheses:{hid}",
            "as_of": created.astimezone(PT).date().isoformat(),
            "slug": slug,
            "label": _NO_EVIDENCE,
        }
        for hid, slug, created in conn.execute(
            "SELECT id, slug, created_at FROM research_hypotheses WHERE created_at < ? ORDER BY created_at, slug",
            [end_ts],
        ).fetchall()
        if hid not in decided and hid not in closed
    ]

    cov = research_coverage.coverage(conn, 90, cutoff)
    first = conn.execute("SELECT min(written_at) FROM research_notebook").fetchone()
    first_day = first[0].astimezone(PT).date() if first and first[0] else None
    method = {
        "versions": {
            "journal": DEFINITION_VERSION,
            "dictionary": research_coverage.DICTIONARY_VERSION,
        },
        "denominators": {
            "adherence_rows": cov["counts"]["raw"],
            "verified_sessions": cov["counts"]["eligible"],
        },
        "exclusions": cov["counts"]["excluded_by_reason"],
        "data_begins": first_day.isoformat() if first_day else None,
        "partial_quarter": bool(first_day and first_day > start),
    }
    body = {
        "longitudinal": _section("longitudinal", longi),
        "original": _section("original", original),
        "null": _section("null", null),
        "replications": _section("replications", replications),
        "calibration": _section("calibration", cal),
        "healthspan": _section("healthspan", health),
        "unresolved": _section("unresolved", unresolved),
        "methodology": {
            "id": "methodology",
            "items": [],
            "evidence": [],
            "empty": False,
            "note": None,
            **method,
        },
    }
    body["summary"] = _section(
        "summary",
        [],
        note=(
            f"{len(res)} result event(s): {len(original)} original, {len(replications)} replication, "
            f"{len(null)} null, failed or contradictory; {len(unresolved)} question(s) unresolved."
        ),
    )
    return {"sections": body, "hashes": {k: section_hash(v) for k, v in body.items()}}


def render_text(payload: dict[str, Any]) -> str:
    """Deterministic plain-text edition from the stored payload alone."""
    lines = [
        print_header(
            payload["year"], payload["quarter"], payload.get("revision"), payload["cutoff"]
        ),
        payload["label"],
    ]
    if payload.get("correction"):
        lines.append(payload["correction"])
    for sid, title in SECTIONS:
        s = payload["sections"][sid]
        lines += ["", title.upper()]
        if sid == "summary":
            lines.append(s["note"])
        elif sid == "methodology":
            lines += [
                f"Versions: journal {s['versions']['journal']}, dictionary {s['versions']['dictionary']}.",
                f"Denominators: {s['denominators']['adherence_rows']} adherence rows, "
                f"{s['denominators']['verified_sessions']} verified sessions.",
                f"Exclusions: {json.dumps(s['exclusions'], sort_keys=True)}.",
                f"Data begins {s['data_begins'] or 'unknown'}"
                f"{' (partial quarter)' if s['partial_quarter'] else ''}.",
                f"Missing sections: {', '.join(payload['missing_sections']) or 'none'}.",
            ]
        elif s["empty"]:
            lines.append("No evidence recorded for this section.")
        for i in s["items"]:
            tag = " [CONTRADICTORY]" if i.get("contradictory") else ""
            what = i.get("label") or i.get("status") or ""
            who = i.get("slug") or i.get("metric") or i.get("target") or i.get("marker") or ""
            lines.append(f"- {who}: {what}{tag} ({i['evidence']}, as of {i['as_of']})")
    return "\n".join(lines)


def _payload(
    conn: duckdb.DuckDBPyConnection, year: int, quarter: int, cutoff: date, is_open: bool
) -> dict[str, Any]:
    a = assemble(conn, year, quarter, cutoff)
    missing = [
        sid for sid, _ in SECTIONS if a["sections"][sid]["empty"] and sid not in ("summary",)
    ]
    label = (
        f"Preview through {cutoff.isoformat()}; the quarter is still open."
        if is_open
        else f"Closed quarter, cutoff {cutoff.isoformat()}."
    )
    return {
        "year": year,
        "quarter": quarter,
        "cutoff": cutoff.isoformat(),
        "open": is_open,
        "label": label,
        "sections": a["sections"],
        "section_hashes": a["hashes"],
        "missing_sections": missing,
    }


def _stored(
    conn: duckdb.DuckDBPyConnection, start: date, revision: int | None
) -> dict[str, Any] | None:
    sql = (
        "SELECT revision, generated_at, content_hash, payload FROM research_editions "
        "WHERE kind = ? AND period_start = ?"
    )
    args: list[Any] = [KIND, start]
    if revision is not None:
        sql, args = sql + " AND revision = ?", [*args, revision]
    r = conn.execute(sql + " ORDER BY revision DESC LIMIT 1", args).fetchone()
    return (
        None
        if r is None
        else {"revision": r[0], "generated_at": r[1], "hash": r[2], "payload": json.loads(r[3])}
    )


def _edition_hash(sections_hashes: dict[str, str]) -> str:
    return hashlib.sha256(
        json.dumps({"v": DEFINITION_VERSION, "h": sections_hashes}, sort_keys=True).encode()
    ).hexdigest()


def generate(
    conn: duckdb.DuckDBPyConnection,
    year: int,
    quarter: int,
    today: date,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Store a closed quarter's edition once; changed sources append a revision naming what changed.

    Raises:
        ValueError: The quarter is still open or invalid.
    """
    start, end = quarter_range(year, quarter)
    if today <= end:
        raise ValueError("quarter is still open; only a closed quarter can be published")
    now = now or datetime.now(PT)
    payload = _payload(conn, year, quarter, end, False)
    h = _edition_hash(payload["section_hashes"])
    prior = _stored(conn, start, None)
    if prior and prior["hash"] == h:
        return {
            "year": year,
            "quarter": quarter,
            "action": "unchanged",
            "revision": prior["revision"],
        }
    rev = prior["revision"] + 1 if prior else 1
    payload["revision"] = rev
    if prior:
        changed = changed_sections(prior["payload"]["section_hashes"], payload["section_hashes"])
        payload["changed_sections"] = changed
        payload["correction"] = f"Revision {rev}: changed sections: {', '.join(changed)}."
    conn.execute(
        "INSERT INTO research_editions (kind, period_start, revision, period_end, generated_at, "
        "definition_version, source_manifest, payload, content_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            KIND,
            start,
            rev,
            end,
            now,
            DEFINITION_VERSION,
            json.dumps(payload["section_hashes"]),
            json.dumps(payload, default=str),
            h,
        ],
    )
    return {
        "year": year,
        "quarter": quarter,
        "action": "revised" if prior else "created",
        "revision": rev,
    }


def generate_previous_quarter(
    conn: duckdb.DuckDBPyConnection, now: datetime | None = None
) -> dict[str, Any]:
    """The 08:00 Pacific job body on the first day after a quarter."""
    now = now or datetime.now(PT)
    today = now.astimezone(PT).date()
    y, q = previous_quarter(today)
    return generate(conn, y, q, today, now)


def build(
    conn: duckdb.DuckDBPyConnection,
    year: int,
    quarter: int,
    revision: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Journal envelope. A closed quarter reads its stored revision; an open one is a preview.

    Raises:
        ValueError: Bad quarter, a quarter that has not begun, or an unknown revision.
    """
    today = today or datetime.now(PT).date()
    start, end = quarter_range(year, quarter)
    if start > today:
        raise ValueError("that quarter has not begun")
    is_open = today <= end
    stored = None if is_open else _stored(conn, start, revision)
    if revision is not None and stored is None:
        raise ValueError(f"no revision {revision} for {year} Q{quarter}")
    if stored:
        payload, rev, status, reasons = stored["payload"], stored["revision"], "ready", []
    else:
        cutoff = today if is_open else end
        payload = _payload(conn, year, quarter, cutoff, is_open)
        rev, status = None, "descriptive"
        reasons = (
            [payload["label"]]
            if is_open
            else ["Closed quarter with no stored edition yet; this is a preview."]
        )
    sec = payload["sections"]
    return {
        "as_of": today.isoformat(),
        "generated_at": datetime.now().astimezone().isoformat(),
        "status": status,
        "reasons": reasons
        + (
            [f"Missing sections: {', '.join(payload['missing_sections'])}."]
            if payload["missing_sections"]
            else []
        ),
        "sources": [
            {
                "key": "research_editions",
                "first_date": start.isoformat(),
                "last_date": end.isoformat(),
                "valid_dates": 1 if stored else 0,
                "unit": "editions",
                "definition_version": DEFINITION_VERSION,
            }
        ],
        "counts": {
            "raw": sum(len(s["items"]) for s in sec.values()),
            "eligible": sum(len(s["evidence"]) for s in sec.values()),
            "excluded_by_reason": sec["methodology"]["exclusions"],
            "missing": {k: 1 for k in payload["missing_sections"]},
            "independent_units": len({e for s in sec.values() for e in s["evidence"]}),
        },
        "data": payload
        | {
            "revision": rev,
            "header": print_header(year, quarter, rev, payload["cutoff"]),
            "text": render_text(payload | {"revision": rev}),
            "edition_label": "stored edition" if stored else "preview, not stored",
        },
    }
