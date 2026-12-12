"""Adaptive Measurement: one accepted request, expiry, eligibility, feasibility."""

from __future__ import annotations

import json
import threading
from datetime import UTC, date, datetime, timedelta

import duckdb
import pytest

from shc import measurements as m

MON = datetime(2026, 12, 14, 15, 0, tzinfo=UTC)  # 07:00 Pacific on 2026-12-14
PLAN = json.dumps({"blocks": [{"exercises": [{"name": "Curl"}]}]})
LEG = "leg_tiredness_pre_lift"


def _opp(conn, slug: str = "o1", reviewed: bool = True, status: str = "active") -> str:
    hid = f"h-{slug}"
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, author, status) "
        "VALUES (?, ?, 'q?', '{}', 'x', 'analyst', ?)",
        [hid, slug, status],
    )
    if reviewed:
        conn.execute(
            "INSERT INTO research_notebook (id, author, kind, ref, title) VALUES (?, 'm', 'review', ?, 'ok')",
            [f"n-{slug}", hid],
        )
    return hid


def _plan(conn, *days: date) -> None:
    for d in days:
        conn.execute(
            "INSERT INTO workout_plans (date, plan_json, source) VALUES (?, ?, 'claude')", [d, PLAN]
        )


def _accepted(conn, slug: str = "o1", now: datetime = MON) -> str:
    draft = m.create_draft(conn, _opp(conn, slug), LEG)
    return m.decide(conn, draft["id"], "accept", now)["id"]


def _at(day: date, hour: int = 15) -> datetime:
    return datetime(day.year, day.month, day.day, hour, 0, tzinfo=UTC)


def test_draft_rules(conn) -> None:
    with pytest.raises(m.MeasurementError) as e:
        m.create_draft(conn, _opp(conn, "raw", reviewed=False), LEG)
    assert e.value.kind == "not_found"
    with pytest.raises(m.MeasurementError) as e:
        m.create_draft(conn, _opp(conn, "proposed", status="proposed"), LEG)
    assert e.value.kind == "not_found"
    ok = _opp(conn, "good")
    assert m.create_draft(conn, ok, LEG)["state"] == "draft"
    with pytest.raises(m.MeasurementError) as e:
        m.create_draft(conn, ok, LEG)
    assert e.value.kind == "conflict"
    with pytest.raises(m.MeasurementError) as e:
        m.create_draft(conn, ok, "not_a_metric")
    assert e.value.kind == "invalid"


def test_window_starts_the_day_after_acceptance_for_fourteen_days(conn) -> None:
    rid = _accepted(conn)
    r = m._get(conn, rid)
    assert r["starts_on"] == date(2026, 12, 15) and r["ends_on"] == date(2026, 12, 28)


