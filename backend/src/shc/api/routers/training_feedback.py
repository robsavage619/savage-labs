"""Training feedback: after-action reasons, deliberate skips and "do not ask again" (P4/P5).

One admin POST. Writes only through ``ask_budget`` (the shared question budget),
``execution_features.mark_skipped`` and the lab notebook; it never edits a plan,
a preference or a gate. A discomfort reason is recorded for the safety flow and is
never translated into a preference.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from typing import Any, Literal

import duckdb
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from shc import ask_budget as ab
from shc import coach_questions as cq
from shc import research
from shc.api.deps import require_admin_key
from shc.db.schema import write_ctx
from shc.research_coverage import _aliases
from shc.training import execution_features as ef
from shc.training.execution import movement_key

log = logging.getLogger(__name__)
router = APIRouter(tags=["training-feedback"])

AUTHOR = "training-feedback"
REASONS = ("busy", "unavailable", "discomfort", "preference", "other")
SCOPE = {
    "busy": "this session only",
    "unavailable": "needs an explicit duration before it can exclude anything",
    "discomfort": "safety flow; never saved as a preference",
    "preference": "a saved choice only after Rob approves a proposal",
    "other": "recorded, no consequence",
}
MAX_NOTE = 200


class FeedbackIn(BaseModel):
    """What Rob said. Identity and authority are never part of the body."""

    model_config = ConfigDict(extra="forbid")
    event_key: str = Field(min_length=8, max_length=128)
    kind: Literal["after_action", "skip", "do_not_ask_again"]
    ask_id: str | None = Field(None, max_length=64)
    subject_key: str | None = Field(None, min_length=1, max_length=120)
    question_id: str | None = Field(None, max_length=64)
    plan_date: date | None = None
    revision: int | None = Field(None, ge=1)
    movement: str | None = Field(None, min_length=1, max_length=120)
    reason: Literal["busy", "unavailable", "discomfort", "preference", "other"] | None = None
    note: str | None = Field(None, max_length=MAX_NOTE)


class Invalid(ValueError):
    """A reference or field failed validation (422)."""


def _seen(conn: duckdb.DuckDBPyConnection, key: str) -> str | None:
    row = conn.execute(
        "SELECT id FROM research_notebook WHERE author = ? "
        "AND json_extract_string(data, '$.event_key') = ?",
        [AUTHOR, key],
    ).fetchone()
    return row[0] if row else None


def _need(body: FeedbackIn, *fields: str) -> None:
    missing = [f for f in fields if getattr(body, f) in (None, "")]
    if missing:
        raise Invalid(f"{body.kind} needs {', '.join(missing)}")


def record(
    conn: duckdb.DuckDBPyConnection, body: FeedbackIn, now: datetime | None = None
) -> dict[str, Any]:
    """Validate and store one feedback event. Idempotent on ``event_key``.

    Raises:
        Invalid: A missing field, unknown ask, question, or an unmarkable movement.
    """
    now = now or datetime.now(UTC)
    prior = _seen(conn, body.event_key)
    if prior:
        return {"ok": True, "idempotent": True, "note_id": prior, "kind": body.kind}

    subject = body.subject_key
    if body.ask_id:
        row = conn.execute("SELECT subject_key FROM ask_log WHERE id = ?", [body.ask_id]).fetchone()
        if row is None:
            raise Invalid(f"unknown ask {body.ask_id}")
        subject = subject or row[0]
    if body.question_id:
        try:
            cq.get(conn, body.question_id)
        except cq.NotFound as exc:
            raise Invalid(str(exc)) from exc

    marked: bool | None = None
    if body.kind == "after_action":
        _need(body, "plan_date", "revision", "movement", "reason")
    elif body.kind == "skip":
        _need(body, "plan_date", "revision", "movement")
        assert body.plan_date and body.revision and body.movement
        marked = ef.mark_skipped(conn, body.plan_date, body.revision, body.movement)
        if not marked:
            raise Invalid(
                "only a delivered movement that was omitted or partly done can be marked skipped"
            )
    else:
        if not subject:
            raise Invalid("do_not_ask_again needs ask_id or subject_key")

    outcome = {"after_action": "answered", "skip": "skipped", "do_not_ask_again": "dismissed"}[
        body.kind
    ]
    if body.ask_id:
        try:
            ab.record_outcome(
                conn, body.ask_id, outcome, now, do_not_ask_again=body.kind == "do_not_ask_again"
            )
        except ab.Refused as exc:
            raise Invalid(str(exc)) from exc
    elif body.kind == "do_not_ask_again":
        assert subject
        conn.execute(
            "INSERT INTO ask_optout (subject_key) VALUES (?) ON CONFLICT DO NOTHING", [subject]
        )

    data = {
        "type": "training_feedback",
        "event_key": body.event_key,
        "kind": body.kind,
        "ask_id": body.ask_id,
        "subject_key": subject,
        "question_id": body.question_id,
        "plan_date": str(body.plan_date) if body.plan_date else None,
        "revision": body.revision,
        "movement": movement_key(body.movement, _aliases(conn)) if body.movement else None,
        "reason": body.reason,
        "scope": SCOPE.get(body.reason or ""),
        "safety_flow": body.reason == "discomfort",
        "marked_skipped": marked,
        "note": (body.note or "").strip() or None,
    }
    nid = research.note(
        conn,
        AUTHOR,
        "note",
        f"Training feedback: {body.kind}" + (f" ({body.reason})" if body.reason else ""),
        json.dumps({k: v for k, v in data.items() if v is not None})[:500],
        ref=body.question_id,
        data=data,
    )
    return {
        "ok": True,
        "idempotent": False,
        "note_id": nid,
        "kind": body.kind,
        "scope": data["scope"],
        "safety_flow": data["safety_flow"],
        "marked_skipped": marked,
    }


@router.post("/training/feedback", dependencies=[Depends(require_admin_key)])
async def post_feedback(body: FeedbackIn) -> dict:
    """Capture an after-action reason, a deliberate skip, or a do-not-ask-again.

    422 for a bad reference or missing field; a repeated ``event_key`` returns the
    first result with ``idempotent: true``. Never changes a plan or preference.
    """
    async with write_ctx() as conn:
        try:
            return record(conn, body)
        except Invalid as exc:
            raise HTTPException(422, str(exc)) from exc
