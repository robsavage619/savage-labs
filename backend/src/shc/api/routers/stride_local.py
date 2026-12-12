"""STRIDE local work: capture, defer, Done, waiting, drafts, focus, review, undo (sample data).

Writes go to STRIDE's own SQLite file under ``backend/data/stride/`` and never touch
``shc.duckdb``. Nothing here contacts a provider. A write needs a loopback Host, a loopback
Origin when one is sent, and the per-process session token from ``GET /stride/session``;
``require_admin_key`` is not used because it waves every loopback caller through without a
token, and the browser that reaches this API is a loopback caller too.
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from shc.config import settings
from shc.stride.delivery import build_delivery
from shc.stride.local import LocalError, LocalService
from shc.stride.localstore import LocalStore, StoreError

router = APIRouter(prefix="/stride", tags=["stride"])

MODE = {"mode": "sample", "label": "Sample data · fictional · not live", "clock": "frozen"}
_LOOPBACK = {"127.0.0.1", "localhost", "::1", "[::1]"}
_TOKEN = secrets.token_urlsafe(32)


@lru_cache(maxsize=1)
def _default_service() -> LocalService:
    return LocalService(LocalStore(settings.data_dir / "stride" / "stride.sqlite"))


def get_service() -> LocalService:
    """The shared service; tests replace it through ``dependency_overrides``."""
    try:
        return _default_service()
    except StoreError as exc:
        detail = {"code": "storage_unavailable", "message": str(exc)}
        raise HTTPException(status_code=503, detail=detail) from exc


def _allowed_hosts() -> set[str]:
    return _LOOPBACK | ({settings.tailscale_host} if settings.tailscale_host else set())


def check_origin(request: Request) -> None:
    """Reject a Host or Origin that is not loopback (DNS rebinding, cross-site pages)."""
    host = urlparse("//" + request.headers.get("host", "")).hostname or ""
    if host not in _allowed_hosts():
        raise HTTPException(status_code=403, detail="forbidden host")
    origin = request.headers.get("origin")
    if origin and (urlparse(origin).hostname or "") not in _allowed_hosts():
        raise HTTPException(status_code=403, detail="forbidden origin")


def require_session(
    request: Request, token: Annotated[str | None, Header(alias="X-Stride-Session")] = None
) -> None:
    """Writes need the local session token as well as a valid Host and Origin."""
    check_origin(request)
    if token is None or not secrets.compare_digest(token, _TOKEN):
        raise HTTPException(status_code=401, detail="missing or stale session token")


Write = Depends(require_session)
Svc = Annotated[LocalService, Depends(get_service)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaptureIn(_In):
    text: str = Field(max_length=10_000)
    key: str = Field(max_length=200)


class ActionPatch(_In):
    expected_revision: int = Field(ge=0)
    op: str
    wake_time: str | None = None
    waiting_on: str | None = Field(None, max_length=200)


class PromisePatch(_In):
    expected_revision: int = Field(ge=0)
    op: str
    reason: str | None = None


class DraftIn(_In):
    text: str = Field(max_length=20_000)
    expected_revision: int = Field(ge=0)


class ViewIn(_In):
    selected_id: str | None = Field(None, max_length=100)
    focus: bool | None = None
    resume_note: str | None = Field(None, max_length=1000)
    open_draft_for: str | None = Field(None, max_length=100)
    expected_revision: int | None = Field(None, ge=0)


class ReviewIn(_In):
    displayed_revisions: dict[str, str] = Field(max_length=20)


class ScenarioIn(_In):
    name: str | None = Field(None, max_length=40)


class UndoIn(_In):
    mutation_id: str | None = Field(None, max_length=40)


def _run(fn: Callable[[], dict[str, Any]], attempted: dict[str, Any]) -> dict[str, Any]:
    try:
        return {**MODE, **fn()}
    except LocalError as exc:
        detail = {"code": exc.code, "message": exc.message, **exc.extra}
        raise HTTPException(status_code=exc.status, detail=detail) from exc
    except StoreError as exc:
        detail = {"code": "write_failed", "message": str(exc), "attempted": attempted}
        raise HTTPException(status_code=503, detail=detail) from exc


@router.get("/session")
def stride_session(request: Request) -> dict[str, str]:
    """Hand the page this process's write token (loopback Host and Origin only)."""
    check_origin(request)
    return {"token": _TOKEN}


@router.get("/state")
def stride_state(svc: Svc) -> dict[str, Any]:
    """Today state with the stored local work applied, plus the local snapshot."""
    return {**MODE, **svc.snapshot()}


@router.get("/local-delivery")
def stride_local_delivery(svc: Svc) -> dict[str, Any]:
    """Delivery view derived with the stored local work applied."""
    records, state = svc.delivery_inputs()
    return {**MODE, "delivery": build_delivery(records, state).model_dump(mode="json")}


@router.post("/captures", dependencies=[Write])
def stride_capture(body: CaptureIn, svc: Svc) -> dict[str, Any]:
    """Save a capture. The same key twice yields one record."""
    return _run(lambda: svc.capture(body.text, body.key), {"text": body.text, "key": body.key})


@router.patch("/actions/{ident}", dependencies=[Write])
def stride_patch_action(ident: str, body: ActionPatch, svc: Svc) -> dict[str, Any]:
    """Done, reopen, defer, bring back, wait or acknowledge one action, by expected revision."""
    extra = {"wake_time": body.wake_time, "waiting_on": body.waiting_on}
    return _run(
        lambda: svc.patch_action(ident, body.expected_revision, body.op, extra),
        {"op": body.op, **extra},
    )


@router.patch("/promises/{ident}", dependencies=[Write])
def stride_patch_promise(ident: str, body: PromisePatch, svc: Svc) -> dict[str, Any]:
    """Confirm, dismiss, complete or reopen one promise, by expected revision."""
    return _run(
        lambda: svc.patch_promise(ident, body.expected_revision, body.op, body.reason),
        {"op": body.op, "reason": body.reason},
    )


@router.put("/drafts/{ident}", dependencies=[Write])
def stride_put_draft(ident: str, body: DraftIn, svc: Svc) -> dict[str, Any]:
    """Keep a draft reply locally; never sent."""
    return _run(
        lambda: svc.put_draft(ident, body.text, body.expected_revision), {"text": body.text}
    )


@router.put("/view", dependencies=[Write])
def stride_put_view(body: ViewIn, svc: Svc) -> dict[str, Any]:
    """Selection, focus mode and the resume note."""
    patch = body.model_dump(exclude_unset=True, exclude={"expected_revision"})
    return _run(lambda: svc.put_view(patch, body.expected_revision), patch)


@router.post("/review", dependencies=[Write])
def stride_review(body: ReviewIn, svc: Svc) -> dict[str, Any]:
    """Mark reviewed: advance the checkpoint for the displayed revisions only."""
    return _run(lambda: svc.review(body.displayed_revisions), {})


@router.put("/scenario", dependencies=[Write])
def stride_scenario(body: ScenarioIn, svc: Svc) -> dict[str, Any]:
    """Pick a synthetic failure to exercise degraded states (sample data only)."""
    return _run(lambda: svc.put_scenario(body.name), {"name": body.name})


@router.post("/undo", dependencies=[Write])
def stride_undo(body: UndoIn, svc: Svc) -> dict[str, Any]:
    """Undo the latest local change by record ID."""
    return _run(lambda: svc.undo(body.mutation_id), {})
