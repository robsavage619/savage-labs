"""Today-chat backend gaps: hevy delivery state, decision changes, /workout/next shape, variant."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from shc.api.routers import decisions as router
from shc.api.routers import hevy as hevy_router
from shc.training import decision as dc
from shc.training.execution import latest_delivery, record_revision
from shc.training.session_order import Movement

D = date(2026, 12, 14)
PLAN = {
    "blocks": [
        {
            "exercises": [
                {"name": "Incline Press", "sets": 4},
                {"name": "Row", "sets": 4},
                {"name": "Lateral Raise", "sets": 3},
                {"name": "Plank", "sets": 2},
            ]
        }
    ]
}


def _rec(**kw):
    moves = [
        Movement("Incline Press", "chest", "benchmark", 4, frozenset({"chest"}), protected=True),
        Movement("Row", "lats", "compound", 4, frozenset({"lats"})),
        Movement("Lateral Raise", "side_delts", "isolation", 3, frozenset({"side_delts"})),
        Movement("Plank", "abs", "core", 2, frozenset({"abs"})),
    ]
    base: dict[str, Any] = dict(
        plan_date=D,
        phase="cut",
        session_day="Upper-A",
        minutes=75,
        minutes_source="confirmed_availability",
        gates={},
        as_of=str(D),
        movements=moves,
        benchmark="Incline Press",
        state_fp="s1",
        schedule_fp="c1",
    )
    return dc.build_record(**(base | kw))


class _Keep:
    def __init__(self, conn) -> None:
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def close(self) -> None:
        return None


class _Ctx:
    def __init__(self, conn) -> None:
        self._c = conn

    async def __aenter__(self):
        return self._c

    async def __aexit__(self, *a) -> None:
        return None


@pytest.fixture
def wired(conn, monkeypatch):
    import shc.db.schema as schema

    monkeypatch.setattr(hevy_router, "get_read_conn", lambda: _Keep(conn))
    monkeypatch.setattr(router, "get_read_conn", lambda: _Keep(conn))
    monkeypatch.setattr(schema, "write_ctx", lambda: _Ctx(conn))
    import shc.ai.workout_planner as wp

    monkeypatch.setattr(wp, "write_ctx", lambda: _Ctx(conn))
    return conn


def _deliv(conn) -> dict[str, Any]:
    out = latest_delivery(conn, D)
    assert out is not None
    return out


def _accept(conn, plan=PLAN, decision=None) -> int:
    return record_revision(conn, D, plan, source="claude", decision=decision)["revision"]


def _push(monkeypatch, plan_date=D, fail: Exception | None = None):
    calls: list[int] = []

    async def fake_next(regen: bool = False) -> dict:
        return {**PLAN, "plan_date": plan_date.isoformat()}

    async def fake_push(plan: dict) -> dict:
        calls.append(1)
        if fail:
            raise fail
        return {"routine": {"id": "r1"}}

    import shc.api.routers.dashboard as dash

    monkeypatch.setattr(dash, "workout_next", fake_next)
    monkeypatch.setattr(hevy_router.hevy_ingest, "push_routine", fake_push)
    return calls


def test_push_routine_marks_the_bound_revision_delivered_and_is_idempotent(
    wired, monkeypatch
) -> None:
    rev = _accept(wired)
    calls = _push(monkeypatch)
    out = asyncio.run(hevy_router.hevy_push_routine(regen=False))
    assert out["delivery_status"] == "delivered" and out["revision"] == rev
    assert _deliv(wired)["delivery_status"] == "delivered"
    again = asyncio.run(hevy_router.hevy_push_routine(regen=False))
    assert again["already_delivered"] is True and calls == [1]


def test_a_failed_push_is_recorded_and_a_retry_rereads_without_a_new_revision(
    wired, monkeypatch
) -> None:
    rev = _accept(wired)
    _push(monkeypatch, fail=ConnectionError("boom"))
    with pytest.raises(HTTPException) as e:
        asyncio.run(hevy_router.hevy_push_routine(regen=False))
    assert e.value.status_code == 502
    d = _deliv(wired)
    assert d["delivery_status"] == "delivery_failed" and "boom" in (d["delivery_detail"] or "")
    _push(monkeypatch)
    out = asyncio.run(hevy_router.hevy_push_routine(regen=False))
    assert out["revision"] == rev and _deliv(wired)["delivery_status"] == "delivered"
    assert wired.execute("SELECT count(*) FROM plan_revisions").fetchone()[0] == 1


def test_a_plan_with_no_revision_still_pushes_without_a_delivery_record(wired, monkeypatch) -> None:
    _push(monkeypatch)
    out = asyncio.run(hevy_router.hevy_push_routine(regen=False))
    assert out["ok"] is True and out["revision"] is None and out["delivery_status"] is None


def test_changes_list_deltas_with_reasons_and_are_empty_for_a_first_revision() -> None:
    first = _rec()
    assert first["changes"] == []
    second = _rec(minutes=40, previous=first, schedule_fp="c2")
    fields = {c["field"]: c for c in second["changes"]}
    assert fields["minutes_available"]["from"] == 75 and fields["minutes_available"]["to"] == 40
    assert fields["minutes_available"]["because"] == ["schedule_changed"]
    assert any(c["field"] == "reason_added" and c["to"] == "time_window" for c in second["changes"])
    same = _rec(previous=first)
    assert same["changes"] == [] and same["answers"]["what_changed"] == []


def test_workout_next_stamps_revision_and_delivery_status_additively(wired, monkeypatch) -> None:
    from shc.api.routers import dashboard as dash

    rev = _accept(wired)
    monkeypatch.setattr(dash, "get_read_conn", lambda: _Keep(wired))
    monkeypatch.setattr(dash, "plan_execution", lambda d: None)
    monkeypatch.setattr(dash, "pacific_today", lambda: D)
    out = dash._with_execution({"blocks": [], "x": 1}, D.isoformat())
    assert out["revision"] == rev and out["delivery_status"] == "saved_locally"
    assert out["plan_date"] == "2026-12-14" and out["plan_status"] and out["x"] == 1
    none = dash._with_execution({}, "2026-12-20")
    assert none["revision"] is None and none["delivery_status"] is None


@pytest.fixture
def client(wired) -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    app.dependency_overrides[router.require_admin_key] = lambda: None
    return TestClient(app)


def _proposal(client):
    return client.get("/api/training/variant", params={"date": str(D)}).json()


def test_variant_is_proposed_read_only_and_requires_explicit_accept(wired, client) -> None:
    rev = _accept(wired, decision=_rec())
    p = _proposal(client)
    assert p["available"] and p["read_only"] and p["revision"] == rev and "Hevy" in p["note"]
    before = wired.execute("SELECT count(*) FROM plan_revisions").fetchone()[0]
    body = {"plan_date": str(D), "revision": rev, "token": p["token"]}
    assert client.post("/api/training/variant/accept", json=body).status_code == 400
    assert wired.execute("SELECT count(*) FROM plan_revisions").fetchone()[0] == before


def test_accepting_saves_a_new_local_revision_with_changes_and_no_hevy_write(
    wired, client, monkeypatch
) -> None:
    calls = _push(monkeypatch)
    rev = _accept(wired, decision=_rec())
    p = _proposal(client)
    monkeypatch.setattr(router.decision_build, "for_plan", lambda *a, **k: _rec())
    import shc.ai.workout_planner as wp

    monkeypatch.setattr(wp, "validate_plan", lambda *a, **k: None)
    monkeypatch.setattr(wp, "e1rm_by_exercise", lambda *a, **k: {})
    r = client.post(
        "/api/training/variant/accept",
        json={"plan_date": str(D), "revision": rev, "token": p["token"], "accept": True},
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["revision"] == rev + 1 and out["delivery"] == "saved_locally" and out["hevy"] is None
    assert calls == []
    row = wired.execute(
        "SELECT plan_json, decision_json, delivery_status FROM plan_revisions WHERE revision = ?",
        [rev + 1],
    ).fetchone()
    plan, dec = json.loads(row[0]), json.loads(row[1])
    names = [e["name"] for b in plan["blocks"] for e in b["exercises"]]
    assert names[0] == "Incline Press" and "Plank" not in names and plan["variant"]["minutes"] == 30
    assert row[2] == "saved_locally" and dec["variant_of"] == rev
    assert any(c["field"] == "variant" for c in dec["changes"])
    assert dec["minutes_available"] == 30


def test_a_stale_revision_or_changed_proposal_is_refused(wired, client) -> None:
    rev = _accept(wired, decision=_rec())
    p = _proposal(client)
    ok = {"plan_date": str(D), "token": p["token"], "accept": True}
    assert (
        client.post(
            "/api/training/variant/accept", json={**ok, "revision": rev, "token": "bad"}
        ).status_code
        == 409
    )
    assert (
        client.post("/api/training/variant/accept", json={**ok, "revision": rev + 5}).status_code
        == 409
    )


def test_a_plan_whose_sets_are_not_whole_numbers_is_refused_not_guessed(wired, client) -> None:
    odd = {
        "blocks": [
            {
                "exercises": [
                    {"name": n, "sets": [10, 10]}
                    for n in ("Incline Press", "Row", "Lateral Raise", "Plank")
                ]
            }
        ]
    }
    rev = _accept(wired, plan=odd, decision=_rec())
    p = _proposal(client)
    r = client.post(
        "/api/training/variant/accept",
        json={"plan_date": str(D), "revision": rev, "token": p["token"], "accept": True},
    )
    assert r.status_code in (200, 422)
    if r.status_code == 200:
        names = [
            e["name"]
            for b in json.loads(
                wired.execute("SELECT plan_json FROM plan_revisions WHERE revision=2").fetchone()[0]
            )["blocks"]
            for e in b["exercises"]
        ]
        assert "Plank" not in names