def test_parallel_accepts_activate_only_one(conn) -> None:
    a = m.create_draft(conn, _opp(conn, "a"), LEG)["id"]
    b = m.create_draft(conn, _opp(conn, "b"), LEG)["id"]
    results: list[str] = []
    gate = threading.Barrier(2)

    def go(rid: str) -> None:
        cur = conn.cursor()
        gate.wait()
        try:
            m.decide(cur, rid, "accept", MON)
            results.append("ok")
        except (m.MeasurementError, duckdb.Error):
            results.append("refused")

    threads = [threading.Thread(target=go, args=(x,)) for x in (a, b)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["ok", "refused"]
    assert conn.execute("SELECT count(*) FROM measurement_active").fetchone()[0] == 1
    assert (
        conn.execute("SELECT count(*) FROM measurement_requests WHERE state='accepted'").fetchone()[
            0
        ]
        == 1
    )


def test_second_accept_is_a_conflict_and_slot_key_blocks_a_second_row(conn) -> None:
    _accepted(conn, "a")
    b = m.create_draft(conn, _opp(conn, "b"), LEG)["id"]
    with pytest.raises(m.MeasurementError) as e:
        m.decide(conn, b, "accept", MON)
    assert e.value.kind == "conflict"
    with pytest.raises(duckdb.ConstraintException):
        conn.execute("INSERT INTO measurement_active VALUES (2, 'x')")


def test_decline_closes_the_draft_for_good(conn) -> None:
    opp = _opp(conn)
    d = m.create_draft(conn, opp, LEG)["id"]
    assert m.decide(conn, d, "decline", MON)["state"] == "declined"
    for decision in ("accept", "decline", "stop"):
        with pytest.raises(m.MeasurementError):
            m.decide(conn, d, decision, MON)
    with pytest.raises(m.MeasurementError):
        m.create_draft(conn, opp, LEG)


def test_stop_hides_the_prompt_at_once_and_frees_the_slot(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    assert m.todays_prompt(conn, _at(day)) is not None
    assert m.decide(conn, rid, "stop", _at(day))["state"] == "stopped"
    assert m.todays_prompt(conn, _at(day)) is None
    nxt = m.create_draft(conn, _opp(conn, "b"), LEG)["id"]
    assert m.decide(conn, nxt, "accept", _at(day))["state"] == "accepted"


def test_expiry_needs_no_job_and_leaves_no_prompt(conn) -> None:
    rid = _accepted(conn)
    late = date(2026, 12, 29)
    _plan(conn, late)
    assert m.todays_prompt(conn, _at(late)) is None
    rep = m.build(conn, _at(late))
    assert rep["data"]["requests"][0]["state"] == "expired" and rep["data"]["active_id"] is None
    with pytest.raises(m.MeasurementError) as e:
        m.respond(conn, rid, late, 5, _at(late))
    assert e.value.kind == "conflict"
    nxt = m.create_draft(conn, _opp(conn, "b"), LEG)["id"]
    assert m.decide(conn, nxt, "accept", _at(late))["state"] == "accepted"  # slot was freed lazily
    assert m._get(conn, rid)["state"] == "expired"


def test_no_planned_lift_means_no_prompt_and_no_opportunity(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    assert m.todays_prompt(conn, _at(day)) is None
    with pytest.raises(m.MeasurementError) as e:
        m.respond(conn, rid, day, 4, _at(day))
    assert "no planned lift" in str(e.value)
    days = m.build(conn, _at(day))["data"]["requests"][0]["days"]
    assert days == [
        {"date": "2026-12-15", "status": "no_planned_lift", "reason": "no planned lift"}
    ]
    assert (
        m.build(conn, _at(day))["data"]["requests"][0]["feasibility"]["eligible_opportunities"] == 0
    )


def test_answer_validation_no_retrospective_entry(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day, day - timedelta(days=1), day + timedelta(days=1))
    for bad in (-1, 11, True, 2.5, "3"):
        with pytest.raises(m.MeasurementError) as e:
            m.respond(conn, rid, day, bad, _at(day))  # type: ignore[arg-type]
        assert e.value.kind == "invalid"
    for other in (day - timedelta(days=1), day + timedelta(days=1)):
        with pytest.raises(m.MeasurementError) as e:
            m.respond(conn, rid, other, 5, _at(day))
        assert e.value.kind == "invalid" and "retrospective" in str(e.value)
    with pytest.raises(m.MeasurementError):
        m.respond(conn, rid, date(2026, 12, 14), 5, MON)  # window starts tomorrow


def test_duplicate_taps_keep_the_first_answer(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    first = m.respond(conn, rid, day, 6, _at(day))
    again = m.respond(conn, rid, day, 2, _at(day, 16))
    assert first["duplicate"] is False and again["duplicate"] is True and again["value"] == 6
    assert conn.execute("SELECT count(*) FROM measurement_responses").fetchone()[0] == 1
    assert m.todays_prompt(conn, _at(day, 17)) is None


def test_skip_is_visible_and_never_valid(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    out = m.respond(conn, rid, day, None, _at(day), skip=True)
    assert out["valid"] is False and out["exclusion_reason"] == "skipped"
    req = m.build(conn, _at(day, 20))["data"]["requests"][0]
    assert req["days"][0]["status"] == "skipped"
    assert (
        req["feasibility"]["eligible_opportunities"] == 1
        and req["feasibility"]["valid_answers"] == 0
    )


def _session(conn, started: datetime) -> None:
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) VALUES (?, 'hevy', ?, 'strength', ?)",
        [f"w{started.isoformat()}", started, "h"],
    )


def test_late_answers_are_excluded_with_a_reason_once_the_session_arrives(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    assert m.respond(conn, rid, day, 5, _at(day, 16))["valid"] is True  # no session known yet
    _session(conn, _at(day, 15))  # the session actually started an hour before the answer
    req = m.build(conn, _at(day, 22))["data"]["requests"][0]
    assert (
        req["days"][0]["status"] == "late"
        and "after the session started" in req["days"][0]["reason"]
    )
    assert req["feasibility"]["valid_answers"] == 0
    assert m.reconcile(conn, rid) == 1
    assert conn.execute("SELECT valid FROM measurement_responses").fetchone()[0] is False


def test_answer_after_a_known_session_start_is_stored_excluded(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    _session(conn, _at(day, 15))
    assert m.todays_prompt(conn, _at(day, 16)) is None  # session already under way
    out = m.respond(conn, rid, day, 5, _at(day, 16))
    assert out["valid"] is False and "late" in out["exclusion_reason"]


def test_existing_field_that_answers_the_same_question_suppresses_collection(
    conn, monkeypatch
) -> None:
    monkeypatch.setitem(m.METRICS[LEG], "existing_field", ("daily_checkin", "energy_1_10"))
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _plan(conn, day)
    conn.execute("INSERT INTO daily_checkin (date, energy_1_10) VALUES (?, 5)", [day])
    assert m.todays_prompt(conn, _at(day)) is None
    with pytest.raises(m.MeasurementError):
        m.respond(conn, rid, day, 5, _at(day))
    assert (
        m.build(conn, _at(day, 20))["data"]["requests"][0]["days"][0]["status"]
        == "covered_by_existing"
    )


def test_feasibility_endpoint_rules() -> None:
    assert m.feasibility(3, 3)["call"] == "insufficient"
    assert m.feasibility(4, 3)["call"] == "feasible_to_propose_longer_study"
    assert m.feasibility(4, 2)["call"] == "burdensome"
    f = m.feasibility(8, 8)
    assert (
        f["performance_claim"] is None
        and f["forecast_input"] is False
        and m.FORECAST_INPUT is False
    )


def test_empty_list_is_honest_and_blocks_untouched(conn) -> None:
    rep = m.build(conn, MON)
    assert rep["data"]["requests"] == [] and rep["status"] == "descriptive" and rep["reasons"]
    before = [
        conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        for t in ("experiments", "experiment_log")
    ]
    rid = _accepted(conn)
    _plan(conn, date(2026, 12, 15))
    m.respond(conn, rid, date(2026, 12, 15), 3, _at(date(2026, 12, 15)))
    assert [
        conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        for t in ("experiments", "experiment_log")
    ] == before


def test_suggestions_reuse_director_draft_text_and_gate_on_review(conn, monkeypatch) -> None:
    _opp(conn, "blocked-a")
    _opp(conn, "blocked-b", reviewed=False)
    fake = {
        "data": {
            "parked": [
                {"slug": "blocked-a", "draft_request": "Draft A"},
                {"slug": "blocked-b", "draft_request": "Draft B"},
                {"slug": "no-block", "draft_request": None},
            ]
        }
    }
    monkeypatch.setattr(m.research_director, "build", lambda c, d: fake)
    out = m.suggestions(conn, date(2026, 12, 14))
    assert out == [
        {
            "slug": "blocked-a",
            "opportunity_id": "h-blocked-a",
            "draft_request": "Draft A",
            "can_draft": True,
        },
        {
            "slug": "blocked-b",
            "opportunity_id": None,
            "draft_request": "Draft B",
            "can_draft": False,
        },
    ]
    assert conn.execute("SELECT count(*) FROM measurement_requests").fetchone() == (0,)


def test_routes_read_and_map_errors(conn, monkeypatch) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router

    @asynccontextmanager
    async def _ctx():
        yield conn

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    monkeypatch.setattr(router, "write_ctx", _ctx)
    out = router.research_measurements()
    assert out["data"]["requests"] == [] and "suggestions" in out["data"]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(router.decide_measurement("nope", router.DecisionIn(decision="accept")))
    assert exc.value.status_code == 404
