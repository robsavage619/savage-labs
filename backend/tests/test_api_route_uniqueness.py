"""One method+path, one handler: a duplicate silently shadows the later route."""

from __future__ import annotations

from collections import Counter

from shc.api.main import app


def test_unique_api_routes() -> None:
    routes = Counter(
        (method, route.path)
        for route in app.routes
        for method in getattr(route, "methods", None) or []
    )
    assert {k: n for k, n in routes.items() if n > 1} == {}
