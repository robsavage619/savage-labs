"""Where the plan changes: read-only execution counts by plan position."""

from __future__ import annotations

from fastapi import APIRouter, Query

from shc.db.schema import get_read_conn
from shc.training import execution_history

router = APIRouter(tags=["training"])


@router.get("/training/execution-history")
def execution_history_route(weeks: int = Query(8, ge=1, le=execution_history.MAX_WEEKS)) -> dict:
    """Planned vs performed vs substituted vs omitted by position; never writes."""
    conn = get_read_conn()
    try:
        return execution_history.build(conn, weeks)
    finally:
        conn.close()
