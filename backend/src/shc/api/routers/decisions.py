"""Decision records: the accepted one for a date, and a read-only preview of changed sessions."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn
from shc.metrics import compute_daily_state
from shc.training import decision, decision_build
from shc.training.objective import pacific_today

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


def _latest_plan(conn, plan_date: date) -> tuple[int, str, dict, dict] | None:
    """(revision, plan_hash, plan, decision) of the newest revision that has a decision."""
    import json

    row = conn.execute(
        "SELECT revision, plan_hash, plan_json, decision_json FROM plan_revisions "
        "WHERE plan_date = ? ORDER BY revision DESC LIMIT 1",
        [plan_date],
    ).fetchone()
    if not row or not row[3]:
        return None
    return int(row[0]), row[1], json.loads(row[2]), json.loads(row[3])


@router.get("/training/variant")
def get_variant_proposal(plan_date: date = Query(..., alias="date")) -> dict:
    """Propose the shortened session for the latest revision. Read-only; adopts nothing."""
    conn = get_read_conn()
    try:
        found = _latest_plan(conn, plan_date)
    finally:
        conn.close()
    if found is None:
        raise HTTPException(404, f"no accepted decision for {plan_date}")
    rev, digest, _plan, record = found
    sv = record.get("short_variant")
    if not sv:
        return {"proposal": True, "available": False, "plan_date": str(plan_date), "revision": rev}
    return {
        "proposal": True,
        "read_only": True,
        "available": True,
        "plan_date": str(plan_date),
        "revision": rev,
        "variant": sv,
        "token": decision.variant_token(digest, sv),
        "note": "Accepting saves a new local revision. Nothing reaches Hevy until the normal send.",
    }


class VariantAccept(BaseModel):
    plan_date: date
    revision: int
    token: str
    accept: bool = False


@router.post("/training/variant/accept", dependencies=[Depends(require_admin_key)])
async def accept_variant(body: VariantAccept) -> dict:
    """Adopt the shortened session as a NEW local revision; never writes to Hevy.

    Requires an explicit ``accept: true`` and the token from the proposal, and refuses when
    the revision it was proposed for is no longer the latest. Delivery stays
    ``saved_locally`` until the usual send.
    """
    if not body.accept:
        raise HTTPException(400, "accept must be true; nothing was changed")
    from shc.ai import workout_planner as wp
    from shc.api.routers.dashboard import _WORKOUT_CACHE

    def stale(reason: str) -> HTTPException:
        return HTTPException(
            409,
            {
                "reason": reason,
                "preview": f"/training/variant?date={body.plan_date}",
                "written": False,
            },
        )

    conn = get_read_conn()
    try:
        found = _latest_plan(conn, body.plan_date)
        if found is None:
            raise HTTPException(404, f"no accepted decision for {body.plan_date}")
        rev, digest, plan, record = found
        sv = record.get("short_variant")
        if rev != body.revision:
            raise stale(f"revision {body.revision} is no longer the latest ({rev})")
        if not sv or decision.variant_token(digest, sv) != body.token:
            raise stale("the proposal changed; fetch it again before accepting")
        try:
            short = decision.apply_variant_to_plan(plan, sv, rev)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        today = pacific_today()
        state = compute_daily_state(
            conn, planning_date=body.plan_date if body.plan_date != today else None
        )
        try:
            fresh = decision_build.for_plan(conn, body.plan_date, short, state)
        except (TypeError, ValueError) as exc:
            raise HTTPException(422, f"the shortened plan cannot be re-checked: {exc}") from exc
        if fresh["minutes_available"] == 0:
            raise stale("the gym slot was canceled since the proposal")
        if fresh["state_fingerprint"] != record.get("state_fingerprint"):
            raise stale("the readiness gates changed since the proposal")
        if fresh["schedule_fingerprint"] != record.get("schedule_fingerprint"):
            raise stale("the availability changed since the proposal")
        try:
            wp.validate_plan(
                short,
                state=state,
                e1rm_ceilings=wp.e1rm_by_exercise(conn, body.plan_date),
                conn=conn,
                session_date=body.plan_date,
            )
        except ValueError as exc:
            raise stale(f"restriction: the shortened plan no longer validates ({exc})") from exc
        latest = _latest_plan(conn, body.plan_date)
        if latest is None or latest[0] != rev:
            raise stale("the latest revision moved while the proposal was being checked")
    finally:
        conn.close()
    saved = await wp.save_plan(
        short,
        source="variant",
        target_date=body.plan_date,
        decision=decision.adopt_variant(record, rev),
    )
    _WORKOUT_CACHE.pop(body.plan_date.isoformat(), None)
    return {
        "status": "ok",
        "plan_date": str(body.plan_date),
        "revision": saved["revision"],
        "of_revision": rev,
        "delivery": "saved_locally",
        "hevy": None,
    }
