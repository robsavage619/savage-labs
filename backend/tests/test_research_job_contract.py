"""The scheduled Lab prompt may only request forecasts and routes the API serves."""

from __future__ import annotations

import re
from pathlib import Path

from shc.api.main import app
from shc.research import FORECAST_TARGETS

JOBS = Path(__file__).resolve().parents[2] / "deploy" / "jobs"


def _prompts() -> dict[str, str]:
    return {p.name: p.read_text() for p in JOBS.glob("*.md") if p.name != "README.md"}


def test_requested_forecast_metrics_are_supported() -> None:
    for name, text in _prompts().items():
        for metric in re.findall(r"/api/research/forecast\?metric=([A-Za-z0-9_:]+)", text):
            assert metric in FORECAST_TARGETS, f"{name} requests unsupported forecast {metric!r}"


def test_cited_api_paths_resolve_to_routes() -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    for name, text in _prompts().items():
        for raw in set(re.findall(r"/api/[A-Za-z0-9_/{}-]+", text)):
            cited = raw.rstrip("/")
            ok = cited in paths or any(p.startswith(cited + "/") for p in paths)
            assert ok, f"{name} cites {cited!r}, which no route serves"
