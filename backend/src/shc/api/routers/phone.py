"""Actions the phone app needs: generate plan and report, record the heart-rate test."""

from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from shc.api.deps import require_admin_key
from shc.db.schema import get_read_conn, write_ctx

router = APIRouter(tags=["phone"])

# Installed on the host by deploy/sync-claude-copies.sh; absent on a dev machine.
RUNNER = Path.home() / ".config/shc/run-job.sh"
COACH_LOG = Path.home() / "Library/Logs/shc-generate.log"


def _job_file() -> Path:
    return RUNNER.parent / "jobs/generate.md"


def _coach_running() -> bool:
    # pgrep, not a handle of our own: it also sees the scheduled coach runs.
    found = subprocess.run(
        ["pgrep", "-f", r"run-job\.sh (coach|generate)"], capture_output=True
    )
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
    """Whether a coach job is running, and the last on-demand run's reply."""
    log = COACH_LOG.read_text(errors="replace")[-20_000:] if COACH_LOG.exists() else ""
    return {
        "available": RUNNER.exists() and _job_file().exists(),
        "running": _coach_running(),
        "last_run": last_run(log),
    }


# async with no await: check and spawn cannot interleave between two taps.
@router.post("/jobs/coach", dependencies=[Depends(require_admin_key)])
async def run_coach() -> dict[str, bool]:
    """Sync, then write a new plan and daily report, whether or not one is owed."""
    if not (RUNNER.exists() and _job_file().exists()):
        raise HTTPException(503, "the generate job is not installed on this machine")
    if _coach_running():
        raise HTTPException(409, "the coach is already running")
    # Own session, so an API restart does not kill a run halfway through.
    subprocess.Popen(["/bin/zsh", str(RUNNER), "generate"], start_new_session=True)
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
