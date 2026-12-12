"""Training availability: GET a seven-day window, admin PUT partial edits with version checks."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict

from shc import training_availability as ta
from shc import training_schedule as ts
from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx

router = APIRouter(tags=["training"])


class DayEdit(BaseModel):
    """Only fields the client sent are applied; an explicit null means unknown."""

    model_config = ConfigDict(extra="forbid")
    date: str
    expected_version: int
    gym_minutes: int | None = None
    court_minutes: int | None = None
    court_priority: str | None = None
    locked: bool | None = None


class AvailabilityPut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: list[DayEdit]


@router.get("/training/availability")
def get_availability(start: date | None = Query(None)) -> dict:
    """Seven dates from ``start`` (default today, Pacific); 422 on a bad date."""
    conn = get_read_conn()
    try:
        return ts.with_schedule(conn, ta.week(conn, start))
    finally:
        conn.close()


@router.put("/training/availability", dependencies=[Depends(require_admin_key)])
async def put_availability(body: AvailabilityPut) -> dict:
    """Partial update of supplied fields; 409 with the newer rows if a day changed, 422 on bad input."""
    items = [d.model_dump(include=d.model_fields_set) for d in body.days]
    async with write_ctx() as conn:
        try:
            saved = ta.update(conn, items)
        except ta.Conflict as exc:
            raise HTTPException(409, {"message": str(exc), "current": exc.current}) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    read = get_read_conn()
    try:
        return ts.with_schedule(read, saved)
    finally:
        read.close()
