from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from shc import healthspan_review, periods
from shc.api.deps import require_admin_key
from shc.db import schema
from shc.db.schema import write_ctx
from shc.health_markers import evaluate

router = APIRouter(tags=["healthspan"])


@router.get("/healthspan")
def get_healthspan() -> list[dict[str, Any]]:
    """Every health marker with its latest value, trend, target and status (read-only)."""
    conn = schema.get_read_conn()
    try:
        return evaluate(conn)
    finally:
        conn.close()


class GoalIn(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    horizon_year: int
    marker: str | None = None
    desired_value: float | None = None
    unit: str | None = None


@router.get("/healthspan/review")
def healthspan_review_get() -> dict:
    """Marker review with provenance, source-aware trends, categories and goals."""
    conn = schema.get_read_conn()
    try:
        return healthspan_review.build(conn, periods.pacific_today())
    finally:
        conn.close()


@router.post("/healthspan/goals", dependencies=[Depends(require_admin_key)])
async def add_goal(body: GoalIn) -> dict:
    async with write_ctx() as conn:
        try:
            return healthspan_review.add_goal(
                conn,
                body.label,
                body.horizon_year,
                body.marker,
                body.desired_value,
                body.unit,
                periods.pacific_today(),
            )
        except ValueError as e:
            raise HTTPException(422, str(e)) from e


@router.post("/healthspan/goals/{goal_id}/archive", dependencies=[Depends(require_admin_key)])
async def archive_goal(goal_id: str) -> dict:
    async with write_ctx() as conn:
        try:
            return {"id": healthspan_review.archive_goal(conn, goal_id)}
        except LookupError as e:
            raise HTTPException(404, "unknown goal") from e
