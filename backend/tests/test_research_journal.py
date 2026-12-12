"""Quarterly journal: boundaries, frozen revisions, evidence classes and privacy."""

from __future__ import annotations

import inspect
import json
from datetime import UTC, date, datetime

import pytest

from shc import research_journal as rj

CLOSED = date(2027, 1, 2)
Q4_NOW = datetime(2027, 1, 1, 16, 0, tzinfo=UTC)  # 08:00 Pacific, first day after Q4


def _hyp(conn, slug: str, created=datetime(2026, 10, 2, tzinfo=UTC)) -> str:
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, author, status, created_at) "
        "VALUES (?, ?, 'q?', '{}', 'x', 'analyst', 'active', ?)",
        [f"h-{slug}", slug, created],
    )
    return f"h-{slug}"


def _res(conn, rid: str, hid: str, verdict: str, month: int, day: int, look: bool = False) -> None:
    conn.execute(
        "INSERT INTO research_results (id, hypothesis_id, run_at, verdict, effect, ci_low, ci_high, n_a, n_b, power) "
        "VALUES (?, ?, ?, ?, 1.0, 0.2, 1.8, 30, 30, ?)",
        [
            rid,
            hid,
            datetime(2026, month, day, 20, tzinfo=UTC),
            verdict,
            json.dumps({"look": {"per_arm": 30}}) if look else None,
        ],
    )


def _seed(conn) -> None:
    _res(conn, "r1", _hyp(conn, "orig"), "supported", 11, 3)
    _res(conn, "r2", _hyp(conn, "flat"), "ruled_out", 11, 4)
    _res(conn, "r3", _hyp(conn, "repl"), "supported", 12, 1, look=True)
    flip = _hyp(conn, "flip")
    _res(conn, "r4", flip, "supported", 11, 5)
    _res(conn, "r5", flip, "against", 12, 5)
    _res(conn, "r6", _hyp(conn, "open-q"), "inconclusive", 12, 6)


def test_quarter_boundaries_and_validation() -> None:
    assert rj.quarter_range(2026, 4) == (date(2026, 10, 1), date(2026, 12, 31))
    assert rj.quarter_range(2028, 1) == (date(2028, 1, 1), date(2028, 3, 31))
    assert rj.quarter_range(2026, 2) == (date(2026, 4, 1), date(2026, 6, 30))
    assert rj.previous_quarter(date(2027, 1, 1)) == (2026, 4) and rj.previous_quarter(
        date(2026, 7, 1)
    ) == (2026, 2)
    for bad in ((2026, 0), (2026, 5), (1999, 1)):
        with pytest.raises(ValueError):
            rj.quarter_range(*bad)


def test_evidence_classes_stay_distinct(conn) -> None:
    _seed(conn)
    s = rj.build(conn, 2026, 4, today=CLOSED)["data"]["sections"]
    by = lambda sec: {i["slug"]: i for i in s[sec]["items"]}  # noqa: E731
    assert set(by("original")) == {"orig", "flip"} and set(by("replications")) == {"repl"}
    assert by("null")["flat"]["label"] == "no detectable effect at the smallest worthwhile size"
    assert (
        by("null")["flip"]["contradictory"] is True and by("null")["flip"]["verdict"] == "against"
    )
    assert [u["slug"] for u in s["unresolved"]["items"]] == ["open-q"]
    assert s["unresolved"]["items"][0]["label"] == "no evidence yet"
    assert all(
        i["evidence"].startswith("research_")
        for sec in ("original", "null")
        for i in s[sec]["items"]
    )


