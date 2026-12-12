"""STRIDE milestone 5 router: sample-only plan, routines and drafts over HTTP."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc.api.routers import stride_local, stride_plan

app = FastAPI()
app.include_router(stride_plan.router, prefix="/api")
app.dependency_overrides[stride_local.require_session] = lambda: None
client = TestClient(app)


def test_plan_apply_undo_round_trip_changes_no_outlook() -> None:
    stride_plan.reset_demo()
    body = client.get("/api/stride/plan").json()
    assert body["mode"] == "sample" and body["plan"]["external_writes"] is False
    mid = body["plan"]["moves"][0]["id"]
    r = client.post("/api/stride/plan/apply", json={"selected": [mid], "batch_id": "batch-demo-1"})
    assert r.status_code == 200 and r.json()["outlook_changed"] is False
    u = client.post("/api/stride/plan/undo", json={"batch_id": "batch-demo-1"})
    assert u.json()["conflicts"] == []
    assert (
        client.post("/api/stride/plan/undo", json={"batch_id": "batch-demo-1"}).status_code == 404
    )
    bad = client.post(
        "/api/stride/plan/apply", json={"selected": ["nope"], "batch_id": "batch-demo-2"}
    )
    assert bad.status_code == 422


def test_routines_and_drafts_endpoints() -> None:
    assert len(client.get("/api/stride/routines").json()["routines"]) == 9
    p = client.get("/api/stride/routines/prep", params={"query": "alex"}).json()["preview"]
    assert p["status"] == "needs_selection" and len(p["candidates"]) == 2
    assert client.get("/api/stride/routines/nope").status_code == 422
    d = client.get("/api/stride/audience-drafts/standup").json()["draft"]
    assert d["local_only"] is True and d["closes_item"] is False
    assert client.get("/api/stride/audience-drafts/everyone").status_code == 422
