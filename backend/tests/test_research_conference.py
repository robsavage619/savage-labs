"""Weekly conference: real artifacts only, one edition per input, honest empty weeks."""

from __future__ import annotations

import inspect
import json
from datetime import UTC, date, datetime

import duckdb
import pytest

from shc import research_conference as rc

WEEK = date(2026, 12, 7)  # Monday
TODAY = date(2026, 12, 14)
IN_WEEK = datetime(2026, 12, 9, 18, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)


def _note(conn, nid: str, author: str, kind: str, title: str, body: str = "", at=IN_WEEK) -> None:
    conn.execute(
        "INSERT INTO research_notebook (id, written_at, author, kind, title, body) VALUES (?, ?, ?, ?, ?, ?)",
        [nid, at, author, kind, title, body],
    )


def _hyp(conn, slug: str = "q1") -> str:
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, author, status) "
        "VALUES (?, ?, 'q?', '{}', 'x', 'analyst', 'active')",
        [f"h-{slug}", slug],
    )
    return f"h-{slug}"


def _result(conn, rid: str, hid: str, verdict: str, day: int, power: str | None = None) -> None:
    conn.execute(
        "INSERT INTO research_results (id, hypothesis_id, run_at, verdict, power) VALUES (?, ?, ?, ?, ?)",
        [rid, hid, datetime(2026, 12, day, 12, 0, tzinfo=UTC), verdict, power],
    )


def _seed(conn) -> None:
    _note(conn, "n1", "hypertrophy", "exploration", "Volume vs e1RM")
    _note(conn, "n2", "analyst", "proposal", "Proposed: sleep and HRV")
    _note(conn, "n3", "methodologist", "review", "Approved: sleep and HRV")
    _note(conn, "n4", "methodologist", "rejection", "Rejected: late caffeine")
    _note(
        conn,
        "n5",
        "recovery",
        "agenda",
        "Recovery agenda updated",
        "Priority 3 → 1: sleep debt\nOpened (P2, open): HRV",
    )
    _note(conn, "n6", "runner", "nightly", "nightly run")
    _note(conn, "n7", "director", "note", "Research Director weekly 2026-W50", "generated")
    _note(
        conn,
        "n8",
        "analyst",
        "proposal",
        "Proposed: outside",
        at=datetime(2026, 12, 20, tzinfo=UTC),
    )


def test_week_validation_and_dst_bounds() -> None:
    assert rc.last_complete_week(TODAY) == WEEK
    for bad in (date(2026, 12, 8), date(2026, 12, 14)):
        with pytest.raises(ValueError):
            rc.validate_week(bad, TODAY)
    fall = rc.bounds(date(2026, 10, 26))
    spring = rc.bounds(date(2027, 3, 8))
    hours = lambda b: (b[1].astimezone(UTC) - b[0].astimezone(UTC)).total_seconds() / 3600  # noqa: E731
    assert hours(fall) == 169 and hours(spring) == 167 and hours(rc.bounds(WEEK)) == 168
    offset = fall[0].utcoffset()
    assert (
        offset is not None and offset.total_seconds() == -7 * 3600
    )  # Monday midnight is still PDT


def test_statements_carry_real_authors_and_open_their_source(conn) -> None:
    _seed(conn)
    rep = rc.build(conn, WEEK, TODAY)
    stmts = rep["data"]["statements"]
    assert {s["id"] for s in stmts} >= {
        "research_notebook:n1",
        "research_notebook:n3",
        "research_notebook:n4",
    }
    assert "research_notebook:n7" not in {s["id"] for s in stmts}  # generated notes are not sources
    assert "research_notebook:n8" not in {s["id"] for s in stmts}  # outside the week
    for s in stmts:
        assert s["date"] and s["source"]["type"] and s["source"]["id"]
        assert conn.execute(
            "SELECT 1 FROM research_notebook WHERE id = ?", [s["source"]["id"].split("#")[0]]
        ).fetchone()
    assert {s["kind"] for s in stmts if s["author"] == "recovery"} == {"priority_change"}
    assert rep["data"]["specialists"]["hypertrophy"]["statements"] == ["research_notebook:n1"]
    assert rep["data"]["specialists"]["recovery"]["name"] == "Recovery"
    assert (
        set(rep["data"]["lenses"]) == set(rc.LENSES) and rep["data"]["lenses"]["simulation"] == []
    )
    assert rep["data"]["heartbeats"]["count"] == 1


def test_running_the_job_twice_yields_one_edition_and_a_change_a_labeled_revision(conn) -> None:
    _seed(conn)
    assert rc.generate(conn, WEEK, NOW)["action"] == "created"
    assert rc.generate(conn, WEEK, NOW)["action"] == "unchanged"
    assert conn.execute("SELECT count(*) FROM research_editions").fetchone()[0] == 1
    _note(conn, "n9", "analyst", "proposal", "Proposed: a late one")
    out = rc.generate(conn, WEEK, NOW)
    assert out == {"week": "2026-12-07", "action": "revised", "revision": 2}
    assert rc.generate(conn, WEEK, NOW)["action"] == "unchanged"
    first = json.loads(
        conn.execute("SELECT payload FROM research_editions WHERE revision = 1").fetchone()[0]
    )
    second = json.loads(
        conn.execute("SELECT payload FROM research_editions WHERE revision = 2").fetchone()[0]
    )
    assert "correction" not in first and "Revised" in second["correction"]
    assert rc.build(conn, WEEK, TODAY)["data"]["edition"]["revision"] == 2


