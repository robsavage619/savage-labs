"""Decision records: the accepted one for a date, and a read-only preview of changed sessions."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, HTTPException, Query

from shc.db.schema import get_read_conn
from shc.training import decision, decision_build

router = APIRouter(tags=["training"])


@router.get("/training/decisions/{plan_date}")
def get_decision(plan_date: date, revision: int | None = Query(None, ge=1)) -> dict:
    """The accepted decision for ``plan_date`` (latest revision unless ``revision`` is given)."""
    conn = get_read_conn()
    try:
        found = decision_build.stored(conn, plan_date, revision)
    finally:
        conn.close()
    if found is None:
        raise HTTPException(404, f"no accepted decision for {plan_date}")
    rev, record = found
    return {"revision": rev, "decision": record, "first_screen": decision.render(record)}


@router.get("/training/preview")
def get_preview(start: date | None = Query(None, alias="date")) -> dict:
    """Read-only proposal of sessions that differ from the accepted plans; writes nothing."""
    conn = get_read_conn()
    try:
        return decision_build.preview(conn, start)
    finally:
        conn.close()
