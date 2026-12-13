from __future__ import annotations

from shc.api.main import app
from shc.api.routers import research as router

PATHS = (
    "/api/walking/gait-after-court",
    "/api/walking/hr-weekly",
    "/api/walking/movement-daily",
)


def test_walking_routes_are_mounted() -> None:
    mounted = {getattr(r, "path", "") for r in app.routes}
    assert set(PATHS) <= mounted


def test_walking_routes_answer_in_the_envelope(conn, monkeypatch) -> None:
    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    for out in (
        router.walking_gait_after_court(weeks=4),
        router.walking_hr_weekly(weeks=4),
        router.walking_movement_daily(weeks=2),
    ):
        assert {"as_of", "status", "data"} <= set(out)
