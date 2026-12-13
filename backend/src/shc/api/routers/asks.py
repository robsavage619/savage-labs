"""GET /training/ask: today's open optional ask and the opted-out subject keys.

Read-only. Rob answers through POST /training/feedback; this route only lets the UI
re-render the same ask after a reload and keep a "don't ask again" it already sent.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter

from shc import ask_budget as ab
from shc.db.schema import get_read_conn

router = APIRouter(tags=["asks"])


@router.get("/training/ask")
async def current_ask() -> dict[str, Any]:
    """The open optional ask (or null), the opted-out keys and the key vocabulary."""
    conn = get_read_conn()
    try:
        return {
            "ask": ab.current_ask(conn, datetime.now(UTC)),
            "opted_out": ab.opted_out(conn),
            "subject_keys": list(ab.SUBJECT_KEYS),
            "subject_prefixes": list(ab.SUBJECT_PREFIXES),
        }
    finally:
        conn.close()
