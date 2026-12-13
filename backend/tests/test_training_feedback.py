"""POST /training/feedback: validation, idempotency, ask budget and skip marks (synthetic)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from shc import ask_budget as ab
from shc.api.routers import training_feedback as tf
from shc.training import execution_features as ef
from shc.training.execution import record_revision, set_delivery

NOW = datetime(2026, 12, 12, 20, 0, tzinfo=UTC)
D = date(2026, 12, 8)
A, C = "Incline Bench Press (Dumbbell)", "Hack Squat (Machine)"


def _setup(conn) -> int:
    plan = {"blocks": [{"exercises": [{"name": A, "sets": 3}, {"name": C, "sets": 3}]}]}
    rev = record_revision(conn, D, plan, source="test")["revision"]
    conn.execute(
        "UPDATE plan_revisions SET accepted_at = ? WHERE plan_date = ? AND revision = ?",
        [datetime(2026, 12, 8, 1, tzinfo=UTC), D, rev],
    )
    set_delivery(conn, D, rev, "delivered")
    start = datetime(2026, 12, 8, 17, tzinfo=UTC)
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, ended_at, kind, content_hash) "
        "VALUES ('w1', 'hevy', ?, ?, 'strength', 'w1')",
        [start, start + timedelta(minutes=50)],
    )
    for k in range(3):
        conn.execute(
            "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, rpe, "
            "is_warmup, exercise_index, content_hash) VALUES (?, 'w1', ?, ?, 10, 50, 8, FALSE, 0, ?)",
            [f"s{k}", A, k, f"s{k}"],
        )
    ef.process(conn, D, D + timedelta(days=1))
    return rev


def _body(**kw) -> tf.FeedbackIn:
    base = dict(event_key="evt-00000001", kind="after_action")
    return tf.FeedbackIn(**{**base, **kw})


def _ask(conn, subject="hack squat") -> str:
    return ab.record_ask(conn, NOW, "coach", subject)


def test_after_action_closes_the_ask_and_records_scope(conn) -> None:
    rev = _setup(conn)
    aid = _ask(conn)
    out = tf.record(
        conn,
        _body(ask_id=aid, plan_date=D, revision=rev, movement=C, reason="busy"),
        NOW,
    )
    assert out["scope"] == "this session only" and out["safety_flow"] is False
    assert (
        conn.execute("SELECT outcome FROM ask_log WHERE id = ?", [aid]).fetchone()[0] == "answered"
    )
    # an answer frees the subject; it does not opt it out
    assert not conn.execute("SELECT 1 FROM ask_optout").fetchall()


def test_discomfort_goes_to_the_safety_flow_and_is_never_a_preference(conn) -> None:
    rev = _setup(conn)
    out = tf.record(conn, _body(plan_date=D, revision=rev, movement=C, reason="discomfort"), NOW)
    assert out["safety_flow"] is True and "never saved as a preference" in out["scope"]
    assert conn.execute("SELECT count(*) FROM coach_proposals").fetchone()[0] == 0


def test_duplicate_event_key_is_idempotent_and_writes_once(conn) -> None:
    rev = _setup(conn)
    b = _body(plan_date=D, revision=rev, movement=C, reason="other")
    first = tf.record(conn, b, NOW)
    again = tf.record(conn, b, NOW)
    assert again["idempotent"] is True and again["note_id"] == first["note_id"]
    n = conn.execute(
        "SELECT count(*) FROM research_notebook WHERE author = ?", [tf.AUTHOR]
    ).fetchone()[0]
    assert n == 1


def test_skip_marks_a_delivered_omission_and_refuses_a_completed_movement(conn) -> None:
    rev = _setup(conn)
    out = tf.record(conn, _body(kind="skip", plan_date=D, revision=rev, movement=C), NOW)
    assert out["marked_skipped"] is True
    state = conn.execute(
        "SELECT state FROM execution_features WHERE movement = ?", [C.lower()]
    ).fetchone()[0]
    assert state == "deliberately_skipped"
    with pytest.raises(tf.Invalid):  # A was completed: nothing to skip
        tf.record(
            conn,
            _body(event_key="evt-00000002", kind="skip", plan_date=D, revision=rev, movement=A),
            NOW,
        )
    with pytest.raises(tf.Invalid):  # unknown revision
        tf.record(
            conn,
            _body(event_key="evt-00000003", kind="skip", plan_date=D, revision=9, movement=C),
            NOW,
        )


def test_do_not_ask_again_blocks_the_subject_through_the_budget(conn) -> None:
    aid = _ask(conn, "leg press")
    tf.record(conn, _body(kind="do_not_ask_again", ask_id=aid), NOW)
    later = NOW + timedelta(days=30)
    assert ab.can_ask(conn, later, "coach", "leg press")["allowed"] is False
    assert ab.can_ask(conn, later, "coach", "other lift")["allowed"] is True


def test_do_not_ask_again_by_subject_key_without_an_ask(conn) -> None:
    tf.record(conn, _body(kind="do_not_ask_again", subject_key="lat pulldown"), NOW)
    assert ab.can_ask(conn, NOW + timedelta(days=30), "coach", "lat pulldown")["allowed"] is False
    with pytest.raises(tf.Invalid):
        tf.record(conn, _body(event_key="evt-00000009", kind="do_not_ask_again"), NOW)


def test_bad_references_and_missing_fields_are_422_material(conn) -> None:
    rev = _setup(conn)
    with pytest.raises(tf.Invalid):
        tf.record(
            conn, _body(ask_id="nope", plan_date=D, revision=rev, movement=C, reason="busy"), NOW
        )
    with pytest.raises(tf.Invalid):
        tf.record(
            conn,
            _body(
                event_key="evt-00000004",
                question_id="nope",
                plan_date=D,
                revision=rev,
                movement=C,
                reason="busy",
            ),
            NOW,
        )
    with pytest.raises(tf.Invalid):  # after_action needs a reason
        tf.record(conn, _body(event_key="evt-00000005", plan_date=D, revision=rev, movement=C), NOW)
    for bad in ({"reason": "pain"}, {"note": "x" * 201}, {"actor": "rob"}, {"event_key": "short"}):
        with pytest.raises(ValidationError):
            _body(**bad)


def test_route_requires_the_admin_key_and_maps_422(monkeypatch) -> None:
    from shc.api.main import app

    r = TestClient(app).post("/api/training/feedback", json={"kind": "skip"})
    assert r.status_code in (401, 403, 422)
