from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from shc.api.middleware import HostOriginMiddleware
from shc.api.routers import (
    apple,
    asks,
    auth,
    availability,
    block_experiments,
    coach_questions,
    dashboard,
    decisions,
    events,
    execution_history,
    experiments,
    freshness,
    healthspan,
    hevy,
    journal,
    location,
    model,
    phone,
    report,
    research,
    research_team,
    set_compare,
    subject,
    training,
    training_feedback,
    vault,
    views,
    weekly_review,
)
from shc.db.schema import init_db
from shc.ingest.apple import start_watcher, stop_watcher
from shc.scheduler.jobs import get_scheduler, register_jobs

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── startup ──
    init_db()
    loop = asyncio.get_running_loop()
    start_watcher(loop)
    scheduler = get_scheduler()
    register_jobs(scheduler)
    scheduler.start()
    log.info("SHC backend started")
    yield
    # ── shutdown ──
    # wait=True: an abandoned in-flight whoop_sync mid-token-refresh can
    # permanently kill the WHOOP connection — WHOOP rotates the refresh token
    # on every use, so a refresh cut off after the server issues the new one
    # but before it's persisted locally leaves the stored token dead. See
    # DECISIONS.md WHOOP reauth entry.
    scheduler.shutdown(wait=True)
    stop_watcher()
    log.info("SHC backend stopped")


app = FastAPI(title="Savage Health Center", lifespan=lifespan)

app.add_middleware(HostOriginMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth")
app.include_router(apple.router, prefix="/api")
app.include_router(dashboard.router, prefix="/api")
app.include_router(block_experiments.router, prefix="/api")
app.include_router(healthspan.router, prefix="/api")
app.include_router(phone.router, prefix="/api")
app.include_router(model.router, prefix="/api")
app.include_router(journal.router, prefix="/api")
app.include_router(events.router, prefix="/api")
app.include_router(freshness.router, prefix="/api")
app.include_router(hevy.router, prefix="/api")
app.include_router(location.router, prefix="/api")
app.include_router(training.router, prefix="/api")
app.include_router(vault.router, prefix="/api")
app.include_router(views.router, prefix="/api")
app.include_router(report.router, prefix="/api")
app.include_router(experiments.router, prefix="/api")
app.include_router(subject.router, prefix="/api")
app.include_router(research.router, prefix="/api")
app.include_router(research_team.router, prefix="/api")
app.include_router(set_compare.router, prefix="/api")
app.include_router(decisions.router, prefix="/api")
app.include_router(availability.router, prefix="/api")
app.include_router(coach_questions.router, prefix="/api")
app.include_router(weekly_review.router, prefix="/api")
app.include_router(training_feedback.router, prefix="/api")
app.include_router(asks.router, prefix="/api")
app.include_router(execution_history.router, prefix="/api")


@app.get("/healthz")
async def healthz() -> JSONResponse:
    return JSONResponse({"status": "ok"})


@app.get("/readyz")
async def readyz() -> JSONResponse:
    from shc.db.schema import get_read_conn

    try:
        conn = get_read_conn()
        conn.execute("SELECT 1").fetchone()
        conn.close()
        db_ok = True
    except Exception:
        db_ok = False
    status = "ok" if db_ok else "degraded"
    return JSONResponse({"status": status, "db": db_ok}, status_code=200 if db_ok else 503)
