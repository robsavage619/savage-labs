"""Seeded replay: the real context, plan, validation, save and decision routes on isolated rows.

Each test seeds an in-memory DuckDB with synthetic training history, then drives the production
HTTP routes (no stubs on the planner, validator, saver or decision builder). A recorded plan
stands in for the chat model, which is the only "model" in this system. A socket guard fails
any outbound connection, so a replay can never reach Hevy or any other live service.
"""

from __future__ import annotations

import asyncio
import copy
import re
import socket
from datetime import timedelta
from typing import Any

import duckdb
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc import training_availability as ta
from shc.api.deps import require_admin_key
from shc.api.routers import dashboard, decisions
from shc.db import schema
from shc.training import rules as registry
from shc.training.objective import pacific_today

LIFTS = (
    (1, "Leg Press (Machine)"),
    (3, "Hammerstrength Shoulder Press"),
    (5, "Seated Leg Curl (Machine)"),
)
RECORDED_PLAN: dict[str, Any] = {
    "readiness_tier": "green",
    "readiness_summary": "Seeded history, recorded plan.",
    "recommendation": {
        "intensity": "moderate",
        "focus": "Seeded session",
        "summary": "A short, steady session.",
        "rationale": "Recorded stand-in for the chat model's output.",
        "estimated_duration_min": 45,
        "target_rpe": 7,
    },
    "warmup": [{"name": "Leg Press (Machine)", "sets": 1, "reps": 10}],
    "blocks": [
        {
            "label": "Main",
            "exercises": [
                {
                    "name": "Leg Press (Machine)",
                    "sets": 3,
                    "reps": "8",
                    "weight_lbs": None,
                    "rpe_target": 7,
                    "rest_seconds": 120,
                    "notes": "Work up to the target effort.",
                }
            ],
        }
    ],
    "cooldown": "Easy walk.",
    "clinical_notes": ["Use RPE, not heart rate."],
    "vault_insights": ["schoenfeld-2021-ch8-program-design.md: deep range at long length."],
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*_a: Any, **_kw: Any) -> None:
        raise AssertionError("seeded replay attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


class Replay:
    def __init__(self, conn: duckdb.DuckDBPyConnection, client: TestClient) -> None:
        self.conn = conn
        self.client = client

    def context(self) -> dict[str, Any]:
        r = self.client.get("/api/workout/context")
        assert r.status_code == 200, r.text
        return r.json()

    def post(self, plan: dict[str, Any], plan_date: str) -> Any:
        body = {
            "plan": plan,
            "source": "claude_code",
            "push_to_hevy": False,
            "plan_date": plan_date,
        }
        return self.client.post("/api/workout/plan", json=body)

    def revisions(self) -> int:
        row = self.conn.execute("SELECT count(*) FROM plan_revisions").fetchone()
        assert row is not None
        return int(row[0])


def _plan_for(ctx: str) -> dict[str, Any]:
    day = re.search(r"Day: \*\*([\w -]+)\*\*", ctx)
    assert day, "context names no session day"
    return copy.deepcopy(RECORDED_PLAN) | {"session_day": day.group(1)}


@pytest.fixture
def replay(conn: duckdb.DuckDBPyConnection, seed: Any, monkeypatch: pytest.MonkeyPatch) -> Replay:
    monkeypatch.setattr(schema, "_write_conn", conn)
    monkeypatch.setattr(schema, "_write_lock", asyncio.Lock())
    today = pacific_today()
    for week in range(6, 0, -1):
        for offset, lift in LIFTS:
            seed.workout(today - timedelta(days=week * 7 - offset), lift, [(100.0, 8)] * 3)
    app = FastAPI()
    app.include_router(dashboard.router, prefix="/api")
    app.include_router(decisions.router, prefix="/api")
    app.dependency_overrides[require_admin_key] = lambda: None
    return Replay(conn, TestClient(app))


def test_recorded_plan_runs_context_to_stored_decision(replay: Replay) -> None:
    out = replay.context()
    plan_date = out["plan_date"]
    posted = replay.post(_plan_for(out["context"]), plan_date)
    assert posted.status_code == 200, posted.text
    assert posted.json()["delivery"] == "saved_locally" and replay.revisions() == 1

    read = replay.client.get(f"/api/training/decisions/{plan_date}")
    assert read.status_code == 200
    stored = read.json()
    assert stored["decision"] == posted.json()["decision"]
    assert stored["first_screen"]
    keys = {f["key"] for f in stored["decision"]["facts"]}
    assert {"volume_rule", "selection_rule"} <= keys
    assert not (set(stored["decision"].get("unknowns") or []) & {"engine_rules"})


def test_every_cited_rule_matches_the_registry(replay: Replay) -> None:
    out = replay.context()
    record = replay.post(_plan_for(out["context"]), out["plan_date"]).json()["decision"]
    assert record["rules"]
    current = {r["code"]: r for r in _registry_view(record)}
    for cited in record["rules"]:
        assert cited == current[cited["code"]]


def _registry_view(record: dict[str, Any]) -> list[dict[str, Any]]:
    """The registry's own entry for every code the record cites, built from today's rules."""
    codes = [r["code"] for r in record["rules"]]
    rule_map = (
        registry.RULES | registry.CAP_RULES | registry.VOLUME_RULES | registry.SELECTION_RULES
    )
    return [
        {
            "code": c,
            "version": rule_map[c].version,
            "content_hash": registry.content_hash(rule_map[c]),
            "evidence": registry.evidence_status(rule_map[c]),
            "source_ids": [s.id for s in registry._live(rule_map[c])],
        }
        for c in codes
    ]


@pytest.mark.parametrize(
    ("gym_minutes", "source", "minutes"),
    [
        (None, "default_budget", 75),
        (30, "confirmed_availability", 30),
        (75, "confirmed_availability", 75),
    ],
)
def test_availability_replay(
    replay: Replay, gym_minutes: int | None, source: str, minutes: int
) -> None:
    out = replay.context()
    if gym_minutes is not None:
        day = out["plan_date"]
        ta.update(replay.conn, [{"date": day, "gym_minutes": gym_minutes, "expected_version": 0}])
    record = replay.post(_plan_for(out["context"]), out["plan_date"]).json()["decision"]
    fact = next(f for f in record["facts"] if f["key"] == "minutes_available")
    assert (fact["source"], fact["value"]) == (source, minutes)


def test_validator_rejection_writes_nothing(replay: Replay) -> None:
    out = replay.context()
    bad = _plan_for(out["context"])
    del bad["blocks"][0]["exercises"][0]["rest_seconds"]
    r = replay.post(bad, out["plan_date"])
    assert r.status_code in (400, 409, 422), r.text
    assert replay.revisions() == 0
    assert replay.client.get(f"/api/training/decisions/{out['plan_date']}").status_code == 404


def test_no_plan_gives_a_deterministic_preview_and_writes_nothing(replay: Replay) -> None:
    first = replay.client.get("/api/training/preview")
    again = replay.client.get("/api/training/preview")
    assert first.status_code == 200 and first.json() == again.json()
    assert replay.revisions() == 0


def test_same_seed_and_plan_replay_to_the_same_record(
    replay: Replay, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = replay.context()
    one = replay.post(_plan_for(out["context"]), out["plan_date"]).json()["decision"]
    replay.conn.execute("DELETE FROM plan_revisions")
    replay.conn.execute("DELETE FROM workout_plans")
    two = replay.post(_plan_for(out["context"]), out["plan_date"]).json()["decision"]
    assert one == two
