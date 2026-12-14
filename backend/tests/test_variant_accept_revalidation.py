"""Accepting a short variant re-validates against fresh state; stale acceptances write nothing."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc import training_availability as ta
from shc.ai import workout_planner as wp
from shc.api.deps import require_admin_key
from shc.api.routers import decisions as router
from shc.training import decision as dc
from shc.training import decision_build as db
from shc.training.execution import record_revision
from shc.training.session_order import Movement

DAY = date(2026, 12, 15)
NOW = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)
GATES = {"max_intensity": "moderate", "forbid_muscle_groups": []}
PLAN = {
    "session_day": "Upper-A",
    "recommendation": {"intensity": "moderate"},
    "blocks": [
        {
            "exercises": [
                {"name": "Alpha Press", "sets": 4},
                {"name": "Beta Row", "sets": 4},
                {"name": "Gamma Raise", "sets": 3},
                {"name": "Delta Plank", "sets": 2},
            ]
        }
    ],
}


class _Keep:
    def __init__(self, conn: Any) -> None:
        self._c = conn

    def __getattr__(self, name: str) -> Any:
        return getattr(self._c, name)

    def close(self) -> None:
        return None


class Env:
    def __init__(self, conn: Any, client: TestClient) -> None:
        self.conn = conn
        self.client = client
        self.saves: list[dict[str, Any]] = []
        self.state: dict[str, Any] = {"gates": dict(GATES)}
        self.revision = 1
        self.token = ""

    def accept(self, **kw: Any) -> Any:
        body = {
            "plan_date": str(DAY),
            "revision": self.revision,
            "token": self.token,
            "accept": True,
        } | kw
        return self.client.post("/api/training/variant/accept", json=body)

    def revisions(self) -> int:
        return self.conn.execute("SELECT count(*) FROM plan_revisions").fetchone()[0]


@pytest.fixture
def env(conn: Any, monkeypatch: pytest.MonkeyPatch) -> Env:
    monkeypatch.setattr(router, "get_read_conn", lambda: _Keep(conn))
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    app.dependency_overrides[require_admin_key] = lambda: None
    e = Env(conn, TestClient(app))
    monkeypatch.setattr(router, "compute_daily_state", lambda c, **kw: e.state)
    monkeypatch.setattr(wp, "validate_plan", lambda *a, **kw: True)
    monkeypatch.setattr(wp, "e1rm_by_exercise", lambda *a, **kw: {})

    async def fake_save(plan: dict, **kw: Any) -> dict[str, Any]:
        e.saves.append({"plan": plan, **kw})
        return {"revision": 2, "plan_hash": "x", "created": True}

    monkeypatch.setattr(wp, "save_plan", fake_save)

    fresh = db.for_plan(conn, DAY, PLAN, e.state)
    moves = [
        Movement("Alpha Press", "chest", "benchmark", 4, frozenset({"chest"}), True),
        Movement("Beta Row", "lats", "compound", 4, frozenset({"lats"})),
        Movement("Gamma Raise", "side_delts", "isolation", 3, frozenset({"side_delts"})),
        Movement("Delta Plank", "abs", "core", 2, frozenset({"abs"})),
    ]
    rec = dc.build_record(
        plan_date=DAY, phase="cut", session_day="Upper-A", minutes=75,
        minutes_source="confirmed_availability", gates=e.state["gates"], as_of=str(DAY),
        movements=moves, benchmark="Alpha Press", revision=1,
        state_fp=fresh["state_fingerprint"], schedule_fp=fresh["schedule_fingerprint"],
    )  # fmt: skip
    assert rec["short_variant"]
    record_revision(conn, DAY, PLAN, source="claude", decision=rec)
    digest = conn.execute("SELECT plan_hash FROM plan_revisions").fetchone()[0]
    e.token = dc.variant_token(digest, rec["short_variant"])
    return e


def _rejected(r: Any, env: Env, word: str) -> None:
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert word in d["reason"]
    assert d["preview"] == f"/training/variant?date={DAY}"
    assert env.saves == [] and env.revisions() == 1


def test_unchanged_valid_proposal_saves_exactly_one_local_revision(env: Env) -> None:
    r = env.accept()
    assert r.status_code == 200, r.text
    assert r.json()["delivery"] == "saved_locally" and r.json()["hevy"] is None
    assert len(env.saves) == 1 and env.saves[0]["source"] == "variant"


def test_gate_changed_after_preview_is_rejected(env: Env) -> None:
    env.state = {"gates": {**GATES, "max_intensity": "low"}}
    _rejected(env.accept(), env, "gate")


def test_slot_canceled_after_preview_is_rejected(env: Env) -> None:
    ta.update(env.conn, [{"date": str(DAY), "gym_minutes": 0, "expected_version": 0}], NOW)
    _rejected(env.accept(), env, "canceled")


def test_availability_changed_after_preview_is_rejected(env: Env) -> None:
    ta.update(env.conn, [{"date": str(DAY), "gym_minutes": 30, "expected_version": 0}], NOW)
    _rejected(env.accept(), env, "availability")


def test_restriction_forbids_a_kept_exercise(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    def deny(*a: Any, **kw: Any) -> bool:
        raise wp.GateViolation("Alpha Press: forbidden muscle group")

    monkeypatch.setattr(wp, "validate_plan", deny)
    _rejected(env.accept(), env, "restriction")


def test_stale_revision_in_request_is_rejected(env: Env) -> None:
    _rejected(env.accept(revision=env.revision + 1), env, "revision")


def test_revision_moves_during_validation_is_rejected(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    def bump(*a: Any, **kw: Any) -> bool:
        record_revision(env.conn, DAY, {**PLAN, "x": 1}, source="claude")
        return True

    monkeypatch.setattr(wp, "validate_plan", bump)
    r = env.accept()
    assert r.status_code == 409 and "revision" in r.json()["detail"]["reason"]
    assert env.saves == [] and env.revisions() == 2


def test_zero_minutes_has_no_time_window_reason() -> None:
    facts = [{"key": "minutes_available", "id": "f1", "value": 0}]
    assert "time_window" not in [r["code"] for r in dc._reasons(facts, 0)]
    assert "time_window" in [r["code"] for r in dc._reasons(facts, 30)]
