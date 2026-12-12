"""STRIDE milestone 3: local work, acceptance tests 07-11, 14, 19, 22-24 (sample data only).

Every test runs with outbound sockets blocked: local work must not need a network.
"""

from __future__ import annotations

import socket
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from shc.api.routers import stride_local
from shc.stride.fixture import demo_now, demo_records, t
from shc.stride.local import LocalError, LocalService
from shc.stride.localstore import LocalStore, StoreError
from shc.stride.models import DeadlineCandidate, Evidence, Records
from shc.stride.store import SyncBatch, apply_sync

TEXT = "Send Priya the retry notes"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> None:
        raise AssertionError("STRIDE local work tried to open a network connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)


class World:
    """A service on a temp store whose records and clock the test can change."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.records: Records = demo_records()
        self.now: datetime = demo_now()
        self.store = LocalStore(path)
        self.svc = self.open()

    def open(self) -> LocalService:
        return LocalService(self.store, lambda: self.records, lambda: self.now)

    def reload(self) -> LocalService:
        """A fresh process: new store handle and service on the same file."""
        self.store = LocalStore(self.path)
        self.svc = self.open()
        return self.svc

    def state(self) -> dict[str, Any]:
        return self.svc.snapshot()["state"]

    def local(self) -> dict[str, Any]:
        return self.svc.snapshot()["local"]


@pytest.fixture
def w(tmp_path: Path) -> World:
    return World(tmp_path / "stride" / "stride.sqlite")


def ids(rows: list[dict[str, Any]], key: str = "id") -> list[str]:
    return [r[key] for r in rows]


def _unblock(w: World, minute: int = 40) -> None:
    keep = [i for k, i in w.records.issues.items() if k not in ("PAY-81", "PAY-84")]
    moved = [
        w.records.issues[k].model_copy(update={"status": "in_progress", "revision": 2})
        for k in ("PAY-81", "PAY-84")
    ]
    w.records = apply_sync(
        w.records,
        SyncBatch(
            source="jira",
            observed_at=t(9, minute),
            scope_fingerprint="fp-jira-24",
            issues=keep + moved,
            sprint=w.records.sprint,
        ),
    )


def test_stride_07_keyboard_capture_survives_reload_and_completes_reversibly(w: World) -> None:
    out = w.svc.capture(f"  {TEXT}\nand the jitter results  ", "key-0000001")
    cid = out["record_id"]
    assert out["notice"] == "Captured locally · no deadline guessed"

    w.reload()
    rows = w.state()["promises"]["confirmed"]
    mine = [r for r in rows if r["action_id"] == cid]
    assert len(mine) == 1 and mine[0]["title"] == f"{TEXT}\nand the jitter results"
    assert mine[0]["deadline"]["kind"] == "none" and mine[0]["recipient"] is None

    rev = w.local()["revisions"]["promises"].get(cid, 0)
    done = w.svc.patch_promise(cid, rev, "complete")
    assert cid in ids(done["state"]["promises"]["completed"], "action_id")
    undone = w.svc.undo(done["local"]["undo"]["id"])
    assert cid in ids(undone["state"]["promises"]["confirmed"], "action_id")
    assert ids(undone["state"]["promises"]["completed"], "action_id") == []


def test_stride_07_empty_capture_is_rejected_and_keeps_the_text(w: World) -> None:
    with pytest.raises(LocalError) as exc:
        w.svc.capture("   \n ", "key-0000002")
    assert exc.value.status == 422 and exc.value.code == "empty"
    assert w.local()["captures"] == []


def test_stride_08_confirm_twice_is_one_promise_and_undo_restores_the_suggestion(w: World) -> None:
    before = w.state()["promises"]
    assert ids(before["suggestions"], "action_id") == ["S1"]
    first = w.svc.patch_promise("S1", 0, "confirm")
    again = w.svc.patch_promise("S1", 0, "confirm")
    assert again["replayed"] is True and again["local"]["revision"] == first["local"]["revision"]
    confirmed = first["state"]["promises"]["confirmed"]
    assert ids(confirmed, "action_id").count("S1") == 1
    row = next(r for r in confirmed if r["action_id"] == "S1")
    assert row["deadline"]["kind"] == "date" and row["deadline"]["instant"] is None
    assert first["state"]["promises"]["suggestions"] == []

    back = w.svc.undo(None)
    assert ids(back["state"]["promises"]["suggestions"], "action_id") == ["S1"]
    assert "S1" not in ids(back["state"]["promises"]["confirmed"], "action_id")


def test_stride_09_defer_undo_done_updates_the_queue_and_writes_nothing_external(w: World) -> None:
    facts = w.records
    strip = w.state()["team"]["strip"]
    wake = t(9, 45).isoformat()

    deferred = w.svc.patch_action("A", 0, "defer", {"wake_time": wake})
    assert deferred["state"]["primary"]["id"] == "B"
    assert deferred["state"]["deferred"][0]["wake_label"] == "9:45 AM"

    back = w.svc.undo(None)
    assert back["state"]["primary"]["id"] == "A" and back["state"]["deferred"] == []

    done = w.svc.patch_action("A", w.local()["revisions"]["actions"].get("A", 0), "done", {})
    assert done["state"]["primary"]["id"] == "B"
    assert done["notice"] == "Closed locally · Sources unchanged"
    assert done["state"]["team"]["strip"] == strip
    assert w.records is facts and w.records == demo_records()


def test_stride_09_undo_is_one_level_by_record_id(w: World) -> None:
    w.svc.patch_action("A", 0, "defer", {"wake_time": t(9, 45).isoformat()})
    cap = w.svc.capture(TEXT, "key-0000003")
    slot = cap["local"]["undo"]["id"]
    w.svc.undo(slot)
    assert w.local()["captures"] == []
    assert w.state()["deferred"][0]["action_id"] == "A"
    with pytest.raises(LocalError) as exc:
        w.svc.undo(slot)
    assert exc.value.code == "superseded"


def test_stride_10_selection_draft_and_focus_survive_a_refresh(w: World) -> None:
    w.svc.put_view({"selected_id": "C"}, None)
    w.svc.put_draft("C", "Can you confirm the staging window?", 0)
    w.svc.put_view({"focus": True, "resume_note": "Resume with Maya's reply"}, None)

    w.reload()
    state, local = w.state(), w.local()
    assert state["primary"]["id"] == "C" and local["view"]["focus"] is True
    assert local["drafts"]["C"] == "Can you confirm the staging window?"
    assert local["view"]["resume_note"] == "Resume with Maya's reply"

    w.svc.put_view({"focus": False}, None)
    after = w.local()
    assert after["view"]["focus"] is False and after["drafts"]["C"].startswith("Can you")
    assert w.state()["primary"]["id"] == "C"
    assert after["undo"] is None


def test_stride_10_stale_draft_edit_is_rejected_and_keeps_the_attempt(w: World) -> None:
    w.svc.put_draft("C", "first", 0)
    with pytest.raises(LocalError) as exc:
        w.svc.put_draft("C", "my longer rewrite", 0)
    assert exc.value.status == 409
    assert exc.value.extra["attempted"] == {"text": "my longer rewrite"}
    assert exc.value.extra["current"] == {"text": "first"}
    assert w.local()["drafts"]["C"] == "first"


def test_stride_11_two_qa_times_both_show_with_no_silent_pick(w: World) -> None:
    a = w.records.actions["A"].model_copy(
        update={
            "deadline": None,
            "deadline_candidates": [
                DeadlineCandidate(evidence_id="outlook-mail:acct:A-qa", at=t(10, 0)),
                DeadlineCandidate(evidence_id="slack:acct:A-maya", at=t(10, 30)),
            ],
        }
    )
    w.records = w.records.model_copy(update={"actions": {**w.records.actions, "A": a}})
    dl = w.state()["primary"]["deadline"]
    assert dl["label"] == "Confirm deadline"
    assert sorted(o["at"] for o in dl["conflict"]) == [
        "2026-12-15T18:00:00Z",
        "2026-12-15T18:30:00Z",
    ]
    assert {o["evidence_id"] for o in dl["conflict"]} == {
        "outlook-mail:acct:A-qa",
        "slack:acct:A-maya",
    }


def test_stride_14_failed_write_keeps_text_and_retry_leaves_one_record(w: World) -> None:
    calls = {"n": 0}

    def fail_once() -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("disk full")

    w.store.fault = fail_once
    with pytest.raises(StoreError):
        w.svc.capture(TEXT, "key-0000004")
    assert w.local()["captures"] == []

    out = w.svc.capture(TEXT, "key-0000004")
    assert out["replayed"] is False and len(w.local()["captures"]) == 1
    again = w.svc.capture(TEXT, "key-0000004")
    assert again["replayed"] is True and len(w.local()["captures"]) == 1
    w.reload()
    assert [c["text"] for c in w.local()["captures"]] == [TEXT]


def test_stride_19_waiting_item_resurfaces_once_unless_closed(w: World) -> None:
    w.svc.patch_action("B", 0, "wait", {"waiting_on": "Jo", "wake_time": t(10, 0).isoformat()})
    s = w.state()
    assert s["deferred"][0]["waiting_on"] == "Jo" and "B" not in ids(s["secondary"])

    reply = Evidence(
        source="slack",
        account="acct",
        external_id="B-jo-reply",
        author="Jo",
        event_time=t(9, 50),
        excerpt="Priya picked it up.",
        last_verified=t(9, 50),
    )
    b = w.records.actions["B"].model_copy(
        update={"evidence_ids": [*w.records.actions["B"].evidence_ids, reply.id]}
    )
    w.records = w.records.model_copy(
        update={
            "evidence": {**w.records.evidence, reply.id: reply},
            "actions": {**w.records.actions, "B": b},
        }
    )
    w.now = t(10, 5)
    due = w.state()
    assert due["woken"] == ["B"]
    assert "B" in ids([due["primary"], *due["secondary"], *due["more"]])
    why = next(x for x in [due["primary"], *due["secondary"]] if x["id"] == "B")["why"]
    assert reply.id in [c["evidence_id"] for c in why["claims"]]

    acked = w.svc.patch_action("B", 0, "acknowledge_wake", {})
    assert acked["state"]["woken"] == []
    assert w.svc.patch_action("B", 0, "acknowledge_wake", {})["replayed"] is True

    w.svc.patch_action("B", w.local()["revisions"]["actions"]["B"], "done", {})
    assert "B" not in ids(
        [w.state()["primary"], *w.state()["secondary"]] if w.state()["primary"] else []
    )


def test_stride_19_waiting_needs_a_person_and_a_future_check_back(w: World) -> None:
    with pytest.raises(LocalError) as no_one:
        w.svc.patch_action("B", 0, "wait", {"wake_time": t(10, 0).isoformat()})
    assert no_one.value.code == "needs_person"
    with pytest.raises(LocalError) as past:
        w.svc.patch_action("B", 0, "wait", {"waiting_on": "Jo", "wake_time": t(9, 0).isoformat()})
    assert past.value.code == "past_time"
    assert w.state()["deferred"] == []


def test_stride_22_review_advances_only_what_was_displayed(w: World) -> None:
    w.svc.baseline()
    w.svc.baseline()
    _unblock(w, 40)
    w.now = t(9, 41)
    shown = w.state()["since"]
    assert shown["count"] == 1 and shown["displayed_revisions"]

    done = w.records.issues["PAY-88"].model_copy(update={"status": "done", "revision": 2})
    keep = [i for k, i in w.records.issues.items() if k != "PAY-88"]
    w.records = apply_sync(
        w.records,
        SyncBatch(
            source="jira",
            observed_at=t(9, 44),
            scope_fingerprint="fp-jira-24",
            issues=[*keep, done],
            sprint=w.records.sprint,
        ),
    )
    w.now = t(9, 46)
    assert w.state()["since"]["count"] == 2

    stale = w.svc.review(shown["displayed_revisions"])
    assert stale["state"]["since"]["count"] == 2
    fresh = w.state()["since"]
    ok = w.svc.review(fresh["displayed_revisions"])
    assert ok["state"]["since"]["count"] == 0
    assert w.svc.review(fresh["displayed_revisions"])["replayed"] is True


def test_stride_22_first_run_label_then_a_scope_change_rebaselines(w: World) -> None:
    assert w.state()["since"]["label"] == "Tracking from 9:10 AM"
    w.svc.baseline()
    w.records = apply_sync(
        w.records,
        SyncBatch(
            source="jira",
            observed_at=t(9, 20),
            scope_fingerprint="fp-jira-NEW",
            issues=list(w.records.issues.values()),
            sprint=w.records.sprint,
        ),
    )
    s = w.state()["since"]
    assert s["needs_rebaseline"] == ["jira:acct"] and s["count"] == 0


def test_stride_23_resume_note_draft_and_grouped_change_survive_a_meeting(w: World) -> None:
    w.svc.baseline()
    w.svc.put_draft("A", "Maya: 5% works if QA can lock at 10.", 0)
    w.svc.put_view({"resume_note": "Resume with Maya's reply"}, None)
    w.reload()
    _unblock(w, 40)
    w.now = t(9, 50)
    state, local = w.state(), w.local()
    assert local["drafts"]["A"].startswith("Maya: 5%")
    assert state["since"]["resume_note"] == "Resume with Maya's reply"
    assert state["since"]["count"] == 1
    grouped = state["since"]["moved_forward"][0]
    assert grouped["entity_ids"] == ["jira:PAY-81", "jira:PAY-84"]
    assert "promise:P1" in [x["entity_id"] for x in state["since"]["still_waiting"]]
    assert "P1" in ids(state["promises"]["confirmed"], "action_id")


def test_stride_24_dismissed_evidence_stays_dismissed_and_new_evidence_returns(w: World) -> None:
    out = w.svc.patch_promise("S1", 0, "dismiss", "wrong_owner")
    assert out["state"]["promises"]["suggestions"] == []
    assert out["local"]["dismissals"]["S1"]["reason"] == "wrong_owner"
    assert w.svc.patch_promise("S1", 0, "dismiss", "wrong_owner")["replayed"] is True
    assert w.state()["promises"]["suggestions"] == []

    s1 = w.records.promises["S1"].model_copy(update={"evidence_revision": 2})
    w.records = w.records.model_copy(update={"promises": {**w.records.promises, "S1": s1}})
    assert ids(w.state()["promises"]["suggestions"], "action_id") == ["S1"]

    with w.store.read() as r:
        kinds = {k for k in ("capture", "rule", "message") if r.all(k)}
    assert kinds == set()
    assert w.records.promises["P1"] == demo_records().promises["P1"]


def test_stride_24_dismissal_reason_is_optional_and_checked(w: World) -> None:
    assert w.svc.patch_promise("S1", 0, "dismiss")["local"]["dismissals"]["S1"]["reason"] is None
    w2 = World(w.path.parent / "other.sqlite")
    with pytest.raises(LocalError) as exc:
        w2.svc.patch_promise("S1", 0, "dismiss", "because")
    assert exc.value.code == "bad_reason"


# ------------------------------------------------------------------ HTTP boundary


@pytest.fixture
def api(w: World) -> TestClient:
    app = FastAPI()
    app.include_router(stride_local.router, prefix="/api")
    app.dependency_overrides[stride_local.get_service] = lambda: w.svc
    return TestClient(app, base_url="http://127.0.0.1:8000")


def _token(api: TestClient) -> dict[str, str]:
    return {"X-Stride-Session": api.get("/api/stride/session").json()["token"]}


def test_stride_local_api_writes_need_the_session_token_host_and_origin(api: TestClient) -> None:
    body = {"text": TEXT, "key": "key-0000005"}
    assert api.post("/api/stride/captures", json=body).status_code == 401
    assert (
        api.post("/api/stride/captures", json=body, headers={"X-Stride-Session": "x"}).status_code
        == 401
    )
    bad_origin = {**_token(api), "Origin": "https://evil.example"}
    assert api.post("/api/stride/captures", json=body, headers=bad_origin).status_code == 403
    bad_host = {**_token(api), "Host": "evil.example"}
    assert api.post("/api/stride/captures", json=body, headers=bad_host).status_code == 403
    assert api.get("/api/stride/session", headers={"Host": "evil.example"}).status_code == 403
    ok = api.post(
        "/api/stride/captures",
        json=body,
        headers={**_token(api), "Origin": "http://localhost:3000"},
    )
    assert ok.status_code == 200 and ok.json()["label"].startswith("Sample data")


def test_stride_local_api_labels_everything_sample_and_reads_need_no_token(api: TestClient) -> None:
    body = api.get("/api/stride/state").json()
    assert body["mode"] == "sample" and "not live" in body["label"]
    assert body["state"]["primary"]["id"] == "A"
    assert api.get("/api/stride/local-delivery").json()["mode"] == "sample"


def test_stride_14_api_failure_is_visible_and_returns_the_attempted_text(
    api: TestClient, w: World
) -> None:
    hdr = _token(api)
    body = {"text": TEXT, "key": "key-0000006"}
    w.store.fault = lambda: (_ for _ in ()).throw(OSError("disk full"))
    bad = api.post("/api/stride/captures", json=body, headers=hdr)
    assert bad.status_code == 503
    assert bad.json()["detail"]["code"] == "write_failed"
    assert bad.json()["detail"]["attempted"]["text"] == TEXT
    w.store.fault = None
    ok = api.post("/api/stride/captures", json=body, headers=hdr)
    again = api.post("/api/stride/captures", json=body, headers=hdr)
    assert ok.status_code == again.status_code == 200 and again.json()["replayed"] is True
    assert len(api.get("/api/stride/state").json()["local"]["captures"]) == 1


def test_stride_local_api_conflict_returns_409_with_the_attempted_text(api: TestClient) -> None:
    hdr = _token(api)
    assert (
        api.put(
            "/api/stride/drafts/C", json={"text": "one", "expected_revision": 0}, headers=hdr
        ).status_code
        == 200
    )
    stale = api.put(
        "/api/stride/drafts/C", json={"text": "two", "expected_revision": 0}, headers=hdr
    )
    detail = stale.json()["detail"]
    assert stale.status_code == 409 and detail["code"] == "conflict"
    assert detail["attempted"] == {"text": "two"} and detail["current"] == {"text": "one"}


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        (
            "patch",
            "/api/stride/actions/A",
            {"expected_revision": 0, "op": "defer", "wake_time": "2026-12-15T09:45:00"},
        ),
        (
            "patch",
            "/api/stride/actions/A",
            {"expected_revision": 0, "op": "defer", "wake_time": "2026-12-15T08:00:00-08:00"},
        ),
        ("patch", "/api/stride/actions/NOPE", {"expected_revision": 0, "op": "done"}),
        ("patch", "/api/stride/actions/A", {"expected_revision": 0, "op": "launch"}),
        (
            "patch",
            "/api/stride/promises/S1",
            {"expected_revision": 0, "op": "dismiss", "reason": "x"},
        ),
        ("post", "/api/stride/captures", {"text": "ok", "key": "short"}),
        ("post", "/api/stride/captures", {"text": "   ", "key": "key-0000007"}),
        ("put", "/api/stride/view", {"selected_id": "A", "surprise": 1}),
    ],
)
def test_stride_local_api_refuses_bad_input(
    api: TestClient, method: str, path: str, body: dict[str, Any]
) -> None:
    res = getattr(api, method)(path, json=body, headers=_token(api))
    assert res.status_code in (404, 422)
