"""STRIDE demo routes: read-only, fixture data, never live.

Every response is the offline sample at the frozen fixture clock. Local changes (Done,
defer, complete) arrive as query parameters and are applied as overrides to the pure
``derive_today``; nothing is stored and no provider is contacted.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from shc.stride.delivery import build_delivery
from shc.stride.derive import derive_today
from shc.stride.fixture import demo_now, demo_records
from shc.stride.models import ActionOverride, LocalOverrides, LocalView, PromiseDecision

router = APIRouter(prefix="/stride", tags=["stride"])

MAX_IDS = 50
MODE = {
    "mode": "sample",
    "label": "Sample data · fictional · not live",
    "clock": "frozen",
}


def _ids(raw: str) -> list[str]:
    ids = [p.strip() for p in raw.split(",") if p.strip()]
    if len(ids) > MAX_IDS:
        raise HTTPException(status_code=422, detail="too many ids")
    return ids


def _local(closed: str, completed: str, deferred: str, selected: str | None) -> LocalOverrides:
    actions: dict[str, ActionOverride] = {}
    for ident in _ids(closed):
        actions[ident] = ActionOverride(status="closed")
    for item in _ids(deferred):
        ident, _, wake = item.partition("@")
        try:
            at = datetime.fromisoformat(wake)
        except ValueError:
            raise HTTPException(status_code=422, detail=f"bad wake time for {ident}") from None
        if at.tzinfo is None:
            raise HTTPException(status_code=422, detail=f"wake time for {ident} needs a zone")
        actions[ident] = ActionOverride(status="deferred", wake_time=at)
    now = demo_now()
    promises = {i: PromiseDecision(state="confirmed", completed_at=now) for i in _ids(completed)}
    return LocalOverrides(actions=actions, promises=promises, view=LocalView(selected_id=selected))


@router.get("/today")
def stride_today(
    closed: str = Query("", max_length=1000),
    completed: str = Query("", max_length=1000),
    deferred: str = Query("", max_length=2000),
    selected: str | None = Query(None, max_length=100),
) -> dict[str, Any]:
    """Today state for the sample fixture, with optional local overrides applied."""
    state = derive_today(demo_records(), _local(closed, completed, deferred, selected), demo_now())
    return {**MODE, "state": state.model_dump(mode="json")}


@router.get("/delivery")
def stride_delivery(
    closed: str = Query("", max_length=1000),
    completed: str = Query("", max_length=1000),
    deferred: str = Query("", max_length=2000),
) -> dict[str, Any]:
    """Sprint issues and PRs with their links, for the Delivery route (sample data)."""
    records = demo_records()
    state = derive_today(records, _local(closed, completed, deferred, None), demo_now())
    return {**MODE, "delivery": build_delivery(records, state).model_dump(mode="json")}
