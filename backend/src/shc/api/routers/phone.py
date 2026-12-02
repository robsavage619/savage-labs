"""Actions the phone app needs: run the coach job, record the heart-rate test."""

from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from shc.ai.workout_planner import routine_status
from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx

router = APIRouter(tags=["phone"])

# Installed on the host by deploy/sync-claude-copies.sh; absent on a dev machine.
RUNNER = Path.home() / ".config/shc/run-job.sh"
COACH_LOG = Path.home() / "Library/Logs/shc-coach.log"


def _coach_running() -> bool:
    # pgrep, not a handle of our own: it also sees the runs launchd started.
    found = subprocess.run(["pgrep", "-f", r"run-job\.sh coach"], capture_output=True)
    return found.returncode == 0


def last_run(log: str) -> dict[str, Any] | None:
    """Parse the newest run out of the runner's log: start time, exit code, reply."""
    started: str | None = None
    code: int | None = None
    lines: list[str] = []
    for line in log.splitlines():
        if line.startswith("=== exit "):
            code = int(line.removeprefix("=== exit "))
        elif line.startswith("=== "):
            started, code, lines = line.removeprefix("=== ")[:19], None, []
        elif line.strip():
            lines.append(line)
    if started is None:
        return None
    return {"started": started, "exit_code": code, "reply": "\n".join(lines[-10:])}


@router.get("/jobs/coach")
def coach_status() -> dict[str, Any]:
    """Whether the coach job is running, what it still owes, and its last reply."""
    conn = get_read_conn()
    try:
        owed = routine_status(conn)
    finally:
        conn.close()
    log = COACH_LOG.read_text(errors="replace")[-20_000:] if COACH_LOG.exists() else ""
    return {
        "available": RUNNER.exists(),
        "running": _coach_running(),
        "plan_due": owed["plan_due"],
        "plan_hold": owed["plan_hold"],
        "grade_due": owed["grade_due"],
        "last_run": last_run(log),
    }


# async with no await: check and spawn cannot interleave between two taps.
@router.post("/jobs/coach", dependencies=[Depends(require_admin_key)])
async def run_coach() -> dict[str, bool]:
    """Start the same job launchd runs. It syncs, then grades and plans what is owed."""
    if not RUNNER.exists():
        raise HTTPException(503, "the coach runner is not installed on this machine")
    if _coach_running():
        raise HTTPException(409, "the coach is already running")
    # Own session, so an API restart does not kill a run halfway through.
    subprocess.Popen(["/bin/zsh", str(RUNNER), "coach"], start_new_session=True)
    return {"started": True}


Bpm = Annotated[int, Field(ge=60, le=220)]


class HrTest(BaseModel):
    machine: str = Field(min_length=1, max_length=80)
    load: str = Field(min_length=1, max_length=80)
    readings: list[Bpm] = Field(min_length=4, max_length=4)
    note: str | None = Field(default=None, max_length=500)


@router.get("/hr-test")
def hr_tests() -> list[dict[str, Any]]:
    """Every recorded test, newest first."""
    conn = get_read_conn()
    try:
        rows = conn.execute(
            "SELECT date, machine, load, mean_bpm, note FROM hr_test ORDER BY date DESC"
        ).fetchall()
    finally:
        conn.close()
    keys = ("date", "machine", "load", "mean_bpm", "note")
    return [dict(zip(keys, (str(r[0]), *r[1:]), strict=True)) for r in rows]


@router.post("/hr-test", dependencies=[Depends(require_admin_key)])
async def save_hr_test(body: HrTest) -> dict[str, Any]:
    """Record today's test; saving twice on one day replaces the first."""
    mean = sum(body.readings) / 4
    async with write_ctx() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO hr_test VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [date.today(), body.machine, body.load, *body.readings, mean, body.note],
        )
    return {"date": date.today().isoformat(), "mean_bpm": mean}