def test_generation_is_not_a_source_of_itself(conn) -> None:
    _seed(conn)
    rc.generate(conn, WEEK, NOW)
    notebook_rows = conn.execute("SELECT count(*) FROM research_notebook").fetchone()[0]
    assert rc.generate(conn, WEEK, NOW)["action"] == "unchanged"
    assert conn.execute("SELECT count(*) FROM research_notebook").fetchone()[0] == notebook_rows


def test_an_empty_week_creates_no_fictional_events(conn) -> None:
    rep = rc.build(conn, WEEK, TODAY)
    assert rep["data"]["statements"] == [] and rep["data"]["no_work_recorded"] is True
    assert "No work recorded this week." in rep["reasons"] and rep["data"]["edition"][
        "label"
    ].startswith("preview")
    assert (
        conn.execute("SELECT count(*) FROM research_editions").fetchone()[0] == 0
    )  # GET writes nothing
    rc.generate(conn, WEEK, NOW)
    stored = rc.build(conn, WEEK, TODAY)
    assert stored["data"]["statements"] == [] and stored["data"]["edition"]["revision"] == 1


def test_reruns_are_heartbeats_and_a_verdict_change_is_work(conn) -> None:
    hid = _hyp(conn)
    _result(conn, "r0", hid, "inconclusive", 1)  # before the week
    _result(conn, "r1", hid, "inconclusive", 8)  # unchanged: heartbeat
    _result(conn, "r2", hid, "supported", 10, json.dumps({"look": {"per_arm": 30}}))
    _result(conn, "r3", hid, "supported", 11)  # unchanged again
    rep = rc.build(conn, WEEK, TODAY)
    ids = [s["id"] for s in rep["data"]["statements"]]
    assert ids == ["research_results:r2"]
    assert rep["data"]["statements"][0]["lens"] == "replication"
    assert {b["id"] for b in rep["data"]["heartbeats"]["items"]} == {
        "research_results:r1",
        "research_results:r3",
    }
    assert rep["counts"]["excluded_by_reason"] == {"heartbeat": 2}


def test_challenges_and_forecast_errors_come_from_their_tables(conn) -> None:
    hid = _hyp(conn)
    conn.execute(
        "INSERT INTO research_challenges (id, hypothesis_id, spec_hash, cutoff, check_id, version, status, created_at) "
        "VALUES ('c1', ?, 's', '2026-12-09', 'leave_month_out', 1, 'fragile', ?)",
        [hid, IN_WEEK],
    )
    conn.execute(
        "INSERT INTO shadow_predictions (target_date, target, model_id, version, issued_at, input_cutoff, prediction) "
        "VALUES ('2026-12-09', 'lnhrv_dev_pct', 'mean', 1, ?, '2026-12-08', 1.0)",
        [IN_WEEK],
    )
    conn.execute(
        "INSERT INTO shadow_outcomes (target_date, target, revision, actual, observed_at, status) "
        "VALUES ('2026-12-09', 'lnhrv_dev_pct', 1, 4.0, ?, 'observed')",
        [IN_WEEK],
    )
    kinds = {s["kind"]: s for s in rc.build(conn, WEEK, TODAY)["data"]["statements"]}
    assert "leave_month_out: fragile" in kinds["challenge"]["text"]
    assert "mean absolute error 3.00 over 1" in kinds["forecast_error"]["text"]


def test_studies_started_are_events_and_ends_are_unavailable(conn) -> None:
    conn.execute(
        "INSERT INTO experiments (id, slug, hypothesis, manipulated, condition_a, condition_b, outcome_metric, started_on) "
        "VALUES ('e1', 'caffeine-late', 'h', 'x', 'a', 'b', 'hrv_next_morning', '2026-12-08')"
    )
    rep = rc.build(conn, WEEK, TODAY)
    assert [s["kind"] for s in rep["data"]["statements"]] == ["study_started"]
    assert (
        "study_end_dates" in rep["data"]["unavailable"]
        and "study_end_dates" in rep["counts"]["missing"]
    )


def test_job_reads_no_block_result_and_calls_nothing_outward() -> None:
    src = inspect.getsource(rc)
    for banned in ("block_experiment", "smtplib", "anthropic", "notify", "push"):
        assert banned not in src.lower().replace(
            "push_", ""
        )  # no block verdict, mail, model or alert


def test_edition_key_is_unique_per_revision(conn) -> None:
    sql = "INSERT INTO research_editions VALUES ('conference', '2026-12-07', 1, '2026-12-13', now(), 1, '[]', '{}', 'h')"
    conn.execute(sql)
    with pytest.raises(duckdb.ConstraintException):
        conn.execute(sql)


def test_route_and_job_registration(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router
    from shc.scheduler.jobs import register_jobs

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.conference(week=None)
    assert {"as_of", "status", "data"} <= set(out)
    with pytest.raises(HTTPException) as exc:
        router.conference(week=date(2026, 12, 9))  # a Wednesday
    assert exc.value.status_code == 422

    class Rec:
        def __init__(self) -> None:
            self.ids: list[str] = []

        def add_job(self, *_a, **kw) -> None:
            self.ids.append(kw.get("id", ""))

    rec = Rec()
    register_jobs(rec)  # type: ignore[arg-type]
    assert "research_conference" in rec.ids
