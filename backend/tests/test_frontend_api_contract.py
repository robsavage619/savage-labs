"""Every /api path the frontend client names must be a route the backend mounts.

A renamed or removed route fails silently in the UI: the panel guards on `isLoading || !data`,
so a 404 renders as a permanent skeleton. This pins the two sides together.
"""

from __future__ import annotations

import re
from pathlib import Path

from shc.api.main import app

_API_TS = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "api.ts"
_PATH_RE = re.compile(r"[`\"'](/api/[^`\"'?\s]*)")


def _frontend_paths() -> set[str]:
    paths: set[str] = set()
    for line in _API_TS.read_text().splitlines():
        if line.lstrip().startswith(("//", "*", "/*")):
            continue
        for raw in _PATH_RE.findall(line):
            cut = raw.find("${")
            if cut != -1 and "}" not in raw[cut:]:
                raw = raw[:cut]  # the placeholder holds an optional query string
            paths.add(re.sub(r"\$\{[^}]*\}", "{p}", raw).rstrip("/"))
    return paths


def _route_patterns() -> list[re.Pattern[str]]:
    patterns = []
    for route in app.routes:
        path = getattr(route, "path", None)
        if path and path.startswith("/api"):
            patterns.append(re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path.rstrip("/")) + "$"))
    return patterns


def test_frontend_client_paths_are_mounted() -> None:
    paths = _frontend_paths()
    assert len(paths) > 80, "path extraction found too little; the regex or file moved"
    patterns = _route_patterns()
    missing = sorted(p for p in paths if not any(rx.match(p) for rx in patterns))
    assert not missing, f"frontend calls routes the backend does not mount: {missing}"
