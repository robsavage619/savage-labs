"""STRIDE demo router: sample-only, frozen clock, overrides applied, bad input refused."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc.api.routers import stride

app = FastAPI()
app.include_router(stride.router, prefix="/api")
client = TestClient(app)


def test_stride_api_today_is_labeled_sample_at_the_frozen_clock() -> None:
    body = client.get("/api/stride/today").json()
    assert body["mode"] == "sample" and "not live" in body["label"] and body["clock"] == "frozen"
    state = body["state"]
    assert state["as_of"].startswith("2026-12-15T17:12") and state["local_date"] == "2026-12-15"
    assert state["primary"]["id"] == "A" and [s["id"] for s in state["secondary"]] == ["B", "C"]
    assert state["agenda"]["headline"] == "18 min until standup"
    assert state["team"]["strip"][0] == "9 / 16 tickets done"


def test_stride_api_overrides_change_every_section_from_one_local_change() -> None:
    state = client.get("/api/stride/today", params={"closed": "A"}).json()["state"]
    assert state["primary"]["id"] == "B"
    done = client.get("/api/stride/today", params={"completed": "P1"}).json()["state"]
    assert [p["action_id"] for p in done["promises"]["completed"]] == ["P1"]
    deferred = client.get(
        "/api/stride/today", params={"deferred": "A@2026-12-15T17:45:00Z"}
    ).json()["state"]
    assert deferred["deferred"][0]["wake_label"] == "9:45 AM" and deferred["primary"]["id"] == "B"


def test_stride_api_delivery_links_tickets_to_prs() -> None:
    d = client.get("/api/stride/delivery").json()["delivery"]
    by_key = {i["key"]: i for i in d["issues"]}
    assert len(by_key) == 16 and by_key["PAY-74"]["pr_refs"] == ["checkout-web#218"]
    assert d["unlinked_pr_refs"] == [] and d["projects"] == ["PAY"]
    pr = next(p for p in d["prs"] if p["number"] == 218)
    assert pr["label"] == "Needs a reviewer" and pr["wait_hours"] == 26 and pr["on_today"]


@pytest.mark.parametrize(
    "params",
    [
        {"deferred": "A@not-a-time"},
        {"deferred": "A@2026-12-15T10:00:00"},
        {"closed": ",".join("x" * 60)},
    ],
)
def test_stride_api_bad_input_is_422(params: dict[str, str]) -> None:
    assert client.get("/api/stride/today", params=params).status_code == 422
