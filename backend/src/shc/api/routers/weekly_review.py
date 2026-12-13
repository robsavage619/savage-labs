"""Training weekly review: read-only. Registered in api/main.py by the main chat."""

from __future__ import annotations

from fastapi import APIRouter

from shc import weekly_review
from shc.db.schema import get_read_conn

router = APIRouter(tags=["training"])


@router.get("/training/weekly-review")
def weekly_review_route() -> dict:
    """Three sentences and one adjustment (or "Continue unchanged"); never writes."""
    conn = get_read_conn()
    try:
        return weekly_review.build(conn)
    finally:
        conn.close()
