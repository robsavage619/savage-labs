"""STRIDE planning, routines and drafts (sample data, local preview only).

Read routes are plain GETs over the fixture. Plan apply and undo change an in-process demo
task list only, behind the same session token as the other STRIDE writes. Nothing is sent
to Outlook or any provider.
"""

from __future__ import annotations

import threading
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from shc.api.routers.stride_local import require_session
from shc.stride import planning
from shc.stride.derive import derive_today
from shc.stride.drafts import AUDIENCES, build_draft
from shc.stride.fixture import TZ, demo_local, demo_now, demo_records, t
from shc.stride.routines import ROUTINES, run_routine

router = APIRouter(prefix="/stride", tags=["stride"])
MODE = {"mode": "sample", "label": "Sample data · fictional · not live", "clock": "frozen"}

_LOCK = threading.Lock()
_TASKS: dict[str, planning.Task] = {}
_BATCHES: dict[str, planning.Batch] = {}


def sample_tasks() -> dict[str, planning.Task]:
    """Fictional confirmed work with estimates; one has none."""
    rows = [
        planning.Task(
            id="T1",
            title="Draft the capacity estimate",
            estimate_minutes=45,
            deadline=t(16),
            rank=1,
        ),
        planning.Task(
            id="T2",
            title="Review the QA test plan",
            estimate_minutes=30,
            deadline=t(10, 30),
            rank=2,
        ),
        planning.Task(
            id="T3",
            title="Write the rollout note",
            estimate_minutes=60,
            rank=3,
            uninterrupted=False,
        ),
        planning.Task(id="T4", title="Triage the platform backlog", rank=4),
    ]
    return {r.id: r for r in rows}


def reset_demo() -> None:
    """Restore the sample task list (tests and the demo reset)."""
    with _LOCK:
        _TASKS.clear()
        _TASKS.update(sample_tasks())
        _BATCHES.clear()


def _plan() -> planning.Plan:
    records, now = demo_records(), demo_now()
    start, end = planning.day_window(now, TZ)
    blocks = planning.free_blocks(
        list(records.meetings.values()), now, work_start=start, work_end=end
    )
    status = derive_today(records, demo_local(), now).sources
    cal = next((r.status for r in status.rows if r.source == "outlook-calendar"), "unavailable")
    return planning.plan_day(
        list(_TASKS.values()), blocks, TZ, calendar_status=cal, help_to="the requester"
    )


@router.get("/plan")
def stride_plan() -> dict[str, Any]:
    """Free blocks, estimates and previewed moves for the sample day."""
    with _LOCK:
        if not _TASKS:
            _TASKS.update(sample_tasks())
        return {
            **MODE,
            "plan": _plan().model_dump(mode="json"),
            "tasks": [x.model_dump(mode="json") for x in _TASKS.values()],
            "undo_available": sorted(_BATCHES),
        }


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected: list[str] = Field(min_length=1, max_length=50)
    batch_id: str = Field(min_length=8, max_length=80)


class UndoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    batch_id: str = Field(min_length=8, max_length=80)


@router.post("/plan/apply", dependencies=[Depends(require_session)])
def stride_plan_apply(body: ApplyIn) -> dict[str, Any]:
    """Apply the selected moves only; a stale preview is reported, not forced."""
    with _LOCK:
        if not _TASKS:
            _TASKS.update(sample_tasks())
        try:
            new, batch = planning.apply_moves(_TASKS, _plan(), body.selected, body.batch_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _TASKS.update(new)
        _BATCHES[batch.id] = batch
        return {**MODE, "batch": batch.model_dump(mode="json"), "outlook_changed": False}


@router.post("/plan/undo", dependencies=[Depends(require_session)])
def stride_plan_undo(body: UndoIn) -> dict[str, Any]:
    with _LOCK:
        batch = _BATCHES.get(body.batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="unknown batch")
        new, conflicts = planning.undo_batch(_TASKS, batch)
        _TASKS.update(new)
        _BATCHES.pop(body.batch_id)
        return {**MODE, "conflicts": conflicts, "outlook_changed": False}


@router.get("/routines")
def stride_routines() -> dict[str, Any]:
    return {**MODE, "routines": [{"id": k, **v} for k, v in ROUTINES.items()]}


@router.get("/routines/{routine_id}")
def stride_routine(
    routine_id: str,
    person_id: Annotated[str | None, Query(max_length=80)] = None,
    query: Annotated[str | None, Query(max_length=80)] = None,
    audience: Annotated[str | None, Query(max_length=40)] = None,
) -> dict[str, Any]:
    """One routine preview; the palette and the page buttons both call this."""
    try:
        out = run_routine(
            routine_id, demo_records(), demo_local(), demo_now(),
            person_id=person_id, query=query, audience=audience,
        )  # fmt: skip
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {**MODE, "preview": out.model_dump(mode="json")}


@router.get("/audience-drafts/{audience}")
def stride_draft(
    audience: str, person: Annotated[str | None, Query(max_length=80)] = None
) -> dict[str, Any]:
    """Filtered-input draft for one audience; switching audience rebuilds it."""
    if audience not in AUDIENCES:
        raise HTTPException(status_code=422, detail=f"unknown audience {audience!r}")
    records = demo_records()
    state = derive_today(records, demo_local(), demo_now())
    return {
        **MODE,
        "draft": build_draft(records, state, audience, None, person).model_dump(mode="json"),
    }
