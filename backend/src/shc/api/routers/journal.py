"""Daily journal endpoints."""

from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from shc import journal
from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx

router = APIRouter()


class MedException(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    kind: Literal["skipped", "extra", "taken"]
    day: date


class AnswerIn(BaseModel):
    """One rotating answer, or the medication exception list."""

    model_config = ConfigDict(extra="forbid")
    key: str
    value: float | None = None
    exceptions: list[MedException] | None = None


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^lab_[a-z0-9_]+$")
    text: str = Field(min_length=5, max_length=120)
    purpose: str = Field(min_length=5)
    start_date: date
    end_date: date


class DecisionIn(BaseModel):
    approve: bool


@router.get("/journal/today")
def get_today() -> dict:
    conn = get_read_conn()
    try:
        return journal.today_journal(conn, date.today())
    finally:
        conn.close()


@router.post("/journal/answer", dependencies=[Depends(require_admin_key)])
async def post_answer(body: AnswerIn) -> dict:
    today = date.today()
    try:
        async with write_ctx() as conn:
            if body.key == "meds":
                journal.save_medications(
                    conn, today, [(e.name, e.kind, e.day) for e in body.exceptions or []]
                )
            elif body.value is None:
                raise ValueError("value is required")
            elif (
                body.key == "side_effects"
                or conn.execute(
                    "SELECT 1 FROM journal_question WHERE key = ? AND status = 'approved'",
                    [body.key],
                ).fetchone()
            ):
                journal.save_answer(conn, today, body.key, body.value)
            else:
                raise ValueError(f"unknown question {body.key!r}")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"status": "ok"}


@router.get("/journal/questions")
def list_questions() -> list[dict]:
    """Every question ever proposed, with its status and answer counts."""
    conn = get_read_conn()
    try:
        return journal.question_history(conn)
    finally:
        conn.close()


@router.post("/journal/questions", dependencies=[Depends(require_admin_key)])
async def propose_question(body: QuestionIn) -> dict:
    """The lab proposes a yes/no question; it is not asked until Rob approves it."""
    if body.end_date < body.start_date:
        raise HTTPException(422, "end_date is before start_date")
    async with write_ctx() as conn:
        if conn.execute("SELECT 1 FROM journal_question WHERE key = ?", [body.key]).fetchone():
            # A reworded question under an old key would splice two different series.
            raise HTTPException(409, f"{body.key!r} already exists; use a new key")
        conn.execute(
            "INSERT INTO journal_question (key, text, purpose, start_date, end_date) "
            "VALUES (?, ?, ?, ?, ?)",
            [body.key, body.text, body.purpose, body.start_date, body.end_date],
        )
    return {"status": "proposed"}


@router.post("/journal/questions/{key}/decision", dependencies=[Depends(require_admin_key)])
async def decide_question(key: str, body: DecisionIn) -> dict:
    status = "approved" if body.approve else "rejected"
    async with write_ctx() as conn:
        if not conn.execute("SELECT 1 FROM journal_question WHERE key = ?", [key]).fetchone():
            raise HTTPException(404, f"no question {key!r}")
        conn.execute("UPDATE journal_question SET status = ? WHERE key = ?", [status, key])
    return {"status": status}
