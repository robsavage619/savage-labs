"""Coach questions: fingerprint dedup, state machine, versions, answer validation, idempotency."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from shc import coach_questions as cq

NOW = datetime(2026, 12, 12, 18, 0, tzinfo=UTC)
ACTS = [{"key": "keep", "label": "Keep the lift"}, {"key": "swap", "label": "Swap the lift"}]


def _new(conn, **kw):
    base = dict(
        decision_key="leg-press-swap", subject_key="leg press", owner="hypertrophy",
        question="Why was the leg press swapped?", phase="cut", movement="leg press",
        outcome="substitution", comparator="prescribed", horizon="2 weeks", candidate_actions=ACTS,
    )  # fmt: skip
    q, created = cq.create(conn, **{**base, **kw})
    return q, created


def _note(conn, title="x"):
    nid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO research_notebook (id, author, kind, title) VALUES (?, 'a', 'note', ?)",
        [nid, title],
    )
    return f"notebook:{nid}"


def _assigned(conn, **kw):
    q, _ = _new(conn, **kw)
    return cq.claim(conn, q["id"], q["owner"], q["version"])


def _reply(q, **kw):
    return {"question_id": q["id"], "version": q["version"], "kind": "descriptive", **kw}


def test_fingerprint_is_canonical_and_requires_all_parts() -> None:
    a = cq.fingerprint("Cut", "Leg Press ", "x", "y", "2 weeks")
    assert a == cq.fingerprint("cut", "leg press", "X", "Y", "2 WEEKS")
    assert a != cq.fingerprint("build", "leg press", "x", "y", "2 weeks")
    with pytest.raises(ValueError):
        cq.fingerprint("cut", "", "x", "y", "z")


def test_one_open_question_per_fingerprint_and_reuse_after_close(conn) -> None:
    q1, c1 = _new(conn)
    q2, c2 = _new(conn)
    assert (c1, c2, q2["id"]) == (True, False, q1["id"])
    assert q1["state"] == "queued" and q1["version"] == 1
    a = cq.claim(conn, q1["id"], "hypertrophy", 1)
    cq.retire(conn, a["id"], "superseded", "plan changed", a["version"], "x")
    q3, c3 = _new(conn)
    assert c3 is True and q3["id"] != q1["id"]
    assert cq.get(conn, q1["id"])["state"] == "superseded"


def test_create_needs_two_distinct_actions_known_owner_and_real_refs(conn) -> None:
    with pytest.raises(ValueError, match="two candidate actions"):
        _new(conn, candidate_actions=[ACTS[0], ACTS[0]])
    with pytest.raises(ValueError, match="owner"):
        _new(conn, owner="astrologer")
    with pytest.raises(ValueError, match="does not resolve"):
        _new(conn, evidence_refs=["workout:nope"])


def test_claim_is_owner_only_and_competing_claim_conflicts(conn) -> None:
    q, _ = _new(conn)
    with pytest.raises(ValueError, match="belongs to"):
        cq.claim(conn, q["id"], "recovery", 1)
    cq.claim(conn, q["id"], "hypertrophy", 1)
    with pytest.raises(cq.Conflict):
        cq.claim(conn, q["id"], "hypertrophy", 1, event_key="other")
    with pytest.raises(cq.NotFound):
        cq.claim(conn, "nope", "hypertrophy", 1)


def test_replayed_claim_is_idempotent_and_writes_one_event(conn) -> None:
    q, _ = _new(conn)
    a = cq.claim(conn, q["id"], "hypertrophy", 1, event_key="k1")
    b = cq.claim(conn, q["id"], "hypertrophy", 1, event_key="k1")
    assert a["version"] == 2 and b.get("idempotent") and b["version"] == 2
    n = conn.execute(
        "SELECT count(*) FROM coach_question_events WHERE event_key = 'k1'"
    ).fetchone()[0]
    notes = conn.execute(
        "SELECT count(*) FROM research_notebook WHERE ref = ?", [q["id"]]
    ).fetchone()[0]
    assert n == 1 and notes == 2  # created + claim


def test_events_are_typed_notebook_notes(conn) -> None:
    q, _ = _new(conn)
    cq.claim(conn, q["id"], "hypertrophy", 1)
    row = conn.execute(
        "SELECT author, data FROM research_notebook WHERE ref = ? ORDER BY written_at DESC",
        [q["id"]],
    ).fetchall()
    assert all(r[0] == "coach-queue" for r in row)
    assert '"type": "coach_question_event"' in row[0][1] and '"to": "assigned"' in row[0][1]


def test_descriptive_answer_resolves_refs_and_keeps_reported_numbers_separate(conn) -> None:
    ref = _note(conn)
    q = _assigned(conn)
    out = cq.answer(
        conn, q["id"],
        _reply(q, source_ids=[ref], eligible_n=3, estimate={"value": 5.0, "unit": "lb", "interval": [2, 8]},
               limitations=["small n"], allowable_action="keep", review_date="2027-01-10"),
        "hypertrophy", now=NOW,
    )  # fmt: skip
    r = out["question"]
    assert out["ok"] and r["state"] == "answered" and r["answer_kind"] == "descriptive"
    a = r["answer_refs"]
    assert (
        a["verified"]["resolved"] == 1
        and a["verified"]["span"]["from"] == a["verified"]["span"]["to"]
    )
    assert a["reported"]["eligible_n"] == 3 and a["unverified_text"]["limitations"] == ["small n"]
    assert r["next_review_at"].startswith("2027-01-10")


def test_default_expiry_is_28_days(conn) -> None:
    q = _assigned(conn)
    out = cq.answer(
        conn, q["id"], _reply(q, kind="fact", source_ids=[_note(conn)]), "hypertrophy", now=NOW
    )
    assert out["question"]["expires_at"].startswith(str((NOW + timedelta(days=28)).date()))


def test_unresolvable_reference_blocks_visibly_once(conn) -> None:
    q = _assigned(conn)
    out = cq.answer(conn, q["id"], _reply(q, source_ids=["workout:ghost"]), "hypertrophy", now=NOW)
    assert out["ok"] is False and "does not resolve" in out["reason"]
    b = cq.get(conn, q["id"])
    assert b["state"] == "blocked" and b["events"][-1]["event"] == "answer_rejected"
    assert "does not resolve" in b["events"][-1]["reason"]
    with pytest.raises(cq.Conflict):  # no retry loop: a blocked question cannot be answered again
        cq.answer(conn, q["id"], _reply(b, source_ids=[_note(conn)]), "hypertrophy", now=NOW)


@pytest.mark.parametrize(
    "bad",
    [
        {"kind": "descriptive", "source_ids": []},
        {"kind": "magic", "source_ids": []},
        {"kind": "preference_needed"},
        {"kind": "descriptive", "eligible_n": -1},
        {"kind": "descriptive", "estimate": {"value": 5, "unit": "furlongs"}},
        {"kind": "descriptive", "estimate": {"value": 5, "unit": "lb", "interval": [6, 9]}},
        {"kind": "inconclusive", "allowable_action": "run_sql"},
        {"kind": "inconclusive", "valid_dates": {"from": "2027-01-01", "to": "2027-02-01"}},
        {"kind": "inconclusive", "review_date": "2026-12-01"},
        {"kind": "inconclusive", "limitations": ["x" * 500]},
    ],
)
def test_bad_reply_content_is_rejected_and_blocks(conn, bad) -> None:
    q = _assigned(conn)
    out = cq.answer(
        conn,
        q["id"],
        {"question_id": q["id"], "version": q["version"], **bad},
        "hypertrophy",
        now=NOW,
    )
    assert out["ok"] is False and out["question"]["state"] == "blocked"


def test_structural_problems_raise_without_blocking(conn) -> None:
    q = _assigned(conn)
    with pytest.raises(ValueError, match="question_id"):
        cq.answer(conn, q["id"], {**_reply(q), "question_id": "other"}, "hypertrophy", now=NOW)
    with pytest.raises(cq.Conflict, match="stale"):
        cq.answer(conn, q["id"], {**_reply(q), "version": 1}, "hypertrophy", now=NOW)
    with pytest.raises(ValueError, match="belongs to"):
        cq.answer(conn, q["id"], _reply(q), "recovery", now=NOW)
    assert cq.get(conn, q["id"])["state"] == "assigned"


@pytest.mark.parametrize(
    ("kind", "extra", "state"),
    [
        ("preference_needed", {"missing_fields": ["reason for swap"]}, "needs_data"),
        (
            "collection_proposal",
            {"source_ids": "REF", "missing_fields": ["one weigh-in"]},
            "needs_data",
        ),
        ("inconclusive", {}, "inconclusive"),
        ("blocked", {"missing_fields": ["sync"]}, "blocked"),
        ("governed_result", {"source_ids": "REF"}, "answered"),
    ],
)
def test_reply_kind_decides_the_state(conn, kind, extra, state) -> None:
    q = _assigned(conn)
    if extra.get("source_ids") == "REF":
        extra = {**extra, "source_ids": [_note(conn)]}
    out = cq.answer(conn, q["id"], _reply(q, kind=kind, **extra), "hypertrophy", now=NOW)
    assert out["ok"] and out["question"]["state"] == state


def test_needs_data_requeues_only_on_a_real_observation(conn) -> None:
    q = _assigned(conn)
    r = cq.answer(
        conn,
        q["id"],
        _reply(q, kind="preference_needed", missing_fields=["why"]),
        "hypertrophy",
        now=NOW,
    )["question"]
    with pytest.raises(ValueError, match="does not resolve"):
        cq.reopen(conn, r["id"], "workout:ghost", r["version"], "rob")
    assert cq.reopen(conn, r["id"], _note(conn), r["version"], "rob")["state"] == "queued"


def test_illegal_transitions_conflict(conn) -> None:
    q, _ = _new(conn)
    with pytest.raises(cq.Conflict):
        cq.settle(conn, q["id"], "closed", 1, "rob")
    a = cq.claim(conn, q["id"], "hypertrophy", 1)
    with pytest.raises(cq.Conflict):
        cq.reopen(conn, q["id"], _note(conn), a["version"], "rob")


def test_settle_keeps_the_answer_and_closed_is_terminal(conn) -> None:
    q = _assigned(conn)
    a = cq.answer(
        conn, q["id"], _reply(q, kind="fact", source_ids=[_note(conn)]), "hypertrophy", now=NOW
    )["question"]
    s = cq.settle(conn, a["id"], "applied_to_explanation", a["version"], "rob")
    assert (
        s["state"] == "applied_to_explanation"
        and s["answer_refs"]["kind"] == "fact"
        and s["open"] is False
    )
    with pytest.raises(cq.Conflict):
        cq.retire(conn, s["id"], "expired", "late", s["version"], "x")


def _answered(conn):
    q = _assigned(conn)
    return cq.answer(
        conn, q["id"], _reply(q, kind="fact", source_ids=[_note(conn)]), "hypertrophy", now=NOW
    )["question"]


def _proposal():
    return {
        "current": {"leg_press": "kept"},
        "proposed": {"leg_press": "hack squat"},
        "scope": "2 weeks",
        "reason": "machine busy",
    }


def test_proposal_approve_and_declined_stays_closed(conn) -> None:
    a = _answered(conn)
    p = cq.propose(conn, a["id"], a["version"], _proposal(), "lab", NOW)["proposal"]
    assert p["state"] == "pending" and p["current"] != p["proposed"]
    out = cq.decide(conn, p["id"], "decline", p["version"], "rob", now=NOW)
    assert out["state"] == "declined" and out["proposal"]["state"] == "declined"
    with pytest.raises(cq.Conflict):
        cq.decide(conn, p["id"], "approve", p["version"] + 1, "rob", now=NOW)


def test_decision_replay_stale_and_expiry(conn) -> None:
    a = _answered(conn)
    p = cq.propose(conn, a["id"], a["version"], _proposal(), "lab", NOW)["proposal"]
    with pytest.raises(cq.Conflict, match="stale"):
        cq.decide(conn, p["id"], "approve", 9, "rob", now=NOW)
    ok = cq.decide(conn, p["id"], "approve", 1, "rob", event_key="d1", now=NOW)
    again = cq.decide(conn, p["id"], "approve", 1, "rob", event_key="d1", now=NOW)
    assert ok["state"] == "approved" and again.get("idempotent") and again["state"] == "approved"
    with pytest.raises(cq.NotFound):
        cq.decide(conn, "nope", "approve", 1, "rob")
    with pytest.raises(ValueError):
        cq.decide(conn, p["id"], "maybe", 1, "rob")


def test_expired_proposal_cannot_be_approved(conn) -> None:
    a = _answered(conn)
    p = cq.propose(conn, a["id"], a["version"], _proposal(), "lab", NOW)["proposal"]
    with pytest.raises(cq.Conflict, match="expired"):
        cq.decide(conn, p["id"], "approve", 1, "rob", now=NOW + timedelta(days=60))
    assert cq.get(conn, a["id"])["state"] == "expired"


def test_proposal_must_differ_and_be_complete(conn) -> None:
    a = _answered(conn)
    with pytest.raises(ValueError, match="differ"):
        cq.propose(
            conn,
            a["id"],
            a["version"],
            {**_proposal(), "proposed": {"leg_press": "kept"}},
            "lab",
            NOW,
        )
    with pytest.raises(ValueError, match="scope"):
        cq.propose(conn, a["id"], a["version"], {**_proposal(), "scope": ""}, "lab", NOW)


def test_expire_due_retires_only_open_overdue_questions(conn) -> None:
    q1, _ = _new(conn, expires_at=NOW - timedelta(days=1))
    _new(conn, movement="row", expires_at=NOW + timedelta(days=5))
    assert cq.expire_due(conn, NOW) == 1
    assert cq.get(conn, q1["id"])["state"] == "expired"
    assert cq.expire_due(conn, NOW) == 0


def test_list_filters_and_validates(conn) -> None:
    _new(conn)
    _new(conn, owner="recovery", movement="squat")
    assert cq.list_questions(conn, "recovery")["count"] == 1
    assert cq.list_questions(conn, state="queued")["count"] == 2
    assert cq.list_questions(conn, state="assigned")["count"] == 0
    with pytest.raises(ValueError):
        cq.list_questions(conn, owner="nobody")
    with pytest.raises(ValueError):
        cq.list_questions(conn, state="nonsense")


def test_list_attaches_the_pending_proposal_only(conn) -> None:
    a = _answered(conn)
    cq.propose(conn, a["id"], a["version"], _proposal(), "lab", NOW)
    _new(conn, movement="row")
    got = {q["state"]: q for q in cq.list_questions(conn)["questions"]}
    assert got["proposed_change"]["proposal"]["state"] == "pending"
    assert got["queued"]["proposal"] is None
