"""Performance Cut read surfaces on Training: Set by set and the cut review."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from shc import cut_review, set_compare
from shc.db.schema import get_read_conn

router = APIRouter(tags=["training"])


@router.get("/training/set-compare")
def set_compare_route(
    movement: str | None = Query(None),
    load: float | None = Query(None, gt=0),
    a: str | None = Query(None),
    b: str | None = Query(None),
) -> dict:
    """Read-only comparison; 422 when a and b are not given together or do not match."""
    conn = get_read_conn()
    try:
        return set_compare.build(conn, movement, load, a, b)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        conn.close()


@router.get("/training/cut-review")
def get_cut_review() -> dict:
    """Performance Cut retention review; data.visible is false outside a cut."""
    conn = get_read_conn()
    try:
        return cut_review.build(conn)
    finally:
        conn.close()
