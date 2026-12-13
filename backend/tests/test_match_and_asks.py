"""plan.execution match fields and GET /training/ask (synthetic)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc import ask_budget as ab
from shc.api.routers import asks, dashboard
from shc.training import execution as ex
from shc.training.execution import record_revision, set_delivery

NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
D = date(2026, 12, 8)
A, B, C = "Press Alpha", "Press Beta", "Squat Gamma"


def _plan(conn, names: list[str]) -> None:
    plan = {"blocks": [{"exercises": [{"name": n, "sets": 3} for n in names]}]}
    rev = record_revision(conn, D, plan, source="test")["revision"]
    conn.execute(
        "UPDATE plan_revisions SET accepted_at = ? WHERE plan_date = ? AND revision = ?",
        [datetime(2026, 12, 8, 1, tzinfo=UTC), D, rev],
    )
    set_delivery(conn, D, rev, "delivered")


def _train(conn, names: list[str]) -> None:
    start = datetime(2026, 12, 8, 17, tzinfo=UTC)
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, ended_at, kind, content_hash) "
        "VALUES ('w1', 'hevy', ?, ?, 'strength', 'w1')",
        [start, start + timedelta(minutes=50)],
    )
    for i, n in enumerate(names):
        conn.execute(
            "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, rpe, "
            "is_warmup, exercise_index, content_hash) VALUES (?, 'w1', ?, 0, 10, 50, 8, FALSE, ?, ?)",
            [f"s{i}", n, i, f"s{i}"],
        )


def test_matched(conn) -> None:
    _plan(conn, [A, C])
    _train(conn, [A, C])
    out = ex.match_fields(conn, D)
    assert out["match_status"] == "matched" and out["match_reason"] == "ok"
    assert out["match_opener_status"] == "matched"


def test_substituted_opener(conn) -> None:
    for n in (A, B):
        conn.execute(
            "INSERT INTO exercise_muscle (exercise_name, muscle, role) VALUES (?, 'chest', 'primary')",
            [n],
        )
    _plan(conn, [A, C])
    _train(conn, [B, C])
    out = ex.match_fields(conn, D)
    assert out["match_status"] == "matched" and out["match_opener_status"] == "substituted"


def test_none_when_no_session(conn) -> None:
    _plan(conn, [A, C])
    out = ex.match_fields(conn, D)
    assert out["match_status"] == "no_session" and out["match_status"] in ex.MATCH_STATUSES
    assert out["match_reason"]


def test_unknown_when_link_fails(conn, monkeypatch) -> None:
    def boom(*a, **k):
        raise ValueError("bad")

    monkeypatch.setattr(ex, "match_plan", boom)
    out = ex.match_fields(conn, D)
    assert out["match_status"] == "unknown" and "ValueError" in out["match_reason"]


def test_execution_stamp_is_additive(conn, monkeypatch) -> None:
    class Keep:
        def __getattr__(self, n):
            return getattr(conn, n)

        def close(self) -> None:
            return None

    _plan(conn, [A, C])
    monkeypatch.setattr(dashboard, "get_read_conn", lambda: Keep())
    monkeypatch.setattr(dashboard, "plan_execution", lambda d: {"executed": False, "x": 1})
    monkeypatch.setattr(dashboard, "pacific_today", lambda: D)
    out = dashboard._with_execution({}, D.isoformat())
    assert out["execution"]["x"] == 1 and out["execution"]["executed"] is False
    assert out["execution"]["match_status"] == "no_session"
    monkeypatch.setattr(dashboard, "plan_execution", lambda d: None)
    assert "execution" not in dashboard._with_execution({}, D.isoformat())


@pytest.fixture
def client(conn, monkeypatch) -> TestClient:
    class Keep:
        def __getattr__(self, n):
            return getattr(conn, n)

        def close(self) -> None:
            return None

    monkeypatch.setattr(asks, "get_read_conn", lambda: Keep())
    app = FastAPI()
    app.include_router(asks.router, prefix="/api")
    return TestClient(app)


def test_ask_route_empty(client) -> None:
    body = client.get("/api/training/ask").json()
    assert body["ask"] is None and body["opted_out"] == []
    assert "rpe_missing" in body["subject_keys"] and "measurement:" in body["subject_prefixes"]


def test_ask_route_serves_stable_id_and_optouts(conn, client) -> None:
    now = datetime.now(UTC)
    aid = ab.record_ask(conn, now, "coach", "rpe_missing")
    first = client.get("/api/training/ask").json()
    assert first["ask"]["ask_id"] == aid and first["ask"]["subject_key"] == "rpe_missing"
    assert client.get("/api/training/ask").json()["ask"]["ask_id"] == aid
    ab.record_outcome(conn, aid, "dismissed", now, do_not_ask_again=True)
    done = client.get("/api/training/ask").json()
    assert done["ask"] is None and done["opted_out"] == ["rpe_missing"]
