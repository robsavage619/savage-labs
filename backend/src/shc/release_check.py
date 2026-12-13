"""Release checks that need no network and no live data: ``python -m shc.release_check``.

Checks the things a green test run can hide: duplicate or gapped migration prefixes (a
duplicate prefix is silently skipped), a fresh database, an upgrade database (all but
the newest migrations first, then the rest), and routers that exist but were never
registered. It does not run the suites, does not touch the host, and a pass says
nothing about deployment: a Git push is not a deployment.
"""

from __future__ import annotations

import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb

from shc.db import schema

ROUTERS = Path(__file__).parent / "api" / "routers"
MAIN = Path(__file__).parent / "api" / "main.py"
SUITES = (
    "uv run ruff format --check src tests",
    "uv run ruff check src tests",
    "uv run pyright",
    'PYTHONPATH="$PWD/src" uv run pytest -q',
)
FRONTEND = ("npm run lint", "./node_modules/.bin/tsc --noEmit")


def migration_prefixes(files: list[Path] | None = None) -> dict[str, Any]:
    """Unique, ordered numeric prefixes. A repeat is skipped by the runner without a word."""
    names = [p.name for p in (files if files is not None else schema._migration_files())]
    prefixes = [n.split("_")[0] for n in names]
    dupes = sorted(p for p, c in Counter(prefixes).items() if c > 1)
    bad = [n for n in names if not re.match(r"^\d{4}_", n)]
    nums = sorted(int(p) for p in set(prefixes) if p.isdigit())
    gaps = [n for a, b in zip(nums, nums[1:], strict=False) for n in range(a + 1, b)]
    return {"ok": not dupes and not bad, "duplicates": dupes, "unnumbered": bad, "gaps": gaps,
            "highest": nums[-1] if nums else None}  # fmt: skip


def _apply(conn: duckdb.DuckDBPyConnection, files: list[Path]) -> None:
    keep = schema._migration_files
    schema._migration_files = lambda: files  # type: ignore[assignment]
    try:
        schema._apply_migrations(conn)
    finally:
        schema._migration_files = keep  # type: ignore[assignment]


def fresh_and_upgrade() -> dict[str, Any]:
    """Apply every migration to an empty database, then to one upgraded in two steps."""
    files = schema._migration_files()
    out: dict[str, Any] = {"ok": True, "fresh": None, "upgrade": None}
    with tempfile.TemporaryDirectory() as tmp:
        for label, split in (("fresh", len(files)), ("upgrade", max(len(files) - 3, 0))):
            conn = duckdb.connect(str(Path(tmp) / f"{label}.duckdb"))
            try:
                _apply(conn, files[:split])
                _apply(conn, files)
                row = conn.execute("SELECT count(*) FROM schema_version").fetchone()
                n = row[0] if row else 0
                out[label] = {"applied": int(n), "files": len(files)}
                if n != len(files):
                    out["ok"] = False
            except Exception as exc:  # report, never hide
                out[label] = {"error": f"{type(exc).__name__}: {exc}"}
                out["ok"] = False
            finally:
                conn.close()
    return out


def routers_registered() -> dict[str, Any]:
    """Router modules defining ``router`` but never mentioned in ``api/main.py``."""
    main = MAIN.read_text()
    unreg = []
    for p in sorted(ROUTERS.glob("*.py")):
        if p.name.startswith("_") or "router = APIRouter" not in p.read_text():
            continue
        if not re.search(rf"\b{re.escape(p.stem)}\b", main):
            unreg.append(p.stem)
    return {"ok": not unreg, "unregistered": unreg}


def run() -> dict[str, Any]:
    checks = {
        "migration_prefixes": migration_prefixes(),
        "databases": fresh_and_upgrade(),
        "routers_registered": routers_registered(),
    }
    return {
        "ok": all(c["ok"] for c in checks.values()),
        "checks": checks,
        "still_to_run": {"backend": list(SUITES), "frontend": list(FRONTEND)},
        "not_checked": ["host install and deployed version", "390/1440px visuals", "live highest schema_version"],
    }  # fmt: skip


if __name__ == "__main__":
    import json

    report = run()
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["ok"] else 1)