def test_revision_one_renders_identically_and_revision_two_names_changes(conn) -> None:
    _seed(conn)
    assert rj.generate(conn, 2026, 4, CLOSED, Q4_NOW)["action"] == "created"
    first = rj.build(conn, 2026, 4, 1, CLOSED)["data"]["text"]
    _res(conn, "r7", _hyp(conn, "late"), "supported", 12, 20)  # new data arrives
    assert rj.build(conn, 2026, 4, 1, CLOSED)["data"]["text"] == first
    out = rj.generate(conn, 2026, 4, CLOSED, Q4_NOW)
    assert out["action"] == "revised" and out["revision"] == 2
    p2 = rj.build(conn, 2026, 4, None, CLOSED)["data"]
    assert p2["revision"] == 2 and {"original", "summary"} <= set(p2["changed_sections"])
    assert "calibration" not in p2["changed_sections"] and "Revision 2" in p2["correction"]
    assert rj.build(conn, 2026, 4, 1, CLOSED)["data"]["text"] == first
    assert rj.generate(conn, 2026, 4, CLOSED, Q4_NOW)["action"] == "unchanged"
    assert conn.execute("SELECT count(*) FROM research_editions").fetchone()[0] == 2


def test_open_quarter_is_a_labeled_preview_and_cannot_be_published(conn) -> None:
    _seed(conn)
    today = date(2026, 12, 14)
    rep = rj.build(conn, 2026, 4, today=today)
    assert rep["data"]["open"] and rep["data"]["label"].startswith("Preview through 2026-12-14")
    assert rep["data"]["edition_label"] == "preview, not stored"
    with pytest.raises(ValueError):
        rj.generate(conn, 2026, 4, today)
    assert conn.execute("SELECT count(*) FROM research_editions").fetchone()[0] == 0
    with pytest.raises(ValueError):
        rj.build(conn, 2027, 2, today=today)  # has not begun


def test_missing_sections_and_partial_quarter_are_stated(conn) -> None:
    conn.execute(
        "INSERT INTO research_notebook (id, written_at, author, kind, title) VALUES ('n', ?, 'analyst', 'note', 't')",
        [datetime(2026, 11, 15, tzinfo=UTC)],
    )
    d = rj.build(conn, 2026, 4, today=CLOSED)["data"]
    assert {"original", "null", "replications", "healthspan", "unresolved"} <= set(
        d["missing_sections"]
    )
    assert d["sections"]["methodology"]["partial_quarter"] is True
    assert "No evidence recorded for this section." in d["text"] and "partial quarter" in d["text"]
    assert len(d["sections"]["longitudinal"]["items"]) == len(rj.COMPARED)
    assert rj.build(conn, 2026, 4, today=CLOSED)["status"] == "descriptive"


def test_unknown_revision_is_refused(conn) -> None:
    with pytest.raises(ValueError):
        rj.build(conn, 2026, 4, 3, CLOSED)


def test_no_identifiers_in_print_header_or_payload(conn) -> None:
    _seed(conn)
    d = rj.build(conn, 2026, 4, today=CLOSED)["data"]
    assert d["header"] == "Savage Labs research journal · 2026 Q4 · preview · through 2026-12-31"
    assert not rj.has_identifiers(d["sections"])
    assert rj.has_identifiers({"a": [{"opponent": "x"}]}) and rj.has_identifiers({"Partner": 1})


def test_job_creates_last_quarter_on_the_first_day_and_writes_no_files(conn) -> None:
    _seed(conn)
    assert rj.generate_previous_quarter(conn, Q4_NOW) == {
        "year": 2026,
        "quarter": 4,
        "action": "created",
        "revision": 1,
    }
    assert rj.generate_previous_quarter(conn, Q4_NOW)["action"] == "unchanged"
    src = inspect.getsource(rj)
    for banned in ("open(", "write_text", "write_bytes", "public/", "smtplib", "anthropic"):
        assert banned not in src


def test_route_and_job_registration(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router
    from shc.scheduler.jobs import register_jobs

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.journal(year=2026, quarter=4, revision=None)
    assert {"as_of", "status", "data"} <= set(out)
    with pytest.raises(HTTPException) as exc:
        router.journal(year=2026, quarter=4, revision=9)
    assert exc.value.status_code in (404, 422)

    class Rec:
        def __init__(self) -> None:
            self.ids: list[str] = []

        def add_job(self, *_a, **kw) -> None:
            self.ids.append(kw.get("id", ""))

    rec = Rec()
    register_jobs(rec)  # type: ignore[arg-type]
    assert "research_journal" in rec.ids
