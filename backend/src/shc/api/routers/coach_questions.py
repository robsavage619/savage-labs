"""Coach questions: read the queue, and admin claim, answer and proposal-decision writes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from shc import coach_questions as cq
from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx

router = APIRouter(tags=["coach-questions"])


class ClaimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner: str
    expected_version: int
    event_key: str | None = None


class AnswerIn(BaseModel):
    """The specialist's reply; its content is validated and resolved by the backend."""

    model_config = ConfigDict(extra="forbid")
    owner: str
    event_key: str | None = None
    reply: dict[str, Any]


class DecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str
    expected_version: int
    event_key: str | None = None


def _http(exc: Exception) -> HTTPException:
    if isinstance(exc, cq.NotFound):
        return HTTPException(404, str(exc))
    if isinstance(exc, cq.Conflict):
        return HTTPException(409, {"message": str(exc), "current": exc.current})
    return HTTPException(422, str(exc))


@router.get("/research/coach-questions")
def list_coach_questions(owner: str | None = Query(None), state: str | None = Query(None)) -> dict:
    """Questions newest first; 422 for an unknown owner or state."""
    conn = get_read_conn()
    try:
        return cq.list_questions(conn, owner, state)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        conn.close()


@router.get("/research/coach-questions/{question_id}")
def get_coach_question(question_id: str) -> dict:
    """One question with its answer, proposal and event history; 404 if unknown."""
    conn = get_read_conn()
    try:
        return cq.get(conn, question_id)
    except cq.NotFound as exc:
        raise _http(exc) from exc
    finally:
        conn.close()


@router.post(
    "/research/coach-questions/{question_id}/claim", dependencies=[Depends(require_admin_key)]
)
async def claim_coach_question(question_id: str, body: ClaimIn) -> dict:
    """queued to assigned for the owning specialist; 409 on a stale version or a competing claim."""
    async with write_ctx() as conn:
        try:
            return cq.claim(conn, question_id, body.owner, body.expected_version, body.event_key)
        except (cq.NotFound, cq.Conflict, ValueError) as exc:
            raise _http(exc) from exc


@router.post(
    "/research/coach-questions/{question_id}/answer", dependencies=[Depends(require_admin_key)]
)
async def answer_coach_question(question_id: str, body: AnswerIn) -> dict:
    """Validate and store a reply. A reply that fails validation blocks the question and returns 422."""
    async with write_ctx() as conn:
        try:
            out = cq.answer(conn, question_id, body.reply, body.owner, body.event_key)
        except (cq.NotFound, cq.Conflict, ValueError) as exc:
            raise _http(exc) from exc
    if not out["ok"]:
        raise HTTPException(422, {"message": out["reason"], "current": out["question"]})
    return out


@router.post(
    "/training/proposals/{proposal_id}/decision", dependencies=[Depends(require_admin_key)]
)
async def decide_proposal(proposal_id: str, body: DecisionIn) -> dict:
    """Approve or decline a pending proposal; never preselected, a declined one stays closed."""
    async with write_ctx() as conn:
        try:
            return cq.decide(
                conn, proposal_id, body.decision, body.expected_version, "rob", body.event_key
            )
        except (cq.NotFound, cq.Conflict, ValueError) as exc:
            raise _http(exc) from exc
