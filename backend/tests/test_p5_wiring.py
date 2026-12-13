"""P5 hooks: ask budget on the measurement prompt, p4 trigger, guarded Hevy call (synthetic)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, timedelta

from shc import ask_budget as ab
from shc import coach_questions as cq
from shc import measurements as m
from shc.ingest import hevy
from shc.training import execution_features as ef
from tests.test_execution_learning import A, B, D, _plan, _revision, _session
from tests.test_measurements import LEG, _accepted, _at
from tests.test_measurements import _plan as _lift_plan


def test_measurement_prompt_obeys_the_daily_budget(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _lift_plan(conn, day)
    now = _at(day, 16)
    assert m.todays_prompt(conn, now) is not None
    ab.record_ask(conn, now, "coach_question", "other:thing")
    assert m.todays_prompt(conn, now) is None
    assert rid


def test_answering_logs_one_closed_ask_and_a_replay_adds_none(conn) -> None:
    rid = _accepted(conn)
    day = date(2026, 12, 15)
    _lift_plan(conn, day)
    m.respond(conn, rid, day, 6, _at(day))
    m.respond(conn, rid, day, 2, _at(day, 16))
    rows = conn.execute("SELECT kind, outcome FROM ask_log").fetchall()
    assert rows == [("measurement", "answered")]
    assert LEG in conn.execute("SELECT subject_key FROM ask_log").fetchone()[0]


def test_p4_trigger_queues_once_and_honors_opt_out(conn) -> None:
    today = D
    for i, did in enumerate([True, False, False]):
        d = D - timedelta(days=7 * i)
        _revision(conn, d, _plan((A, 3), (B, 3)))
        _session(conn, d, [(B, 3)] + ([(A, 3)] if did else []))
    ef.process(conn, D - timedelta(days=14), today + timedelta(days=1))
    cands = ef.p4_candidates(conn, today)
    assert len(cands) == 1
    first = cq.queue_p4_questions(conn, today)
    again = cq.queue_p4_questions(conn, today)
    assert first["created"] == 1 and again == {"created": 0, "existing": 1, "opted_out": 0}
    conn.execute("INSERT INTO ask_optout (subject_key) VALUES (?)", [f"p4:{cands[0]['movement']}"])
    assert cq.queue_p4_questions(conn, today)["opted_out"] == 1


def test_hevy_hook_never_breaks_the_sync_and_surfaces_failure(conn, monkeypatch) -> None:
    @asynccontextmanager
    async def ctx():
        yield conn

    monkeypatch.setattr(hevy, "write_ctx", ctx)
    calls: list[tuple[date, date]] = []
    monkeypatch.setattr(ef, "process", lambda c, s, e: calls.append((s, e)) or {})
    asyncio.run(hevy._process_execution_features())
    assert len(calls) == 1 and calls[0][1] > calls[0][0]

    def boom(*_a: object) -> dict[str, int]:
        raise RuntimeError("synthetic failure")

    monkeypatch.setattr(ef, "process", boom)
    asyncio.run(hevy._process_execution_features())
    err = conn.execute(
        "SELECT last_error FROM oauth_state WHERE source = 'execution_features'"
    ).fetchone()
    assert err and "synthetic failure" in err[0]
